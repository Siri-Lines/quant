"""含资金费率的 IS_Train 重新评估（P20-C，**只读、不登记**）。

用途
----
1. **B3 回归**：``--mode off`` 下 P18 选中配置的 ``total_return`` 必须与既有
   ``0.7116643`` 逐位一致（同时对比 ``bar_returns`` 的 sha256）。
2. **C 项 dry-run**：``--mode on`` 下把 270 格网格在**含资金费率**的成本口径下
   重算一遍 IS_Train，报告选出参数、与 P18 是否一致、P18 配置的新排名、Top-10 变化。

硬约束
------
* **不 import 台账写路径、不调用 record_trial、不写任何台账 / 评估产物**
  （本脚本唯一的输出是 stdout；``--json-out`` 需显式指定且默认关闭）。
* **只取 ``Segment.IS_TRAIN``**；相位门在 ``utils.slice_range`` 内强制，OOS 读不到。
* 网格与 P18 **同源**：直接 ``import run_cross_sectional_iteration_pit`` 取
  ``ITERATION_PLAN``，不复制常量（避免「只增不改」被破坏）。

运行
----
    PYTHONPATH=scripts ./vbt/.venv/Scripts/python.exe scripts/run_funding_regression_grid.py \
        --mode off --only-selected
    PYTHONPATH=scripts ./vbt/.venv/Scripts/python.exe scripts/run_funding_regression_grid.py \
        --mode on
"""

from __future__ import annotations

import argparse
import hashlib
import sys
import time
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(_ROOT / "scripts"))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

import run_cross_sectional_iteration_pit as p18  # noqa: E402
from quantlab import funding as fnd  # noqa: E402
from quantlab import utils  # noqa: E402
from quantlab.strategies import cross_sectional as cs  # noqa: E402

STARTING_CAPITAL = float(p18.STARTING_CAPITAL)
GOLDEN_KEY = "momentum-w720-q8-r720-equal_weight"
P18_TOTAL_RETURN = 0.7116643


def _log(msg: str) -> None:
    print(msg, flush=True)


def _per_bar_sharpe(rets: pd.Series) -> float:
    a = pd.to_numeric(rets, errors="coerce").to_numpy(dtype="float64")
    sd = float(np.std(a, ddof=1)) if a.size > 1 else 0.0
    if not np.isfinite(sd) or sd <= 0.0:
        raise ValueError("零波动 —— 无法计算 per-bar Sharpe")
    return float(np.mean(a) / sd)


def _key(params: dict[str, Any]) -> str:
    return (
        f"{params['signal_family']}-w{params['ranking_window']}-"
        f"q{params['n_quantiles']}-r{params['rebalance_frequency']}-{params['weighting']}"
    )


