
"""DSR / Multiple Testing 接线（2026-09-25）—— 把已发生的真实评估登记为 Trial
并产出 Deflated Sharpe Ratio。

本脚本的**唯一目的**是把协议 D2/D3 已经裁定的 Trial 定义落地到生产链路：

1. **登记已发生的真实评估**：每次真实策略评估（首个趋势跟随 / 第二个均值回归）
   都是一次真实的**选择机会**（``T-01``：单次 IS 网格回测 / 单组参数候选评估），
   按 §2.4 矩阵 ``counts_toward_dsr_n = true`` 计入 ``dsr_n``。
   **不补造历史** —— 只登记真实发生过的那几次。
2. **DSR N** 取 ``COUNT(unique trial_id WHERE counts_toward_dsr_n == true)``。
3. **DSR 计算**：用该次评估的**逐 bar 收益序列**接入
   ``deflated_sharpe_ratio``，输出 DSR 值 + ``dsr_n`` + 计算依据，并给出
   **未折扣 PSR 对照**，让「折扣是否在生效」成为可验证事实
   （``N=1`` 时 ``E[max Z_1] = 0`` ⇒ DSR == PSR；``N>=2`` 时 ``E[max Z_2] > 0``
   ⇒ DSR 严格低于 PSR）。

明确不做
--------
- 不重新讨论 D1–D15；直接按裁定实现；
- 不因策略结果难看而排除它（它是真实的选择机会，必须如实计入）；
- 不开新协议裁定（如需 patch 版本号 + 一句话说明）。

运行
----
    ./vbt/.venv/Scripts/python.exe scripts/run_dsr_wiring.py \
        --experiment ma_first_pass --outdir reports/phase2-dsr-01
    ./vbt/.venv/Scripts/python.exe scripts/run_dsr_wiring.py \
        --experiment mr_second_pass --outdir reports/phase2-dsr-02
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(_ROOT / "scripts"))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from quantlab import utils, versioning  # noqa: E402
from quantlab.evaluation import (  # noqa: E402
    DSRInput,
    deflated_sharpe_ratio,
    make_field,
    population_moments,
)
from quantlab.evaluation import ResearchPhase, Segment  # noqa: E402
from quantlab.strategies import ma_crossover as mc  # noqa: E402
from quantlab.strategies import mean_reversion as mr  # noqa: E402
from quantlab.trials import (  # noqa: E402
    DSR_N_DEFINITION,
    TrialLedger,
    trial_kind_matrix_documentation,
    trial_kind_spec,
)

SYMBOL: str = "BTC/USDT:USDT"
TIMEFRAME: str = "1h"
STARTING_CAPITAL: float = 10000.0

PROTOCOL_VERSION: str = "1.0.5"

#: RAW 数据版本（``reports/…`` 既有声明；P10-D2 已登记为硬编码缺口）。
DATA_VERSION: str = "c20c4abc4836f705f6cc0a1fb9e9c4ca0cbaf687a4098218cbcf26bd289ee16b"


def _log(msg: str) -> None:
    print(msg, flush=True)


def _per_bar_sharpe(rets: pd.Series) -> float:
    """逐 bar Sharpe（不年化；DSR 输入声明 ``frequency="per_bar"``）。"""
    a = pd.to_numeric(rets, errors="coerce").to_numpy(dtype="float64")
    sd = float(np.std(a, ddof=1)) if a.size > 1 else 0.0
    if sd <= 0.0:
        raise ValueError("零波动 —— 无法计算 per-bar Sharpe")
    return float(np.mean(a) / sd)


# ======================================================================
# 实验登记表 —— 每次真实策略评估一条（**只增不改**）
# ======================================================================


@dataclass(frozen=True)
class ExperimentSpec:
    """一个已发生的真实策略评估（DSR 输入的定义来源）。"""

    #: 命令行选择键
    key: str
    #: Experiment ID（D15：与 strategy_id / trial_id 不同层）
    experiment_id: str
    #: 该次参数候选评估的 trial_id
    trial_id: str
    #: §2.4 操作类型（T-01 = 单组参数候选评估 ⇒ 计入 N）
    trial_kind: str
    #: 策略标识（写账本用）
    strategy_id: str
    #: 逐 bar 收益的唯一计算函数（**必须**与权益曲线同一套仓位/成本口径）
    bar_returns: Callable[[pd.Series, float, float], pd.Series]
    #: 参数字典（canonical，写 ``param_hash`` 用）
    params: dict[str, Any]
    #: 人可读的参数摘要
    params_note: str
    #: 账本的两个「参数槽」（``fast_window`` / ``slow_window``）
    slot_a: int
    slot_b: int
    #: 该 trial 的 source artifact（相对仓库根）
    source_artifact: str
    #: 方法名（写账本 ``method``）
    method: str
    #: 策略版本
    strategy_version: str


def _ma_bar_returns(close: pd.Series, fees: float, slippage: float) -> pd.Series:
    """MA 交叉的逐 bar 收益（与 ``ma_crossover.signals_to_equity`` 同口径）。

    用与权益曲线**同一套**仓位/成本口径：``pnl_t = pos_t * r_t - cost_t``，
    其中 ``pos_t = target_{t-1}``（无未来函数）。DSR 的样本量 T 与矩
    （γ3/γ4）都从这条序列上取，保证「Sharpe / 收益序列 / 样本量」三者同源。
    """
    params = mc.MACrossoverParams(fast_window=12, slow_window=26)
    tgt = mc.compute_signals(close, params)
    _, pos, _ = mc.signals_to_equity(
        close, tgt, starting_capital=STARTING_CAPITAL, fees=fees, slippage=slippage
    )
    rets = pd.Series(close, dtype="float64").pct_change().fillna(0.0)
    turnover = (pos - pos.shift(1).fillna(0.0)).abs()
    pnl = pos * rets - turnover * (float(fees) + float(slippage))
    pnl.name = "strategy_bar_return"
    return pnl


def _mr_bar_returns(close: pd.Series, fees: float, slippage: float) -> pd.Series:
    """均值回归的逐 bar 收益（与 ``mean_reversion.bar_returns`` 同口径）。

    直接复用策略模块自己的 ``bar_returns`` —— 那里已保证与
    ``signals_to_equity`` 逐位一致（Sharpe / 收益序列 / 样本量同源）。
    """
    params = mr.MeanReversionParams(window=20, threshold=1.5)
    tgt = mr.compute_signals(close, params)
    return mr.bar_returns(close, tgt, fees=fees, slippage=slippage)


EXPERIMENTS: dict[str, ExperimentSpec] = {
    "ma_first_pass": ExperimentSpec(
        key="ma_first_pass",
        experiment_id="EXP-20260925-01-ma-first-pass",
        trial_id="EXP-20260925-01-ma-first-pass::is-train::12-26",
        trial_kind="T-01",
        strategy_id=mc.STRATEGY_ID,
        bar_returns=_ma_bar_returns,
        params={"fast_window": 12, "slow_window": 26},
        params_note="MA 交叉 fast=12 slow=26",
        slot_a=12,
        slot_b=26,
        source_artifact="reports/phase2-real-strategy-01/true_oos_evaluation.json",
        method="ma_crossover",
        strategy_version=mc.STRATEGY_VERSION,
    ),
    "mr_second_pass": ExperimentSpec(
        key="mr_second_pass",
        experiment_id="EXP-20260925-02-mr-second-pass",
        trial_id="EXP-20260925-02-mr-second-pass::is-train::20-1.5",
        trial_kind="T-01",
        strategy_id=mr.STRATEGY_ID,
        bar_returns=_mr_bar_returns,
        params={
            "window": 20,
            "threshold": 1.5,
            "exit_threshold": None,
            "allow_short": True,
        },
        params_note="均值回归 window=20 threshold=1.5（平仓同档，允许多空）",
        slot_a=20,
        slot_b=15,  # 与 second_pass 脚本保持同一「参数槽」约定
        source_artifact="reports/phase2-real-strategy-02/true_oos_evaluation.json",
        method="mean_reversion",
        strategy_version=mr.STRATEGY_VERSION,
    ),
}




def main() -> int:
    ap = argparse.ArgumentParser(description="DSR / Multiple Testing 接线")
    ap.add_argument(
        "--experiment",
        default="ma_first_pass",
        choices=sorted(EXPERIMENTS),
        help="要接线的真实评估（默认 ma_first_pass，保持 P10 行为不变）",
    )
    ap.add_argument("--outdir", default=None)
    ap.add_argument("--ledger", default=str(_ROOT / "experiments" / "trial_ledger.tsv"))
    args = ap.parse_args()

    spec = EXPERIMENTS[args.experiment]
    outdir = Path(
        args.outdir
        or (
            "reports/phase2-dsr-01"
            if spec.key == "ma_first_pass"
            else "reports/phase2-dsr-02"
        )
    )
    outdir.mkdir(parents=True, exist_ok=True)

    config = utils.load_config()
    fees = float(config.get("costs", {}).get("fees", 0.0))
    slippage = float(config.get("costs", {}).get("slippage", 0.0))

    code_version = versioning.code_version_hash()
    data_version = DATA_VERSION
    configuration_version = utils.load_split_config().get("config_version", "UNSPECIFIED")

    _log("=" * 78)
    _log("DSR / Multiple Testing 接线")
    _log("=" * 78)
    _log(f"experiment    = {spec.key}")
    _log(f"experiment_id = {spec.experiment_id}")
    _log(f"trial_id      = {spec.trial_id}")
    _log(f"trial_kind    = {spec.trial_kind}  ({trial_kind_spec(spec.trial_kind).operation})")
    _log(f"params        = {spec.params_note}")

    summary: dict[str, Any] = {
        "experiment_key": spec.key,
        "experiment_id": spec.experiment_id,
        "trial_id": spec.trial_id,
        "trial_kind": spec.trial_kind,
        "strategy_id": spec.strategy_id,
        "parameters": spec.params,
        "symbol": SYMBOL,
        "timeframe": TIMEFRAME,
        "code_version": code_version,
        "protocol_version": PROTOCOL_VERSION,
    }

    # ---------------- Step 1: 逐 bar 收益（IS_Train 段） ----------------
    _log("\n" + "-" * 78)
    _log("Step 1 / 取 IS_Train 逐 bar 收益（与权益曲线同一套口径）")
    _log("-" * 78)
    ohlc = utils.load_raw(SYMBOL, TIMEFRAME, config, columns=["open", "high", "low", "close"])
    rng = utils.declared_segment_range(Segment.IS_TRAIN)
    close_tr = utils.slice_range(
        ohlc["close"].astype("float64"),
        rng,
        phase=ResearchPhase.RESEARCH,
        purpose=f"run_dsr_wiring({spec.key},is_train)",
    )
    rets = spec.bar_returns(close_tr, fees, slippage)
    _log(f"IS_Train bars = {len(rets)}  span = {rets.index[0]} -> {rets.index[-1]}")

    moments = population_moments(rets)
    sr_bar = _per_bar_sharpe(rets)
    _log(f"per-bar Sharpe = {sr_bar:.6f}")
    _log(f"skewness       = {moments['skewness']:.6f}")
    _log(f"kurtosis_raw   = {moments['kurtosis_raw']:.6f}")
    _log(f"n_observations = {moments['n_observations']}")
    summary["returns_series"] = {
        "segment": Segment.IS_TRAIN,
        "n_observations": moments["n_observations"],
        "per_bar_sharpe": sr_bar,
        "skewness": moments["skewness"],
        "kurtosis_raw": moments["kurtosis_raw"],
        "starting_capital": STARTING_CAPITAL,
        "fees": fees,
        "slippage": slippage,
    }

    # ---------------- Step 2: 登记 trial（系统写入台账） ----------------
    _log("\n" + "-" * 78)
    _log("Step 2 / 登记真实 trial（系统写入 trial_ledger.tsv）")
    _log("-" * 78)
    ledger_path = Path(args.ledger)
    ledger = TrialLedger(ledger_path)
    _log(f"  ledger exists before = {ledger.exists()}")

    total_return = float((1.0 + rets).prod() - 1.0)
    equity = (1.0 + rets).cumprod() * STARTING_CAPITAL
    run_max_dd = float((equity / equity.cummax() - 1.0).min())

    existing_ids: set[str] = set()
    if ledger.exists():
        existing_ids = set(ledger.load()["trial_id"].astype(str))
    if spec.trial_id in existing_ids:
        _log(f"  trial_id 已存在（{spec.trial_id}）—— 不重复追加（append-only 幂等）")
        trial_added = False
    else:
        rec = ledger.record_trial(
            experiment_id=spec.experiment_id,
            run_id=f"RUN-{utils.utc_now_iso()}",
            trial_id=spec.trial_id,
            trial_kind=spec.trial_kind,
            status="COMPLETED",
            method=spec.method,
            strategy_id=spec.strategy_id,
            strategy_version=spec.strategy_version,
            configuration_version=configuration_version,
            data_version=data_version,
            code_version=code_version,
            phase="RESEARCH",
            segment=Segment.IS_TRAIN,
            fast_window=spec.slot_a,
            slow_window=spec.slot_b,
            param_hash=spec.strategy_id + ":" + json.dumps(spec.params, sort_keys=True),
            eligible=True,
            is_selected=True,
            sharpe=sr_bar,
            total_return=total_return,
            max_drawdown=run_max_dd,
            source_artifact=spec.source_artifact,
            logged_at_utc=utils.utc_now_iso(),
            protocol_version=PROTOCOL_VERSION,
            evaluation_type="IN_SAMPLE",
            modification_reason=None,
        )
        trial_added = True
        _log(f"  ✅ 已登记：trial_id={rec.trial_id}")
        _log(f"     counts_toward_dsr_n = {rec.counts_toward_dsr_n}（由 §2.4 矩阵派生）")
        _log(f"     selection_opportunity = {rec.selection_opportunity}")
        _log(f"     ledger exists now = {ledger_path.is_file()}")

    summary["trial_registration"] = {
        "ledger_path": str(ledger_path),
        "ledger_created": ledger_path.is_file(),
        "trial_added_this_run": trial_added,
        "already_registered": not trial_added,
        "counts_toward_dsr_n": bool(trial_kind_spec(spec.trial_kind).counts_toward_dsr_n),
        "selection_opportunity": bool(trial_kind_spec(spec.trial_kind).is_selection_opportunity),
        "operation": trial_kind_spec(spec.trial_kind).operation,
        "reason": trial_kind_spec(spec.trial_kind).reason,
        "row_performance": {
            "sharpe_per_bar_is_train": sr_bar,
            "total_return_is_train": total_return,
            "max_drawdown_is_train": run_max_dd,
        },
    }

    # ---------------- Step 3: DSR N（去重计数） ----------------
    _log("\n" + "-" * 78)
    _log("Step 3 / DSR N —— COUNT(unique trial_id WHERE counts_toward_dsr_n==true)")
    _log("-" * 78)
    from quantlab.trials import dsr_n_from_ledger

    ninfo = dsr_n_from_ledger(ledger_path)
    for k in (
        "execution_count",
        "trial_count",
        "unique_parameter_count",
        "selection_opportunity_count",
        "dsr_n",
        "dsr_n_status",
        "counts_toward_dsr_n_true_rows",
        "counts_toward_dsr_n_unknown_rows",
    ):
        _log(f"  {k:38s} = {ninfo.get(k)}")
    _log(f"  dsr_n_source = {ninfo.get('dsr_n_source')}")
    summary["dsr_n"] = ninfo

    # 逐条列出计入 N 的 trial_id（让「N 由谁构成」可核）
    _df = ledger.load()
    contrib_rows = []
    for _, r in _df.iterrows():
        if str(r.get("counts_toward_dsr_n")).strip().lower() in ("true", "1"):
            contrib_rows.append(
                {
                    "trial_id": r.get("trial_id"),
                    "trial_kind": r.get("trial_kind"),
                    "experiment_id": r.get("experiment_id"),
                    "strategy_id": r.get("strategy_id"),
                    "sharpe_per_bar": r.get("sharpe"),
                }
            )
    summary["dsr_n_contributors"] = contrib_rows
    _log(f"  计入 N 的 trial（{len(contrib_rows)} 条）:")
    for c in contrib_rows:
        _log(f"    - {c['trial_id']}  [{c['trial_kind']}, {c['strategy_id']}]")

    # ---------------- Step 4: DSR 计算（含未折扣 PSR 对照） ----------------
    _log("\n" + "-" * 78)
    _log("Step 4 / Deflated Sharpe Ratio（BLP2014）+ 未折扣 PSR 对照")
    _log("-" * 78)

    def _run_dsr(n_trials: int, source: str) -> dict[str, Any]:
        dsr_input = DSRInput(
            observed_sharpe=make_field(
                sr_bar, f"run_dsr_wiring({spec.key} bar returns)", frequency="per_bar"
            ),
            trial_count=make_field(int(n_trials), source),
            sample_size=make_field(int(moments["n_observations"]), "IS_Train bar count"),
            skewness=make_field(
                moments["skewness"], "population_moments", estimator="population"
            ),
            kurtosis=make_field(
                moments["kurtosis_raw"], "population_moments", estimator="population"
            ),
            return_frequency=make_field(TIMEFRAME, "config"),
        )
        return deflated_sharpe_ratio(dsr_input)

    actual_n = int(ninfo["dsr_n"])
    dsr = _run_dsr(actual_n, str(ledger_path))
    _log(f"  [N = {actual_n}（实际 dsr_n）]")
    _log(f"    value  = {dsr['value']}")
    _log(f"    status = {dsr['status']}   reason = {dsr['reason']}")
    it = dsr.get("intermediate") or {}
    for k in (
        "sr_per_bar", "se_sharpe_per_bar", "e_max_z",
        "expected_max_sharpe_per_bar", "z_score",
    ):
        _log(f"    {k:34s} = {it.get(k)}")
    _log(f"    e_max_source = {it.get('expected_max_sharpe_source')}")

    # 未折扣对照：N=1 ⇒ E[max Z_1] = 0 ⇒ DSR 退化为 PSR。
    psr = _run_dsr(1, "counterfactual: N=1 (un-deflated PSR)")
    _log("\n  [N = 1（未折扣 PSR 对照）]")
    _log(f"    value  = {psr['value']}")
    psr_it = psr.get("intermediate") or {}
    _log(f"    e_max_z = {psr_it.get('e_max_z')}")
    _log(f"    z_score = {psr_it.get('z_score')}")

    dsr_v = dsr["value"]
    psr_v = psr["value"]
    deflation = (psr_v - dsr_v) if (dsr_v is not None and psr_v is not None) else None
    _log("\n  [折扣是否生效]")
    _log(f"    DSR(N={actual_n}) = {dsr_v}")
    _log(f"    PSR(N=1)    = {psr_v}")
    _log(f"    Δ = PSR − DSR = {deflation}")
    _log(f"    E[max Z_{actual_n}] = {it.get('e_max_z')}  (N=1 时为 0)")

    summary["dsr"] = {
        "value": dsr["value"],
        "status": dsr["status"],
        "reason": dsr["reason"],
        "unit": dsr["unit"],
        "method": dsr["method"],
        "formula": dsr["formula"],
        "source": dsr["source"],
        "method_version": dsr["method_version"],
        "n_observations": dsr["n_observations"],
        "inputs": dsr["inputs"],
        "intermediate": dsr["intermediate"],
        "known_approximations": dsr["known_approximations"],
    }
    summary["undelegated_psr_counterfactual"] = {
        "value": psr["value"],
        "n_trials": 1,
        "intermediate": psr["intermediate"],
        "note": (
            "N=1 ⇒ E[max Z_1] = 0 ⇒ SR* = 0 ⇒ DSR ≡ 未折扣 PSR。"
            "这是 DSR 折扣机制的**零值参照**，不是另一个策略的结果。"
        ),
    }
    summary["deflation_effect"] = {
        "dsr_n": actual_n,
        "dsr_value": dsr_v,
        "undelegated_psr_value": psr_v,
        "difference_psr_minus_dsr": deflation,
        "is_deflation_active": (deflation is not None and abs(deflation) > 0.0),
        "e_max_z_at_n": it.get("e_max_z"),
        "e_max_z_at_1": psr_it.get("e_max_z"),
        "interpretation": (
            "N=1 时 E[max Z_1]=0 ⇒ 折扣项为零，DSR 与 PSR 逐位相同（无多重检验修正）。"
            "N>=2 时 E[max Z_N]>0 ⇒ SR* > 0 ⇒ DSR 严格低于 PSR，折扣真实生效。"
        ),
    }

    # ---------------- 依据 ----------------
    summary["how_to_read"] = {
        "dsr_n_definition": DSR_N_DEFINITION,
        "dsr_n_value": ninfo.get("dsr_n"),
        "dsr_n_source": ninfo.get("dsr_n_source"),
        "trial_kind_matrix": trial_kind_matrix_documentation(),
        "pipeline": [
            f"① trial_ledger.tsv 记录每次操作（本次 = {spec.key} 的 IS_Train 参数候选 = {spec.trial_kind}）",
            "② §2.4 矩阵决定该行 counts_toward_dsr_n（T-01 = true）",
            "③ dsr_n = COUNT(unique trial_id WHERE counts_toward_dsr_n == true)",
            "④ DSR = Φ((SR_obs − E[max Z_N]·σ(SR)) / σ(SR))，N 即 ③ 的 dsr_n",
            "⑤ 对照：同一序列按 N=1 再算一次 = 未折扣 PSR；两者之差即折扣量",
        ],
        "why_not_row_count": (
            "§3.3 绝对禁止把 len(df)/窗口数/执行次数/行数/模拟次数当作 N。"
            "§3.1 的唯一合法路径是按唯一 trial_id 去重后再计数。"
        ),
    }

    # ---------------- 写出 ----------------
    out_path = outdir / "dsr_evaluation.json"
    # 协议 §21ter：DSR 接线产物可能被历史清单登记为冻结。重跑为声明性动作
    # ⇒ AUTHORIZED_CURRENT_ROUND（须当期登记佐证）。
    from quantlab import frozen_preflight as _fp

    _fp.assert_writable(out_path, intent="AUTHORIZED_CURRENT_ROUND")
    out_path.write_text(
        json.dumps(summary, indent=2, ensure_ascii=False, default=str, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    _log("\n" + "=" * 78)
    _log(f"已写出: {out_path}")
    _log("=" * 78)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
