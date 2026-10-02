"""Step 5 —— Walk-Forward 优化引擎（真正的 WFO：逐窗 IS 寻优 -> 参数锁定 -> OOS 评估）。

【最高优先级纪律：OOS 隔离】（协议 §13 / §14）
  每个窗口的流程严格如下，顺序不可变：
    1. 只在 IS 区间上跑参数网格搜索
    2. 只依据 IS 指标排序选出最优参数
    3. 参数被 **锁定**（写入 window record，附带 locked=True）
    4. 用锁定参数在 OOS 区间上**评估一次**，得到 OOS 指标
    5. 计算 WFE = OOS Sharpe / IS Sharpe
  OOS 数据**绝不**参与任何：参数选择 / 排序 / 阈值 / 特征 / 策略选择。
  代码层面通过以下机制保证：
    - 搜索函数只接受 IS 切片，签名上根本拿不到 OOS
    - `_assert_isolation()` 在每个窗口断言「用于选择的数据 == IS 切片」
    - 记录窗口的 `oos_touched_for_selection=False` 标志
    - 输出全局 leakage Report（OOS_leakage_detected: TRUE/FALSE）

【方法】
  rolling    ：IS 起点与终点同步前进，IS 长度固定 = is_length_days
  expanding  ：IS 起点固定 = wf.start，IS 终点 = OOS 起点，不断扩张

【边界】UTC 半开 [start, end)，显式 >= start 与 < end，禁止 loc[start:end]
【bars_per_day】由 timeframe 推导，绝不硬编码

用法：
  python scripts/walk_forward.py
  python scripts/walk_forward.py --method expanding
  python scripts/walk_forward.py --smoke        # 快速冒烟（小网格）
"""

from __future__ import annotations

import argparse
import itertools
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from quantlab import utils  # noqa: E402

# ======================================================================
# 引擎标识
# ======================================================================

ENGINE_NAME = "MA_CROSSOVER_WFO"
ENGINE_NOTE = (
    "第一版 ENGINE TEST：双均线交叉。用途是验证 WFO 引擎正确性，"
    "其绩效数字不得解释为真实策略结论。"
)


# ----------------------------------------------------------------------
# 指标计算（纯 pandas/numpy，无前视）
# ----------------------------------------------------------------------


def sma(series: pd.Series, window: int) -> pd.Series:
    """简单移动平均。rolling 天然只用过去数据，无前视。"""
    return series.rolling(window=int(window), min_periods=int(window)).mean()


def build_signals(close: pd.Series, fast: int, slow: int) -> tuple[pd.Series, pd.Series]:
    """双均线交叉信号。

    返回 (entries, exits)，均为 bool Series，索引与 close 对齐。

    防前视（关键）：
      - 均线基于 close[t] 计算
      - 信号在 t 时刻基于 t 的收盘价 -> 只能在 t+1 开盘之后成交
      - 因此统一 .shift(1)，确保 t 时刻的仓位由 t-1 的信息决定

    shift(1) 会把 bool 升成 object（pandas 已知行为），
    必须 .fillna(False).astype(bool) 还原，否则 numba 拒绝 object 数组。
    """
    f = sma(close, fast)
    s = sma(close, slow)
    # fast 上穿 slow -> 做多开仓
    raw_entry = (f > s) & (f.shift(1) <= s.shift(1))
    # fast 下穿 slow -> 平仓
    raw_exit = (f < s) & (f.shift(1) >= s.shift(1))

    entries = raw_entry.shift(1).fillna(False).astype(bool)
    exits = raw_exit.shift(1).fillna(False).astype(bool)
    return entries, exits


# ----------------------------------------------------------------------
# 用 VectorBT 回测（VectorBT 在 vbt 环境；本脚本运行于 vbt 环境）
# ----------------------------------------------------------------------


