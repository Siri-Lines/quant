"""横截面策略 IS_Train 迭代 harness —— **PIT universe 版（P18，2026-10-01）**。

⚠️ 与 ``run_cross_sectional_iteration.py``（P15 版）的关系
--------------------------------------------------------
本脚本是 P15 版的**适配性副本**，不是新功能。唯一改动：

1. universe 源：``configs/universe.yaml`` → ``configs/universe-pit.yaml``
   （P15 的 universe 被 ``reports/phase2-p15-lookahead-audit.md`` 判定存在真实
   look-ahead —— 用评估窗口终点之后的快照选币）；
2. ``EXPERIMENT_ID`` / ``RUN_TAG`` 换成本轮（P18）的新值；
3. ``DATA_VERSION`` 换成 PIT manifest 的 ``data_version``。

**保持不变（逐字一致）**：
- 270 格网格定义（3×5×3×3×2）与展开顺序（⇒ trial_id 集合可复现）；
- 唯一登记路径 :func:`_record_version`（每格必登记，无跳过分支）；
- 指标口径（per-bar Sharpe / total_return / MDD / population_moments）；
- 选择规则（只按 IS_Train per-bar Sharpe）。

本脚本的**唯一目的**：在新 universe（PIT）上迭代横截面市场中性策略的多版信号/参数，
并**把每一版都登记进 trial ledger** —— 不论它最后有没有被选中。

用户授权（P15）的硬性要求（P18 沿用）
------------------------------------
> 「agent 在 IS_Train 阶段每尝试一版参数或一种排序方式，不管最后有没有被选中，
>   都必须调用 ``record_trial`` 写入台账，``counts_toward_dsr_n`` 由协议矩阵派生，
>   不允许 agent 自己判断『这次不算数』而跳过登记。」

**实现落点**：本脚本只有一个登记路径 —— :func:`_record_version`，它对**每一次**
参数组合调用 ``ledger.record_trial(trial_kind="T-01")``。脚本**没有**任何
「跳过登记」的分支；``counts_toward_dsr_n`` 也不由本脚本决定。

明确不做
--------
- 不读 OOS（相位门在 ``utils.slice_range`` 强制，本脚本只取 ``IS_Train``）；
- 不因结果好坏调整任何判定 / 门槛（用户硬性要求）；
- 不含 funding 成本（P15 明确不做，P18 沿用）。

运行
----
    QUANT_CURRENT_ROUND_MANIFEST=phase2-p18-changed-files.json \
      ./vbt/.venv/Scripts/python.exe scripts/run_cross_sectional_iteration_pit.py \
        --outdir reports/phase2-cross-sectional-pit-is-train
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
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
    ResearchPhase,
    Segment,
    deflated_sharpe_ratio,
    make_field,
    population_moments,
)
from quantlab.strategies import cross_sectional as cs  # noqa: E402
from quantlab.trials import (  # noqa: E402
    DSR_N_DEFINITION,
    TrialKind,
    TrialLedger,
    dsr_n_from_ledger,
    param_hash,
    trial_kind_matrix_documentation,
)

TIMEFRAME: str = "1h"
STARTING_CAPITAL: float = 10000.0

#: 本轮的 Experiment ID（P18；**不复用** P15 的 EXP-20260926-01-cs-is-iter）。
EXPERIMENT_ID: str = "EXP-20261001-01-cs-is-iter-pit"

#: 协议版本（P18 登记时写入台账的 protocol_version）。
PROTOCOL_VERSION: str = "1.0.14"

#: 迭代轮次 ID（run_id 的一部分，便于把同一轮的多个 trial 归组）。
RUN_TAG: str = "RUN-20261001-cs-iter-pit"

#: universe 源（PIT）。
UNIVERSE_PATH: str = "configs/universe-pit.yaml"

#: 数据版本（PIT manifest 的 data_version）。
DATA_VERSION: str = "41e8ca7da29f95c55e22df102f7101dc305c9313ef47f86b6bae01255cf369bd"


def _log(msg: str) -> None:
    print(msg, flush=True)


# ======================================================================
# 迭代计划 —— 每一行 = **一次真实的参数候选评估**（T-01，必登记）
# ======================================================================
#
# 网格与 P15 **逐字一致**（见 run_cross_sectional_iteration.py 的注释）。
# ⚠️ 本列表**只增不改**（append-only 精神）：已跑过的组合不得删除。


@dataclass(frozen=True)
class IterationSpec:
    """一次参数候选评估的描述（= 一行 trial）。"""

    round_no: int
    idea: str
    params: cs.CrossSectionalParams

    @property
    def trial_id(self) -> str:
        """trial_id 由 experiment + 全部参数派生（唯一、可复现）。"""
        p = self.params.to_dict()
        key = (
            f"{p['signal_family']}-w{p['ranking_window']}-"
            f"q{p['n_quantiles']}-r{p['rebalance_frequency']}-{p['weighting']}"
        )
        return f"{EXPERIMENT_ID}::is-train::{key}"


#: **完整迭代网格**（= IS_Train 上实际尝试的全部参数组合）。3*5*3*3*2 = 270。
_GRID_SIGNAL_FAMILIES: tuple[str, ...] = ("momentum", "vol_adjusted_momentum", "reversal")
_GRID_WINDOWS: tuple[int, ...] = (24, 72, 168, 336, 720)
_GRID_QUANTILES: tuple[int, ...] = (2, 4, 8)
_GRID_REBALANCE: tuple[int, ...] = (168, 336, 720)
_GRID_WEIGHTING: tuple[str, ...] = ("equal_weight", "inverse_vol")


def _round_of(params: cs.CrossSectionalParams) -> int:
    """把一格映射到「迭代轮次」标签（仅用于报告分组，不影响登记）。"""
    if params.signal_family == "vol_adjusted_momentum":
        return 3
    if params.signal_family == "reversal":
        return 4
    if params.rebalance_frequency == 720:
        return 7
    if params.n_quantiles != 4:
        return 5
    if params.weighting != "equal_weight":
        return 6
    if params.ranking_window <= 72:
        return 1
    return 2


def _idea_of(params: cs.CrossSectionalParams) -> str:
    return (
        f"{params.signal_family} 回看{params.ranking_window}h "
        f"{params.n_quantiles}分组 {params.rebalance_frequency}h调仓 {params.weighting}"
    )


def _build_plan() -> tuple[IterationSpec, ...]:
    """按固定顺序展开完整网格（顺序稳定 ⇒ trial_id 集合可复现）。"""
    out: list[IterationSpec] = []
    for fam in _GRID_SIGNAL_FAMILIES:
        for win in _GRID_WINDOWS:
            for q in _GRID_QUANTILES:
                for reb in _GRID_REBALANCE:
                    for wt in _GRID_WEIGHTING:
                        p = cs.CrossSectionalParams(
                            signal_family=fam,
                            ranking_window=win,
                            n_quantiles=q,
                            rebalance_frequency=reb,
                            weighting=wt,
                        )
                        out.append(
                            IterationSpec(round_no=_round_of(p), idea=_idea_of(p), params=p)
                        )
    return tuple(out)


#: 完整迭代计划（270 格）。**只增不改**。
ITERATION_PLAN: tuple[IterationSpec, ...] = _build_plan()

#: 生产环境下的健全性断言：网格维度的笛卡尔积必须完整。
assert len(ITERATION_PLAN) == (
    len(_GRID_SIGNAL_FAMILIES)
    * len(_GRID_WINDOWS)
    * len(_GRID_QUANTILES)
    * len(_GRID_REBALANCE)
    * len(_GRID_WEIGHTING)
), "网格展开不完整 —— 迭代计划与实际尝试不一致"


# ======================================================================
# 数据与指标
# ======================================================================


def _load_basket_close(
    symbols: list[str], config: dict[str, Any], segment: str
) -> pd.DataFrame:
    """读取一篮子标的在给定**段**上的 close（宽表），全部过相位门。"""
    rng = utils.declared_segment_range(segment)
    series: dict[str, pd.Series] = {}
    for sym in symbols:
        df = utils.load_raw(sym, TIMEFRAME, config, columns=["close"])
        s = utils.slice_range(
            df["close"].astype("float64"),
            rng,
            phase=ResearchPhase.RESEARCH,
            purpose=f"run_cross_sectional_iteration_pit({segment!r},{sym})",
        )
        series[sym] = s
    wide = pd.DataFrame(series)
    ref = None
    for sym, s in series.items():
        if ref is None:
            ref = s
        elif not s.index.equals(ref.index):
            raise ValueError(
                f"标的 {sym} 的观测段与 {next(iter(series))} 未对齐 —— "
                "横截面要求同一时间栅格（拒绝取交集）"
            )
    return wide


def _per_bar_sharpe(rets: pd.Series) -> float:
    """逐 bar Sharpe（不年化；DSR 输入声明 frequency=per_bar）。"""
    a = pd.to_numeric(rets, errors="coerce").to_numpy(dtype="float64")
    sd = float(np.std(a, ddof=1)) if a.size > 1 else 0.0
    if not np.isfinite(sd) or sd <= 0.0:
        raise ValueError("零波动 —— 无法计算 per-bar Sharpe")
    return float(np.mean(a) / sd)


def _evaluate_version(
    close_wide: pd.DataFrame,
    params: cs.CrossSectionalParams,
    *,
    fees: float,
    slippage: float,
) -> dict[str, Any]:
    """在 IS_Train 上评估一版参数，返回指标 + DSR 输入。"""
    eq, w, meta = cs.build_equity_for_segment(
        close_wide,
        params,
        starting_capital=STARTING_CAPITAL,
        fees=fees,
        slippage=slippage,
    )
    rets = cs.bar_returns(
        close_wide, cs.build_target_weights(close_wide, params), fees=fees, slippage=slippage
    )
    sr_bar = _per_bar_sharpe(rets)
    total_return = float(eq.iloc[-1] / STARTING_CAPITAL - 1.0)
    mdd = float((eq / eq.cummax() - 1.0).min())
    moments = population_moments(rets)
    return {
        "params": params.to_dict(),
        "equity_meta": meta,
        "per_bar_sharpe": sr_bar,
        "total_return": total_return,
        "max_drawdown": mdd,
        "n_observations": int(moments["n_observations"]),
        "skewness": float(moments["skewness"]),
        "kurtosis_raw": float(moments["kurtosis_raw"]),
        "bar_returns": rets,
    }


# ======================================================================
# 登记（**唯一路径** —— 每一版必登记，无跳过分支）
# ======================================================================


def _record_version(
    ledger: TrialLedger,
    spec: IterationSpec,
    metrics: dict[str, Any],
    *,
    configuration_version: str,
    data_version: str,
    code_version: str,
    universe_ref: str,
    universe_hash: str | None,
    universe_size: int,
) -> tuple[bool, dict[str, Any]]:
    """登记**一版**参数候选评估（T-01）。本脚本唯一的登记路径。"""
    existing = set()
    if ledger.exists():
        existing = set(ledger.load()["trial_id"].astype(str))

    p = spec.params.to_dict()
    if spec.trial_id in existing:
        return False, {"trial_id": spec.trial_id, "already_registered": True}

    params_payload = json.dumps(p, sort_keys=True)
    params_hash = param_hash(p)

    rec = ledger.record_trial(
        experiment_id=EXPERIMENT_ID,
        run_id=RUN_TAG,
        trial_id=spec.trial_id,
        trial_kind=TrialKind.T01_SINGLE_IS_BACKTEST.value,
        status="COMPLETED",
        method="cross_sectional",
        strategy_id=cs.STRATEGY_ID,
        strategy_version=cs.STRATEGY_VERSION,
        configuration_version=configuration_version,
        data_version=data_version,
        code_version=code_version,
        phase="RESEARCH",
        segment=Segment.IS_TRAIN,
        param_hash=params_hash,
        params_json=params_payload,
        ranking_window=int(p["ranking_window"]),
        n_quantiles=int(p["n_quantiles"]),
        rebalance_frequency=str(p["rebalance_frequency"]),
        weighting=str(p["weighting"]),
        universe_ref=universe_ref,
        universe_hash=universe_hash,
        universe_size=universe_size,
        eligible=True,
        is_selected=False,
        sharpe=float(metrics["per_bar_sharpe"]),
        total_return=float(metrics["total_return"]),
        max_drawdown=float(metrics["max_drawdown"]),
        logged_at_utc=utils.utc_now_iso(),
        protocol_version=PROTOCOL_VERSION,
        evaluation_type="IN_SAMPLE",
        modification_reason=None,
    )
    return True, {
        "trial_id": rec.trial_id,
        "counts_toward_dsr_n": rec.counts_toward_dsr_n,
        "selection_opportunity": rec.selection_opportunity,
        "already_registered": False,
    }


def _universe_info() -> dict[str, Any]:
    """读取 PIT universe 的引用与内容指纹（横截面台账列）。"""
    up = _ROOT / UNIVERSE_PATH
    uni = utils.load_universe(up) if up.is_file() else {}
    syms = utils.universe_symbols(uni) if uni else []
    return {
        "universe_ref": UNIVERSE_PATH,
        "universe_hash": utils.sha256_file(up) if up.is_file() else None,
        "universe_size": len(syms),
        "symbols": syms,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="横截面策略 IS_Train 迭代 harness（PIT universe 版）")
    ap.add_argument(
        "--outdir", default="reports/phase2-cross-sectional-pit-is-train"
    )
    ap.add_argument("--ledger", default=str(_ROOT / "experiments" / "trial_ledger.tsv"))
    ap.add_argument(
        "--dry-run", action="store_true", help="只评估，不写台账（仅用于本地调试）"
    )
    args = ap.parse_args()

    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)

    config = utils.load_config()
    fees = float(config.get("costs", {}).get("fees", 0.0))
    slippage = float(config.get("costs", {}).get("slippage", 0.0))
    configuration_version = utils.load_split_config().get("config_version", "UNSPECIFIED")
    data_version = DATA_VERSION
    code_version = versioning.code_version_hash()
    uni = _universe_info()

    _log("=" * 78)
    _log("横截面策略 IS_Train 迭代（P18 / PIT universe）—— 每一版必登记")
    _log("=" * 78)
    _log(f"experiment_id = {EXPERIMENT_ID}")
    _log(f"strategy_id   = {cs.STRATEGY_ID}  version = {cs.STRATEGY_VERSION}")
    _log(f"universe      = {uni['universe_size']} 标的  ref={uni['universe_ref']}  "
         f"hash = {str(uni['universe_hash'])[:16]}")
    _log(f"costs         = fees={fees} slippage={slippage}  (无 funding)")
    _log(f"iterations    = {len(ITERATION_PLAN)} 版")

    summary: dict[str, Any] = {
        "phase": "P18-cross-sectional-pit-is-train",
        "experiment_id": EXPERIMENT_ID,
        "strategy_id": cs.STRATEGY_ID,
        "strategy_version": cs.STRATEGY_VERSION,
        "universe": uni,
        "costs": {"fees": fees, "slippage": slippage, "funding": None},
        "code_version": code_version,
        "configuration_version": configuration_version,
        "data_version": data_version,
        "n_versions_planned": len(ITERATION_PLAN),
        "versions": [],
    }

    # ---------------- 取数（只取 IS_Train —— 相位门强制） ----------------
    _log("\n[data] 读取 IS_Train 一篮子 close ...")
    close_wide = _load_basket_close(uni["symbols"], config, Segment.IS_TRAIN)
    _log(
        f"  IS_Train 宽表: {close_wide.shape[0]} bars x {close_wide.shape[1]} symbols  "
        f"span {close_wide.index[0]} -> {close_wide.index[-1]}"
    )
    summary["is_train_shape"] = [int(close_wide.shape[0]), int(close_wide.shape[1])]

    ledger_path = Path(args.ledger)
    ledger = TrialLedger(ledger_path)
    pre_n = dsr_n_from_ledger(ledger_path)
    _log(f"\n[ledger] 迭代前 dsr_n = {pre_n.get('dsr_n')} "
         f"(execution={pre_n.get('execution_count')})")

    # ---------------- 逐版评估 + 登记 ----------------
    _log("\n" + "-" * 78)
    _log("逐版评估并登记（**每版都登记**，包括不被选中的）")
    _log("-" * 78)
    for spec in ITERATION_PLAN:
        m = _evaluate_version(close_wide, spec.params, fees=fees, slippage=slippage)
        if args.dry_run:
            added, info = False, {"trial_id": spec.trial_id, "dry_run": True}
        else:
            added, info = _record_version(
                ledger,
                spec,
                m,
                configuration_version=configuration_version,
                data_version=data_version,
                code_version=code_version,
                universe_ref=uni["universe_ref"],
                universe_hash=uni["universe_hash"],
                universe_size=uni["universe_size"],
            )
        rec = {
            "round_no": spec.round_no,
            "idea": spec.idea,
            "trial_id": spec.trial_id,
            "params": m["params"],
            "per_bar_sharpe": m["per_bar_sharpe"],
            "total_return": m["total_return"],
            "max_drawdown": m["max_drawdown"],
            "n_observations": m["n_observations"],
            "equity_meta": m["equity_meta"],
            "registered": added,
            "registration": info,
        }
        summary["versions"].append(rec)
        _log(
            f"  R{spec.round_no} {spec.idea[:44]:44s} "
            f"sr={m['per_bar_sharpe']:+.5f} ret={m['total_return']:+.4f} "
            f"mdd={m['max_drawdown']:+.4f}  "
            f"{'✅登记' if added else '·已存在/dry'}"
        )

    # ---------------- 选择冻结版（仅按 IS_Train Sharpe —— 不看 OOS） ----------
    _log("\n" + "-" * 78)
    _log("选择冻结版（排序键 = IS_Train per-bar Sharpe；OOS 未读）")
    _log("-" * 78)
    ranked = sorted(
        summary["versions"], key=lambda r: r["per_bar_sharpe"], reverse=True
    )
    selected = ranked[0]
    _log(f"  选定 = {selected['trial_id']}")
    _log(f"  params = {selected['params']}")
    _log(f"  IS_Train sr = {selected['per_bar_sharpe']:+.5f}  ret = {selected['total_return']:+.4f}")
    summary["selection"] = {
        "criterion": "IS_Train per-bar Sharpe（最大）—— 唯一排序键",
        "selected_trial_id": selected["trial_id"],
        "selected_params": selected["params"],
        "selected_per_bar_sharpe": selected["per_bar_sharpe"],
        "note": "选择只用 IS_Train；OOS 在本轮从未被读取。",
    }
    summary["ranking"] = [
        {"trial_id": r["trial_id"], "per_bar_sharpe": r["per_bar_sharpe"]}
        for r in ranked
    ]

    # ---------------- dsr_n 变化 ----------------
    _log("\n" + "-" * 78)
    _log("DSR N —— COUNT(unique trial_id WHERE counts_toward_dsr_n==true)")
    _log("-" * 78)
    post_n = dsr_n_from_ledger(ledger_path) if not args.dry_run else pre_n
    for k in (
        "execution_count", "trial_count", "unique_parameter_count",
        "selection_opportunity_count", "dsr_n", "dsr_n_status",
        "counts_toward_dsr_n_true_rows", "counts_toward_dsr_n_unknown_rows",
    ):
        _log(f"  {k:38s} = {post_n.get(k)}")
    summary["dsr_n_before"] = pre_n
    summary["dsr_n_after"] = post_n
    summary["grid_size_this_round"] = len(ITERATION_PLAN)
    summary["dsr_n_expected"] = int(pre_n.get("dsr_n") or 0) + len(ITERATION_PLAN)
    summary["dsr_n_contributors"] = _contributors(ledger) if not args.dry_run else []

    # ---------------- 依据 ----------------
    summary["how_to_read"] = {
        "dsr_n_definition": DSR_N_DEFINITION,
        "trial_kind_matrix": trial_kind_matrix_documentation(),
        "registration_rule": (
            "ITERATION_PLAN 中每一行都是一次真实参数候选评估（T-01）。"
            "record_trial 从 §2.4 矩阵派生 counts_toward_dsr_n=true；"
            "脚本没有跳过登记的分支 —— 「这次算不算数」不由 agent 判断。"
        ),
    }

    out_path = outdir / "is_train_iteration_summary.json"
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


def _contributors(ledger: TrialLedger) -> list[dict[str, Any]]:
    """列出计入 N 的 trial（让「N 由谁构成」可核）。"""
    df = ledger.load()
    out = []
    for _, r in df.iterrows():
        if str(r.get("counts_toward_dsr_n")).strip().lower() in ("true", "1"):
            out.append(
                {
                    "trial_id": r.get("trial_id"),
                    "trial_kind": r.get("trial_kind"),
                    "experiment_id": r.get("experiment_id"),
                    "strategy_id": r.get("strategy_id"),
                    "sharpe": r.get("sharpe"),
                }
            )
    return out


def _sanitize(obj: Any) -> Any:
    """把 DataFrame / numpy 类型转成可 JSON 序列化的对象，并把非有限值记 null。"""
    if isinstance(obj, dict):
        return {k: _sanitize(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_sanitize(v) for v in obj]
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating,)):
        f = float(obj)
        return f if np.isfinite(f) else None
    if isinstance(obj, float):
        return obj if np.isfinite(obj) else None
    return obj


if __name__ == "__main__":
    raise SystemExit(main())
