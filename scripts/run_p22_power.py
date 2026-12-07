#!/usr/bin/env python
"""P22-B：功效曲线驱动（**合成数据标定**，不是策略评价）。

⚠️ 合成信号用了**未来收益**（``a × z(下一周期收益) + z(噪声)``），仅用于标定。

问题
----
「要有多少年数据、多少条独立下注，才能以 80% 把握检出真实年化夏普 0.5 / 1.0 的信号？」
功效的教科书定义：``P(拒绝 H0 | 总体参数 = 目标值)``。因此**同一单元格内的每个种子
必须重新抽一条收益率路径**（再加上新的信号噪声）——功率是对「样本」整体的概率，
不是对某一条幸运路径的条件概率。只重抽信号噪声会得到一个与路径绑定的条件功率，
在短样本上系统性高估。

世界与网格
----------
* 世界 = ``(M, 相关结构) × T 年 × 再平衡频率 f``；``M=100, T=8`` 时 ``(T, M)=70080×100``。
* ``corr = "crypto"``：IS_Train 40 符号经验相关（只读 IS_Train）；``"dispersed"``：块结构。
* 网格与 P18 同构：``3 家族 × 5 窗口 × 3 分位 × 3 再平衡倍数 × 2 加权 = 270``；
  缩减网格 30 格（**只用参数标签选，不看任何收益**）。
* 权重 / 成本 / 换手语义逐条对齐 ``quantlab.calibration``（P21），已逐位对账。

真实夏普的标定（``calibrate_a``）
---------------------------------
``score = a × z(下一再平衡周期收益) + z(噪声)``。``a`` 决定信噪比：

* ``a = 0`` ⇒ 纯噪声，组合夏普 ≈ 0；
* ``a → ∞`` ⇒ 排序由真实因子唯一决定（「已知真实因子」的极限格），夏普 → 该世界的上限。

**真实夏普 = 等权多空（q=2、再平衡 reb=f、零成本）在「a 对应的信噪比」下的总体年化夏普**，
按 ``(M, corr, f)`` 标定**一次**（与 T 无关：收益 iid ⇒ 逐 bar 夏普与样本长度无关），
用 ``N_CAL`` 条**独立路径 + 独立噪声**求均值，倍数迭代求 ``a``；
再用**另一批** ``N_CHECK`` 条独立路径复核「实现夏普 ≈ 目标夏普」，报偏差与标准误。

断点续跑（P21 曾因会话中断丢结果，本脚本按最小可重算单元落盘）
------------------------------------------------------------
``.p22_state/parts/`` 下：``_cal_M{m}_{corr}_f{f}.json``（标定，跨 T 共享）、
``{key}__null.json`` / ``{key}__t0.5.json`` / ``{key}__t1.0.json`` / ``{key}__enb.json``。
每 10 个种子刷一次盘。``{key}.json`` 由这些部分**纯派生**。
``--n-null`` / ``--n-sig`` 大于已存长度时只补算缺少的种子。
"""

from __future__ import annotations

import argparse
import json
import hashlib
import math
import sys
import time
from pathlib import Path
from typing import Any, Callable

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(_ROOT / "scripts"))

import numpy as np  # noqa: E402

import run_cross_sectional_iteration_pit as p18  # noqa: E402
from quantlab import calibration as cal  # noqa: E402
from quantlab import power as pw  # noqa: E402
from quantlab import utils  # noqa: E402

STATE_DIR = _ROOT / ".p22_state"
PARTS_DIR = STATE_DIR / "parts"

MS = (10, 40, 100)
CORRS = ("crypto", "dispersed")
TS = (1, 2, 3, 5, 8)
FS = (720, 168, 24)
SR_TARGETS = (0.5, 1.0)
GRIDS = ("full", "reduced")
RMULTS = (1, 2, 4)

N_NULL = 50
N_SIG = 50
SEED_NULL = 0
SEED_SIG = 1000
SEED_CAL = 5000
SEED_CHECK = 7000

T_CAL_YEARS = 8
N_CAL = 45
N_CHECK = 90
CAL_TOL = 0.08
CAL_MAX_ITER = 4

GEN_Q = 2
GEN_RM = 1
GEN_WT = "equal_weight"
GEN_PANEL = ("momentum", 24)

Z95 = 1.959963984540054
CHECKPOINT_EVERY = 10


def _log(msg: str) -> None:
    print(msg, flush=True)


def _u64(*parts: Any) -> int:
    h = hashlib.sha256(repr(parts).encode("utf-8")).digest()
    return int.from_bytes(h[:8], "big") % (2**63)


def cell_key(m: int, corr: str, t_years: int, f: int) -> str:
    return f"M{m}_{corr}_T{t_years}_f{f}"


def cal_key(m: int, corr: str, f: int) -> str:
    return f"_cal_M{m}_{corr}_f{f}"


def all_cells() -> list[tuple[int, str, int, int]]:
    return [(m, c, t, f) for m in MS for c in CORRS for t in TS for f in FS]


def wilson(k: int, n: int, z: float = Z95) -> list[float] | None:
    """比例的 Wilson 95% 区间（0/50 这类边界样本仍给有限宽度）。"""
    if n <= 0:
        return None
    p = k / n
    d = 1.0 + z * z / n
    c = p + z * z / (2.0 * n)
    h = z * math.sqrt(p * (1.0 - p) / n + z * z / (4.0 * n * n))
    return [max(0.0, (c - h) / d), min(1.0, (c + h) / d)]


# ------------------------------------------------------------------ 基础
class Base:
    """IS_Train 40 符号的收益（只读，**不触碰 IS_Validate / TRUE_OOS**）+ 成本口径。"""

    def __init__(self) -> None:
        cfg = utils.load_config()
        uni = p18._universe_info()
        close_wide = p18._load_basket_close(uni["symbols"], cfg, p18.Segment.IS_TRAIN)
        basket = cal.basket_from_wide(close_wide)
        del close_wide
        self.rets_is = np.ascontiguousarray(basket.rets[1:, :], dtype="float64")
        self.sigma_is = self.rets_is.std(axis=0, ddof=1)
        self.symbols = list(basket.columns)
        costs = cfg.get("costs", {}) if isinstance(cfg, dict) else {}
        self.fees = float(costs.get("fees", 0.0))
        self.slippage = float(costs.get("slippage", 0.0))
        self._corr: dict[tuple[str, int], np.ndarray] = {}

    def corr(self, kind: str, m: int) -> np.ndarray:
        k = (kind, m)
        if k not in self._corr:
            if kind == "crypto":
                self._corr[k] = pw.corr_from_empirical(self.rets_is, m)
            elif kind == "dispersed":
                self._corr[k] = pw.corr_dispersed(m)
            else:
                raise ValueError(kind)
        return self._corr[k]

    def sigma(self, m: int) -> np.ndarray:
        s = self.sigma_is
        return np.asarray([s[i % s.shape[0]] for i in range(m)], dtype="float64")

    def path(self, corr: str, m: int, t_years: int, seed: int) -> np.ndarray:
        """一条**全新**的合成收益路径（种子含 corr/m/T/seed）。"""
        t_bars = int(round(pw.HOURS_PER_YEAR * t_years))
        return pw.gen_returns(
            self.corr(corr, m), self.sigma(m), t_bars,
            _u64("path", corr, m, t_years, seed),
        )


