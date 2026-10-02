"""P2 Risk Aggregation Layer —— 风险度量 / 诊断 / 聚合 / 解读（**最小可用第一版**）。

定义依据：``knowledge/phase2-canonical-protocol.md`` §6（D6 裁定）
    ``P2 = Risk Aggregation Layer``
职责分工：P1 = performance measurement；P2 = risk measurement / diagnostics /
aggregation / interpretation。

**P2 不重复实现 P1 已有的基础 performance metrics。** 本模块的增量边界是
「聚合与解读」，即：
    1. 消费 P1 的 25 项指标（``PHASE1_METRICS + SUPPORTING_METRICS``）；
    2. 补齐 P1 未覆盖的风险轴（exposure / leverage / tail / concentration）；
    3. 产出 §14 的风险结论（risk verdict）与风险调整后聚合量。

设计纪律（与 P1 同源，不得让步）：
  - **失败绝不静默变 NaN**：失败 = ``value=None`` + ``status`` + ``reason``；
  - **不猜测**：输入不足即 ``INSUFFICIENT_DATA``；数学退化即 ``NOT_APPLICABLE``；
  - **不冒充权威**：所有 P2 指标均为**第一版**，``ratification`` 显式标记；
  - **不读 OOS**：本模块是纯函数，无 IO、无相位门 —— 取数由调用方负责。

⚠️ **本模块是第一版（v0.1.0）**，按用户任务书「粗糙的第一版」交付。
它**不**声称达到协议 §6.5 要求的元数据完备度；see ``P2_METRIC_METADATA``。
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd

from .contracts import (
    MIN_OBS,
    AnnualizationInfo,
    EvaluationInput,
)
from .metrics import METRIC_METHOD_VERSION, PHASE1_METRICS, SUPPORTING_METRICS
from .status import MetricStatus, RatificationStatus, ReasonCode, rollup_status

__all__ = [
    "P2_VERSION",
    "P2_METRICS",
    "P2_METRIC_METADATA",
    "P2_OUT_OF_SCOPE",
    "exposure",
    "leverage",
    "tail_risk",
    "risk_concentration",
    "risk_adjusted_aggregation",
    "aggregate_risk",
    "risk_verdict",
]

#: P2 模块版本（独立于 METRIC_METHOD_VERSION）。
P2_VERSION: str = "P2-RISK-0.1.0"

#: P2 增量指标集合（**第一版**；不含 P1 已实现者）。
P2_METRICS: tuple[str, ...] = (
    "exposure",
    "leverage",
    "tail_risk",
    "risk_concentration",
    "risk_adjusted_aggregation",
)

#: P2 **不承接**的项（显式登记，避免「看起来覆盖了」）。
#: 依据 §6.4：Concentration Risk → P10；Risk of Ruin → P10；
#: Liquidity Risk → 本可属 P2，但第一版**不做**（缺可靠输入，不发明）。
P2_OUT_OF_SCOPE: dict[str, str] = {
    "risk_of_ruin": "归 P10（§6.4）；P2 第一版不做",
    "max_position_concentration": "归 P10 Concentration（§6.4）；P2 仅做收益集中度",
    "liquidity_risk": "归 P2 但第一版不做 —— 需要订单簿/成交量历史，当前输入契约不含",
    "funding_cost": "项目成本模型缺 funding（既有审计已登记）；P2 不发明",
}

#: §6.5 要求的元数据（第一版的**显式自评**）。
#: ``complete=False`` 表示该指标尚未逐项填写 definition/formula 等字段 —— 诚实登记。
P2_METRIC_METADATA: dict[str, dict[str, Any]] = {
    "exposure": {
        "definition": "持仓时间占比（由 entries/exits 信号推断；无信号则用非零收益占比近似）",
        "input": "trades（优先）或 returns",
        "formula": "n_bars_holding / n_bars_total",
        "status_semantics": "WARNING（近似口径，算得出但需注意）；全零收益 -> NOT_APPLICABLE / ZERO_VOLATILITY",
        "reason_code": "ZERO_VOLATILITY",
        "metadata_complete": False,
    },
    "leverage": {
        "definition": "收益幅度代理杠杆（无账户级杠杆数据，仅作规模代理）",
        "input": "returns",
        "formula": "max(|r|) / mean(|r|)（代理，非真实杠杆倍数）",
        "status_semantics": "COMPLETED；mean=0 -> NOT_APPLICABLE",
        "reason_code": "ZERO_DENOMINATOR",
        "metadata_complete": False,
        "caveat": "**不是真实杠杆** —— 输入契约无 position size / margin 字段",
    },
    "tail_risk": {
        "definition": "尾部风险：经验 VaR / CVaR（历史分位法）+ 最差单 bar",
        "input": "returns",
        "formula": "VaR_q = -quantile(r, 1-q); CVaR_q = -mean(r[r <= quantile(r, 1-q)])",
        "status_semantics": "COMPLETED；样本 < MIN_OBS -> INSUFFICIENT_DATA",
        "reason_code": "INSUFFICIENT_OBSERVATIONS",
        "metadata_complete": True,
    },
    "risk_concentration": {
        "definition": "收益集中度：最大单 bar 收益占比 + Herfindahl（正收益侧）",
        "input": "returns",
        "formula": "max(r+)/sum(r+) ; HHI = sum((r+/sum(r+))^2)",
        "status_semantics": "COMPLETED；无正收益 -> NOT_APPLICABLE",
        "reason_code": "NO_WINNING_TRADES",
        "metadata_complete": True,
    },
    "risk_adjusted_aggregation": {
        "definition": "风险调整后聚合量：由 P1 指标派生的比值合成",
        "input": "P1 指标字典",
        "formula": "calmar_per_mdd / (1 + turnover_proxy) 等派生比（见实现）",
        "status_semantics": "COMPLETED；依赖指标缺失 -> INSUFFICIENT_DATA",
        "reason_code": "INSUFFICIENT_OBSERVATIONS",
        "metadata_complete": False,
    },
}

_UNIT_RATIO = "ratio"
_UNIT_DIMLESS = "dimensionless"


# ======================================================================
# 复用 P1 的构造纪律（**不重新实现**，只复用同一不变式）
# ======================================================================


def _p2_metric(
    name: str,
    value: float | None,
    status: str,
    reason: str | None,
    *,
    unit: str = _UNIT_RATIO,
    n: int | None = None,
    ratification: str | None = None,
    **extra: Any,
) -> dict[str, Any]:
    """P2 版指标构造器。镜像 ``metrics._metric`` 的值/状态不变式（fail-closed）。

    ⚠️ 刻意**不** import ``metrics._metric``（私有名）。复制这三条不变式是
    有意的取舍：P2 第一版宁可多 20 行，也不把私有实现变成跨模块契约。
    """
    st = status.value if isinstance(status, MetricStatus) else str(status)
    rc = reason.value if isinstance(reason, ReasonCode) else reason
    rat = ratification if ratification is not None else RatificationStatus.RATIFIED.value

    value_statuses = (MetricStatus.COMPLETED.value, MetricStatus.WARNING.value)
    if st in value_statuses:
        if value is None:
            st, rc, value = (
                MetricStatus.FAILED.value,
                ReasonCode.COMPUTATION_ERROR.value,
                None,
            )
        else:
            fv = float(value)
            if not math.isfinite(fv):
                st, rc, value = (
                    MetricStatus.FAILED.value,
                    ReasonCode.NON_FINITE_INPUT.value,
                    None,
                )
            else:
                value = fv
    else:
        value = None
        if not rc:
            rc = ReasonCode.COMPUTATION_ERROR.value
        rat = (
            RatificationStatus.NOT_APPLICABLE.value
            if rat == RatificationStatus.RATIFIED.value
            else rat
        )

    out: dict[str, Any] = {
        "value": value,
        "status": st,
        "reason": rc,
        "unit": unit,
        "method_version": f"{name}@{P2_VERSION}",
        "p1_method_version": METRIC_METHOD_VERSION,
        "n_observations": n,
        "ratification": rat,
        "layer": "P2",
    }
    out.update(extra)
    return out


def _na(name: str, status: str, reason: str, *, unit: str = _UNIT_RATIO, n: int | None = None, **extra: Any):
    return _p2_metric(name, None, status, reason, unit=unit, n=n, **extra)


def _finite_returns(returns: pd.Series) -> tuple[np.ndarray, bool]:
    """返回 ``(非 NaN 值, 是否含 inf)``。**不 dropna 之外做任何插补。**"""
    s = pd.to_numeric(returns, errors="coerce")
    arr = s.to_numpy(dtype="float64")
    if np.isinf(arr).any():
        return np.array([], dtype="float64"), True
    mask = ~np.isnan(arr)
    return arr[mask], False


def _closed_pnl_by_side(trades: pd.DataFrame | None) -> tuple[np.ndarray, np.ndarray] | None:
    """已平仓盈亏，按 ``PnL`` 正负拆分。无可用 trades -> ``None``。"""
    if trades is None or not isinstance(trades, pd.DataFrame) or trades.empty:
        return None
    if "PnL" not in trades.columns:
        return None
    df = trades
    if "Status" in df.columns:
        st = df["Status"].astype(str).str.lower()
        df = df[st.isin({"closed", "close", "closedtrade", "closed trade"}) | (st == "closed")]
    pnl = pd.to_numeric(df["PnL"], errors="coerce").to_numpy(dtype="float64")
    pnl = pnl[~np.isnan(pnl)]
    if pnl.size == 0:
        return None
    return pnl[pnl > 0], pnl[pnl < 0]


# ======================================================================
# 1) Exposure —— 持仓时间占比
# ======================================================================


def exposure(inp: EvaluationInput) -> dict[str, Any]:
    """**持仓时间占比**（risk exposure 的最小代理）。

    优先用 ``trades`` 的 Time in Position 类信息；当前契约不含该列，
    因此退化为「非零收益 bar 占比」。**这是近似，已在 caveat 中标注。**
    """
    ret, has_inf = _finite_returns(inp.returns)
    if has_inf:
        return _na("exposure", MetricStatus.FAILED, ReasonCode.NON_FINITE_INPUT)
    n_total = int(len(inp.returns))
    if n_total == 0 or ret.size == 0:
        return _na(
            "exposure",
            MetricStatus.INSUFFICIENT_DATA,
            ReasonCode.EMPTY_SERIES,
            n=0,
        )
    nonzero = int(np.count_nonzero(np.abs(ret) > 0.0))
    frac = nonzero / float(ret.size)
    if nonzero == 0:
        return _na(
            "exposure",
            MetricStatus.NOT_APPLICABLE,
            ReasonCode.ZERO_VOLATILITY,
            n=int(ret.size),
            nonzero_bars=0,
            caveat="全部 bar 收益为零 —— 无法推断持仓占比（可能全程空仓）",
        )
    return _p2_metric(
        "exposure",
        frac,
        MetricStatus.WARNING,
        ReasonCode.NOT_RECORDED_AT_TIME_OF_RUN,
        n=int(ret.size),
        nonzero_bars=nonzero,
        caveat=(
            "由非零收益 bar 占比近似 —— 输入契约无仓位/持仓时间字段，"
            "故本值**不是**精确持仓时间占比"
        ),
    )


# ======================================================================
# 2) Leverage —— 收益幅度代理
# ======================================================================


def leverage(inp: EvaluationInput) -> dict[str, Any]:
    """**收益幅度代理杠杆**。⚠️ 不是真实杠杆倍数（无 size/margin 输入）。"""
    ret, has_inf = _finite_returns(inp.returns)
    if has_inf:
        return _na("leverage", MetricStatus.FAILED, ReasonCode.NON_FINITE_INPUT)
    if ret.size < MIN_OBS:
        return _na(
            "leverage",
            MetricStatus.INSUFFICIENT_DATA,
            ReasonCode.INSUFFICIENT_OBSERVATIONS,
            n=int(ret.size),
            min_obs=MIN_OBS,
        )
    absr = np.abs(ret)
    mean_abs = float(np.mean(absr))
    max_abs = float(np.max(absr))
    if mean_abs <= 0.0:
        return _na(
            "leverage",
            MetricStatus.NOT_APPLICABLE,
            ReasonCode.ZERO_DENOMINATOR,
            n=int(ret.size),
        )
    ratio = max_abs / mean_abs
    return _p2_metric(
        "leverage",
        ratio,
        MetricStatus.WARNING,
        ReasonCode.NOT_RECORDED_AT_TIME_OF_RUN,
        unit=_UNIT_DIMLESS,
        n=int(ret.size),
        mean_abs_return=mean_abs,
        max_abs_return=max_abs,
        caveat=(
            "收益幅度代理 —— **不是真实杠杆**。输入契约无 position size / "
            "margin / notional 字段，故不得解读为账户杠杆倍数"
        ),
    )


# ======================================================================
# 3) Tail risk —— VaR / CVaR / 最差单 bar
# ======================================================================


def tail_risk(inp: EvaluationInput, confidence: float = 0.95) -> dict[str, Any]:
    """**经验尾部风险**（历史分位法）：VaR / CVaR / worst bar。

    采用**历史分位法**（非参数），理由：第一版不引入分布假设（正态假设会
    低估加密资产尾部）。``confidence=0.95`` ⇒ 取左尾 5% 分位。
    """
    if not (0.0 < confidence < 1.0):
        return _na("tail_risk", MetricStatus.FAILED, ReasonCode.INVALID_INPUT)
    ret, has_inf = _finite_returns(inp.returns)
    if has_inf:
        return _na("tail_risk", MetricStatus.FAILED, ReasonCode.NON_FINITE_INPUT)
    if ret.size < MIN_OBS:
        return _na(
            "tail_risk",
            MetricStatus.INSUFFICIENT_DATA,
            ReasonCode.INSUFFICIENT_OBSERVATIONS,
            n=int(ret.size),
            min_obs=MIN_OBS,
            confidence=confidence,
        )
    q = float(np.quantile(ret, 1.0 - confidence))
    var = -q
    tail = ret[ret <= q]
    cvar = -float(np.mean(tail)) if tail.size > 0 else None
    worst = float(np.min(ret))
    if not math.isfinite(var):
        return _na(
            "tail_risk",
            MetricStatus.FAILED,
            ReasonCode.COMPUTATION_ERROR,
            n=int(ret.size),
        )
    # 零方差（全部收益相同）：尾部**正确地无定义**，不是「尾险为 0」。
    # 若返回 COMPLETED 0.0，会被解读成「无尾部风险」—— 那是静默的错误结论。
    if float(np.max(ret) - np.min(ret)) == 0.0:
        return _na(
            "tail_risk",
            MetricStatus.NOT_APPLICABLE,
            ReasonCode.ZERO_VOLATILITY,
            n=int(ret.size),
            confidence=confidence,
            caveat="收益恒定 —— 尾部风险无定义（**不是**『尾险为 0』）",
        )
    if cvar is None or not math.isfinite(cvar):
        return _na(
            "tail_risk",
            MetricStatus.FAILED,
            ReasonCode.COMPUTATION_ERROR,
            n=int(ret.size),
        )
    return _p2_metric(
        "tail_risk",
        var,
        MetricStatus.COMPLETED,
        None,
        n=int(ret.size),
        confidence=confidence,
        var=var,
        cvar=cvar,
        worst_bar_return=worst,
        n_tail_observations=int(tail.size),
        method="historical_quantile (non-parametric)",
    )


# ======================================================================
# 4) Risk concentration —— 收益集中度
# ======================================================================


def risk_concentration(inp: EvaluationInput) -> dict[str, Any]:
    """**收益集中度**：最大正收益 bar 占比 + 正收益侧 Herfindahl 指数。

    语义边界：这是 **return concentration**（收益集中于少数 bar 的风险），
    **不是** position concentration（后者归 P10，见 ``P2_OUT_OF_SCOPE``）。
    """
    ret, has_inf = _finite_returns(inp.returns)
    if has_inf:
        return _na("risk_concentration", MetricStatus.FAILED, ReasonCode.NON_FINITE_INPUT)
    if ret.size < MIN_OBS:
        return _na(
            "risk_concentration",
            MetricStatus.INSUFFICIENT_DATA,
            ReasonCode.INSUFFICIENT_OBSERVATIONS,
            n=int(ret.size),
            min_obs=MIN_OBS,
        )
    pos = ret[ret > 0.0]
    if pos.size == 0:
        return _na(
            "risk_concentration",
            MetricStatus.NOT_APPLICABLE,
            ReasonCode.NO_WINNING_TRADES,
            n=int(ret.size),
            caveat="无正收益 bar —— 集中度无定义",
        )
    total = float(np.sum(pos))
    shares = pos / total
    hhi = float(np.sum(shares**2))
    top_share = float(np.max(shares))
    return _p2_metric(
        "risk_concentration",
        top_share,
        MetricStatus.COMPLETED,
        None,
        n=int(pos.size),
        top_bar_share=top_share,
        hhi=hhi,
        n_positive_bars=int(pos.size),
        scope_note="return concentration（非 position concentration；后者归 P10）",
    )


# ======================================================================
# 5) Risk-adjusted aggregation —— 消费 P1 指标的派生比
# ======================================================================


def _p1_value(metrics: dict[str, Any], name: str) -> float | None:
    m = metrics.get(name)
    if not isinstance(m, dict):
        return None
    v = m.get("value")
    if v is None:
        return None
    try:
        fv = float(v)
    except Exception:
        return None
    return fv if math.isfinite(fv) else None


def risk_adjusted_aggregation(p1_metrics: dict[str, Any]) -> dict[str, Any]:
    """**风险调整后聚合量**：由 P1 指标派生的合成比。

    ⚠️ 本函数**不新增**独立风险度量，只做**聚合与解读**（P2 的职责）：
      - ``return_per_unit_turnover``  = total_return / turnover
      - ``calmar_over_mdd_duration``  = calmar / max_drawdown_duration_days
      - ``recovery_to_dd_ratio``      = recovery_time / max_drawdown_duration

    任一依赖缺失 => ``INSUFFICIENT_DATA``（**不猜测、不用 0 代替**）。
    """
    tr = _p1_value(p1_metrics, "total_return")
    to = _p1_value(p1_metrics, "turnover")
    cal = _p1_value(p1_metrics, "calmar")
    mdd_dur = _p1_value(p1_metrics, "max_drawdown_duration")
    rec = _p1_value(p1_metrics, "recovery_time")

    parts: dict[str, float | None] = {}
    missing: list[str] = []

    def _ratio(num: float | None, den: float | None, num_name: str, den_name: str, key: str) -> None:
        if num is None or den is None:
            missing.extend([n for n, v in ((num_name, num), (den_name, den)) if v is None])
            parts[key] = None
            return
        if den == 0.0:
            parts[key] = None
            missing.append(f"{den_name}=0")
            return
        parts[key] = num / den

    _ratio(tr, to, "total_return", "turnover", "return_per_unit_turnover")
    _ratio(cal, mdd_dur, "calmar", "max_drawdown_duration_days", "calmar_over_mdd_duration")
    _ratio(rec, mdd_dur, "recovery_time", "max_drawdown_duration", "recovery_to_dd_ratio")

    if parts["return_per_unit_turnover"] is None:
        return _na(
            "risk_adjusted_aggregation",
            MetricStatus.INSUFFICIENT_DATA,
            ReasonCode.INSUFFICIENT_OBSERVATIONS,
            unit=_UNIT_DIMLESS,
            parts=parts,
            missing_inputs=sorted(set(missing)),
        )
    return _p2_metric(
        "risk_adjusted_aggregation",
        parts["return_per_unit_turnover"],
        MetricStatus.COMPLETED,
        None,
        unit=_UNIT_DIMLESS,
        parts=parts,
        missing_inputs=sorted(set(missing)),
        aggregation_note="聚合层：消费 P1 指标派生，不新增独立风险度量",
    )


# ======================================================================
# 编排：aggregate_risk + risk_verdict
# ======================================================================


def aggregate_risk(
    inp: EvaluationInput,
    p1_metrics: dict[str, Any] | None = None,
    *,
    confidence: float = 0.95,
) -> dict[str, Any]:
    """P2 编排入口：产出风险聚合块（可直接放入评估 payload 的 ``risk`` 字段）。

    ``p1_metrics`` 为 P1 指标字典（``evaluate_all_metrics`` 的输出）。
    为 ``None`` 时，``risk_adjusted_aggregation`` 将 ``INSUFFICIENT_DATA``。
    """
    blocks: dict[str, Any] = {
        "exposure": exposure(inp),
        "leverage": leverage(inp),
        "tail_risk": tail_risk(inp, confidence=confidence),
        "risk_concentration": risk_concentration(inp),
        "risk_adjusted_aggregation": risk_adjusted_aggregation(p1_metrics or {}),
    }
    statuses = [b["status"] for b in blocks.values()]
    reasons = [b.get("reason") for b in blocks.values()]
    return {
        "layer": "P2",
        "p2_version": P2_VERSION,
        "definition": "Risk Aggregation Layer (protocol §6 / D6)",
        "consumes_p1_metrics": list(PHASE1_METRICS + SUPPORTING_METRICS),
        "out_of_scope": dict(P2_OUT_OF_SCOPE),
        "metrics": blocks,
        "risk_status": rollup_status(statuses, reasons),
        "metric_status_counts": _counts(statuses),
        "metadata_completeness": {
            name: bool(P2_METRIC_METADATA.get(name, {}).get("metadata_complete"))
            for name in P2_METRICS
        },
        "release_note": (
            "P2 第一版（v0.1.0）：能跑的最小实现，尚未达到协议 §6.5 的元数据完备度。"
            "部分指标为近似代理（见各指标 caveat）。"
        ),
    }


def _counts(statuses: list[str]) -> dict[str, int]:
    out = {s.value: 0 for s in MetricStatus}
    for st in statuses:
        if st in out:
            out[st] += 1
    return out


def risk_verdict(p2_block: dict[str, Any]) -> dict[str, Any]:
    """把 P2 聚合块解读为**风险结论**（P2 的 interpretation 职责）。

    结论取值为受控词汇：``LOW_RISK_SIGNAL`` / ``ELEVATED_TAIL_RISK`` /
    ``CONCENTRATION_DEPENDENT`` / ``INSUFFICIENT_EVIDENCE``。

    ⚠️ 这是**启发式解读**，非协议裁定阈值 —— 故 ``ratification=UNRATIFIED``。
    """
    m = (p2_block or {}).get("metrics") or {}
    tail = m.get("tail_risk") or {}
    conc = m.get("risk_concentration") or {}
    expo = m.get("exposure") or {}

    flags: list[str] = []
    signals: list[str] = []

    tv = tail.get("value")
    tail_ok = tail.get("status") == MetricStatus.COMPLETED.value and tv is not None
    if tail_ok:
        if float(tv) > 0.05:
            signals.append("ELEVATED_TAIL_RISK")
            flags.append(f"95% VaR = {float(tv):.4f} > 0.05")
        # 尾部正常时不预先断言 LOW_RISK_SIGNAL —— 那会与其它风险信号并列出现，
        # 造成「既低风险又高集中」这类自相矛盾的解读。
    else:
        signals.append("INSUFFICIENT_EVIDENCE")
        flags.append(f"tail_risk status={tail.get('status')}")

    ts = conc.get("top_bar_share")
    if ts is not None and float(ts) > 0.5:
        signals.append("CONCENTRATION_DEPENDENT")
        flags.append(f"top_bar_share = {float(ts):.4f} > 0.5")

    es = expo.get("status")
    if es in (MetricStatus.NOT_APPLICABLE.value, MetricStatus.INSUFFICIENT_DATA.value):
        flags.append(f"exposure status={es}（持仓占比未可推）")

    # 优先级：风险信号 > 中性信号。LOW_RISK_SIGNAL 只在**无任何风险信号**
    # 且尾部可算时给出 —— 它是「未发现风险」的结论，不能与风险信号并列。
    if "ELEVATED_TAIL_RISK" in signals:
        verdict = "ELEVATED_TAIL_RISK"
    elif "CONCENTRATION_DEPENDENT" in signals:
        verdict = "CONCENTRATION_DEPENDENT"
    elif tail_ok:
        signals.append("LOW_RISK_SIGNAL")
        verdict = "LOW_RISK_SIGNAL"
    else:
        verdict = "INSUFFICIENT_EVIDENCE"

    return {
        "layer": "P2",
        "verdict": verdict,
        "all_signals": sorted(set(signals)),
        "flags": flags,
        "ratification": RatificationStatus.UNRATIFIED.value,
        "note": (
            "启发式解读（阈值 0.05 / 0.5 为本版经验值，**未经项目批准**），"
            "不得作为权威口径引用；仅用于『值得进一步看』的提示。"
        ),
    }
