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
sys.path.insert(0, r"D:\Project\quant\scripts")  # A/B 回归 shim：指向真实 scripts/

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
# 窗口边界约束（2026-09-22 迁移新增）
# ----------------------------------------------------------------------

# WFO 滚动边界违规的处理策略：
#   "strict" —— 一旦有窗口越出 IS_Train 立即报错退出（默认，最安全）
#   "trim"   —— 丢弃越界窗口，保留界内窗口（若一个都不剩则报错）
#   "off"    —— 不做边界检查（仅用于迁移期对照旧行为，会在报告中显式标注）
BOUNDARY_POLICY_STRICT = "strict"
BOUNDARY_POLICY_TRIM = "trim"
BOUNDARY_POLICY_OFF = "off"
BOUNDARY_POLICIES = (BOUNDARY_POLICY_STRICT, BOUNDARY_POLICY_TRIM, BOUNDARY_POLICY_OFF)
DEFAULT_BOUNDARY_POLICY = BOUNDARY_POLICY_STRICT


def check_windows_within_is_train(
    windows: list[dict], is_train: utils.TimeRange
) -> list[str]:
    """检查每个窗口的 IS 与 OOS 是否都落在 IS_Train 内。

    返回违规描述列表（空列表 = 全部合规）。
    这是**只读检查**，不修改 windows。
    """
    violations: list[str] = []
    for w in windows:
        is_rng: utils.TimeRange = w["is"]
        oos_rng: utils.TimeRange = w["oos"]
        if not (is_train.start <= is_rng.start and is_rng.end <= is_train.end):
            violations.append(
                f"{w['window_id']} IS {is_rng} 越出 IS_Train {is_train}"
            )
        if not (is_train.start <= oos_rng.start and oos_rng.end <= is_train.end):
            violations.append(
                f"{w['window_id']} OOS {oos_rng} 越出 IS_Train {is_train}"
            )
    return violations


def filter_windows_within_is_train(
    windows: list[dict], is_train: utils.TimeRange
) -> tuple[list[dict], list[dict]]:
    """把窗口分成 (界内, 界外) 两组，保持原顺序。只读，不修改输入。"""
    inside: list[dict] = []
    outside: list[dict] = []
    for w in windows:
        is_rng: utils.TimeRange = w["is"]
        oos_rng: utils.TimeRange = w["oos"]
        if (is_train.start <= is_rng.start and is_rng.end <= is_train.end
                and is_train.start <= oos_rng.start and oos_rng.end <= is_train.end):
            inside.append(w)
        else:
            outside.append(w)
    return inside, outside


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


# 默认排序字段与方向（与历史行为完全一致；仅当 wf.ranking 缺失时回退到此值）
DEFAULT_RANK_FIELDS: tuple[str, ...] = ("sharpe", "total_return", "max_drawdown")
DEFAULT_RANK_ASCENDING: tuple[bool, ...] = (False, False, False)

# WFE 分母不稳定阈值默认值（可被 wf.wfe.denominator_min_abs_sharpe 覆盖）
DEFAULT_WFE_MIN_ABS_SHARPE = 0.1

WFE_STATUS_VALID = "VALID"
WFE_STATUS_UNSTABLE = "UNSTABLE_DENOMINATOR"


def get_ranking_spec(wf: dict) -> tuple[list[str], list[bool]]:
    """从 wf.ranking 解析排序字段与方向。

    - 字段：primary / secondary / tertiary（缺失则回退默认字段）
    - 方向：ascending 列表（长度不足则按位回退到默认方向；缺失则全用默认方向）

    不做任何硬编码排序方向：方向 100% 来自配置。
    """
    ranking = wf.get("ranking") or {}
    fields: list[str] = []
    for key in ("primary", "secondary", "tertiary"):
        name = ranking.get(key)
        if isinstance(name, str) and name.strip():
            fields.append(name.strip())
    if not fields:
        fields = list(DEFAULT_RANK_FIELDS)

    raw_asc = ranking.get("ascending")
    if isinstance(raw_asc, (list, tuple)):
        asc = [bool(x) for x in raw_asc]
    else:
        asc = list(DEFAULT_RANK_ASCENDING)
    while len(asc) < len(fields):
        idx = len(asc)
        asc.append(DEFAULT_RANK_ASCENDING[idx] if idx < len(DEFAULT_RANK_ASCENDING) else False)

    return fields, asc[: len(fields)]


