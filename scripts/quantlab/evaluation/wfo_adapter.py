"""WFO 兼容适配器（**只读**桥接层）。

授权 §15 的硬约束：``walk_forward.py`` 的**成功路径必须数值不变**，
唯一允许的行为改动是失败路径的 ``NaN -> None + status``。
因此本模块**不修改也不重写** WFO：它只在 WFO **已经产出**的产物上做只读消费。

三个接口（授权 §19 要求显式给出）::

    WFO 引擎  ──(产物 json/csv)──>  wfo_adapter  ──>  WFE 聚合(wfe.py)
                                                 └──>  段身份与计数
                                                 └──>  规范评估引擎(engine.py)  ← 需要额外导出

**必须上报的能力边界（授权 §22「遇到歧义即停止并上报」）**：
    ``walk_forward_*.json`` 的窗口记录只保存 **5 个标量**，
    **不保存** equity 曲线 / returns 序列 / 逐笔明细
    （见 ``walk_forward.py:run_backtest`` 的返回字典与
    ``walk_forward.py`` 窗口记录的 ``is_metrics`` 键投影）。

    因此 **Phase 1 无法对已有 WFO 窗口重算完整规范指标** ——
    这不是实现缺陷，而是**既有产物信息量的客观边界**。
    本模块如实返回 ``WFO_REEVALUATION_REQUIRES_WINDOW_INPUT_EXPORT``，
    **不**用任何假设曲线「凑」出指标。
"""

from __future__ import annotations

from typing import Any

from .contracts import EvaluationContext, EvaluationInput
from .engine import evaluate_segment
from .metrics import PHASE1_METRICS, SUPPORTING_METRICS
from .status import MetricStatus, ReasonCode
from .wfe import aggregate_wfe

__all__ = [
    "WFO_REEVALUATION_BLOCKED_REASON",
    "WINDOW_INPUT_EXPORT_SCHEMA",
    "wfo_window_export_spec",
    "wfo_wfe_block",
    "wfo_window_identity",
    "wfo_summary",
    "wfo_reevaluation_capability",
    "evaluate_wfo_window_export",
]

#: 无法重算的受控理由码
WFO_REEVALUATION_BLOCKED_REASON = "WFO_REEVALUATION_REQUIRES_WINDOW_INPUT_EXPORT"

#: 若未来要对 WFO 窗口做**完整**规范评估，窗口产物必须额外携带的字段。
#: （Phase 1 **不**实现该导出，因为默认改动 WFO 产物超出授权 §15；
#: 此处只登记契约，供 Phase 2 授权后实现。）
WINDOW_INPUT_EXPORT_SCHEMA: dict[str, str] = {
    "window_id": "str",
    "segment": "IS_Train | IS_Validate | OOS | Full_Sample",
    "timeframe": "str",
    "starting_capital": "float (显式初始资金，**禁止**由 equity[0] 反推)",
    "equity": "list[float]  (bar 频权益曲线，长度 == index)",
    "returns": "list[float]  (bar 频收益，长度 == index)",
    "index": "list[str]    (ISO8601 UTC，单调递增、无重复)",
    "trades": "list[dict]   (逐笔明细；至少含 PnL/Status；PnL 已扣费)",
    "fees_rate": "float | null",
    "slippage_rate": "float | null",
    "engine": "str",
    "engine_version": "str",
}


def wfo_window_export_spec() -> dict[str, Any]:
    """窗口输入导出的契约说明（文档化，非实现）。"""
    return {
        "implemented": False,
        "reason": WFO_REEVALUATION_BLOCKED_REASON,
        "schema": dict(WINDOW_INPUT_EXPORT_SCHEMA),
        "note": (
            "Phase 1 未实现该导出。默认改动 WFO 产物超出授权 §15"
            "（成功路径必须数值不变）；本契约供 Phase 2 获授权后实现。"
        ),
    }


