"""均值回归策略（Strategy Adapter —— **第二个真实策略**，2026-09-25）。

为什么选它
----------
第一个真实策略 ``ma_crossover`` 是**趋势跟随**类（顺势而为，快慢线交叉）。
本轮（P11）刻意选一个**逻辑上不同类型**的东西：**均值回归**——
押注「价格偏离滚动均值过多后会回归」。

这个差异不是装饰：两个策略在同一标的上会产生**不同符号、不同分布**的收益序列，
因此第二次评估是**一次真正独立的选择机会**（而不是第一次的重复）。这正是
DSR 的 ``dsr_n`` 从 1 涨到 2 之后，折扣项 ``E[max Z_N]`` 从 0 变成非零的前提。

设计边界（**刻意最小**，与 ``ma_crossover`` 同规格）
--------------------------------------------------
- 只有两个参数：``window``（滚动窗口长度）/ ``threshold``（偏离阈值）；
- z-score 判据：``z_t = (close_t - mean_window) / std_window``；
- ``z_t > +threshold`` -> 价格偏高 -> **反向开空/持空**（目标仓位 ``-1.0``）；
- ``z_t < -threshold`` -> 价格偏低 -> **反向开多/持多**（目标仓位 ``+1.0``）；
- 回归到均值附近（``|z_t| <= exit_threshold``）-> **平仓**（目标仓位 ``0.0``）；
- **无**止损、**无**仓位管理（固定 ±1.0 满仓）、**无**过滤条件、**无**加仓；
- 只跑一组常见参数，**不做**参数搜索、**不做**多组比较。

「反向开仓」在「只做多」与「允许多空」下的口径（**必须显式裁定**）
----------------------------------------------------------------
原任务书措辞是「偏离超过阈值就反向开仓」。在加密货币永续
（``BTC/USDT:USDT``）上做空是合法的，因此本实现**允许多空**
（``allow_short=True`` 为默认），目标仓位取值 ``{+1, 0, -1}``。

若把「反向」理解为「只做多的反向」（即偏高超阈值时空仓），则设
``allow_short=False`` —— 此时偏高的目标仓位为 ``0.0``。这个开关是**显式
参数**（不是隐藏默认），并且会进入冻结指纹，避免「策略语义漂移而不留痕」。

**本轮选择 ``allow_short=True``**：多空对称才能让均值回归的逻辑完整呈现
（否则「偏高超阈值」与「回归平仓」两种情形都产出 0 仓位，策略退化为
「只在偏低时做多」的单边择时），也才与趋势跟随策略形成真正的类型对照。

时序正确性（**关键，防未来函数**）
----------------------------------
与 ``ma_crossover`` **完全同一口径**：信号必须 ``.shift(1)`` 后才能用于收益
归属。本模块把它放在**唯一**的转换点 :func:`signals_to_equity` 里：

    在 bar ``t`` 的收益 ``r_t = close_t/close_{t-1} - 1`` 由 **bar ``t-1`` 收盘后**
    确定的仓位 ``position_{t-1}`` 承担。

即 ``equity_t = equity_{t-1} * (1 + position_{t-1} * r_t)``。

⚠️ **本模块绝不 import ``ma_crossover``**（两个策略必须独立可比，任一方的
改动不得静默影响另一方）。代价是 :func:`signals_to_equity` 与
``ma_crossover.signals_to_equity`` 的函数体**逐位相同** —— 这是**有意的
复制**，并有跨策略**契约等价性测试**（同一 ``close`` + 同一 ``target_position``
喂给两者必须产出逐位相同的 ``equity`` / ``position_held`` / ``meta``）把
「不得漂移」变成可执行断言。**若未来要合并成公共实现，必须先改那组测试。**

成本模型
--------
按既有 ``data/config.yaml`` 的 ``costs``（``fees=0.001`` / ``slippage=0.0005``），
在**仓位发生变化的 bar** 上扣除单边成本（``|Δposition|`` 加权 —— 对
``-1 -> +1`` 的反手换仓会正确扣两倍成本）。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd


#: 策略标识（D15：``strategy_id != trial_id != experiment_id``）。
STRATEGY_ID: str = "mean_reversion"

#: 策略版本 —— **只有策略逻辑语义变化才递增**。
#: 参数搜索**不**递增 strategy_version（D15）。
STRATEGY_VERSION: str = "mean_reversion-0.1.0"

#: 策略参数字段（供冻结指纹使用）。
#: 含 ``allow_short``：它改变目标仓位取值域，属**策略语义**，必须进指纹。
PARAMETER_NAMES: tuple[str, ...] = (
    "window",
    "threshold",
    "exit_threshold",
    "allow_short",
)

#: 默认的平仓档（回落到 ``|z|`` 以内即平仓）。它是策略语义的一部分，
#: 因此也是**参数**而非隐藏常数；``None`` 表示「用 ``threshold`` 本身」。
DEFAULT_EXIT_THRESHOLD: float | None = None


@dataclass(frozen=True)
class MeanReversionParams:
    """均值回归策略参数（**刻意最小**）。

    - ``window``：滚动均值 / 标准差的窗口长度（bar 数），必须 ``>= 2``；
    - ``threshold``：开仓阈值，须有限且 ``> 0``；
    - ``exit_threshold``：平仓阈值，须 ``0 <= exit_threshold < threshold``；
      ``None`` 表示「等于 ``threshold``」（即「回到阈值以内就平」—— 最宽松档；
      此时开/平仓同日可判，但不会同日反手，因为状态式判定只产出一种状态）；
    - ``allow_short``：是否允许做空（``False`` = 只做多，偏高超阈值时空仓）。

    **没有**止损参数、**没有**仓位大小参数、**没有**过滤参数 —— 不是遗漏，
    是刻意的边界。
    """

    window: int
    threshold: float
    exit_threshold: float | None = DEFAULT_EXIT_THRESHOLD
    allow_short: bool = True

    def __post_init__(self) -> None:
        if isinstance(self.window, bool) or not isinstance(self.window, int):
            raise TypeError("window 必须是 int")
        if self.window < 2:
            raise ValueError(f"window 必须 >= 2（收到 {self.window}）")
        thr = float(self.threshold)
        if not np.isfinite(thr) or thr <= 0.0:
            raise ValueError(f"threshold 必须是有限正数（收到 {self.threshold!r}）")
        if self.exit_threshold is not None:
            ex = float(self.exit_threshold)
            if not np.isfinite(ex) or ex < 0.0:
                raise ValueError(
                    f"exit_threshold 必须是非负有限数或 None（收到 {self.exit_threshold!r}）"
                )
            if ex >= thr:
                raise ValueError(
                    f"必须 exit_threshold < threshold（收到 exit={ex}, threshold={thr}）"
                )
        if not isinstance(self.allow_short, bool):
            raise TypeError("allow_short 必须是 bool")

    @property
    def effective_exit_threshold(self) -> float:
        """真正用于平仓判定的阈值（``None`` -> ``threshold``）。"""
        return float(self.threshold) if self.exit_threshold is None else float(self.exit_threshold)

    def to_dict(self) -> dict[str, Any]:
        """冻结/指纹用的 canonical 字典（**只有参数**，不含元数据）。"""
        return {
            "window": self.window,
            "threshold": float(self.threshold),
            "exit_threshold": (
                None if self.exit_threshold is None else float(self.exit_threshold)
            ),
            "allow_short": bool(self.allow_short),
        }


def compute_signals(
    close: pd.Series, params: MeanReversionParams, *, roll: bool = False
) -> pd.Series:
    """由 close 序列产生**目标仓位**（``+1.0`` / ``0.0`` / ``-1.0``）。

    判据（**状态式**，非事件式 —— 避免「穿越当日」的边界解释歧义）：

    - ``z_t = (close_t - mean_t) / std_t``，其中 ``mean`` / ``std`` 是
      ``window`` 个 bar 的滚动均值 / 滚动**样本**标准差（``ddof=1``）；
    - ``z_t > +threshold``  -> 偏高 -> 目标仓位 ``-1.0``（``allow_short=False`` 时 ``0.0``）；
    - ``z_t < -threshold``  -> 偏低 -> 目标仓位 ``+1.0``；
    - ``|z_t| <= exit_threshold`` -> 回归均值附近 -> 目标仓位 ``0.0``；
    - ``exit_threshold < |z_t| <= threshold`` -> **保持前一状态**（迟滞带，
      避免在阈值附近抖动反复换仓；也因此**不会**在同一 bar 同时满足开/平条件）；
    - 前 ``window`` 个 bar 统计量未成形（或 ``std == 0``）-> 目标仓位 ``0.0``
      （warm-up，不产生任何仓位、也不产生换仓成本）。

    ``roll=True`` 与 ``roll=False`` 在本实现中语义相同（窗口不足即 0，
    **不**向前回填）—— 保留该形参只为与 ``ma_crossover`` 的接口保持对称。

    ⚠️ 返回的是 **bar ``t`` 收盘后可知**的目标仓位。**不能**直接用它归属
    bar ``t`` 的收益 —— 必须经 :func:`signals_to_equity`（内含 ``shift(1)``）。
    """
    s = pd.Series(close, dtype="float64")
    w = int(params.window)
    mean = s.rolling(w, min_periods=w).mean()
    std = s.rolling(w, min_periods=w).std(ddof=1)
    # std == 0 是退化区间（窗口内价格恒定）—— 不得产出 ±inf 的 z。
    std_valid = std.where(std > 0.0)

    z = (s - mean) / std_valid

    open_thr = float(params.threshold)
    exit_thr = params.effective_exit_threshold
    short_leg = -1.0 if params.allow_short else 0.0

    # 事件式三分量，再用「迟滞 + 持有至反向信号」组合成状态式序列。
    long_entry = (z < -open_thr).fillna(False).to_numpy(dtype=bool)      # 偏低 -> 做多
    short_entry = (z > open_thr).fillna(False).to_numpy(dtype=bool)      # 偏高 -> 做空/空仓
    flat_exit = (z.abs() <= exit_thr).fillna(False).to_numpy(dtype=bool)  # 回归 -> 平仓
    warmup = (~std_valid.notna()).to_numpy(dtype=bool)                    # 未成形 -> 强制空仓

    n = len(s)
    out = np.zeros(n, dtype="float64")
    state = 0.0
    for i in range(n):
        if warmup[i]:
            state = 0.0
        elif flat_exit[i]:
            state = 0.0
        elif long_entry[i]:
            state = 1.0
        elif short_entry[i]:
            state = short_leg
        # 迟滞带（exit_thr < |z| <= open_thr）：state 不变
        out[i] = state

    res = pd.Series(out, index=s.index, name="target_position")
    return res


def signals_to_equity(
    close: pd.Series,
    target_position: pd.Series,
    *,
    starting_capital: float,
    fees: float = 0.0,
    slippage: float = 0.0,
) -> tuple[pd.Series, pd.Series, dict[str, Any]]:
    """把**目标仓位**转成**真实权益曲线**（唯一时序转换点）。

    返回 ``(equity, position_held, meta)``：

    - ``position_held_t = target_position_{t-1}``（``shift(1)``）；
    - ``r_t = close_t / close_{t-1} - 1``；
    - ``pnl_t = position_held_t * r_t - cost_t``，其中
      ``cost_t = |position_held_t - position_held_{t-1}| * (fees + slippage)``；
    - ``equity_t = equity_{t-1} * (1 + pnl_t)``，``equity_0 = starting_capital``。

    与 ``ma_crossover.signals_to_equity`` **逐位相同的口径**（有意复制，见模块
    docstring）。空头仓位下 ``position_held_t = -1`` ⇒ 价格下跌时 ``pnl > 0``，
    「做空获利」由此自动成立；反手（``-1 -> +1``）在换仓 bar 上按 ``|Δ| = 2``
    扣成本。

    首 bar 处理（**保守**）：``position_held_0 = 0``、``r_0 = 0``。
    """
    s = pd.Series(close, dtype="float64")
    tgt = pd.Series(target_position, dtype="float64").reindex(s.index)

    # ⚠️ 必须与 ma_crossover 同构：reindex 会把「索引不同」**静默对齐**
    # （长度相同就变成 NaN 填充），错位由此不可见。先用原始索引抓出它。
    _raw = pd.Series(target_position, dtype="float64")
    if len(_raw) != len(s) or not _raw.index.equals(s.index):
        raise ValueError("target_position 与 close 的索引必须一致")

    if len(s) != len(tgt) or not tgt.index.equals(s.index):
        raise ValueError("target_position 与 close 的索引必须一致")

    # ---- 时序：bar t 持有的是 bar t-1 收盘后确定的仓位 ----
    pos = tgt.shift(1).fillna(0.0)

    rets = s.pct_change().fillna(0.0)

    # ---- 成本：仓位变化的那一 bar 单边扣费（|Δ| 加权，反手扣两倍） ----
    turnover = (pos - pos.shift(1).fillna(0.0)).abs()
    cost_rate = float(fees) + float(slippage)
    cost = turnover * cost_rate

    pnl = pos * rets - cost
    gross = (1.0 + pnl).cumprod()
    equity = gross * float(starting_capital)
    equity.name = "equity"

    meta = {
        "starting_capital": float(starting_capital),
        "fees": float(fees),
        "slippage": float(slippage),
        "n_bars": int(len(s)),
        "n_bars_in_market": int((pos != 0.0).sum()),
        "n_bars_long": int((pos > 0.0).sum()),
        "n_bars_short": int((pos < 0.0).sum()),
        "n_position_changes": int((turnover > 0).sum()),
        "total_turnover": float(turnover.sum()),
        "total_cost_rate": float(cost.sum()),
    }
    return equity, pos, meta


def build_equity_for_segment(
    close: pd.Series,
    params: MeanReversionParams,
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


def bar_returns(
    close: pd.Series,
    target_position: pd.Series,
    *,
    fees: float = 0.0,
    slippage: float = 0.0,
) -> pd.Series:
    """策略**逐 bar 收益**序列（DSR 的输入序列）。

    与 :func:`signals_to_equity` 用**同一套**仓位 / 成本口径
    （``pnl_t = pos_t * r_t - cost_t``），因此「Sharpe / 收益序列 / 样本量」
    三者同源 —— 这是 DSR 输入可信的前提（不是另算一套）。
    """
    s = pd.Series(close, dtype="float64")
    _raw = pd.Series(target_position, dtype="float64")
    if len(_raw) != len(s) or not _raw.index.equals(s.index):
        raise ValueError("target_position 与 close 的索引必须一致")
    tgt = pd.Series(target_position, dtype="float64").reindex(s.index)
    if len(s) != len(tgt) or not tgt.index.equals(s.index):  # pragma: no cover - 防御
        raise ValueError("target_position 与 close 的索引必须一致")
    pos = tgt.shift(1).fillna(0.0)
    rets = s.pct_change().fillna(0.0)
    turnover = (pos - pos.shift(1).fillna(0.0)).abs()
    pnl = pos * rets - turnover * (float(fees) + float(slippage))
    pnl.name = "strategy_bar_return"
    return pnl
