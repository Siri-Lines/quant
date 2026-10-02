"""横截面策略终局流程（P15）：冻结 → IS_Validate → Freeze → TRUE_OOS（一次性）。

本脚本把 IS_Train 迭代选定的**一版**横截面参数冻结，走完治理链：

1. **IS_Validate**（``experiments/is_validate_ledger.json``）：对一篮子标的，
   注入横截面组合权益，由系统写入 ``IS_VALIDATE_PASSED``（纯流程判定）；
2. **Freeze**（``experiments/param_freeze_ledger.json``）：绑定参数指纹 + 原文，
   系统写入 ``PARAMETER_FROZEN``（不可逆）；
3. **TRUE_OOS**（``experiments/oos_evaluation_ledger.json`` +
   ``reports/…/true_oos_evaluation.json``）：一次性终局评估；
4. **注册最终 trial**（``experiments/trial_ledger.tsv``）：把选定版的 IS_Train
   参数候选评估登记为 T-01（``counts_toward_dsr_n=true``）。
5. **重算 DSR**：``dsr_n`` 应由此上升（P15 目标 = 3，即 MA + MR + 横截面）。

⚠️ 与迭代 harness 的关系
------------------------
迭代 harness（``run_cross_sectional_iteration.py``）已经把**全部** 270 版参数
候选评估登记进台账（T-01）。本脚本**不重复登记**它们；它只登记**选定版**在
迭代语境下的最终 trial（若该 trial_id 已在迭代中登记，则本步为幂等 no-op，
只回显）。真正新增的选择机会来自选定版本身 —— 它已包含在那 270 条里。

运行
----
    # 需要先设定本轮清单（让 frozen-path preflight 授权写台账/受保护产物）
    QUANT_CURRENT_ROUND_MANIFEST=phase2-p15-changed-files.json \
      ./vbt/.venv/Scripts/python.exe scripts/run_cross_sectional_final.py \
        --outdir reports/phase2-cross-sectional-true-oos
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

from quantlab import frozen_preflight as _fp  # noqa: E402
from quantlab import utils, versioning  # noqa: E402
from quantlab.evaluation import (  # noqa: E402
    DSRInput,
    EvaluationContext,
    FreezeDeclaration,
    IsValidateLedger,
    OOSLedger,
    ParamFreezeLedger,
    ResearchPhase,
    Segment,
    deflated_sharpe_ratio,
    evaluate_true_oos,
    make_field,
    population_moments,
    run_is_validate,
)
from quantlab.strategies import cross_sectional as cs  # noqa: E402
from quantlab.trials import (  # noqa: E402
    DSR_N_DEFINITION,
    TrialKind,
    TrialLedger,
    dsr_n_from_ledger,
)

TIMEFRAME: str = "1h"
STARTING_CAPITAL: float = 10000.0

#: 终局 Experiment ID（与迭代 harness 的 experiment 分开 —— 不同层）。
EXPERIMENT_ID: str = "EXP-20260926-02-cs-final"

#: 数据版本（``reports/…`` 既有声明）。
DATA_VERSION: str = "c20c4abc4836f705f6cc0a1fb9e9c4ca0cbaf687a4098218cbcf26bd289ee16b"

#: 协议版本。
PROTOCOL_VERSION: str = "1.0.8"

#: 迭代 harness 的 Experiment ID（用于生成同一命名空间下的 trial_id）。
ITER_EXPERIMENT_ID: str = "EXP-20260926-01-cs-is-iter"


def _log(msg: str) -> None:
    print(msg, flush=True)


def _selected_params() -> cs.CrossSectionalParams:
    """选定冻结的参数（由 IS_Train 迭代结果选出，**只看 IS_Train Sharpe**）。

    选择规则：在迭代 harness 已登记的 270 版中，取 IS_Train per-bar Sharpe 最大者。
    实际最优为 ``momentum / w72 / q8 / r336 / equal_weight``（+0.01516）。
    本函数把这一选择**显式固化**为常量（而不是运行时重扫），以保证「冻结的
    就是迭代中实际选出的那一版」可复现、可审计。
    """
    return cs.CrossSectionalParams(
        signal_family="momentum",
        ranking_window=72,
        n_quantiles=8,
        rebalance_frequency=336,
        weighting="equal_weight",
    )


def _selected_trial_id(params: cs.CrossSectionalParams) -> str:
    p = params.to_dict()
    key = (
        f"{p['signal_family']}-w{p['ranking_window']}-"
        f"q{p['n_quantiles']}-r{p['rebalance_frequency']}-{p['weighting']}"
    )
    return f"{ITER_EXPERIMENT_ID}::is-train::{key}"


def _segment_close_wide(
    symbols: list[str],
    config: dict[str, Any],
    segment: str,
    *,
    phase: str,
) -> pd.DataFrame:
    """读取一篮子 close（宽表）。段切片过相位门；OOS 需 ``FROZEN_EVALUATION``。"""
    rng = utils.declared_segment_range(segment)
    series: dict[str, pd.Series] = {}
    for sym in symbols:
        df = utils.load_raw(sym, TIMEFRAME, config, columns=["close"])
        series[sym] = utils.slice_range(
            df["close"].astype("float64"),
            rng,
            phase=phase,
            purpose=f"run_cross_sectional_final({segment!r},{sym})",
        )
    ref = None
    for sym, s in series.items():
        if ref is None:
            ref = s
        elif not s.index.equals(ref.index):
            raise ValueError(f"标的 {sym} 观测段未对齐（横截面拒绝取交集）")
    return pd.DataFrame(series)


def _per_bar_sharpe(rets: pd.Series) -> float:
    a = pd.to_numeric(rets, errors="coerce").to_numpy(dtype="float64")
    sd = float(np.std(a, ddof=1)) if a.size > 1 else 0.0
    if not np.isfinite(sd) or sd <= 0.0:
        raise ValueError("零波动 —— 无法计算 per-bar Sharpe")
    return float(np.mean(a) / sd)


def main() -> int:
    ap = argparse.ArgumentParser(description="横截面策略终局流程")
    ap.add_argument("--outdir", default="reports/phase2-cross-sectional-true-oos")
    ap.add_argument("--ledger", default=str(_ROOT / "experiments" / "trial_ledger.tsv"))
    args = ap.parse_args()

    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)

    config = utils.load_config()
    fees = float(config.get("costs", {}).get("fees", 0.0))
    slippage = float(config.get("costs", {}).get("slippage", 0.0))
    configuration_version = utils.load_split_config().get("config_version", "UNSPECIFIED")
    code_version = versioning.code_version_hash()

    uni = utils.load_universe(_ROOT / "configs" / "universe.yaml")
    symbols = utils.universe_symbols(uni)
    universe_hash = utils.sha256_file(_ROOT / "configs" / "universe.yaml")

    params = _selected_params()
    trial_id = _selected_trial_id(params)

    _log("=" * 78)
    _log("横截面策略终局流程：Freeze -> IS_Validate -> Freeze -> TRUE_OOS")
    _log("=" * 78)
    _log(f"experiment_id = {EXPERIMENT_ID}")
    _log(f"strategy      = {cs.STRATEGY_ID} / {cs.STRATEGY_VERSION}")
    _log(f"params        = {params.to_dict()}")
    _log(f"universe      = {len(symbols)} 标的")
    _log(f"costs         = fees={fees} slippage={slippage} (无 funding)")

    summary: dict[str, Any] = {
        "phase": "P15-cross-sectional-final",
        "experiment_id": EXPERIMENT_ID,
        "strategy_id": cs.STRATEGY_ID,
        "strategy_version": cs.STRATEGY_VERSION,
        "parameters": params.to_dict(),
        "selected_trial_id": trial_id,
        "universe_ref": "configs/universe.yaml",
        "universe_hash": universe_hash,
        "universe_size": len(symbols),
        "costs": {"fees": fees, "slippage": slippage, "funding": None},
        "code_version": code_version,
        "steps": {},
    }

    iv_ledger_path = _ROOT / "experiments" / "is_validate_ledger.json"
    pf_ledger_path = _ROOT / "experiments" / "param_freeze_ledger.json"
    oos_ledger_path = _ROOT / "experiments" / "oos_evaluation_ledger.json"
    ledger_path = Path(args.ledger)

    # ---------------- Step 1: IS_Validate（横截面组合权益） ----------------
    _log("\n" + "-" * 78)
    _log("Step 1 / IS_Validate —— 一篮子标的 + 横截面组合权益")
    _log("-" * 78)
    close_iv = _segment_close_wide(
        symbols, config, Segment.IS_VALIDATE, phase=ResearchPhase.RESEARCH
    )
    eq_iv, _, meta_iv = cs.build_equity_for_segment(
        close_iv, params, starting_capital=STARTING_CAPITAL, fees=fees, slippage=slippage
    )
    _log(f"  IS_Validate 宽表 {close_iv.shape[0]}x{close_iv.shape[1]}  equity[-1]={float(eq_iv.iloc[-1]):.2f}")

    ctx = EvaluationContext(
        timeframe=TIMEFRAME,
        symbol=symbols,  # 一篮子
        data_version=DATA_VERSION,
        configuration_version=configuration_version,
        code_version=code_version,
        phase=ResearchPhase.RESEARCH,
        experiment_id=EXPERIMENT_ID,
        strategy_version=cs.STRATEGY_VERSION,
    )
    iv_ledger = IsValidateLedger(iv_ledger_path)
    try:
        iv_res = run_is_validate(
            symbols,
            TIMEFRAME,
            config,
            ctx,
            ledger=iv_ledger,
            equity=eq_iv,
            starting_capital=STARTING_CAPITAL,
        )
        _log(f"  passed={iv_res.payload['passed']}  reasons={iv_res.payload['passed_reasons']}")
        _log(f"  n_observations={iv_res.payload['n_observations']}  status={iv_res.payload['evaluation']['evaluation_status']}")
        summary["steps"]["is_validate"] = {
            "executed": True,
            "passed": bool(iv_res.payload["passed"]),
            "passed_reasons": list(iv_res.payload["passed_reasons"]),
            "n_observations": int(iv_res.payload["n_observations"]),
            "evaluation_status": iv_res.payload["evaluation"]["evaluation_status"],
            "written_by": iv_res.record.get("written_by"),
            "ledger_created": iv_ledger_path.is_file(),
            "equity_meta": meta_iv,
        }
    except Exception as exc:  # noqa: BLE001
        _log(f"  ❌ IS_Validate 失败: {type(exc).__name__}: {exc}")
        summary["steps"]["is_validate"] = {
            "executed": False,
            "error_type": type(exc).__name__,
            "error": str(exc),
        }

    # ---------------- Step 2: Freeze ----------------
    _log("\n" + "-" * 78)
    _log("Step 2 / Freeze —— 绑定参数指纹（不可逆）")
    _log("-" * 78)
    pf_ledger = ParamFreezeLedger(pf_ledger_path)
    try:
        pf_rec = pf_ledger.freeze_parameters(
            experiment_id=EXPERIMENT_ID,
            parameters=params.to_dict(),
            strategy_id=cs.STRATEGY_ID,
            strategy_version=cs.STRATEGY_VERSION,
            evaluation_type="TRUE_OOS",
        )
        _log(f"  parameters_hash={pf_rec.get('parameters_hash')}")
        _log(f"  written_by={pf_rec.get('written_by')}")
        summary["steps"]["freeze"] = {
            "executed": True,
            "parameters_hash": pf_rec.get("parameters_hash"),
            "parameters_raw": pf_rec.get("parameters"),
            "written_by": pf_rec.get("written_by"),
            "ledger_created": pf_ledger_path.is_file(),
        }
    except Exception as exc:  # noqa: BLE001
        _log(f"  ❌ Freeze 失败: {type(exc).__name__}: {exc}")
        summary["steps"]["freeze"] = {
            "executed": False,
            "error_type": type(exc).__name__,
            "error": str(exc),
        }

    # ---------------- Step 3: TRUE_OOS（一次性） ----------------
    _log("\n" + "-" * 78)
    _log("Step 3 / TRUE_OOS —— 一次性终局评估")
    _log("-" * 78)
    close_oos = _segment_close_wide(
        symbols, config, Segment.OOS, phase=ResearchPhase.FROZEN_EVALUATION
    )
    eq_oos, _, meta_oos = cs.build_equity_for_segment(
        close_oos, params, starting_capital=STARTING_CAPITAL, fees=fees, slippage=slippage
    )
    _log(f"  OOS 宽表 {close_oos.shape[0]}x{close_oos.shape[1]}  equity[-1]={float(eq_oos.iloc[-1]):.2f}")

    freeze = FreezeDeclaration(
        strategy_frozen=True,
        parameters_frozen=True,
        data_processing_frozen=True,
        execution_assumptions_frozen=True,
        transaction_costs_frozen=True,
        universe_frozen=True,
        experiment_id=EXPERIMENT_ID,
    )
    oos_ctx = EvaluationContext(
        timeframe=TIMEFRAME,
        symbol=symbols,
        data_version=DATA_VERSION,
        configuration_version=configuration_version,
        code_version=code_version,
        phase=ResearchPhase.FROZEN_EVALUATION,
        experiment_id=EXPERIMENT_ID,
        strategy_version=cs.STRATEGY_VERSION,
    )
    try:
        res = evaluate_true_oos(
            symbols,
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
            starting_capital=STARTING_CAPITAL,
        )
        payload = res.payload
        metrics = payload["evaluation"].get("metrics") or {}
        _log(f"  ✅ TRUE_OOS 完成  status={payload['evaluation']['evaluation_status']}")
        _log(f"  output_path={res.output_path}")
        for k in sorted(metrics):
            _log(f"    {k:34s} = {metrics[k].get('value')}  [{metrics[k].get('status')}]")
        summary["steps"]["true_oos"] = {
            "executed": True,
            "n_observations": int(payload["n_observations"]),
            "evaluation_status": payload["evaluation"]["evaluation_status"],
            "output_path": res.output_path,
            "oos_ledger_created": oos_ledger_path.is_file(),
            "equity_meta": meta_oos,
            "metrics": {
                k: {"value": v.get("value"), "status": v.get("status"), "reason": v.get("reason")}
                for k, v in metrics.items()
            },
            "risk": payload.get("risk"),
            "governance": payload.get("governance"),
        }
    except Exception as exc:  # noqa: BLE001
        _log(f"  ❌ TRUE_OOS 失败: {type(exc).__name__}: {exc}")
        summary["steps"]["true_oos"] = {
            "executed": False,
            "error_type": type(exc).__name__,
            "error": str(exc),
        }

    # ---------------- Step 4: 注册最终 trial ----------------
    _log("\n" + "-" * 78)
    _log("Step 4 / 注册最终 trial（若迭代中已登记 ⇒ 幂等 no-op）")
    _log("-" * 78)
    ledger = TrialLedger(ledger_path)
    existing: set[str] = set()
    if ledger.exists():
        existing = set(ledger.load()["trial_id"].astype(str))
    if trial_id in existing:
        _log(f"  trial_id 已在迭代中登记：{trial_id}（append-only 幂等，不重复）")
        trial_added = False
    else:
        close_tr = _segment_close_wide(
            symbols, config, Segment.IS_TRAIN, phase=ResearchPhase.RESEARCH
        )
        tw_tr = cs.build_target_weights(close_tr, params)
        rets_tr = cs.bar_returns(close_tr, tw_tr, fees=fees, slippage=slippage)
        sr_tr = _per_bar_sharpe(rets_tr)
        rec = ledger.record_trial(
            experiment_id=ITER_EXPERIMENT_ID,
            run_id="RUN-20260926-cs-final",
            trial_id=trial_id,
            trial_kind=TrialKind.T01_SINGLE_IS_BACKTEST.value,
            status="COMPLETED",
            method="cross_sectional",
            strategy_id=cs.STRATEGY_ID,
            strategy_version=cs.STRATEGY_VERSION,
            configuration_version=configuration_version,
            data_version=DATA_VERSION,
            code_version=code_version,
            phase="RESEARCH",
            segment=Segment.IS_TRAIN,
            params_json=json.dumps(params.to_dict(), sort_keys=True),
            ranking_window=int(params.ranking_window),
            n_quantiles=int(params.n_quantiles),
            rebalance_frequency=str(params.rebalance_frequency),
            weighting=str(params.weighting),
            universe_ref="configs/universe.yaml",
            universe_hash=universe_hash,
            universe_size=len(symbols),
            eligible=True,
            is_selected=True,  # 这是被选中冻结的那一版
            sharpe=float(sr_tr),
            total_return=float((1.0 + rets_tr).prod() - 1.0),
            max_drawdown=float(((1.0 + rets_tr).cumprod() / (1.0 + rets_tr).cumprod().cummax() - 1.0).min()),
            logged_at_utc=utils.utc_now_iso(),
            protocol_version=PROTOCOL_VERSION,
            evaluation_type="IN_SAMPLE",
            modification_reason=None,
        )
        trial_added = True
        _log(f"  ✅ 已登记 {rec.trial_id}  counts_toward_dsr_n={rec.counts_toward_dsr_n}")
    summary["steps"]["final_trial"] = {
        "trial_id": trial_id,
        "trial_added_this_run": trial_added,
        "already_registered": not trial_added,
    }

    # ---------------- Step 5: 重算 DSR ----------------
    _log("\n" + "-" * 78)
    _log("Step 5 / DSR —— dsr_n = COUNT(unique trial_id WHERE counts_toward_dsr_n==true)")
    _log("-" * 78)
    ninfo = dsr_n_from_ledger(ledger_path)
    for k in (
        "execution_count", "trial_count", "unique_parameter_count",
        "selection_opportunity_count", "dsr_n", "dsr_n_status",
        "counts_toward_dsr_n_true_rows",
    ):
        _log(f"  {k:38s} = {ninfo.get(k)}")
    summary["dsr_n"] = ninfo

    _log("\n  [DSR 计算 —— 用选定版的 IS_Train 逐 bar 收益]")
    close_tr = _segment_close_wide(
        symbols, config, Segment.IS_TRAIN, phase=ResearchPhase.RESEARCH
    )
    rets_sel = cs.bar_returns(
        close_tr, cs.build_target_weights(close_tr, params), fees=fees, slippage=slippage
    )
    sr_bar = _per_bar_sharpe(rets_sel)
    moments = population_moments(rets_sel)
    n_val = int(ninfo["dsr_n"])

    def _run(n_trials: int, src: str) -> dict[str, Any]:
        return deflated_sharpe_ratio(
            DSRInput(
                observed_sharpe=make_field(sr_bar, f"cross_sectional({trial_id})", frequency="per_bar"),
                trial_count=make_field(int(n_trials), src),
                sample_size=make_field(int(moments["n_observations"]), "IS_Train bar count"),
                skewness=make_field(moments["skewness"], "population_moments", estimator="population"),
                kurtosis=make_field(moments["kurtosis_raw"], "population_moments", estimator="population"),
                return_frequency=make_field(TIMEFRAME, "config"),
            )
        )

    dsr = _run(n_val, str(ledger_path))
    psr = _run(1, "counterfactual: N=1 (un-deflated PSR)")
    _log(f"  per-bar Sharpe = {sr_bar:.6f}  n_obs={moments['n_observations']}")
    _log(f"  DSR(N={n_val}) = {dsr['value']}   status={dsr['status']}")
    _log(f"  E[max Z_{n_val}] = {(dsr.get('intermediate') or {}).get('e_max_z')}")
    _log(f"  PSR(N=1)   = {psr['value']}")
    summary["dsr"] = {
        "value": dsr["value"], "status": dsr["status"], "reason": dsr["reason"],
        "method": dsr["method"], "formula": dsr["formula"], "source": dsr["source"],
        "method_version": dsr["method_version"], "n_observations": dsr["n_observations"],
        "inputs": dsr["inputs"], "intermediate": dsr["intermediate"],
        "known_approximations": dsr["known_approximations"],
    }
    summary["psr_counterfactual"] = {"value": psr["value"], "intermediate": psr["intermediate"]}
    summary["dsr_n_definition"] = DSR_N_DEFINITION

    out_path = outdir / "final_summary.json"
    _fp.assert_writable(out_path, intent="AUTHORIZED_CURRENT_ROUND")
    out_path.write_text(
        json.dumps(_sanitize(summary), indent=2, ensure_ascii=False, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    _log("\n" + "=" * 78)
    _log(f"已写出: {out_path}")
    _log("=" * 78)
    return 0


def _sanitize(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _sanitize(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_sanitize(v) for v in obj]
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, (np.floating, float)):
        f = float(obj)
        return f if np.isfinite(f) else None
    return obj


if __name__ == "__main__":
    raise SystemExit(main())
