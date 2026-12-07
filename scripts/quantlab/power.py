"""P22-B 功效引擎：**合成**横截面数据的「网格搜索 + 两种门槛口径」测算。

⚠️ **本模块的一切输出都是标定用的探针，不是策略业绩。**
注入信号 ``score = a × zscore(下一再平衡周期收益) + zscore(噪声)`` 使用了**未来信息**，
因此它不可交易；它只用来在「已知真实强度」的前提下测量检测框架的功效。

设计要点（与 P18/P21 的差异都在这里，报告里逐条列出）：

* 网格结构与 P18 同构：``3 家族 × 5 窗口 × 3 分位 × 3 再平衡 × 2 加权 = 270``；
  但**再平衡维度改为「信号周期的 1/2/4 倍」**（``reb = f × {1,2,4}``），
  因为单元格本身带一个频率 ``f``（日 24h / 周 168h / 月 720h）。
* 合成世界里「家族 / 窗口」只是 **15 个独立面板的标签**（不同噪声抽样）；
  ``reversal`` 面板取 ``-panel``（等价负 alpha）。
* 权重、成本、换手、pnl 的语义**逐条对齐** ``quantlab.calibration`` 的 P21 实现
  （bar t 用 t−1 收盘决定的权重；bar 0 空仓；换手只在调仓 bar 扣）。

内存模型（P22 的硬约束，见报告「复现参数」一节）
------------------------------------------------
单元格最大为 ``M=100 × T=8 年 = 70080 bar``，单个 ``(T, M)`` float64 面板 = 56 MB。
若同时持有 15 个面板（+ 15 个信号面板）= 1.7 GB，超出本机可用内存。因此：

* 面板**永不批量持有**：逐个 ``(family, window)`` 生成 → 立刻压成 ``order``（``(nreb, M)``，
  小两个数量级）→ 释放。峰值 = 1 个面板。
* 权重块 ``(nreb, M×k)`` 按 ``WEIGHT_CHUNK_BYTES`` 切片，最坏 ``k=90`` 时切成 4 段。
* 需要整条 pnl 序列的判据（DSR / ENB）**逐列**算，不落地 ``(T, 270)``（151 MB）。

这些都不改变数值：分块只改变矩阵乘的**分组**，每个输出列的求和仍沿 ``M`` 维一次完成
（``chunk == k`` 时与不分块走完全相同的代码路径，逐位相同 —— 由 ``--part validate`` 验证）。
"""

from __future__ import annotations

import numpy as np

from quantlab.evaluation import dsr as dsrmod

ANNUALIZATION = 8760.0
HOURS_PER_YEAR = 8760.0

#: 单次累加里权重块 ``(nreb, M×k)`` 的字节上限（控制峰值内存）
WEIGHT_CHUNK_BYTES = 64 * 1024 * 1024

# ---------------------------------------------------------------- 网格定义
FAMILIES = ("momentum", "vol_adjusted_momentum", "reversal")
WINDOWS = (24, 72, 168, 336, 720)
QS = (2, 4, 8)
REB_MULTS = (1, 2, 4)
WTS = ("equal_weight", "inverse_vol")

#: 缩减网格（30 格）的选法 —— **只用参数标签，不看任何收益**：
#: 保留全部家族与全部窗口（它们决定「面板多样性」这一真正的选择来源），
#: 分位取两端的 2 / 8（放弃中位 4），再平衡固定为 1×f，加权固定为等权。
REDUCED_QS = (2, 8)
REDUCED_REB_MULTS = (1,)
REDUCED_WTS = ("equal_weight",)


def grid_configs(kind: str = "full") -> list[tuple[str, int, int, int, str]]:
    """返回 ``[(family, window, q, reb_mult, weighting), ...]``。"""
    if kind == "full":
        return [
            (f, w, q, r, wt)
            for f in FAMILIES
            for w in WINDOWS
            for q in QS
            for r in REB_MULTS
            for wt in WTS
        ]
    if kind == "reduced":
        return [
            (f, w, q, r, wt)
            for f in FAMILIES
            for w in WINDOWS
            for q in REDUCED_QS
            for r in REDUCED_REB_MULTS
            for wt in REDUCED_WTS
        ]
    raise ValueError(f"未知网格类型 {kind!r}")