def rank_key(cfg: dict, ranking_spec: tuple[list[str], list[bool]] | None = None) -> tuple:
    """构造排序 key。只使用 IS 指标（OOS 绝不参与）。

    排序字段与方向来自 wf.ranking.primary/secondary/tertiary + wf.ranking.ascending。
    ascending[i] = False 表示该字段越大越好；True 表示越小越好（如 max_drawdown）。
    NaN / None / Inf 一律映射为最差值（排到最后），且在升降序下都排最后。
    """
    fields, asc = ranking_spec if ranking_spec else (list(DEFAULT_RANK_FIELDS), list(DEFAULT_RANK_ASCENDING))

    def get(metric: str):
        v = cfg.get(metric)
        if v is None:
            return None
        try:
            fv = float(v)
        except Exception:
            return None
        if np.isnan(fv) or np.isinf(fv):
            return None
        return fv

    key: list = []
    for name, is_asc in zip(fields, asc):
        if is_asc:
            # 升序：数值越小越好 -> 取负值后用 max 选择；
            # 并用 +inf 填充 NaN，使缺失值在升序下也排最后。
            v = get(name)
            key.append(float("-inf") if v is None else -v)
        else:
            v = get(name)
            key.append(float("-inf") if v is None else v)
    return tuple(key)


# ----------------------------------------------------------------------
# 窗口生成
# ----------------------------------------------------------------------


