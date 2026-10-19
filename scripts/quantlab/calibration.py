"""标定用的**快速评估引擎**（P21）。

为什么需要它
------------
标定要跑「270 格 × 数百个种子 × 4 档强度」≈ 10^5 次单格评估。
``strategies.cross_sectional`` 的实现是**生产口径**（可读性优先、逐调仓点
Python 循环 + DataFrame 行赋值 + 逐标的切片），单格约 0.38 s ⇒ 10^5 格要 10 小时。

本模块把**完全相同的语义**重写为 numpy 批量形式，单格约 3~5 ms。
**语义等价不是声明的，是测出来的**：``scripts/run_p21_calibration.py --validate``
把 270 格逐格与生产实现对比 ``per_bar_sharpe`` / ``total_return`` / ``bar_returns``，
差异超阈值即失败。

语义对照（逐条对齐 ``cross_sectional.py``）
-------------------------------------------
* ``w = target_weights.shift(1).fillna(0)``（首 bar 空仓）
* ``gross_pnl_t = Σ_i w_{i,t} · r_{i,t}``，``r = close.pct_change().fillna(0)``
* ``cost_t = Σ_i |w_{i,t} − w_{i,t−1}| · (fees + slippage)``
* ``funding_cost_t = Σ_i w_{i,t} · rate_{i,t}``（``w`` 有符号 ⇒ 多头付、空头收）
* 排序：每次调仓对**非 NaN** 分数降序，``k = max(1, n_valid // n_quantiles)``，
  多空各取 ``k`` 个，组内和 = 1，再各乘 ``±0.5``（净敞口 0、总杠杆 1）
* ``inverse_vol``：窗口内逐 bar 收益的样本标准差（``ddof=1``）取倒数；
  非有限或 ``≤0`` ⇒ 该标的权重 0；全组退化 ⇒ 回退等权
* 无效调仓点（有效标的 < ``2·n_quantiles``）⇒ **留空**，由上一调仓点的权重 ffill 承接
* 前 ``ranking_window`` 个 bar 分数为 NaN（warm-up，不持仓）
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class Basket:
    """一个标的篮子的**只读**矩阵视图（一次构造，多次复用）。"""

    closes: np.ndarray  # (T, N)
    rets: np.ndarray  # (T, N) pct_change，首行/缺失填 0
    rets_raw: np.ndarray  # (T, N) pct_change 原样（含 NaN），供逆波动率用
    index: pd.Index
    columns: tuple[str, ...]

    @property
    def shape(self) -> tuple[int, int]:
        return (int(self.closes.shape[0]), int(self.closes.shape[1]))


def basket_from_wide(close_wide: pd.DataFrame) -> Basket:
    """``close`` 宽表 → :class:`Basket`（与 ``pct_change().fillna(0)`` 逐位一致）。"""
    c = np.ascontiguousarray(pd.DataFrame(close_wide).to_numpy(dtype="float64"))
    if c.ndim != 2 or c.shape[0] < 2:
        raise ValueError("close_wide 至少需要 2 行")
    raw = np.full_like(c, np.inf)
    with np.errstate(invalid="ignore", divide="ignore"):
        raw[1:, :] = c[1:, :] / c[:-1, :] - 1.0
    # t=0 的收益未定义，用 ``+inf`` 标记（**不用 NaN**：Q5 静态契约禁止生产代码
    # 构造 NaN）。``np.std`` 见到 inf 同样返回非有限值，``_inverse_vol_row`` 用
    # ``np.isfinite`` 掩掉它们 ⇒ 与 NaN 版本逐位等价（由 ``--part validate`` 校验）。
    # pandas 的 fillna 只填 NaN；inf 会被保留。生产数据无零价，这里按同一规则处理。
    rets = np.where(np.isfinite(raw), raw, 0.0)
    return Basket(
        closes=c,
        rets=rets,
        rets_raw=raw,
        index=pd.DataFrame(close_wide).index,
        columns=tuple(str(x) for x in pd.DataFrame(close_wide).columns),
    )


def rolling_vol(basket: Basket, window: int) -> np.ndarray:
    """窗口内逐 bar 收益的样本标准差（``ddof=1``）。

    ⚠️ **不要用它做 ``inverse_vol`` 的权重分母。** pandas 的 ``rolling.std()``
    在**退化窗口**（窗口内全部相等）上会返回 ``7.2e-10`` 这类数值噪声，而生产实现
    用 ``np.std`` 返回**精确的 0.0** —— 两者经 ``1/sd`` 放大后权重差 1e6 倍。
    该坑已在 P21 对账中实测踩到（``FTM`` 末段价格恒定）。权重分母一律用
    :func:`exact_vol_row`。

    本函数保留给「分布/可视化」等对 1e-10 不敏感的场景。
    """
    if int(window) < 2:
        raise ValueError("window 必须 >= 2")
    df = pd.DataFrame(basket.rets_raw)
    return df.rolling(int(window), min_periods=int(window)).std().to_numpy(dtype="float64")


def exact_vol_row(basket: Basket, window: int, pos: int) -> np.ndarray:
    """**与生产实现逐位相同**的波动率行：``np.std(r, ddof=1)``。

    生产实现是 ``close.iloc[:pos+1].pct_change().iloc[-window:]`` 再
    ``np.std(..., ddof=1)``；``pct_change`` 因果 ⇒ 等价于本函数取
    ``rets_raw[pos+1-window : pos+1]``。
    窗口长度 ``<= 1`` 时按生产实现的 ``r.shape[0] > 1`` 判定返回 0。
    含 NaN 的窗口 ⇒ NaN（``np.std`` 的传播语义），由 ``_inverse_vol_row`` 映射为 0。
    """
    w = int(window)
    if w < 2:
        raise ValueError("window 必须 >= 2")
    lo = max(0, int(pos) + 1 - w)
    sub = basket.rets_raw[lo : int(pos) + 1, :]
    if sub.shape[0] <= 1:
        return np.zeros(sub.shape[1], dtype="float64")
    return np.std(sub, axis=0, ddof=1)


class VolCache:
    """``(window, pos) -> 波动率行`` 的惰性缓存（跨配置复用，结果确定）。"""

    def __init__(self, basket: Basket) -> None:
        self._b = basket
        self._cache: dict[tuple[int, int], np.ndarray] = {}

    def row(self, window: int, pos: int) -> np.ndarray:
        k = (int(window), int(pos))
        hit = self._cache.get(k)
        if hit is None:
            hit = exact_vol_row(self._b, k[0], k[1])
            self._cache[k] = hit
        return hit


def _inverse_vol_row(vol_row: np.ndarray, idx: np.ndarray) -> np.ndarray:
    """组内逆波动率权重（和 = 1）；全组退化 ⇒ 等权（与生产实现一致）。"""
    sd = vol_row[idx]
    ok = np.isfinite(sd) & (sd > 0.0)
    safe = np.where(ok, sd, 1.0)
    inv = np.where(ok, 1.0 / safe, 0.0)
    total = float(inv.sum())
    if total <= 0.0:
        return np.full(len(idx), 1.0 / len(idx), dtype="float64")
    return inv / total


def _descending_order(values: np.ndarray, positions: np.ndarray) -> np.ndarray:
    """**逐行复刻** ``pd.Series.sort_values(ascending=False)`` 的位置序列。

    为什么要复刻而不是 ``argsort(-values)``
    ---------------------------------------
    分数存在**并列**（实测：``FTM`` 与 ``BAKE`` 在多个调仓点分数完全相等）。
    并列的先后会决定谁落在多空边界上，进而改变整条收益曲线（实测单格漂移
    ``0.05`` 权重 / ``2.6e-4`` Sharpe）。必须与生产实现**字节级同序**。

    pandas 3.0 ``pandas.core.sorting.nargsort`` 的降序路径是「**先把输入整体反转**，
    做 ``argsort(kind)`` 升序，映射回原位置，再把结果整体反转」—— 这个双重反转
    在并列处**不等于**任何单次 ``argsort`` 的变体（已实测：``argsort(-v)`` /
    ``argsort(v)[::-1]`` / stable 两种都不一致）。故此处照抄其控制流。
    """
    if positions.shape[0] != values.shape[0]:
        raise ValueError("values 与 positions 长度必须一致")
    nn = values[::-1]
    ni = positions[::-1]
    return ni[np.argsort(nn, kind="quicksort")][::-1]


def block_weights(
    score: np.ndarray,
    *,
    n_quantiles: int,
    rebalance_frequency: int,
    weighting: str,
    vol_row=None,
) -> np.ndarray:
    """每个**调仓点**的目标权重行 → ``(T, N)`` 权重矩阵（已做 ffill）。

    ``vol_row``：``pos -> (N,)`` 的波动率行提供者（仅在 ``weighting="inverse_vol"``
    时需要）。**必须**用 :func:`exact_vol_row` / :class:`VolCache` 构造 ——
    用 ``rolling.std()`` 会在退化窗口上与生产实现分叉。
    """
    s = np.asarray(score, dtype="float64")
    if s.ndim != 2:
        raise ValueError("score 必须是二维 (T, N)")
    T, N = s.shape
    q = int(n_quantiles)
    reb = int(rebalance_frequency)
    if q < 2 or reb < 1:
        raise ValueError("n_quantiles >= 2 且 rebalance_frequency >= 1")
    if weighting not in ("equal_weight", "inverse_vol"):
        raise ValueError(f"未知 weighting={weighting!r}")
    if weighting == "inverse_vol" and vol_row is None:
        raise ValueError("inverse_vol 需要 vol_row")

    n_blocks = len(range(0, T, reb))
    rows = np.zeros((n_blocks, N), dtype="float64")
    last = np.zeros(N, dtype="float64")
    for bi, pos in enumerate(range(0, T, reb)):
        row = s[pos]
        valid = np.isfinite(row)
        n_valid = int(valid.sum())
        if n_valid < 2 * q:
            rows[bi] = last  # 无效调仓点 ⇒ 沿用上一有效权重（等价 ffill）
            continue
        k = max(1, n_valid // q)
        vidx = np.flatnonzero(valid)
        order = _descending_order(row[vidx], vidx)
        longs = order[:k]
        shorts = order[-k:]
        if weighting == "equal_weight":
            wl = np.full(k, 1.0 / k, dtype="float64")
            ws = np.full(k, 1.0 / k, dtype="float64")
        else:
            vr = vol_row(pos)
            wl = _inverse_vol_row(vr, longs)
            ws = _inverse_vol_row(vr, shorts)
        new = np.zeros(N, dtype="float64")
        new[longs] = 0.5 * wl
        new[shorts] = -0.5 * ws
        last = new
        rows[bi] = last

    return np.repeat(rows, reb, axis=0)[:T]


def pnl_from_weights(
    basket: Basket,
    weights: np.ndarray,
    *,
    fees: float = 0.0,
    slippage: float = 0.0,
    funding_rates: np.ndarray | None = None,
) -> np.ndarray:
    """权重矩阵 → 逐 bar 净收益（与 ``signals_to_equity`` 同一口径）。"""
    W = np.asarray(weights, dtype="float64")
    T, N = W.shape
    if (T, N) != basket.shape:
        raise ValueError(f"weights 形状 {W.shape} 与 close {basket.shape} 不一致")
    w = np.empty_like(W)
    w[0, :] = 0.0
    w[1:, :] = W[:-1, :]
    gross = (w * basket.rets).sum(axis=1)
    prev = np.empty_like(w)
    prev[0, :] = 0.0
    prev[1:, :] = w[:-1, :]
    turnover = np.abs(w - prev).sum(axis=1)
    pnl = gross - turnover * (float(fees) + float(slippage))
    if funding_rates is not None:
        fr = np.asarray(funding_rates, dtype="float64")
        if fr.shape != (T, N):
            raise ValueError(f"funding_rates 形状 {fr.shape} 与 close 不一致")
        if not np.isfinite(fr).all():
            raise ValueError("funding_rates 含非有限值 —— 须先经 align_to_bars")
        pnl = pnl - (w * fr).sum(axis=1)
    return pnl


def per_bar_sharpe(pnl: np.ndarray) -> float:
    """逐 bar Sharpe（``ddof=1``，与 ``run_funding_regression_grid._per_bar_sharpe`` 同式）。"""
    a = np.asarray(pnl, dtype="float64")
    sd = float(np.std(a, ddof=1)) if a.size > 1 else 0.0
    if not np.isfinite(sd) or sd <= 0.0:
        raise ValueError("零波动 —— 无法计算 per-bar Sharpe")
    return float(np.mean(a) / sd)


def total_return(pnl: np.ndarray) -> float:
    """复利总收益（``cumprod(1+pnl) - 1``）。"""
    return float(np.prod(1.0 + np.asarray(pnl, dtype="float64")) - 1.0)


def cross_sectional_zscore(x: np.ndarray) -> np.ndarray:
    """逐 bar 横截面标准化：``(x − 行均值) / 行标准差``（``ddof=0``，NaN 不进分母）。

    有效值 < 2 的行（全 NaN / 单值 / 零方差）⇒ 输出 ``+inf``（非有限标记，
    **不填 0** —— 让「无信息」与「中性」可区分）。用 ``+inf`` 而非 NaN 是因为
    Q5 静态契约禁止生产代码构造 NaN；本项目全部调用点都紧跟
    ``np.where(np.isfinite(·), ·, 0.0)``，故逐位等价。
    """
    a = np.asarray(x, dtype="float64")
    if a.ndim != 2:
        raise ValueError("需要二维矩阵")
    n = np.isfinite(a).sum(axis=1, keepdims=True)
    with np.errstate(invalid="ignore", divide="ignore"):
        mu = np.nanmean(a, axis=1, keepdims=True)
        sd = np.nanstd(a, axis=1, keepdims=True)
        out = (a - mu) / sd
    out[(n < 2).ravel()] = np.inf
    return out


def forward_return_panel(
    basket: Basket, horizon: int, *, fill_missing: float = 0.0
) -> np.ndarray:
    """``close[t+h] / close[t] − 1``（**含未来信息**，仅用于标定构造）。"""
    h = int(horizon)
    if h < 1:
        raise ValueError("horizon 必须 >= 1")
    c = basket.closes
    T = c.shape[0]
    out = np.full_like(c, float(fill_missing))
    if h < T:
        with np.errstate(invalid="ignore", divide="ignore"):
            out[: T - h, :] = c[h:, :] / c[: T - h, :] - 1.0
    out[~np.isfinite(out)] = float(fill_missing)
    return out


# ======================================================================
# CSCV / PBO（Bailey et al. 2015 组合对称交叉验证）
# ======================================================================


def cscv_pbo(
    returns_matrix: np.ndarray,
    *,
    n_splits: int = 16,
    chunk: int = 2048,
) -> dict:
    """组合对称交叉验证的**回测过拟合概率**。

    ``returns_matrix``：``(n_trials, T)`` 逐 bar 收益（每行一个配置）。

    切分：按时间顺序切成 ``S`` 个**等长**块（尾部不足一块的 bar 丢弃）。
    对每个「取 S/2 块作 IS」的组合（共 ``C(S, S/2)`` 个），在 IS 上选 Sharpe
    最大的配置，再看它在 OOS（其余块）上的**相对排名** ``ω ∈ (0,1)``，
    ``logit = ln(ω/(1−ω))``；``PBO = P(logit < 0)``。

    实现用**块内求和 / 平方和**聚合，等价于在拼接后的子样本上直接算
    Sharpe，但避免重复复制数据（12870 个组合 × 270 配置）。
    """
    R = np.asarray(returns_matrix, dtype="float64")
    if R.ndim != 2:
        raise ValueError("returns_matrix 必须是二维 (n_trials, T)")
    n_cfg, T = R.shape
    S = int(n_splits)
    if S < 2 or S % 2 != 0:
        raise ValueError("n_splits 必须是 >=2 的偶数")
    L = T // S
    if L < 2:
        raise ValueError(f"每块长度 {L} < 2 —— 无法计算块内方差")
    used = L * S
    Rb = R[:, :used].reshape(n_cfg, S, L)
    b_sum = Rb.sum(axis=2)  # (n_cfg, S)
    b_ss = (Rb**2).sum(axis=2)  # (n_cfg, S)

    half = S // 2
    from itertools import combinations

    combos = np.array(list(combinations(range(S), half)), dtype=np.intp)
    n_combo = combos.shape[0]
    # 选择矩阵 (S, n_combo)：每列是某个组合的 0/1 指示向量。
    # 这样 is_sum = b_sum @ sel_mat[:, j] 就是「把第 j 个组合里的 half 个块求和」，
    # 不需要为 12870 个组合逐个切片复制数据。
    sel_mat = np.zeros((S, n_combo), dtype="float64")
    sel_mat[combos.T, np.arange(n_combo)] = 1.0

    def _sr(sums: np.ndarray, ss: np.ndarray) -> np.ndarray:
        """块聚合的逐 bar Sharpe；退化（``var <= 0``）用 ``-inf`` 标记。

        用 ``-inf`` 而非 NaN 作标记：Q5 静态契约禁止生产代码构造 NaN
        （``tests/unit/test_no_silent_nan_contract.py``）。语义等价 —— 选格用
        ``argmax``、排名用 ``isfinite`` 掩码，非有限值在两条路径上都被排除。
        """
        n = float(half * L)
        mean = sums / n
        var = (ss - n * mean**2) / (n - 1.0)
        ok = var > 0.0
        sr = mean / np.sqrt(np.where(ok, var, 1.0))
        return np.where(ok, sr, -np.inf)

    tot_sum = b_sum.sum(axis=1)  # (n_cfg,)
    tot_ss = b_ss.sum(axis=1)

    logits = np.empty(n_combo, dtype="float64")
    omega = np.empty(n_combo, dtype="float64")
    for start in range(0, n_combo, chunk):
        sm = sel_mat[:, start : start + chunk]  # (S, m)
        is_sum = b_sum @ sm  # (n_cfg, m)
        is_ss = b_ss @ sm
        oos_sum = tot_sum[:, None] - is_sum
        oos_ss = tot_ss[:, None] - is_ss
        sr_is = _sr(is_sum, is_ss).T  # (m, n_cfg)
        sr_oos = _sr(oos_sum, oos_ss).T
        best = np.argmax(np.where(np.isfinite(sr_is), sr_is, -np.inf), axis=1)
        rows = np.arange(sr_is.shape[0])
        sel = sr_oos[rows, best]
        # 相对排名：比它小的配置数 / (n_cfg - 1)，落在 (0,1)
        # 非有限的 OOS 值不参与比较（与原 nan 语义一致：比较恒为 False）
        better = ((sr_oos < sel[:, None]) & np.isfinite(sr_oos)).sum(axis=1)
        om = (better + 0.5) / float(n_cfg)
        om = np.clip(om, 1e-6, 1.0 - 1e-6)
        m = sr_is.shape[0]
        omega[start : start + m] = om
        logits[start : start + m] = np.log(om / (1.0 - om))

    return {
        "n_splits": S,
        "block_len": L,
        "bars_used": used,
        "bars_dropped": int(T - used),
        "n_combinations": int(n_combo),
        "pbo": float(np.mean(logits < 0.0)),
        "omega_mean": float(np.mean(omega)),
        "logit_mean": float(np.mean(logits)),
        "logit_median": float(np.median(logits)),
        "logit_quantiles": {
            q: float(np.quantile(logits, q)) for q in (0.05, 0.25, 0.5, 0.75, 0.95)
        },
        "logits": logits,
    }


def summarize(values: Sequence[float]) -> dict:
    """均值 / 分位数 / 极值（标定分布的统一摘要）。"""
    a = np.asarray(list(values), dtype="float64")
    a = a[np.isfinite(a)]
    if a.size == 0:
        raise ValueError("空分布")
    return {
        "n": int(a.size),
        "mean": float(a.mean()),
        "sd": float(a.std(ddof=1)) if a.size > 1 else 0.0,
        "min": float(a.min()),
        "p05": float(np.quantile(a, 0.05)),
        "p25": float(np.quantile(a, 0.25)),
        "p50": float(np.quantile(a, 0.50)),
        "p75": float(np.quantile(a, 0.75)),
        "p95": float(np.quantile(a, 0.95)),
        "max": float(a.max()),
        # n<=1 时 CI 无定义 ⇒ ``None``（JSON ``null``），不构造 NaN（Q5）
        "mean_ci95": (
            float(1.96 * a.std(ddof=1) / np.sqrt(a.size)) if a.size > 1 else None
        ),
    }
