"""首个真实策略完整流程（2026-09-25）—— MA 交叉跑通
``IS_Train -> IS_Validate -> Freeze -> TRUE_OOS``。

本脚本的**唯一目的**是让治理流水线被真实数据流经一次。它**不**做参数搜索、
**不**做多组比较、**不**因为结果好坏调整任何判定逻辑。

流程
----
1. **IS_Train 定参**：只用两个参数（fast/slow），直接取一组常见值（``12/26``），
   并**如实报告**该参数组在 IS_Train 上的表现（仅供人看，不参与任何门）。
2. **IS_Validate**：调用 ``run_is_validate``，由系统写入
   ``experiments/is_validate_ledger.json``（``IS_VALIDATE_PASSED`` 按纯流程判定）。
3. **Freeze**：调用 ``freeze_parameters``，由系统写入
   ``experiments/param_freeze_ledger.json``（绑定参数指纹 + 原文）。
4. **TRUE_OOS**：调用 ``evaluate_true_oos``（真实权益），产出 P2 风险指标 +
   终局结果，写入 ``reports/…/true_oos_evaluation.json`` 与
   ``experiments/oos_evaluation_ledger.json``。

**硬性要求**：三个段的权益曲线都是**真实策略权益**
（``strategies.ma_crossover.build_equity_for_segment``）—— 在场内跟随价格、
不在场内持平；**不是** P3 第一版的代理权益（``close/close[0]*capital``）。

运行
----
    ./vbt/.venv/Scripts/python.exe scripts/run_ma_crossover_first_pass.py \
        --outdir reports/phase2-real-strategy-01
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

from quantlab import utils, versioning  # noqa: E402
from quantlab.evaluation import (  # noqa: E402
    EvaluationContext,
    FreezeDeclaration,
    IsValidateLedger,
    OOSLedger,
    ParamFreezeLedger,
    ResearchPhase,
    Segment,
    evaluate_true_oos,
    run_is_validate,
)
from quantlab.strategies import ma_crossover as mc  # noqa: E402


#: 第一次测试使用的**唯一**参数组（wf_config.yaml 的 parameter_grid 中已存在）。
DEFAULT_FAST: int = 12
DEFAULT_SLOW: int = 26

#: 第一次真实流程的 Experiment ID（D15：与 strategy_id / trial_id 不同层）。
EXPERIMENT_ID: str = "EXP-20260925-01-ma-first-pass"

SYMBOL: str = "BTC/USDT:USDT"
TIMEFRAME: str = "1h"


def _log(msg: str) -> None:
    print(msg, flush=True)


def _load_ohlc(symbol: str, timeframe: str, config: dict) -> pd.DataFrame:
    """读取 OHLC（RAW，唯一事实来源）。段级切片由 ``utils.slice_range`` 过门。"""
    df = utils.load_raw(
        symbol, timeframe, config, columns=["open", "high", "low", "close"]
    )
    return df


def _segment_equity(
    ohlc: pd.DataFrame,
    segment: str,
    params: mc.MACrossoverParams,
    *,
    starting_capital: float,
    fees: float,
    slippage: float,
) -> tuple[pd.Series, pd.Series, dict[str, Any], utils.TimeRange]:
    """对给定段计算**真实权益**。

    段边界来自既有声明（``declared_segment_range``），**不重新定义**。
    """
    rng = utils.declared_segment_range(segment)
    close_full = ohlc["close"].astype("float64")
    close = utils.slice_range(
        close_full, rng, phase=ResearchPhase.FROZEN_EVALUATION if segment == Segment.OOS else ResearchPhase.RESEARCH,
        purpose=f"run_ma_crossover_first_pass({segment!r})",
    )
    equity, pos, meta = mc.build_equity_for_segment(
        close,
        params,
        starting_capital=starting_capital,
        fees=fees,
        slippage=slippage,
    )
    return equity, pos, meta, rng


def main() -> int:
    ap = argparse.ArgumentParser(description="MA 交叉首个真实策略完整流程")
    ap.add_argument(
        "--outdir",
        default="reports/phase2-real-strategy-01",
        help="TRUE_OOS 产出与摘要的写出目录",
    )
    ap.add_argument("--fast", type=int, default=DEFAULT_FAST)
    ap.add_argument("--slow", type=int, default=DEFAULT_SLOW)
    ap.add_argument(
        "--experiment-id", default=EXPERIMENT_ID, help="Experiment ID（不可复用）"
    )
    args = ap.parse_args()

    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)

    config = utils.load_config()
    fees = float(config.get("costs", {}).get("fees", 0.0))
    slippage = float(config.get("costs", {}).get("slippage", 0.0))
    starting_capital = 10000.0

    params = mc.MACrossoverParams(fast_window=int(args.fast), slow_window=int(args.slow))

    _log("=" * 78)
    _log("首个真实策略完整流程：MA 交叉")
    _log("=" * 78)
    _log(f"strategy_id      = {mc.STRATEGY_ID}")
    _log(f"strategy_version = {mc.STRATEGY_VERSION}")
    _log(f"experiment_id    = {args.experiment_id}")
    _log(f"params           = {params.to_dict()}")
    _log(f"symbol/timeframe = {SYMBOL} / {TIMEFRAME}")
    _log(f"costs            = fees={fees} slippage={slippage}")
    _log(f"starting_capital = {starting_capital}")

    summary: dict[str, Any] = {
        "strategy_id": mc.STRATEGY_ID,
        "strategy_version": mc.STRATEGY_VERSION,
        "experiment_id": args.experiment_id,
        "parameters": params.to_dict(),
        "symbol": SYMBOL,
        "timeframe": TIMEFRAME,
        "costs": {"fees": fees, "slippage": slippage},
        "starting_capital": starting_capital,
        "steps": {},
    }

    # ---------------- 取数（一次读全量 OHLC，之后按段切片） ----------------
    ohlc = _load_ohlc(SYMBOL, TIMEFRAME, config)
    _log(f"\n[data] RAW rows = {len(ohlc)}  span = {ohlc.index[0]} -> {ohlc.index[-1]}")

    # ---------------- Step 1: IS_Train 定参（不搜索） ----------------
    _log("\n" + "-" * 78)
    _log("Step 1 / IS_Train —— 取一组常见参数（**不做搜索**）")
    _log("-" * 78)
    eq_tr, pos_tr, meta_tr, rng_tr = _segment_equity(
        ohlc,
        Segment.IS_TRAIN,
        params,
        starting_capital=starting_capital,
        fees=fees,
        slippage=slippage,
    )
    tr_total_return = float(eq_tr.iloc[-1] / starting_capital - 1.0)
    _log(f"IS_Train bars          = {meta_tr['n_bars']}")
    _log(f"IS_Train in-market     = {meta_tr['n_bars_in_market']} bars")
    _log(f"IS_Train changes       = {meta_tr['n_position_changes']}")
    _log(f"IS_Train total_return  = {tr_total_return:.4f}  (仅供人看，不参与任何门)")
    summary["steps"]["is_train"] = {
        "declared_range": rng_tr.to_dict() if hasattr(rng_tr, "to_dict") else str(rng_tr),
        "n_bars": meta_tr["n_bars"],
        "n_bars_in_market": meta_tr["n_bars_in_market"],
        "n_position_changes": meta_tr["n_position_changes"],
        "total_return": tr_total_return,
        "note": "参数直接取常见值，未做搜索（用户授权明确不要搜索）",
    }

    # ---------------- Step 2: IS_Validate（系统写入台账） ----------------
    _log("\n" + "-" * 78)
    _log("Step 2 / IS_Validate —— 系统写入 is_validate_ledger")
    _log("-" * 78)

    iv_ledger_path = _ROOT / "experiments" / "is_validate_ledger.json"
    pf_ledger_path = _ROOT / "experiments" / "param_freeze_ledger.json"
    oos_ledger_path = _ROOT / "experiments" / "oos_evaluation_ledger.json"
    for p in (iv_ledger_path, pf_ledger_path, oos_ledger_path):
        _log(f"  [pre] {p.name} exists = {p.is_file()}")

    eq_iv, pos_iv, meta_iv, rng_iv = _segment_equity(
        ohlc,
        Segment.IS_VALIDATE,
        params,
        starting_capital=starting_capital,
        fees=fees,
        slippage=slippage,
    )

    ctx = EvaluationContext(
        timeframe=TIMEFRAME,
        symbol=SYMBOL,
        data_version="c20c4abc4836f705f6cc0a1fb9e9c4ca0cbaf687a4098218cbcf26bd289ee16b",
        configuration_version=utils.load_split_config().get(
            "config_version", "UNSPECIFIED"
        ),
        code_version=versioning.code_version_hash(),
        phase=ResearchPhase.RESEARCH,
        experiment_id=args.experiment_id,
        strategy_version=mc.STRATEGY_VERSION,
    )
    _log(f"  code_version = {ctx.code_version}")

    iv_ledger = IsValidateLedger(iv_ledger_path)
    try:
        iv_res = run_is_validate(
            SYMBOL,
            TIMEFRAME,
            config,
            ctx,
            ledger=iv_ledger,
            equity=eq_iv,
            starting_capital=starting_capital,
        )
        iv_ok = True
        _log(f"  IS_Validate 已执行：passed={iv_res.payload['passed']}")
        _log(f"  passed_reasons = {iv_res.payload['passed_reasons']}")
        _log(f"  n_observations = {iv_res.payload['n_observations']}")
        _log(f"  evaluation_status = {iv_res.payload['evaluation']['evaluation_status']}")
        _log(f"  written_by = {iv_res.record.get('written_by')}")
        _log(f"  ledger exists now = {iv_ledger_path.is_file()}")
        summary["steps"]["is_validate"] = {
            "executed": True,
            "passed": bool(iv_res.payload["passed"]),
            "passed_reasons": list(iv_res.payload["passed_reasons"]),
            "n_observations": int(iv_res.payload["n_observations"]),
            "evaluation_status": iv_res.payload["evaluation"]["evaluation_status"],
            "written_by": iv_res.record.get("written_by"),
            "ledger_path": str(iv_ledger_path),
            "ledger_created": iv_ledger_path.is_file(),
            "equity_meta": meta_iv,
        }
    except Exception as exc:  # noqa: BLE001 - 如实记录卡点
        iv_ok = False
        _log(f"  ❌ IS_Validate 失败: {type(exc).__name__}: {exc}")
        summary["steps"]["is_validate"] = {
            "executed": False,
            "error_type": type(exc).__name__,
            "error": str(exc),
        }

    # ---------------- Step 3: Freeze（系统写入台账） ----------------
    _log("\n" + "-" * 78)
    _log("Step 3 / Freeze —— 系统写入 param_freeze_ledger")
    _log("-" * 78)
    pf_ledger = ParamFreezeLedger(pf_ledger_path)
    try:
        pf_rec = pf_ledger.freeze_parameters(
            experiment_id=args.experiment_id,
            parameters=params.to_dict(),
            strategy_id=mc.STRATEGY_ID,
            strategy_version=mc.STRATEGY_VERSION,
            evaluation_type="TRUE_OOS",
        )
        _log(f"  parameters_hash = {pf_rec.get('parameters_hash')}")
        _log(f"  parameters      = {pf_rec.get('parameters')}")
        _log(f"  written_by      = {pf_rec.get('written_by')}")
        _log(f"  ledger exists now = {pf_ledger_path.is_file()}")
        summary["steps"]["freeze"] = {
            "executed": True,
            "parameters_hash": pf_rec.get("parameters_hash"),
            "parameters_raw": pf_rec.get("parameters"),
            "parameters_keys": pf_rec.get("parameters_keys"),
            "written_by": pf_rec.get("written_by"),
            "ledger_path": str(pf_ledger_path),
            "ledger_created": pf_ledger_path.is_file(),
        }
    except Exception as exc:  # noqa: BLE001
        _log(f"  ❌ Freeze 失败: {type(exc).__name__}: {exc}")
        summary["steps"]["freeze"] = {
            "executed": False,
            "error_type": type(exc).__name__,
            "error": str(exc),
        }

    # ---------------- Step 4: TRUE_OOS（真实权益） ----------------
    _log("\n" + "-" * 78)
    _log("Step 4 / TRUE_OOS —— 一次性终局评估（真实权益）")
    _log("-" * 78)

    eq_oos, pos_oos, meta_oos, rng_oos = _segment_equity(
        ohlc,
        Segment.OOS,
        params,
        starting_capital=starting_capital,
        fees=fees,
        slippage=slippage,
    )
    _log(f"  OOS bars = {meta_oos['n_bars']}  in-market = {meta_oos['n_bars_in_market']}")
    _log(f"  OOS equity[0] = {float(eq_oos.iloc[0]):.2f}  equity[-1] = {float(eq_oos.iloc[-1]):.2f}")

    freeze = FreezeDeclaration(
        strategy_frozen=True,
        parameters_frozen=True,
        data_processing_frozen=True,
        execution_assumptions_frozen=True,
        transaction_costs_frozen=True,
        universe_frozen=True,
        experiment_id=args.experiment_id,
    )

    oos_ctx = EvaluationContext(
        timeframe=TIMEFRAME,
        symbol=SYMBOL,
        data_version=ctx.data_version,
        configuration_version=ctx.configuration_version,
        code_version=ctx.code_version,
        phase=ResearchPhase.FROZEN_EVALUATION,
        experiment_id=args.experiment_id,
        strategy_version=mc.STRATEGY_VERSION,
    )

    try:
        res = evaluate_true_oos(
            SYMBOL,
            TIMEFRAME,
            config,
            oos_ctx,
            freeze,
            is_validate_ledger=iv_ledger,
            param_freeze_ledger=pf_ledger,
            ledger=OOSLedger(oos_ledger_path),
            outdir=outdir,
            split_path=None,
            equity=eq_oos,
            starting_capital=starting_capital,
        )
        payload = res.payload
        _log(f"  ✅ TRUE_OOS 完成")
        _log(f"  experiment_id = {payload['experiment_id']}")
        _log(f"  n_observations = {payload['n_observations']}")
        _log(f"  evaluation_status = {payload['evaluation']['evaluation_status']}")
        _log(f"  output_path = {res.output_path}")
        _log(f"  oos ledger exists now = {oos_ledger_path.is_file()}")

        # --- 指标摘要（P1）---
        metrics = payload["evaluation"].get("metrics") or {}
        _log("\n  [P1 metrics]")
        for k in sorted(metrics):
            m = metrics[k]
            v = m.get("value")
            _log(f"    {k:34s} = {v}  [{m.get('status')}]")

        # --- P2 风险 ---
        risk = payload.get("risk") or {}
        _log("\n  [P2 risk]")
        for k in sorted(risk):
            v = risk[k]
            if isinstance(v, dict):
                _log(f"    {k:20s} : {json.dumps({kk: vv for kk, vv in v.items() if kk in ('status','value','reason','metrics')}, ensure_ascii=False, default=str)[:220]}")
            else:
                _log(f"    {k:20s} : {v}")

        summary["steps"]["true_oos"] = {
            "executed": True,
            "experiment_id": payload["experiment_id"],
            "n_observations": payload["n_observations"],
            "evaluation_status": payload["evaluation"]["evaluation_status"],
            "output_path": res.output_path,
            "oos_ledger_created": oos_ledger_path.is_file(),
            "equity_meta": meta_oos,
            "metrics": {
                k: {"value": v.get("value"), "status": v.get("status"), "reason": v.get("reason")}
                for k, v in metrics.items()
            },
            "risk": risk,
            "governance": payload.get("governance"),
        }
    except Exception as exc:  # noqa: BLE001
        _log(f"  ❌ TRUE_OOS 失败: {type(exc).__name__}: {exc}")
        summary["steps"]["true_oos"] = {
            "executed": False,
            "error_type": type(exc).__name__,
            "error": str(exc),
        }

    # ---------------- 写摘要 ----------------
    summary_path = outdir / "first_pass_summary.json"
    # 协议 §21ter：该路径可能已被历史 phase 清单登记为冻结/受保护。
    # 重新运行本策略实验是一次**声明性**动作 ⇒ 走 AUTHORIZED_CURRENT_ROUND，
    # 由当期清单登记佐证；未登记则 fail-closed（不静默覆盖历史证据）。
    from quantlab import frozen_preflight as _fp

    _fp.assert_writable(summary_path, intent="AUTHORIZED_CURRENT_ROUND")
    summary_path.write_text(
        json.dumps(summary, indent=2, ensure_ascii=False, default=str) + "\n",
        encoding="utf-8",
    )
    _log("\n" + "=" * 78)
    _log(f"摘要已写入: {summary_path}")
    _log("=" * 78)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
