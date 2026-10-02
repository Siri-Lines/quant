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

# 不依赖 CWD：无论从哪个目录运行，都把本文件所在的 scripts/ 目录加入 sys.path
_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

import pandas as pd

from quantlab import access, utils

# ---------------------------------------------------------------------------
# Phase 1.5：显式声明相位。
#
# 本脚本是**复核（forensics）工具**，不是研究工具：
#   - 它**不选择**任何参数（check #2 只把已记录的选择与 IS 试验表对照）；
#   - 它重算的是**已发布产物**里记录过的窗口 OOS 数值，用于复现性比对。
# 按两相模型，这是「终局评估 / 复核」性质 -> FROZEN_EVALUATION。
#
# 为什么不能声明 RESEARCH：既有产物（EXP-20260922-01/03/04）是在
# IS_Train 边界约束上线**之前**跑出来的，其 WF_04..WF_06 的窗口 OOS
# 区间实际越入了被锁的项目 OOS 段（2025-07-01 起）。在 RESEARCH 相下
# 这些切片会被内核门正确拒绝 —— 那不是 bug，而是**发现**（见下方 check #7）。
# 「已经发布的历史数值的复核」与「研究阶段消费 OOS」是两回事，
# 因此这里如实声明为 FROZEN_EVALUATION，而不是把门关掉。
# ---------------------------------------------------------------------------
access.declare_process_phase(
    access.FROZEN_EVALUATION,
    reason="复核已发布产物的记录值（不选择参数）；历史窗口越入被锁段由 check #7 显式报告",
)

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
    # 排序字段与方向必须来自 payload 记录的 ranking 配置（不硬编码方向）
    rk = payload.get("ranking") or {}
    fields = [rk.get("primary"), rk.get("secondary"), rk.get("tertiary")]
    fields = [f for f in fields if isinstance(f, str) and f.strip()]
    if not fields:
        fields = ["sharpe", "total_return", "max_drawdown"]
    asc = rk.get("ascending")
    if not isinstance(asc, (list, tuple)):
        asc = [False] * len(fields)
    asc = list(asc) + [False] * max(0, len(fields) - len(asc))
    asc = [bool(a) for a in asc[: len(fields)]]
    print(f"   排序字段={fields} ascending={asc}")

    mismatches = []
    for w in payload["windows"]:
        wid, sel = w["window_id"], w.get("selected_params")
        sub = trials[trials["window_id"] == wid]
        elig = sub[sub["eligible"] == True]  # noqa: E712
        pool = elig if len(elig) else sub
        if pool.empty:
            continue
        best = pool.sort_values(list(fields), ascending=asc).iloc[0]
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

    # --- 6. WFE status 一致性（VALID 有比值；UNSTABLE_DENOMINATOR 必须为 null）---
    thr = (payload.get("wfe_config") or {}).get("denominator_min_abs_sharpe")
    bad_wfe = []
    valid_n = unstable_n = 0
    for w in payload["windows"]:
        st = w.get("wfe_status")
        is_sh = (w.get("is_metrics") or {}).get("sharpe")
        if st == "VALID":
            valid_n += 1
            if w.get("wfe") is None:
                bad_wfe.append((w["window_id"], "VALID 但 wfe 为 null"))
            elif thr is not None and is_sh is not None and abs(is_sh) < thr:
                bad_wfe.append((w["window_id"], f"|IS Sharpe|={abs(is_sh)} < thr={thr} 却标 VALID"))
        elif st == "UNSTABLE_DENOMINATOR":
            unstable_n += 1
            if w.get("wfe") is not None:
                bad_wfe.append((w["window_id"], f"UNSTABLE 但 wfe={w.get('wfe')}"))
            if thr is not None and is_sh is not None and abs(is_sh) >= thr:
                bad_wfe.append((w["window_id"], f"|IS Sharpe|={abs(is_sh)} >= thr={thr} 却标 UNSTABLE"))
        elif st is not None:
            bad_wfe.append((w["window_id"], f"未知 wfe_status={st}"))
    print(f"6) WFE status 一致性 (thr={thr}; VALID={valid_n}, UNSTABLE={unstable_n}): "
          f"{'PASS' if not bad_wfe else 'FAIL'}")
    for b in bad_wfe:
        print(f"     {b}")

    # --- 7. 项目级边界：窗口 OOS 是否越入**被锁段**（Phase 1.5 新增，纯元数据检查）---
    # 前 6 项检查的是「窗口内部的 IS/OOS 隔离」；本项检查的是
    # 「整个 WFO 是否跑出了 IS_Train、吃进了项目级 OOS 保留段」。
    # 这是两个不同层次的问题，此前没有任何检查覆盖第二层。
    _decls = access.declared_segments().declarations
    locked_segs = {s: d for s, d in _decls.items() if d.is_locked_in_research}
    crossing = []
    for w in payload["windows"]:
        oosr = utils.TimeRange.parse(w["oos"]["start"], w["oos"]["end"])
        for seg, d in locked_segs.items():
            if oosr.start < d.end and d.start < oosr.end:
                crossing.append((w["window_id"], seg, str(oosr)))
    if crossing:
        # 注意：这是**已发布历史产物**的既成事实，不是本次运行的失败。
        # 因此打印 VIOLATION 而不是 FAIL —— 它必须被看见，但不改变复核脚本的退出码
        # （历史产物不可改写；新引擎已由 boundary_policy + 内核相位门阻断复发）。
        # 注意格式：不要写成 ``VIOLATION(3)`` —— 该字面量含子串 ``3) ``，
        # 会污染下游对检查编号的计数（本项为纯报告项，编号必须唯一可辨）。
        print(f"7) 窗口越入被锁段{list(locked_segs)}: VIOLATION count={len(crossing)} —— 历史产物")
        for wid, seg, rng in crossing:
            print(f"     {wid} OOS {rng} 与 {seg} 相交")
    else:
        print(f"7) 窗口越入被锁段{list(locked_segs)}: 无 -> PASS")
    print()
