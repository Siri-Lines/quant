"""P21 检测框架标定（**只标定，不改门槛、不加策略**）。

三个标定
--------
* **B（空假设）**：随机截面信号（固定种子）→ 跑 P18 同构 270 格 → 取该次最优格。
  输出最优格 Sharpe 分布、DSR(N=270 / N=542) 的假阳性率、P18 的 Sharpe 落点分位。
* **C（功效）**：``score = a·z(未来一个再平衡周期收益) + z(噪声)``，标定 4 档
  无成本 Sharpe ≈ 0.25 / 0.5 / 1.0 / 1.5，测检出率 / 选参恢复率 / 高估倍数。
* **D（PBO）**：P18 的 270 格在 IS_Train（含资金费率）上做 CSCV，S=16。

硬约束（本脚本遵守）
--------------------
* **不 import 台账写路径、不调用 ``record_trial``、不写任何台账 / 评估产物**。
* 只读 ``IS_Train``；``D2`` 额外只读 ``IS_Validate``。**永不触碰 ``TRUE_OOS``**。
* **不写仓库内文件**：中间缓存写到系统临时目录（``tempfile``），stdout 是唯一输出。
* 网格与 P18 **同源**（``import run_cross_sectional_iteration_pit`` 取 ``ITERATION_PLAN``）。

运行
----
    PYTHONPATH=scripts python scripts/run_p21_calibration.py --part validate
    PYTHONPATH=scripts python scripts/run_p21_calibration.py --part all --seeds-b 200 --seeds-c 100
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(_ROOT / "scripts"))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

import run_cross_sectional_iteration_pit as p18  # noqa: E402
from quantlab import calibration as cal  # noqa: E402
from quantlab import funding as fnd  # noqa: E402
from quantlab import utils  # noqa: E402
from quantlab.evaluation import dsr as dsrmod  # noqa: E402
from quantlab.strategies import cross_sectional as cs  # noqa: E402

STARTING_CAPITAL = float(p18.STARTING_CAPITAL)

#: 与 P18 完全相同的网格常量（同源引用，不复制字面值）。
FAMILIES: tuple[str, ...] = tuple(p18._GRID_SIGNAL_FAMILIES)
WINDOWS: tuple[int, ...] = tuple(p18._GRID_WINDOWS)
QUANTILES: tuple[int, ...] = tuple(p18._GRID_QUANTILES)
REBALANCE: tuple[int, ...] = tuple(p18._GRID_REBALANCE)
WEIGHTING: tuple[str, ...] = tuple(p18._GRID_WEIGHTING)

#: 生成配置（C 项的"真实构造"）：各半、按最小调仓周期、等权。
GEN_Q, GEN_REB, GEN_WT = 2, 168, "equal_weight"

#: P18 记录的 IS_Train 结果（只读引用，用于 B3-3 定位）。
P18_SELECTED_KEY = "momentum-w720-q8-r720-equal_weight"
P18_PER_BAR_SHARPE = 0.01674
P18_ANNUALIZED_SHARPE = 1.566
P18_TOTAL_RETURN = 0.7116643
#: 1h bar 的年化因子（8760 小时/年）。
ANNUALIZATION = 8760.0


def _log(msg: str = "") -> None:
    print(msg, flush=True)


def _key(fam: str, win: int, q: int, reb: int, wt: str) -> str:
    return f"{fam}-w{win}-q{q}-r{reb}-{wt}"


def _cells() -> list[tuple[str, int, int, int, str]]:
    """270 格（顺序与 ``ITERATION_PLAN`` 一致）。"""
    return [(s.params.signal_family, s.params.ranking_window, s.params.n_quantiles,
             s.params.rebalance_frequency, s.params.weighting) for s in p18.ITERATION_PLAN]


# ======================================================================
# 数据装载（只读；相位门由 utils.slice_range 强制）
# ======================================================================


def load_is_train(use_funding: bool):
    config = utils.load_config()
    uni = p18._universe_info()
    close_wide = p18._load_basket_close(uni["symbols"], config, p18.Segment.IS_TRAIN)
    basket = cal.basket_from_wide(close_wide)

    settings = fnd.read_funding_settings(config)
    if bool(settings["enabled"]) != bool(use_funding):
        _log(
            f"[warn] CLI --funding={'on' if use_funding else 'off'} **覆盖**了配置 "
            f"costs.funding.enabled={settings['enabled']} —— 本轮只读标定，不修改任何研究配置字节"
        )
    funding_info: dict[str, Any] = {"enabled": bool(use_funding), "from_config": bool(settings["enabled"])}
    funding = np.zeros(basket.shape, dtype="float64")
    if not use_funding:
        return basket, funding, _finish_info(config, uni, basket, None, funding_info)
    raw_dir = Path(str(settings["raw_dir"]))
    if not raw_dir.is_absolute():
        raw_dir = _ROOT / raw_dir
    records = fnd.load_raw_records(raw_dir, uni["symbols"])
    fr, fmeta = fnd.build_aligned_rates(records, basket.index, uni["symbols"])
    funding = fr.to_numpy(dtype="float64")
    funding_info.update(
        {
            "records": int(fmeta["n_records"]),
            "by_interval": {str(k): len(v) for k, v in fmeta["by_interval"].items()},
            "nonzero_bars": int((np.abs(funding).sum(axis=1) > 0).sum()),
            "raw_dir": str(settings["raw_dir"]),
        }
    )
    return basket, funding, _finish_info(config, uni, basket, funding, funding_info)


def _finish_info(config, uni, basket, funding, funding_info) -> dict[str, Any]:
    return {
        "universe_ref": uni["universe_ref"],
        "universe_size": uni["universe_size"],
        "universe_hash": str(uni["universe_hash"]),
        "n_bars": int(basket.shape[0]),
        "n_symbols": int(basket.shape[1]),
        "span": [str(basket.index[0]), str(basket.index[-1])],
        "fees": float(config.get("costs", {}).get("fees", 0.0)),
        "slippage": float(config.get("costs", {}).get("slippage", 0.0)),
        "funding": funding_info,
    }


# ======================================================================
# 单格评估（引擎口径）
# ======================================================================


def _constructions() -> list[tuple[int, int, str]]:
    """一个 (信号族, 窗口) 面板下的 **18 种组合**（q × reb × wt）。"""
    return [(q, reb, wt) for q in QUANTILES for reb in REBALANCE for wt in WEIGHTING]


def engine_grid(
    basket: cal.Basket,
    score: np.ndarray,
    *,
    fam: str,
    win: int,
    fees: float,
    slippage: float,
    funding: np.ndarray | None,
    vol_cache: cal.VolCache,
) -> list[dict[str, Any]]:
    """对**给定的一个分数面板**跑该面板的 18 种组合（3q × 3reb × 2wt）。

    ⚠️ 早期版本这里循环了全部 270 格（忽略传入面板），导致 15 倍冗余计算
    —— 已修。15 个面板 × 18 组合 = 270 格/种子。
    """
    out: list[dict[str, Any]] = []
    for q, reb, wt in _constructions():
        vr = (lambda _p, _w=win: vol_cache.row(_w, _p)) if wt == "inverse_vol" else None
        W = cal.block_weights(
            score, n_quantiles=q, rebalance_frequency=reb, weighting=wt, vol_row=vr
        )
        pnl = cal.pnl_from_weights(
            basket, W, fees=fees, slippage=slippage, funding_rates=funding
        )
        out.append(
            {
                "family": fam,
                "window": int(win),
                "q": int(q),
                "reb": int(reb),
                "wt": wt,
                "key": _key(fam, win, q, reb, wt),
                "sharpe": cal.per_bar_sharpe(pnl),
                "total_return": cal.total_return(pnl),
                "_pnl": pnl,
            }
        )
    return out


# ======================================================================
# DSR
# ======================================================================


def dsr_value(pnl: np.ndarray, n_trials: int) -> dict[str, Any]:
    """逐 bar Sharpe → DSR（用项目自己的 ``deflated_sharpe_ratio`` 纯函数）。"""
    sr = cal.per_bar_sharpe(pnl)
    mom = dsrmod.population_moments(pd.Series(pnl))
    inp = dsrmod.DSRInput(
        observed_sharpe=dsrmod.make_field(sr, "p21", frequency=dsrmod.FREQ_PER_BAR),
        trial_count=dsrmod.make_field(int(n_trials), "p21"),
        sample_size=dsrmod.make_field(int(len(pnl)), "p21"),
        skewness=dsrmod.make_field(
            mom["skewness"], "p21", estimator=dsrmod.MOMENT_ESTIMATOR_POPULATION
        ),
        kurtosis=dsrmod.make_field(
            mom["kurtosis_raw"], "p21", estimator=dsrmod.MOMENT_ESTIMATOR_POPULATION
        ),
        return_frequency=dsrmod.make_field("1h", "p21"),
    )
    res = dsrmod.deflated_sharpe_ratio(inp)
    return {
        "value": res.get("value"),
        "status": res.get("status"),
        "sr_per_bar": sr,
        "e_max_z": (res.get("intermediate") or {}).get("e_max_z"),
        "se": (res.get("intermediate") or {}).get("se_sharpe_per_bar"),
        "z": (res.get("intermediate") or {}).get("z_score"),
    }


# ======================================================================
# A. 引擎对账（必须通过才继续）
# ======================================================================


def part_validate(basket: cal.Basket, funding: np.ndarray, info: dict) -> dict:
    fees, slip = info["fees"], info["slippage"]
    vol_cache = cal.VolCache(basket)
    close_wide = pd.DataFrame(basket.closes, index=basket.index, columns=list(basket.columns))

    _log("-" * 78)
    _log("A. 引擎对账：270 格逐格 vs 生产实现（含资金费率）")
    _log("-" * 78)

    rows: list[dict[str, Any]] = []
    funding_df = pd.DataFrame(funding, index=basket.index, columns=list(basket.columns))
    t0 = time.time()
    for i, spec in enumerate(p18.ITERATION_PLAN, 1):
        p = spec.params
        tw = cs.build_target_weights(close_wide, p)
        ref = cs.bar_returns(
            close_wide, tw, fees=fees, slippage=slip, funding_rates=funding_df,
        )
        ref_sr = float(np.mean(ref.to_numpy()) / np.std(ref.to_numpy(), ddof=1))
        ref_ret = float((1.0 + ref.to_numpy()).prod() - 1.0)

        score = cs.compute_scores(close_wide, p).to_numpy(dtype="float64")
        W = cal.block_weights(
            score, n_quantiles=p.n_quantiles, rebalance_frequency=p.rebalance_frequency,
            weighting=p.weighting, vol_row=(lambda _p, _w=p.ranking_window: vol_cache.row(_w, _p)) if p.weighting == "inverse_vol" else None,
        )
        pnl = cal.pnl_from_weights(basket, W, fees=fees, slippage=slip, funding_rates=funding)
        tw_np = tw.to_numpy(dtype="float64")
        rows.append(
            {
                "key": _key(p.signal_family, p.ranking_window, p.n_quantiles,
                            p.rebalance_frequency, p.weighting),
                "sr_ref": ref_sr,
                "sr_eng": cal.per_bar_sharpe(pnl),
                "ret_ref": ref_ret,
                "ret_eng": cal.total_return(pnl),
                # 形状不一致时无定义 ⇒ None（JSON null），不构造 NaN（Q5 静态契约）
                "max_weight_diff": (
                    float(np.max(np.abs(W - tw_np))) if W.shape == tw_np.shape else None
                ),
            }
        )
        if i % 45 == 0 or i == 270:
            _log(f"  [{i:03d}/270] 累计 max|Δsr| = {max(abs(r['sr_eng']-r['sr_ref']) for r in rows):.3e}")

    d_sr = np.array([abs(r["sr_eng"] - r["sr_ref"]) for r in rows])
    d_ret = np.array([abs(r["ret_eng"] - r["ret_ref"]) for r in rows])
    worst_sr = rows[int(np.argmax(d_sr))]
    worst_ret = rows[int(np.argmax(d_ret))]
    _log(f"  耗时 {time.time()-t0:.1f}s")
    _log(f"  max|Δsr|  = {d_sr.max():.3e}  （{worst_sr['key']}）")
    _log(f"  max|Δret| = {d_ret.max():.3e}  （{worst_ret['key']}）")
    passed = bool(d_sr.max() < 1e-9 and d_ret.max() < 1e-9)
    _log(f"  判定 = {'✅ 等价（阈值 1e-9）' if passed else '❌ 不等价 ⇒ 不得用于标定'}")
    return {
        "passed": passed,
        "max_abs_dsr": float(d_sr.max()),
        "max_abs_dret": float(d_ret.max()),
        "worst_sr_key": worst_sr["key"],
        "worst_ret_key": worst_ret["key"],
        "threshold": 1e-9,
        "rows": [{k: v for k, v in r.items()} for r in rows],
    }


# ======================================================================
# B. 空假设
# ======================================================================


def _seed_rng(seed: int, fam_i: int, win_i: int) -> np.random.Generator:
    """确定性的面板种子（同 seed 同面板 ⇒ 可复现）。"""
    return np.random.default_rng(int(seed) * 1_000_003 + fam_i * 1009 + win_i * 17 + 7)


def part_b(basket: cal.Basket, funding: np.ndarray, info: dict, n_seeds: int) -> dict:
    fees, slip = info["fees"], info["slippage"]
    vol_cache = cal.VolCache(basket)
    T, N = basket.shape
    _log("-" * 78)
    _log(f"B. 空假设：随机截面信号 × {n_seeds} 个种子 × 270 格")
    _log("-" * 78)
    t0 = time.time()
    best_sharpes: list[float] = []
    best_keys: list[str] = []
    dsr270: list[float] = []
    dsr542: list[float] = []
    all_sr: list[np.ndarray] = []

    for seed in range(n_seeds):
        cells = []
        for fi, fam in enumerate(FAMILIES):
            for wi, win in enumerate(WINDOWS):
                rng = _seed_rng(seed, fi, wi)
                score = rng.standard_normal((T, N))
                cells.extend(
                    engine_grid(
                        basket, score, fam=fam, win=win, fees=fees, slippage=slip,
                        funding=funding, vol_cache=vol_cache,
                    )
                )
        srs = np.array([c["sharpe"] for c in cells])
        all_sr.append(srs)
        k = int(np.argmax(srs))
        best_sharpes.append(float(srs[k]))
        best_keys.append(cells[k]["key"])
        d270 = dsr_value(cells[k]["_pnl"], 270)
        d542 = dsr_value(cells[k]["_pnl"], 542)
        dsr270.append(float(d270["value"]))
        dsr542.append(float(d542["value"]))
        if (seed + 1) % 10 == 0 or seed == n_seeds - 1:
            _log(
                f"  [{seed+1:03d}/{n_seeds}] best sr={srs[k]:+.5f} "
                f"dsr270={d270['value']:.4f} dsr542={d542['value']:.4f} "
                f"累计 {time.time()-t0:.0f}s"
            )

    dist = cal.summarize(best_sharpes)
    pct = float(np.mean(np.array(best_sharpes) <= P18_PER_BAR_SHARPE))
    out = {
        "n_seeds": int(n_seeds),
        "grid_size": 270,
        "best_sharpe": dist,
        "best_sharpe_annualized": {k: v * np.sqrt(ANNUALIZATION) for k, v in dist.items()
                                   if isinstance(v, float)},
        "dsr270": cal.summarize(dsr270),
        "dsr542": cal.summarize(dsr542),
        "fpr270": {
            "gt_0.5": float(np.mean(np.array(dsr270) > 0.5)),
            "gt_0.9": float(np.mean(np.array(dsr270) > 0.9)),
            "gt_0.95": float(np.mean(np.array(dsr270) > 0.95)),
        },
        "fpr542": {
            "gt_0.5": float(np.mean(np.array(dsr542) > 0.5)),
            "gt_0.9": float(np.mean(np.array(dsr542) > 0.9)),
            "gt_0.95": float(np.mean(np.array(dsr542) > 0.95)),
        },
        "p18_percentile": pct,
        "p18_per_bar_sharpe": P18_PER_BAR_SHARPE,
        "p18_annualized": P18_ANNUALIZED_SHARPE,
        "raw_best_sharpes": best_sharpes,
        "raw_best_keys": best_keys,
        "raw_dsr270": dsr270,
        "raw_dsr542": dsr542,
        "elapsed_s": time.time() - t0,
    }
    _log(f"  最优格 sr: 均值 {dist['mean']:+.5f}  p50 {dist['p50']:+.5f}  "
         f"p95 {dist['p95']:+.5f}  max {dist['max']:+.5f}")
    _log(f"  DSR(270) >0.95 比例 = {out['fpr270']['gt_0.95']:.4f}；"
         f"DSR(542) >0.95 = {out['fpr542']['gt_0.95']:.4f}")
    _log(f"  P18 的 {P18_PER_BAR_SHARPE:+.5f}/bar（年化 {P18_ANNUALIZED_SHARPE}）"
         f" 落在分布第 {pct*100:.1f} 百分位")
    return out


# ======================================================================
# C. 功效（已知 alpha 注入）
# ======================================================================


def _panel_informative(
    basket: cal.Basket, a: float, horizon: int, zfwd: np.ndarray, rng: np.random.Generator
) -> np.ndarray:
    noise = rng.standard_normal(basket.shape)
    zn = cal.cross_sectional_zscore(noise)
    zn = np.where(np.isfinite(zn), zn, 0.0)
    return a * zfwd + zn


def _reference_sharpe(basket: cal.Basket, panel: np.ndarray, vol_cache) -> float:
    W = cal.block_weights(panel, n_quantiles=GEN_Q, rebalance_frequency=GEN_REB,
                          weighting=GEN_WT)
    pnl = cal.pnl_from_weights(basket, W, fees=0.0, slippage=0.0, funding_rates=None)
    return cal.per_bar_sharpe(pnl)


def calibrate_a(
    basket: cal.Basket, targets: list[float], *, n_seeds: int = 8, tol: float = 0.01
) -> dict:
    """二分标定 ``a``：使**无成本**参考配置的 IS_Train Sharpe 命中目标。"""
    T, N = basket.shape
    zfwd = cal.cross_sectional_zscore(cal.forward_return_panel(basket, GEN_REB))
    zfwd = np.where(np.isfinite(zfwd), zfwd, 0.0)
    vol_cache = cal.VolCache(basket)

    def mean_sr_ann(a: float) -> float:
        """**年化** Sharpe 的均值（目标 0.25/0.5/1.0/1.5 是年化口径，
        与 P18 的 1.566 同尺度 —— 用户指令里的四个数就是这么来的）。"""
        vals = []
        for s in range(n_seeds):
            rng = np.random.default_rng(90_000 + s)
            panel = _panel_informative(basket, a, GEN_REB, zfwd, rng)
            vals.append(_reference_sharpe(basket, panel, vol_cache) * np.sqrt(ANNUALIZATION))
        return float(np.mean(vals))

    out: dict[str, Any] = {"targets": {}, "n_seeds_bisect": n_seeds, "tol": tol,
                           "scale": "annualized (x sqrt(8760))"}
    for tgt in targets:
        lo, hi = 0.0, 1.0
        grid = []
        while mean_sr_ann(hi) < tgt and hi < 4096:
            grid.append((hi, mean_sr_ann(hi)))
            hi *= 2.0
        for _ in range(60):
            mid = 0.5 * (lo + hi)
            v = mean_sr_ann(mid)
            grid.append((mid, v))
            if v < tgt:
                lo = mid
            else:
                hi = mid
            if abs(v - tgt) < tol:
                break
        a = 0.5 * (lo + hi)
        out["targets"][str(tgt)] = {
            "a": float(a),
            "sr_ann_nocost_mean": float(mean_sr_ann(a)),
            "sr_ann_nocost_lo": float(mean_sr_ann(lo)),
            "sr_ann_nocost_hi": float(mean_sr_ann(hi)),
            "bisect_points": len(grid),
            "trace": [[float(x), float(y)] for x, y in grid],
        }
    return out


def part_c(
    basket: cal.Basket, funding: np.ndarray, info: dict, n_seeds: int, targets: list[float]
) -> dict:
    fees, slip = info["fees"], info["slippage"]
    T, N = basket.shape
    zfwd = cal.cross_sectional_zscore(cal.forward_return_panel(basket, GEN_REB))
    zfwd = np.where(np.isfinite(zfwd), zfwd, 0.0)
    vol_cache = cal.VolCache(basket)

    _log("-" * 78)
    _log("C. 功效：已知 alpha 注入（4 档 × %d 种子 × 270 格）" % n_seeds)
    _log("-" * 78)
    calib = calibrate_a(basket, targets)
    for tgt, c in calib["targets"].items():
        _log(f"  target sr(年化)={tgt}: a={c['a']:.4f} 实测无成本 sr={c['sr_ann_nocost_mean']:+.4f}")

    res: dict[str, Any] = {"calibration": calib, "n_seeds": int(n_seeds), "levels": {}}
    for tgt in targets:
        a = calib["targets"][str(tgt)]["a"]
        t0 = time.time()
        det = []
        recover = []
        recover_any = []
        infl_cost = []
        infl_nocost = []
        best_sr = []
        dsr270 = []
        gen_ann: list[float] = []
        for seed in range(n_seeds):
            cells = []
            cell_panels: list[np.ndarray] = []
            for fi, fam in enumerate(FAMILIES):
                for wi, win in enumerate(WINDOWS):
                    rng = _seed_rng(seed + 500_000, fi, wi)
                    panel = _panel_informative(basket, a, GEN_REB, zfwd, rng)
                    if fam == "reversal":
                        panel = -panel
                    batch = engine_grid(
                        basket, panel, fam=fam, win=win, fees=fees, slippage=slip,
                        funding=funding, vol_cache=vol_cache,
                    )
                    cells.extend(batch)
                    cell_panels.extend([panel] * len(batch))
            srs = np.array([c["sharpe"] for c in cells])
            k = int(np.argmax(srs))
            e = cells[k]
            best_sr.append(float(srs[k]))
            # 生成构造（q=2/reb=168/equal_weight）在**全部 15 个面板**上的年化 Sharpe
            # —— 用来把「选择效应」与「构造本身更集中」分开（见 §C3-3 拆分）。
            for c in cells:
                if (c["family"] != "reversal" and c["q"] == GEN_Q
                        and c["reb"] == GEN_REB and c["wt"] == GEN_WT):
                    gen_ann.append(float(c["sharpe"]) * np.sqrt(ANNUALIZATION))
            d = dsr_value(e["_pnl"], 270)
            dsr270.append(float(d["value"]))
            det.append(float(d["value"]) > 0.95)
            in_signal = e["family"] != "reversal"
            recover_any.append(bool(in_signal))
            recover.append(bool(in_signal and e["q"] == GEN_Q and e["reb"] == GEN_REB
                                 and e["wt"] == GEN_WT))
            infl_cost.append(float(srs[k]) * np.sqrt(ANNUALIZATION) / float(tgt))

            W = cal.block_weights(
                cell_panels[k],
                n_quantiles=e["q"], rebalance_frequency=e["reb"], weighting=e["wt"],
                vol_row=(lambda _p, _w=e["window"]: vol_cache.row(_w, _p)) if e["wt"] == "inverse_vol" else None,
            )
            pnl0 = cal.pnl_from_weights(basket, W, fees=0.0, slippage=0.0, funding_rates=None)
            infl_nocost.append(cal.per_bar_sharpe(pnl0) * np.sqrt(ANNUALIZATION) / float(tgt))
            if (seed + 1) % 20 == 0 or seed == n_seeds - 1:
                _log(f"  [sr~{tgt}] [{seed+1:03d}/{n_seeds}] "
                     f"检出率累计 {np.mean(det):.3f} 累计 {time.time()-t0:.0f}s")
        res["levels"][str(tgt)] = {
            "a": float(a),
            "n_seeds": int(n_seeds),
            "detect_rate_dsr95": float(np.mean(det)),
            "recover_rate_strict": float(np.mean(recover)),
            "recover_rate_in_signal": float(np.mean(recover_any)),
            "inflation_cost": cal.summarize(infl_cost),
            "inflation_nocost": cal.summarize(infl_nocost),
            "best_sharpe_per_bar": cal.summarize(best_sr),
            "best_sharpe_annualized": cal.summarize(
                [float(x) * np.sqrt(ANNUALIZATION) for x in best_sr]
            ),
            "gen_construction_ann": cal.summarize(gen_ann),
            "best_over_gen_ratio": float(
                np.mean([float(x) * np.sqrt(ANNUALIZATION) for x in best_sr]) / np.mean(gen_ann)
            ),
            "dsr270": cal.summarize(dsr270),
            "raw_dsr270": dsr270,
            "raw_best_sharpe": best_sr,
            "elapsed_s": time.time() - t0,
        }
        lv = res["levels"][str(tgt)]
        _log(f"  ⇒ sr~{tgt}: 检出率 {lv['detect_rate_dsr95']:.3f}  "
             f"严格恢复 {lv['recover_rate_strict']:.3f}  "
             f"含信号 {lv['recover_rate_in_signal']:.3f}  "
             f"高估(含成本) {lv['inflation_cost']['mean']:.3f}×  "
             f"高估(无成本) {lv['inflation_nocost']['mean']:.3f}×  "
             f"最优格年化 {lv['best_sharpe_annualized']['mean']:.3f}  "
             f"生成构造年化 {lv['gen_construction_ann']['mean']:.3f}  "
             f"最优格/生成构造 {lv['best_over_gen_ratio']:.3f}×")
    return res


# ======================================================================
# D. PBO + IS_Train/IS_Validate 对比
# ======================================================================


def part_d(basket: cal.Basket, funding: np.ndarray, info: dict) -> dict:
    fees, slip = info["fees"], info["slippage"]
    vol_cache = cal.VolCache(basket)
    close_wide = pd.DataFrame(basket.closes, index=basket.index, columns=list(basket.columns))
    _log("-" * 78)
    _log("D. PBO（CSCV S=16）— P18 的 270 格，IS_Train，含资金费率")
    _log("-" * 78)

    pnls = []
    keys = []
    t0 = time.time()
    for spec in p18.ITERATION_PLAN:
        p = spec.params
        score = cs.compute_scores(close_wide, p).to_numpy(dtype="float64")
        W = cal.block_weights(
            score, n_quantiles=p.n_quantiles, rebalance_frequency=p.rebalance_frequency,
            weighting=p.weighting,
            vol_row=(lambda _p, _w=p.ranking_window: vol_cache.row(_w, _p)) if p.weighting == "inverse_vol" else None,
        )
        pnls.append(cal.pnl_from_weights(basket, W, fees=fees, slippage=slip, funding_rates=funding))
        keys.append(_key(p.signal_family, p.ranking_window, p.n_quantiles,
                         p.rebalance_frequency, p.weighting))
    M = np.vstack(pnls)
    _log(f"  收益矩阵 {M.shape}（270 格 × {M.shape[1]} bar），耗时 {time.time()-t0:.1f}s")

    res = cal.cscv_pbo(M, n_splits=16)
    logits = res.pop("logits")
    _log(f"  S=16，每块 {res['block_len']} bar（丢弃 {res['bars_dropped']} bar）")
    _log(f"  组合数 = {res['n_combinations']}")
    _log(f"  **PBO = {res['pbo']:.4f}**")
    _log(f"  logit: 均值 {res['logit_mean']:+.4f}  中位 {res['logit_median']:+.4f}  "
         f"p05 {res['logit_quantiles'][0.05]:+.4f}  p95 {res['logit_quantiles'][0.95]:+.4f}")
    hist, edges = np.histogram(logits, bins=20, range=(-6, 6))
    _log("  logit 直方图（bin, 计数）：")
    for i, (h, e0) in enumerate(zip(hist, edges[:-1])):
        _log(f"    [{e0:+.2f}, {edges[i+1]:+.2f})  {h:>5d}")
    res["histogram"] = {"counts": hist.tolist(), "edges": edges.tolist()}

    # ---- D2: P18 选中格在 IS_Train 与 IS_Validate 的 Sharpe ----
    _log("\n  D2. P18 选中格的 IS_Train / IS_Validate 夏普（funding 口径见下）")
    is_tr_sr = cal.per_bar_sharpe(pnls[keys.index(P18_SELECTED_KEY)])
    _log(f"    IS_Train     sr/bar = {is_tr_sr:+.5f}  （年化 {is_tr_sr*np.sqrt(ANNUALIZATION):.3f}）")
    config = utils.load_config()
    uni = p18._universe_info()
    dv: dict[str, Any] = {"is_train": {"sr_per_bar": is_tr_sr,
                                       "annualized": float(is_tr_sr * np.sqrt(ANNUALIZATION))}}
    try:
        close_val = p18._load_basket_close(uni["symbols"], config, p18.Segment.IS_VALIDATE)
        bv = cal.basket_from_wide(close_val)
        spec = next(s for s in p18.ITERATION_PLAN
                    if _key(s.params.signal_family, s.params.ranking_window,
                            s.params.n_quantiles, s.params.rebalance_frequency,
                            s.params.weighting) == P18_SELECTED_KEY)
        cvw = pd.DataFrame(bv.closes, index=bv.index, columns=list(bv.columns))
        sc = cs.compute_scores(cvw, spec.params).to_numpy(dtype="float64")
        vv = cal.VolCache(bv)
        Wv = cal.block_weights(
            sc, n_quantiles=spec.params.n_quantiles,
            rebalance_frequency=spec.params.rebalance_frequency,
            weighting=spec.params.weighting,
            vol_row=(lambda _p, _w=spec.params.ranking_window: vv.row(_w, _p)) if spec.params.weighting == "inverse_vol" else None,
        )
        pnl_v = cal.pnl_from_weights(bv, Wv, fees=fees, slippage=slip, funding_rates=None)
        sr_v = cal.per_bar_sharpe(pnl_v)
        _log(f"    IS_Validate  sr/bar = {sr_v:+.5f}  （年化 {sr_v*np.sqrt(ANNUALIZATION):.3f}）"
             f"  funding=OFF  n_bars={bv.shape[0]}")
        dv["is_validate"] = {
            "sr_per_bar": sr_v,
            "annualized": float(sr_v * np.sqrt(ANNUALIZATION)),
            "n_bars": int(bv.shape[0]),
            "funding": "OFF",
            "funding_blocker": "FTM/USDT:USDT 于 2025-06-19 08:00 终止 ⇒ 本段 TRUNCATED，"
                               "validate_coverage 会 fail-closed；本轮不改该守卫",
        }
        # 同口径的 IS_Train（funding=OFF）以便与 IS_Validate 严格可比
        pnl_tr_off = cal.pnl_from_weights(basket, cal.block_weights(
            cs.compute_scores(close_wide, spec.params).to_numpy(dtype="float64"),
            n_quantiles=spec.params.n_quantiles,
            rebalance_frequency=spec.params.rebalance_frequency,
            weighting=spec.params.weighting,
            vol_row=(lambda _p, _w=spec.params.ranking_window: vol_cache.row(_w, _p)) if spec.params.weighting == "inverse_vol" else None,
        ), fees=fees, slippage=slip, funding_rates=None)
        sr_tr_off = cal.per_bar_sharpe(pnl_tr_off)
        _log(f"    IS_Train     sr/bar = {sr_tr_off:+.5f}  funding=OFF（与 Validate 严格可比）")
        dv["is_train_funding_off"] = {"sr_per_bar": sr_tr_off,
                                      "annualized": float(sr_tr_off * np.sqrt(ANNUALIZATION))}
        dv["decay_ratio"] = float(sr_v / sr_tr_off) if sr_tr_off != 0 else None
        _log(f"    Validate/Train 比值 = {dv['decay_ratio']:.4f}" if dv["decay_ratio"] else "")
    except Exception as exc:  # 失败即如实记录，不静默
        _log(f"    [失败] IS_Validate 计算未完成：{type(exc).__name__}: {exc}")
        dv["is_validate_error"] = f"{type(exc).__name__}: {exc}"

    res["d2"] = dv
    return res


# ======================================================================
# main
# ======================================================================


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="P21 检测框架标定（只标定，不改门槛）")
    ap.add_argument("--part", choices=("validate", "B", "C", "D", "all"), default="validate")
    ap.add_argument("--seeds-b", type=int, default=200)
    ap.add_argument("--seeds-c", type=int, default=100)
    ap.add_argument("--targets", default="0.25,0.5,1.0,1.5")
    ap.add_argument(
        "--funding",
        choices=("on", "off"),
        default="on",
        help="显式声明资金费率口径（默认 on；会覆盖配置值并打印告警，不改配置字节）",
    )
    ap.add_argument("--out", default=None, help="可选：JSON 输出路径（默认写系统临时目录）")
    args = ap.parse_args(argv)

    _log("=" * 78)
    _log("P21 检测框架标定（只标定：不改门槛、不加策略、不登记 trial）")
    _log("=" * 78)

    basket, funding, info = load_is_train(args.funding == "on")
    _log(f"IS_Train: {info['n_bars']} bars × {info['n_symbols']} symbols  "
         f"{info['span'][0]} → {info['span'][1]}")
    finfo = info["funding"]
    _log(f"costs: fees={info['fees']}  slippage={info['slippage']}  "
         f"funding={'ON' if finfo['enabled'] else 'OFF'}")
    if finfo["enabled"]:
        _log(f"  funding: {finfo['records']} 条记录  {finfo['by_interval']}  "
             f"有结算 bar {finfo['nonzero_bars']}/{info['n_bars']}")
    _log(f"universe: {info['universe_size']} 标的  {info['universe_ref']}  "
         f"hash={info['universe_hash'][:16]}")

    out = Path(args.out) if args.out else Path(tempfile.gettempdir()) / "p21_calibration_result.json"

    def _dump() -> None:
        """增量落盘：每完成一段就写，避免中途被终止后全部丢失。

        走**已接线原语** ``utils.write_json``（协议 §21ter：写盘前过 frozen-path
        门），不再自行 ``open(..., "w")`` —— 后者会被
        ``test_phase2_p14_write_script_coverage_is_complete`` 判为「直接写盘却未接线」。
        """
        utils.write_json(out, payload)

    payload: dict[str, Any] = {"info": info}
    if args.part in ("validate", "all"):
        payload["validate"] = part_validate(basket, funding, info)
        _dump()
        if not payload["validate"]["passed"]:
            _log("\n[停机] 引擎与生产实现不等价 ⇒ 标定结果不可信，不继续。")
            return 4
    if args.part in ("B", "all"):
        payload["B"] = part_b(basket, funding, info, args.seeds_b)
        _dump()
    if args.part in ("C", "all"):
        targets = [float(x) for x in str(args.targets).split(",") if x.strip()]
        payload["C"] = part_c(basket, funding, info, args.seeds_c, targets)
        _dump()
    if args.part in ("D", "all"):
        payload["D"] = part_d(basket, funding, info)
        _dump()

    _dump()
    _log(f"\n结果缓存（系统临时目录，非仓库）：{out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