# ======================================================================
# 只读消费：WFE 聚合
# ======================================================================


def wfo_wfe_block(payload: dict[str, Any]) -> dict[str, Any]:
    """由 WFO payload 生成**完整** WFE 块（补齐 ``wfe_distribution`` 与
    ``wfe_status_counts``，审计 §10 认定缺失的两项）。

    **不重算** WFE：直接消费窗口里已有的 ``wfe`` / ``wfe_status``。
    """
    thr = (payload.get("wfe_config") or {}).get("denominator_min_abs_sharpe")
    block = aggregate_wfe(payload.get("windows") or [], denominator_min_abs_sharpe=thr)

    # 与既有 agg 的一致性核对（只读比较，不修改）
    agg = payload.get("aggregate") or {}
    checks: dict[str, Any] = {}
    for k in ("wfe_mean", "wfe_median", "wfe_min", "wfe_max"):
        old, new = agg.get(k), block.get(k)
        checks[k] = {
            "existing_aggregate": old,
            "adapter_value": new,
            "match": _num_match(old, new),
        }
    checks["wfe_valid_count"] = {
        "existing_aggregate": agg.get("wfe_valid_count"),
        "adapter_value": block.get("wfe_valid_count"),
        "match": agg.get("wfe_valid_count") == block.get("wfe_valid_count"),
    }
    checks["wfe_unstable_count"] = {
        "existing_aggregate": agg.get("wfe_unstable_count"),
        "adapter_value": block.get("wfe_unstable_count"),
        "match": agg.get("wfe_unstable_count") == block.get("wfe_unstable_count"),
    }
    block["consistency_vs_existing_aggregate"] = checks
    block["all_consistent"] = all(v["match"] for v in checks.values())
    return block


def _num_match(a: Any, b: Any) -> bool:
    import math

    if a is None and b is None:
        return True
    try:
        fa, fb = float(a), float(b)
    except Exception:
        return False
    if not (math.isfinite(fa) and math.isfinite(fb)):
        return False
    return math.isclose(fa, fb, rel_tol=1e-12, abs_tol=1e-15)


# ======================================================================
# 只读消费：段身份
# ======================================================================


def wfo_window_identity(window: dict[str, Any]) -> dict[str, Any]:
    """从窗口记录提取**段身份**（授权 §14：输出必须保留段身份）。

    ``observations`` 取 ``is_bars`` / ``oos_bars``；
    ``trade_count`` 取历史指标里的 ``trades``（**标注为导入值**）。
    """
    out: dict[str, Any] = {
        "window_id": window.get("window_id"),
        "method": window.get("method"),
        "status": window.get("status"),
        "wfe": window.get("wfe"),
        "wfe_status": window.get("wfe_status"),
        "oos_touched_for_selection": window.get("oos_touched_for_selection"),
        "parameters_locked": window.get("parameters_locked"),
    }
    for seg, bars_key, met_key in (
        ("IS_Train", "is_bars", "is_metrics"),
        ("OOS", "oos_bars", "oos_metrics"),
    ):
        rng = window.get("is") if seg == "IS_Train" else window.get("oos")
        m = window.get(met_key) or {}
        out[seg] = {
            "segment": seg,
            "start_date": (rng or {}).get("start"),
            "end_date": (rng or {}).get("end"),
            "observations": window.get(bars_key),
            "trade_count": {
                "value": m.get("trades"),
                "provenance": "IMPORTED_FROM_HISTORICAL_ARTIFACT",
            },
            "sharpe": {
                "value": m.get("sharpe"),
                "provenance": "IMPORTED_FROM_HISTORICAL_ARTIFACT",
            },
        }
    return out


