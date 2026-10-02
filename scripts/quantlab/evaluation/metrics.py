"""Canonical metric engine —— **唯一权威的指标实现**。

铁律（授权 §12）：
    - **不得 import vectorbt**。只用 ``pandas`` / ``numpy`` / 标准库。
    - VectorBT 是**对账基准（reconciliation reference）**，不是权威实现。
    - 本模块是**纯函数**：无 IO、无全局状态、无随机。
      （Monte Carlo / 参数邻域 / 批量调用必须能安全复用它。）

输出形态（契约 §5.3）::

    {
      "value": <float|None>,
      "status": "COMPLETED" | ... ,
      "reason": <ReasonCode|None>,
      "unit": "ratio" | "days" | ...,
      "method_version": "<name>@1.0.0",
      "n_observations": <int|None>,
      ... 指标专属附加上下文
    }

不变式：``COMPLETED`` ⟺ ``value`` 为**有限浮点**；否则 ``value=null`` 且 ``reason`` 必填。
**任何情况下都不得输出 NaN / ±inf。**

口径来源（均为实测确认，见设计 §2.2 / §5）：
    - Sharpe = ``mean(r)/std(r, ddof=1) * sqrt(AF)``（与 VBT 差 7.1e-14）
    - MDD    = ``(equity / equity.cummax() - 1).min()``，**带符号（负）**（与 VBT 差 5.6e-16）
    - ``total_return = ending / starting_capital - 1``（**不是** ``eq[-1]/eq[0]-1``）
"""

from __future__ import annotations

import math
from typing import Any, Callable

import numpy as np
import pandas as pd

from .contracts import (
    DEFAULT_SORTINO_MAR,
    MIN_OBS,
    SORTINO_MAR_STATUS,
    YEAR_DAYS,
    EvaluationInput,
    AnnualizationInfo,
)
from .schema import METRIC_METHOD_VERSION as _MMV
from .status import (
    VALUE_STATUSES,
    MetricStatus,
    RatificationStatus,
    ReasonCode,
)

__all__ = [
    "METRIC_METHOD_VERSION",
    "PHASE1_METRICS",
    "SUPPORTING_METRICS",
    "TRADE_BASIS_CLOSED",
    "TRADE_BASIS_POSITIONS",
    "TRADE_BASES",
    "TRADE_BASIS_VBT_MAPPING",
    "metric_methods_documentation",
    "evaluate_all_metrics",
    "total_return",
    "cagr",
    "annualized_return",
    "volatility",
    "sharpe",
    "sortino",
    "max_drawdown",
    "max_drawdown_duration",
    "recovery_time",
    "calmar",
    "profit_factor",
    "win_rate",
    "average_win",
    "average_loss",
    "trade_count",
    "turnover",
    "transaction_costs",
    "drawdown_analysis",
]

METRIC_METHOD_VERSION: str = _MMV

#: Phase 1 的 17 个契约指标（授权 §10）。
PHASE1_METRICS: tuple[str, ...] = (
    "total_return",
    "cagr",
    "annualized_return",
    "volatility",
    "sharpe",
    "sortino",
    "max_drawdown",
    "max_drawdown_duration",
    "recovery_time",
    "calmar",
    "profit_factor",
    "win_rate",
    "average_win",
    "average_loss",
    "trade_count",
    "turnover",
    "transaction_costs",
)

#: 支撑性指标（零额外成本，且是 Phase 2 DSR / 分布分析的前置输入）。
SUPPORTING_METRICS: tuple[str, ...] = (
    "downside_deviation",
    "average_drawdown",
    "longest_underwater_period",
    "skewness",
    "kurtosis_excess",
    "kurtosis_raw",
    "worst_period_return",
    "best_period_return",
)

_UNIT_RATIO = "ratio"
_UNIT_DAYS = "days"
_UNIT_COUNT = "count"
_UNIT_QUOTE = "quote_currency"
_UNIT_DIMLESS = "dimensionless"

# ======================================================================
# 逐笔口径（Phase 1.5 补登 —— 此前**没有名字**，因此不可能被正确引用）
# ======================================================================
# 背景（实测，见 closure 报告 §10）：
#   VectorBT 的 ``pf.trades`` 把**未平仓**持仓也作为一条 trade record
#   （``Status == "Open"``），其 ``PnL`` 是**按末根 bar 市值计的未实现盈亏**。
#   因此：
#       pf.trades.count()      == 全部 records（含 Open）
#       pf.trades.win_rate()   == 以**全部 records**为分母（含 Open）
#   而本引擎 Phase 1 的 ``trade_count`` / ``win_rate`` 是**已平仓**口径。
#   两者在「样本末仍有持仓」时**必然不同**（实测 3 vs 4、1/3 vs 1/4）。
#
#   Phase 1 文档曾写「trade_count = closed_trades（与 VBT trades.count() 一致）」
#   —— 该等式**只在不含未平仓持仓时成立**，属于未标注条件的口径断言。
#   Phase 1.5 的处置：**不改变既有默认口径**（那会改动已发布语义），
#   而是把两种口径**显式命名**，使引用者必须选择、且选择被写进结果。
TRADE_BASIS_CLOSED = "closed"
TRADE_BASIS_POSITIONS = "positions"
TRADE_BASES: tuple[str, ...] = (TRADE_BASIS_CLOSED, TRADE_BASIS_POSITIONS)

#: 各口径与 VectorBT 的对应关系（写入输出，供对账与审计）
TRADE_BASIS_VBT_MAPPING: dict[str, str] = {
    TRADE_BASIS_CLOSED: "无对应 VBT 属性（VBT 无只算已平仓的计数口径）",
    TRADE_BASIS_POSITIONS: "pf.trades.count() / pf.trades.win_rate()",
}


def _validate_basis(basis: str) -> str:
    if basis not in TRADE_BASES:
        raise ValueError(f"未知 trade basis={basis!r}，可选 {TRADE_BASES}")
    return basis


# ======================================================================
# 构造与工具
# ======================================================================


def _mv(name: str) -> str:
    return f"{name}@{METRIC_METHOD_VERSION}"


def _metric(
    name: str,
    value: float | int | None,
    status: str,
    reason: str | None,
    *,
    unit: str,
    n: int | None = None,
    ratification: str | None = None,
    **extra: Any,
) -> dict[str, Any]:
    """统一构造指标结果，并**在构造处**强制不变式（fail-closed）。

    值/状态不变式（与 ``schema.validate_metric_result`` 一致）::

        status ∈ {COMPLETED, WARNING}  <=>  value 为**有限浮点**
        其余状态                        <=>  value 为 None 且 reason 必填

    ``WARNING`` 表示「**已算出**但需注意」，因此**保留数值**；
    约定未经批准这类警告由正交的 ``ratification`` 轴承载（见 ``status.ADVISORY_REASONS``）。
    """
    st = status.value if isinstance(status, MetricStatus) else str(status)
    rc = reason.value if isinstance(reason, ReasonCode) else reason
    rat = ratification if ratification is not None else RatificationStatus.RATIFIED.value

    if st in VALUE_STATUSES:
        if value is None:
            # 声明成功却没有值 -> 程序缺陷，绝不静默通过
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
        # 非取值状态必须 value=None 且 reason 存在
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
        "method_version": _mv(name),
        "n_observations": n,
        "ratification": rat,
    }
    out.update(extra)
    return out