def n_panels() -> int:
    return len(FAMILIES) * len(WINDOWS)


def panel_ids() -> list[tuple[str, int]]:
    return [(fam, win) for fam in FAMILIES for win in WINDOWS]


# ---------------------------------------------------------------- 相关结构
def _nearest_psd(c: np.ndarray, floor: float = 1e-8) -> np.ndarray:
    """对称化 + 特征值截断，保证可做 Cholesky。"""
    a = 0.5 * (c + c.T)
    w, v = np.linalg.eigh(a)
    w = np.clip(w, floor, None)
    b = (v * w) @ v.T
    d = np.sqrt(np.diag(b))
    b = b / np.outer(d, d)
    np.fill_diagonal(b, 1.0)
    return 0.5 * (b + b.T)


def corr_from_empirical(rets_is: np.ndarray, m: int) -> np.ndarray:
    """以 IS_Train 40 符号的**经验相关矩阵**为参照，给出 m×m 相关矩阵。

    ``m <= n``：取前 m 个符号的对角块（符号顺序固定 = PIT 名单顺序）。
    ``m >  n``：块对角复制经验矩阵，块间相关 = 经验矩阵上三角均值。
    """
    c0 = np.corrcoef(rets_is, rowvar=False)
    n = c0.shape[0]
    if m <= n:
        return _nearest_psd(c0[:m, :m])
    off = c0[np.triu_indices(n, 1)].mean()
    reps = int(np.ceil(m / n))
    blocks = [[_nearest_psd(c0) if (i == j) else np.full((n, n), off) for j in range(reps)]
              for i in range(reps)]
    big = np.block(blocks)
    return _nearest_psd(big[:m, :m])


def corr_dispersed(m: int, *, within: float = 0.4, across: float = 0.1) -> np.ndarray:
    """块结构：块内 ``within``、块间 ``across``，块数 ``>= 5``。"""
    nb = max(5, int(round(m / 10.0)))
    nb = min(nb, m)
    idx = np.arange(m) % nb
    c = np.where(idx[:, None] == idx[None, :], within, across).astype("float64")
    np.fill_diagonal(c, 1.0)
    return _nearest_psd(c)


def gen_returns(corr: np.ndarray, sigma: np.ndarray, t_bars: int, seed: int) -> np.ndarray:
    """iid 多元正态收益（逐 bar），行 = 时间、列 = 标的。"""
    m = corr.shape[0]
    if sigma.shape[0] != m:
        raise ValueError("sigma 与 corr 维度不一致")
    rng = np.random.default_rng(int(seed))
    try:
        chol = np.linalg.cholesky(corr)
    except np.linalg.LinAlgError:  # pragma: no cover - 已被 _nearest_psd 兜住
        w, v = np.linalg.eigh(corr)
        chol = v * np.sqrt(np.clip(w, 1e-10, None))
    z = rng.standard_normal((int(t_bars), m))
    out = (z @ chol.T) * sigma[None, :]
    del z
    return out


# ---------------------------------------------------------------- 信号
def fwd_return(rets: np.ndarray, h: int) -> np.ndarray:
    """``prod_{i=1..h}(1+r_{t+i}) − 1``（**含未来信息**，仅标定用）。"""
    t, m = rets.shape
    h = int(h)
    out = np.zeros((t, m), dtype="float64")
    if h >= t:
        return out
    g = np.cumprod(1.0 + rets, axis=0)
    out[: t - h, :] = g[h:, :] / g[: t - h, :] - 1.0
    del g
    return out


def zscore_cs(x: np.ndarray) -> np.ndarray:
    """逐 bar 横截面标准化；无效行（有效值 < 2 / 零方差）标 ``+inf``（Q5：不造 NaN）。"""
    n = np.isfinite(x).sum(axis=1, keepdims=True)
    with np.errstate(invalid="ignore", divide="ignore"):
        mu = np.nanmean(x, axis=1, keepdims=True)
        sd = np.nanstd(x, axis=1, keepdims=True)
        out = (x - mu) / sd
    out[(n < 2).ravel()] = np.inf
    return out


