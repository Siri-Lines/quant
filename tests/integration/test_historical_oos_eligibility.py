"""Q2 —— 历史 OOS 越界产物的**证据资格隔离**必须可被独立复核。

裁定（用户 Q2）
---------------
``WF_04 / WF_05 / WF_06`` 越入被锁 OOS 段，属 ``HISTORICAL_OOS_BOUNDARY_VIOLATION``：
历史结果保留，但**不得**作为当前 OOS evidence 使用。
表达方式为 sidecar manifest（原产物一字未改）。

本文件做三件事：
  1. **独立重算**：不读 manifest 的结论，直接由 windows.csv + 声明的 OOS 段重算相交关系，
     再与 manifest 的 violations 集合比对（防止 manifest 与事实脱节）；
  2. **证明原文件未被改动**：manifest 里登记的 sha256 必须同时等于当前文件哈希
     与 Phase 1 冻结基线的哈希；
  3. **证明 status 列未被改写**：越界窗口在产物里的 status 仍为原值。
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
MANIFEST = (
    ROOT / "reports" / "evidence-eligibility" / "historical_oos_boundary_violations.json"
)

sys.path.insert(0, str(SCRIPTS))

pytestmark = pytest.mark.integration

EXPECTED = {("rolling", "WF_04"), ("rolling", "WF_05"), ("rolling", "WF_06"),
            ("expanding", "WF_04"), ("expanding", "WF_05"), ("expanding", "WF_06")}


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


@pytest.fixture(scope="module")
def manifest() -> dict:
    assert MANIFEST.is_file(), f"缺少证据资格清单：{MANIFEST}"
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def test_manifest_declares_retain_and_isolate(manifest):
    assert manifest["schema_version"] == "EVIDENCE-ELIGIBILITY-1.0.0"
    assert manifest["verdict"] == "HISTORICAL_RESULTS_RETAINED_EVIDENCE_ELIGIBILITY_ISOLATED"
    pol = manifest["policy"]
    assert pol["retain_original_files"] is True
    assert pol["modify_original_values"] is False
    assert pol["files_bytes_changed_by_this_ruling"] == 0


def test_violations_are_exactly_wf04_05_06_for_both_methods(manifest):
    got = {(v["method"], v["window_id"]) for v in manifest["violations"]}
    assert got == EXPECTED, f"越界窗口集合不符：{sorted(got)}"
    for v in manifest["violations"]:
        assert v["classification"] == "HISTORICAL_OOS_BOUNDARY_VIOLATION"
        assert v["oos_evidence_eligible"] is False, "越界窗口不得具备 OOS 证据资格"
        assert v["eligible_as"] == ["historical_engine_record_only"]
        assert v["conflicts_with_segment"] == "OOS"


def test_violations_independently_recomputed(manifest):
    """独立重算：只看 CSV + 声明的 OOS 段，不看 manifest 结论。"""
    from quantlab.evaluation import segment_declared_range

    oos = segment_declared_range("OOS")
    lo, hi = pd.Timestamp(oos.start.isoformat()), pd.Timestamp(oos.end.isoformat())

    recomputed: set[tuple[str, str]] = set()
    detail: dict[tuple[str, str], float] = {}
    for method in ("rolling", "expanding"):
        p = ROOT / "experiments" / f"walk_forward_{method}_windows.csv"
        df = pd.read_csv(p, encoding="utf-8-sig")
        for _, row in df.iterrows():
            s, e = pd.Timestamp(row["oos_start"]), pd.Timestamp(row["oos_end"])
            ov_s, ov_e = max(s, lo), min(e, hi)
            if ov_s < ov_e:
                key = (method, str(row["window_id"]))
                recomputed.add(key)
                detail[key] = round((ov_e - ov_s).total_seconds() / 86400.0, 4)

    assert recomputed == EXPECTED, f"独立重算结果与预期不符：{sorted(recomputed)}"

    declared = {
        (v["method"], v["window_id"]): v["overlap_days"] for v in manifest["violations"]
    }
    assert declared == detail, "manifest 的 overlap_days 与独立重算不一致"


def test_original_artifacts_are_byte_unchanged(manifest):
    """manifest 登记的 sha256 必须等于当前哈希，且等于 Phase 1 冻结基线。"""
    base = json.loads(
        (ROOT / "reports" / "evaluation" / "phase1_baseline.json").read_text(encoding="utf-8")
    )
    for rel, rec in manifest["source_artifacts"].items():
        cur = _sha(ROOT / rel)
        assert rec["sha256"] == cur, f"{rel} 与 manifest 登记哈希不符（产物被改动或清单过期）"
        assert rec["modified_by_this_ruling"] is False
        entry = base.get(rel)
        assert entry and not entry.get("missing"), f"{rel} 不在 Phase 1 基线中"
        assert cur == entry["sha256"], f"{rel} 相对 Phase 1 基线已漂移 —— 违反冻结"


def test_window_status_column_unchanged(manifest):
    """越界窗口在产物内的 status 仍是原值（未改写产物 schema 的状态字段）。"""
    by_artifact: dict[str, dict[str, str]] = {}
    for v in manifest["violations"]:
        by_artifact.setdefault(v["artifact"], {})[v["window_id"]] = v[
            "window_status_in_artifact"
        ]
    for rel, expect in by_artifact.items():
        df = pd.read_csv(ROOT / rel, encoding="utf-8-sig")
        got = {str(r["window_id"]): str(r["status"]) for _, r in df.iterrows()}
        for wid, st in expect.items():
            assert got[wid] == st, f"{rel} 的 {wid} status 被改动：{got[wid]!r} != {st!r}"


def test_locked_oos_segment_matches_product_manifest(manifest):
    p = ROOT / "data" / "processed" / "OOS" / "segment_manifest.json"
    seg = json.loads(p.read_text(encoding="utf-8"))
    assert seg["range"]["start"] == manifest["locked_oos_segment"]["range"]["start"]
    assert seg["range"]["end"] == manifest["locked_oos_segment"]["range"]["end"]
    assert seg["read_allowed_research_phase"] is False
