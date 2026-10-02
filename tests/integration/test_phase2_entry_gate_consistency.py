"""Phase 2 Entry Gate 一致性守卫。

用户裁定要求在完成 Gate Check 后**立即停止**并等待授权。为了让「判定」不会
在没有任何人注意的情况下被翻转，这里把三条内部一致性写死：

  1. ``reports/phase2-entry-gate.md`` 必须给出**恰好一个**停机判定；
  2. 若 ``dependency-check.json`` 的 verdict 不是 ``DEPENDENCIES_READY``，
     门禁判定**必须**是 ``PHASE2_BLOCKED``（依赖被阻断却宣布 READY = 自相矛盾）；
  3. 门禁报告必须显式声明「未开始 Monte Carlo / DSR / 参数稳定性 / 新策略研究」。

这三条都能被合法推翻 —— 但必须**先改动证据**（例如真的换上可用的 DSR 实现），
而不是改判定文字。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
GATE = ROOT / "reports" / "phase2-entry-gate.md"
DEPCHECK = ROOT / "reports" / "phase2-entry" / "dependency-check.json"

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def gate_text() -> str:
    assert GATE.is_file(), f"缺少门禁报告：{GATE}"
    return GATE.read_text(encoding="utf-8")


def test_gate_declares_exactly_one_verdict(gate_text):
    ready = len(re.findall(r"\bPHASE2_READY\b", gate_text))
    blocked = len(re.findall(r"\bPHASE2_BLOCKED\b", gate_text))
    assert (ready > 0) ^ (blocked > 0), (
        f"门禁报告必须给出唯一的停机判定，实际 PHASE2_READY={ready} PHASE2_BLOCKED={blocked}"
    )


def test_gate_verdict_is_consistent_with_dependency_check(gate_text):
    assert DEPCHECK.is_file(), f"缺少依赖记录：{DEPCHECK}"
    dep = json.loads(DEPCHECK.read_text(encoding="utf-8"))
    blocked = "PHASE2_BLOCKED" in gate_text

    if dep["verdict"] != "DEPENDENCIES_READY":
        assert blocked, (
            "依赖检查未 READY（verdict="
            f"{dep['verdict']}）时，门禁判定必须是 PHASE2_BLOCKED"
        )
        # 被阻断的依赖必须被点名，而不是含糊带过
        assert "deflated_sharpe" in gate_text or "deflated-sharpe" in gate_text
    else:
        assert not blocked, "依赖已全部 READY，门禁却判为 BLOCKED —— 证据与判定不一致"


def test_gate_explicitly_claims_no_phase2_work_started(gate_text):
    for token in ("Monte Carlo", "DSR", "参数稳定性"):
        assert token in gate_text, f"门禁报告未声明「未开始 {token}」"
    # 「未开始」必须以否定形式出现，而不是被顺带提一句
    assert re.search(r"未.{0,6}(开始|运行|实施)", gate_text), "缺少否定式声明"


def test_policy_rulings_cover_q1_to_q5():
    p = ROOT / "reports" / "phase2-entry" / "policy-rulings.md"
    assert p.is_file(), f"缺少裁定记录：{p}"
    txt = p.read_text(encoding="utf-8")
    for q in ("Q1", "Q2", "Q3", "Q4", "Q5"):
        assert f"## {int(q[1])}." in txt, f"裁定记录缺少 {q} 章节"
    assert "保留现有 18 列" in txt, "Q1 裁定未固化为「保留现有 18 列」"
    assert "HISTORICAL_OOS_BOUNDARY_VIOLATION" in txt, "Q2 裁定未标记越界分类"


def test_q2_manifest_exists_and_is_isolated():
    p = ROOT / "reports" / "evidence-eligibility" / "historical_oos_boundary_violations.json"
    assert p.is_file(), f"缺少 Q2 证据资格清单：{p}"
    m = json.loads(p.read_text(encoding="utf-8"))
    assert m["verdict"] == "HISTORICAL_RESULTS_RETAINED_EVIDENCE_ELIGIBILITY_ISOLATED"
    assert m["policy"]["modify_original_values"] is False
    assert all(v["oos_evidence_eligible"] is False for v in m["violations"])
