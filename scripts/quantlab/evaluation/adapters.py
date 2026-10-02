"""Adapters —— **唯一允许 import vectorbt 的地方**。

设计约束（授权 §12；设计 §4.3 / §18.3）：
    - ``metrics.py`` 永不 import vectorbt；所有 VBT 依赖收敛到本模块；
    - 这样指标引擎可用合成数据单测，且未来接入 Freqtrade 只需新增一个 adapter。

数据来源（均为实测确认的 VBT API）：
    - ``pf.value()``                    -> 权益曲线（len == bars）
    - ``pf.returns()``                  -> bar 频收益（**不是**日频）
    - ``pf.trades.records_readable``    -> 逐笔明细（14 列；``PnL`` 已扣手续费）
    - ``pf.assets()`` / ``pf.cash()``    -> 可选用
    - ⚠️ **无** ``pf.position()``
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from quantlab import utils

from .contracts import EvaluationInput
from .status import ReasonCode

__all__ = [
    "PortfolioExtractionError",
    "extract_portfolio_arrays",
    "from_portfolio",
    "synthesize_exposure",
]


class PortfolioExtractionError(RuntimeError):
    """从回测产物提取数据失败。**fail-closed**：不返回半成品。"""


def _as_utc_index(obj: pd.Series | pd.DataFrame) -> pd.Series | pd.DataFrame:
    """归一为「UTC DatetimeIndex 且索引名为 ``date``」，**绝不就地修改入参**。

    为什么必须强调「不就地修改」（Phase 1.5 实测缺陷）
    --------------------------------------------------
    pandas 的 ``Index.name`` 是**可变的**，而 ``Series.index`` 常常**共享同一个
    ``Index`` 对象**（切片/``shift``/布尔运算都不复制索引）。原实现写的是::

        obj.index.name = "date"        # 当 tz 已是 UTC 时 obj 未被 copy

    后果：调用者的 ``close`` / ``entries`` / ``exits`` 的索引名被**静默改掉**。
    这在单进程内混合「改动前取的序列」与「改动后新建的序列」时会让
    ``vbt.Portfolio.from_signals`` 直接抛
    ``ValueError: Broadcasting index is not allowed when index_from=strict``
    —— 因为 VBT 的 ``is_index_equal`` **会比较索引名**。

    实测：连续两次 ``run_backtest`` 之前一切正常，一旦中间经过本适配器，
    此后所有直接 ``from_signals`` 调用都会失败。

    因此改为「需要改就换成新索引对象」：``Index.rename`` 返回**新对象**，
    原索引名不变，入参因此保持只读。
    """
    idx = obj.index
    if not isinstance(idx, pd.DatetimeIndex):
        raise PortfolioExtractionError(
            f"回测产物索引必须是 DatetimeIndex（实际 {type(idx).__name__}）"
            f"；若索引退化为 RangeIndex 说明上游读取 RAW 时丢了 date 列。"
        )
    new_idx: pd.Index = idx
    if idx.tz is None:
        new_idx = idx.tz_localize("UTC")
    elif str(idx.tz) != "UTC":
        new_idx = idx.tz_convert("UTC")
    if new_idx.name != "date":
        new_idx = new_idx.rename("date")
    if new_idx is not idx:
        # 只在确有必要时复制（数据拷贝 O(n)，n = 权益序列长度）
        obj = obj.copy()
        obj.index = new_idx
    return obj


def _resolve_init_cash(pf: Any) -> float | None:
    """从 portfolio 取 init_cash（授权 §13：必须是显式初始资金）。"""
    try:
        ic = pf.init_cash
    except Exception:
        return None
    try:
        arr = np.asarray(ic, dtype="float64").ravel()
        if arr.size == 0:
            return None
        v = float(arr[0])
        return v if np.isfinite(v) else None
    except Exception:
        return None


def extract_portfolio_arrays(pf: Any) -> dict[str, Any]:
    """从 VBT portfolio 提取权威数组。不做业务判断，只做形状/类型归一。"""
    try:
        equity = pf.value()
        returns = pf.returns()
    except Exception as exc:  # noqa: BLE001
        raise PortfolioExtractionError(f"无法读取 value()/returns()：{exc}") from exc

    if not isinstance(equity, pd.Series) or not isinstance(returns, pd.Series):
        raise PortfolioExtractionError("value()/returns() 未返回 pd.Series（可能是多列/分组结果）")

    equity = _as_utc_index(equity)
    returns = _as_utc_index(returns)

    trades: pd.DataFrame | None
    try:
        trades = pf.trades.records_readable
        if trades is None or len(trades) == 0:
            trades = None
        else:
            trades = trades.copy()
    except Exception:
        trades = None

    return {
        "equity": equity,
        "returns": returns,
        "trades": trades,
        "init_cash": _resolve_init_cash(pf),
    }


def from_portfolio(
    pf: Any,
    *,
    segment: str,
    starting_capital: float | None = None,
    declared_range: utils.TimeRange | None = None,
    timeframe: str | None = None,
    fees_rate: float | None = None,
    slippage_rate: float | None = None,
) -> EvaluationInput:
    """把 VBT portfolio 转成 ``EvaluationInput``。

    ``starting_capital``：
      - 优先使用**显式传入值**；
      - 否则取 ``pf.init_cash``；
      - 两者都拿不到 -> **拒绝**（抛异常），**绝不**退回 ``equity[0]``。
    """
    data = extract_portfolio_arrays(pf)

    sc = starting_capital if starting_capital is not None else data["init_cash"]
    if sc is None or not np.isfinite(float(sc)):
        raise PortfolioExtractionError(
            f"{ReasonCode.MISSING_STARTING_CAPITAL.value}: 无法确定 starting_capital。"
            "必须显式传入，或由 pf.init_cash 提供。"
            "禁止从 equity[0] 反推（首根权益已含手续费/滑点）。"
        )

    return EvaluationInput(
        equity=data["equity"],
        returns=data["returns"],
        starting_capital=float(sc),
        segment=segment,
        trades=data["trades"],
        declared_range=declared_range,
        ending_capital=float(data["equity"].iloc[-1]),
        timeframe=timeframe,
        fees_rate=fees_rate,
        slippage_rate=slippage_rate,
    )


def synthesize_exposure(
    trades: pd.DataFrame | None, index: pd.DatetimeIndex
) -> tuple[pd.Series | None, dict[str, Any]]:
    """由逐笔区间合成持仓/暴露序列（**显式标注为合成量**）。

    VBT 无 ``position()``，故用 ``[Entry Timestamp, Exit Timestamp)`` 投影。
    未平仓交易的区间延伸到样本末。

    返回 ``(exposure, meta)``；``exposure`` 为 ``None`` 表示数据不足。
    """
    meta: dict[str, Any] = {
        "derived": True,
        "method": "trade_interval_projection",
        "note": "合成量：由 trades 的 entry/exit 区间投影得到，非引擎原生 positions 序列",
    }
    if trades is None or len(trades) == 0:
        meta["status"] = "INSUFFICIENT_DATA"
        meta["reason"] = ReasonCode.NO_TRADES.value
        return None, meta
    if "Entry Timestamp" not in trades.columns:
        meta["status"] = "INSUFFICIENT_DATA"
        meta["reason"] = ReasonCode.MISSING_TRADE_COLUMN.value
        return None, meta

    exp = pd.Series(False, index=index)
    end_default = pd.Timestamp(index[-1])
    n_open = 0
    for _, row in trades.iterrows():
        entry = row.get("Entry Timestamp")
        if entry is None or pd.isna(entry):
            continue
        entry = pd.Timestamp(entry)
        exit_ts = row.get("Exit Timestamp")
        if exit_ts is None or pd.isna(exit_ts):
            exit_ts = end_default
            n_open += 1
        else:
            exit_ts = pd.Timestamp(exit_ts)
        exp.loc[(index >= entry) & (index <= exit_ts)] = True

    meta["status"] = "COMPLETED"
    meta["n_open_extended_to_sample_end"] = n_open
    meta["exposure_ratio"] = float(exp.mean())
    return exp, meta