def noise_panel(t_bars: int, m: int, seed: int) -> np.ndarray:
    """单个已横截面标准化的噪声面板（``(t_bars, m)``）。"""
    z = np.random.default_rng(int(seed)).standard_normal((int(t_bars), m))
    return zscore_cs(z)


def inject(zfwd: np.ndarray, a: float, z: np.ndarray) -> np.ndarray:
    """``a × z(未来收益) + z(噪声)``，就地写入临时数组并释放 ``z`` 之外的副本。

    ``a == 0`` 时直接返回 ``z`` 本身（纯噪声世界，省一次 ``(T, M)`` 拷贝）。
    """
    if float(a) == 0.0:
        return z
    p = z
    p += float(a) * np.asarray(zfwd, dtype="float64")
    p[~np.isfinite(p)] = 0.0
    return p


# ---------------------------------------------------------------- 权重 / pnl
def rebalance_rows(t_bars: int, reb: int) -> np.ndarray:
    return np.arange(0, int(t_bars), int(reb), dtype=np.int64)


def _inv_vol_leg(sd: np.ndarray) -> np.ndarray:
    """组内逆波动率权重（和 = 1）；全组退化 ⇒ 等权（与生产 ``_inverse_vol_row`` 一致）。"""
    k = sd.shape[1]
    ok = np.isfinite(sd) & (sd > 0.0)
    inv = np.where(ok, 1.0 / np.where(ok, sd, 1.0), 0.0)
    tot = inv.sum(axis=1, keepdims=True)
    even = np.full((sd.shape[0], k), 1.0 / k, dtype="float64")
    return np.where(tot > 0.0, inv / np.where(tot > 0.0, tot, 1.0), even)


def order_matrix(score: np.ndarray, rows: np.ndarray) -> np.ndarray:
    """调仓点处的**降序位次** ``(len(rows), M)``（复刻 pandas 降序路径）。

    与 ``block_weights`` 的慢路径完全同序（整体反转 → 升序 argsort → 映射 → 再反转）。
    """
    s = np.asarray(score, dtype="float64")
    sub = s[rows, :]
    m = sub.shape[1]
    perm = np.argsort(sub[:, ::-1], axis=1, kind="quicksort")
    return (m - 1 - perm)[:, ::-1]