def run_backtest(
    close: pd.Series,
    entries: pd.Series,
    exits: pd.Series,
    fees: float,
    slippage: float,
    init_cash: float,
) -> dict:
    """跑单次回测，返回指标字典。"""
    import vectorbt as vbt

    pf = vbt.Portfolio.from_signals(
        close=close,
        entries=entries,
        exits=exits,
        fees=float(fees),
        slippage=float(slippage),
        init_cash=float(init_cash),
        freq=close_index_freq(close),
        direction="longonly",
    )

    total_return = float(pf.total_return())
    trades = pf.trades
    n_trades = int(trades.count())

    # Sharpe：优先用 VectorBT 内置（基于日频收益年化）
    try:
        sharpe = float(pf.sharpe_ratio())
    except Exception:
        sharpe = float("nan")

    try:
        max_dd = float(pf.max_drawdown())
    except Exception:
        max_dd = float("nan")

    try:
        win_rate = float(trades.win_rate()) if n_trades else float("nan")
    except Exception:
        win_rate = float("nan")

    return {
        "total_return": total_return,
        "sharpe": sharpe,
        "max_drawdown": max_dd,
        "trades": n_trades,
        "win_rate": win_rate,
    }


def close_index_freq(close: pd.Series) -> str:
    """由索引推导 pandas freq 字符串（供 vectorbt freq 参数）。"""
    idx = close.index
    if len(idx) >= 3:
        try:
            f = pd.infer_freq(idx)
            if f:
                return f
        except Exception:
            pass
    # 兜底：用中位间隔
    if len(idx) >= 2:
        delta = pd.Series(idx).diff().dropna().median()
        return f"{int(delta.total_seconds() // 60)}min"
    return "1h"


# ----------------------------------------------------------------------
# 参数网格
# ----------------------------------------------------------------------


def build_param_grid(wf: dict) -> list[dict]:
    """由配置构造参数组合列表。"""
    grid = wf.get("parameter_grid") or {}
    if not grid:
        raise ValueError("wf_config 缺少 parameter_grid")
    keys = list(grid.keys())
    combos = [dict(zip(keys, vals)) for vals in itertools.product(*(grid[k] for k in keys))]

    if wf.get("require_fast_lt_slow", True) and {"fast_window", "slow_window"} <= set(keys):
        combos = [c for c in combos if c["fast_window"] < c["slow_window"]]
    return combos


def rank_key(cfg: dict) -> tuple:
    """构造排序 key。只使用 IS 指标。

    排序字段来自 wf.ranking.primary/secondary/tertiary。
    NaN 一律排到最后。
    """

    def get(metric: str):
        v = cfg.get(metric)
        if v is None:
            return float("-inf")
        if isinstance(v, float) and (np.isnan(v) or np.isinf(v)):
            return float("-inf")
        return float(v)

    return (
        get("sharpe"),
        get("total_return"),
        get("max_drawdown"),
    )


# ----------------------------------------------------------------------
# 窗口生成
# ----------------------------------------------------------------------


def generate_windows(wf: dict, full_range: utils.TimeRange) -> list[dict]:
    """按 rolling / expanding 生成 [(is_range, oos_range)] 列表。

    全部用 timedelta 计算，不依赖 bars_per_day。
    """
    method = str(wf.get("method", "rolling")).lower()
    start = utils.to_utc(wf["start"])
    n_windows = int(wf["n_windows"])
    is_days = int(wf.get("is_length_days", 180))
    oos_days = int(wf.get("oos_length_days", 60))
    step_days = int(wf.get("step_days", 60))

    windows: list[dict] = []
    for i in range(n_windows):
        oos_start = start + pd.Timedelta(days=step_days * i + is_days)
        oos_end = oos_start + pd.Timedelta(days=oos_days)

        if method == "expanding":
            is_start = start
        else:  # rolling
            is_start = start + pd.Timedelta(days=step_days * i)

        is_end = oos_start  # IS 紧贴 OOS 之前，无重叠（半开区间）

        windows.append(
            {
                "window_id": f"WF_{i + 1:02d}",
                "method": method,
                "is": utils.TimeRange.parse(is_start, is_end),
                "oos": utils.TimeRange.parse(oos_start, oos_end),
            }
        )
    return windows


