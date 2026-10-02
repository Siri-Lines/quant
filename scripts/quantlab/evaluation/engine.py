"""Segment Evaluation Engine —— ``evaluate_segment()`` 编排层。

设计要点（设计 §7）：
    1. **纯函数**：无 IO、无随机、不读文件（``EvaluationInput`` 已含全部数据）；
    2. **段无关**：``segment`` 是输入字段，不是代码分支 —— 三段共用同一套指标逻辑；
    3. **不自行切片**：切片由调用方（``utils.slice_range`` + 相位门）完成后传入，
       故评估层**不可能**越过 OOS 门自行取数。
"""

from __future__ import annotations

from typing import Any

from quantlab import utils

from .contracts import (
    DEFAULT_SORTINO_MAR,
    INTERNAL_METRIC_TIER,
    PROTOCOL_EVALUATION_TIER_NOTE,
    PROTOCOL_EVALUATION_TIERS,
    PROTOCOL_EVALUATION_TIER_STATUS,
    REPRO_TOLERANCE,
    SEGMENT_ORDER,
    SORTINO_MAR_STATUS,
    YEAR_DAYS,
    EvaluationContext,
    EvaluationInput,
    resolve_annualization,
    validate_input,
)
from .metrics import (
    METRIC_METHOD_VERSION,
    PHASE1_METRICS,
    SUPPORTING_METRICS,
    evaluate_all_metrics,
    metric_methods_documentation,
)
from .schema import EVALUATION_SCHEMA_VERSION
from .status import (
    PHASE2_SCOPE,
    FailureCondition,
    MetricStatus,
    RatificationStatus,
    ReasonCode,
    rollup_status,
)

__all__ = [
    "evaluate_segment",
    "build_evaluation_payload",
    "deferred_component_block",
    "phase2_placeholder_blocks",
]

#: Phase 2 预留块 —— 一律**显式存在且带状态**，不静默缺席（设计 §9.4 / §17.3）。
_PHASE2_BLOCKS: tuple[str, ...] = (
    "monte_carlo",
    "parameter_stability",
    "parameter_surface",
    "regime_analysis",
    "stress_test",
    "cost_sensitivity",
    "concentration_analysis",
    "risk_of_ruin",
)


def deferred_component_block(component: str) -> dict[str, Any]:
    """构造 Phase 2 未实现项的占位块。

    **不是为了「让架构看起来完整」**（授权 §11 明确禁止部分实现），
    而是为了让「未执行」在输出中**可被正确表述**（契约 §45 强制）。
    """
    return {
        "status": MetricStatus.NOT_PERFORMED.value,
        "reason": PHASE2_SCOPE,
        "note": "Phase 2 scope; not implemented in Phase 1 (interfaces reserved only).",
        "component": component,
    }


def phase2_placeholder_blocks() -> dict[str, Any]:
    return {name: deferred_component_block(name) for name in _PHASE2_BLOCKS}


# ======================================================================
# 段评估
# ======================================================================