def _na(
    name: str,
    status: str,
    reason: str,
    *,
    unit: str,
    n: int | None = None,
    **extra: Any,
) -> dict[str, Any]:
    return _metric(name, None, status, reason, unit=unit, n=n, **extra)


def _returns_array(returns: pd.Series) -> tuple[np.ndarray, int, bool]:
    """返回 ``(非 NaN 值, 被丢弃的 NaN 数, 是否含 inf)``。"""
    s = pd.to_numeric(returns, errors="coerce")
    arr = s.to_numpy(dtype="float64")
    inf = bool(np.isinf(arr).any())
    if inf:
        return np.array([], dtype="float64"), 0, True
    mask = ~np.isnan(arr)
    return arr[mask], int(len(arr) - int(mask.sum())), False


def _equity_array(equity: pd.Series) -> np.ndarray | None:
    s = pd.to_numeric(equity, errors="coerce")
    arr = s.to_numpy(dtype="float64")
    if np.isnan(arr).any() or np.isinf(arr).any():
        return None
    return arr


def _years_between(start: pd.Timestamp, end: pd.Timestamp) -> float:
    return float((end - start).total_seconds()) / (86400.0 * YEAR_DAYS)


def _closed_pnl(trades: pd.DataFrame | None) -> tuple[np.ndarray, dict[str, Any]]:
    """提取**已平仓**交易的 ``PnL`` 数组 + 口径计数。

    PnL 语义（实测）：``sum(PnL) == final - init`` → **PnL 已扣手续费**。
    因此**不得**再次扣费（授权 §14）。
    """
    info: dict[str, Any] = {
        "total_positions": 0,
        "closed_trades": 0,
        "open_trades": 0,
        "entries": 0,
        "exits": 0,
        "pnl_basis": "net_of_fees",
    }
    if trades is None or not isinstance(trades, pd.DataFrame):
        return np.array([], dtype="float64"), info

    info["total_positions"] = int(len(trades))
    if "PnL" not in trades.columns:
        return np.array([], dtype="float64"), info

    df = trades
    if "Status" in df.columns:
        closed_mask = df["Status"].astype(str).str.strip().str.lower() == "closed"
    else:
        closed_mask = pd.Series(True, index=df.index)

    info["closed_trades"] = int(closed_mask.sum())
    info["open_trades"] = int(len(df) - info["closed_trades"])
    # 每个 trade record = 一个持仓：entries = 全部记录；exits = 已平仓记录
    info["entries"] = int(len(df))
    info["exits"] = info["closed_trades"]
    if "Exit Timestamp" in df.columns:
        info["exits"] = int(pd.notna(df["Exit Timestamp"]).sum())

    pnl = pd.to_numeric(df.loc[closed_mask, "PnL"], errors="coerce")
    arr = pnl.to_numpy(dtype="float64")
    arr = arr[~np.isnan(arr)]
    return arr, info


def _trades_present_but_unusable(
    trades: pd.DataFrame | None, pnl: np.ndarray
) -> tuple[str, str] | None:
    """返回 ``(status, reason)``；``None`` 表示可用。"""
    if trades is None or not isinstance(trades, pd.DataFrame) or len(trades) == 0:
        return MetricStatus.INSUFFICIENT_DATA.value, ReasonCode.NO_TRADES.value
    if "PnL" not in trades.columns:
        return MetricStatus.FAILED.value, ReasonCode.MISSING_TRADE_COLUMN.value
    if len(pnl) == 0:
        return MetricStatus.INSUFFICIENT_DATA.value, ReasonCode.NO_TRADES.value
    return None


def _pnl_array(trades: pd.DataFrame | None, basis: str) -> tuple[np.ndarray, dict[str, Any]]:
    """按**显式口径**取 PnL 数组。

    - ``closed``    ：只取 ``Status.lower() == "closed"`` 的记录（Phase 1 既有口径）；
    - ``positions`` ：取**全部** trade records（含 ``Open``，其 PnL 为市值未实现盈亏），
                      与 VBT ``trades.win_rate()`` 一致。
    """
    _validate_basis(basis)
    closed_pnl, info = _closed_pnl(trades)
    if basis == TRADE_BASIS_CLOSED:
        return closed_pnl, info
    if trades is None or not isinstance(trades, pd.DataFrame) or len(trades) == 0:
        return np.array([], dtype="float64"), info
    if "PnL" not in trades.columns:
        return np.array([], dtype="float64"), info
    arr = pd.to_numeric(trades["PnL"], errors="coerce").to_numpy(dtype="float64")
    return arr[~np.isnan(arr)], info


# ======================================================================
# 回撤分析（max_drawdown / duration / recovery 的共同底座）
# ======================================================================


def drawdown_analysis(equity: pd.Series) -> dict[str, Any]:
    """权益曲线的完整回撤分析。**纯函数**。

    基准选择：**权益曲线（计价货币）**，不是收益率序列。理由：
      1. 复现 VBT ``max_drawdown()`` 逐位一致（差 5.6e-16）；
      2. 持续期/恢复期需要时间轴与运行峰值；
      3. 对不规则采样良定义。
    """
    arr = _equity_array(equity)
    if arr is None or len(arr) < 2:
        return {"ok": False, "reason": ReasonCode.INVALID_INPUT.value}

    idx = pd.DatetimeIndex(equity.index)
    eq = pd.Series(arr, index=idx)
    running_peak = eq.cummax()
    dd = eq / running_peak - 1.0

    mdd = float(dd.min())
    trough_ts = pd.Timestamp(dd.idxmin())
    peak_ts = pd.Timestamp(eq.loc[:trough_ts].idxmax())

    # ---- 回撤 episode 分解（用于 longest underwater / max-dd duration） ----
    uw = (dd < 0).to_numpy()
    episodes: list[dict[str, Any]] = []
    i, n = 0, len(uw)
    while i < n:
        if not uw[i]:
            i += 1
            continue
        j = i
        while j + 1 < n and uw[j + 1]:
            j += 1
        seg = dd.iloc[i : j + 1]
        ep_trough = int(i + int(np.argmin(seg.to_numpy())))
        ep_peak = int(i - 1)  # dd[i]<0 保证 i>=1，峰值在 i-1
        peak_value = float(eq.iloc[ep_peak])
        rec_pos: int | None = None
        for k in range(j + 1, n):
            if float(dd.iloc[k]) >= 0.0 and float(eq.iloc[k]) >= peak_value:
                rec_pos = k
                break
        episodes.append(
            {
                "peak_index": ep_peak,
                "peak_date": pd.Timestamp(eq.index[ep_peak]),
                "trough_index": ep_trough,
                "trough_date": pd.Timestamp(eq.index[ep_trough]),
                "end_index": j,
                "end_date": pd.Timestamp(eq.index[j]),
                "depth": float(dd.iloc[ep_trough]),
                "recovery_index": rec_pos,
                "recovery_date": pd.Timestamp(eq.index[rec_pos]) if rec_pos is not None else None,
                "recovered": rec_pos is not None,
            }
        )
        i = j + 1

    # 最深回撤所在 episode（即全局 mdd 所在）
    max_ep = None
    for ep in episodes:
        if max_ep is None or ep["depth"] < max_ep["depth"]:
            max_ep = ep

    md_duration_days: float | None = None
    rec_days: float | None = None
    recovered: bool | None = None
    if max_ep is not None:
        md_duration_days = float(
            (max_ep["trough_date"] - max_ep["peak_date"]).total_seconds() / 86400.0
        )
        recovered = bool(max_ep["recovered"])
        if recovered and max_ep["recovery_date"] is not None:
            rec_days = float(
                (max_ep["recovery_date"] - max_ep["trough_date"]).total_seconds() / 86400.0
            )

    # 最长水下期（peak -> recovery 或样本末）
    longest_days = 0.0
    longest_ep = None
    for ep in episodes:
        end = ep["recovery_date"] if ep["recovery_date"] is not None else ep["end_date"]
        if ep["recovery_date"] is None:
            end = pd.Timestamp(eq.index[-1])
        d = float((end - ep["peak_date"]).total_seconds() / 86400.0)
        if d > longest_days:
            longest_days = d
            longest_ep = ep

    avg_dd = float(dd[dd < 0].mean()) if (dd < 0).any() else 0.0

    return {
        "ok": True,
        "equity": eq,
        "drawdown": dd,
        "max_drawdown": mdd,
        "peak_date": peak_ts,
        "trough_date": trough_ts,
        "episodes": episodes,
        "n_episodes": len(episodes),
        "max_dd_episode": max_ep,
        "max_drawdown_duration_days": md_duration_days,
        "recovery_days": rec_days,
        "recovered_by_end_of_sample": recovered,
        "recovery_date": (max_ep or {}).get("recovery_date") if max_ep else None,
        "longest_underwater_days": longest_days,
        "longest_underwater_episode": longest_ep,
        "average_drawdown": avg_dd,
    }