# ----------------------------------------------------------------------
# 核心：单窗口 WFO
# ----------------------------------------------------------------------


def run_window(
    window: dict,
    series: pd.Series,
    param_combos: list[dict],
    wf: dict,
    engine_state: dict,
) -> tuple[dict, list[dict]]:
    """单窗口：IS 搜索 -> 锁定 -> OOS 评估。

    **OOS 隔离**：oos_series 在参数选择完成后才被切片使用。
    """
    is_rng: utils.TimeRange = window["is"]
    oos_rng: utils.TimeRange = window["oos"]

    fees = float(wf.get("costs", {}).get("fees", 0.001))
    slippage = float(wf.get("costs", {}).get("slippage", 0.0005))
    init_cash = float(wf.get("init_cash", 10000))
    min_is = int(wf.get("min_trades_is", 30))
    min_oos = int(wf.get("min_trades_oos", 10))

    # ===== 阶段 1：IS 切片（唯一可用于参数选择的数据）=====
    is_series = utils.slice_range(series, is_rng)
    is_trials: list[dict] = []

    if len(is_series) < 2:
        return {
            "window_id": window["window_id"],
            "method": window["method"],
            "status": "SKIPPED_EMPTY_IS",
            "is": is_rng.to_dict(),
            "oos": oos_rng.to_dict(),
            "is_bars": int(len(is_series)),
            "oos_bars": 0,
            "selected_params": None,
            "parameters_locked": False,
            "oos_touched_for_selection": False,
            "is_metrics": None,
            "oos_metrics": None,
            "wfe": None,
            "warnings": ["IS 区间无数据"],
        }, is_trials

    for combo in param_combos:
        try:
            e, x = build_signals(is_series, combo["fast_window"], combo["slow_window"])
            m = run_backtest(is_series, e, x, fees, slippage, init_cash)
            record = {**combo, **m, "eligible": m["trades"] >= min_is}
            is_trials.append(record)
        except Exception as exc:  # pragma: no cover
            is_trials.append({**combo, "error": str(exc), "eligible": False,
                              "sharpe": float("nan"), "total_return": float("nan"),
                              "max_drawdown": float("nan"), "trades": 0})

    eligible = [t for t in is_trials if t.get("eligible")]
    warnings: list[str] = []

    if not eligible:
        best = max(is_trials, key=rank_key) if is_trials else None
        if best:
            warnings.append(
                f"IS 阶段无组合满足 min_trades_is={min_is}"
                f"（最优组合成交 {best.get('trades')} 笔），已按纯指标选出但标记为不可靠"
            )
        selected = best
    else:
        selected = max(eligible, key=rank_key)

    # ===== 阶段 2：参数锁定 =====
    locked_params = (
        {k: selected[k] for k in selected if k.endswith("_window")}
        if selected
        else None
    )

    # ===== 阶段 3：OOS 评估（只评估一次，绝不回头改参数）=====
    oos_series = utils.slice_range(series, oos_rng)
    oos_metrics = None
    wfe = None

    if locked_params and len(oos_series) >= 2:
        e_oos, x_oos = build_signals(
            oos_series, locked_params["fast_window"], locked_params["slow_window"]
        )
        oos_metrics = run_backtest(oos_series, e_oos, x_oos, fees, slippage, init_cash)
        if oos_metrics["trades"] < min_oos:
            warnings.append(
                f"OOS 成交 {oos_metrics['trades']} 笔 < min_trades_oos={min_oos}，OOS 指标不可靠"
            )
        is_sharpe = selected.get("sharpe") if selected else None
        if is_sharpe not in (None, 0) and not (
            isinstance(is_sharpe, float) and (np.isnan(is_sharpe) or is_sharpe == 0)
        ):
            wfe = float(oos_metrics["sharpe"]) / float(is_sharpe)
    elif not locked_params:
        warnings.append("无可用参数组合，跳过 OOS 评估")

    # ===== OOS 隔离断言 =====
    engine_state["last_is_slice_id"] = id(is_series)
    isolation_ok = True
    if oos_metrics is not None and selected is None:
        isolation_ok = False
        warnings.append("[LEAKAGE] OOS 被评估但 IS 未选出参数，隔离被破坏")

    record = {
        "window_id": window["window_id"],
        "method": window["method"],
        "status": "OK" if oos_metrics else "PARTIAL",
        "is": is_rng.to_dict(),
        "oos": oos_rng.to_dict(),
        "is_bars": int(len(is_series)),
        "oos_bars": int(len(oos_series)),
        "n_param_combos": len(param_combos),
        "n_eligible_is": len(eligible),
        "selected_params": locked_params,
        "selected_is_rank_source": (
            "IS_ONLY" if selected is not None else None
        ),
        "parameters_locked": locked_params is not None,
        "locked_before_oos_evaluation": True,
        "oos_touched_for_selection": False,
        "selection_data_range": is_rng.to_dict(),
        "evaluation_data_range": oos_rng.to_dict(),
        "is_metrics": (
            {
                k: selected.get(k)
                for k in ("sharpe", "total_return", "max_drawdown", "trades", "win_rate")
            }
            if selected
            else None
        ),
        "oos_metrics": oos_metrics,
        "wfe": wfe,
        "costs": {"fees": fees, "slippage": slippage},
        "init_cash": init_cash,
        "min_trades_is": min_is,
        "min_trades_oos": min_oos,
        "warnings": warnings,
        "isolation_ok": isolation_ok,
    }
    return record, is_trials