def fwd_z(rets: np.ndarray, f: int) -> np.ndarray:
    """横截面标准化的「下一再平衡周期收益」（**含未来信息**，标定用）。"""
    fwd = pw.fwd_return(rets, f)
    z = pw.zscore_cs(fwd)
    del fwd
    z[~np.isfinite(z)] = 0.0
    return z


def _noise_seed(m: int, t_years: int, seed: int, pid: tuple[str, int]) -> int:
    return _u64("noise", m, t_years, seed, pid[0], pid[1])


# ------------------------------------------------------------------ 面板 / order
def build_orders_multi(
    rets: np.ndarray,
    f: int,
    zfwd: np.ndarray,
    a_of: dict[str, float],
    uses: list[str],
    panel_factory: Callable[[tuple[str, int]], np.ndarray],
) -> tuple[dict[str, dict[tuple[str, int, int], np.ndarray]], dict[str, float]]:
    """一个噪声抽样 → 多个用途的面板 → 各自降序位次（+ 生成面板的真实夏普）。

    面板 ``= sign·(a·z_未来收益 + z_噪声)``；``reversal`` 家族 ``sign = −1``。
    面板用完立刻释放（峰值 = 2 个 ``(T, M)`` 数组）。
    """
    t_bars = rets.shape[0]
    out: dict[str, dict[tuple[str, int, int], np.ndarray]] = {u: {} for u in uses}
    sr_real: dict[str, float] = {}
    for pid in pw.panel_ids():
        z = panel_factory(pid)
        sign = -1.0 if pid[0] == "reversal" else 1.0
        if sign < 0.0:
            np.negative(z, out=z)
        for u in uses:
            a = a_of[u] * sign
            if a == 0.0:
                p = z
            else:
                p = np.multiply(zfwd, a)
                p += z
                p[~np.isfinite(p)] = 0.0
            for rm in RMULTS:
                rows = pw.rebalance_rows(t_bars, int(rm) * int(f))
                out[u][(pid[0], pid[1], int(rm))] = pw.order_matrix(p, rows)
            if pid == GEN_PANEL and a != 0.0:
                pnl = pw.pnl_single(
                    rets, p, reb=int(f), q=GEN_Q, weighting=GEN_WT,
                    fees=0.0, slippage=0.0, window=GEN_PANEL[1],
                )
                sr_real[u] = pw.per_bar_sharpe(pnl) * math.sqrt(pw.ANNUALIZATION)
                del pnl
            if p is not z:
                del p
        del z
    return out, sr_real


def panel_factory_for(m: int, t_bars: int, seed: int) -> Callable[[tuple[str, int]], np.ndarray]:
    """按 ``(t_bars, M)`` 生成噪声面板的工厂（种子含 pid ⇒ 15 个面板互相独立）。"""
    def fac(pid: tuple[str, int]) -> np.ndarray:
        return pw.noise_panel(t_bars, m, _noise_seed(m, t_bars, seed, pid))

    return fac


# ------------------------------------------------------------------ 单格求值
def grid_sharpes(
    rets: np.ndarray,
    orders: dict[tuple[str, int, int], np.ndarray],
    configs: list[tuple[str, int, int, int, str]],
    f: int,
    fees: float,
    slippage: float,
    vols: dict[tuple[int, int], np.ndarray],
) -> np.ndarray:
    acc = pw.accumulate_grid(
        rets, orders, configs, f=f, fees=fees, slippage=slippage, vols=vols
    )
    return pw.sharpe_from_moments(acc["s1"], acc["s2"], int(acc["n"][0]))


def best_cell(
    rets: np.ndarray,
    orders: dict[tuple[str, int, int], np.ndarray],
    configs: list[tuple[str, int, int, int, str]],
    f: int,
    fees: float,
    slippage: float,
    *,
    vols: dict[tuple[int, int], np.ndarray],
) -> dict[str, Any]:
    sr = grid_sharpes(rets, orders, configs, f, fees, slippage, vols)
    i = int(np.argmax(sr))
    fam, win, q, rmult, wt = configs[i]
    pnl = pw.pnl_from_order(
        rets, orders[(fam, win, rmult)], reb=int(rmult) * int(f), q=q,
        weighting=wt, fees=fees, slippage=slippage, window=win,
        vol_rows=(vols[(win, int(rmult))] if wt == "inverse_vol" else None),
    )
    return {
        "i": i,
        "key": f"{fam}-w{win}-q{q}-rm{rmult}-{wt}",
        "family": fam, "window": win, "q": q, "reb_mult": rmult, "wt": wt,
        "sr": float(sr[i]),
        "sr_ann": float(sr[i] * math.sqrt(pw.ANNUALIZATION)),
        "pnl": pnl,
    }


# ------------------------------------------------------------------ 标定 a
def _cal_sr_of(
    base: Base, m: int, corr: str, f: int, a: float, seeds: list[int],
) -> tuple[float, list[float]]:
    """对 ``seeds`` 条独立路径各算一次「生成面板」的真实夏普，返回均值与逐条值。"""
    vals: list[float] = []
    t_bars = int(round(pw.HOURS_PER_YEAR * T_CAL_YEARS))
    for s in seeds:
        rets = base.path(corr, m, T_CAL_YEARS, s)
        zfwd = fwd_z(rets, f)
        z = pw.noise_panel(t_bars, m, _u64("calnoise", corr, m, T_CAL_YEARS, s))
        p = pw.inject(zfwd, a, z)
        pnl = pw.pnl_single(
            rets, p, reb=int(f), q=GEN_Q, weighting=GEN_WT,
            fees=0.0, slippage=0.0, window=GEN_PANEL[1],
        )
        vals.append(pw.per_bar_sharpe(pnl) * math.sqrt(pw.ANNUALIZATION))
        del rets, zfwd, z, p, pnl
    return float(np.mean(vals)), vals