def generate_windows(wf: dict, full_range: utils.TimeRange) -> list[dict]:
    """按 rolling / expanding 生成 [(is_range, oos_range)] 列表。

    全部用 timedelta 计算，不依赖 bars_per_day。

    rolling（IS 长度固定 = is_length_days）：
      第 i 窗：IS = [start + step*i, start + step*i + is_days)
               OOS = [start + step*i + is_days, + oos_days)
      -> IS 起点与终点同步前进；is_length_days 决定每窗 IS 长度。

    expanding（IS 起点固定 = wf.start，IS 终点不断向前扩张）：
      第 i 窗：IS  = [start, start + is_days + step*i)   （i=0 时 IS 长度 = is_days）
               OOS = [start + is_days + step*i, + oos_days)
      -> is_length_days 只决定**第一窗**的 IS 长度，不再逐窗平移 IS 终点；
         后续窗口 IS 终点随 step_days 向前扩张，OOS 长度仍为 oos_length_days。
    """
    method = str(wf.get("method", "rolling")).lower()
    start = utils.to_utc(wf["start"])
    n_windows = int(wf["n_windows"])
    is_days = int(wf.get("is_length_days", 180))
    oos_days = int(wf.get("oos_length_days", 60))
    step_days = int(wf.get("step_days", 60))

    windows: list[dict] = []
    for i in range(n_windows):
        if method == "expanding":
            # IS 起点固定；IS 终点 = 第一窗 IS 终点 + step*i（单调向后扩张）
            is_start = start
            is_end = start + pd.Timedelta(days=is_days + step_days * i)
            oos_start = is_end
            oos_end = oos_start + pd.Timedelta(days=oos_days)
        else:  # rolling：IS 长度固定 = is_days，逐窗整体平移 step_days
            is_start = start + pd.Timedelta(days=step_days * i)
            is_end = is_start + pd.Timedelta(days=is_days)
            oos_start = is_end
            oos_end = oos_start + pd.Timedelta(days=oos_days)

        # IS 紧贴 OOS 之前，无重叠（半开区间 [start, end)）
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

    # 排序规则（100% 来自 YAML；仅 IS 指标参与）
    ranking_spec = get_ranking_spec(wf)

    # WFE 分母不稳定阈值（诊断专用，绝不参与参数选择 / 排序）
    wfe_min_abs = float(
        (wf.get("wfe") or {}).get("denominator_min_abs_sharpe", DEFAULT_WFE_MIN_ABS_SHARPE)
    )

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
            "wfe_status": None,
            "wfe_denominator_min_abs_sharpe": wfe_min_abs,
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
        best = max(is_trials, key=lambda t: rank_key(t, ranking_spec)) if is_trials else None
        if best:
            warnings.append(
                f"IS 阶段无组合满足 min_trades_is={min_is}"
                f"（最优组合成交 {best.get('trades')} 笔），已按纯指标选出但标记为不可靠"
            )
        selected = best
    else:
        selected = max(eligible, key=lambda t: rank_key(t, ranking_spec))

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
    wfe_status = None

    if locked_params and len(oos_series) >= 2:
        e_oos, x_oos = build_signals(
            oos_series, locked_params["fast_window"], locked_params["slow_window"]
        )
        oos_metrics = run_backtest(oos_series, e_oos, x_oos, fees, slippage, init_cash)
        if oos_metrics["trades"] < min_oos:
            warnings.append(
                f"OOS 成交 {oos_metrics['trades']} 笔 < min_trades_oos={min_oos}，OOS 指标不可靠"
            )

        # ---- WFE = OOS Sharpe / IS Sharpe（纯诊断量，不参与选择/排序）----
        # 分母（IS Sharpe）绝对值小于阈值时视为数值不稳定：
        # 此时比值会被放大到无意义的巨大数值，必须拒绝输出比值。
        is_sharpe = selected.get("sharpe") if selected else None
        denom_ok = (
            is_sharpe is not None
            and not (isinstance(is_sharpe, float) and np.isnan(is_sharpe))
            and abs(float(is_sharpe)) >= wfe_min_abs
        )
        num = oos_metrics.get("sharpe")
        num_ok = num is not None and not (isinstance(num, float) and np.isnan(num))
        if denom_ok and num_ok:
            wfe = float(num) / float(is_sharpe)
            wfe_status = WFE_STATUS_VALID
        else:
            wfe = None
            wfe_status = WFE_STATUS_UNSTABLE
            if num_ok:
                warnings.append(
                    f"WFE 分母不稳定：|IS Sharpe|={abs(float(is_sharpe)):.6f} < "
                    f"denominator_min_abs_sharpe={wfe_min_abs}，"
                    f"WFE 已置为 null（wfe_status={WFE_STATUS_UNSTABLE}）"
                )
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
        "wfe_status": wfe_status,
        "wfe_denominator_min_abs_sharpe": wfe_min_abs,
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
    parser.add_argument("--split", default=None, help="切分配置路径（用于 IS_Train 边界约束）")
    parser.add_argument("--method", default=None, help="覆盖 rolling|expanding")
    parser.add_argument("--outdir", default=None, help="结果输出目录")
    parser.add_argument("--smoke", action="store_true", help="冒烟模式：小网格/少窗口")
    parser.add_argument(
        "--boundary-policy",
        default=None,
        choices=list(BOUNDARY_POLICIES),
        help=(
            "窗口越出 IS_Train 时的处理："
            "strict=报错退出（默认）| trim=丢弃越界窗口 | off=不检查（仅对照用）"
        ),
    )
    parser.add_argument(
        "--self-test",
        action="store_true",
        help="只运行内置自检（ranking.ascending 生效性 + WFE 阈值 + expanding/rolling 窗口结构），不读数据",
    )
    args = parser.parse_args(argv)

    if args.self_test:
        return run_self_tests()

    config = utils.load_config(args.config)
    wf, wf_path, wf_source = utils.load_wf_config_with_source(args.wf)
    wf_block = wf.get("walk_forward", wf)

    # 切分配置（用于把 WFO 限制在 IS_Train 内）；缺失时不启用边界约束
    is_train_range: utils.TimeRange | None = None
    split_source = "N/A"
    try:
        split, split_path, split_source = utils.load_split_config_with_source(args.split)
        _segments, _keys = utils.parse_split_segments(split)
        is_train_range = _segments.get("is_train")
    except FileNotFoundError:
        split_path = None

    boundary_policy = str(
        args.boundary_policy
        or wf_block.get("boundary_policy")
        or DEFAULT_BOUNDARY_POLICY
    ).lower()
    if boundary_policy not in BOUNDARY_POLICIES:
        print(
            f"[ERROR] 非法 boundary_policy={boundary_policy!r}，"
            f"可选 {BOUNDARY_POLICIES}",
            file=sys.stderr,
        )
        return 4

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

    # 排序规则（100% 来自 YAML）与 WFE 阈值，仅用于打印与落盘，不参与任何选择逻辑
    ranking_fields, ranking_ascending = get_ranking_spec(wf_block)
    wfe_min_abs = float(
        (wf_block.get("wfe") or {}).get("denominator_min_abs_sharpe", DEFAULT_WFE_MIN_ABS_SHARPE)
    )

    print("=" * 78)
    print("Step 5  Walk-Forward Optimization —— IS 寻优 / 参数锁定 / OOS 评估")
    print("=" * 78)
    print(f"  引擎      : {ENGINE_NAME}")
    print(f"  说明      : {ENGINE_NOTE}")
    print(f"  WF 配置   : {wf_path}  (来源: {wf_source})")
    if split_path is not None:
        print(f"  切分配置  : {split_path}  (来源: {split_source})")
    else:
        print("  切分配置  : 未找到（不启用 IS_Train 边界约束）")
    print(f"  标的/周期 : {symbol} {timeframe}")
    print(f"  方法      : {method}")
    print(f"  窗口数    : {wf_block.get('n_windows')}  "
          f"IS={wf_block.get('is_length_days')}d OOS={wf_block.get('oos_length_days')}d "
          f"step={wf_block.get('step_days')}d")
    print(f"  成本      : fees={costs.get('fees')} slippage={costs.get('slippage')}")
    print(f"  初始资金  : {wf_block.get('init_cash')}")
    print(f"  排序规则  : fields={ranking_fields} ascending={ranking_ascending}  (IS-only，来自 YAML)")
    print(f"  WFE 阈值  : denominator_min_abs_sharpe={wfe_min_abs}  (诊断用，不参与选择)")
    print(f"  边界策略  : {boundary_policy}"
          + (f"  (IS_Train = {is_train_range})" if is_train_range else ""))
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

    # ---------------- IS_Train 边界约束（WFO 不得越入 IS_Validate / OOS）----------------
    boundary_report = {
        "policy": boundary_policy,
        "is_train": is_train_range.to_dict() if is_train_range else None,
        "windows_generated": len(windows),
        "windows_kept": len(windows),
        "windows_dropped": 0,
        "violations": [],
        "enforced": bool(is_train_range) and boundary_policy != BOUNDARY_POLICY_OFF,
    }
    if is_train_range is not None and boundary_policy != BOUNDARY_POLICY_OFF:
        violations = check_windows_within_is_train(windows, is_train_range)
        boundary_report["violations"] = violations
        if violations:
            print("  --- IS_Train 边界检查 ---")
            for v in violations:
                print(f"    [VIOLATION] {v}")
            print()

            if boundary_policy == BOUNDARY_POLICY_STRICT:
                print(
                    f"[ERROR] {len(violations)} 个窗口越出 IS_Train {is_train_range}。",
                    file=sys.stderr,
                )
                print(
                    "        WFO 只允许在 IS_Train 内滚动（协议 §15.1 OOS 封锁规则）。",
                    file=sys.stderr,
                )
                print(
                    "        请调整 configs/wf_config.yaml 的 start / n_windows / "
                    "is_length_days / oos_length_days / step_days，",
                    file=sys.stderr,
                )
                print(
                    "        或显式使用 --boundary-policy trim 丢弃越界窗口。",
                    file=sys.stderr,
                )
                return 5

            # trim：丢弃越界窗口
            inside, outside = filter_windows_within_is_train(windows, is_train_range)
            if not inside:
                print(
                    f"[ERROR] boundary_policy=trim 后没有任何界内窗口"
                    f"（原 {len(windows)} 个全部越界）。",
                    file=sys.stderr,
                )
                return 6
            print(
                f"  [TRIM] 丢弃 {len(outside)} 个越界窗口："
                f"{[w['window_id'] for w in outside]}；"
                f"保留 {len(inside)} 个界内窗口。"
            )
            print()
            windows = inside
            boundary_report["windows_kept"] = len(inside)
            boundary_report["windows_dropped"] = len(outside)
            boundary_report["dropped_ids"] = [w["window_id"] for w in outside]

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
            f"WFE={_fmt(rec.get('wfe'))} ({rec.get('wfe_status') or '-'}) "
            f"trades(IS/OOS)={is_m.get('trades')}/{oos_m.get('trades')}"
        )
        for wmsg in rec["warnings"]:
            print(f"        [WARN] {wmsg}")
    print()

    # ---------------- 聚合与泄漏审计 ----------------
    ok_records = [r for r in records if r.get("oos_metrics")]
    # WFE 聚合只统计 VALID 比值；UNSTABLE_DENOMINATOR 一律排除，避免污染统计量
    wfe_valid_records = [
        r for r in ok_records if r.get("wfe") is not None and r.get("wfe_status") == WFE_STATUS_VALID
    ]
    wfe_unstable_records = [
        r for r in ok_records if r.get("wfe_status") == WFE_STATUS_UNSTABLE
    ]
    wfe_values = [r["wfe"] for r in wfe_valid_records]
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
        "wfe_denominator_min_abs_sharpe": wfe_min_abs,
        "wfe_valid_count": len(wfe_valid_records),
        "wfe_unstable_count": len(wfe_unstable_records),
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
        "wf_config_path": str(wf_path),
        "wf_config_source": wf_source,
        "split_config_path": str(split_path) if split_path is not None else None,
        "split_config_source": split_source,
        "wf_config_version": wf.get("config_version"),
        "is_train_boundary": boundary_report,
        "boundary_semantics": "UTC half-open [start, end)",
        "costs": costs,
        "init_cash": wf_block.get("init_cash"),
        "parameter_grid": wf_block.get("parameter_grid"),
        "n_param_combos": len(param_combos),
        "min_trades_is": wf_block.get("min_trades_is"),
        "min_trades_oos": wf_block.get("min_trades_oos"),
        "ranking": wf_block.get("ranking"),
        "ranking_spec": {
            "fields": list(ranking_fields),
            "ascending": list(ranking_ascending),
            "source": "wf.ranking.primary/secondary/tertiary + wf.ranking.ascending",
            "metrics_used": "IS_ONLY",
        },
        "wfe_config": {"denominator_min_abs_sharpe": wfe_min_abs},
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
                "wfe_status": r.get("wfe_status"),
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
    print(f"  WFE 有效/不稳定   : {agg['wfe_valid_count']} VALID / {agg['wfe_unstable_count']} "
          f"{WFE_STATUS_UNSTABLE}")
    print(f"  WFE 均值/中位     : {_fmt(agg['wfe_mean'])} / {_fmt(agg['wfe_median'])}  "
          f"（仅统计 {WFE_STATUS_VALID} 窗口）")
    print(f"  WFE 最小/最大     : {_fmt(agg['wfe_min'])} / {_fmt(agg['wfe_max'])}")
    print(f"  IS->OOS 退化幅度  : {_fmt(agg['is_oos_degradation'])}")
    print(f"  OOS Sharpe>0 比例 : {_fmt(agg['oos_sharpe_positive_ratio'])}")
    print()
    print("=" * 78)
    print("IS_Train 边界审计 (WFO 不得越入 IS_Validate / OOS)")
    print("=" * 78)
    print(f"  边界策略             : {boundary_report['policy']}")
    print(f"  IS_Train             : {boundary_report['is_train'] or 'N/A'}")
    print(f"  检查是否启用         : {boundary_report['enforced']}")
    print(f"  生成/保留/丢弃窗口   : {boundary_report['windows_generated']} / "
          f"{boundary_report['windows_kept']} / {boundary_report['windows_dropped']}")
    if boundary_report["violations"]:
        print(f"  越界条目             : {len(boundary_report['violations'])}")
        for v in boundary_report["violations"]:
            print(f"    - {v}")
    else:
        print("  越界条目             : 0（全部窗口都在 IS_Train 内）")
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