# ======================================================================
# 1–6: 收益 / 波动 类
# ======================================================================


def total_return(inp: EvaluationInput) -> dict[str, Any]:
    """``ending_capital / starting_capital - 1``。

    授权 §13：分母**必须**是显式 ``starting_capital``，**不得**用 ``equity[0]``。
    """
    sc = float(inp.starting_capital)
    ec = inp.resolved_ending_capital()
    if not math.isfinite(sc) or sc <= 0:
        return _na(
            "total_return",
            MetricStatus.FAILED,
            ReasonCode.MISSING_STARTING_CAPITAL,
            unit=_UNIT_RATIO,
        )
    if not math.isfinite(ec):
        return _na("total_return", MetricStatus.FAILED, ReasonCode.NON_FINITE_INPUT, unit=_UNIT_RATIO)
    return _metric(
        "total_return",
        ec / sc - 1.0,
        MetricStatus.COMPLETED,
        None,
        unit=_UNIT_RATIO,
        n=inp.observations,
        starting_capital=sc,
        ending_capital=ec,
        denominator_source="explicit_starting_capital",
    )


def cagr(inp: EvaluationInput) -> dict[str, Any]:
    """**几何**年化复合增长率：``(ending/starting) ** (1/years) - 1``。

    ``years`` 取**实际观测跨度**（权益索引首末时间戳之差 / ``YEAR_DAYS=365``），
    **不是**由 bar 数推算的「每年多少根」——避免年化因子猜测。
    与 ``annualized_return`` **不是同一个定义**（授权 §7 强制区分）：

    ===================  ==================================  =========================
    指标                  定义                                 复利假设
    ===================  ==================================  =========================
    ``cagr``              ``(ec/sc)**(1/years) - 1``           几何复利，仅依赖首末权益
    ``annualized_return`` ``mean(bar_return) * AF``             算术外推，逐 bar 均值
    ===================  ==================================  =========================

    二者**不存在精确的等价点**，只在 ``r -> 0`` 的一阶极限下重合
    （``(1+r)^AF - 1 = r*AF + O(r^2 * AF)``）；在真实波动/复利序列上必然分叉，
    **不得互相替代引用**。
    """
    sc = float(inp.starting_capital)
    ec = inp.resolved_ending_capital()
    years = _years_between(inp.start_date, inp.end_date)
    if not math.isfinite(sc) or sc <= 0:
        return _na("cagr", MetricStatus.FAILED, ReasonCode.MISSING_STARTING_CAPITAL, unit=_UNIT_RATIO)
    if years <= 0:
        return _na(
            "cagr",
            MetricStatus.INSUFFICIENT_DATA,
            ReasonCode.NON_POSITIVE_DURATION,
            unit=_UNIT_RATIO,
            duration_years=years,
        )
    if not math.isfinite(ec) or ec <= 0:
        return _na(
            "cagr",
            MetricStatus.NOT_APPLICABLE,
            ReasonCode.NON_POSITIVE_EQUITY,
            unit=_UNIT_RATIO,
            ending_capital=ec if math.isfinite(ec) else None,
        )
    return _metric(
        "cagr",
        (ec / sc) ** (1.0 / years) - 1.0,
        MetricStatus.COMPLETED,
        None,
        unit=_UNIT_RATIO,
        n=inp.observations,
        duration_years=years,
        year_days=YEAR_DAYS,
    )


def annualized_return(inp: EvaluationInput, af: AnnualizationInfo) -> dict[str, Any]:
    """**算术**年化收益：``mean(bar return) * AF``。

    与 ``cagr`` 的区别见 ``cagr`` 文档：本指标是**逐 bar 均值的线性外推**，
    不假设复利，也不使用首末权益比；对波动序列会与 ``cagr`` 系统性分叉。
    结果显式回显 ``annualization`` / ``returns_dropped``，使外推口径可审计。
    """
    arr, dropped, has_inf = _returns_array(inp.returns)
    if has_inf:
        return _na(
            "annualized_return", MetricStatus.FAILED, ReasonCode.NON_FINITE_INPUT, unit=_UNIT_RATIO
        )
    if len(arr) < 1:
        return _na(
            "annualized_return",
            MetricStatus.INSUFFICIENT_DATA,
            ReasonCode.INSUFFICIENT_OBSERVATIONS,
            unit=_UNIT_RATIO,
            n=len(arr),
            min_obs=1,
        )
    return _metric(
        "annualized_return",
        float(np.mean(arr)) * af.factor,
        MetricStatus.COMPLETED,
        None,
        unit=_UNIT_RATIO,
        n=len(arr),
        returns_dropped=dropped,
        annualization=af.factor,
    )


def volatility(inp: EvaluationInput, af: AnnualizationInfo) -> dict[str, Any]:
    """年化波动率：``std(bar return, ddof=1) * sqrt(AF)``。"""
    arr, dropped, has_inf = _returns_array(inp.returns)
    if has_inf:
        return _na(
            "volatility", MetricStatus.FAILED, ReasonCode.NON_FINITE_INPUT, unit=_UNIT_RATIO
        )
    if len(arr) < MIN_OBS:
        return _na(
            "volatility",
            MetricStatus.INSUFFICIENT_DATA,
            ReasonCode.INSUFFICIENT_OBSERVATIONS,
            unit=_UNIT_RATIO,
            n=len(arr),
            min_obs=MIN_OBS,
        )
    sd = float(np.std(arr, ddof=1))
    if not math.isfinite(sd):
        return _na("volatility", MetricStatus.FAILED, ReasonCode.COMPUTATION_ERROR, unit=_UNIT_RATIO)
    return _metric(
        "volatility",
        sd * math.sqrt(af.factor),
        MetricStatus.COMPLETED,
        None,
        unit=_UNIT_RATIO,
        n=len(arr),
        returns_dropped=dropped,
        annualization=af.factor,
        volatility_estimator="sample_std_ddof1",
    )