def calibrate(base: Base, m: int, corr: str, f: int) -> dict[str, Any]:
    """倍数迭代求 ``a``，使**总体**年化夏普 = 目标；独立复核批次报偏差。"""
    seeds = [SEED_CAL + s for s in range(N_CAL)]
    chk = [SEED_CHECK + s for s in range(N_CHECK)]
    out: dict[str, Any] = {
        "M": m, "corr": corr, "f": f, "T_cal_years": T_CAL_YEARS,
        "n_cal": N_CAL, "n_check": N_CHECK, "tol": CAL_TOL,
        "true_sharpe_def": (
            "score = a·z(下一周期收益) + z(噪声) 的等权多空组合（q=2、再平衡 reb=f、零成本）；"
            "对 N 条独立路径 × 独立噪声取均值；年化 = 逐 bar 夏普 × sqrt(8760)。"
            "a→∞ 即「已知真实因子」的极限格，a=0 即纯噪声。"
        ),
        "levels": {},
    }
    for target in SR_TARGETS:
        a = 0.02
        trace: list[list[float]] = []
        for _ in range(CAL_MAX_ITER):
            v, vals = _cal_sr_of(base, m, corr, f, a, seeds)
            trace.append([a, v])
            _log(f"      a={a:.6f} → SR={v:.4f} (目标 {target})")
            if v > 0.0 and abs(v / target - 1.0) <= CAL_TOL:
                break
            if v <= 0.0:
                a *= 4.0
                continue
            step = float(np.clip(target / v, 0.2, 5.0))
            a = a * step
        m_chk, chk_vals = _cal_sr_of(base, m, corr, f, a, chk)
        se = float(np.std(chk_vals, ddof=1) / math.sqrt(len(chk_vals)))
        out["levels"][str(target)] = {
            "target": float(target),
            "a": float(a),
            "sr_cal_mean": float(trace[-1][1]),
            "sr_check_mean": m_chk,
            "sr_check_sd": float(np.std(chk_vals, ddof=1)),
            "sr_check_se": se,
            "bias": float(m_chk - target),
            "bias_pct": float((m_chk / target - 1.0) * 100.0),
            "bias_in_se": float((m_chk - target) / se) if se > 0 else None,
            "converged": bool(abs(trace[-1][1] / target - 1.0) <= CAL_TOL),
            "trace": trace,
        }
    return out


# ------------------------------------------------------------------ 状态文件
def paths(key: str) -> dict[str, Path]:
    return {
        "null": PARTS_DIR / f"{key}__null.json",
        "t0.5": PARTS_DIR / f"{key}__t0.5.json",
        "t1.0": PARTS_DIR / f"{key}__t1.0.json",
        "enb": PARTS_DIR / f"{key}__enb.json",
        "cell": STATE_DIR / f"{key}.json",
    }


def _read(p: Path) -> dict[str, Any] | None:
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def _write(p: Path, payload: dict[str, Any]) -> None:
    utils.write_json(p, payload)


def _blank_null(key: str) -> dict[str, Any]:
    return {"cell": key, "seed_base": SEED_NULL, "n": 0,
            "null_best": {g: [] for g in GRIDS}}


def _blank_sig(key: str, target: float) -> dict[str, Any]:
    return {"cell": key, "target": float(target), "seed_base": SEED_SIG, "n": 0,
            "grids": {g: {"best_sr": [], "dsr": [], "keys": [], "cfg": []} for g in GRIDS},
            "sr_real": []}


# ------------------------------------------------------------------ 各步
def step_cal(base: Base, m: int, corr: str, f: int, force: bool) -> dict[str, Any]:
    p = PARTS_DIR / f"{cal_key(m, corr, f)}.json"
    old = None if force else _read(p)
    if old is not None:
        _log(f"    calib: 复用（a=" + ", ".join(
            f"{k}→{v['a']:.5f}" for k, v in old["levels"].items()) + "）")
        return old
    t0 = time.time()
    out = calibrate(base, m, corr, f)
    _write(p, out)
    for k, v in out["levels"].items():
        _log(
            f"    calib(M={m},{corr},f={f}) 目标 {k}: a={v['a']:.6f}  "
            f"SR_cal={v['sr_cal_mean']:.4f}  SR_check={v['sr_check_mean']:.4f}±{v['sr_check_se']:.4f}  "
            f"bias={v['bias']:+.4f} ({v['bias_pct']:+.1f}%, {v['bias_in_se']:+.1f}SE)  "
            f"收敛={v['converged']}"
        )
    _log(f"    calib 耗时 {time.time()-t0:.0f}s")
    return out


def step_seeds(
    base: Base, m: int, corr: str, t_years: int, f: int, key: str,
    calib: dict[str, Any], n_null: int, n_sig: int, force: bool, want_enb: bool,
) -> None:
    """一个种子循环同时推进「纯噪声 / 0.5 / 1.0」三份状态。

    **每个种子重抽一条收益率路径**（功效是对样本整体的概率）。
    """
    ps = paths(key)
    a_of: dict[str, float] = {"null": 0.0}
    for tg in SR_TARGETS:
        a_of[f"{tg:g}"] = float(calib["levels"][str(tg)]["a"])

    configs = {g: pw.grid_configs(g) for g in GRIDS}
    t_bars = int(round(pw.HOURS_PER_YEAR * t_years))

    pn = (None if force else _read(ps["null"])) or _blank_null(key)
    sig: dict[float, dict[str, Any]] = {}
    for tg in SR_TARGETS:
        sig[tg] = (None if force else _read(ps[f"t{tg}"])) or _blank_sig(key, tg)
        sig[tg].setdefault("sr_real", [])

    h_null = len(pn["null_best"]["full"])
    h_sig = min(len(sig[tg]["grids"]["full"]["best_sr"]) for tg in SR_TARGETS)
    start = min(h_null, h_sig)
    tgt_null = max(int(n_null), h_null)
    tgt_sig = max(int(n_sig), h_sig)
    n_max = max(tgt_null, tgt_sig)
    if start >= n_max:
        _log(f"    seeds: 已有 null={h_null} sig={h_sig}（>= {n_max}），跳过")
        return

    _log(f"    seeds: 已有 null={h_null} sig={h_sig}；目标 null={tgt_null} sig={tgt_sig}")
    t0 = time.time()

    def flush() -> None:
        pn["n"] = len(pn["null_best"]["full"])
        _write(ps["null"], pn)
        for tg in SR_TARGETS:
            sig[tg]["n"] = len(sig[tg]["grids"]["full"]["best_sr"])
            _write(ps[f"t{tg}"], sig[tg])

    # ---- 1) 纯噪声零分布（种子 SEED_NULL+n，**与功效种子独立**）----
    for s in range(h_null, tgt_null):
        seed = SEED_NULL + s
        rets = base.path(corr, m, t_years, seed)
        vols = pw.vol_table(rets, f)
        ords, _sr0 = build_orders_multi(
            rets, f, None, {"null": 0.0}, ["null"], panel_factory_for(m, t_bars, seed)
        )
        for g in GRIDS:
            sr = grid_sharpes(rets, ords["null"], configs[g], f,
                              base.fees, base.slippage, vols)
            pn["null_best"][g].append(float(np.max(sr)))
        del ords, vols, rets
        if (s + 1 - h_null) % CHECKPOINT_EVERY == 0 or s + 1 == tgt_null:
            flush()
            _log(f"    null {s+1}/{tgt_null}  {time.time()-t0:.0f}s  (已落盘)")

    # ---- 2) 功效（种子 SEED_SIG+n，**每个种子重抽路径**）----
    uses = [f"{tg:g}" for tg in SR_TARGETS]
    for s in range(h_sig, tgt_sig):
        seed = SEED_SIG + s
        rets = base.path(corr, m, t_years, seed)
        zfwd = fwd_z(rets, f)
        vols = pw.vol_table(rets, f)
        ords, sr_real = build_orders_multi(
            rets, f, zfwd, a_of, uses, panel_factory_for(m, t_bars, seed)
        )
        for tg in SR_TARGETS:
            u = f"{tg:g}"
            sig[tg]["sr_real"].append(float(sr_real[u]))
            for g in GRIDS:
                b = best_cell(rets, ords[u], configs[g], f, base.fees,
                              base.slippage, vols=vols)
                d = pw.dsr_value(b.pop("pnl"), len(configs[g]))
                sig[tg]["grids"][g]["best_sr"].append(float(b["sr"]))
                sig[tg]["grids"][g]["dsr"].append(float(d))
                sig[tg]["grids"][g]["keys"].append(b["key"])
                sig[tg]["grids"][g]["cfg"].append(
                    [b["family"], b["window"], b["q"], b["reb_mult"], b["wt"]]
                )
            if want_enb and s == h_sig and _read(ps["enb"]) is None:
                enb = pw.enb_from_orders(
                    rets, ords[u], configs["full"], f=f, fees=base.fees,
                    slippage=base.slippage, vols=vols,
                )
                enb.update({
                    "cell": key, "target": float(tg), "seed": seed,
                    "note": "全网格 270 列，等距抽样到 <=4000 行后算相关系数矩阵特征值",
                })
                _write(ps["enb"], enb)
                _log(f"    ENB(target={tg:.1f}) = {enb['enb']:.4f}  rows={enb['rows_used']}")
        del ords, vols, zfwd, rets
        if (s + 1 - h_sig) % CHECKPOINT_EVERY == 0 or s + 1 == tgt_sig:
            flush()
            _log(f"    signal {s+1}/{tgt_sig}  {time.time()-t0:.0f}s  (已落盘)")


