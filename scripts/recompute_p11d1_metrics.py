"""P11-D1 修复 —— **重算已有证据**（Sharpe / Sortino / 波动率等收益类指标）。

性质裁定（**必须**随本脚本一起读）
----------------------------------
本脚本是**后处理修正**，不是新实验：

- 权益曲线本身**没有变**（由同一确定性函数、同一参数、同一成本重建）；
- TRUE_OOS 该做的评估动作**已经合法发生一次**（one-shot 已消费）；
- 因此重算 **不算**新查看 OOS 数据、**不算**新选择机会。

⇒ **不注册**新 trial、**不增加** ``dsr_n``、**不重跑** IS_Validate /
PARAMETER_FROZEN、**不新建** ``experiment_id``。本脚本**只读**台账（用于回显），
**不写**任何台账。

它做什么
--------
对每个实验的每个段（IS_Train / IS_Validate / OOS）：

1. 用策略模块的 ``build_equity_for_segment`` **确定性重建**真实权益；
2. 用**修复前**口径（``returns = close.pct_change()``）算一遍收益类指标；
3. 用**修复后**口径（``returns = equity.pct_change()``）算一遍；
4. 产出 before/after **并列**记录 —— 旧数值本身也是事实的一部分
   （「这个系统曾经算错」值得留痕），**不静默覆写**。

明确做
------
只重算消耗 ``returns`` 的指标（``sharpe`` / ``sortino`` / ``volatility`` /
``downside_deviation`` / 矩族）。消耗 ``equity`` 的指标（``total_return`` /
``cagr`` / ``max_drawdown`` / ``calmar``）**两种口径下必然相同** ——
本脚本把它们一并列出作为**对照**，正是为了证明「差异只来自 returns」。

运行
----
    ./vbt/.venv/Scripts/python.exe scripts/recompute_p11d1_metrics.py \
        --outdir reports/phase2-p11d1-recompute
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(_ROOT / "scripts"))

import pandas as pd  # noqa: E402

from quantlab import utils  # noqa: E402
from quantlab.evaluation import (  # noqa: E402
    EvaluationContext,
    Segment,
    build_input_from_arrays,
    derive_returns_from_equity,
    evaluate_segment,
    resolve_annualization,
)
from quantlab.evaluation.governance import ResearchPhase  # noqa: E402
from quantlab.evaluation.metrics import (  # noqa: E402
    PHASE1_METRICS,
    SUPPORTING_METRICS,
)
from quantlab.strategies import ma_crossover as ma  # noqa: E402
from quantlab.strategies import mean_reversion as mr  # noqa: E402

SYMBOL = "BTC/USDT:USDT"
TIMEFRAME = "1h"
STARTING_CAPITAL = 10000.0
FEES = 0.001
SLIPPAGE = 0.0005

#: 消耗 ``returns`` 的指标（P11-D1 的实际影响面）。
RETURNS_CONSUMING = (
    "sharpe",
    "sortino",
    "volatility",
    "downside_deviation",
    "skewness",
    "kurtosis_raw",
    "kurtosis_excess",
)
#: 消耗 ``equity`` 的指标（**对照**：两种口径下必须完全相同）。
EQUITY_CONSUMING = ("total_return", "cagr", "max_drawdown", "calmar")

METRIC_SET: tuple[str, ...] = PHASE1_METRICS + SUPPORTING_METRICS

#: 三个实验（与 P10/P11 生产记录一一对应）。
EXPERIMENTS: dict[str, dict[str, Any]] = {
    "ma_first_pass": {
        "experiment_id": "EXP-20260925-01-ma-first-pass",
        "strategy_id": "ma_crossover",
        "strategy_version": ma.STRATEGY_VERSION,
        "params": ma.MACrossoverParams(fast_window=12, slow_window=26),
        "params_view": {"fast_window": 12, "slow_window": 26},
        "source_report": "reports/phase2-real-strategy-01/true_oos_evaluation.json",
        "seed": 1,
    },
    "mr_second_pass": {
        "experiment_id": "EXP-20260925-02-mr-second-pass",
        "strategy_id": "mean_reversion",
        "strategy_version": mr.STRATEGY_VERSION,
        "params": mr.MeanReversionParams(window=20, threshold=1.5, exit_threshold=None, allow_short=True),
        "params_view": {"window": 20, "threshold": 1.5, "exit_threshold": None, "allow_short": True},
        "source_report": "reports/phase2-real-strategy-02/true_oos_evaluation.json",
        "seed": 2,
    },
}


def _log(msg: str = "") -> None:
    print(msg, flush=True)


def _load_ohlc() -> pd.DataFrame:
    """读取 OHLC（RAW，唯一事实来源）。"""
    config = utils.load_config()
    return utils.load_raw(SYMBOL, TIMEFRAME, config, columns=["open", "high", "low", "close"])


def _segment_close(ohlc: pd.DataFrame, segment: str) -> tuple[pd.Series, Any]:
    """段级 close（切片由 ``utils.slice_range`` 过门；**不重新定义**段边界）。"""
    rng = utils.declared_segment_range(segment)
    phase = (
        ResearchPhase.FROZEN_EVALUATION
        if segment == Segment.OOS
        else ResearchPhase.RESEARCH
    )
    close = utils.slice_range(
        ohlc["close"].astype("float64"),
        rng,
        phase=phase,
        purpose=f"recompute_p11d1_metrics({segment!r})",
    )
    return close, rng


def _build_equity(close: pd.Series, spec: dict[str, Any]):
    """确定性重建真实权益（与生产脚本同一函数、同一参数、同一成本）。"""
    mod = ma if spec["strategy_id"] == "ma_crossover" else mr
    equity, pos, meta = mod.build_equity_for_segment(
        close,
        spec["params"],
        starting_capital=STARTING_CAPITAL,
        fees=FEES,
        slippage=SLIPPAGE,
    )
    return equity, pos, meta


def _metrics_for(equity: pd.Series, returns: pd.Series, segment: str, *, ctx) -> dict:
    """用给定的 (equity, returns) 组合跑一次引擎，返回 metrics 字典。"""
    inp = build_input_from_arrays(
        equity=equity,
        returns=returns,
        starting_capital=STARTING_CAPITAL,
        segment=segment,
        timeframe=TIMEFRAME,
    )
    seg = evaluate_segment(inp, ctx, METRIC_SET)
    return seg.get("metrics") or {}


def _extract(m: dict, keys: tuple[str, ...]) -> dict[str, Any]:
    """抽出 ``{key: value}``；缺失/非 COMPLETED 记 ``None`` 并标 status。"""
    out: dict[str, Any] = {}
    for k in keys:
        cell = m.get(k)
        if not isinstance(cell, dict):
            out[k] = None
            continue
        out[k] = cell.get("value")
    return out


def _compare(before: dict, after: dict) -> dict[str, Any]:
    """逐指标算 before/after/Δ/是否变化（**不丢弃旧值**）。"""
    rows: dict[str, Any] = {}
    for k in sorted(set(before) | set(after)):
        b, a = before.get(k), after.get(k)
        if isinstance(b, (int, float)) and isinstance(a, (int, float)):
            delta = float(a) - float(b)
            rows[k] = {
                "before_p11d1": b,
                "after_p11d1": a,
                "delta": delta,
                "changed": delta != 0.0,
                "abs_change": abs(delta),
            }
        else:
            rows[k] = {
                "before_p11d1": b,
                "after_p11d1": a,
                "delta": None,
                "changed": b != a,
                "abs_change": None,
            }
    return rows


def recompute_experiment(key: str, spec: dict[str, Any], ohlc: pd.DataFrame) -> dict[str, Any]:
    """对一个实验的三个段做 before/after 重算。"""
    _log("\n" + "=" * 78)
    _log(f"实验 {key}  (strategy={spec['strategy_id']}  {spec['params_view']})")
    _log("=" * 78)

    ctx = EvaluationContext(
        timeframe=TIMEFRAME,
        symbol=SYMBOL,
        data_version="P11D1-RECOMPUTE",
        configuration_version="P11D1-RECOMPUTE",
        code_version="P11D1-RECOMPUTE",
        phase=ResearchPhase.RESEARCH,
        experiment_id=spec["experiment_id"],
        strategy_version=spec["strategy_version"],
    )

    result: dict[str, Any] = {
        "experiment_key": key,
        "experiment_id": spec["experiment_id"],
        "strategy_id": spec["strategy_id"],
        "strategy_version": spec["strategy_version"],
        "parameters": spec["params_view"],
        "symbol": SYMBOL,
        "timeframe": TIMEFRAME,
        "starting_capital": STARTING_CAPITAL,
        "fees": FEES,
        "slippage": SLIPPAGE,
        "segments": {},
    }

    for segment in (Segment.IS_TRAIN, Segment.IS_VALIDATE, Segment.OOS):
        close, rng = _segment_close(ohlc, segment)
        if len(close) == 0:
            _log(f"  [{segment}] 空段 —— 跳过")
            continue
        equity, pos, meta = _build_equity(close, spec)

        # --- 修复前口径：returns = close.pct_change()（标的买入并持有） ---
        returns_old = close.pct_change().fillna(0.0)
        m_old = _metrics_for(equity, returns_old, segment, ctx=ctx)

        # --- 修复后口径：returns = equity.pct_change()（与注入权益同源） ---
        returns_new = derive_returns_from_equity(equity, close)
        m_new = _metrics_for(equity, returns_new, segment, ctx=ctx)

        # --- 管线对照：本脚本**用到的**端点级路径，验证 old/new 确实不同 ---
        identical_returns = returns_old.equals(returns_new)

        before_r = _extract(m_old, RETURNS_CONSUMING)
        after_r = _extract(m_new, RETURNS_CONSUMING)
        before_e = _extract(m_old, EQUITY_CONSUMING)
        after_e = _extract(m_new, EQUITY_CONSUMING)

        equity_identical = before_e == after_e

        _log(f"\n  [{segment}]  n_bars={len(close)}  in_market={int((pos != 0).sum())}")
        _log(f"    returns 两口径是否相同      = {identical_returns}  （期望 False）")
        _log(f"    equity 类指标是否完全相同   = {equity_identical}  （期望 True）")
        for k in RETURNS_CONSUMING:
            b, a = before_r.get(k), after_r.get(k)
            if b is None and a is None:
                continue
            _log(f"    {k:<20} {b!r:>24}  ->  {a!r:>24}")

        # 硬不变量：equity 类指标必须完全一致；returns 类在两者不同源时必须变化
        if not equity_identical:
            raise AssertionError(
                f"{key}/{segment}: equity 类指标在两种 returns 口径下竟然不同 "
                f"（{before_e} vs {after_e}）—— 说明差异不止来自 returns，"
                "本重算的前提不成立。"
            )
        if identical_returns:
            _log(
                f"    ⚠️ {segment}: 两种 returns 口径逐位相同（可能该段策略从不调仓）"
                " —— 差异为零属正常，不是缺陷。"
            )

        result["segments"][segment] = {
            "n_bars": int(len(close)),
            "n_bars_in_market": int((pos != 0).sum()),
            "declared_range": rng.to_dict() if hasattr(rng, "to_dict") else str(rng),
            "returns_old_equals_new": bool(identical_returns),
            "equity_metrics_identical_across_bases": bool(equity_identical),
            "returns_consuming": _compare(before_r, after_r),
            "equity_consuming_control": _compare(before_e, after_e),
            "strategy_meta": {
                k: meta.get(k)
                for k in ("n_bars", "n_bars_in_market", "n_position_changes", "total_cost_rate")
                if k in meta
            },
        }

    return result


def _cross_check_against_dsr_records(all_results: list[dict[str, Any]]) -> dict[str, Any]:
    """**独立交叉验证**：修复后的端点 Sharpe 是否等于 DSR 路径的 per-bar Sharpe？

    DSR 的输入来自 ``strategies.bar_returns``（策略逐 bar 收益，``pos_t =
    target_{t-1}``，含 fees+slippage），**从不经过**被污染的端点。
    因此它是一条**独立正确**的参照线。

    若 ``端点Sharpe(修复后) == DSR.per_bar_sharpe × sqrt(af(1h))``，则同时证明：

    1. 修复后的端点口径与独立 DSR 口径**语义等价**（不是「换了个不同算法」）；
    2. DSR 数值**本就正确**，未被 P11-D1 污染（用户任务书的假设需修正）。

    容差：相对 ``1e-9``（同一收益序列过同一公式，仅年化因子相乘）。
    """
    af = float(resolve_annualization(TIMEFRAME).factor)
    checks: dict[str, Any] = {
        "annualization_factor": af,
        "note": (
            "端点 sharpe 已年化（×sqrt(af)）；DSR 用 per-bar。"
            "两者相等 ⇒ 端点修复后与独立 DSR 口径一致 ⇒ DSR 未被污染。"
        ),
        "rows": [],
    }
    for exp in all_results:
        key = exp["experiment_key"]
        rec_path = _ROOT / "reports" / f"phase2-dsr-0{'1' if key == 'ma_first_pass' else '2'}" / "dsr_evaluation.json"
        if not rec_path.is_file():
            checks["rows"].append({"experiment_key": key, "status": "RECORD_MISSING"})
            continue
        rec = json.loads(rec_path.read_text(encoding="utf-8"))
        per_bar = rec["returns_series"]["per_bar_sharpe"]
        expected = float(per_bar) * (af ** 0.5)
        is_train = exp["segments"].get(Segment.IS_TRAIN, {})
        got = (is_train.get("returns_consuming") or {}).get("sharpe", {}).get("after_p11d1")
        if got is None:
            checks["rows"].append(
                {"experiment_key": key, "status": "ENDPOINT_SHARPE_MISSING"}
            )
            continue
        rel = abs(float(got) - expected) / max(abs(expected), 1e-300)
        checks["rows"].append(
            {
                "experiment_key": key,
                "dsr_record": str(rec_path.relative_to(_ROOT)).replace("\\", "/"),
                "dsr_per_bar_sharpe": float(per_bar),
                "expected_annualized": expected,
                "endpoint_sharpe_after_fix": float(got),
                "rel_error": rel,
                "matches": rel < 1e-9,
            }
        )
    checks["all_match"] = bool(checks["rows"]) and all(
        r.get("matches") for r in checks["rows"]
    )
    _log("\n" + "=" * 78)
    _log("独立交叉验证：端点(修复后) vs DSR 路径（per-bar × sqrt(af)）")
    _log("=" * 78)
    _log(f"  af(1h) = {af}")
    for r in checks["rows"]:
        _log(f"  {json.dumps(r, ensure_ascii=False)}")
    _log(f"  all_match = {checks['all_match']}")
    return checks


def main() -> int:
    ap = argparse.ArgumentParser(description="P11-D1 修复后重算已有证据（后处理修正）")
    ap.add_argument("--outdir", default="reports/phase2-p11d1-recompute")
    ap.add_argument("--experiment", default=None, help="仅重算指定实验（缺省全部）")
    args = ap.parse_args()

    outdir = Path(args.outdir)
    keys = [args.experiment] if args.experiment else list(EXPERIMENTS)
    for k in keys:
        if k not in EXPERIMENTS:
            raise SystemExit(f"未知实验 {k!r}；可选 {list(EXPERIMENTS)}")

    _log("P11-D1 重算 —— 后处理修正（不注册 trial / 不增 dsr_n / 不重跑一次性步骤）")

    ohlc = _load_ohlc()
    _log(f"OHLC 载入：{len(ohlc)} bars  {ohlc.index[0]} -> {ohlc.index[-1]}")

    all_results = [recompute_experiment(k, EXPERIMENTS[k], ohlc) for k in keys]

    cross_check = _cross_check_against_dsr_records(all_results)

    # ---- 汇总（供报告直接引用） ----
    summary: dict[str, Any] = {
        "p11d1_recompute": True,
        "nature": {
            "is_new_oos_view": False,
            "is_new_selection_opportunity": False,
            "registers_new_trial": False,
            "increases_dsr_n": False,
            "reruns_is_validate_or_freeze": False,
            "new_experiment_id": False,
            "statement": (
                "后处理修正：权益曲线未变、TRUE_OOS 评估动作已合法发生一次；"
                "本次仅修正「由 equity 反推 returns」的断链并重算已有数值。"
            ),
        },
        "returns_consuming_metrics": list(RETURNS_CONSUMING),
        "equity_consuming_metrics_control": list(EQUITY_CONSUMING),
        "dsr_cross_check": cross_check,
        "experiments": all_results,
    }

    outdir.mkdir(parents=True, exist_ok=True)
    out = outdir / "p11d1_recompute.json"
    # 协议 §21ter：重算产物可能被历史清单登记为冻结 ⇒ 声明性重算走
    # AUTHORIZED_CURRENT_ROUND（须当期登记佐证；未登记即 fail-closed）。
    from quantlab import frozen_preflight as _fp

    _fp.assert_writable(out, intent="AUTHORIZED_CURRENT_ROUND")
    out.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    _log(f"\n✅ 写出 {out}")

    # ---- 控制台给出「报告只需的部分」 ----
    _log("\n" + "=" * 78)
    _log("汇总：受影响指标（returns 类）的 before/after")
    _log("=" * 78)
    for exp in all_results:
        _log(f"\n{exp['experiment_id']}")
        for seg, blk in exp["segments"].items():
            _log(f"  [{seg}]")
            for k, row in blk["returns_consuming"].items():
                if row["before_p11d1"] is None and row["after_p11d1"] is None:
                    continue
                flag = "CHANGED" if row["changed"] else "same"
                _log(f"    {k:<20} {flag:<8} {row['before_p11d1']!r} -> {row['after_p11d1']!r}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