def downside_deviation(
    inp: EvaluationInput, af: AnnualizationInfo, mar: float = DEFAULT_SORTINO_MAR
) -> dict[str, Any]:
    """年化下行偏差：``sqrt(mean(min(r - MAR, 0)^2)) * sqrt(AF)``。

    分母为**全部 n**（deviation 口径，非仅负收益个数）。
    """
    arr, _dropped, has_inf = _returns_array(inp.returns)
    if has_inf:
        return _na(
            "downside_deviation", MetricStatus.FAILED, ReasonCode.NON_FINITE_INPUT, unit=_UNIT_RATIO
        )
    if len(arr) < MIN_OBS:
        return _na(
            "downside_deviation",
            MetricStatus.INSUFFICIENT_DATA,
            ReasonCode.INSUFFICIENT_OBSERVATIONS,
            unit=_UNIT_RATIO,
            n=len(arr),
            min_obs=MIN_OBS,
        )
    dd = float(np.sqrt(np.mean(np.minimum(arr - mar, 0.0) ** 2)))
    return _metric(
        "downside_deviation",
        dd * math.sqrt(af.factor),
        MetricStatus.COMPLETED,
        None,
        unit=_UNIT_RATIO,
        n=len(arr),
        annualization=af.factor,
        target_mar=mar,
        target_mar_status=SORTINO_MAR_STATUS,
    )


# ======================================================================
# 7–9: Sharpe / Sortino
# ======================================================================


def sharpe(inp: EvaluationInput, af: AnnualizationInfo, risk_free: float = 0.0) -> dict[str, Any]:
    """``(mean(r) - rf_bar) / std(r, ddof=1) * sqrt(AF)``。

    ``risk_free`` 为**年化**无风险利率（默认 0.0，与 VBT 默认一致），
    内部换算为逐 bar：``rf_bar = risk_free / AF``。
    实测与 VBT ``pf.sharpe_ratio()`` 差 7.1e-14。
    """
    arr, dropped, has_inf = _returns_array(inp.returns)
    if has_inf:
        return _na("sharpe", MetricStatus.FAILED, ReasonCode.NON_FINITE_INPUT, unit=_UNIT_DIMLESS)
    if len(arr) < MIN_OBS:
        return _na(
            "sharpe",
            MetricStatus.INSUFFICIENT_DATA,
            ReasonCode.INSUFFICIENT_OBSERVATIONS,
            unit=_UNIT_DIMLESS,
            n=len(arr),
            min_obs=MIN_OBS,
        )
    sd = float(np.std(arr, ddof=1))
    if sd == 0.0:
        return _na(
            "sharpe",
            MetricStatus.NOT_APPLICABLE,
            ReasonCode.ZERO_VOLATILITY,
            unit=_UNIT_DIMLESS,
            n=len(arr),
        )
    rf_bar = float(risk_free) / af.factor
    val = (float(np.mean(arr)) - rf_bar) / sd * math.sqrt(af.factor)

    extra: dict[str, Any] = {
        "annualization": af.factor,
        "risk_free_rate_annual": float(risk_free),
        "risk_free_rate_per_bar": rf_bar,
        "return_frequency": "bar",
        "volatility_estimator": "sample_std_ddof1",
        "missing_handling": "dropna",
        "returns_dropped": dropped,
        "n_observations": len(arr),
    }
    if af.agreement is False:
        return _metric(
            "sharpe",
            val,
            MetricStatus.WARNING,
            ReasonCode.ANNUALIZATION_MISMATCH,
            unit=_UNIT_DIMLESS,
            n=len(arr),
            **extra,
        )
    return _metric("sharpe", val, MetricStatus.COMPLETED, None, unit=_UNIT_DIMLESS, n=len(arr), **extra)


def sortino(
    inp: EvaluationInput, af: AnnualizationInfo, mar: float = DEFAULT_SORTINO_MAR
) -> dict[str, Any]:
    """``(mean(r) - MAR) / DD * sqrt(AF)``。

    MAR 状态（授权 §2）：``sortino_mar = 0.0``，但 ``sortino_mar_status = UNRATIFIED``
    → 结果标记 ``WARNING`` + ``MAR_CONVENTION_UNRATIFIED``，**不得**被当作已批准口径引用。
    """
    arr, dropped, has_inf = _returns_array(inp.returns)
    if has_inf:
        return _na("sortino", MetricStatus.FAILED, ReasonCode.NON_FINITE_INPUT, unit=_UNIT_DIMLESS)
    if len(arr) < MIN_OBS:
        return _na(
            "sortino",
            MetricStatus.INSUFFICIENT_DATA,
            ReasonCode.INSUFFICIENT_OBSERVATIONS,
            unit=_UNIT_DIMLESS,
            n=len(arr),
            min_obs=MIN_OBS,
        )
    dd = float(np.sqrt(np.mean(np.minimum(arr - mar, 0.0) ** 2)))
    if dd == 0.0:
        return _na(
            "sortino",
            MetricStatus.NOT_APPLICABLE,
            ReasonCode.NO_DOWNSIDE_OBSERVATIONS,
            unit=_UNIT_DIMLESS,
            n=len(arr),
            target_mar=mar,
            target_mar_status=SORTINO_MAR_STATUS,
        )
    val = (float(np.mean(arr)) - mar) / dd * math.sqrt(af.factor)
    return _metric(
        "sortino",
        val,
        MetricStatus.WARNING,
        ReasonCode.MAR_CONVENTION_UNRATIFIED,
        unit=_UNIT_DIMLESS,
        n=len(arr),
        annualization=af.factor,
        target_mar=mar,
        target_mar_status=SORTINO_MAR_STATUS,
        ratification=RatificationStatus.UNRATIFIED.value,
        downside_deviation_annualized=dd * math.sqrt(af.factor),
        returns_dropped=dropped,
    )


# ======================================================================
# 10–12: 回撤 / Calmar
# ======================================================================


def max_drawdown(inp: EvaluationInput, da: dict[str, Any] | None = None) -> dict[str, Any]:
    """带符号（负）的最大回撤。``(equity/equity.cummax() - 1).min()``。"""
    da = da or drawdown_analysis(inp.equity)
    if not da.get("ok"):
        return _na("max_drawdown", MetricStatus.FAILED, ReasonCode.INVALID_INPUT, unit=_UNIT_RATIO)
    return _metric(
        "max_drawdown",
        da["max_drawdown"],
        MetricStatus.COMPLETED,
        None,
        unit=_UNIT_RATIO,
        n=inp.observations,
        basis="equity_currency",
        signed=True,
        peak_date=da["peak_date"],
        trough_date=da["trough_date"],
        n_drawdown_episodes=da["n_episodes"],
    )


def max_drawdown_duration(inp: EvaluationInput, da: dict[str, Any] | None = None) -> dict[str, Any]:
    """**最深**回撤的持续期（峰值 -> 谷底，自然日）。

    口径说明（显式，避免歧义）：本字段指**最大回撤本身**的 peak→trough 天数。
    曲线上的**最长**水下期另由 ``longest_underwater_period`` 提供。
    """
    da = da or drawdown_analysis(inp.equity)
    if not da.get("ok"):
        return _na(
            "max_drawdown_duration", MetricStatus.FAILED, ReasonCode.INVALID_INPUT, unit=_UNIT_DAYS
        )
    val = da["max_drawdown_duration_days"]
    if val is None:
        return _na(
            "max_drawdown_duration",
            MetricStatus.NOT_APPLICABLE,
            ReasonCode.ZERO_DRAWDOWN,
            unit=_UNIT_DAYS,
            definition="peak_to_trough_days_of_max_drawdown",
        )
    return _metric(
        "max_drawdown_duration",
        val,
        MetricStatus.COMPLETED,
        None,
        unit=_UNIT_DAYS,
        n=inp.observations,
        definition="peak_to_trough_days_of_max_drawdown",
    )