def step_enb(
    base: Base, m: int, corr: str, t_years: int, f: int, key: str,
    target: float, calib: dict[str, Any], force: bool,
) -> dict[str, Any] | None:
    p = paths(key)["enb"]
    old = None if force else _read(p)
    if old is not None:
        return old
    a = float(calib["levels"][str(target)]["a"])
    rets = base.path(corr, m, t_years, SEED_SIG)
    zfwd = fwd_z(rets, f)
    ords, _ = build_orders_multi(
        rets, f, zfwd, {"_": a}, ["_"], panel_factory_for(m, rets.shape[0], SEED_SIG)
    )
    out = pw.enb_from_orders(
        rets, ords["_"], pw.grid_configs("full"), f=f, fees=base.fees,
        slippage=base.slippage, vols=pw.vol_table(rets, f),
    )
    out.update({
        "cell": key, "target": float(target), "seed": SEED_SIG,
        "note": "全网格 270 列，等距抽样到 <=4000 行后算相关系数矩阵特征值",
    })
    _write(p, out)
    return out


CHANCE = {
    g: {
        "constr": sum(
            1 for (_f, _w, q, r, wt) in pw.grid_configs(g)
            if q == GEN_Q and r == GEN_RM and wt == GEN_WT
        ) / len(pw.grid_configs(g)),
        "strict": sum(
            1 for (fam, _w, q, r, wt) in pw.grid_configs(g)
            if q == GEN_Q and r == GEN_RM and wt == GEN_WT and fam != "reversal"
        ) / len(pw.grid_configs(g)),
    }
    for g in GRIDS
}


def merge(key: str, calib: dict[str, Any]) -> dict[str, Any] | None:
    """把各部分派生成单元格结果（不含新随机性）。"""
    ps = paths(key)
    nullp = _read(ps["null"])
    t05, t10 = _read(ps["t0.5"]), _read(ps["t1.0"])
    if not (nullp and t05 and t10):
        return None
    if min(len(nullp["null_best"]["full"]),
           len(t05["grids"]["full"]["best_sr"]),
           len(t10["grids"]["full"]["best_sr"])) == 0:
        return None
    sig = {"0.5": t05, "1.0": t10}
    enbp = _read(ps["enb"])
    cell = {
        "M": calib["M"], "corr": calib["corr"], "f": calib["f"],
        "T_years": int(key.split("_T")[1].split("_")[0]),
        "bars": int(round(pw.HOURS_PER_YEAR * int(key.split("_T")[1].split("_")[0]))),
        "fees": None, "slippage": None, "funding": "OFF",
    }
    res: dict[str, Any] = {
        "cell": cell,
        "calibration": {k: {kk: vv for kk, vv in v.items() if kk != "trace"}
                        for k, v in calib["levels"].items()},
        "n_null": len(nullp["null_best"]["full"]),
        "n_sig": len(t05["grids"]["full"]["best_sr"]),
        "seed_bases": {"null": SEED_NULL, "signal": SEED_SIG,
                       "calib": SEED_CAL, "check": SEED_CHECK},
        "chance_recover": CHANCE,
        "grids": {},
        "enb": (enbp or {}).get("enb"),
        "enb_detail": enbp,
    }
    for g in GRIDS:
        nb = np.asarray(nullp["null_best"][g], dtype="float64")
        thr = float(np.quantile(nb, 0.95)) if nb.size else None
        gd: dict[str, Any] = {
            "n_configs": len(pw.grid_configs(g)),
            "n_effective": sum(
                1 for (_f, _w, q, _r, _t) in pw.grid_configs(g) if 2 * q <= calib["M"]
            ),
            "n_degenerate": sum(
                1 for (_f, _w, q, _r, _t) in pw.grid_configs(g) if 2 * q > calib["M"]
            ),
            "null_best_sr_per_bar": [float(x) for x in nb],
            "null_best_mean": float(nb.mean()) if nb.size else None,
            "null_best_mean_ann": (
                float(nb.mean() * math.sqrt(pw.ANNUALIZATION)) if nb.size else None
            ),
            "null_threshold_95": thr,
            "null_threshold_95_ann": (
                thr * math.sqrt(pw.ANNUALIZATION) if thr is not None else None
            ),
            "levels": {},
        }
        for target in SR_TARGETS:
            sp = sig[str(target)]["grids"][g]
            best = np.asarray(sp["best_sr"], dtype="float64")
            dsr = np.asarray(sp["dsr"], dtype="float64")
            cfg = sp["cfg"]
            sr_real = np.asarray(sig[str(target)].get("sr_real", []), dtype="float64")
            n = int(best.size)
            det_dsr = dsr > 0.95
            det_emp = best > thr if thr is not None else np.zeros(n, dtype=bool)
            in_constr = np.asarray(
                [c[2] == GEN_Q and c[3] == GEN_RM and c[4] == GEN_WT for c in cfg],
                dtype=bool,
            ) if n else np.zeros(0, dtype=bool)
            in_strict = np.asarray(
                [c[0] != "reversal" and c[2] == GEN_Q and c[3] == GEN_RM and c[4] == GEN_WT
                 for c in cfg], dtype=bool,
            ) if n else np.zeros(0, dtype=bool)
            true_ann = float(calib["levels"][str(target)]["sr_check_mean"])
            k_dsr, k_emp = int(det_dsr.sum()), int(det_emp.sum())
            gd["levels"][str(target)] = {
                "a": calib["levels"][str(target)]["a"],
                "true_sr_ann": true_ann,
                "true_sr_bias_pct": calib["levels"][str(target)]["bias_pct"],
                "n": n,
                "sr_real_mean": float(sr_real.mean()) if sr_real.size else None,
                "sr_real_sd": (
                    float(sr_real.std(ddof=1)) if sr_real.size > 1 else None
                ),
                "detect_dsr95": float(k_dsr / n) if n else None,
                "detect_dsr95_ci95": wilson(k_dsr, n),
                "detect_emp95": float(k_emp / n) if n else None,
                "detect_emp95_ci95": wilson(k_emp, n),
                "recover_strict": float(in_strict.mean()) if n else None,
                "recover_strict_ci95": wilson(int(in_strict.sum()), n),
                "recover_constr": float(in_constr.mean()) if n else None,
                "recover_constr_ci95": wilson(int(in_constr.sum()), n),
                "best_sr_per_bar_mean": float(best.mean()) if n else None,
                "best_sr_ann_mean": (
                    float(best.mean() * math.sqrt(pw.ANNUALIZATION)) if n else None
                ),
                "best_sr_ann_p95": (
                    float(np.quantile(best, 0.95) * math.sqrt(pw.ANNUALIZATION)) if n else None
                ),
                "inflation": (
                    float((best.mean() * math.sqrt(pw.ANNUALIZATION)) / true_ann)
                    if n and true_ann > 0 else None
                ),
                "dsr_mean": float(dsr.mean()) if n else None,
                "dsr_p95": float(np.quantile(dsr, 0.95)) if n else None,
                "raw_best_sr": [float(x) for x in best],
                "raw_dsr": [float(x) for x in dsr],
                "raw_keys": sp["keys"],
                "raw_detect_dsr": [bool(x) for x in det_dsr],
                "raw_detect_emp": [bool(x) for x in det_emp],
            }
        res["grids"][g] = gd
    return res