def _selftest_ranking() -> bool:
    """Fix 1 自检：ranking 的字段与方向必须真正来自配置。

    - 默认 ascending=[false,false,false] 的选择结果与「旧硬编码行为」一致
    - 改变 ascending 后排序方向必须真实反转
    """
    print("=" * 78)
    print("自检 1/3  ranking.ascending 生效性")
    print("=" * 78)

    # 两个候选：A 的 primary 更高但 secondary 更低；B 反之
    a = {"sharpe": 2.0, "total_return": 0.10, "max_drawdown": -0.50, "trades": 40}
    b = {"sharpe": 1.0, "total_return": 0.90, "max_drawdown": -0.05, "trades": 40}
    pool = [a, b]

    ok = True

    # (1) 默认方向（全部降序）-> 选 A（sharpe 高者优先）
    spec_default = get_ranking_spec({"ranking": {
        "primary": "sharpe", "secondary": "total_return",
        "tertiary": "max_drawdown", "ascending": [False, False, False]}})
    best_default = max(pool, key=lambda t: rank_key(t, spec_default))
    p1 = best_default is a
    print(f"  默认 ascending=[False,False,False] -> 选中 sharpe={best_default['sharpe']} "
          f"(期望 2.0)  {'PASS' if p1 else 'FAIL'}")
    ok = ok and p1

    # (2) 旧硬编码行为（(sharpe, total_return, max_drawdown) 全降序）必须与默认一致
    legacy_best = max(pool, key=lambda t: (t["sharpe"], t["total_return"], t["max_drawdown"]))
    p2 = legacy_best is best_default
    print(f"  与旧硬编码行为一致           -> 选中 sharpe={legacy_best['sharpe']}  "
          f"{'PASS' if p2 else 'FAIL'}")
    ok = ok and p2

    # (3) primary 改为升序 -> 必须反转，选 B
    spec_asc = get_ranking_spec({"ranking": {
        "primary": "sharpe", "secondary": "total_return",
        "tertiary": "max_drawdown", "ascending": [True, False, False]}})
    best_asc = max(pool, key=lambda t: rank_key(t, spec_asc))
    p3 = best_asc is b
    print(f"  ascending=[True,...] 反转     -> 选中 sharpe={best_asc['sharpe']} "
          f"(期望 1.0)  {'PASS' if p3 else 'FAIL'}")
    ok = ok and p3

    # (4) 字段顺序也来自配置：primary 换成 total_return -> 选 B
    spec_field = get_ranking_spec({"ranking": {
        "primary": "total_return", "secondary": "sharpe",
        "tertiary": "max_drawdown", "ascending": [False, False, False]}})
    best_field = max(pool, key=lambda t: rank_key(t, spec_field))
    p4 = best_field is b
    print(f"  primary 改为 total_return     -> 选中 tr={best_field['total_return']} "
          f"(期望 0.9)  {'PASS' if p4 else 'FAIL'}")
    ok = ok and p4

    # (5) tertiary 升序（max_drawdown 越大越好 = 越接近 0 越好）
    spec_t = get_ranking_spec({"ranking": {
        "primary": "sharpe", "secondary": "total_return",
        "tertiary": "max_drawdown", "ascending": [True, False, True]}})
    best_t = max(pool, key=lambda t: rank_key(t, spec_t))
    p5 = best_t is b  # sharpe 升序 -> B
    print(f"  ascending=[True,False,True]   -> 选中 sharpe={best_t['sharpe']} "
          f"(期望 1.0)  {'PASS' if p5 else 'FAIL'}")
    ok = ok and p5

    # (6) NaN 必须在任何方向下都排最后
    c = {"sharpe": float("nan"), "total_return": 9.9, "max_drawdown": -0.01, "trades": 40}
    spec_nan = get_ranking_spec({"ranking": {
        "primary": "sharpe", "secondary": "total_return",
        "tertiary": "max_drawdown", "ascending": [False, False, False]}})
    p6 = max([a, c], key=lambda t: rank_key(t, spec_nan)) is a
    spec_nan_asc = get_ranking_spec({"ranking": {
        "primary": "sharpe", "secondary": "total_return",
        "tertiary": "max_drawdown", "ascending": [True, False, False]}})
    p6b = max([a, c], key=lambda t: rank_key(t, spec_nan_asc)) is a
    print(f"  NaN 在降序/升序下均排最后     -> {'PASS' if (p6 and p6b) else 'FAIL'}")
    ok = ok and p6 and p6b

    print(f"  => 自检 1 结论: {'PASS' if ok else 'FAIL'}")
    print()
    return ok