def recovery_time(inp: EvaluationInput, da: dict[str, Any] | None = None) -> dict[str, Any]:
    """最深回撤的恢复时长（谷底 -> 首次回到前高，自然日）。

    未恢复时（协议 §10 强制显式）::

        value=None, status=NOT_APPLICABLE,
        reason=NOT_RECOVERED_BY_END_OF_SAMPLE, recovered=False,
        statement="Not recovered by end of sample."

    这是「**正确地无定义**」：不存在可报告的恢复时长。
    因此**不把「未恢复」静默写成 0**，也不把它标成 ``COMPLETED``
    （``COMPLETED`` 在本契约中严格等价于「有有限数值」）。
    """
    da = da or drawdown_analysis(inp.equity)
    if not da.get("ok"):
        return _na("recovery_time", MetricStatus.FAILED, ReasonCode.INVALID_INPUT, unit=_UNIT_DAYS)

    if da["max_dd_episode"] is None:
        return _na(
            "recovery_time",
            MetricStatus.NOT_APPLICABLE,
            ReasonCode.ZERO_DRAWDOWN,
            unit=_UNIT_DAYS,
            recovered=None,
        )

    if not da["recovered_by_end_of_sample"]:
        return _na(
            "recovery_time",
            MetricStatus.NOT_APPLICABLE,
            ReasonCode.NOT_RECOVERED_BY_END_OF_SAMPLE,
            unit=_UNIT_DAYS,
            n=inp.observations,
            recovered=False,
            recovery_date=None,
            trough_date=da["trough_date"],
            statement="Not recovered by end of sample.",
        )

    return _metric(
        "recovery_time",
        da["recovery_days"],
        MetricStatus.COMPLETED,
        None,
        unit=_UNIT_DAYS,
        n=inp.observations,
        recovered=True,
        recovery_date=da["recovery_date"],
    )


def calmar(inp: EvaluationInput, cagr_m: dict[str, Any], mdd_m: dict[str, Any]) -> dict[str, Any]:
    """``CAGR / |MDD|``。"""
    if cagr_m.get("value") is None:
        return _na(
            "calmar",
            cagr_m.get("status", MetricStatus.INSUFFICIENT_DATA.value),
            cagr_m.get("reason") or ReasonCode.INSUFFICIENT_OBSERVATIONS,
            unit=_UNIT_DIMLESS,
            dependency="cagr",
        )
    if mdd_m.get("value") is None:
        return _na(
            "calmar",
            mdd_m.get("status", MetricStatus.INSUFFICIENT_DATA.value),
            mdd_m.get("reason") or ReasonCode.INSUFFICIENT_OBSERVATIONS,
            unit=_UNIT_DIMLESS,
            dependency="max_drawdown",
        )
    denom = abs(float(mdd_m["value"]))
    if denom == 0.0:
        return _na(
            "calmar",
            MetricStatus.NOT_APPLICABLE,
            ReasonCode.ZERO_DRAWDOWN,
            unit=_UNIT_DIMLESS,
        )
    return _metric(
        "calmar",
        float(cagr_m["value"]) / denom,
        MetricStatus.COMPLETED,
        None,
        unit=_UNIT_DIMLESS,
        n=inp.observations,
        dependency="cagr / |max_drawdown|",
    )


# ======================================================================
# 13–17: 交易级
# ======================================================================


def profit_factor(inp: EvaluationInput) -> dict[str, Any]:
    """``Σ PnL(+) / |Σ PnL(-)|``，**净口径**（PnL 已扣费）。"""
    pnl, _info = _closed_pnl(inp.trades)
    bad = _trades_present_but_unusable(inp.trades, pnl)
    if bad:
        return _na("profit_factor", bad[0], bad[1], unit=_UNIT_DIMLESS, pnl_basis="net_of_fees")
    gross_profit = float(pnl[pnl > 0].sum())
    gross_loss = float(pnl[pnl < 0].sum())
    if gross_loss == 0.0:
        return _na(
            "profit_factor",
            MetricStatus.NOT_APPLICABLE,
            ReasonCode.NO_LOSING_TRADES,
            unit=_UNIT_DIMLESS,
            n=len(pnl),
            gross_profit=gross_profit,
            gross_loss=gross_loss,
            pnl_basis="net_of_fees",
        )
    return _metric(
        "profit_factor",
        gross_profit / abs(gross_loss),
        MetricStatus.COMPLETED,
        None,
        unit=_UNIT_DIMLESS,
        n=len(pnl),
        gross_profit=gross_profit,
        gross_loss=gross_loss,
        pnl_basis="net_of_fees",
    )


def win_rate(inp: EvaluationInput, basis: str = TRADE_BASIS_CLOSED) -> dict[str, Any]:
    """胜率。``basis`` 决定分母口径（**必须显式可辨**）。

    - ``basis="closed"``（默认，Phase 1 既有口径）：
      ``wins / n_closed``，分母 = **有有效 PnL 的已平仓交易数**；
    - ``basis="positions"``：
      ``wins / n_all``，分母 = **全部 trade records（含未平仓，按其市值 PnL 判定盈亏）**，
      与 VectorBT ``pf.trades.win_rate()`` **逐位一致**。

    零 PnL 的交易计入分母但不计为盈利笔，故同时暴露 ``n_zero_pnl`` 以便发现口径分歧。
    """
    pnl, _info = _pnl_array(inp.trades, basis)
    bad = _trades_present_but_unusable(inp.trades, pnl)
    if bad:
        return _na("win_rate", bad[0], bad[1], unit=_UNIT_RATIO, trade_basis=basis)
    n = len(pnl)
    if n == 0:
        return _na(
            "win_rate", MetricStatus.INSUFFICIENT_DATA, ReasonCode.NO_TRADES,
            unit=_UNIT_RATIO, trade_basis=basis,
        )
    wins = int((pnl > 0).sum())
    zeros = int((pnl == 0).sum())
    return _metric(
        "win_rate",
        wins / n,
        MetricStatus.COMPLETED,
        None,
        unit=_UNIT_RATIO,
        n=n,
        wins=wins,
        losses=int((pnl < 0).sum()),
        n_zero_pnl=zeros,
        trade_basis=basis,
        denominator=(
            "closed_trades_with_valid_pnl"
            if basis == TRADE_BASIS_CLOSED
            else "all_trade_records_including_open"
        ),
        vbt_equivalent=TRADE_BASIS_VBT_MAPPING[basis],
    )


def average_win(inp: EvaluationInput, basis: str = TRADE_BASIS_CLOSED) -> dict[str, Any]:
    pnl, _info = _pnl_array(inp.trades, basis)
    bad = _trades_present_but_unusable(inp.trades, pnl)
    if bad:
        return _na("average_win", bad[0], bad[1], unit=_UNIT_QUOTE)
    wins = pnl[pnl > 0]
    if len(wins) == 0:
        return _na(
            "average_win",
            MetricStatus.NOT_APPLICABLE,
            ReasonCode.NO_WINNING_TRADES,
            unit=_UNIT_QUOTE,
            n=len(pnl),
        )
    return _metric(
        "average_win",
        float(np.mean(wins)),
        MetricStatus.COMPLETED,
        None,
        unit=_UNIT_QUOTE,
        n=len(wins),
        pnl_basis="net_of_fees",
    )