def wfo_summary(payload: dict[str, Any]) -> dict[str, Any]:
    """WFO payload 的只读摘要：段身份 + WFE 块 + 泄漏审计 + 重算能力。"""
    windows = payload.get("windows") or []
    return {
        "engine": payload.get("engine"),
        "engine_note": payload.get("engine_note"),
        "symbol": payload.get("symbol"),
        "timeframe": payload.get("timeframe"),
        "method": payload.get("method"),
        "data_version": payload.get("data_version"),
        "config_hash": payload.get("config_hash"),
        "boundary_semantics": payload.get("boundary_semantics"),
        "n_windows": len(windows),
        "wfe": wfo_wfe_block(payload),
        "windows": [wfo_window_identity(w) for w in windows],
        "leakage_audit": payload.get("leakage_audit"),
        "is_train_boundary": payload.get("is_train_boundary"),
        "reevaluation": wfo_reevaluation_capability(payload),
    }


def wfo_reevaluation_capability(payload: dict[str, Any]) -> dict[str, Any]:
    """如实回答：能否用规范引擎对**已有** WFO 窗口重算完整指标？

    检查窗口记录里是否存在 ``equity`` / ``returns`` / ``trades`` 任一字段。
    历史与当前产物都**没有**，故返回 ``can_reevaluate=False``。
    """
    windows = payload.get("windows") or []
    required = ("equity", "returns", "trades")
    have = {}
    for f in required:
        have[f] = any(isinstance(w.get(f), (list, dict)) and w.get(f) for w in windows)
    can = all(have.values()) and len(windows) > 0
    return {
        "can_reevaluate": bool(can),
        "present_inputs": have,
        "required_inputs": list(required),
        "status": (
            MetricStatus.COMPLETED.value if can else MetricStatus.NOT_PERFORMED.value
        ),
        "reason": None if can else WFO_REEVALUATION_BLOCKED_REASON,
        "phase1_note": (
            "既有 WFO 产物只含 5 个标量指标，不含 equity/returns/trades。"
            "故 Phase 1 **无法**重算完整规范指标，且**拒绝**用假设曲线伪造。"
            "完整重算需 WFO 额外导出窗口输入（见 wfo_window_export_spec()），"
            "该导出超出授权 §15，未实现。"
        ),
    }


# ======================================================================
# 可选：对「已导出窗口输入」执行规范评估
# ======================================================================


def evaluate_wfo_window_export(
    export: dict[str, Any],
    ctx: EvaluationContext,
    *,
    metric_set: tuple[str, ...] = PHASE1_METRICS + SUPPORTING_METRICS,
) -> dict[str, Any]:
    """对**符合** ``WINDOW_INPUT_EXPORT_SCHEMA`` 的窗口导出执行规范评估。

    若导出缺少必需字段 -> 返回 ``NOT_PERFORMED`` + 受控理由，
    **不**尝试用部分数据凑结果。
    """
    import pandas as pd

    missing = [k for k in ("index", "equity", "returns", "starting_capital", "segment")
               if k not in export or export.get(k) is None]
    if missing:
        return {
            "segment": export.get("segment"),
            "evaluation_status": MetricStatus.NOT_PERFORMED.value,
            "failure_reason": f"{ReasonCode.INVALID_INPUT.value}: 导出缺少 {missing}",
            "metrics": {},
        }

    idx = pd.DatetimeIndex(pd.to_datetime(list(export["index"]), utc=True))
    equity = pd.Series([float(v) for v in export["equity"]], index=idx, name="equity")
    returns = pd.Series([float(v) for v in export["returns"]], index=idx, name="returns")

    trades = export.get("trades")
    trades_df = pd.DataFrame(trades) if trades else None

    inp = EvaluationInput(
        equity=equity,
        returns=returns,
        starting_capital=float(export["starting_capital"]),
        segment=str(export["segment"]),
        trades=trades_df,
        timeframe=export.get("timeframe") or ctx.timeframe,
        fees_rate=export.get("fees_rate"),
        slippage_rate=export.get("slippage_rate"),
    )
    return evaluate_segment(inp, ctx, metric_set)
