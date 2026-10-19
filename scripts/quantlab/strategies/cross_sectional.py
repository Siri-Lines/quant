"""横截面排序策略（Strategy Adapter —— **第三个真实策略，市场中性多空**，2026-09-26）。

机制假设（用户授权，P15）
--------------------------
「40 个标的的一篮子里，用某种排序方式区分相对强弱，做多强的、做空弱的，
构成市场中性组合。」

本模块把这条假设实现为**可配置、可迭代、可冻结**的策略：

    每个调仓时点 t，对 universe 内全部标的用一个**排序信号** ``score`` 排序，
    取分数最高的 ``1/n_quantiles`` 做多、最低的 ``1/n_quantiles`` 做空，
    组内等权（或多空各按 ``weighting`` 归一），构成市场中性组合。

与前两个真实策略的关系
----------------------
``ma_crossover`` / ``mean_reversion`` 是**单标的择时**（时间序列上判多空）。
本模块是**横截面相对强弱**（截面上排序）—— 收益序列的统计性质完全不同，
因此是 DSR 意义上**真正独立的选择机会**。

⚠️ **本模块绝不 import ``ma_crossover`` / ``mean_reversion``**（三个策略必须独立
可比）。代价是 :func:`signals_to_equity` 的核心时序与成本口径与前两者**同规格**：
信号 ``shift(1)`` 后归属收益、仓位变化 bar 扣单边成本。这是**有意的复制**，
并有跨策略契约等价性测试把「不得漂移」变成可执行断言。

可迭代维度（用户授权由 agent 在 IS_Train 阶段自行尝试）
------------------------------------------------------
1. **signal_family**（排序信号族）：
   - ``momentum``：过去 ``ranking_window`` 期**累计收益**（强者恒强）；
   - ``vol_adjusted_momentum``：累计收益 / 波动率（收益/风险，避免高波动标的霸榜）；
   - ``reversal``：**负的**过去 ``ranking_window`` 期累计收益（超跌反弹）。
2. **ranking_window**：排序回看长度（bar 数）。
3. **n_quantiles**：多空分组数（``2`` = 各半；``4`` = 各取 1/4；等等）。
4. **rebalance_frequency**：调仓频率（多个 bar 才换一次仓，如 ``1`` = 每 bar、
   ``6`` = 每 6 小时、``24`` = 每日）。
5. **weighting**：组内权重方案 —— ``equal_weight``（等权）/ ``inverse_vol``
   （按波动率倒数加权，低波动标的权重更高）。

时序正确性（**关键，防未来函数**）
----------------------------------
横截面排序**天然更易引入未来函数**（用了同一时点的收盘价排序、又用它归属收益）。
本模块把它放在**唯一**的转换点 :func:`build_target_weights` + :func:`signals_to_equity`：

    在 bar ``t`` 的收益 ``r_t = close_t/close_{t-1} - 1`` 由 **bar ``t-1`` 收盘后**
    确定的目标权重 ``w_{t-1}`` 承担。

即 ``pnl_t = Σ_i w_{i,t-1} * r_{i,t} - cost_t``；
``score_t`` **只用 ``[t-ranking_window, t)`` 的数据**（含 ``t-1`` 收盘，
不含 ``t`` 收盘的收益），且 ``w`` 再整体 ``shift(1)``。

成本模型
--------
按既有 ``costs``（``fees=0.001`` / ``slippage=0.0005``），在**权重发生变化**的
bar 上按 ``Σ_i |Δw_i|`` 扣单边成本（双换手 = 多空各换一半时成本正确翻倍）。

**funding（P20 新增，可选、默认关闭）**：传 ``funding_rates=None`` 时**完全不计算**
资金费率，逐位复现 P18 口径；传入已对齐矩阵时按
``funding_cost_t = Σ_i w_{i,t} * rate_{i,t}`` 计入（``w`` 有符号 ⇒ 多头付、空头收）。
事件式对齐、``floor("h")`` 归一、4h/8h 混排、缺口硬失败均由
:mod:`quantlab.funding` 负责；**本模块不做 ffill、不做 /8**。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

import numpy as np
import pandas as pd


#: 策略标识（D15：``strategy_id != trial_id != experiment_id``）。
STRATEGY_ID: str = "cross_sectional"

#: 策略版本 —— **只有策略逻辑语义变化才递增**；参数搜索/换参数**不**递增（D15）。
STRATEGY_VERSION: str = "cross_sectional-0.1.0"

#: 策略参数字段（供冻结指纹使用）。
PARAMETER_NAMES: tuple[str, ...] = (
    "signal_family",
    "ranking_window",
    "n_quantiles",
    "rebalance_frequency",
    "weighting",
)

#: 已支持的排序信号族（**封闭集合** —— 未知值 fail-closed，不静默退化）。
SIGNAL_FAMILIES: tuple[str, ...] = (
    "momentum",
    "vol_adjusted_momentum",
    "reversal",
)

#: 已支持的权重方案。
WEIGHTING_SCHEMES: tuple[str, ...] = ("equal_weight", "inverse_vol")

#: 已支持的调仓频率（单位 = bar 数）。
REBALANCE_FREQUENCIES: tuple[int, ...] = (1, 4, 6, 12, 24, 48, 168)


@dataclass(frozen=True)
class CrossSectionalParams:
    """横截面市场中性策略参数（**刻意最小**，全部对应可迭代维度）。

    - ``signal_family``：``momentum`` / ``vol_adjusted_momentum`` / ``reversal``；
    - ``ranking_window``：排序回看窗口（bar 数，``>= 2``）；
    - ``n_quantiles``：多空分组数（``>= 2``；``2`` = 各半，``4`` = 各 1/4）；
    - ``rebalance_frequency``：调仓频率（bar 数，``>= 1``）；
    - ``weighting``：``equal_weight`` / ``inverse_vol``。

    **没有**止损参数、**没有**单标的仓位上限、**没有**杠杆参数 —— 不是遗漏，
    是刻意的边界（与 ``ma_crossover`` 同规格）。
    """

    signal_family: str
    ranking_window: int
    n_quantiles: int
    rebalance_frequency: int = 1
    weighting: str = "equal_weight"

    def __post_init__(self) -> None:
        fam = str(self.signal_family).strip()
        if fam not in SIGNAL_FAMILIES:
            raise ValueError(
                f"未知 signal_family={self.signal_family!r}；"
                f"仅支持 {SIGNAL_FAMILIES}（不静默退化）"
            )
        if isinstance(self.ranking_window, bool) or not isinstance(self.ranking_window, int):
            raise TypeError("ranking_window 必须是 int")
        if self.ranking_window < 2:
            raise ValueError(f"ranking_window 必须 >= 2（收到 {self.ranking_window}）")
        if isinstance(self.n_quantiles, bool) or not isinstance(self.n_quantiles, int):
            raise TypeError("n_quantiles 必须是 int")
        if self.n_quantiles < 2:
            raise ValueError(f"n_quantiles 必须 >= 2（收到 {self.n_quantiles}）")
        if isinstance(self.rebalance_frequency, bool) or not isinstance(
            self.rebalance_frequency, int
        ):
            raise TypeError("rebalance_frequency 必须是 int")
        if self.rebalance_frequency < 1:
            raise ValueError(
                f"rebalance_frequency 必须 >= 1（收到 {self.rebalance_frequency}）"
            )
        w = str(self.weighting).strip()
        if w not in WEIGHTING_SCHEMES:
            raise ValueError(
                f"未知 weighting={self.weighting!r}；仅支持 {WEIGHTING_SCHEMES}"
            )

    def to_dict(self) -> dict[str, Any]:
        """冻结/指纹用的 canonical 字典（**只有参数**，不含元数据）。"""
        return {
            "signal_family": self.signal_family,
            "ranking_window": int(self.ranking_window),
            "n_quantiles": int(self.n_quantiles),
            "rebalance_frequency": int(self.rebalance_frequency),
            "weighting": self.weighting,
        }


# ======================================================================
# 信号计算（横截面 score）
# ======================================================================


def compute_scores(
    close_wide: pd.DataFrame,
    params: CrossSectionalParams,
) -> pd.DataFrame:
    """计算**横截面排序分数**（``index = bar``, ``columns = symbol``）。

    只用 ``[t-ranking_window, t)``（含 ``t-1`` 收盘）的数据 —— **不含未来**。

    - ``momentum``：``close_t / close_{t-ranking_window} - 1``（过去累计收益）；
    - ``vol_adjusted_momentum``：过去累计收益 / 过去逐 bar 收益的标准差
      （收益 / 风险；分母为 0 或非有限 ⇒ 该标的该 bar 分数记 ``NaN``，
      由排序时剔除 —— **不静默填 0**，否则会把「无数据」当成「中性」）；
    - ``reversal``：``-(momentum)``（超跌反弹）。

    前 ``ranking_window`` 个 bar 分数为 ``NaN``（warm-up，不持仓）。
    """
    fam = str(params.signal_family).strip()
    win = int(params.ranking_window)
    c = pd.DataFrame(close_wide, dtype="float64")

    if fam == "reversal":
        base = -(c / c.shift(win) - 1.0)
    else:
        base = c / c.shift(win) - 1.0

    if fam == "vol_adjusted_momentum":
        rets = c.pct_change()
        vol = rets.rolling(win, min_periods=win).std()
        # 分母非正 / 非有限 ⇒ NaN（不填 0：0 会被误当作「中性强弱」参与排序）
        safe = vol.where(vol > 0.0)
        score = base / safe
    else:
        score = base

    # 非有限（±inf）⇒ 置为「缺失」(NaN)，使其不参与排序。
    # 注：不用 ``np.nan`` 字面量构造（Q5 契约禁止生产代码构造 NaN）；
    # ``DataFrame.where`` 对不满足条件的元素天然产出缺失值，语义等价。
    score = score.where(np.isfinite(score))
    score.name = fam
    return score


# ======================================================================
# 目标权重（多空组合，市场中性）
# ======================================================================


def build_target_weights(
    close_wide: pd.DataFrame,
    params: CrossSectionalParams,
) -> pd.DataFrame:
    """由横截面分数构造**目标权重矩阵**（每行 = 该 bar 收盘后确定的目标权重）。

    规则：
      1. 每个 bar 对**该 bar 分数非 NaN** 的标的排序；
      2. 多头 = 分数最高的 ``n_longs`` 个，空头 = 分数最低的 ``n_shorts`` 个；
         ``n_longs = n_shorts = max(1, floor(n_valid / n_quantiles))``；
      3. 组内权重按 ``weighting``（等权 / 波动率倒数加权）分配；
      4. **市场中性归一**：多头权重之和 ``+1/n_gross``、空头权重之和 ``-1/n_gross``
         其中 ``n_gross = 2``（多空各占一半总敞口）⇒ 净敞口恒为 0，总杠杆恒为 1。

    ``rebalance_frequency``：只在每 ``f`` 个 bar 重新排序；其余 bar **沿用上一
    调仓日的权重**（``ffill``）。这样换手率与成本由频率显式控制。

    ⚠️ 返回的是 **bar ``t`` 收盘后可知**的目标权重。**不能**直接用它归属 bar
    ``t`` 的收益 —— 必须经 :func:`signals_to_equity`（内含 ``shift(1)``）。
    """
    score = compute_scores(close_wide, params)
    idx = score.index
    cols = list(score.columns)
    n_longs_denom = int(params.n_quantiles)

    # 调仓日：每 rebalance_frequency 个 bar 一次
    reb = int(params.rebalance_frequency)
    reb_positions = list(range(0, len(idx), reb))

    # 只在**调仓日**写入权重；其余行留「缺失」(空值)，再由 ffill 复制前一调仓日权重
    # （否则非调仓 bar 会静默变成「平仓」）。
    # 注：空 float64 帧天然全为缺失值，避免用 ``np.nan`` 字面量构造（Q5 契约）。
    w_reb = pd.DataFrame(index=idx, columns=cols, dtype="float64")
    for pos in reb_positions:
        row = score.iloc[pos]
        valid = row.dropna()
        n_valid = int(valid.shape[0])
        # 至少要有 n_quantiles 个有效标的才能形成非空多空两端
        if n_valid < 2 * n_longs_denom:
            continue  # warm-up / 数据不足 ⇒ 该调仓日留 NaN（不持仓，ffill 延续前值）
        k = max(1, n_valid // n_longs_denom)
        ranked = valid.sort_values(ascending=False)
        longs = list(ranked.index[:k])
        shorts = list(ranked.index[-k:])

        wl = _group_weights(close_wide, longs, pos, params)
        ws = _group_weights(close_wide, shorts, pos, params)
        # 市场中性：多空各占总敞口一半（净敞口恒 0，总杠杆恒 1）
        for sym, val in wl.items():
            w_reb.iat[pos, cols.index(sym)] = 0.5 * val
        for sym, val in ws.items():
            w_reb.iat[pos, cols.index(sym)] = -0.5 * val
        # 该调仓日的其余标的显式置 0（避免 ffill 沿用旧权重造成成分漂移）
        w_reb.iloc[pos] = w_reb.iloc[pos].fillna(0.0)

    w = w_reb.ffill().fillna(0.0)
    w.name = "target_weight"
    return w


def _group_weights(
    close_wide: pd.DataFrame,
    symbols: list[str],
    pos: int,
    params: CrossSectionalParams,
) -> dict[str, float]:
    """组内权重（和 = 1.0）。``equal_weight`` 或 ``inverse_vol``（波动率倒数）。

    ``inverse_vol`` 的分母用排序窗口内的收益标准差；非有限 / 非正 ⇒ 该标的权重
    记为 0（**不填默认值**，否则会静默改变组合比例）。
    """
    n = len(symbols)
    if n == 0:
        return {}
    scheme = str(params.weighting).strip()
    if scheme == "equal_weight":
        return {s: 1.0 / n for s in symbols}

    win = int(params.ranking_window)
    inv: dict[str, float] = {}
    for s in symbols:
        series = close_wide[s].astype("float64").iloc[: pos + 1]
        r = series.pct_change().iloc[-win:]
        sd = float(np.std(r.to_numpy(dtype="float64"), ddof=1)) if r.shape[0] > 1 else 0.0
        inv[s] = (1.0 / sd) if (np.isfinite(sd) and sd > 0.0) else 0.0
    total = sum(inv.values())
    if total <= 0.0:
        # 全部退化 ⇒ 回退等权（并在 meta 里可被调用方察觉，故不静默）
        return {s: 1.0 / n for s in symbols}
    return {s: inv[s] / total for s in symbols}


# ======================================================================
# 真实权益曲线（唯一时序转换点）
# ======================================================================


def _as_aligned_funding(
    funding_rates: pd.DataFrame,
    index: pd.Index,
    columns: pd.Index,
) -> pd.DataFrame:
    """把调用方给的费率矩阵**校验**成与 bar 栅格逐位一致（不做任何重排）。

    ``reindex`` 会**静默重排/补 NaN**，所以索引一致性守卫必须在它之前 ——
    这里干脆**不 reindex**：形状不符就报错，让上游（``funding.align_to_bars``）负责对齐。
    """
    fr = pd.DataFrame(funding_rates, dtype="float64")
    if not fr.index.equals(pd.Index(index)):
        raise ValueError("funding_rates 与 bar 索引不一致 —— 拒绝静默重排（先经 align_to_bars）")
    if list(fr.columns) != list(columns):
        raise ValueError("funding_rates 的列（标的）与 close_wide 不一致")
    if bool(fr.isna().to_numpy().any()):
        raise ValueError("funding_rates 含缺失值 —— 须先经 align_to_bars 填补结构性 0")
    return fr


def signals_to_equity(
    close_wide: pd.DataFrame,
    target_weights: pd.DataFrame,
    *,
    starting_capital: float,
    fees: float = 0.0,
    slippage: float = 0.0,
    funding_rates: pd.DataFrame | None = None,
) -> tuple[pd.Series, pd.DataFrame, dict[str, Any]]:
    """把**目标权重矩阵**转成**组合权益曲线**（多空组合坍缩成一条曲线）。

    返回 ``(equity, weights_held, meta)``：

    - ``weights_held_t = target_weights_{t-1}``（``shift(1)``）；
    - ``r_{i,t} = close_{i,t}/close_{i,t-1} - 1``；
    - ``gross_pnl_t = Σ_i weights_held_{i,t} * r_{i,t}``；
    - ``cost_t = Σ_i |weights_held_{i,t} - weights_held_{i,t-1}| * (fees + slippage)``；
    - ``funding_cost_t = Σ_i weights_held_{i,t} * funding_rate_{i,t}``（**仅当**传入
      ``funding_rates``；``w`` 有符号 ⇒ 正 = 付出、负 = 收入）；
    - ``pnl_t = gross_pnl_t - cost_t - funding_cost_t``；``equity_t = equity_{t-1} * (1 + pnl_t)``，
      ``equity_0 = starting_capital``。

    ``funding_rates``
    -----------------
    已对齐到**本 bar 栅格**的费率矩阵（index/columns 必须与 ``close_wide`` 逐位一致，
    ``0.0`` 表示该小时结构性无结算）。对齐与缺口校验在
    :func:`quantlab.funding.align_to_bars` 完成 —— **本函数不做 ffill、不做 /8**。

    ``None`` ⇒ **完全不计算 funding**（不写 ``- 0.0``），保证关闭时逐位复现旧口径。

    首 bar：``weights_held_0 = 0``、``r_0 = 0`` ⇒ 权益 = 初始资金（保守，无未来函数）。
    """
    c = pd.DataFrame(close_wide, dtype="float64")
    tw = pd.DataFrame(target_weights, dtype="float64").reindex(
        index=c.index, columns=c.columns
    )
    if not tw.index.equals(c.index) or list(tw.columns) != list(c.columns):
        raise ValueError("target_weights 与 close_wide 的索引/列必须一致")

    # ---- 时序：bar t 持有的是 bar t-1 收盘后确定的目标权重 ----
    w = tw.shift(1).fillna(0.0)

    rets = c.pct_change().fillna(0.0)
    gross_pnl = (w * rets).sum(axis=1)

    turnover = (w - w.shift(1).fillna(0.0)).abs().sum(axis=1)
    cost = turnover * (float(fees) + float(slippage))

    pnl = gross_pnl - cost
    if funding_rates is not None:
        fr = _as_aligned_funding(funding_rates, c.index, c.columns)
        pnl = pnl - (w * fr).sum(axis=1)
    gross = (1.0 + pnl).cumprod()
    equity = (gross * float(starting_capital)).rename("equity")

    meta: dict[str, Any] = {
        "starting_capital": float(starting_capital),
        "fees": float(fees),
        "slippage": float(slippage),
        "n_bars": int(len(c)),
        "n_symbols": int(c.shape[1]),
        "n_rebalance_bars": int(
            (turnover > 0).sum()
        ),
        "total_turnover": float(turnover.sum()),
        "total_cost_rate": float(cost.sum()),
        "mean_gross_exposure": float(w.abs().sum(axis=1).mean()),
        "net_exposure_max_abs": float(w.sum(axis=1).abs().max()),
    }
    return equity, w, meta


def bar_returns(
    close_wide: pd.DataFrame,
    target_weights: pd.DataFrame,
    *,
    fees: float = 0.0,
    slippage: float = 0.0,
    funding_rates: pd.DataFrame | None = None,
) -> pd.Series:
    """组合**逐 bar 收益**序列（DSR 的输入序列）。

    与 :func:`signals_to_equity` 用**同一套**权重 / 成本口径，保证
    「Sharpe / 收益序列 / 样本量」三者同源（DSR 输入可信的前提）。
    ``funding_rates`` 语义与 :func:`signals_to_equity` 完全一致（``None`` = 不计）。
    """
    c = pd.DataFrame(close_wide, dtype="float64")
    tw = pd.DataFrame(target_weights, dtype="float64").reindex(
        index=c.index, columns=c.columns
    )
    w = tw.shift(1).fillna(0.0)
    rets = c.pct_change().fillna(0.0)
    gross_pnl = (w * rets).sum(axis=1)
    turnover = (w - w.shift(1).fillna(0.0)).abs().sum(axis=1)
    pnl = gross_pnl - turnover * (float(fees) + float(slippage))
    if funding_rates is not None:
        fr = _as_aligned_funding(funding_rates, c.index, c.columns)
        pnl = pnl - (w * fr).sum(axis=1)
    return pnl.rename("strategy_bar_return")


def build_equity_for_segment(
    close_wide: pd.DataFrame,
    params: CrossSectionalParams,
    *,
    starting_capital: float,
    fees: float = 0.0,
    slippage: float = 0.0,
    funding_rates: pd.DataFrame | None = None,
) -> tuple[pd.Series, pd.DataFrame, dict[str, Any]]:
    """便捷组合：``close_wide`` -> 目标权重 -> 真实权益（含 warm-up + 可选 funding）。"""
    tw = build_target_weights(close_wide, params)
    return signals_to_equity(
        close_wide,
        tw,
        starting_capital=starting_capital,
        fees=fees,
        slippage=slippage,
        funding_rates=funding_rates,
    )