def average_loss(inp: EvaluationInput, basis: str = TRADE_BASIS_CLOSED) -> dict[str, Any]:
    pnl, _info = _pnl_array(inp.trades, basis)
    bad = _trades_present_but_unusable(inp.trades, pnl)
    if bad:
        return _na("average_loss", bad[0], bad[1], unit=_UNIT_QUOTE)
    losses = pnl[pnl < 0]
    if len(losses) == 0:
        return _na(
            "average_loss",
            MetricStatus.NOT_APPLICABLE,
            ReasonCode.NO_LOSING_TRADES,
            unit=_UNIT_QUOTE,
            n=len(pnl),
        )
    return _metric(
        "average_loss",
        float(np.mean(losses)),
        MetricStatus.COMPLETED,
        None,
        unit=_UNIT_QUOTE,
        n=len(losses),
        pnl_basis="net_of_fees",
    )


def trade_count(inp: EvaluationInput, basis: str = TRADE_BASIS_CLOSED) -> dict[str, Any]:
    """成交/持仓计数。``basis`` 决定计数口径（**必须显式可辨**）。

    - ``basis="closed"``（默认，Phase 1 既有口径）：``value = closed_trades``；
    - ``basis="positions"``：``value = total_positions``（**全部 trade records，含未平仓**），
      与 VectorBT ``pf.trades.count()`` **精确相等**。

    ⚠️ 两个口径**在样本末仍有持仓时必然不同**（Phase 1.5 实测：3 vs 4）。
    Phase 1 文档中「trade_count 与 VBT trades.count() 一致」的说法
    **仅在不含未平仓持仓时成立**；此处以 ``trade_basis`` / ``vbt_equivalent``
    把条件写进结果，使该断言不再可能被无条件引用。

    同时暴露 ``entries`` / ``exits`` / ``closed_trades`` / ``open_trades`` / ``total_positions``
    ，使口径**不可能被误读**。
    """
    _validate_basis(basis)
    _pnl, info = _pnl_array(inp.trades, basis)
    if inp.trades is None or not isinstance(inp.trades, pd.DataFrame) or len(inp.trades) == 0:
        return _na(
            "trade_count",
            MetricStatus.INSUFFICIENT_DATA,
            ReasonCode.NO_TRADES,
            unit=_UNIT_COUNT,
            trade_basis=basis,
            **info,
        )
    value = info["closed_trades"] if basis == TRADE_BASIS_CLOSED else info["total_positions"]
    return _metric(
        "trade_count",
        value,
        MetricStatus.COMPLETED,
        None,
        unit=_UNIT_COUNT,
        n=info["total_positions"],
        trade_basis=basis,
        numerator_definition=(
            "closed_trades" if basis == TRADE_BASIS_CLOSED else "total_positions"
        ),
        vbt_equivalent=TRADE_BASIS_VBT_MAPPING[basis],
        # 口径计数**全量**透出（含 closed_trades 本身）：文档承诺「口径不可能被误读」，
        # 因此不得为了「避免与 value 重复」而剔除 closed_trades —— 那会让下游
        # 只能靠 value 反推口径，正是本模块要消除的歧义。
        **info,
    )


def turnover(inp: EvaluationInput) -> dict[str, Any]:
    """换手率。

    **项目无既有定义**（授权 §5）→ 计算结果但标记 ``UNRATIFIED``，
    **不得**被当作权威口径引用。同时暴露 ``turnover_definition`` /
    ``turnover_formula`` / ``turnover_unit`` / ``turnover_source`` / ``turnover_status``。
    """
    defn = {
        "turnover_definition": "traded_notional / mean_equity",
        "turnover_formula": "sum(|Size * (Avg Entry Price + Avg Exit Price)|) / mean(equity)",
        "turnover_unit": "multiple (x)",
        "turnover_source": "trades.records_readable[Size, Avg Entry Price, Avg Exit Price] + equity series",
        "turnover_status": "UNRATIFIED",
    }
    if inp.trades is None or not isinstance(inp.trades, pd.DataFrame) or len(inp.trades) == 0:
        return _na(
            "turnover",
            MetricStatus.INSUFFICIENT_DATA,
            ReasonCode.NO_TRADES,
            unit=_UNIT_DIMLESS,
            **defn,
        )
    need = ("Size", "Avg Entry Price", "Avg Exit Price")
    missing = [c for c in need if c not in inp.trades.columns]
    if missing:
        return _na(
            "turnover",
            MetricStatus.INSUFFICIENT_DATA,
            ReasonCode.MISSING_TRADE_COLUMN,
            unit=_UNIT_DIMLESS,
            missing_columns=missing,
            **defn,
        )
    df = inp.trades
    size = pd.to_numeric(df["Size"], errors="coerce")
    entry = pd.to_numeric(df["Avg Entry Price"], errors="coerce")
    exitp = pd.to_numeric(df["Avg Exit Price"], errors="coerce")
    notionals = (size * entry).abs().fillna(0.0) + (size * exitp).abs().fillna(0.0)
    traded = float(notionals.sum())
    eq = pd.to_numeric(inp.equity, errors="coerce")
    mean_eq = float(eq.mean())
    if not math.isfinite(mean_eq) or mean_eq == 0.0:
        return _na(
            "turnover",
            MetricStatus.INSUFFICIENT_DATA,
            ReasonCode.NON_POSITIVE_EQUITY,
            unit=_UNIT_DIMLESS,
            **defn,
        )
    return _metric(
        "turnover",
        traded / mean_eq,
        MetricStatus.WARNING,
        ReasonCode.TURNOVER_CONVENTION_UNRATIFIED,
        unit=_UNIT_DIMLESS,
        n=int(len(df)),
        traded_notional=traded,
        mean_equity=mean_eq,
        ratification=RatificationStatus.UNRATIFIED.value,
        **defn,
    )


def transaction_costs(inp: EvaluationInput) -> dict[str, Any]:
    """``Σ(Entry Fees + Exit Fees)``。

    注意：**不把费用从 PnL 中再扣一次**（``PnL`` 已是净额，授权 §14）。
    本指标是费用的**独立披露**，不是对 PnL 的调整。
    """
    if inp.trades is None or not isinstance(inp.trades, pd.DataFrame) or len(inp.trades) == 0:
        return _na(
            "transaction_costs",
            MetricStatus.INSUFFICIENT_DATA,
            ReasonCode.NO_TRADES,
            unit=_UNIT_QUOTE,
        )
    cols = [c for c in ("Entry Fees", "Exit Fees") if c in inp.trades.columns]
    if not cols:
        return _na(
            "transaction_costs",
            MetricStatus.INSUFFICIENT_DATA,
            ReasonCode.MISSING_TRADE_COLUMN,
            unit=_UNIT_QUOTE,
            missing_columns=["Entry Fees", "Exit Fees"],
        )
    total = 0.0
    for c in cols:
        ser = pd.to_numeric(inp.trades[c], errors="coerce").fillna(0.0)
        total += float(ser.sum())
    extra: dict[str, Any] = {
        "components": cols,
        "double_counting_note": "PnL 已含费用；本值为独立披露，不得再加回 PnL 计算",
        "fees_rate_input": inp.fees_rate,
        "slippage_rate_input": inp.slippage_rate,
    }
    sc = float(inp.starting_capital)
    if math.isfinite(sc) and sc > 0:
        extra["pct_of_starting_capital"] = total / sc
    return _metric(
        "transaction_costs",
        total,
        MetricStatus.COMPLETED,
        None,
        unit=_UNIT_QUOTE,
        n=int(len(inp.trades)),
        **extra,
    )


