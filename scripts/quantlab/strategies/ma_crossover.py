"""双均线交叉策略（Strategy Adapter —— 首个真实策略，2026-09-25）。

设计边界（**刻意最小**）
------------------------
这是本项目接入的第一个**真实策略**，目的是让
``IS_Train -> IS_Validate -> Freeze -> TRUE_OOS`` 这条流水线被真实数据流经一次，
**不是**为了找一个能赚钱的策略。因此：

- 只有两个参数：``fast_window`` / ``slow_window``；
- 只做多（``long-only``）：快线上穿慢线 -> 持仓；快线下穿慢线 -> 空仓；
- **无**止损、**无**仓位管理（固定 1.0 仓位）、**无**过滤条件、**无**做空；
- 第一次测试**只跑一组参数**，不做参数搜索、不做多组比较。

时序正确性（**关键，防未来函数**）
----------------------------------
本项目铁律：信号必须 ``.shift(1)`` 后才能用于收益归属。本模块把它放在
**唯一**的转换点 ``signals_to_equity`` 里，并显式注释：

    在 bar ``t`` 的收益 ``r_t = close_t/close_{t-1} - 1`` 由 **bar ``t-1`` 收盘后**
    确定的仓位 ``position_{t-1}`` 承担。

即 ``equity_t = equity_{t-1} * (1 + position_{t-1} * r_t)``；
「在场内跟随价格变动、不在场内持平」由此自动成立。

成本模型
--------
按既有 ``data/config.yaml`` 的 ``costs``（``fees=0.001`` / ``slippage=0.0005``），
在**仓位发生变化的 bar** 上扣除单边成本。成本同样归属到 ``position`` 变化的那个
bar ``t``（即调仓发生在 ``t-1`` 收盘，成本在同一 bar 实现）—— 这与
``shift(1)`` 的口径一致，且是保守的（不会把成本推迟到未来）。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd


#: 策略标识（D15：``strategy_id != trial_id != experiment_id``）。
STRATEGY_ID: str = "ma_crossover"

#: 策略版本 —— **只有策略逻辑语义变化才递增**。
#: 参数搜索**不**递增 strategy_version（D15）。
STRATEGY_VERSION: str = "ma_crossover-0.1.0"

#: 策略参数字段（供冻结指纹使用；顺序即 canonical 顺序由 param_freeze 决定）。
PARAMETER_NAMES: tuple[str, ...] = ("fast_window", "slow_window")


@dataclass(frozen=True)
class MACrossoverParams:
    """双均线交叉策略参数（**仅两个**）。"""

    fast_window: int
    slow_window: int

    def __post_init__(self) -> None:
        if not isinstance(self.fast_window, int) or not isinstance(self.slow_window, int):
            raise TypeError("fast_window / slow_window 必须是 int")
        if self.fast_window < 2:
            raise ValueError(f"fast_window 必须 >= 2（收到 {self.fast_window}）")
        if self.slow_window <= self.fast_window:
            raise ValueError(
                f"必须 fast_window < slow_window（收到 fast={self.fast_window}, "
                f"slow={self.slow_window}）"
            )

    def to_dict(self) -> dict[str, int]:
        """冻结/指纹用的 canonical 字典（**只有参数**，不含元数据）。"""
        return {"fast_window": self.fast_window, "slow_window": self.slow_window}


def compute_signals(
    close: pd.Series, params: MACrossoverParams, *, roll: bool = False
) -> pd.Series:
    """由 close 序列产生**目标仓位**（1.0 = 持仓，0.0 = 空仓）。

    - 快线 = ``close`` 的 ``fast_window`` 简单均线；
    - 慢线 = ``close`` 的 ``slow_window`` 简单均线；
    - 状态 ``state_t = 1 if fast_t > slow_t else 0``（**状态式**，非事件式 ——
      避免「交叉当日」的边界解释歧义，也让缺口/停牌天然延续前一状态）；
    - 前 ``slow_window`` 个 bar 均线未成形 -> 状态置 0（**不在场内**），
      这是 warm-up，不产生任何仓位。

    ⚠️ 返回的是 **bar ``t`` 收盘后可知**的目标仓位。**不能**直接用它归属 bar ``t``
    的收益 —— 必须经 :func:`signals_to_equity`（内含 ``shift(1)``）。

    ``roll=True`` 时使用滚动窗口（本项目默认 ``False``：窗口不足即 0）。
    """
    s = pd.Series(close, dtype="float64")
    fast = s.rolling(params.fast_window, min_periods=params.fast_window).mean()
    slow = s.rolling(params.slow_window, min_periods=params.slow_window).mean()

    if roll:
        valid = fast.notna() & slow.notna()
    else:
        valid = fast.notna() & slow.notna()

    # 状态式判定：仅在两根均线都成形后生效；成形前保持空仓（0.0）。
    state = (fast > slow).astype("float64")
    state = state.where(valid, 0.0)
    state.name = "target_position"
    return state


def signals_to_equity(
    close: pd.Series,
    target_position: pd.Series,
    *,
    starting_capital: float,
    fees: float = 0.0,
    slippage: float = 0.0,
) -> tuple[pd.Series, pd.Series, dict[str, Any]]:
    """把**目标仓位**转成**真实权益曲线**（本模块的核心，唯一时序转换点）。

    返回 ``(equity, position_held, meta)``：

    - ``position_held_t = target_position_{t-1}``（``shift(1)``，bar ``t`` 实际持有的
      是 bar ``t-1`` 收盘后决定的仓位）；
    - ``r_t = close_t / close_{t-1} - 1``；
    - ``pnl_t = position_held_t * r_t - cost_t``，其中
      ``cost_t = |position_held_t - position_held_{t-1}| * (fees + slippage)``；
    - ``equity_t = equity_{t-1} * (1 + pnl_t)``，``equity_0 = starting_capital``。

    这就是「策略在场内时跟随价格变动、不在场内时权益不变」的精确形式：
    ``position_held_t == 0`` 时 ``pnl_t = 0``（若无调仓成本）。

    首 bar 处理（**保守**）
    ----------------------
    bar 0 没有前一日收盘，因此 ``position_held_0 = 0``、``r_0 = 0`` —— 权益等于
    初始资金，不做任何归属。这样既不产生未来函数，也不会把首 bar 的
    「从无到有」误算成收益。
    """
    s = pd.Series(close, dtype="float64")
    tgt = pd.Series(target_position, dtype="float64").reindex(s.index)

    if len(s) != len(tgt) or not tgt.index.equals(s.index):
        raise ValueError("target_position 与 close 的索引必须一致")

    # ---- 时序：bar t 持有的是 bar t-1 收盘后确定的仓位 ----
    pos = tgt.shift(1).fillna(0.0)

    rets = s.pct_change().fillna(0.0)

    # ---- 成本：仓位变化的那一 bar 单边扣费 ----
    turnover = (pos - pos.shift(1).fillna(0.0)).abs()
    cost_rate = float(fees) + float(slippage)
    cost = turnover * cost_rate

    pnl = pos * rets - cost
    # 复利累积：equity_t = equity_{t-1} * (1 + pnl_t)
    gross = (1.0 + pnl).cumprod()
    equity = gross * float(starting_capital)
    equity.name = "equity"

    meta = {
        "starting_capital": float(starting_capital),
        "fees": float(fees),
        "slippage": float(slippage),
        "n_bars": int(len(s)),
        "n_bars_in_market": int((pos > 0).sum()),
        "n_position_changes": int((turnover > 0).sum()),
        "total_cost_rate": float(cost.sum()),
    }
    return equity, pos, meta


def build_equity_for_segment(
    close: pd.Series,
    params: MACrossoverParams,
    *,
    starting_capital: float,
    fees: float = 0.0,
    slippage: float = 0.0,
) -> tuple[pd.Series, pd.Series, dict[str, Any]]:
    """便捷组合：``close`` -> 目标仓位 -> 真实权益（含 warm-up）。"""
    tgt = compute_signals(close, params)
    return signals_to_equity(
        close,
        tgt,
        starting_capital=starting_capital,
        fees=fees,
        slippage=slippage,
    )