def evaluate(
    close_wide: pd.DataFrame,
    params: cs.CrossSectionalParams,
    *,
    fees: float,
    slippage: float,
    funding_rates: pd.DataFrame | None,
) -> dict[str, Any]:
    eq, _w, meta = cs.build_equity_for_segment(
        close_wide,
        params,
        starting_capital=STARTING_CAPITAL,
        fees=fees,
        slippage=slippage,
        funding_rates=funding_rates,
    )
    rets = cs.bar_returns(
        close_wide,
        cs.build_target_weights(close_wide, params),
        fees=fees,
        slippage=slippage,
        funding_rates=funding_rates,
    )
    total_return = float(eq.iloc[-1] / STARTING_CAPITAL - 1.0)
    mdd = float((eq / eq.cummax() - 1.0).min())
    return {
        "params": params.to_dict(),
        "key": _key(params.to_dict()),
        "per_bar_sharpe": _per_bar_sharpe(rets),
        "total_return": total_return,
        "max_drawdown": mdd,
        "n_observations": int(len(rets)),
        "returns_sha256": hashlib.sha256(
            np.ascontiguousarray(rets.to_numpy(dtype="float64")).tobytes()
        ).hexdigest(),
        "equity_tail": float(eq.iloc[-1]),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="含/不含资金费率的 IS_Train 重估（只读、不登记）")
    ap.add_argument(
        "--mode",
        choices=("config", "off", "on"),
        default="config",
        help="config=按配置的 costs.funding.enabled；off/on=显式覆盖（会打印告警）",
    )
    ap.add_argument("--only-selected", action="store_true", help="只评估 P18 选中配置（回归用）")
    ap.add_argument("--json-out", default=None, help="可选：把结果写到该路径（默认不写）")
    ap.add_argument("--top", type=int, default=10)
    args = ap.parse_args(argv)

    config = utils.load_config()
    fees = float(config.get("costs", {}).get("fees", 0.0))
    slippage = float(config.get("costs", {}).get("slippage", 0.0))
    settings = fnd.read_funding_settings(config)

    if args.mode == "config":
        use_funding = bool(settings["enabled"])
    else:
        use_funding = args.mode == "on"
    if args.mode != "config" and use_funding != bool(settings["enabled"]):
        _log(
            f"[warn] CLI --mode={args.mode} **覆盖**了配置 costs.funding.enabled="
            f"{settings['enabled']} —— 仅用于本轮只读实验，不改变生产配置"
        )

    _log("=" * 78)
    _log(f"IS_Train 重估（只读，不登记）  funding={'ON' if use_funding else 'OFF'}")
    _log(f"costs = fees={fees} slippage={slippage}  "
         f"funding.enabled(配置)={settings['enabled']}  raw_dir={settings['raw_dir']}")
    _log("=" * 78)

    uni = p18._universe_info()
    _log(f"universe = {uni['universe_size']} 标的  ref={uni['universe_ref']}  "
         f"hash={str(uni['universe_hash'])[:16]}")

    t0 = time.time()
    close_wide = p18._load_basket_close(uni["symbols"], config, p18.Segment.IS_TRAIN)
    _log(f"IS_Train 宽表: {close_wide.shape[0]} bars x {close_wide.shape[1]} symbols  "
         f"span {close_wide.index[0]} -> {close_wide.index[-1]}")

    funding_rates: pd.DataFrame | None = None
    if use_funding:
        raw_dir = Path(str(settings["raw_dir"]))
        if not raw_dir.is_absolute():
            raw_dir = _ROOT / raw_dir
        records = fnd.load_raw_records(raw_dir, uni["symbols"])
        funding_rates, meta = fnd.build_aligned_rates(records, close_wide.index, uni["symbols"])
        _log(f"资金费率：{meta['n_records']} 条记录 → 对齐矩阵 {funding_rates.shape}；"
             f"节奏分档 {list(meta['by_interval'].keys())}")
        for interval, syms in meta["by_interval"].items():
            _log(f"  {interval}h：{len(syms)} 个标的")
        _log(f"  对齐窗口 = {meta['window'][0]} → {meta['window'][1]}（半开）")
        nonzero_rows = int((funding_rates.abs().sum(axis=1) > 0).sum())
        _log(f"  有结算的 bar 数 = {nonzero_rows} / {len(funding_rates)}")

    plan = p18.ITERATION_PLAN
    if args.only_selected:
        plan = tuple(s for s in plan if _key(s.params.to_dict()) == GOLDEN_KEY)
        if not plan:
            _log(f"[错误] 网格里找不到 P18 选中配置 {GOLDEN_KEY}")
            return 2

    _log("\n" + "-" * 78)
    _log(f"逐格评估：{len(plan)} 格（funding={'ON' if funding_rates is not None else 'OFF'}）")
    _log("-" * 78)

    results: list[dict[str, Any]] = []
    for i, spec in enumerate(plan, 1):
        r = evaluate(
            close_wide,
            spec.params,
            fees=fees,
            slippage=slippage,
            funding_rates=funding_rates,
        )
        results.append(r)
        if len(plan) <= 12 or i % 30 == 0 or i == len(plan):
            _log(f"  [{i:03d}/{len(plan)}] {r['key']:<48} "
                 f"sr={r['per_bar_sharpe']:+.5f} ret={r['total_return']:+.4f}")

    elapsed = time.time() - t0
    _log(f"\n耗时 {elapsed:.1f}s")

    if args.only_selected:
        r = results[0]
        _log("\n" + "=" * 78)
        _log("B3 回归（funding 关闭 ⇒ 必须逐位复现 P18 口径）")
        _log("=" * 78)
        _log(f"  key            = {r['key']}")
        _log(f"  total_return   = {r['total_return']:.7f}")
        _log(f"  P18 记录        = {P18_TOTAL_RETURN:.7f}")
        _log(f"  Δ              = {r['total_return'] - P18_TOTAL_RETURN:+.3e}")
        _log(f"  bar_returns sha = {r['returns_sha256']}")
        ok = abs(r["total_return"] - P18_TOTAL_RETURN) < 5e-7
        _log(f"  判定           = {'✅ 一致（7 位有效数字内）' if ok else '❌ 不一致'}")
        if args.json_out:
            utils.write_json_strict(Path(args.json_out), {"mode": args.mode, "selected": r})
        return 0 if ok else 1

    ranked = sorted(results, key=lambda x: x["per_bar_sharpe"], reverse=True)
    top = ranked[: args.top]
    winner = ranked[0]

    _log("\n" + "=" * 78)
    _log(f"含资金费率的 IS_Train 排名（Top {args.top}，按 per-bar Sharpe 降序）")
    _log("=" * 78)
    for i, r in enumerate(top, 1):
        _log(f"  {i:>2}. {r['key']:<48} sr={r['per_bar_sharpe']:+.5f} "
             f"ret={r['total_return']:+.4f} mdd={r['max_drawdown']:+.4f}")

    golden = next((r for r in results if r["key"] == GOLDEN_KEY), None)
    if golden is None:
        _log(f"\n[错误] 网格里找不到 {GOLDEN_KEY}")
        return 2
    golden_rank = next(i for i, r in enumerate(ranked, 1) if r["key"] == GOLDEN_KEY)

    _log("\n" + "-" * 78)
    _log("C2 结论")
    _log("-" * 78)
    _log(f"  新口径选出     = {winner['key']}")
    _log(f"                  sr={winner['per_bar_sharpe']:+.5f} ret={winner['total_return']:+.4f}")
    _log(f"  P18 选中       = {GOLDEN_KEY}")
    _log(f"                  sr={golden['per_bar_sharpe']:+.5f} ret={golden['total_return']:+.4f}")
    same = winner["key"] == GOLDEN_KEY
    _log(f"  是否一致       = {'✅ 一致' if same else '❌ 不同 ⇒ 按 C3 停机'}")
    _log(f"  P18 配置新排名 = 第 {golden_rank} / {len(ranked)}")
    _log(f"  与第 1 名差距  = sr {golden['per_bar_sharpe'] - winner['per_bar_sharpe']:+.5f}")

    if args.json_out:
        utils.write_json_strict(
            Path(args.json_out),
            {
                "mode": args.mode,
                "funding_enabled": True,
                "n_cells": len(results),
                "selected": winner,
                "p18_selected": {"key": GOLDEN_KEY, "rank": golden_rank, **golden},
                "top": top,
                "all": results,
            },
        )
    return 0 if same else 3


if __name__ == "__main__":
    raise SystemExit(main())