# ======================================================================
# 支撑指标
# ======================================================================


def average_drawdown(inp: EvaluationInput, da: dict[str, Any] | None = None) -> dict[str, Any]:
    da = da or drawdown_analysis(inp.equity)
    if not da.get("ok"):
        return _na("average_drawdown", MetricStatus.FAILED, ReasonCode.INVALID_INPUT, unit=_UNIT_RATIO)
    return _metric(
        "average_drawdown",
        da["average_drawdown"],
        MetricStatus.COMPLETED,
        None,
        unit=_UNIT_RATIO,
        n=inp.observations,
        definition="mean(drawdown | drawdown < 0); 0.0 if never underwater",
    )


def longest_underwater_period(inp: EvaluationInput, da: dict[str, Any] | None = None) -> dict[str, Any]:
    da = da or drawdown_analysis(inp.equity)
    if not da.get("ok"):
        return _na(
            "longest_underwater_period", MetricStatus.FAILED, ReasonCode.INVALID_INPUT, unit=_UNIT_DAYS
        )
    ep = da["longest_underwater_episode"]
    if ep is None:
        return _na(
            "longest_underwater_period",
            MetricStatus.NOT_APPLICABLE,
            ReasonCode.ZERO_DRAWDOWN,
            unit=_UNIT_DAYS,
        )
    return _metric(
        "longest_underwater_period",
        da["longest_underwater_days"],
        MetricStatus.COMPLETED,
        None,
        unit=_UNIT_DAYS,
        n=inp.observations,
        peak_date=ep["peak_date"],
        recovered=ep["recovered"],
        definition="peak_to_recovery_days (or to sample end if unrecovered)",
    )


def _moment(name: str, values: np.ndarray, min_n: int, fn: Callable[[], float]) -> dict[str, Any]:
    if len(values) < min_n:
        return _na(
            name,
            MetricStatus.INSUFFICIENT_DATA,
            ReasonCode.INSUFFICIENT_OBSERVATIONS,
            unit=_UNIT_DIMLESS,
            n=len(values),
            min_obs=min_n,
        )
    try:
        v = float(fn())
    except Exception:
        return _na(name, MetricStatus.FAILED, ReasonCode.COMPUTATION_ERROR, unit=_UNIT_DIMLESS, n=len(values))
    return _metric(name, v, MetricStatus.COMPLETED, None, unit=_UNIT_DIMLESS, n=len(values))


def skewness(inp: EvaluationInput) -> dict[str, Any]:
    arr, _d, _i = _returns_array(inp.returns)
    m = _moment("skewness", arr, 3, lambda: pd.Series(arr).skew())
    m["estimator"] = "pandas.Series.skew (unbiased, bias=False)"
    return m


def kurtosis_excess(inp: EvaluationInput) -> dict[str, Any]:
    arr, _d, _i = _returns_array(inp.returns)
    m = _moment("kurtosis_excess", arr, 4, lambda: pd.Series(arr).kurt())
    m["estimator"] = "pandas.Series.kurt (unbiased, Fisher=True -> excess)"
    return m


def kurtosis_raw(inp: EvaluationInput) -> dict[str, Any]:
    arr, _d, _i = _returns_array(inp.returns)
    m = _moment("kurtosis_raw", arr, 4, lambda: pd.Series(arr).kurt() + 3.0)
    m["estimator"] = "pandas.Series.kurt + 3 (Pearson raw)"
    return m


def worst_period_return(inp: EvaluationInput) -> dict[str, Any]:
    arr, _d, has_inf = _returns_array(inp.returns)
    if has_inf:
        return _na("worst_period_return", MetricStatus.FAILED, ReasonCode.NON_FINITE_INPUT, unit=_UNIT_RATIO)
    if len(arr) == 0:
        return _na(
            "worst_period_return",
            MetricStatus.INSUFFICIENT_DATA,
            ReasonCode.INSUFFICIENT_OBSERVATIONS,
            unit=_UNIT_RATIO,
            n=0,
            min_obs=1,
        )
    s = pd.to_numeric(inp.returns, errors="coerce").dropna()
    ts = s.idxmin()
    return _metric(
        "worst_period_return",
        float(s.min()),
        MetricStatus.COMPLETED,
        None,
        unit=_UNIT_RATIO,
        n=len(s),
        timestamp=pd.Timestamp(ts) if ts is not None else None,
        definition="worst single-bar return in segment",
    )


def best_period_return(inp: EvaluationInput) -> dict[str, Any]:
    arr, _d, has_inf = _returns_array(inp.returns)
    if has_inf:
        return _na("best_period_return", MetricStatus.FAILED, ReasonCode.NON_FINITE_INPUT, unit=_UNIT_RATIO)
    if len(arr) == 0:
        return _na(
            "best_period_return",
            MetricStatus.INSUFFICIENT_DATA,
            ReasonCode.INSUFFICIENT_OBSERVATIONS,
            unit=_UNIT_RATIO,
            n=0,
            min_obs=1,
        )
    s = pd.to_numeric(inp.returns, errors="coerce").dropna()
    ts = s.idxmax()
    return _metric(
        "best_period_return",
        float(s.max()),
        MetricStatus.COMPLETED,
        None,
        unit=_UNIT_RATIO,
        n=len(s),
        timestamp=pd.Timestamp(ts) if ts is not None else None,
        definition="best single-bar return in segment",
    )


# ======================================================================
# 编排
# ======================================================================


def evaluate_all_metrics(
    inp: EvaluationInput,
    metric_set: tuple[str, ...] = PHASE1_METRICS,
    *,
    trade_basis: str = TRADE_BASIS_CLOSED,
) -> dict[str, dict[str, Any]]:
    """计算指标集合。**单个指标失败不影响其他指标**（除结构性输入错误外）。

    任一指标内部异常 -> 该指标 ``FAILED`` + ``COMPUTATION_ERROR``，其余继续。

    ``trade_basis``（Phase 1.5）：逐笔类指标（``win_rate`` / ``average_win`` /
    ``average_loss`` / ``trade_count``）的口径。默认沿用 Phase 1 的 ``closed``。
    **生产链路显式传 ``positions``** 以与既已发布的 VectorBT 数值保持逐位一致
    （见 ``evaluation.projection``）。口径会写进每个指标结果，不可被隐式混用。
    """
    _validate_basis(trade_basis)
    af = inp.annualization()
    da = drawdown_analysis(inp.equity)

    # 先算依赖项（calmar 依赖 cagr + mdd）
    cagr_m = _safe("cagr", lambda: cagr(inp))
    mdd_m = _safe("max_drawdown", lambda: max_drawdown(inp, da))

    builders: dict[str, Callable[[], dict[str, Any]]] = {
        "total_return": lambda: total_return(inp),
        "cagr": lambda: cagr_m,
        "annualized_return": lambda: annualized_return(inp, af),
        "volatility": lambda: volatility(inp, af),
        "sharpe": lambda: sharpe(inp, af),
        "sortino": lambda: sortino(inp, af),
        "max_drawdown": lambda: mdd_m,
        "max_drawdown_duration": lambda: max_drawdown_duration(inp, da),
        "recovery_time": lambda: recovery_time(inp, da),
        "calmar": lambda: calmar(inp, cagr_m, mdd_m),
        "profit_factor": lambda: profit_factor(inp),
        "win_rate": lambda: win_rate(inp, trade_basis),
        "average_win": lambda: average_win(inp, trade_basis),
        "average_loss": lambda: average_loss(inp, trade_basis),
        "trade_count": lambda: trade_count(inp, trade_basis),
        "turnover": lambda: turnover(inp),
        "transaction_costs": lambda: transaction_costs(inp),
        # support
        "downside_deviation": lambda: downside_deviation(inp, af),
        "average_drawdown": lambda: average_drawdown(inp, da),
        "longest_underwater_period": lambda: longest_underwater_period(inp, da),
        "skewness": lambda: skewness(inp),
        "kurtosis_excess": lambda: kurtosis_excess(inp),
        "kurtosis_raw": lambda: kurtosis_raw(inp),
        "worst_period_return": lambda: worst_period_return(inp),
        "best_period_return": lambda: best_period_return(inp),
    }

    out: dict[str, dict[str, Any]] = {}
    for name in metric_set:
        fn = builders.get(name)
        if fn is None:
            out[name] = _na(
                name,
                MetricStatus.NOT_PERFORMED,
                ReasonCode.NOT_IMPLEMENTED_IN_PHASE_1,
                unit=_UNIT_DIMLESS,
            )
            continue
        out[name] = _safe(name, fn)
    return out


