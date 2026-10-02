"""第二个真实策略完整流程（2026-09-25）—— 均值回归跑通
``IS_Train -> IS_Validate -> Freeze -> TRUE_OOS``，并登记为第二条 trial。

本脚本的**唯一目的**是让治理流水线被**第二个、与第一个不同类型的**策略
再流经一次，从而把 ``dsr_n`` 从 1 推到 2 —— 因为 ``N=1`` 时
``E[max Z_1] = 0``，DSR 在数值上退化成未折扣的 PSR，**没有任何多重检验修正**。
``N=2`` 时 ``E[max Z_2] > 0``，折扣项才真正生效。

它**不**做参数搜索、**不**做多组比较、**不**因为结果好坏调整任何判定逻辑。

流程
----
1. **IS_Train 定参**：只用两个核心参数（window / threshold），直接取一组常见值
   （``20 / 1.5``），并**如实报告**该参数组在 IS_Train 上的表现
   （仅供人看，不参与任何门）。
2. **IS_Validate**：调用 ``run_is_validate``，由系统写入
   ``experiments/is_validate_ledger.json``。
3. **Freeze**：调用 ``freeze_parameters``，由系统写入
   ``experiments/param_freeze_ledger.json``。
4. **TRUE_OOS**：调用 ``evaluate_true_oos``（真实权益），写入
   ``reports/…/true_oos_evaluation.json`` 与 ``experiments/oos_evaluation_ledger.json``。
5. **登记 trial**：把**这一次参数候选评估**（``T-01``）登记进
   ``experiments/trial_ledger.tsv`` —— 由此 ``dsr_n`` 变为 2。

⚠️ **登记的是 T-01（IS_Train 参数候选评估），不是 T-11（TRUE_OOS 终局）**。
TRUE_OOS 是**验证**而非**选择机会**，按协议 §2.4 矩阵 ``counts_toward_dsr_n=false``，
计入 N 会把「验证」误算成「又试了一个」。这个归类由矩阵派生，
``record_trial`` 不接受调用方自报（见 ``trials.record_trial`` docstring）。

**硬性要求**：三个段的权益曲线都是**真实策略权益**
（``strategies.mean_reversion.build_equity_for_segment``）—— 在场内跟随价格、
不在场内持平；**不是**占位符代理权益。

**已知前置（须先跑 P10 脚本）**
------------------------------
``run_dsr_wiring.py`` 把 MA 交叉那次评估登记为第一条 T-01。本脚本假定账本已存在；
若不存在，``dsr_n`` 会是 1（只有均值回归这一条），脚本会显式提示。

运行
----
    ./vbt/.venv/Scripts/python.exe scripts/run_mean_reversion_second_pass.py \
        --outdir reports/phase2-real-strategy-02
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

import numpy as np  # noqa: E402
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
from quantlab.strategies import mean_reversion as mr  # noqa: E402
from quantlab.trials import TrialLedger, trial_kind_spec  # noqa: E402


#: 第二个策略使用的参数组（**直接取常见值，不做搜索**）。
DEFAULT_WINDOW: int = 20
DEFAULT_THRESHOLD: float = 1.5
DEFAULT_EXIT_THRESHOLD: float | None = None   # None = 与 threshold 同档
DEFAULT_ALLOW_SHORT: bool = True

#: 第二个真实实验的 Experiment ID（D15：与 strategy_id / trial_id 不同层）。
EXPERIMENT_ID: str = "EXP-20260925-02-mr-second-pass"

#: 该实验在 IS_Train 上确定参数那一次评估的 trial_id。
#: 命名规则 <experiment>-<view>-<paramfingerprint>，与 P10 的 MA trial 同构。
TRIAL_ID: str = "EXP-20260925-02-mr-second-pass::is-train::20-1.5"

#: 操作类型：T-01 单次 IS 网格回测 / 单组参数候选评估 ⇒ counts_toward_dsr_n = true。
TRIAL_KIND: str = "T-01"

SYMBOL: str = "BTC/USDT:USDT"
TIMEFRAME: str = "1h"
STARTING_CAPITAL: float = 10000.0

PROTOCOL_VERSION: str = "1.0.5"


def _log(msg: str) -> None:
    print(msg, flush=True)


def _load_ohlc(symbol: str, timeframe: str, config: dict) -> pd.DataFrame:
    """读取 OHLC（RAW，唯一事实来源）。段级切片由 ``utils.slice_range`` 过门。"""
    return utils.load_raw(
        symbol, timeframe, config, columns=["open", "high", "low", "close"]
    )


def _segment_equity(
    ohlc: pd.DataFrame,
    segment: str,
    params: mr.MeanReversionParams,
    *,
    starting_capital: float,
    fees: float,
    slippage: float,
) -> tuple[pd.Series, pd.Series, dict[str, Any], Any]:
    """对给定段计算**真实权益**。段边界来自既有声明，**不重新定义**。"""
    rng = utils.declared_segment_range(segment)
    close_full = ohlc["close"].astype("float64")
    close = utils.slice_range(
        close_full,
        rng,
        phase=(
            ResearchPhase.FROZEN_EVALUATION
            if segment == Segment.OOS
            else ResearchPhase.RESEARCH
        ),
        purpose=f"run_mean_reversion_second_pass({segment!r})",
    )
    equity, pos, meta = mr.build_equity_for_segment(
        close,
        params,
        starting_capital=starting_capital,
        fees=fees,
        slippage=slippage,
    )
    return equity, pos, meta, rng


def _per_bar_sharpe(rets: pd.Series) -> float:
    """逐 bar Sharpe（不年化；DSR 输入声明 ``frequency="per_bar"``）。"""
    a = pd.to_numeric(rets, errors="coerce").to_numpy(dtype="float64")
    sd = float(np.std(a, ddof=1)) if a.size > 1 else 0.0
    if sd <= 0.0:
        raise ValueError("零波动 —— 无法计算 per-bar Sharpe")
    return float(np.mean(a) / sd)


def main() -> int:
    ap = argparse.ArgumentParser(description="均值回归第二个真实策略完整流程")
    ap.add_argument(
        "--outdir",
        default="reports/phase2-real-strategy-02",
        help="TRUE_OOS 产出与摘要的写出目录",
    )
    ap.add_argument("--window", type=int, default=DEFAULT_WINDOW)
    ap.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD)
    ap.add_argument(
        "--exit-threshold",
        type=float,
        default=None,
        help="平仓阈值（缺省 = 与 threshold 同档）",
    )
    ap.add_argument(
        "--allow-short",
        dest="allow_short",
        action="store_true",
        default=DEFAULT_ALLOW_SHORT,
        help="允许做空（默认开启；--no-allow-short 关闭）",
    )
    ap.add_argument("--no-allow-short", dest="allow_short", action="store_false")
    ap.add_argument(
        "--experiment-id", default=EXPERIMENT_ID, help="Experiment ID（不可复用）"
    )
    args = ap.parse_args()

    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)

    config = utils.load_config()
    fees = float(config.get("costs", {}).get("fees", 0.0))
    slippage = float(config.get("costs", {}).get("slippage", 0.0))
    starting_capital = STARTING_CAPITAL

    params = mr.MeanReversionParams(
        window=int(args.window),
        threshold=float(args.threshold),
        exit_threshold=args.exit_threshold,
        allow_short=bool(args.allow_short),
    )

    _log("=" * 78)
    _log("第二个真实策略完整流程：均值回归（mean reversion）")
    _log("=" * 78)
    _log(f"strategy_id      = {mr.STRATEGY_ID}")
    _log(f"strategy_version = {mr.STRATEGY_VERSION}")
    _log(f"experiment_id    = {args.experiment_id}")
    _log(f"params           = {params.to_dict()}")
    _log(f"  z-score 开仓阈值 = ±{params.threshold}   平仓阈值 = |z| <= {params.effective_exit_threshold}")
    _log(f"  allow_short     = {params.allow_short}")
    _log(f"symbol/timeframe = {SYMBOL} / {TIMEFRAME}")
    _log(f"costs            = fees={fees} slippage={slippage}")
    _log(f"starting_capital = {starting_capital}")

    summary: dict[str, Any] = {
        "strategy_id": mr.STRATEGY_ID,
        "strategy_version": mr.STRATEGY_VERSION,
        "strategy_family": "mean_reversion",
        "contrast_with": {
            "previous_strategy_id": "ma_crossover",
            "previous_family": "trend_following",
            "why_different": (
                "趋势跟随押注「偏离会延续」，均值回归押注「偏离会回归」—— "
                "同一标的上收益序列符号/分布不同，构成一次真正独立的选择机会"
            ),
        },
        "experiment_id": args.experiment_id,
        "trial_id": TRIAL_ID,
        "trial_kind": TRIAL_KIND,
        "parameters": params.to_dict(),
        "symbol": SYMBOL,
        "timeframe": TIMEFRAME,
        "costs": {"fees": fees, "slippage": slippage},
        "starting_capital": starting_capital,
        "protocol_version": PROTOCOL_VERSION,
        "steps": {},
    }

    # ---------------- 取数 ----------------
    ohlc = _load_ohlc(SYMBOL, TIMEFRAME, config)
    _log(f"\n[data] RAW rows = {len(ohlc)}  span = {ohlc.index[0]} -> {ohlc.index[-1]}")

    # ---------------- Step 1: IS_Train 定参（不搜索） ----------------
    _log("\n" + "-" * 78)
    _log("Step 1 / IS_Train —— 取一组常见参数（**不做搜索**）")
    _log("-" * 78)
    eq_tr, pos_tr, meta_tr, rng_tr = _segment_equity(
        ohlc, Segment.IS_TRAIN, params,
        starting_capital=starting_capital, fees=fees, slippage=slippage,
    )
    tr_total_return = float(eq_tr.iloc[-1] / starting_capital - 1.0)
    _log(f"IS_Train bars          = {meta_tr['n_bars']}")
    _log(f"IS_Train in-market     = {meta_tr['n_bars_in_market']} bars"
         f" (long={meta_tr['n_bars_long']}, short={meta_tr['n_bars_short']})")
    _log(f"IS_Train changes       = {meta_tr['n_position_changes']}")
    _log(f"IS_Train turnover      = {meta_tr['total_turnover']}")
    _log(f"IS_Train total_return  = {tr_total_return:.4f}  (仅供人看，不参与任何门)")

    from quantlab.evaluation import population_moments  # noqa: E402

    close_tr = utils.slice_range(
        ohlc["close"].astype("float64"),
        rng_tr,
        phase=ResearchPhase.RESEARCH,
        purpose="run_mean_reversion_second_pass(is_train returns)",
    )
    tgt_tr = mr.compute_signals(close_tr, params)
    rets_tr = mr.bar_returns(close_tr, tgt_tr, fees=fees, slippage=slippage)
    moments_tr = population_moments(rets_tr)
    sr_bar_tr = _per_bar_sharpe(rets_tr)
    _log(f"IS_Train per-bar Sharpe = {sr_bar_tr:.6f}")
    _log(f"IS_Train skewness       = {moments_tr['skewness']:.6f}")
    _log(f"IS_Train kurtosis_raw   = {moments_tr['kurtosis_raw']:.6f}")
    _log(f"IS_Train n_observations = {moments_tr['n_observations']}")

    summary["steps"]["is_train"] = {
        "declared_range": rng_tr.to_dict() if hasattr(rng_tr, "to_dict") else str(rng_tr),
        **{k: meta_tr[k] for k in (
            "n_bars", "n_bars_in_market", "n_bars_long", "n_bars_short",
            "n_position_changes", "total_turnover", "total_cost_rate",
        )},
        "total_return": tr_total_return,
        "per_bar_sharpe": sr_bar_tr,
        "skewness": moments_tr["skewness"],
        "kurtosis_raw": moments_tr["kurtosis_raw"],
        "n_observations": moments_tr["n_observations"],
        "note": "参数直接取常见值，未做搜索（授权明确不要搜索）",
    }

    iv_ledger_path = _ROOT / "experiments" / "is_validate_ledger.json"
    pf_ledger_path = _ROOT / "experiments" / "param_freeze_ledger.json"
    oos_ledger_path = _ROOT / "experiments" / "oos_evaluation_ledger.json"
    trial_ledger_path = _ROOT / "experiments" / "trial_ledger.tsv"

    # 记录台账「运行前」状态 —— 用于证明**本轮的增量**确实发生了。
    pre_state = {p.name: p.is_file() for p in (
        iv_ledger_path, pf_ledger_path, oos_ledger_path, trial_ledger_path,
    )}
    pre_trial_rows = 0
    pre_dsr_n = None
    if trial_ledger_path.is_file():
        from quantlab.trials import dsr_n_from_ledger  # noqa: E402

        _pre = dsr_n_from_ledger(trial_ledger_path)
        pre_trial_rows = int(_pre.get("execution_count") or 0)
        pre_dsr_n = _pre.get("dsr_n")
        _log(f"\n[pre] trial_ledger rows = {pre_trial_rows}  dsr_n = {pre_dsr_n}")
        if pre_trial_rows == 0:
            _log("  ⚠️ 账本为空 —— 必须先跑 run_dsr_wiring.py 登记 MA 交叉那条 T-01，")
            _log("     否则本轮 dsr_n 只会是 1（推不到 2）。")
    else:
        _log("\n[pre] trial_ledger.tsv 不存在 —— 本脚本将新建（dsr_n 将为 1）")

    # ---------------- Step 2: IS_Validate（系统写入台账） ----------------
    _log("\n" + "-" * 78)
    _log("Step 2 / IS_Validate —— 系统写入 is_validate_ledger")
    _log("-" * 78)

    eq_iv, pos_iv, meta_iv, rng_iv = _segment_equity(
        ohlc, Segment.IS_VALIDATE, params,
        starting_capital=starting_capital, fees=fees, slippage=slippage,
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
        strategy_version=mr.STRATEGY_VERSION,
    )
    _log(f"  code_version = {ctx.code_version}")

    iv_ledger = IsValidateLedger(iv_ledger_path)
    try:
        iv_res = run_is_validate(
            SYMBOL, TIMEFRAME, config, ctx,
            ledger=iv_ledger, equity=eq_iv, starting_capital=starting_capital,
        )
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
            strategy_id=mr.STRATEGY_ID,
            strategy_version=mr.STRATEGY_VERSION,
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
        ohlc, Segment.OOS, params,
        starting_capital=starting_capital, fees=fees, slippage=slippage,
    )
    _log(f"  OOS bars = {meta_oos['n_bars']}  in-market = {meta_oos['n_bars_in_market']}"
         f" (long={meta_oos['n_bars_long']}, short={meta_oos['n_bars_short']})")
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
        strategy_version=mr.STRATEGY_VERSION,
    )

    try:
        res = evaluate_true_oos(
            SYMBOL, TIMEFRAME, config, oos_ctx, freeze,
            is_validate_ledger=iv_ledger,
            param_freeze_ledger=pf_ledger,
            ledger=OOSLedger(oos_ledger_path),
            outdir=outdir,
            split_path=None,
            equity=eq_oos,
            starting_capital=starting_capital,
        )
        payload = res.payload
        _log("  ✅ TRUE_OOS 完成")
        _log(f"  experiment_id = {payload['experiment_id']}")
        _log(f"  n_observations = {payload['n_observations']}")
        _log(f"  evaluation_status = {payload['evaluation']['evaluation_status']}")
        _log(f"  output_path = {res.output_path}")
        _log(f"  oos ledger exists now = {oos_ledger_path.is_file()}")

        metrics = payload["evaluation"].get("metrics") or {}
        _log("\n  [P1 metrics]")
        for k in sorted(metrics):
            m = metrics[k]
            _log(f"    {k:34s} = {m.get('value')}  [{m.get('status')}]")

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

    # ---------------- Step 5: 登记第二条 trial（系统写入台账） ----------------
    _log("\n" + "-" * 78)
    _log("Step 5 / 登记第二条真实 trial（系统写入 trial_ledger.tsv）")
    _log("-" * 78)
    ledger = TrialLedger(trial_ledger_path)
    existing_ids: set[str] = set()
    if ledger.exists():
        existing_ids = set(ledger.load()["trial_id"].astype(str))

    total_return_tr = float((1.0 + rets_tr).prod() - 1.0)
    equity_tr = (1.0 + rets_tr).cumprod() * starting_capital
    run_max_dd_tr = float((equity_tr / equity_tr.cummax() - 1.0).min())

    spec = trial_kind_spec(TRIAL_KIND)
    if TRIAL_ID in existing_ids:
        _log(f"  trial_id 已存在（{TRIAL_ID}）—— 不重复追加（append-only 幂等）")
        trial_added = False
    else:
        rec = ledger.record_trial(
            experiment_id=args.experiment_id,
            run_id=f"RUN-{utils.utc_now_iso()}",
            trial_id=TRIAL_ID,
            trial_kind=TRIAL_KIND,
            status="COMPLETED",
            method="mean_reversion",
            strategy_id=mr.STRATEGY_ID,
            strategy_version=mr.STRATEGY_VERSION,
            configuration_version=ctx.configuration_version,
            data_version=ctx.data_version,
            code_version=ctx.code_version,
            phase="RESEARCH",
            segment=Segment.IS_TRAIN,
            # NOTE: 账本列 ``fast_window`` / ``slow_window`` 是 VBT 时代的通用
            # 「参数槽」，任何策略的整数参数都落在这里；均值回归的参数组以
            # ``param_hash`` 的 canonical JSON 为**完整**记录（见 P11-D1 缺口登记）。
            fast_window=int(params.window),
            slow_window=int(round(float(params.threshold) * 10)),
            param_hash=mr.STRATEGY_ID + ":" + json.dumps(params.to_dict(), sort_keys=True),
            eligible=True,
            is_selected=True,
            sharpe=sr_bar_tr,
            total_return=total_return_tr,
            max_drawdown=run_max_dd_tr,
            source_artifact=f"{outdir.as_posix()}/true_oos_evaluation.json",
            logged_at_utc=utils.utc_now_iso(),
            protocol_version=PROTOCOL_VERSION,
            evaluation_type="IN_SAMPLE",
            modification_reason=None,
        )
        trial_added = True
        _log(f"  ✅ 已登记：trial_id={rec.trial_id}")
        _log(f"     counts_toward_dsr_n = {rec.counts_toward_dsr_n}（由 §2.4 矩阵派生）")
        _log(f"     selection_opportunity = {rec.selection_opportunity}")
        _log(f"     ledger exists now = {trial_ledger_path.is_file()}")

    summary["trial_registration"] = {
        "ledger_path": str(trial_ledger_path),
        "trial_id": TRIAL_ID,
        "trial_kind": TRIAL_KIND,
        "trial_added_this_run": trial_added,
        "already_registered": not trial_added,
        "counts_toward_dsr_n": bool(spec.counts_toward_dsr_n),
        "selection_opportunity": bool(spec.is_selection_opportunity),
        "operation": spec.operation,
        "reason": spec.reason,
        "why_t01_not_t11": (
            "登记的是**参数候选评估**那一次（T-01，选择机会 ∈ N）。"
            "TRUE_OOS 是验证而非选择（T-11，§2.4 明确 counts_toward_dsr_n=false）；"
            "把验证算成「又试了一个」会虚增 N。"
        ),
        "row_performance": {
            "sharpe_per_bar_is_train": sr_bar_tr,
            "total_return_is_train": total_return_tr,
            "max_drawdown_is_train": run_max_dd_tr,
        },
    }

    # ---------------- Step 6: DSR N（应变为 2） ----------------
    _log("\n" + "-" * 78)
    _log("Step 6 / DSR N —— COUNT(unique trial_id WHERE counts_toward_dsr_n==true)")
    _log("-" * 78)
    from quantlab.trials import dsr_n_from_ledger  # noqa: E402

    ninfo = dsr_n_from_ledger(trial_ledger_path)
    for k in (
        "execution_count", "trial_count", "unique_parameter_count",
        "selection_opportunity_count", "dsr_n", "dsr_n_status",
        "counts_toward_dsr_n_true_rows", "counts_toward_dsr_n_unknown_rows",
    ):
        _log(f"  {k:38s} = {ninfo.get(k)}")
    _log(f"  dsr_n_source = {ninfo.get('dsr_n_source')}")
    summary["dsr_n"] = ninfo
    summary["dsr_n_before_this_run"] = pre_dsr_n
    summary["trial_rows_before_this_run"] = pre_trial_rows

    summary["pre_state"] = pre_state

    # ---------------- 写摘要 ----------------
    summary_path = outdir / "second_pass_summary.json"
    # 协议 §21ter：与 MA 首轮同理 —— 声明性重跑，走 AUTHORIZED_CURRENT_ROUND。
    from quantlab import frozen_preflight as _fp

    _fp.assert_writable(summary_path, intent="AUTHORIZED_CURRENT_ROUND")
    summary_path.write_text(
        json.dumps(summary, indent=2, ensure_ascii=False, default=str, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    _log("\n" + "=" * 78)
    _log(f"摘要已写入: {summary_path}")
    _log("=" * 78)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