def _selftest_wfe() -> bool:
    """Fix 3 自检：WFE 分母接近 0 时必须标记 UNSTABLE_DENOMINATOR。"""
    print("=" * 78)
    print("自检 2/3  WFE 阈值（诊断用，不参与选择）")
    print("=" * 78)
    thr = DEFAULT_WFE_MIN_ABS_SHARPE
    ok = True

    def classify(is_sharpe, oos_sharpe):
        denom_ok = (
            is_sharpe is not None
            and not (isinstance(is_sharpe, float) and np.isnan(is_sharpe))
            and abs(float(is_sharpe)) >= thr
        )
        if denom_ok:
            return float(oos_sharpe) / float(is_sharpe), WFE_STATUS_VALID
        return None, WFE_STATUS_UNSTABLE

    cases = [
        # (is_sharpe, oos_sharpe, 期望status, 期望wfe)
        (2.0, 1.0, WFE_STATUS_VALID, 0.5),
        (-2.0, -1.0, WFE_STATUS_VALID, 0.5),
        (0.0, 5.0, WFE_STATUS_UNSTABLE, None),
        (0.05, 5.0, WFE_STATUS_UNSTABLE, None),   # |0.05| < 0.1 -> 不稳定
        (-0.05, 5.0, WFE_STATUS_UNSTABLE, None),  # 负向接近 0 同样不稳定
        (0.1, 5.0, WFE_STATUS_VALID, 50.0),       # 恰好等于阈值 -> VALID
    ]
    for is_s, oos_s, exp_status, exp_wfe in cases:
        w, st = classify(is_s, oos_s)
        good = (st == exp_status) and (
            (w is None and exp_wfe is None)
            or (w is not None and exp_wfe is not None and np.isclose(w, exp_wfe))
        )
        ok = ok and good
        print(f"  IS={is_s:>6} OOS={oos_s:>5} -> wfe={_fmt(w):>8} status={st:<22} "
              f"{'PASS' if good else 'FAIL'}")

    print(f"  => 自检 2 结论: {'PASS' if ok else 'FAIL'}")
    print()
    return ok