def _safe(name: str, fn: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    """执行指标构造器；异常 -> ``FAILED`` + ``COMPUTATION_ERROR``（绝不 NaN）。"""
    try:
        return fn()
    except Exception as exc:  # noqa: BLE001 - 指标级容错是本层职责
        return _na(
            name,
            MetricStatus.FAILED,
            ReasonCode.COMPUTATION_ERROR,
            unit=_UNIT_DIMLESS,
            error_type=type(exc).__name__,
            error_message=str(exc)[:300],
        )


def metric_methods_documentation() -> dict[str, Any]:
    """方法论文档（契约 §8/§9 要求「可选解释」）。

    写入评估输出，使「这个数字怎么来的」可被独立审计。
    """
    return {
        "return_frequency": "bar (same as equity index)",
        "annualization": {
            "formula": "annualization_factor = YEAR_DAYS / bar_interval_in_days",
            "year_days": YEAR_DAYS,
            "source": "configured timeframe (never inferred from index when timeframe known)",
            "agreement_check": "observed_index_annualization_factor vs configured; mismatch -> WARNING",
        },
        "sharpe": {
            "formula": "(mean(r) - rf_bar) / std(r, ddof=1) * sqrt(AF)",
            "risk_free_rate_annual": 0.0,
            "volatility_estimator": "sample_std_ddof1",
            "missing_handling": "dropna (counted, never imputed)",
            "min_observations": MIN_OBS,
        },
        "sortino": {
            "formula": "(mean(r) - MAR) / downside_deviation * sqrt(AF)",
            "downside_deviation": "sqrt(mean(min(r - MAR, 0)^2))  (denominator = all n)",
            "target_mar": DEFAULT_SORTINO_MAR,
            "target_mar_status": SORTINO_MAR_STATUS,
            "note": "MAR 未被项目批准；结果标记 WARNING/UNRATIFIED，不得作为权威口径引用",
        },
        "max_drawdown": {
            "formula": "(equity / equity.cummax() - 1).min()",
            "basis": "equity_currency",
            "signed": True,
            "reconciliation": "reproduces VectorBT pf.max_drawdown() to ~6e-16",
        },
        "max_drawdown_duration": {
            "definition": "peak_to_trough_days of the MAXIMUM (deepest) drawdown",
            "note": "曲线上的最长水下期另由 longest_underwater_period 提供",
        },
        "recovery_time": {
            "definition": "trough_to_first_recovery_days of the maximum drawdown",
            "unrecovered": "value=null, reason=NOT_RECOVERED_BY_END_OF_SAMPLE, recovered=false",
        },
        "total_return": {
            "formula": "ending_capital / starting_capital - 1",
            "denominator": "explicit starting_capital (NEVER equity[0])",
        },
        "cagr": {"formula": "(ending/starting) ** (1/years) - 1", "year_days": YEAR_DAYS},
        "annualized_return": {"formula": "mean(bar return) * AF (arithmetic annualization)"},
        # 授权 §7：两个「年化」字段**都必须保留且必须可分辨**，禁止互相替代引用。
        "cagr_vs_annualized_return": {
            "same_definition": False,
            "cagr": {
                "formula": "(ending_capital / starting_capital) ** (1/years) - 1",
                "compounding": "geometric",
                "duration_source": (
                    "observed equity index span (index[-1] - index[0]) / YEAR_DAYS; "
                    "never derived from a bars-per-year guess"
                ),
                "depends_on": ["starting_capital", "ending_capital", "evaluation_span"],
            },
            "annualized_return": {
                "formula": "mean(bar_return) * annualization_factor",
                "compounding": "none (arithmetic linear extrapolation)",
                "duration_source": "annualization_factor only",
                "depends_on": ["per_bar_returns", "annualization_factor"],
            },
            "convergence": (
                "no exact equivalence point; they agree only to first order in the "
                "per-bar return (r -> 0): (1+r)^AF - 1 = r*AF + O(r^2 * AF)"
            ),
            "divergence": "must not be substituted for one another on volatile series",
        },
        "volatility": {"formula": "std(bar return, ddof=1) * sqrt(AF)"},
        "calmar": {"formula": "CAGR / |max_drawdown|"},
        "profit_factor": {"formula": "gross_profit / |gross_loss|", "pnl_basis": "net_of_fees"},
        # ---- 逐笔口径（Phase 1.5：两种口径**都必须有名**，禁止无标注引用）----
        "trade_basis": {
            "bases": list(TRADE_BASES),
            "default": TRADE_BASIS_CLOSED,
            "vbt_mapping": TRADE_BASIS_VBT_MAPPING,
            "warning": (
                "两种口径在「样本末仍有未平仓持仓」时**必然不同**"
                "（Phase 1.5 实测：trade_count 3(closed) vs 4(positions)；"
                "win_rate 1/3 vs 1/4）。引用时必须写明 basis。"
            ),
        },
        "win_rate": {
            "formula_closed": "wins / closed_trades_with_valid_pnl",
            "formula_positions": "wins / all_trade_records_including_open （== VBT pf.trades.win_rate()）",
            "zero_pnl": "counted in denominator, not a win",
            "basis_field": "trade_basis",
        },
        "average_win": {
            "formula": "mean(PnL | PnL > 0)", "pnl_basis": "net_of_fees",
            "basis_field": "trade_basis",
        },
        "average_loss": {
            "formula": "mean(PnL | PnL < 0)", "pnl_basis": "net_of_fees",
            "basis_field": "trade_basis",
        },
        "trade_count": {
            "definition_closed": "closed_trades",
            "definition_positions": "total_positions （== VBT pf.trades.count()）",
            "also_exposed": ["entries", "exits", "closed_trades", "open_trades", "total_positions"],
            "basis_field": "trade_basis",
        },
        "turnover": {
            "definition": "traded_notional / mean_equity",
            "formula": "sum(|Size*(entry+exit price)|) / mean(equity)",
            "unit": "multiple (x)",
            "status": "UNRATIFIED",
            "note": "项目无既有换手率约定；本值为披露，不得作为权威口径引用",
        },
        "transaction_costs": {
            "formula": "sum(Entry Fees + Exit Fees)",
            "double_counting_note": "PnL 已含费用；本值为独立披露，不得再加回/再扣除 PnL",
        },
    }
