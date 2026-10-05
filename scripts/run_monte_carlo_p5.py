"""P5 Monte Carlo 诊断 runner（任务书：``reports/phase2-p5-monte-carlo-order.md``）。

对 **P18 选中配置在 IS_Train 的逐 bar 收益序列**做 stationary-bootstrap
Monte Carlo，输出 Sharpe / total_return / max_drawdown 的 5/50/95 分位与
P(sharpe≤0)，以及 5 种子的分位数波动（量化 MC 误差）。

铁律
----
1. **不碰 OOS**：只读 ``Segment.IS_TRAIN``，相位恒为 ``ResearchPhase.RESEARCH``
   （与 P18 终局脚本的 IS_Train 路径逐字一致）；不切换 ``FROZEN_EVALUATION``。
2. **不是 trial**：不写 trial 台账；``dsr_n`` 只读（写入结果供「不变」证明）。
3. **诊断不设门槛**（任务书 §2：门槛等真实数据之后再定）。
4. **局限必须随结果同行**：MC 不能衡量参数选择的过拟合（DSR/PBO 的职责）。

输出
----
``reports/phase2-p5-monte-carlo/monte_carlo_results.json``
``reports/phase2-p5-monte-carlo/README.md``（人读摘要，含局限声明）

运行::

    PYTHONPATH=scripts ./vbt/.venv/Scripts/python.exe scripts/run_monte_carlo_p5.py
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(_ROOT / "scripts"))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from quantlab import frozen_preflight as _fp  # noqa: E402
from quantlab import utils  # noqa: E402
from quantlab.evaluation import monte_carlo as mc  # noqa: E402
from quantlab.evaluation import ResearchPhase, Segment  # noqa: E402
from quantlab.strategies import cross_sectional as cs  # noqa: E402
from quantlab.trials import dsr_n_from_ledger  # noqa: E402  # 只读！

TIMEFRAME: str = "1h"
AF: float = 8760.0  # 1h bar 年化因子（权威口径来自配置 timeframe）

#: P18 选中配置（运行时从终局 final_summary 读取，不硬编码 —— 与
#: ``run_cross_sectional_final_pit.py`` 同源）。
FINAL_SUMMARY = _ROOT / "reports" / "phase2-cross-sectional-pit-true-oos" / "final_summary.json"

#: 台账（**只读**：取 dsr_n 供「不变」证明）。
LEDGER = _ROOT / "experiments" / "trial_ledger.tsv"

#: 任务书 §2.1：块长 = 调仓间隔（720 bar）× {0.5, 1, 2}。
BLOCKS: tuple[float, ...] = (360.0, 720.0, 1440.0)

#: 任务书 §3：10000 次重采样 × 5 个种子（固定并写入结果）。
N_RESAMPLES = 10_000
SEEDS: tuple[int, ...] = (2026100401, 2026100402, 2026100403, 2026100404, 2026100405)

OUTDIR = _ROOT / "reports" / "phase2-p5-monte-carlo"


def _log(msg: str) -> None:
    print(msg, flush=True)


def _selected_params(path: Path) -> tuple[cs.CrossSectionalParams, str, dict[str, Any]]:
    """从 P18 终局 summary 读取**实际选出**的参数与 trial_id（不硬编码）。"""
    doc = json.loads(path.read_text(encoding="utf-8"))
    sp = doc.get("parameters") or {}
    params = cs.CrossSectionalParams(
        signal_family=sp["signal_family"],
        ranking_window=int(sp["ranking_window"]),
        n_quantiles=int(sp["n_quantiles"]),
        rebalance_frequency=int(sp["rebalance_frequency"]),
        weighting=sp["weighting"],
    )
    return params, str(doc.get("selected_trial_id")), doc.get("costs") or {}


def _segment_close_wide(symbols: list[str], config: dict[str, Any]) -> pd.DataFrame:
    """读 IS_Train 一篮子 close（与 P18 终局脚本同一读取通道，RESEARCH 相位）。"""
    rng = utils.declared_segment_range(Segment.IS_TRAIN)
    series: dict[str, pd.Series] = {}
    for sym in symbols:
        df = utils.load_raw(sym, TIMEFRAME, config, columns=["close"])
        series[sym] = utils.slice_range(
            df["close"].astype("float64"),
            rng,
            phase=ResearchPhase.RESEARCH,  # ⚠️ 恒 RESEARCH：不碰 FROZEN_EVALUATION
            purpose=f"run_monte_carlo_p5(IS_Train,{sym})",
        )
    ref = None
    for sym, s in series.items():
        if ref is None:
            ref = s
        elif not s.index.equals(ref.index):
            raise ValueError(f"标的 {sym} 观测段未对齐（横截面拒绝取交集）")
    return pd.DataFrame(series)


def _seed_dispersion(runs: list[dict[str, Any]]) -> dict[str, Any]:
    """跨 5 种子的分位数波动（任务书 §3：量化 Monte Carlo 误差）。"""
    def _stats(vals: np.ndarray) -> dict[str, Any]:
        return {
            "min": float(vals.min()),
            "max": float(vals.max()),
            "std": float(vals.std(ddof=1)) if vals.size > 1 else None,
            "range": float(vals.max() - vals.min()),
        }
    out: dict[str, Any] = {}
    for key in ("sharpe", "total_return", "max_drawdown"):
        for q in ("q05", "q50", "q95"):
            vals = np.array([r[key][q] for r in runs], dtype="float64")
            out[f"{key}.{q}"] = _stats(vals)
    share = np.array([r["sharpe_le_zero_share"] for r in runs], dtype="float64")
    out["sharpe_le_zero_share"] = _stats(share)
    return out


def _json_safe(obj: Any) -> Any:
    """递归把 NaN/inf 换成 None（pandas 读 TSV 的空列会产生 NaN）。"""
    if isinstance(obj, dict):
        return {k: _json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_json_safe(v) for v in obj]
    if isinstance(obj, float) and not np.isfinite(obj):
        return None
    return obj


def main() -> int:
    ap = argparse.ArgumentParser(description="P5 Monte Carlo 稳健性诊断")
    ap.add_argument("--n-resamples", type=int, default=N_RESAMPLES)
    ap.add_argument("--seeds", type=int, nargs="+", default=list(SEEDS))
    ap.add_argument("--outdir", default=str(OUTDIR))
    args = ap.parse_args()

    t_start = time.time()
    clock_start = datetime.now(timezone.utc).isoformat()

    # ---- 1. 选中配置（运行时读取）----
    params, selected_trial_id, costs = _selected_params(FINAL_SUMMARY)
    fees = float(costs.get("fees", 0.001))
    slippage = float(costs.get("slippage", 0.0005))
    _log(f"[1] 选中配置: {selected_trial_id}")
    _log(f"    params={params.to_dict()}  fees={fees} slippage={slippage}")

    rebalance = int(params.rebalance_frequency)
    blocks = [float(rebalance * m) for m in (0.5, 1.0, 2.0)]
    _log(f"[2] 块长（调仓间隔 {rebalance} bar × 0.5/1/2）= {blocks}")

    # ---- 2. IS_Train 收益序列（与 P18 终局同一路径重算）----
    config = utils.load_config()
    uni = utils.load_universe(_ROOT / "configs" / "universe-pit.yaml")
    symbols = utils.universe_symbols(uni)
    _log(f"[3] universe: {len(symbols)} symbols")

    close_tr = _segment_close_wide(symbols, config)
    tw = cs.build_target_weights(close_tr, params)
    rets = cs.bar_returns(close_tr, tw, fees=fees, slippage=slippage)
    arr = pd.to_numeric(rets, errors="coerce").to_numpy(dtype="float64")
    _log(f"    IS_Train bars={arr.size}  mean={arr.mean():.3e}  std={arr.std(ddof=1):.3e}")
    if not np.all(np.isfinite(arr)):
        raise ValueError("IS_Train 收益序列含非有限值 —— 拒绝（fail-closed）")

    # 台账侧影（只读，供「不变」证明）
    ledger_sha_before = hashlib.sha256(LEDGER.read_bytes()).hexdigest()
    dsr_n_before = dsr_n_from_ledger(str(LEDGER))

    # ---- 3. Monte Carlo（3 块长 × 5 种子 × N 次）----
    results_by_block: dict[str, list[dict[str, Any]]] = {}
    for mb in blocks:
        runs = []
        for seed in args.seeds:
            t0 = time.time()
            r = mc.run_monte_carlo(arr, mean_block=mb, af=AF,
                                   n_resamples=args.n_resamples, seed=seed)
            runs.append(r)
            _log(f"    block={mb:7.0f} seed={seed}  "
                 f"sharpe q05/50/95 = {r['sharpe']['q05']:.3f}/"
                 f"{r['sharpe']['q50']:.3f}/{r['sharpe']['q95']:.3f}  "
                 f"P(sh<=0)={r['sharpe_le_zero_share']:.4f}  "
                 f"({time.time() - t0:.1f}s)")
        results_by_block[f"mean_block_{int(mb)}"] = runs

    # 台账不变证明
    ledger_sha_after = hashlib.sha256(LEDGER.read_bytes()).hexdigest()
    dsr_n_after = dsr_n_from_ledger(str(LEDGER))
    assert ledger_sha_before == ledger_sha_after, "MC 改变了台账字节（违约）"
    assert dsr_n_before == dsr_n_after, "MC 改变了 dsr_n（违约）"
    _log(f"[4] 台账字节与 dsr_n 不变: dsr_n={dsr_n_after['dsr_n']} ✓")

    t_end = time.time()
    clock_end = datetime.now(timezone.utc).isoformat()

    # ---- 4. 汇总（每块长取 5 种子的中位 run 呈现 + 全部保留）----
    payload: dict[str, Any] = {
        "report_id": "P5-MONTE-CARLO-DIAGNOSIS-1.0.0",
        "generated_at_utc": clock_end,
        "task_order": "reports/phase2-p5-monte-carlo-order.md",
        "method_version": mc.MC_METHOD_VERSION,
        "limitations": [
            "Monte Carlo 重采样不能衡量参数选择的过拟合 —— 那是 DSR/PBO 的职责；",
            "它回答的是「若历史以相同分布重演，指标分布如何」。",
        ],
        "selected_trial_id": selected_trial_id,
        "params": params.to_dict(),
        "fees": fees,
        "slippage": slippage,
        "af": AF,
        "timeframe": TIMEFRAME,
        "n_bars": int(arr.size),
        "observed_is_train": {
            "per_bar_sharpe": float(arr.mean() / arr.std(ddof=1)),
            "annualized_sharpe": float(arr.mean() / arr.std(ddof=1) * np.sqrt(AF)),
            "total_return": float(np.prod(1.0 + arr) - 1.0),
            "max_drawdown": float(
                (np.cumprod(1.0 + arr) / np.maximum.accumulate(np.cumprod(1.0 + arr)) - 1.0).min()
            ),
        },
        "blocks": [float(b) for b in blocks],
        "seeds": [int(s) for s in args.seeds],
        "n_resamples": int(args.n_resamples),
        "rebalance_frequency_bars": rebalance,
        "runs_by_block": results_by_block,
        "seed_dispersion_by_block": {
            k: _seed_dispersion(v) for k, v in results_by_block.items()
        },
        "ledger_integrity": {
            "trial_ledger_sha256_before": ledger_sha_before,
            "trial_ledger_sha256_after": ledger_sha_after,
            "dsr_n_before": dsr_n_before,
            "dsr_n_after": dsr_n_after,
            "unchanged": ledger_sha_before == ledger_sha_after
            and dsr_n_before == dsr_n_after,
        },
        "wall_seconds": round(t_end - t_start, 1),
        "clock_start_utc": clock_start,
        "clock_end_utc": clock_end,
    }

    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    # 写盘**只经由已接线原语**（§21ter：frozen-path 门在原语内部）——
    # 与项目既有报告产物一致（如 true_oos_evaluation.json 同为原语产物）。
    utils.write_json(outdir / "monte_carlo_results.json", _json_safe(payload))
    _log(f"[5] 结果已写入 {outdir / 'monte_carlo_results.json'}")

    # ---- 5. 人读摘要（含局限声明，同行输出）----
    lines = [
        "# P5 Monte Carlo 诊断摘要（机器可读全文见 monte_carlo_results.json）",
        "",
        f"- 选中配置：`{selected_trial_id}`（IS_Train，{arr.size} bar）",
        f"- 方法：stationary bootstrap，块长 = 调仓间隔 × 0.5/1/2 = "
        f"{[int(b) for b in blocks]}，每档 {args.n_resamples} 次 × "
        f"{len(args.seeds)} 种子",
        "",
        "> ⚠️ **局限**：Monte Carlo 重采样**不能**衡量参数选择的过拟合"
        "（那是 DSR/PBO 的职责）。本结果只回答「若历史以相同分布重演，",
        "> 指标分布如何」。**诊断，不设通过门槛**（任务书 §2）。",
        "",
        "| 块长 | sharpe q05 | q50 | q95 | P(sharpe≤0) | total_ret q05/q50/q95 | mdd q05/q50/q95 |",
        "|---|---|---|---|---|---|---|",
    ]
    for k, runs in results_by_block.items():
        med = runs[len(runs) // 2]  # 种子排序中位（展示用；全部 runs 在 JSON）
        lines.append(
            f"| {k} | {med['sharpe']['q05']:.3f} | {med['sharpe']['q50']:.3f} "
            f"| {med['sharpe']['q95']:.3f} | {med['sharpe_le_zero_share']:.4f} "
            f"| {med['total_return']['q05']:.3f}/{med['total_return']['q50']:.3f}/"
            f"{med['total_return']['q95']:.3f} "
            f"| {med['max_drawdown']['q05']:.3f}/{med['max_drawdown']['q50']:.3f}/"
            f"{med['max_drawdown']['q95']:.3f} |"
        )
    lines += [
        "",
        f"- 台账与 dsr_n：**不变**（sha256 前后一致；dsr_n="
        f"{dsr_n_after['dsr_n']}）",
        f"- 耗时：{t_end - t_start:.1f}s（UTC {clock_start} → {clock_end}）",
    ]
    _fp.guarded_write_text(outdir / "README.md", "\n".join(lines) + "\n")
    _log(f"[6] 摘要已写入 {outdir / 'README.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