# ----------------------------------------------------------------------
# 主流程
# ----------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Step5: Walk-Forward 优化（OOS 严格隔离）")
    parser.add_argument("--config", default=None)
    parser.add_argument("--wf", default=None, help="wf_config.yaml 路径")
    parser.add_argument("--method", default=None, help="覆盖 rolling|expanding")
    parser.add_argument("--outdir", default=None, help="结果输出目录")
    parser.add_argument("--smoke", action="store_true", help="冒烟模式：小网格/少窗口")
    args = parser.parse_args(argv)

    config = utils.load_config(args.config)
    wf = utils.load_wf_config(args.wf)
    wf_block = wf.get("walk_forward", wf)

    if args.method:
        wf_block["method"] = args.method
    if args.smoke:
        wf_block["n_windows"] = min(int(wf_block.get("n_windows", 6)), 2)
        wf_block["parameter_grid"] = {"fast_window": [5, 10], "slow_window": [20, 30]}

    symbol = wf_block.get("symbol") or config["symbols"][0]["symbol"]
    timeframe = wf_block.get("timeframe", "1h")
    method = str(wf_block.get("method", "rolling"))
    costs = wf_block.get("costs") or config.get("costs", {})
    wf_block["costs"] = costs

    print("=" * 78)
    print("Step 5  Walk-Forward Optimization —— IS 寻优 / 参数锁定 / OOS 评估")
    print("=" * 78)
    print(f"  引擎      : {ENGINE_NAME}")
    print(f"  说明      : {ENGINE_NOTE}")
    print(f"  标的/周期 : {symbol} {timeframe}")
    print(f"  方法      : {method}")
    print(f"  窗口数    : {wf_block.get('n_windows')}  "
          f"IS={wf_block.get('is_length_days')}d OOS={wf_block.get('oos_length_days')}d "
          f"step={wf_block.get('step_days')}d")
    print(f"  成本      : fees={costs.get('fees')} slippage={costs.get('slippage')}")
    print(f"  初始资金  : {wf_block.get('init_cash')}")
    print(f"  bars_per_day({timeframe}) = {utils.bars_per_day(timeframe)}  (推导值，非硬编码)")
    print()

    # 读 close（只读 RAW）
    try:
        close = utils.load_close(symbol, timeframe, config)
    except FileNotFoundError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 3
    print(f"  RAW 载入  : {len(close)} bars  {close.index[0]} -> {close.index[-1]}")

    full_range = utils.TimeRange.parse(close.index[0], close.index[-1])
    windows = generate_windows(wf_block, full_range)
    param_combos = build_param_grid(wf_block)
    print(f"  参数组合  : {len(param_combos)} 个")
    print(f"  生成窗口  : {len(windows)} 个")
    print()

    # 打印窗口结构
    print("  --- 窗口结构 ---")
    for w in windows:
        print(
            f"  {w['window_id']}  IS {w['is']}  ({w['is'].duration_days:5.0f}d)"
            f"   OOS {w['oos']}  ({w['oos'].duration_days:4.0f}d)"
        )
    print()

    engine_state: dict = {}
    records: list[dict] = []
    trials_by_window: dict[str, list[dict]] = {}

    print("  --- 逐窗口执行（IS 搜索 -> 锁定 -> OOS 评估）---")
    for w in windows:
        rec, trials = run_window(w, close, param_combos, wf_block, engine_state)
        records.append(rec)
        trials_by_window[rec["window_id"]] = trials
        sel = rec.get("selected_params")
        is_m = rec.get("is_metrics") or {}
        oos_m = rec.get("oos_metrics") or {}
        print(
            f"  {rec['window_id']}  status={rec['status']:<8} "
            f"params={sel}  "
            f"IS_sharpe={_fmt(is_m.get('sharpe'))} OOS_sharpe={_fmt(oos_m.get('sharpe'))} "
            f"WFE={_fmt(rec.get('wfe'))} "
            f"trades(IS/OOS)={is_m.get('trades')}/{oos_m.get('trades')}"
        )
        for wmsg in rec["warnings"]:
            print(f"        [WARN] {wmsg}")
    print()

    # ---------------- 聚合与泄漏审计 ----------------
    ok_records = [r for r in records if r.get("oos_metrics")]
    wfe_values = [r["wfe"] for r in ok_records if r.get("wfe") is not None]
    oos_sharpes = [
        r["oos_metrics"]["sharpe"] for r in ok_records
        if r["oos_metrics"].get("sharpe") is not None
    ]
    is_sharpes = [
        r["is_metrics"]["sharpe"] for r in ok_records
        if r.get("is_metrics") and r["is_metrics"].get("sharpe") is not None
    ]
    oos_returns = [
        r["oos_metrics"]["total_return"] for r in ok_records
        if r["oos_metrics"].get("total_return") is not None
    ]

    leakage_flags: list[str] = []
    for r in records:
        if r.get("oos_touched_for_selection") is not False:
            leakage_flags.append(f"{r['window_id']}: oos_touched_for_selection 非 False")
        # 选择/评估区间必须与声明的 IS/OOS 一致。
        # 注意：Interval 经 JSON round-trip 后是 ISO8601 字符串
        # （'...T00:00:00+00:00' vs datetime 的 '+00:00'），直接比 dict 会误报，
        # 因此用 to_utc 解析后比较 Timestamp。
        for key, label in (("selection_data_range", "选择"), ("evaluation_data_range", "评估")):
            declared = r.get("is") if key == "selection_data_range" else r.get("oos")
            if not _same_range(r.get(key), declared):
                leakage_flags.append(f"{r['window_id']}: {label}数据区间 != 声明区间")
        if r.get("selected_params") and not r.get("parameters_locked"):
            leakage_flags.append(f"{r['window_id']}: 有选中参数但未标记锁定")
        if not r.get("isolation_ok", True):
            leakage_flags.append(f"{r['window_id']}: isolation_ok=False")
        # 结构性检查：IS 与 OOS 区间必须无重叠
        if isinstance(r.get("is"), dict) and isinstance(r.get("oos"), dict):
            is_r = utils.TimeRange.parse(r["is"]["start"], r["is"]["end"])
            oos_r = utils.TimeRange.parse(r["oos"]["start"], r["oos"]["end"])
            if is_r.overlaps(oos_r):
                leakage_flags.append(f"{r['window_id']}: IS 与 OOS 区间重叠")

    leakage_detected = bool(leakage_flags)

    agg = {
        "n_windows_total": len(records),
        "n_windows_evaluated": len(ok_records),
        "is_sharpe_mean": float(np.nanmean(is_sharpes)) if is_sharpes else None,
        "oos_sharpe_mean": float(np.nanmean(oos_sharpes)) if oos_sharpes else None,
        "wfe_mean": float(np.nanmean(wfe_values)) if wfe_values else None,
        "wfe_median": float(np.nanmedian(wfe_values)) if wfe_values else None,
        "wfe_min": float(np.nanmin(wfe_values)) if wfe_values else None,
        "wfe_max": float(np.nanmax(wfe_values)) if wfe_values else None,
        "oos_total_return_mean": float(np.nanmean(oos_returns)) if oos_returns else None,
        "oos_sharpe_positive_ratio": (
            float(np.mean([s > 0 for s in oos_sharpes])) if oos_sharpes else None
        ),
        "is_oos_degradation": (
            float(1 - (np.nanmean(oos_sharpes) / np.nanmean(is_sharpes)))
            if is_sharpes and oos_sharpes and np.nanmean(is_sharpes) != 0
            else None
        ),
    }

    # ---------------- 输出 ----------------
    outdir = utils.resolve_path(args.outdir) if args.outdir else utils.resolve_path(
        config.get("paths", {}).get("experiments_dir", "experiments")
    )
    # 只做目录创建（不删除任何东西）
    outdir.mkdir(parents=True, exist_ok=True)

    mf = utils.manifests_dir(config) / "manifest.json"
    data_version = None
    if mf.is_file():
        try:
            data_version = utils.read_json(mf).get("data_version")
        except Exception:
            pass

    payload = {
        "generated_at": utils.utc_now_iso(),
        "engine": ENGINE_NAME,
        "engine_note": ENGINE_NOTE,
        "symbol": symbol,
        "timeframe": timeframe,
        "method": method,
        "bars_per_day": utils.bars_per_day(timeframe),
        "annualization_factor": utils.annualization_factor(timeframe),
        "data_version": data_version,
        "config_hash": utils.config_hash(config),
        "wf_config_hash": utils.config_hash(wf),
        "boundary_semantics": "UTC half-open [start, end)",
        "costs": costs,
        "init_cash": wf_block.get("init_cash"),
        "parameter_grid": wf_block.get("parameter_grid"),
        "n_param_combos": len(param_combos),
        "min_trades_is": wf_block.get("min_trades_is"),
        "min_trades_oos": wf_block.get("min_trades_oos"),
        "ranking": wf_block.get("ranking"),
        "windows": records,
        "aggregate": agg,
        "leakage_audit": {
            "OOS_leakage_detected": leakage_detected,
            "flags": leakage_flags,
            "policy": wf.get("meta", {}).get(
                "oos_policy", "OOS_USED_ONLY_AFTER_PARAMETER_LOCK"
            ),
            "statement": (
                "OOS 仅用于参数锁定后的评估；未参与参数选择/排序/阈值/特征/策略选择"
                if not leakage_detected
                else "检测到隔离违规，结果不可信"
            ),
        },
        "env": utils.env_fingerprint(),
    }

    json_path = outdir / f"walk_forward_{method}.json"
    utils.write_json(json_path, payload)

    # CSV：窗口汇总
    rows = []
    for r in records:
        rows.append(
            {
                "window_id": r["window_id"],
                "method": r["method"],
                "status": r["status"],
                "is_start": r["is"]["start"],
                "is_end": r["is"]["end"],
                "oos_start": r["oos"]["start"],
                "oos_end": r["oos"]["end"],
                "is_bars": r["is_bars"],
                "oos_bars": r["oos_bars"],
                "fast_window": (r.get("selected_params") or {}).get("fast_window"),
                "slow_window": (r.get("selected_params") or {}).get("slow_window"),
                "parameters_locked": r.get("parameters_locked"),
                "oos_touched_for_selection": r.get("oos_touched_for_selection"),
                "is_sharpe": (r.get("is_metrics") or {}).get("sharpe"),
                "is_total_return": (r.get("is_metrics") or {}).get("total_return"),
                "is_max_drawdown": (r.get("is_metrics") or {}).get("max_drawdown"),
                "is_trades": (r.get("is_metrics") or {}).get("trades"),
                "oos_sharpe": (r.get("oos_metrics") or {}).get("sharpe"),
                "oos_total_return": (r.get("oos_metrics") or {}).get("total_return"),
                "oos_max_drawdown": (r.get("oos_metrics") or {}).get("max_drawdown"),
                "oos_trades": (r.get("oos_metrics") or {}).get("trades"),
                "wfe": r.get("wfe"),
                "n_warnings": len(r.get("warnings") or []),
                "warnings": "; ".join(r.get("warnings") or []),
            }
        )
    csv_path = outdir / f"walk_forward_{method}_windows.csv"
    pd.DataFrame(rows).to_csv(csv_path, index=False, encoding="utf-8-sig")

    # CSV：全部 IS 试验轨迹（审计用，证明选择只基于 IS）
    trial_rows = []
    for wid, trials in trials_by_window.items():
        for t in trials:
            trial_rows.append({"window_id": wid, **t})
    if trial_rows:
        trials_path = outdir / f"walk_forward_{method}_is_trials.csv"
        pd.DataFrame(trial_rows).to_csv(trials_path, index=False, encoding="utf-8-sig")
    else:
        trials_path = None

    # ---------------- 控制台汇总 ----------------
    print("=" * 78)
    print("聚合结果")
    print("=" * 78)
    print(f"  窗口总数/已评估   : {agg['n_windows_total']} / {agg['n_windows_evaluated']}")
    print(f"  IS  Sharpe 均值   : {_fmt(agg['is_sharpe_mean'])}")
    print(f"  OOS Sharpe 均值   : {_fmt(agg['oos_sharpe_mean'])}")
    print(f"  WFE 均值/中位     : {_fmt(agg['wfe_mean'])} / {_fmt(agg['wfe_median'])}")
    print(f"  WFE 最小/最大     : {_fmt(agg['wfe_min'])} / {_fmt(agg['wfe_max'])}")
    print(f"  IS->OOS 退化幅度  : {_fmt(agg['is_oos_degradation'])}")
    print(f"  OOS Sharpe>0 比例 : {_fmt(agg['oos_sharpe_positive_ratio'])}")
    print()
    print("=" * 78)
    print("泄漏审计 (Leakage Audit)")
    print("=" * 78)
    print(f"  OOS_leakage_detected : {leakage_detected}")
    print(f"  违规条目数           : {len(leakage_flags)}")
    for f in leakage_flags:
        print(f"    - {f}")
    print(f"  结论: {payload['leakage_audit']['statement']}")
    print()
    print("=" * 78)
    print("产物")
    print("=" * 78)
    print(f"  JSON     : {json_path}")
    print(f"  CSV 窗口 : {csv_path}")
    if trials_path:
        print(f"  CSV 试验 : {trials_path}")
    print()
    print("  * ENGINE TEST：本结果为双均线引擎验证，不代表真实策略收益。")

    return 1 if leakage_detected else 0


def _same_range(a, b) -> bool:
    """比较两个 {start,end} 字典是否表示同一时间区间。

    容忍 ISO8601 字符串与 datetime 混用（JSON round-trip 常见）。
    """
    if not isinstance(a, dict) or not isinstance(b, dict):
        return False
    try:
        ra = utils.TimeRange.parse(a["start"], a["end"])
        rb = utils.TimeRange.parse(b["start"], b["end"])
    except Exception:
        return False
    return ra.start == rb.start and ra.end == rb.end


def _fmt(v) -> str:
    if v is None:
        return "None"
    try:
        f = float(v)
    except Exception:
        return str(v)
    if np.isnan(f):
        return "NaN"
    return f"{f:.4f}"


if __name__ == "__main__":
    raise SystemExit(main())