# ------------------------------------------------------------------ 汇总
def summarize(state: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """B4：按 (M, corr, 网格, 目标, 口径) 汇总「达到 80% 检出率的最短 T」。"""
    rows: list[dict[str, Any]] = []
    for m in MS:
        for corr in CORRS:
            for gk in GRIDS:
                for target in SR_TARGETS:
                    for mode in ("dsr95", "emp95"):
                        for f in FS:
                            pts = []
                            for t in TS:
                                k = cell_key(m, corr, t, f)
                                if k not in state:
                                    continue
                                lv = state[k]["grids"][gk]["levels"][str(target)]
                                v = lv[f"detect_{mode}"]
                                if v is None:
                                    continue
                                pts.append([t, v])
                            if not pts:
                                continue
                            reached = [t for t, v in pts if v >= 0.8]
                            rows.append({
                                "M": m, "corr": corr, "f": f, "grid": gk,
                                "target": target, "criterion": mode,
                                "shortest_T_80": min(reached) if reached else None,
                                "table": pts,
                            })
    return {"rows": rows}


# ------------------------------------------------------------------ 校验
def part_validate(base: Base) -> int:
    """引擎等价性证据：与 ``pnl_single`` 逐列对账 + 计时。"""
    rng = np.random.default_rng(20261019)
    t_bars, m = 2000, 10
    rets = rng.standard_normal((t_bars, m)) * 0.01
    panels = {pid: pw.zscore_cs(rng.standard_normal((t_bars, m))) for pid in pw.panel_ids()}
    f = 24
    configs = pw.grid_configs("full")
    orders: dict[tuple[str, int, int], np.ndarray] = {}
    for pid, p in panels.items():
        for rm in RMULTS:
            rows = pw.rebalance_rows(t_bars, int(rm) * int(f))
            orders[(pid[0], pid[1], int(rm))] = pw.order_matrix(p, rows)

    _log("== A) 权重：order_matrix+weights_from_order  vs  block_weights ==")
    max_dw = 0.0
    for fam, win, q, rm, wt in configs:
        rows = pw.rebalance_rows(t_bars, int(rm) * int(f))
        vr = pw.vol_matrix(rets, win, rows) if wt == "inverse_vol" else None
        w1 = pw.block_weights(panels[(fam, win)], rows, n_quantiles=q, weighting=wt, vol_rows=vr)
        w2 = pw.weights_from_order(orders[(fam, win, rm)], n_quantiles=q,
                                    weighting=wt, vol_rows=vr)
        max_dw = max(max_dw, float(np.abs(w1 - w2).max()))
    _log(f"   max|ΔW| = {max_dw:.3e}   (270 配置)")

    _log("== B) 夏普：accumulate_grid  vs  逐列 pnl_single.per_bar_sharpe ==")
    vols = pw.vol_table(rets, f)
    acc = pw.accumulate_grid(rets, orders, configs, f=f, fees=base.fees,
                             slippage=base.slippage, vols=vols)
    sr_fast = pw.sharpe_from_moments(acc["s1"], acc["s2"], int(acc["n"][0]))
    sr_slow = np.asarray([
        pw.per_bar_sharpe(
            pw.pnl_single(rets, panels[(fam, win)], reb=rm * f, q=q, weighting=wt,
                          fees=base.fees, slippage=base.slippage, window=win)
        )
        for fam, win, q, rm, wt in configs
    ])
    n_deg = int((~np.isfinite(sr_fast)).sum())
    deg_slow = np.asarray([
        1.0 if (2 * q > m) else 0.0 for _f, _w, q, _r, _t in configs
    ], dtype=bool)
    assert np.array_equal(~np.isfinite(sr_fast), deg_slow), "退化列集合不一致"
    fin = ~deg_slow
    _log(f"   退化列（2q>M，永不建仓）= {n_deg} 个，已按 -inf 排除；仅在有定义列上比较")
    _log(f"   max|Δsr|  = {float(np.abs(sr_fast[fin] - sr_slow[fin]).max()):.3e}   "
         f"(n={int(acc['n'][0])}, {int(fin.sum())} 列)")

    _log("== C) pnl：pnl_from_order  vs  pnl_single ==")
    max_dp = 0.0
    for fam, win, q, rm, wt in configs[:40]:
        p1 = pw.pnl_single(rets, panels[(fam, win)], reb=rm * f, q=q, weighting=wt,
                           fees=base.fees, slippage=base.slippage, window=win)
        p2 = pw.pnl_from_order(rets, orders[(fam, win, rm)], reb=rm * f, q=q, weighting=wt,
                               fees=base.fees, slippage=base.slippage, window=win)
        max_dp = max(max_dp, float(np.abs(p1 - p2).max()))
    _log(f"   max|Δpnl| = {max_dp:.3e}   (前 40 配置)")

    _log("== D) 逐列抽样 vs 全量 pnl 矩阵（ENB 等价性） ==")
    full = np.column_stack([
        pw.pnl_single(rets, panels[(fam, win)], reb=rm * f, q=q, weighting=wt,
                      fees=base.fees, slippage=base.slippage, window=win)
        for fam, win, q, rm, wt in configs
    ])
    e_full = pw.enb(full)
    e_sub = pw.enb_from_orders(rets, orders, configs, f=f, fees=base.fees,
                               slippage=base.slippage, max_rows=4000, vols=vols)
    _log(f"   ENB(full matrix) = {e_full:.6f}   ENB(逐列抽样) = {e_sub['enb']:.6f}   "
         f"Δ = {abs(e_full - e_sub['enb']):.3e}")
    del full

    _log("== E) vol_table  vs  vol_matrix（同窗口同调仓点） ==")
    max_dv = 0.0
    for (win, rm), vt in vols.items():
        rows = pw.rebalance_rows(t_bars, rm * f)
        max_dv = max(max_dv, float(np.abs(vt - pw.vol_matrix(rets, win, rows)).max()))
    _log(f"   max|Δvol| = {max_dv:.3e}   ({len(vols)} 个 (窗口, 倍数))")

    _log("== F) 多用途面板构造：一次算 3 个用途 vs 分别算 ==")
    zf = pw.zscore_cs(rng.standard_normal((t_bars, m)) * 0.01)
    zf[~np.isfinite(zf)] = 0.0
    a_of = {"null": 0.0, "0.5": 0.37, "1.0": 0.91}
    seed = 999
    multi, sr_real = build_orders_multi(
        rets, f, zf, a_of, ["null", "0.5", "1.0"], panel_factory_for(m, t_bars, seed)
    )
    max_do = 0
    for u, a in a_of.items():
        ref, ref_sr = build_orders_multi(
            rets, f, zf, {u: a}, [u], panel_factory_for(m, t_bars, seed)
        )
        for k in ref[u]:
            max_do = max(max_do, int(np.abs(multi[u][k] - ref[u][k]).max()))
        if u in ref_sr:
            assert abs(ref_sr[u] - sr_real[u]) < 1e-12, (u, ref_sr, sr_real)
    _log(f"   max|Δorder| = {max_do}   (3 个用途 × 15 面板 × 3 倍数)；sr_real 自一致")

    _log("== G) 计时（全 270 格 / 缩减 30 格；每种子含重抽路径） ==")
    for (mm, tt, ff) in ((10, 8760, 720), (40, 26280, 168), (100, 70080, 24),
                         (100, 17520, 168), (100, 43800, 24)):
        t_years = max(1, tt // 8760)
        r = base.path("crypto" if mm <= 40 else "dispersed", mm, t_years, 7)
        if r.shape[0] != tt:
            r = np.ascontiguousarray(r[:tt, :])
        t0 = time.time()
        zff = fwd_z(r, ff)
        t1 = time.time()
        o, _sr = build_orders_multi(
            r, ff, zff, {"null": 0.0, "0.5": 0.5, "1.0": 1.0},
            ["null", "0.5", "1.0"], panel_factory_for(mm, r.shape[0], 7),
        )
        t2 = time.time()
        vt = pw.vol_table(r, ff)
        t3 = time.time()
        pw.accumulate_grid(r, o["0.5"], pw.grid_configs("full"), f=ff, fees=base.fees,
                           slippage=base.slippage, vols=vt)
        t4 = time.time()
        pw.accumulate_grid(r, o["0.5"], pw.grid_configs("reduced"), f=ff, fees=base.fees,
                           slippage=base.slippage, vols=vt)
        t5 = time.time()
        _log(f"   M={mm:3d} T={tt:5d} f={ff:3d}: 路径+zfwd {t1-t0:5.2f}s  "
             f"面板+order(3用途) {t2-t1:5.2f}s  vol_table {t3-t2:5.2f}s  "
             f"full270 {t4-t3:5.2f}s  reduced30 {t5-t4:5.2f}s  "
             f"⇒ 每种子 {(t5-t0)+2*(t5-t3):6.2f}s")
        del r, zff, o, vt
    return 0


# ------------------------------------------------------------------ 报表
def _f(v: Any, nd: int = 2) -> str:
    if v is None:
        return "—"
    try:
        return f"{float(v):.{nd}f}"
    except (TypeError, ValueError):
        return str(v)


def _pc(v: Any, nd: int = 2) -> str:
    if v is None:
        return "—"
    return f"{100.0 * float(v):.{nd}f}%"


def render_tables(state: dict[str, dict[str, Any]]) -> dict[str, str]:
    """把 ``.p22_state`` 渲染成报告用的 5 段 markdown 表（只返回字符串，不写盘）。"""
    sec: dict[str, list[str]] = {k: [] for k in
                                 ("detect", "recover", "inflation", "calib", "enb")}
    cur = sec["detect"]

    def cell_of(m: int, corr: str, t: int, f: int, gk: str, target: float) -> dict | None:
        d = state.get(cell_key(m, corr, t, f))
        if d is None:
            return None
        return d["grids"][gk]["levels"].get(str(target))

    for target in SR_TARGETS:
        cur.append(f"\n**目标真实年化夏普 = {target}**\n")
        for mode, nm in (("detect_emp95", "经验零分布 95 分位"), ("detect_dsr95", "DSR>0.95")):
            cur.append(f"\n口径：**{nm}**（`{mode}`）\n")
            cur.append("\n| M | 相关结构 | 网格 | 频率 | " + " | ".join(str(t) for t in TS) + " |")
            cur.append("|---|---|---|---|" + "---|" * len(TS))
            for m in MS:
                for corr in CORRS:
                    for gk in GRIDS:
                        for f in FS:
                            cells = []
                            for t in TS:
                                lv = cell_of(m, corr, t, f, gk, target)
                                cells.append("—" if lv is None else _f(lv[mode], 2))
                            cur.append(f"| {m} | {corr} | {gk} | {f}h | "
                                       + " | ".join(cells) + " |")
        cur.append("")

    cur = sec["recover"]
    for target in SR_TARGETS:
        cur.append(f"\n**目标真实夏普 = {target}**（严格 / 受限，机会水平见下）\n")
        cur.append("\n| M | 相关结构 | 网格 | 频率 | " + " | ".join(str(t) for t in TS) + " |")
        cur.append("|---|---|---|---|" + "---|" * len(TS))
        for m in MS:
            for corr in CORRS:
                for gk in GRIDS:
                    for f in FS:
                        cells = []
                        for t in TS:
                            lv = cell_of(m, corr, t, f, gk, target)
                            if lv is None:
                                cells.append("—")
                            else:
                                cells.append(f"{_f(lv['recover_strict'],2)} / "
                                             f"{_f(lv['recover_constr'],2)}")
                        cur.append(f"| {m} | {corr} | {gk} | {f}h | "
                                   + " | ".join(cells) + " |")
    cur.append("")

    cur = sec["inflation"]
    for target in SR_TARGETS:
        cur.append(f"\n**目标真实夏普 = {target}**\n")
        cur.append("\n| M | 相关结构 | 网格 | 频率 | " + " | ".join(str(t) for t in TS) + " |")
        cur.append("|---|---|---|---|" + "---|" * len(TS))
        for m in MS:
            for corr in CORRS:
                for gk in GRIDS:
                    for f in FS:
                        cells = []
                        for t in TS:
                            lv = cell_of(m, corr, t, f, gk, target)
                            cells.append("—" if lv is None else f"{_f(lv['inflation'],2)}×")
                        cur.append(f"| {m} | {corr} | {gk} | {f}h | "
                                   + " | ".join(cells) + " |")
    cur.append("")

    cur = sec["calib"]
    cur.append("\n| M | 相关结构 | 频率 | 目标 | a | 标定均值 | 复核均值 | 复核SE | 偏差 |")
    cur.append("|---|---|---|---|---|---|---|---|---|")
    seen: set[tuple[int, str, int]] = set()
    for m in MS:
        for corr in CORRS:
            for f in FS:
                if (m, corr, f) in seen:
                    continue
                seen.add((m, corr, f))
                d = None
                for t in TS:
                    d = state.get(cell_key(m, corr, t, f))
                    if d is not None:
                        break
                if d is None:
                    continue
                for target in SR_TARGETS:
                    c = d["calibration"].get(str(target))
                    if not c:
                        continue
                    cur.append(f"| {m} | {corr} | {f}h | {target} | {_f(c['a'],5)} | "
                               f"{_f(c['sr_cal_mean'],4)} | {_f(c['sr_check_mean'],4)} | "
                               f"{_f(c['sr_check_se'],4)} | {_pc(c['bias_pct']/100.0,1)} "
                               f"({_f(c['bias_in_se'],1)} SE) |")
    cur.append("")

    cur = sec["enb"]
    cur.append("\n| M | 相关结构 | 全网格 n / 有效 / 退化 | 缩减网格 n / 有效 / 退化 | ENB |")
    cur.append("|---|---|---|---|---|")
    seen2: set[tuple[int, str]] = set()
    for m in MS:
        for corr in CORRS:
            if (m, corr) in seen2:
                continue
            d = None
            for f in FS:
                for t in TS:
                    d = state.get(cell_key(m, corr, t, f))
                    if d is not None:
                        break
                if d is not None:
                    break
            seen2.add((m, corr))
            if d is None:
                continue
            gf, gr = d["grids"]["full"], d["grids"]["reduced"]
            cur.append(f"| {m} | {corr} | {gf['n_configs']} / {gf['n_effective']} / "
                       f"{gf['n_degenerate']} | {gr['n_configs']} / {gr['n_effective']} / "
                       f"{gr['n_degenerate']} | {_f(d.get('enb'),2)} |")
    cur.append("")
    return {k: "\n".join(v) for k, v in sec.items()}


# ------------------------------------------------------------------ C1
#: A2 的类别 → (M, 相关结构) 映射。**这是假设**，理由写在报告 §5.1。
CATEGORY_MAP: tuple[tuple[str, int | None, str | None, str], ...] = (
    ("加密", 100, "crypto", "广度 703，远超网格上限"),
    ("股票", 100, "dispersed", "个股有行业块，用分散型**是假设**"),
    ("ETF·指数", None, None, "n=3，不在网格内"),
    ("商品", None, None, "n=8 < 10，不在网格内"),
    ("其他（FX）", None, None, "n=1，横截面无意义"),
)

#: A2 的实测历史长度（月）；与 §3.2 表格一致。
CATEGORY_HIST = {
    "加密": {"n": 699, "first": 0.59, "median": 23.00, "last": 85.34},
    "股票": {"n": 212, "first": 0.23, "median": 3.58, "last": 8.67},
    "ETF·指数": {"n": 3, "first": 14.42, "median": 64.07, "last": 73.70},
    "商品": {"n": 8, "first": 6.61, "median": 8.03, "last": 10.25},
    "其他（FX）": {"n": 1, "first": 0.91, "median": 0.91, "last": 0.91},
}


def _shortest(state: dict, m: int, corr: str, f: int, gk: str,
              mode: str, target: float) -> int | None | str:
    """返回达到 80% 检出率的最短 T；``None`` = 8 年内未达到；``"NA"`` = 缺格。"""
    hit: list[int] = []
    for t in TS:
        d = state.get(cell_key(m, corr, t, f))
        if d is None:
            return "NA"
        v = d["grids"][gk]["levels"][str(target)][f"detect_{mode}"]
        if v is not None and v >= 0.8:
            hit.append(t)
    return min(hit) if hit else None


def render_c1(state: dict[str, dict[str, Any]]) -> str:
    lines: list[str] = []
    for target in SR_TARGETS:
        lines.append(f"\n**目标真实年化夏普 = {target}**（每列取 `f ∈ {{720,168,24}}` 中最有利者）\n")
        lines.append("| 类别 | 现存合约数 | 中位历史（月） | 最长历史（月） | 映射 M / 结构 "
                     "| full·emp95 | reduced·emp95 | full·DSR | reduced·DSR |")
        lines.append("|---|---:|---:|---:|---|---|---|---|---|")
        for name, m, corr, _why in CATEGORY_MAP:
            h = CATEGORY_HIST[name]
            if m is None:
                lines.append(f"| {name} | {h['n']} | {h['median']:.2f} | {h['last']:.2f} "
                             f"| 不在网格内 | — | — | — | — |")
                continue
            cells = []
            for gk, mode in (("full", "emp95"), ("reduced", "emp95"),
                             ("full", "dsr95"), ("reduced", "dsr95")):
                best: int | None = None
                bf: int | None = None
                for f in FS:
                    s = _shortest(state, m, corr, f, gk, mode, target)
                    if not isinstance(s, int):
                        continue
                    if best is None or s < best:
                        best, bf = s, f
                cells.append("—" if best is None else f"**{best}** 年 (f={bf}h)")
            lines.append(f"| {name} | {h['n']} | {h['median']:.2f} | {h['last']:.2f} "
                         f"| {m} / `{corr}` | " + " | ".join(cells) + " |")
        lines.append("")
    return "\n".join(lines)


def render_shortest(state: dict[str, dict[str, Any]]) -> str:
    """B4 的原始表：每个 (M, corr, f, grid, criterion, target) 的最短 T。"""
    out: list[str] = []
    out.append("\n| M | 相关结构 | 频率 | 网格 | 口径 | 目标 | 最短 T（80%） |")
    out.append("|---|---|---|---|---|---|---|")
    for target in SR_TARGETS:
        for mode in ("emp95", "dsr95"):
            for m in MS:
                for corr in CORRS:
                    for gk in GRIDS:
                        for f in FS:
                            s = _shortest(state, m, corr, f, gk, mode, target)
                            if s == "NA":
                                continue
                            out.append(f"| {m} | {corr} | {f}h | {gk} | {mode} | {target} | "
                                       f"{'>8 年' if s is None else str(s) + ' 年'} |")
    return "\n".join(out)


# ------------------------------------------------------------------ 主流程
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="P22-B 功效曲线（合成标定）")
    ap.add_argument("--cells", default="all", help="all / 逗号分隔的 cell_key")
    ap.add_argument("--n-null", type=int, default=N_NULL)
    ap.add_argument("--n-sig", type=int, default=N_SIG)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--no-enb", action="store_true")
    ap.add_argument("--max-cells", type=int, default=0)
    ap.add_argument("--validate", action="store_true", help="只做等价性校验 + 计时")
    ap.add_argument("--summary-only", action="store_true",
                    help="不跑任何单元格，仅从 .p22_state 重建 _summary.json")
    ap.add_argument("--tables", action="store_true",
                    help="与 --summary-only 合用：把报告用 markdown 表打印到 stdout")
    args = ap.parse_args(argv)

    STATE_DIR.mkdir(parents=True, exist_ok=True)
    PARTS_DIR.mkdir(parents=True, exist_ok=True)

    if args.summary_only:
        state: dict[str, dict[str, Any]] = {}
        for p in sorted(STATE_DIR.glob("M*_*.json")):
            d = _read(p)
            if d and "cell" in d and "grids" in d:
                c = d["cell"]
                state[cell_key(c["M"], c["corr"], c["T_years"], c["f"])] = d
        _log(f"状态文件数 = {len(state)} / {len(all_cells())}")
        _write(STATE_DIR / "_summary.json", summarize(state))
        _log("已写汇总 -> .p22_state/_summary.json")
        if args.tables:
            tabs = render_tables(state)
            tabs["shortest"] = render_shortest(state)
            tabs["c1"] = render_c1(state)
            _write(STATE_DIR / "_tables.json", tabs)
            _log("已写表格 -> .p22_state/_tables.json")
            for k in ("detect", "recover", "inflation", "calib", "enb"):
                print(f"\n<!--SEC:{k}-->\n{tabs[k]}")
            print(f"\n<!--SEC:shortest-->\n{tabs['shortest']}")
            print(f"\n<!--SEC:c1-->\n{tabs['c1']}")
        return 0

    _log("=" * 78)
    _log("P22-B  功效曲线（**合成标定**：score 使用未来收益，仅标定用）")
    _log("=" * 78)
    base = Base()
    _log(f"IS_Train 参照：{base.rets_is.shape[0]} bar × {base.rets_is.shape[1]} 标的  "
         f"fees={base.fees} slippage={base.slippage}  funding=OFF")

    if args.validate:
        rc = part_validate(base)
        _log("校验结束")
        return rc

    corr40 = base.corr("crypto", 40)
    off = corr40[np.triu_indices(40, 1)]
    _log(f"加密型相关（40 符号经验）：mean={off.mean():.4f} p50={np.median(off):.4f} "
         f"max={off.max():.4f}")
    _log("分散型相关（块结构）：块内 0.4 / 块间 0.1 / 块数 max(5, round(M/10))")

    if args.cells == "all":
        todo = all_cells()
    else:
        want = {x.strip() for x in args.cells.split(",") if x.strip()}
        todo = [c for c in all_cells() if cell_key(*c) in want]
    if args.max_cells:
        todo = todo[: args.max_cells]

    t_start = time.time()
    cal_cache: dict[tuple[int, str, int], dict[str, Any]] = {}
    for i, (m, corr, t, f) in enumerate(todo, 1):
        key = cell_key(m, corr, t, f)
        _log("-" * 78)
        _log(f"[{i}/{len(todo)}] {key}")
        t0 = time.time()
        ck = (m, corr, f)
        if ck not in cal_cache:
            cal_cache[ck] = step_cal(base, m, corr, f, args.force)
        calib = cal_cache[ck]
        step_seeds(base, m, corr, t, f, key, calib, args.n_null, args.n_sig,
                   args.force, want_enb=not args.no_enb)
        if not args.no_enb and _read(paths(key)["enb"]) is None:
            step_enb(base, m, corr, t, f, key, SR_TARGETS[0], calib, args.force)
        res = merge(key, calib)
        if res is not None:
            res["cell"]["fees"] = base.fees
            res["cell"]["slippage"] = base.slippage
            _write(paths(key)["cell"], res)
            for g in GRIDS:
                lv5 = res["grids"][g]["levels"]["0.5"]
                lv10 = res["grids"][g]["levels"]["1.0"]
                _log(
                    f"    [{g:>7}] 检出(dsr95) {lv5['detect_dsr95']:.2f} / "
                    f"{lv10['detect_dsr95']:.2f}   检出(emp95) "
                    f"{lv5['detect_emp95']:.2f} / {lv10['detect_emp95']:.2f}   "
                    f"高估 {lv5['inflation']:.2f}× / {lv10['inflation']:.2f}×"
                )
            _log(f"    ENB={res.get('enb')}  单元耗时 {time.time()-t0:.0f}s  "
                 f"累计 {(time.time()-t_start)/60:.1f} min")

    state: dict[str, dict[str, Any]] = {}
    for p in sorted(STATE_DIR.glob("M*_*.json")):
        d = _read(p)
        if d and "cell" in d and "grids" in d:
            c = d["cell"]
            state[cell_key(c["M"], c["corr"], c["T_years"], c["f"])] = d
    _log(f"\n状态文件数 = {len(state)} / {len(all_cells())}")
    if state:
        _write(STATE_DIR / "_summary.json", summarize(state))
        _log("已写汇总 -> .p22_state/_summary.json")
    _log(f"总耗时 {(time.time()-t_start)/60:.1f} min")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