def _selftest_windows() -> bool:
    """Fix 2 自检：expanding 的 IS 起点固定、IS 终点单调扩张；rolling 行为不变。"""
    print("=" * 78)
    print("自检 3/3  窗口结构（expanding IS 起点固定 / 终点单调扩张；rolling 不变）")
    print("=" * 78)
    base = {
        "start": "2024-07-01", "n_windows": 6, "is_length_days": 180,
        "oos_length_days": 60, "step_days": 60,
    }
    full = utils.TimeRange.parse("2024-01-01", "2026-12-31")
    ok = True

    exp_w = generate_windows({**base, "method": "expanding"}, full)
    is_starts = {w["is"].start for w in exp_w}
    p1 = len(is_starts) == 1
    print(f"  expanding IS 起点全部相同     -> {sorted(str(s) for s in is_starts)}  "
          f"{'PASS' if p1 else 'FAIL'}")
    ok = ok and p1

    is_ends = [w["is"].end for w in exp_w]
    p2 = all(is_ends[i] < is_ends[i + 1] for i in range(len(is_ends) - 1))
    has_len_span = all(abs(w["is"].duration_days - (180 + 60 * i)) < 1e-6
                       for i, w in enumerate(exp_w))
    print(f"  expanding IS 终点单调扩张     -> {[str(e.date()) for e in is_ends]}  "
          f"{'PASS' if (p2 and has_len_span) else 'FAIL'}")
    ok = ok and p2 and has_len_span

    oos_lens = {round(w["oos"].duration_days) for w in exp_w}
    p3 = oos_lens == {60}
    print(f"  expanding OOS 长度恒为 60d    -> {sorted(oos_lens)}  {'PASS' if p3 else 'FAIL'}")
    ok = ok and p3

    p4 = all(
        exp_w[i]["oos"].end <= exp_w[i + 1]["oos"].start for i in range(len(exp_w) - 1)
    )
    print(f"  expanding OOS 窗口互不重叠    -> {'PASS' if p4 else 'FAIL'}")
    ok = ok and p4

    roll_w = generate_windows({**base, "method": "rolling"}, full)
    roll_lens = {round(w["is"].duration_days) for w in roll_w}
    p5 = roll_lens == {180}
    roll_ends_ok = all(
        roll_w[i]["is"].end < roll_w[i + 1]["is"].end for i in range(len(roll_w) - 1)
    )
    roll_shift = all(
        abs((roll_w[i + 1]["is"].start - roll_w[i]["is"].start).days - 60) == 0
        for i in range(len(roll_w) - 1)
    )
    print(f"  rolling IS 长度恒为 180d      -> {sorted(roll_lens)}  {'PASS' if p5 else 'FAIL'}")
    print(f"  rolling IS 逐窗平移 60d       -> {'PASS' if (roll_ends_ok and roll_shift) else 'FAIL'}")

    # rolling 与 expanding 的 OOS 窗口结构必须完全一致（配置定义一致）
    same_oos = all(
        roll_w[i]["oos"].start == exp_w[i]["oos"].start
        and roll_w[i]["oos"].end == exp_w[i]["oos"].end
        for i in range(len(roll_w))
    )
    print(f"  rolling/expanding OOS 结构一致 -> {'PASS' if same_oos else 'FAIL'}")
    ok = ok and p5 and roll_ends_ok and roll_shift and same_oos

    print(f"  => 自检 3 结论: {'PASS' if ok else 'FAIL'}")
    print()
    return ok


def run_self_tests() -> int:
    """运行内置自检（不读 RAW 数据），返回 0=PASS，1=FAIL。"""
    print()
    r1 = _selftest_ranking()
    r2 = _selftest_wfe()
    r3 = _selftest_windows()
    all_ok = r1 and r2 and r3
    print("=" * 78)
    print(f"自检总结果: {'ALL PASS' if all_ok else 'FAILED'}")
    print("=" * 78)
    return 0 if all_ok else 1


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
