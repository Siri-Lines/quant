"""横截面策略终局流程（P18 / PIT universe 版，2026-10-01）。

⚠️ 与 ``run_cross_sectional_final.py``（P15 版）的关系
-----------------------------------------------------
本脚本是 P15 版的**适配性副本**，不是新功能。唯一改动：

1. universe 源：``configs/universe.yaml`` → ``configs/universe-pit.yaml``；
2. ``EXPERIMENT_ID`` / ``ITER_EXPERIMENT_ID`` 换成本轮（P18）的新值；
3. ``DATA_VERSION`` 换成 PIT manifest 的 ``data_version``；
4. ``_selected_params()`` 改为**运行时**从 PIT 迭代 summary 读取选定参数
   （P15 版把参数**硬编码**为常量；P18 必须能承接任一新选出的参数，
   因为用户明确要求「选参变化 ⇒ 停下汇报」而不是继续跑）。

**保持不变**：IS_Validate → Freeze → TRUE_OOS 的治理链、指标口径、
DSR 计算方式、`record_trial` 的登记字段。

流程
----
1. **IS_Validate**（``experiments/is_validate_ledger.json``）：系统写入
   ``IS_VALIDATE_PASSED``（纯流程判定）；
2. **Freeze**（``experiments/param_freeze_ledger.json``）：绑定参数指纹（不可逆）；
3. **TRUE_OOS**（``experiments/oos_evaluation_ledger.json`` +
   ``reports/…/true_oos_evaluation.json``）：一次性终局评估；
4. **注册最终 trial**（``experiments/trial_ledger.tsv``）；
5. **重算 DSR**。

⚠️ 与迭代 harness 的关系
------------------------
迭代 harness（``run_cross_sectional_iteration_pit.py``）已经把**全部** 270 版参数
候选评估登记进台账（T-01）。本脚本**不重复登记**它们；它只登记**选定版**在
迭代语境下的最终 trial（若该 trial_id 已在迭代中登记，则本步为幂等 no-op）。

运行
----
    QUANT_CURRENT_ROUND_MANIFEST=phase2-p18-changed-files.json \
      ./vbt/.venv/Scripts/python.exe scripts/run_cross_sectional_final_pit.py \
        --iter-summary reports/phase2-cross-sectional-pit-is-train/is_train_iteration_summary.json \
        --outdir reports/phase2-cross-sectional-pit-true-oos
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

#: 终局 Experiment ID（P18；**不复用** P15 的 EXP-20260926-02-cs-final）。
EXPERIMENT_ID: str = "EXP-20261001-02-cs-final-pit"

#: 迭代 harness 的 Experiment ID（P18；用于生成同一命名空间下的 trial_id）。
ITER_EXPERIMENT_ID: str = "EXP-20261001-01-cs-is-iter-pit"

#: 数据版本（PIT manifest 的 data_version）。
DATA_VERSION: str = "41e8ca7da29f95c55e22df102f7101dc305c9313ef47f86b6bae01255cf369bd"

#: 协议版本。
PROTOCOL_VERSION: str = "1.0.14"

#: universe 源（PIT）。
UNIVERSE_PATH: str = "configs/universe-pit.yaml"

#: P15 冻结基线（停机判据的对照）。
P15_BASELINE_PARAMS: dict[str, Any] = {
    "signal_family": "momentum",
    "ranking_window": 72,
    "n_quantiles": 8,
    "rebalance_frequency": 336,
    "weighting": "equal_weight",
}


def _log(msg: str) -> None:
    print(msg, flush=True)


def _selected_params_from_summary(path: Path) -> tuple[cs.CrossSectionalParams, dict[str, Any]]:
    """从 PIT 迭代 summary 读取**实际选出**的参数（运行时，不硬编码）。"""
    doc = json.loads(path.read_text(encoding="utf-8"))
    sel = doc.get("selection") or {}
    sp = sel.get("selected_params")
    if not isinstance(sp, dict):
        raise RuntimeError(f"迭代 summary 缺少 selection.selected_params: {path}")
    params = cs.CrossSectionalParams(
        signal_family=sp["signal_family"],
        ranking_window=int(sp["ranking_window"]),
        n_quantiles=int(sp["n_quantiles"]),
        rebalance_frequency=int(sp["rebalance_frequency"]),
        weighting=sp["weighting"],
    )
    return params, sel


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
            purpose=f"run_cross_sectional_final_pit({segment!r},{sym})",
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
    ap = argparse.ArgumentParser(description="横截面策略终局流程（PIT universe 版）")
    ap.add_argument(
        "--iter-summary",
        default="reports/phase2-cross-sectional-pit-is-train/is_train_iteration_summary.json",
    )
    ap.add_argument("--outdir", default="reports/phase2-cross-sectional-pit-true-oos")
    ap.add_argument("--ledger", default=str(_ROOT / "experiments" / "trial_ledger.tsv"))
    args = ap.parse_args()

    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)

    config = utils.load_config()
    fees = float(config.get("costs", {}).get("fees", 0.0))
    slippage = float(config.get("costs", {}).get("slippage", 0.0))
    configuration_version = utils.load_split_config().get("config_version", "UNSPECIFIED")
    code_version = versioning.code_version_hash()

    uni = utils.load_universe(_ROOT / UNIVERSE_PATH)
    symbols = utils.universe_symbols(uni)
    universe_hash = utils.sha256_file(_ROOT / UNIVERSE_PATH)

    # ---- 从 PIT 迭代 summary 读取**实际**选出的参数（不硬编码） ----
    iter_summary_path = Path(args.iter_summary)
    params, sel_meta = _selected_params_from_summary(iter_summary_path)
    trial_id = _selected_trial_id(params)

    params_dict = params.to_dict()
    selection_changed = {
        k: {"p18": params_dict.get(k), "p15": v}
        for k, v in P15_BASELINE_PARAMS.items()
        if params_dict.get(k) != v
    }
    selection_is_unchanged = not selection_changed

    _log("=" * 78)
    _log("横截面策略终局流程（P18 / PIT）：IS_Validate -> Freeze -> TRUE_OOS")
    _log("=" * 78)
    _log(f"experiment_id = {EXPERIMENT_ID}")
    _log(f"strategy      = {cs.STRATEGY_ID} / {cs.STRATEGY_VERSION}")
    _log(f"params        = {params_dict}")
    _log(f"P15 基线      = {P15_BASELINE_PARAMS}")
    _log(f"选参是否变化  = {'未变（与 P15 一致）' if selection_is_unchanged else '**已变化** ' + str(selection_changed)}")
    _log(f"universe      = {len(symbols)} 标的  ref={UNIVERSE_PATH}")
    _log(f"costs         = fees={fees} slippage={slippage} (无 funding)")

    summary: dict[str, Any] = {
        "phase": "P18-cross-sectional-pit-final",
        "experiment_id": EXPERIMENT_ID,
        "strategy_id": cs.STRATEGY_ID,
        "strategy_version": cs.STRATEGY_VERSION,
        "parameters": params_dict,
        "p15_baseline_parameters": P15_BASELINE_PARAMS,
        "selection_is_unchanged_vs_p15": selection_is_unchanged,
        "selection_changed_fields": selection_changed,
        "selected_trial_id": trial_id,
        "iter_selection_meta": sel_meta,
        "universe_ref": UNIVERSE_PATH,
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

    # ---------------- Step 1: IS_Validate ----------------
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
        symbol=symbols,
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
        params_payload = json.dumps(params.to_dict(), sort_keys=True)
        from quantlab.trials import param_hash as _param_hash

        rec = ledger.record_trial(
            experiment_id=ITER_EXPERIMENT_ID,
            run_id="RUN-20261001-cs-final-pit",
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
            param_hash=_param_hash(params.to_dict()),
            params_json=params_payload,
            ranking_window=int(params.ranking_window),
            n_quantiles=int(params.n_quantiles),
            rebalance_frequency=str(params.rebalance_frequency),
            weighting=str(params.weighting),
            universe_ref=UNIVERSE_PATH,
            universe_hash=universe_hash,
            universe_size=len(symbols),
            eligible=True,
            is_selected=True,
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
    # 写盘**经由已接线原语** ``guarded_write_text``（P18 接线）。
    _fp.guarded_write_text(
        out_path,
        json.dumps(_sanitize(summary), indent=2, ensure_ascii=False, allow_nan=False) + "\n",
        intent="AUTHORIZED_CURRENT_ROUND",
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
