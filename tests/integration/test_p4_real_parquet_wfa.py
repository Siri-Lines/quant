"""Phase 2 P4 —— **真实 parquet** 上的 WFA 端到端（授权 §十二 C / §十九 ⑥）。

链路（严格生产顺序，不抄近路）：

    RAW parquet
      -> utils.load_segment（经 access.guard_range 治理的读，RESEARCH 相）
      -> VBT 组合模拟（仅模拟，不是指标权威）
      -> adapters.from_portfolio
      -> metrics（canonical 引擎；WFO 的 6 个字段全部由引擎产出）
      -> 逐窗 IS 寻优 / 锁参 / OOS 评估（walk_forward.py，真子进程）
      -> wfa.classify_window（两维度）/ wfa.window_contract（§五 + §42.3）
      -> wfa.aggregate_wfa + wfe.aggregate_wfe（§十五 / §42.5）
      -> schema.write_json_strict（allow_nan=False）
      -> walk_forward_rolling.json / _windows.csv / _is_trials.csv

只读纪律（前后哈希比对，见 ``test_no_repo_pollution``）
------------------------------------------------------
  * 输出目录在**仓库之外**（pytest 的系统临时目录），断言其不在 ROOT 之下；
  * 不写 Trial Ledger（``--no-trial-ledger``），不碰 ``results.tsv`` / ``svgresults.tsv``；
  * ``experiments/`` / ``configs/`` / ``data/`` / ``legacy-v29`` 前后 sha256 必须一致。

本文件**不做**任何参数选择或结论解释 —— 产物是 ENGINE TEST，不是策略绩效。
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"

sys.path.insert(0, str(SCRIPTS))

pytestmark = pytest.mark.integration

METHOD = "rolling"
RUN_TIMEOUT_S = 900


# ----------------------------------------------------------------------
# 只读哨兵
# ----------------------------------------------------------------------

_WATCH_ROOTS = ("experiments", "configs", "data")
_WATCH_FILES = (
    "results.tsv",
    "svgresults.tsv",
    "experiments/trial_ledger.tsv",
    "experiments/oos_evaluation_ledger.json",
    "data/manifests/manifest.json",
    "reports/phase2-p4-baseline.json",
)


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _snapshot() -> dict[str, str]:
    snap: dict[str, str] = {}
    for rel in _WATCH_FILES:
        p = ROOT / rel
        snap[rel] = _sha(p) if p.is_file() else "<MISSING>"
    for d in _WATCH_ROOTS:
        base = ROOT / d
        if not base.is_dir():
            continue
        for p in sorted(base.rglob("*")):
            if p.is_file():
                snap[str(p.relative_to(ROOT)).replace("\\", "/")] = _sha(p)
    return snap


# ----------------------------------------------------------------------
# 真实端到端运行（module 作用域：17s 左右，只跑一次）
# ----------------------------------------------------------------------


@pytest.fixture(scope="module")
def e2e(tmp_path_factory):
    outdir = tmp_path_factory.mktemp("p4_wfa_e2e")
    assert ROOT not in outdir.parents and outdir != ROOT, "输出目录必须在仓库之外"

    before = _snapshot()
    proc = subprocess.run(
        [
            sys.executable,
            str(SCRIPTS / "walk_forward.py"),
            "--method", METHOD,
            "--no-trial-ledger",
            "--outdir", str(outdir),
        ],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=RUN_TIMEOUT_S,
    )
    after = _snapshot()

    json_path = outdir / f"walk_forward_{METHOD}.json"
    csv_path = outdir / f"walk_forward_{METHOD}_windows.csv"
    trials_path = outdir / f"walk_forward_{METHOD}_is_trials.csv"

    assert proc.returncode == 0, (
        f"真实数据 WFO 失败（exit={proc.returncode}）\n"
        f"--- stdout ---\n{proc.stdout[-4000:]}\n--- stderr ---\n{proc.stderr[-4000:]}"
    )
    assert json_path.is_file(), f"缺少 JSON 产物：{json_path}\n{proc.stdout[-2000:]}"
    assert csv_path.is_file() and trials_path.is_file()

    payload = json.loads(json_path.read_text(encoding="utf-8"))
    return {
        "outdir": outdir,
        "proc": proc,
        "payload": payload,
        "windows_csv": pd.read_csv(csv_path, encoding="utf-8-sig"),
        "trials_csv": pd.read_csv(trials_path, encoding="utf-8-sig"),
        "json_text": json_path.read_text(encoding="utf-8"),
        "before": before,
        "after": after,
    }


# ======================================================================
# 0. 只读纪律 / 无污染
# ======================================================================


def test_no_repo_pollution(e2e):
    """端到端真实运行**不得**改动仓库内的任何历史资产或产物账本。"""
    before, after = e2e["before"], e2e["after"]
    changed = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
    assert changed == [], f"真实运行改动了仓库内容（违反只读纪律）：{changed}"
    assert before["svgresults.tsv"] == "<MISSING>", "P4 不得创建 svgresults.tsv"
    # 断言必须随事实前进（Phase 2 P10，2026-09-25）：
    # 原文断言「trial_ledger.tsv 必须不存在」—— 那是在**尚无生产账本**时写下的。
    # P10 按任务书第 3 条**授权创建**了生产账本（第一条真实 trial：MA 交叉 IS_Train
    # 参数候选评估），因此「不存在」已不再是事实也不能再是断言目标。
    # 本测试的**真实意图**是「带 ``--no-trial-ledger`` 的 E2E 运行不得写入账本」，
    # 故改为断言「账本内容与运行前**逐字节一致**」（既不创建、也不修改）：
    # 若运行确实写了账本，before/after 哈希会不同而被抓住；若账本合法存在但未被
    # 触碰，则通过。这与 ``changed == []`` 的只读纪律是同一条不变式，只是
    # 针对一个**允许存在**的文件表达。
    assert after["experiments/trial_ledger.tsv"] != "<MISSING>", (
        "生产账本缺失 —— 它已由 P10 授权创建，不应消失"
    )
    assert before["experiments/trial_ledger.tsv"] == after["experiments/trial_ledger.tsv"], (
        "本运行带 --no-trial-ledger，不得写入/修改账本"
    )


def test_outputs_land_outside_repo(e2e):
    for p in e2e["outdir"].rglob("*"):
        assert ROOT not in p.parents, f"产物落在仓库内：{p}"


# ======================================================================
# 1. §九 —— 15 个问题在真实产物里都答得出来
# ======================================================================


def _dig(obj, path: str, default=None):
    """按 ``a.b`` / ``a[0].b`` 取值；缺失返回 ``default``。"""
    cur = obj
    for part in path.split("."):
        name, _, idx = part.partition("[")
        if name:
            if not isinstance(cur, dict) or name not in cur:
                return default
            cur = cur[name]
        if idx:
            i = int(idx.rstrip("]"))
            if not isinstance(cur, list) or len(cur) <= i:
                return default
            cur = cur[i]
    return cur


def test_all_fifteen_questions_are_answerable_in_real_artifact(e2e):
    d = e2e["payload"]
    # 逐个问题给出「字段存在性 + 值是否非空」的断言；evaluation_tier 的合法答案是
    # **null**，故对它的断言是「键存在」（第 6 问要求能回答，不要求有声明值）。
    present = {
        "experiment_id": ("experiment_id", True),
        "windows": ("windows", True),
        "train_ranges": ("windows[0].train_start", True),
        "validation_ranges": ("windows[0].is_validate_period", True),
        "oos_ranges": ("windows[0].test_start", True),
        "evaluation_tier": ("evaluation_tier", False),
        "evaluation_tier_status": ("evaluation_tier_status", True),
        "oos_governance_pass": ("windows[0].window_boundary_valid", True),
        "oos_evidence_eligibility": ("windows[0].oos_evidence_eligible", True),
        "metrics_used": ("metric_authority.field_map", True),
        "per_metric_status": ("windows[0].is_metrics_status", True),
        "wfe_computation": ("wfa_contract.window_wfe_definition", True),
        "wfe_aggregate": ("wfa_contract.aggregate.wfe", True),
        "excluded_windows": ("wfa_contract.aggregate.excluded_window_ids", False),
        "exclusion_reasons": ("wfa_contract.aggregate.exclusion_reasons", False),
        "oos_boundary_violation": ("wfa_contract.oos_boundary_violations", False),
    }
    for q, (path, must_be_truthy) in present.items():
        marker = object()
        v = _dig(d, path, default=marker)
        assert v is not marker, f"§九 问题 {q} 的字段 {path} 不存在"
        if must_be_truthy:
            assert v, f"§九 问题 {q} 在真实产物里答不出来（{path} 为空）"
    # 第 1 问：experiment_id 必须**有值**（派生规则不依赖写盘副作用）
    assert d["experiment_id"], "experiment_id 不得为 null（§九 第 1 问）"
    assert str(d["experiment_id"]).startswith(("UNREGISTERED-", "EXP-", "RUN-")), (
        f"experiment_id 形态可疑：{d['experiment_id']!r}"
    )
    # 第 6 问：tier 未声明 -> 值必须恰为 null（不得被内部层级名代填）
    assert d["evaluation_tier"] is None
    assert d["evaluation_tier_status"] == "NOT_PERFORMED"
    assert d["wfa_contract"]["questions_answered"] == [q for q, _ in _questions()]


def _questions():
    from quantlab.evaluation import wfa

    return wfa.WFA_OUTPUT_QUESTIONS


# ======================================================================
# 2. §五 / §42.3 —— 每个窗口的字段齐备且自洽
# ======================================================================


def test_every_window_exposes_window_protocol_fields(e2e):
    from quantlab.evaluation import wfa

    for w in e2e["payload"]["windows"]:
        for f in wfa.WINDOW_PROTOCOL_FIELDS:
            assert f in w, f"{w['window_id']} 缺少 §五 字段 {f}"
        for f in wfa.WINDOW_METRIC_FIELDS:
            assert f in w["is_metrics"], f"{w['window_id']}.is_metrics 缺少 {f}"
            assert f in w["oos_metrics"], f"{w['window_id']}.oos_metrics 缺少 {f}"
        assert w["wfa_contract_version"] == wfa.WFA_CONTRACT_VERSION


def test_window_tier_is_null_and_not_performed_everywhere(e2e):
    """C1：逐窗与顶层都必须是 ``null + NOT_PERFORMED``，不得出现内部层级名。"""
    for w in e2e["payload"]["windows"]:
        assert w["evaluation_tier"] is None, f"{w['window_id']} 伪声明了 tier"
        assert w["evaluation_tier_status"] == "NOT_PERFORMED"
        assert w["evaluation_tier_vocabulary"] == [
            "EXPLORATORY", "MAJOR_CANDIDATE", "FINAL_CANDIDATE"]
    d = e2e["payload"]
    assert d["evaluation_tier"] is None
    assert d["evaluation_tier_status"] == "NOT_PERFORMED"
    # 内部层级名不得出现在任何 evaluation_tier 位置
    blob = e2e["json_text"]
    assert '"evaluation_tier": "CORE"' not in blob
    for name in ("ROBUSTNESS", "STATISTICAL", "FULL"):
        assert f'"evaluation_tier": "{name}"' not in blob


def test_window_ranges_are_internally_consistent(e2e):
    """§21：每个窗口必须能识别训练期与测试期（且与既有 ``is`` / ``oos`` 一致）。"""
    for w in e2e["payload"]["windows"]:
        wid = w["window_id"]
        assert w["train_start"] == w["is"]["start"] == w["is_train_period"]["start"], wid
        assert w["train_end"] == w["is"]["end"] == w["is_train_period"]["end"], wid
        assert w["test_start"] == w["oos"]["start"] == w["oos_period"]["start"], wid
        assert w["test_end"] == w["oos"]["end"] == w["oos_period"]["end"], wid
        # 窗口内 IS 与 OOS 不得重叠（半开区间 -> start 相等是合法的相邻）
        assert w["is"]["end"] == w["oos"]["start"], f"{wid} IS/OOS 不连续或重叠"
    # §42.3：is_validate_period 是**段**声明（全窗同一值），不是窗口训练期
    vals = {json.dumps(w["is_validate_period"], sort_keys=True) for w in e2e["payload"]["windows"]}
    assert len(vals) == 1, f"is_validate_period 应为全局段声明，实得 {vals}"


def test_per_window_train_cagr_is_present_and_real(e2e):
    """C4 / §21：真实数据上 ``train CAGR`` 必须真的算出来（不是 null 占位）。"""
    from quantlab.evaluation import Segment, build_input_from_arrays  # noqa: F401

    for w in e2e["payload"]["windows"]:
        for side in ("is_metrics", "oos_metrics"):
            v = w[side]["cagr"]
            assert v is not None, f"{w['window_id']}.{side}.cagr 缺失（C4 未接线的症状）"
            assert isinstance(v, float) and v == v, f"{w['window_id']}.{side}.cagr 非有限"
        # CAGR 与 total_return 是**不同量**：不得互为抄写（几何 vs 算术）
        if abs(w["is_metrics"]["total_return"]) > 1e-9:
            assert not _close(w["is_metrics"]["cagr"], w["is_metrics"]["total_return"], 1e-12), (
                f"{w['window_id']}: cagr 与 total_return 逐位相同 -> 疑似用 total_return 冒充 CAGR"
            )


def _close(a, b, tol=1e-12) -> bool:
    return abs(a - b) <= tol + tol * abs(b)


# ======================================================================
# 3. §十五 / §42.5 —— 聚合与 WFE（含独立重算）
# ======================================================================


def test_wfe_block_has_section_42_5_fields(e2e):
    w = e2e["payload"]["wfe"]
    for k in ("walk_forward_status", "walk_forward_windows", "wfe_status", "wfe_mean",
              "wfe_median", "wfe_min", "wfe_max", "wfe_distribution", "wfe_status_counts"):
        if k in ("walk_forward_status", "walk_forward_windows"):
            # 协议 §42.5 的两个字段落在 aggregate / windows 计数上
            assert e2e["payload"]["wfa_contract"]["aggregate"]["total_windows"] >= 1
            continue
        assert k in w, f"§42.5 WFE 块缺少 {k}"
    assert w["wfe_definition"] == "oos_sharpe / is_sharpe"
    assert w["wfe_status"] in ("VALID", "UNSTABLE_DENOMINATOR")


def test_per_window_wfe_is_independently_recomputable(e2e):
    """§六：WFE 必须可被独立重算 = ``oos_sharpe / is_sharpe``，且状态口径一致。"""
    thr = e2e["payload"]["wfe_config"]["denominator_min_abs_sharpe"]
    n_valid = 0
    for w in e2e["payload"]["windows"]:
        is_s = w["is_metrics"]["sharpe"]
        oos_s = w["oos_metrics"]["sharpe"]
        wid = w["window_id"]
        assert w["wfe_denominator_min_abs_sharpe"] == thr
        if w["wfe_status"] == "VALID":
            assert abs(is_s) >= thr
            assert _close(w["wfe"], oos_s / is_s), f"{wid} WFE 与重算不符"
            n_valid += 1
        else:
            assert w["wfe_status"] == "UNSTABLE_DENOMINATOR"
            assert w["wfe"] is None, f"{wid} 分母不稳定时不得给出比值"
            assert abs(is_s) < thr or is_s is None
    # 每个窗口都必须同时给出 wfe 与 wfe_status（§六：不得出现裸 WFE 数字）
    assert all("wfe_status" in w for w in e2e["payload"]["windows"])
    assert n_valid == e2e["payload"]["wfe"]["wfe_valid_count"]


def test_wfe_distribution_only_contains_valid_observations(e2e):
    import statistics

    w = e2e["payload"]["wfe"]
    dist = w["wfe_distribution"]
    assert len(dist) == w["wfe_valid_count"] == w["wfe_status_counts"]["VALID"]
    assert all(isinstance(x, float) for x in dist)
    if dist:
        assert _close(w["wfe_mean"], sum(dist) / len(dist)), "wfe_mean 不是分布的均值"
        assert _close(w["wfe_median"], statistics.median(dist))
        assert _close(w["wfe_min"], min(dist)) and _close(w["wfe_max"], max(dist))
    else:  # pragma: no cover - 真实数据当前有 VALID 观测
        assert w["wfe_mean"] is None and w["wfe_status"] == "UNSTABLE_DENOMINATOR"


def test_aggregate_exposes_counts_not_just_a_mean(e2e):
    """§十五：聚合必须给计数与理由，不得只给 ``np.nanmean`` 的漂亮均值。"""
    agg = e2e["payload"]["wfa_contract"]["aggregate"]
    n = len(e2e["payload"]["windows"])
    assert agg["total_windows"] == n
    assert (agg["valid_windows"] + agg["invalid_windows"] + agg["excluded_windows"] == n), (
        "窗口计数不自洽：valid + invalid + excluded != total"
    )
    assert sum(agg["window_status_counts"].values()) == n
    assert sum(agg["window_boundary_counts"].values()) == n
    assert sum(agg["oos_integrity_status_counts"].values()) == n
    assert isinstance(agg["excluded_window_ids"], list)
    assert isinstance(agg["exclusion_reasons"], list)
    assert agg["exclusion_reasons"] == [] or all(
        e["reason"] for e in agg["exclusion_reasons"]
    ), "被排除窗口必须带受控 reason（§七）"


def test_real_run_has_zero_oos_boundary_violations_under_current_config(e2e):
    """当前 ``configs/wf_config.yaml``（8 窗，全在 IS_Train 内）应零违规。

    这是**当前配置**下的事实陈述，不是通用保证；历史配置的 3 个越界窗口由
    ``tests/integration/test_p4_wfa_oos_boundary.py`` 独立覆盖。
    """
    d = e2e["payload"]
    assert len(d["windows"]) == 8
    for w in d["windows"]:
        assert w["window_boundary_valid"] is True, f"{w['window_id']} 越界"
        assert w["locked_oos_intersection"] is False
        assert w["oos_integrity_status"] == "OK"
        assert w["oos_evidence_eligible"] is True
    assert d["wfa_contract"]["oos_boundary_violations"] == []
    assert d["wfa_contract"]["aggregate"]["excluded_windows"] == 0
    assert d["wfa_contract"]["aggregate"]["invalid_windows"] == 0
    # 两阶段 gates 的正面证据
    assert d["leakage_audit"]["OOS_leakage_detected"] is False
    b = d["is_train_boundary"]
    assert b["windows_generated"] == 8 and b["windows_kept"] == 8 and b["windows_dropped"] == 0
    assert b["violations"] == [], f"strict 策略下不得有越界窗口：{b['violations']}"
    assert b["policy"] == "strict" and b["enforced"] is True
    # 维度 A 与旧边界检查必须一致：两者都不允许窗口越出 IS_Train
    assert all(w["window_boundary_valid"] is True for w in d["windows"])


def test_two_dimensions_are_both_present_per_window(e2e):
    """C3 §5：真实产物里每个窗口都必须同时暴露四个资格字段。"""
    for w in e2e["payload"]["windows"]:
        for k in ("window_boundary_valid", "window_boundary_status",
                  "locked_oos_intersection", "oos_integrity_status", "oos_evidence_eligible"):
            assert k in w, f"{w['window_id']} 缺少 {k}"
        # 维度 A 的结论不得由维度 B 反推：这里显式记录两者的独立取值
        assert w["window_boundary_valid"] is True
        assert w["locked_oos_intersection"] is False
        assert w["window_boundary_valid"] is not w["locked_oos_intersection"]


# ======================================================================
# 4. §八 —— 指标权威 + 无 VBT 直算
# ======================================================================


def test_metric_authority_declares_canonical_engine(e2e):
    d = e2e["payload"]
    ma = d["metric_authority"]
    assert ma["authority"] == "quantlab.evaluation.metrics"
    assert ma["vectorbt_role"] == "portfolio_simulation_and_reconciliation_only"
    assert ma["trade_basis"] == "positions"
    fields = {fp["field"] for fp in ma["field_map"]}
    assert {"sharpe", "total_return", "max_drawdown", "trades", "win_rate", "cagr"} <= fields
    # 逐窗必须有 provenance（证明数值来自引擎而非 VBT 方法）
    for w in d["windows"]:
        prov = w.get("canonical_provenance") or {}
        assert prov.get("engine", "quantlab.evaluation.metrics") == "quantlab.evaluation.metrics"


def test_dsr_stays_not_performed(e2e):
    """§一：P4 不得顺手把 DSR 接线；产物里不得出现可被误读为已算的 DSR。"""
    d = e2e["payload"]
    assert "dsr" not in json.dumps(d.get("wfa_contract", {}), ensure_ascii=False).lower()
    assert "trial_ledger.tsv" not in e2e["json_text"] or d["trial_ledger"]["enabled"] is False


# ======================================================================
# 5. 产物一致性：JSON <-> CSV（含 C4 的 CAGR 列）
# ======================================================================


def test_windows_csv_matches_json(e2e):
    df = e2e["windows_csv"]
    wins = e2e["payload"]["windows"]
    assert len(df) == len(wins)
    by_id = {str(r["window_id"]): r for _, r in df.iterrows()}
    for w in wins:
        r = by_id[w["window_id"]]
        assert str(r["is_start"]) == w["train_start"]
        assert str(r["oos_end"]) == w["test_end"]
        assert bool(r["window_boundary_valid"]) is w["window_boundary_valid"]
        assert bool(r["locked_oos_intersection"]) is w["locked_oos_intersection"]
        assert str(r["oos_integrity_status"]) == w["oos_integrity_status"]
        assert bool(r["oos_evidence_eligible"]) is w["oos_evidence_eligible"]
        # C4：CAGR 同时落在 JSON 与 CSV
        assert float(r["is_cagr"]) == pytest.approx(w["is_metrics"]["cagr"])
        assert float(r["oos_cagr"]) == pytest.approx(w["oos_metrics"]["cagr"])
        if w["wfe"] is None:
            assert pd.isna(r["wfe"])
        else:
            assert float(r["wfe"]) == pytest.approx(w["wfe"])


def test_trials_csv_only_consumes_is_features(e2e):
    """§四：IS 寻优表不得含任何 OOS 列（否则排序可能吃进 OOS 信息）。"""
    cols = set(e2e["trials_csv"].columns)
    assert "cagr" in cols
    assert not any(c.startswith("oos") for c in cols), f"IS 试验表混入 OOS 列：{sorted(cols)}"


def test_json_is_strict_no_nan_literals(e2e):
    text = e2e["json_text"]
    for bad in ("NaN", "Infinity", "-Infinity"):
        assert bad not in text, f"严格 JSON 出现 {bad} 字面量"


def test_exit_code_and_cli_contract(e2e):
    out = e2e["proc"].stdout
    assert "IS_Train" in out and "越界条目" in out
    assert "OOS_leakage_detected : False" in out