def evaluate_segment(
    inp: EvaluationInput,
    ctx: EvaluationContext,
    metric_set: tuple[str, ...] = PHASE1_METRICS + SUPPORTING_METRICS,
) -> dict[str, Any]:
    """评估**单个段**。返回 JSON-ready 的段结果字典。

    输入不合法时**不抛异常**，而是返回一个结构完整、全部指标 ``FAILED`` 的段结果，
    并附 ``failure_reason``。这样输出形状恒定，下游无需分支处理。
    """
    errors = validate_input(inp)

    warnings: list[str] = []
    failure_reason: str | None = None

    if errors:
        metrics = {
            name: _invalid_metric(name, errors) for name in metric_set
        }
        status = rollup_status(
            [m["status"] for m in metrics.values()],
            [m["reason"] for m in metrics.values()],
        )
        failure_reason = errors[0]
        warnings.extend(errors)
        return _segment_result(inp, ctx, metrics, status, warnings, failure_reason)

    # ---- 正常路径 ----
    metrics = evaluate_all_metrics(inp, metric_set)

    try:
        af = inp.annualization()
        annualization = af.to_dict()
        if af.agreement is False:
            warnings.append(
                f"{ReasonCode.ANNUALIZATION_MISMATCH.value}: 观测索引年化因子 "
                f"{af.observed_factor} != 配置 timeframe 年化 {af.factor}；权威值取配置。"
            )
    except Exception as exc:  # noqa: BLE001
        annualization = {"error": f"{type(exc).__name__}: {exc}"}
        warnings.append(f"年化口径解析失败：{exc}")

    # ---- 汇总状态与警告 ----
    status = rollup_status(
        [m["status"] for m in metrics.values()],
        [m["reason"] for m in metrics.values()],
    )
    for name, m in metrics.items():
        st = m["status"]
        if st == MetricStatus.COMPLETED.value:
            continue
        warnings.append(f"{name}: status={st} reason={m['reason']}")
        if st in (MetricStatus.FAILED.value, MetricStatus.INVALIDATED.value):
            failure_reason = failure_reason or f"{name}: {m['reason']}"

    pnl_info = metrics.get("trade_count", {})
    return _segment_result(
        inp,
        ctx,
        metrics,
        status,
        warnings,
        failure_reason,
        annualization=annualization,
        pnl_info=pnl_info,
    )


def _invalid_metric(name: str, errors: list[str]) -> dict[str, Any]:
    return {
        "value": None,
        "status": MetricStatus.FAILED.value,
        "reason": ReasonCode.INVALID_INPUT.value,
        "unit": "dimensionless",
        "method_version": f"{name}@{METRIC_METHOD_VERSION}",
        "n_observations": None,
        "ratification": RatificationStatus.NOT_APPLICABLE.value,
        "input_errors": errors,
    }


def _metric_status_counts(metrics: dict[str, dict[str, Any]]) -> dict[str, int]:
    """每个状态出现次数（**全部 7 个状态都出现**，缺者为 0，便于直接比较）。"""
    counts = {s.value: 0 for s in MetricStatus}
    for m in metrics.values():
        st = m.get("status")
        if st in counts:
            counts[st] += 1
    return counts


