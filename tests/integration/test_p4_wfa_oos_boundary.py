"""Phase 2 P4 —— OOS 边界治理：**两个独立维度** + 新 ReasonCode 的真实触发。

本文件对**真实历史产物**（``experiments/walk_forward_*_windows.csv``）与
**真实的切分声明**（``configs/split_config.yaml`` / 段 manifest）运行 P4 谓词，
证明三件事：

1. **C3 §4：不得用新维度推翻 Q2 的历史裁定。**
   P4 的维度 B（``locked_oos_intersection``）必须独立复现 sidecar 的越界集合
   ``{WF_04, WF_05, WF_06}``；而维度 A（``window_boundary_valid``）对
   ``WF_02 / WF_03`` 的结论与 sidecar 的资格判据不同时，**两个结果必须同时展示**
   （A=false 但 B=false），不得覆盖 sidecar。

2. **C2：``OOS_BOUNDARY_VIOLATION`` 是真实的、可触发的治理码**，而不是登记在册的
   死词元 —— 由一个**真的**跨过 frozen OOS 边界的窗口触发，且合法窗口**不**触发。

3. **§十三：``WF_04 / WF_05 / WF_06`` 的 ``oos_evidence_eligible`` 恒为 false。**

只读：不写任何产物、不重跑历史 WFO、不修改 sidecar。
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"
MANIFEST = ROOT / "reports" / "evidence-eligibility" / "historical_oos_boundary_violations.json"

sys.path.insert(0, str(SCRIPTS))

pytestmark = pytest.mark.integration

#: Q2 裁定为越界（= 不得作为 OOS 证据）的历史窗口
ILLEGAL = {"WF_04", "WF_05", "WF_06"}
#: Q2 裁定为合规历史证据、但 P4 维度 A 会判为「越出 IS_Train」的窗口
#: —— 这两个必须在 A/B 两个维度上**分别**呈现，不得互相覆盖。
Q2_COMPLIANT_BUT_A_OUT_OF_RANGE = {"WF_02", "WF_03"}

METHODS = ("rolling", "expanding")


# ----------------------------------------------------------------------
# helpers：全部只读
# ----------------------------------------------------------------------


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _historical_windows(method: str) -> list[dict]:
    p = ROOT / "experiments" / f"walk_forward_{method}_windows.csv"
    assert p.is_file(), f"缺少历史产物：{p}"
    df = pd.read_csv(p, encoding="utf-8-sig")
    out = []
    for _, r in df.iterrows():
        out.append(
            {
                "window_id": str(r["window_id"]),
                "method": method,
                "is": {"start": pd.Timestamp(r["is_start"]), "end": pd.Timestamp(r["is_end"])},
                "oos": {"start": pd.Timestamp(r["oos_start"]), "end": pd.Timestamp(r["oos_end"])},
            }
        )
    return out


@pytest.fixture(scope="module")
def declared():
    from quantlab import access

    return access.declared_segments()


@pytest.fixture(scope="module")
def research_boundary(declared):
    from quantlab import utils

    d = declared.get("IS_Train")
    return utils.TimeRange.parse(d.start, d.end)


@pytest.fixture(scope="module")
def locked_ranges(declared):
    from quantlab import access, utils

    out = []
    for seg in access.SEGMENT_ORDER:
        d = declared.get(seg)
        if d is not None and d.is_locked_in_research:
            out.append(utils.TimeRange.parse(d.start, d.end))
    return out


def _classify(method: str, research_boundary, locked_ranges) -> dict[str, dict]:
    from quantlab.evaluation import wfa

    return {
        w["window_id"]: wfa.classify_window(
            train_range=w["is"],
            test_range=w["oos"],
            research_boundary=research_boundary,
            locked_oos_ranges=locked_ranges,
        )
        for w in _historical_windows(method)
    }


@pytest.fixture(scope="module")
def classified(request):
    rb = request.getfixturevalue("research_boundary")
    lk = request.getfixturevalue("locked_ranges")
    return {m: _classify(m, rb, lk) for m in METHODS}


# ======================================================================
# 0. 前提：锁定段就是 OOS（判据来源必须与治理声明一致）
# ======================================================================


def test_locked_research_segment_is_exactly_oos(declared):
    from quantlab import access

    locked = [s for s in access.SEGMENT_ORDER
              if declared.get(s) is not None and declared.get(s).is_locked_in_research]
    assert locked == ["OOS"], f"研究相位锁定段必须恰为 OOS，实得 {locked}"
    # IS_Train / IS_Validate 在 research 相位**可以**读（故不构成证据污染）
    for seg in ("IS_Train", "IS_Validate"):
        assert declared.get(seg).is_locked_in_research is False


# ======================================================================
# 1. C3 §4 —— 维度 B 独立复现 Q2；维度 A 不得覆盖 sidecar
# ======================================================================


@pytest.mark.parametrize("method", METHODS)
def test_dimension_b_reproduces_q2_sidecar_violations(classified, declared, method):
    """维度 B 的结论必须与 Q2 sidecar **逐窗一致**（独立复现，不读 sidecar 结论）。"""
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    sidecar = {v["window_id"] for v in manifest["violations"] if v["method"] == method}
    got = {wid for wid, o in classified[method].items()
           if o["locked_oos_intersection"] is True}
    assert got == sidecar == ILLEGAL, f"{method}: 维度 B {sorted(got)} != sidecar {sorted(sidecar)}"


@pytest.mark.parametrize("method", METHODS)
def test_dimension_a_does_not_override_q2_sidecar(classified, method):
    """C3 §4：A 与 B 不一致的窗口必须**两个结果同时呈现**，且资格以 B 为准。

    ``WF_02 / WF_03`` 在维度 A 下越出 IS_Train（研究边界不合规），
    但**没有**触碰 locked OOS，故 ``oos_evidence_eligible`` 仍为 True
    —— Q2「WF_02/WF_03 = 合规证据」的结论不被新谓词推翻。
    """
    got = classified[method]
    for wid in sorted(Q2_COMPLIANT_BUT_A_OUT_OF_RANGE):
        o = got[wid]
        assert o["window_boundary_valid"] is False, f"{wid} 应被维度 A 判为越界"
        assert o["window_boundary_status"] == "INVALIDATED"
        # 已登记的缺口：A 为假时**没有**专用理由码，且**不得**借用 B 的码
        assert o["window_boundary_reason"] is None, (
            f"{wid}: 维度 A 不得借用 B 的治理码（C3 禁止两维度互相覆盖）"
        )
        assert o["window_boundary_detail"], f"{wid} 越界必须给出可审计的区间细节"
        assert o["locked_oos_intersection"] is False, f"{wid} 未触碰 locked OOS"
        assert o["oos_integrity_status"] != "VIOLATION", "无污染不得伪造成 VIOLATION"
        assert o["oos_evidence_eligible"] is True, (
            f"{wid}: 维度 A 的结论不得覆盖 Q2 的证据资格裁定（这是 C3 明文禁止的写法）"
        )
        assert o["oos_integrity_reason"] is None


@pytest.mark.parametrize("method", METHODS)
def test_section_13_wf04_05_06_are_never_eligible(classified, method):
    """§十三：三个历史越界窗口的 ``oos_evidence_eligible`` 恒为 false。"""
    got = classified[method]
    for wid in sorted(ILLEGAL):
        o = got[wid]
        assert o["oos_evidence_eligible"] is False, f"{wid} 不得具备 OOS 证据资格"
        assert o["locked_oos_intersection"] is True
        assert o["oos_integrity_status"] == "VIOLATION"
        assert o["oos_integrity_reason"] == "OOS_BOUNDARY_VIOLATION"
        # 同时暴露相交的具体段（可审计到区间，而不是一句布尔）
        segs = o["locked_oos_intersected_segments"]
        assert segs and segs[0]["start"] == "2025-07-01T00:00:00+00:00"


@pytest.mark.parametrize("method", METHODS)
def test_wf04_05_06_also_expose_dimension_a_and_b_in_parallel(classified, method):
    """C3 §5：每个窗口必须能同时看到四个字段（两个维度不被合并）。"""
    got = classified[method]
    assert len(got) == 6
    for o in got.values():
        for k in ("window_boundary_valid", "locked_oos_intersection",
                  "oos_integrity_status", "oos_evidence_eligible"):
            assert k in o, f"窗口缺少 C3 §5 字段 {k}"
    # 四种组合里，历史数据确实同时覆盖了 (T,F)、(F,F)、(F,T) 三种
    combo = {(o["window_boundary_valid"], o["locked_oos_intersection"]) for o in got.values()}
    assert (True, False) in combo and (False, False) in combo and (False, True) in combo


def test_historical_artifacts_untouched_by_this_test_module():
    """只读纪律：本文件消费的历史产物与 sidecar 必须与 sidecar 登记哈希一致。"""
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    for rel, rec in manifest["source_artifacts"].items():
        assert _sha(ROOT / rel) == rec["sha256"], f"{rel} 被改动（P4 只读消费承诺被破坏）"
    # sidecar 自身不在 P4 的写入范围内：只做可读性检查
    assert json.loads(MANIFEST.read_text(encoding="utf-8"))["verdict"]
    # svgresults.tsv 不得被 P4 触碰（P1 基线记录为 missing）
    assert not (ROOT / "svgresults.tsv").exists()


# ======================================================================
# 2. C2 —— OOS_BOUNDARY_VIOLATION：登记、语义、真实触发 / 反向不触发
# ======================================================================


def test_c2_reason_code_is_registered_and_is_governance_not_metric_failure():
    from quantlab.evaluation.schema import FAILED_REASON_CODES
    from quantlab.evaluation.status import ReasonCode

    assert hasattr(ReasonCode, "OOS_BOUNDARY_VIOLATION")
    assert ReasonCode.OOS_BOUNDARY_VIOLATION.value == "OOS_BOUNDARY_VIOLATION"
    assert len(list(ReasonCode)) == 39, "登记新码后总数应为 39"
    # C2 明文：治理/资格问题**不是** metric calculation failure
    assert ReasonCode.OOS_BOUNDARY_VIOLATION not in FAILED_REASON_CODES
    # 不得与「研究相位禁止读 OOS」或「OOS 已评估过」混用
    assert ReasonCode.OOS_BOUNDARY_VIOLATION is not ReasonCode.OOS_BLOCKED_IN_RESEARCH_PHASE
    assert ReasonCode.OOS_BOUNDARY_VIOLATION is not ReasonCode.OOS_ALREADY_EVALUATED


def test_c2_crossing_frozen_oos_boundary_triggers_reason_code(
    classified, research_boundary, locked_ranges
):
    """真实触发：一个 window 越过 frozen OOS boundary。

    使用**历史真实的** WF_06 区间（它确实跨进了 locked OOS），
    断言产生 ``VIOLATION`` + ``OOS_BOUNDARY_VIOLATION`` + ``eligible=False``。
    """
    from quantlab.evaluation import wfa

    src = [w for w in _historical_windows("rolling") if w["window_id"] == "WF_06"][0]
    out = wfa.classify_window(
        train_range=src["is"], test_range=src["oos"],
        research_boundary=research_boundary, locked_oos_ranges=locked_ranges,
    )
    assert out["oos_integrity_status"] == wfa.OOS_INTEGRITY_VIOLATION
    assert out["oos_integrity_reason"] == "OOS_BOUNDARY_VIOLATION"
    assert out["oos_evidence_eligible"] is False
    # 该 reason 必须是**已登记**的受控码（§七：不得自由文本）
    from quantlab.evaluation.status import ReasonCode

    assert out["oos_integrity_reason"] in {rc.value for rc in ReasonCode}


def test_c2_legal_oos_window_does_not_trigger_reason_code(
    classified, declared, locked_ranges
):
    """反向：合法 OOS window（完全在 IS_Train 内）**不得**产生该 ReasonCode。"""
    from quantlab import utils
    from quantlab.evaluation import wfa

    d = declared.get("IS_Train")
    boundary = utils.TimeRange.parse(d.start, d.end)
    out = wfa.classify_window(
        train_range=(d.start, d.start + pd.Timedelta(days=120)),
        test_range=(d.start + pd.Timedelta(days=120), d.start + pd.Timedelta(days=180)),
        research_boundary=boundary,
        locked_oos_ranges=locked_ranges,
    )
    assert out["window_boundary_valid"] is True
    assert out["locked_oos_intersection"] is False
    assert out["oos_integrity_status"] != wfa.OOS_INTEGRITY_VIOLATION
    assert out["oos_integrity_reason"] != "OOS_BOUNDARY_VIOLATION"
    assert out["oos_evidence_eligible"] is True
    # 反向也覆盖真实历史里唯一干净的窗口
    assert classified["rolling"]["WF_01"]["oos_integrity_reason"] != "OOS_BOUNDARY_VIOLATION"
    # 且整个历史集合里，只有 Q2 裁定的三个窗口带该码
    assert {wid for wid, o in classified["rolling"].items()
            if o["oos_integrity_reason"] == "OOS_BOUNDARY_VIOLATION"} == ILLEGAL


# ======================================================================
# 3. §四 —— OOS Gate 仍然生效（两阶段：research 相位禁止读 OOS）
# ======================================================================


def test_oos_gate_denies_research_phase_read(declared):
    """RESEARCH 相位下 guard_range 切到 OOS 必须**抛异常**（不得被 P4 绕过）。

    注意：gate 只接受带 ``.start`` / ``.end`` 属性的区间对象
    （生产路径 = ``utils.TimeRange``，见 ``utils.slice_range`` 的签名）。
    """
    from quantlab import access, utils

    d = declared.get("OOS")
    rng = utils.TimeRange.parse(d.start, d.start + pd.Timedelta(days=10))
    with pytest.raises(access.SegmentAccessDenied) as ei:
        access.guard_range(rng, phase=access.RESEARCH, purpose="p4-test")
    assert ei.value.__class__.__name__ in ("SegmentAccessDenied", "PhaseNotDeclared")


def test_oos_gate_denies_when_phase_not_declared(declared):
    """未声明相位时切到被锁段必须 fail-closed（``PhaseNotDeclared``）。"""
    from quantlab import access, utils

    d = declared.get("OOS")
    rng = utils.TimeRange.parse(d.start, d.start + pd.Timedelta(days=10))
    with pytest.raises(access.PhaseNotDeclared):
        access.guard_range(rng, phase=None, purpose="p4-test")


def test_gate_allows_frozen_evaluation_phase(declared):
    """两阶段门：FROZEN_EVALUATION 相**允许**消费 OOS（这是锁参后的合法读）。"""
    from quantlab import access, utils

    d = declared.get("OOS")
    rng = utils.TimeRange.parse(d.start, d.start + pd.Timedelta(days=10))
    dec = access.guard_range(rng, phase=access.FROZEN_EVALUATION, purpose="p4-test")
    assert dec.allowed is True
    assert dec.reason == "FROZEN_EVALUATION_ALLOWS_LOCKED_SEGMENT"


@pytest.mark.integration
def test_known_gap_gate_fail_open_for_dict_ranges(declared):
    """⚠️ **已上报的治理缺口**（P4 只报告、不擅自修）：gate 对 dict 区间 fail-open。

    ``access._range_of`` 用 ``getattr(rng, "start")`` 取值；传入 plain dict（例如
    直接来自 JSON 产物的 window 区间）时取不到属性 -> ``intersected=()`` ->
    ``_decide`` 走 ``NO_DECLARED_SEGMENT_INTERSECTION`` -> **放行**，且不报错。

    本用例把该行为**冻结成可观测事实**，防止将来被误读为「gate 总是拒绝」：
    生产路径（``utils.slice_range``）只接受 ``TimeRange``，故 P4 不受影响；
    但任何以 dict 调用 gate 的新代码都会静默失去保护。已写入审计报告待裁定。
    """
    from quantlab import access

    d = declared.get("OOS")
    plain = {"start": d.start, "end": d.start + pd.Timedelta(days=10)}
    assert access.segments_intersecting(plain) == (), "缺口前提已变化：请复核审计结论"
    dec = access.guard_range(plain, phase=access.RESEARCH, purpose="p4-gap-probe")
    assert dec.allowed is True
    assert dec.reason == "NO_DECLARED_SEGMENT_INTERSECTION"
    # 同一区间用生产类型则必须被拒 —— 证明差异只来自「类型」而非「区间」
    from quantlab import utils

    typed = utils.TimeRange.parse(d.start, d.start + pd.Timedelta(days=10))
    with pytest.raises(access.SegmentAccessDenied):
        access.guard_range(typed, phase=access.RESEARCH, purpose="p4-gap-probe")


def test_p4_own_classifier_is_robust_to_dict_ranges(declared, locked_ranges):
    """P4 自身的分类器**不**依赖该缺口：它接受 dict 且结论与 TimeRange 一致。"""
    from quantlab import utils
    from quantlab.evaluation import wfa

    d = declared.get("IS_Train")
    typed = utils.TimeRange.parse(d.start, d.end)
    a = wfa.classify_window(
        train_range=(d.start, d.start + pd.Timedelta(days=120)),
        test_range=(d.start + pd.Timedelta(days=120), d.start + pd.Timedelta(days=180)),
        research_boundary=typed, locked_oos_ranges=locked_ranges,
    )
    b = wfa.classify_window(
        train_range={"start": d.start, "end": d.start + pd.Timedelta(days=120)},
        test_range={"start": d.start + pd.Timedelta(days=120),
                    "end": d.start + pd.Timedelta(days=180)},
        research_boundary={"start": d.start, "end": d.end}, locked_oos_ranges=locked_ranges,
    )
    assert a == b, "dict 与 TimeRange 输入必须得到完全相同的分类结果"


def test_walk_forward_declares_research_phase_and_has_no_bypass():
    """§四：WFO 在 RESEARCH 相位运行，且源码里不存在跳过/绕过 gate 的写法。"""
    src = (ROOT / "scripts" / "walk_forward.py").read_text(encoding="utf-8")
    assert "access.RESEARCH" in src, "walk_forward 必须显式声明 RESEARCH 相位"
    for banned in ("allow_locked", "bypass_access", "skip_guard", "skip_gate",
                   "current_exemption", "ungoverned("):
        assert banned not in src, f"walk_forward 出现疑似绕过 OOS gate 的写法：{banned}"


def test_p4_does_not_reintroduce_vectorbt_metric_calls():
    """§八：WFA 契约层不得直接调用 ``vectorbt.*()`` 产出指标数值。"""
    txt = (SCRIPTS / "quantlab" / "evaluation" / "wfa.py").read_text(encoding="utf-8")
    assert "import vectorbt" not in txt
    assert "vbt." not in txt

