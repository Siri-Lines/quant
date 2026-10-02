"""Independent verification of the OOS-isolation claim.

This does NOT trust walk_forward.py's own flags. It re-derives the claim from
artifact files and from a deliberate re-run of the selection procedure:
  - IS-selected params recorded in the JSON must be exactly the argmax over the
    IS trials CSV (which contains only IS metrics).
  - No OOS metric appears anywhere among IS trial rows.
  - IS and OOS windows must not overlap in time.
  - OOS evaluation must be reproducible: rerun the locked params on OOS and
    compare against recorded values.
"""
import sys
from pathlib import Path

sys.path.insert(0, "scripts")
import pandas as pd

from quantlab import utils

cfg = utils.load_config()
exp = utils.resolve_path("experiments")

for method in ("rolling", "expanding"):
    jp = exp / f"walk_forward_{method}.json"
    tp = exp / f"walk_forward_{method}_is_trials.csv"
    if not jp.is_file():
        print(f"[skip] {method}: no json")
        continue

    payload = utils.read_json(jp)
    trials = pd.read_csv(tp)
    print("=" * 70)
    print(f"METHOD = {method}")
    print("=" * 70)

    # --- 1. IS trials must contain ONLY IS metrics ---
    oos_cols = [c for c in trials.columns if "oos" in c.lower()]
    print(f"1) trials 表中含 'oos' 的列: {oos_cols or '无'}  -> {'PASS' if not oos_cols else 'FAIL'}")

    # --- 2. recorded selection == argmax of IS trials (per window) ---
    mismatches = []
    for w in payload["windows"]:
        wid, sel = w["window_id"], w.get("selected_params")
        sub = trials[trials["window_id"] == wid]
        elig = sub[sub["eligible"] == True]  # noqa: E712
        pool = elig if len(elig) else sub
        if pool.empty:
            continue
        # replicate ranking: sharpe desc, total_return desc, max_drawdown desc
        best = pool.sort_values(
            ["sharpe", "total_return", "max_drawdown"], ascending=[False, False, False]
        ).iloc[0]
        best_params = {"fast_window": int(best["fast_window"]), "slow_window": int(best["slow_window"])}
        if sel != best_params:
            mismatches.append((wid, sel, best_params))
    print(f"2) 记录参数 == IS 试验内最优: {'PASS' if not mismatches else 'FAIL'}")
    for m in mismatches:
        print(f"     {m}")

    # --- 3. IS/OOS must not overlap ---
    overlaps = []
    for w in payload["windows"]:
        isr = utils.TimeRange.parse(w["is"]["start"], w["is"]["end"])
        oosr = utils.TimeRange.parse(w["oos"]["start"], w["oos"]["end"])
        if isr.overlaps(oosr):
            overlaps.append(w["window_id"])
    print(f"3) IS/OOS 无时间重叠: {'PASS' if not overlaps else 'FAIL ' + str(overlaps)}")

    # --- 4. OOS metrics reproducible from locked params ---
    import numpy as np
    from walk_forward import build_signals, run_backtest

    close = utils.load_close(payload["symbol"], payload["timeframe"], cfg)
    costs = payload["costs"]
    bad = []
    for w in payload["windows"]:
        sel, oos_rec = w.get("selected_params"), w.get("oos_metrics")
        if not sel or not oos_rec:
            continue
        oosr = utils.TimeRange.parse(w["oos"]["start"], w["oos"]["end"])
        seg = utils.slice_range(close, oosr)
        e, x = build_signals(seg, sel["fast_window"], sel["slow_window"])
        m = run_backtest(seg, e, x, costs["fees"], costs["slippage"], payload["init_cash"])
        if not np.isclose(m["total_return"], oos_rec["total_return"], rtol=1e-9, atol=1e-12):
            bad.append((w["window_id"], m["total_return"], oos_rec["total_return"]))
    print(f"4) OOS 可复现（重算 == 记录）: {'PASS' if not bad else 'FAIL'}")
    for b in bad:
        print(f"     {b}")

    # --- 5. leakage flag ---
    print(f"5) 自报 leakage: {payload['leakage_audit']['OOS_leakage_detected']}")
    print()