def _ratification_summary(
    metrics: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """批准轴汇总 —— 与计算状态**正交**，使「约定未批准」不可能被状态掩盖。"""
    unratified = sorted(
        name
        for name, m in metrics.items()
        if m.get("ratification") == RatificationStatus.UNRATIFIED.value
    )
    return {
        "unratified_metrics": unratified,
        "n_unratified": len(unratified),
        "unratified_reasons": sorted(
            {
                str(m.get("reason"))
                for name, m in metrics.items()
                if m.get("ratification") == RatificationStatus.UNRATIFIED.value
                and m.get("reason")
            }
        ),
        "statement": (
            "存在未经项目批准的约定；相关数值**不得**作为权威口径引用。"
            if unratified
            else "全部指标口径均已批准。"
        ),
    }


def _rollup_status_counts(segments: dict[str, Any]) -> dict[str, int]:
    """全段累计的指标状态计数。"""
    counts = {s.value: 0 for s in MetricStatus}
    for seg in segments.values():
        for st, n in (seg.get("metric_status_counts") or {}).items():
            if st in counts:
                counts[st] += int(n)
    return counts


def _rollup_ratification(segments: dict[str, Any]) -> dict[str, Any]:
    """全段累计的批准轴汇总（去重，段无关）。"""
    unratified: set[str] = set()
    reasons: set[str] = set()
    for seg in segments.values():
        rs = seg.get("ratification_summary") or {}
        unratified.update(rs.get("unratified_metrics") or [])
        reasons.update(str(r) for r in (rs.get("unratified_reasons") or []) if r)
    return {
        "unratified_metrics": sorted(unratified),
        "n_unratified": len(unratified),
        "unratified_reasons": sorted(reasons),
        "sortino_mar": DEFAULT_SORTINO_MAR,
        "sortino_mar_status": SORTINO_MAR_STATUS,
        "turnover_status": "UNRATIFIED",
        "statement": (
            "存在未经项目批准的约定；相关数值**不得**作为权威口径引用。"
            if unratified
            else "全部指标口径均已批准。"
        ),
    }


def _segment_result(
    inp: EvaluationInput,
    ctx: EvaluationContext,
    metrics: dict[str, dict[str, Any]],
    status: str,
    warnings: list[str],
    failure_reason: str | None,
    *,
    annualization: dict[str, Any] | None = None,
    pnl_info: dict[str, Any] | None = None,
) -> dict[str, Any]:
    try:
        start = inp.start_date.isoformat()
        end = inp.end_date.isoformat()
        obs = inp.observations
    except Exception:
        start, end, obs = None, None, 0

    declared = inp.declared_range.to_dict() if inp.declared_range is not None else None
    range_consistent: bool | None = None
    if inp.declared_range is not None and start is not None and end is not None:
        r = inp.declared_range
        try:
            range_consistent = bool(r.start <= inp.start_date and inp.end_date < r.end)
        except Exception:
            range_consistent = None

    bar_delta_seconds: float | None = None
    try:
        bar_delta_seconds = float(inp.bar_delta.total_seconds())
    except Exception:
        bar_delta_seconds = None

    result: dict[str, Any] = {
        "segment": inp.segment,
        "start_date": start,
        "end_date": end,
        "declared_range": declared,
        "range_consistent": range_consistent,
        "observations": obs,
        "bar_delta_seconds": bar_delta_seconds,
        "starting_capital": float(inp.starting_capital),
        "ending_capital": (inp.resolved_ending_capital() if obs else None),
        "timeframe": ctx.timeframe,
        "symbol": ctx.symbol,
        "metrics": metrics,
        "metric_status_counts": _metric_status_counts(metrics),
        "ratification_summary": _ratification_summary(metrics),
        "evaluation_status": status,
        "warnings": warnings,
        "failure_reason": failure_reason,
    }
    if annualization is not None:
        result["annualization"] = annualization
    if pnl_info:
        for k in ("total_positions", "closed_trades", "open_trades", "entries", "exits", "pnl_basis"):
            if k in pnl_info:
                result[k] = pnl_info[k]
    return result


# ======================================================================
# 全量输出构造
# ======================================================================


def build_evaluation_payload(
    segment_inputs: dict[str, EvaluationInput],
    ctx: EvaluationContext,
    *,
    metric_set: tuple[str, ...] = PHASE1_METRICS + SUPPORTING_METRICS,
    extra_failure_conditions: list[dict[str, Any]] | None = None,
    invalidation_flags: list[str] | None = None,
    oos_integrity_status: str = "NOT_ACCESSED_IN_RESEARCH_PHASE",
    random_seed: Any = None,
    reproducibility_status: str = MetricStatus.COMPLETED.value,
) -> dict[str, Any]:
    """构造完整评估输出（契约 §42 / 设计 §9）。"""
    segments: dict[str, Any] = {}
    all_statuses: list[str] = []
    warnings: list[str] = []
    failure_reason: str | None = None

    for name, inp in segment_inputs.items():
        seg = evaluate_segment(inp, ctx, metric_set)
        segments[name] = seg
        all_statuses.append(seg["evaluation_status"])
        warnings.extend(f"[{name}] {w}" for w in seg.get("warnings", []))
        if failure_reason is None and seg.get("failure_reason"):
            failure_reason = f"[{name}] {seg['failure_reason']}"

    # ---- 失败条件（协议 §32，Phase 1 覆盖 4/9，其余显式 NOT_PERFORMED） ----
    conditions: list[dict[str, Any]] = []
    for fc in FailureCondition:
        if fc.value in ("DATA_LEAKAGE", "LOOKAHEAD_BIAS"):
            conditions.append(
                {
                    "condition": fc.value,
                    "status": MetricStatus.WARNING.value,
                    "reason": "CONSUMED_FROM_EXISTING_LEAKAGE_AUDIT",
                    "note": "Phase 1 复用既有 OOS 泄漏审计标志，不新增检测器",
                }
            )
        elif fc.value == "INVALID_OOS":
            cond_status = (
                MetricStatus.COMPLETED.value
                if oos_integrity_status in ("NOT_ACCESSED_IN_RESEARCH_PHASE", "OK")
                else MetricStatus.INVALIDATED.value
            )
            conditions.append(
                {
                    "condition": fc.value,
                    "status": cond_status,
                    "reason": f"OOS_INTEGRITY:{oos_integrity_status}",
                    "note": "由相位门 + 冻结声明 + 评估台账共同保证（设计 §8）",
                }
            )
        elif fc.value == "NON_REPRODUCIBLE_RESULT":
            conditions.append(
                {
                    "condition": fc.value,
                    "status": reproducibility_status,
                    "reason": f"TOLERANCE_{REPRO_TOLERANCE}",
                    "note": "容差沿用既有 verify_isolation 硬编码值，已提升为具名契约常量",
                }
            )
        elif fc.value == "UNREALISTIC_EXECUTION":
            conditions.append(
                {
                    "condition": fc.value,
                    "status": MetricStatus.NOT_PERFORMED.value,
                    "reason": PHASE2_SCOPE,
                    "note": "Phase 1 仅回显 fees/slippage 假设，不做判定",
                }
            )
        else:
            conditions.append(
                {"condition": fc.value, "status": MetricStatus.NOT_PERFORMED.value, "reason": PHASE2_SCOPE}
            )
    if extra_failure_conditions:
        conditions.extend(extra_failure_conditions)

    robustness = phase2_placeholder_blocks()
    robustness["walk_forward_status"] = MetricStatus.NOT_PERFORMED.value
    robustness["wfe"] = deferred_component_block("wfe")
    robustness["_note"] = "Phase 2 预留；Phase 1 仅 WFE 聚合消费侧可用（见 wfe.AggregateWFE）"

    # ---- 区间（设计 §9.1 顶层「三段区间」；由各段实测首末 bar 回显，非声明值） ----
    def _period(seg_name: str) -> dict[str, Any] | None:
        seg = segments.get(seg_name)
        if not isinstance(seg, dict):
            return None
        start, end = seg.get("start_date"), seg.get("end_date")
        if start is None or end is None:
            return None
        return {"start": start, "end": end}

    periods = {name: _period(name) for name in SEGMENT_ORDER}

    # ---- 年化因子上提到顶层（设计 §9.1 ``annualization_factor``） ----
    try:
        annualization_factor: float | None = float(resolve_annualization(ctx.timeframe).factor)
        annualization_factor_status = MetricStatus.COMPLETED.value
    except Exception as exc:  # noqa: BLE001
        annualization_factor = None
        annualization_factor_status = MetricStatus.FAILED.value
        warnings.append(f"顶层年化因子解析失败（timeframe={ctx.timeframe!r}）：{exc}")

    statistical = {
        "trial_count_status": MetricStatus.NOT_PERFORMED.value,
        "trial_count_reason": PHASE2_SCOPE,
        "trial_count_note": "权威来源未裁定（设计 §24 Q9 / D8）",
        **{k: None for k in ("configured_trials", "executed_trials", "valid_trials",
                             "selected_trials", "failed_trials", "rejected_trials")},
        "dsr_status": MetricStatus.NOT_PERFORMED.value,
        "dsr_reason": PHASE2_SCOPE,
        "dsr": None,
    }

    payload: dict[str, Any] = {
        "evaluation_schema_version": EVALUATION_SCHEMA_VERSION,
        "metric_method_version": METRIC_METHOD_VERSION,
        "generated_at": utils.utc_now_iso(),
        # ---- 身份与版本锚 ----
        "experiment_id": ctx.experiment_id,
        # 设计 §9.2「空值策略」：可空字段必须同时携带 <field>_status，
        # 否则「无状态空值」不可区分「尚未提供」与「已提供但为空」。
        "experiment_id_status": (
            MetricStatus.COMPLETED.value
            if ctx.experiment_id
            else MetricStatus.NOT_PERFORMED.value
        ),
        "strategy_version": ctx.strategy_version,
        "data_version": ctx.data_version,
        "configuration_version": ctx.configuration_version,
        "code_version": ctx.code_version,
        "code_version_scope": list(ctx.code_version_scope or ()),
        "random_seed": random_seed,
        "stochastic_components": [],
        "reproducibility_status": reproducibility_status,
        "reproducibility_tolerance": REPRO_TOLERANCE,
        # ---- 相位与层级 ----
        "phase": ctx.phase,
        # 协议 §4 的 evaluation_tier：取值只能是 PROTOCOL_EVALUATION_TIERS ∪ {None}。
        # 未声明 -> null + NOT_PERFORMED（**不**用内部层级名代填；C1 裁定）。
        "evaluation_tier": ctx.evaluation_tier if ctx.evaluation_tier else None,
        "evaluation_tier_status": (
            MetricStatus.COMPLETED.value
            if ctx.evaluation_tier
            else PROTOCOL_EVALUATION_TIER_STATUS
        ),
        "evaluation_tier_vocabulary": list(PROTOCOL_EVALUATION_TIERS),
        "evaluation_tier_note": PROTOCOL_EVALUATION_TIER_NOTE,
        # ---- 内部层级（**不是**协议 evaluation_tier；独立字段，便于审计能力边界）----
        "internal_metric_tier": ctx.internal_metric_tier,
        "internal_metric_tier_note": (
            f"内部实现层级（Phase 1 为 {INTERNAL_METRIC_TIER}），"
            "描述本阶段实现了哪一组评估组件。**与协议 §4 的 evaluation_tier 无关**，"
            "不得作为 evaluation_tier 的取值引用。"
        ),
        # ---- 区间 ----
        "timeframe": ctx.timeframe,
        "symbol": ctx.symbol,
        "year_days": YEAR_DAYS,
        "annualization_factor": annualization_factor,
        "annualization_factor_status": annualization_factor_status,
        "annualization_factor_source": "resolve_annualization(timeframe) = YEAR_DAYS / bar_interval_days",
        "is_train_period": periods.get("IS_Train"),
        "is_validate_period": periods.get("IS_Validate"),
        "oos_period": periods.get("OOS"),
        "oos_integrity_status": oos_integrity_status,
        "segments": segments,
        # ---- 汇总 ----
        "evaluation_status": rollup_status(all_statuses),
        "metric_status_counts": _rollup_status_counts(segments),
        "ratification_summary": _rollup_ratification(segments),
        "warnings": warnings,
        "failure_reason": failure_reason,
        "failure_conditions": conditions,
        "invalidation_flags": list(invalidation_flags or []),
        # ---- 方法论 ----
        "metric_methods": metric_methods_documentation(),
        "sortino_mar": DEFAULT_SORTINO_MAR,
        "sortino_mar_status": SORTINO_MAR_STATUS,
        # ---- Phase 2 预留 ----
        "statistical": statistical,
        "robustness": robustness,
        "evidence_assessment_status": MetricStatus.NOT_PERFORMED.value,
        "evidence_assessment_reason": PHASE2_SCOPE,
        # ---- 环境 ----
        "env": utils.env_fingerprint(),
    }
    return payload