def weights_from_order(
    order: np.ndarray,
    *,
    n_quantiles: int,
    weighting: str,
    vol_rows: np.ndarray | None = None,
) -> np.ndarray:
    """给定降序位次构造目标权重（多腿 +0.5、空腿 −0.5；腿宽 ``M // q``）。"""
    nreb, m = order.shape
    q = int(n_quantiles)
    if q < 2:
        raise ValueError("n_quantiles >= 2")
    k = max(1, m // q)
    if 2 * q > m:
        return np.zeros((nreb, m), dtype="float64")  # 生产语义：n_valid < 2q ⇒ ffill（初始为空仓）
    w = np.zeros((nreb, m), dtype="float64")
    longs = order[:, :k]
    shorts = order[:, -k:]
    if weighting == "equal_weight":
        np.put_along_axis(w, longs, 0.5 / k, axis=1)
        np.put_along_axis(w, shorts, -0.5 / k, axis=1)
    elif weighting == "inverse_vol":
        if vol_rows is None:
            raise ValueError("inverse_vol 需要 vol_rows")
        vr = np.asarray(vol_rows, dtype="float64")
        np.put_along_axis(
            w, longs, 0.5 * _inv_vol_leg(np.take_along_axis(vr, longs, axis=1)), axis=1
        )
        np.put_along_axis(
            w, shorts, -0.5 * _inv_vol_leg(np.take_along_axis(vr, shorts, axis=1)), axis=1
        )
    else:
        raise ValueError(f"未知加权 {weighting!r}")
    return w


def block_weights(
    score: np.ndarray,
    rows: np.ndarray,
    *,
    n_quantiles: int,
    weighting: str,
    vol_rows: np.ndarray | None = None,
) -> np.ndarray:
    """调仓点目标权重 ``(len(rows), M)`` —— **逐条复刻** ``quantlab.calibration.block_weights``。

    语义（与 P21 引擎完全相同，已用逐位对账验证）：

    * 腿宽 ``k = max(1, n_valid // q)`` —— ``q`` 是**分位桶数**，不是腿宽；
    * 多腿 ``+0.5 × w``、空腿 ``−0.5 × w``（每腿内部权重和 = 1）；
    * 有效标的 ``< 2q`` 的调仓点 ⇒ **沿用上一有效权重**（等价 ffill）；
    * 排序复刻 ``pandas.core.sorting.nargsort`` 的降序路径（整体反转 → 升序 argsort
      → 映射回原位 → 再反转），保证并列时与生产同序。

    合成数据无并列、无缺失，故本函数与 ``weights_from_order(order_matrix(...))``
    逐位一致；保留它只为「与生产同一条代码路径」的可读性与慢路径测试。
    """
    s = np.asarray(score, dtype="float64")
    if s.ndim != 2:
        raise ValueError("score 必须是二维 (T, N)")
    nreb = int(rows.shape[0])
    m = s.shape[1]
    q = int(n_quantiles)
    if q < 2:
        raise ValueError("n_quantiles >= 2")
    if weighting == "inverse_vol" and vol_rows is None:
        raise ValueError("inverse_vol 需要 vol_rows")

    sub = s[rows, :]  # (nreb, M)
    valid = np.isfinite(sub)
    nv = valid.sum(axis=1)
    out = np.zeros((nreb, m), dtype="float64")

    full = (nv >= 2 * q) & (nv == m)  # 合成数据几乎恒为真；否则走慢路径
    if full.any():
        blk = sub[full, :]
        perm = np.argsort(blk[:, ::-1], axis=1, kind="quicksort")
        order = (m - 1 - perm)[:, ::-1]  # 复刻 pandas 降序
        k = max(1, m // q)
        longs = order[:, :k]
        shorts = order[:, -k:]
        w = np.zeros_like(blk)
        if weighting == "equal_weight":
            np.put_along_axis(w, longs, 0.5 / k, axis=1)
            np.put_along_axis(w, shorts, -0.5 / k, axis=1)
        else:
            vr = np.asarray(vol_rows, dtype="float64")[full, :]
            np.put_along_axis(
                w, longs, 0.5 * _inv_vol_leg(np.take_along_axis(vr, longs, axis=1)), axis=1
            )
            np.put_along_axis(
                w, shorts, -0.5 * _inv_vol_leg(np.take_along_axis(vr, shorts, axis=1)), axis=1
            )
        out[full, :] = w

    if not full.all():
        last = np.zeros(m, dtype="float64")
        for bi in range(nreb):
            if full[bi]:
                last = out[bi, :]
                continue
            row = sub[bi, :]
            vmask = np.isfinite(row)
            n_valid = int(vmask.sum())
            if n_valid < 2 * q:
                out[bi, :] = last
                continue
            vidx = np.flatnonzero(vmask)
            vals = row[vidx]
            order_local = vidx[::-1][np.argsort(vals[::-1], kind="quicksort")][::-1]
            k = max(1, n_valid // q)
            new = np.zeros(m, dtype="float64")
            if weighting == "equal_weight":
                new[order_local[:k]] = 0.5 / k
                new[order_local[-k:]] = -0.5 / k
            else:
                new[order_local[:k]] = 0.5 * _inv_vol_leg(
                    vol_rows[bi, order_local[:k]][None, :]
                )[0]
                new[order_local[-k:]] = -0.5 * _inv_vol_leg(
                    vol_rows[bi, order_local[-k:]][None, :]
                )[0]
            last = new
            out[bi, :] = new
    return out


def vol_prefix(rets: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """``(Σx, Σx²)`` 的零行前缀和 —— 每个单元格只算一次，供所有窗口复用。"""
    t, m = rets.shape
    cs = np.zeros((t + 1, m), dtype="float64")
    cq = np.zeros((t + 1, m), dtype="float64")
    np.cumsum(rets, axis=0, out=cs[1:])
    np.cumsum(rets * rets, axis=0, out=cq[1:])
    return cs, cq


def vol_from_prefix(
    cs: np.ndarray, cq: np.ndarray, window: int, rows: np.ndarray
) -> np.ndarray:
    """由前缀和还原调仓点处的滚动样本标准差（``ddof=1``）。"""
    w = int(window)
    if w < 2:
        raise ValueError("window 必须 >= 2")
    hi = rows + 1
    lo = np.maximum(0, hi - w)
    n = (hi - lo).astype("float64")[:, None]
    s1 = cs[hi, :] - cs[lo, :]
    s2 = cq[hi, :] - cq[lo, :]
    mean = s1 / n
    var = (s2 - n * mean**2) / np.maximum(n - 1.0, 1.0)
    sd = np.sqrt(np.clip(var, 0.0, None))
    sd[n[:, 0] < 2, :] = 0.0
    return sd


def vol_matrix(rets: np.ndarray, window: int, rows: np.ndarray) -> np.ndarray:
    """调仓点处逐标的滚动样本标准差（``ddof=1``，窗口含当期，``lo = max(0, pos+1−w)``）。

    用前缀和还原 ``Σx``/``Σx²``：与 ``np.std(ddof=1)`` 在数学上同义，
    数值差为浮点级（已与 ``calibration.exact_vol_row`` 对账，见报告）。
    频繁调用请改用 :func:`vol_prefix` + :func:`vol_from_prefix`（少一次 2×O(T·M) 扫描）。
    """
    cs, cq = vol_prefix(rets)
    return vol_from_prefix(cs, cq, window, rows)


def vol_table(
    rets: np.ndarray, f: int, *, rmult_list: tuple[int, ...] = REB_MULTS,
    windows: tuple[int, ...] = WINDOWS,
) -> dict[tuple[int, int], np.ndarray]:
    """``{(window, reb_mult): 波动率矩阵}`` —— **与随机种子无关**，每单元格算一次。

    逆波动率加权只用到这一张表；把它提到种子循环外面，是 P22 性能的关键。
    """
    cs, cq = vol_prefix(rets)
    t_bars = rets.shape[0]
    out: dict[tuple[int, int], np.ndarray] = {}
    for rm in rmult_list:
        rows = rebalance_rows(t_bars, int(rm) * int(f))
        for win in windows:
            out[(win, int(rm))] = vol_from_prefix(cs, cq, win, rows)
    del cs, cq
    return out


# ---------------------------------------------------------------- 累加（分块）
def orders_from_panel(
    panel: np.ndarray, *, f: int, rmult_list: tuple[int, ...]
) -> dict[tuple[int], np.ndarray]:
    """把一个面板在**各再平衡倍数**下的降序位次算好（面板随即可释放）。"""
    t_bars = panel.shape[0]
    return {
        int(rm): order_matrix(panel, rebalance_rows(t_bars, int(rm) * int(f)))
        for rm in rmult_list
    }


def accumulate_grid(
    rets: np.ndarray,
    orders: dict[tuple[str, int, int], np.ndarray],
    configs: list[tuple[str, int, int, int, str]],
    *,
    f: int,
    fees: float,
    slippage: float,
    vols: dict[tuple[int, int], np.ndarray] | None = None,
) -> dict[str, np.ndarray]:
    """对一组配置**只累计**逐 bar pnl 的一阶/二阶矩（不落地 pnl 矩阵）。

    ``orders``：``{(family, window, reb_mult): 降序位次 (nreb, M)}``。
    ``vols``：``vol_table`` 的产物；缺省时按需现算（慢，仅供单次调用）。
    返回 ``{"s1","s2","n","c"}``；``n`` = 参与统计的 bar 数（含 bar 0 的 0，与 P21 一致）。
    """
    t_bars, m = rets.shape
    c = len(configs)
    if c == 0:
        raise ValueError("空配置集")
    if int(f) < 1:
        raise ValueError("f 必须 >= 1")
    if t_bars < int(f) + 2:
        raise ValueError(f"T={t_bars} bar 不足以容纳 f={f}")
    cost_rate = float(fees) + float(slippage)
    s1 = np.zeros(c, dtype="float64")
    s2 = np.zeros(c, dtype="float64")

    by_reb: dict[int, list[int]] = {}
    for i, (_fam, _win, _q, rmult, _wt) in enumerate(configs):
        by_reb.setdefault(int(rmult), []).append(i)

    for rmult, idxs in sorted(by_reb.items()):
        reb = int(rmult) * int(f)
        rows = rebalance_rows(t_bars, reb)
        nreb = int(rows.shape[0])
        k = len(idxs)
        # 权重块 (nreb, M×ck) 的字节上限 ⇒ 分块宽度
        per = max(1, int(WEIGHT_CHUNK_BYTES // max(1, nreb * m * 8)))
        chunk = min(k, per)
        for c0 in range(0, k, chunk):
            jmax = min(k, c0 + chunk)
            local = [configs[idxs[j]] for j in range(c0, jmax)]
            ck = len(local)
            w_all = np.empty((nreb, m * ck), dtype="float64")
            for jj, (fam, win, q, _rm, wt) in enumerate(local):
                order = orders[(fam, win, rmult)]
                vr = None
                if wt == "inverse_vol":
                    vr = vols[(win, rmult)] if vols is not None else vol_matrix(rets, win, rows)
                w_all[:, jj * m : (jj + 1) * m] = weights_from_order(
                    order, n_quantiles=q, weighting=wt, vol_rows=vr
                )
            # 换手成本：块 b 相对块 b−1（首块相对空仓），**逐构造**算 (nreb, ck)
            turn = np.zeros((nreb, ck), dtype="float64")
            prev = np.zeros((1, m), dtype="float64")
            for jj in range(ck):
                blk = w_all[:, jj * m : (jj + 1) * m]
                stacked = np.vstack([prev, blk[:-1, :]])
                turn[:, jj] = np.abs(blk - stacked).sum(axis=1) * cost_rate
            w3 = w_all.reshape(nreb, ck, m)
            pos = np.asarray([idxs[j] for j in range(c0, jmax)], dtype=np.int64)
            # 块 b 覆盖 [b·reb+1, (b+1)·reb+1) ⇒ 在 ``rets[1:]`` 上是等长的连续段；
            # 只有最后一块可能不足。用**批量矩阵乘**一次算完，避免逐块 Python 循环。
            body = rets[1:, :]
            n_complete = nreb - 1
            nseg = n_complete * reb
            if n_complete > 0:
                seg3 = body[:nseg].reshape(n_complete, reb, m)
                x_all = seg3 @ w3[:n_complete].transpose(0, 2, 1)  # (n_complete, reb, ck)
                x_all[:, 0, :] -= turn[:n_complete, :]
                s1[pos] += x_all.sum(axis=(0, 1))
                s2[pos] += (x_all * x_all).sum(axis=(0, 1))
                del seg3, x_all
            tail = body[nseg:]
            if tail.shape[0] > 0:
                x = tail @ w3[n_complete].T
                x[0, :] -= turn[n_complete, :]
                s1[pos] += x.sum(axis=0)
                s2[pos] += (x * x).sum(axis=0)
                del x
            del w_all, w3, turn
    # n 取 T：bar 0 恒空仓（pnl=0），与 P21 ``per_bar_sharpe`` 把该 0 计入的口径一致
    return {"s1": s1, "s2": s2, "n": np.array([t_bars]), "c": np.array([c])}


def sharpe_from_moments(s1: np.ndarray, s2: np.ndarray, n: int) -> np.ndarray:
    """由 Σx、Σx² 还原逐 bar Sharpe（``ddof=1``）；**零方差列返回 ``-inf``**。

    为什么是 ``-inf`` 而不是 0：``M < 2q`` 时该配置的权重恒为零（腿宽 ``M // q`` 退化），
    pnl 全 0，它不是「夏普为 0 的策略」，而是**从不建仓**——把它算成 0 会让它在
    全负的网格里赢得 argmax，然后 DSR 在零方差上崩掉。
    ``-inf`` 与 P21 ``cscv_pbo._sr`` 的退化处理口径一致。
    """
    if n < 2:
        raise ValueError("n < 2")
    mean = s1 / n
    var = (s2 - n * mean**2) / (n - 1.0)
    ok = var > 0.0
    sr = mean / np.sqrt(np.where(ok, var, 1.0))
    return np.where(ok, sr, -np.inf)


def pnl_single(
    rets: np.ndarray,
    score: np.ndarray,
    *,
    reb: int,
    q: int,
    weighting: str = "equal_weight",
    fees: float = 0.0,
    slippage: float = 0.0,
    window: int | None = None,
) -> np.ndarray:
    """单配置的逐 bar pnl 序列（语义对齐 P21：bar 0 空仓、权重来自上一 bar）。"""
    t_bars, m = rets.shape
    rows = rebalance_rows(t_bars, reb)
    vr = vol_matrix(rets, window or int(reb), rows) if weighting == "inverse_vol" else None
    w = block_weights(score, rows, n_quantiles=q, weighting=weighting, vol_rows=vr)
    out = np.zeros(t_bars, dtype="float64")
    prev = np.zeros(m, dtype="float64")
    cost_rate = float(fees) + float(slippage)
    for b in range(rows.shape[0]):
        lo = int(rows[b]) + 1
        hi = int(rows[b + 1]) + 1 if b + 1 < rows.shape[0] else t_bars
        if hi <= lo:
            continue
        seg = rets[lo:hi, :] @ w[b, :]
        seg[0] -= np.abs(w[b, :] - prev).sum() * cost_rate
        out[lo:hi] = seg
        prev = w[b, :]
    return out


def pnl_from_order(
    rets: np.ndarray,
    order: np.ndarray,
    *,
    reb: int,
    q: int,
    weighting: str = "equal_weight",
    fees: float = 0.0,
    slippage: float = 0.0,
    window: int | None = None,
    vol_rows: np.ndarray | None = None,
) -> np.ndarray:
    """与 ``pnl_single`` 等价，但权重由**已算好的 order** 构造（避免重新生成面板）。"""
    t_bars, m = rets.shape
    rows = rebalance_rows(t_bars, reb)
    vr = vol_rows
    if weighting == "inverse_vol" and vr is None:
        vr = vol_matrix(rets, window or int(reb), rows)
    w = weights_from_order(order, n_quantiles=q, weighting=weighting, vol_rows=vr)
    out = np.zeros(t_bars, dtype="float64")
    prev = np.zeros(m, dtype="float64")
    cost_rate = float(fees) + float(slippage)
    for b in range(rows.shape[0]):
        lo = int(rows[b]) + 1
        hi = int(rows[b + 1]) + 1 if b + 1 < rows.shape[0] else t_bars
        if hi <= lo:
            continue
        seg = rets[lo:hi, :] @ w[b, :]
        seg[0] -= np.abs(w[b, :] - prev).sum() * cost_rate
        out[lo:hi] = seg
        prev = w[b, :]
    return out


# ---------------------------------------------------------------- 判据
def per_bar_sharpe(x: np.ndarray) -> float:
    s = np.asarray(x, dtype="float64")
    sd = float(s.std(ddof=1))
    if not np.isfinite(sd) or sd <= 0.0:
        return 0.0
    return float(s.mean() / sd)


def dsr_value(pnl: np.ndarray, n_trials: int) -> float:
    """项目自己的 DSR 纯函数；返回 ``value``（失败返回 ``None`` 时记 0.0）。"""
    import pandas as pd

    sr = per_bar_sharpe(pnl)
    mom = dsrmod.population_moments(pd.Series(pnl))
    inp = dsrmod.DSRInput(
        observed_sharpe=dsrmod.make_field(sr, "p22", frequency=dsrmod.FREQ_PER_BAR),
        trial_count=dsrmod.make_field(int(n_trials), "p22"),
        sample_size=dsrmod.make_field(int(len(pnl)), "p22"),
        skewness=dsrmod.make_field(
            mom["skewness"], "p22", estimator=dsrmod.MOMENT_ESTIMATOR_POPULATION
        ),
        kurtosis=dsrmod.make_field(
            mom["kurtosis_raw"], "p22", estimator=dsrmod.MOMENT_ESTIMATOR_POPULATION
        ),
        return_frequency=dsrmod.make_field("1h", "p22"),
    )
    res = dsrmod.deflated_sharpe_ratio(inp)
    if res.get("value") is None:
        return 0.0
    return float(res["value"])


def enb(pnl: np.ndarray, *, max_rows: int = 4000) -> float:
    """有效独立试验数 ``(Σλ)² / Σλ²``（相关系数矩阵特征值，等距抽样到 max_rows）。"""
    a = np.asarray(pnl, dtype="float64")
    t = a.shape[0]
    if t > max_rows:
        idx = np.linspace(0, t - 1, max_rows).astype(np.int64)
        a = a[idx, :]
    # 去掉零方差列（常量 pnl）避免 0/0
    sd = a.std(axis=0, ddof=1)
    keep = np.isfinite(sd) & (sd > 0.0)
    if keep.sum() < 2:
        return 0.0
    c = np.corrcoef(a[:, keep], rowvar=False)
    w = np.clip(np.linalg.eigvalsh(0.5 * (c + c.T)), 0.0, None)
    if (w**2).sum() <= 0.0:
        return 0.0
    return float((w.sum() ** 2) / (w**2).sum())


def sample_rows(t_bars: int, max_rows: int = 4000) -> np.ndarray:
    """ENB 用的等距抽样行号。"""
    if t_bars <= max_rows:
        return np.arange(t_bars, dtype=np.int64)
    return np.linspace(0, t_bars - 1, int(max_rows)).astype(np.int64)


def enb_from_orders(
    rets: np.ndarray,
    orders: dict[tuple[str, int, int], np.ndarray],
    configs: list[tuple[str, int, int, int, str]],
    *,
    f: int,
    fees: float,
    slippage: float,
    max_rows: int = 4000,
    vols: dict[tuple[int, int], np.ndarray] | None = None,
) -> dict[str, object]:
    """逐列算 pnl → 只留抽样行 → 拼 ``(min(T, max_rows), C)`` → ENB。"""
    t_bars = rets.shape[0]
    idx = sample_rows(t_bars, max_rows)
    mat = np.empty((idx.size, len(configs)), dtype="float64")
    vol_cache: dict[tuple[int, int], np.ndarray] = {}
    for j, (fam, win, q, rmult, wt) in enumerate(configs):
        vr = None
        if wt == "inverse_vol":
            ck = (win, int(rmult))
            if vols is not None:
                vr = vols[ck]
            else:
                if ck not in vol_cache:
                    vol_cache[ck] = vol_matrix(
                        rets, win, rebalance_rows(t_bars, int(rmult) * int(f))
                    )
                vr = vol_cache[ck]
        p = pnl_from_order(
            rets, orders[(fam, win, rmult)], reb=int(rmult) * int(f), q=q,
            weighting=wt, fees=fees, slippage=slippage, window=win, vol_rows=vr,
        )
        mat[:, j] = p[idx]
        del p
    val = enb(mat, max_rows=int(idx.size))
    return {"enb": val, "rows_used": int(idx.size), "n_configs": int(len(configs))}


def n_ties(score: np.ndarray, n_rows: int = 200) -> int:
    """并列分数计数（用于确认合成分数无并列；只查前 ``n_rows`` 行）。"""
    s = np.sort(np.asarray(score)[: int(n_rows), :], axis=1)
    return int((np.diff(s, axis=1) == 0.0).sum())
