"""Q2 —— 历史 OOS 越界产物的**证据资格隔离**清单生成器。

背景（用户裁定 Q2）
------------------
``WF_04 / WF_05 / WF_06`` 的 OOS 窗口是在 OOS 相位门建立**之前**生成的
（``experiments/*`` 产物 mtime = 2026-09-22T18:45Z；相位门于 Phase 1.5 才接线）。
它们与**已声明并上锁的 OOS 段**相交，因此：

    它们是历史真实计算结果 → 保留；
    但**不得**作为当前 OOS evidence 使用 → 资格必须被显式隔离。

为什么用 sidecar 而不是改原文件
----------------------------
1. ``experiments/`` 与 ``data/`` 在本阶段处于**冻结**状态（用户裁定：未经授权不得修改）；
2. 产物 schema 里**确实**有 ``status`` 列，但把 ``OK`` 改成别的值会**破坏 immutable
   evidence**（原始产物必须逐字节可复现、可核对）；
3. 因此按裁定采取「sidecar metadata + evidence eligibility manifest」路线：
   **原文件一个字节都不动**，资格状态记录在本文件里，并把原文件的 sha256 一并登记，
   使得「某产物在某个时刻是什么样子」可被独立核对。

输出
----
``reports/evidence-eligibility/historical_oos_boundary_violations.json``
"""

from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"
OUT_DIR = ROOT / "reports" / "evidence-eligibility"
OUT = OUT_DIR / "historical_oos_boundary_violations.json"

sys.path.insert(0, str(SCRIPTS))

import pandas as pd  # noqa: E402

from quantlab.evaluation import segment_declared_range  # noqa: E402

CLASSIFICATION = "HISTORICAL_OOS_BOUNDARY_VIOLATION"

ARTIFACTS = [
    "experiments/walk_forward_rolling.json",
    "experiments/walk_forward_rolling_windows.csv",
    "experiments/walk_forward_rolling_is_trials.csv",
    "experiments/walk_forward_expanding.json",
    "experiments/walk_forward_expanding_windows.csv",
    "experiments/walk_forward_expanding_is_trials.csv",
]

WINDOW_FILES = {
    "rolling": "experiments/walk_forward_rolling_windows.csv",
    "expanding": "experiments/walk_forward_expanding_windows.csv",
}


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _ts(s: str) -> pd.Timestamp:
    return pd.Timestamp(s)


def main() -> int:
    oos = segment_declared_range("OOS")
    oos_start, oos_end = _ts(oos.start.isoformat()), _ts(oos.end.isoformat())

    violations: list[dict] = []
    scanned: list[dict] = []

    for method, rel in WINDOW_FILES.items():
        path = ROOT / rel
        df = pd.read_csv(path, encoding="utf-8-sig")
        for _, row in df.iterrows():
            w_start, w_end = _ts(row["oos_start"]), _ts(row["oos_end"])
            # 半开区间相交：[start, end) ∩ [oos_start, oos_end)
            ov_start = max(w_start, oos_start)
            ov_end = min(w_end, oos_end)
            overlaps = ov_start < ov_end
            scanned.append(
                {
                    "artifact": rel,
                    "method": method,
                    "window_id": str(row["window_id"]),
                    "artifact_status_field": str(row["status"]),
                    "oos_start": w_start.isoformat(),
                    "oos_end": w_end.isoformat(),
                    "intersects_locked_oos": bool(overlaps),
                }
            )
            if not overlaps:
                continue
            overlap_days = (ov_end - ov_start).total_seconds() / 86400.0
            window_days = (w_end - w_start).total_seconds() / 86400.0
            violations.append(
                {
                    "classification": CLASSIFICATION,
                    "artifact": rel,
                    "method": method,
                    "window_id": str(row["window_id"]),
                    "window_status_in_artifact": str(row["status"]),
                    "oos_start": w_start.isoformat(),
                    "oos_end": w_end.isoformat(),
                    "window_length_days": round(window_days, 4),
                    "conflicts_with_segment": "OOS",
                    "locked_segment_range": {
                        "start": oos_start.isoformat(),
                        "end": oos_end.isoformat(),
                        "half_open_semantics": "[start, end)",
                    },
                    "overlap_start": ov_start.isoformat(),
                    "overlap_end": ov_end.isoformat(),
                    "overlap_days": round(overlap_days, 4),
                    "fully_inside_locked_segment": bool(
                        w_start >= oos_start and w_end <= oos_end
                    ),
                    "oos_evidence_eligible": False,
                    "eligible_as": ["historical_engine_record_only"],
                    "reason": (
                        "该窗口生成于 OOS 相位门建立之前（产物 mtime 2026-09-22T18:45Z；"
                        "相位门于 Phase 1.5 才接线到 utils.slice_range）。其 OOS 区间与已声明"
                        "并上锁的 OOS 段相交，故其 OOS 数值**不得**作为当前 OOS evidence 使用。"
                        "原始数值保留、不作修改、不重新解释为有效 OOS。"
                    ),
                    "generated_before_gate": True,
                }
            )

    manifest = {
        "schema_version": "EVIDENCE-ELIGIBILITY-1.0.0",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "phase": "PHASE_1.5_RULING_Q2_HISTORICAL_OOS_BOUNDARY",
        "purpose": (
            "对 OOS 相位门建立之前生成的历史 WFO 产物，**隔离其证据资格**："
            "历史结果保留，但越入被锁 OOS 段的窗口不得作为当前 OOS evidence 聚合入任何结论。"
        ),
        "policy": {
            "decision": "RETAIN_HISTORY_ISOLATE_ELIGIBILITY",
            "retain_original_files": True,
            "modify_original_values": False,
            "files_bytes_changed_by_this_ruling": 0,
            "expression_mechanism": "sidecar_manifest（因 experiments/ 与 data/ 冻结，且改原文件会破坏 immutable evidence）",
        },
        "forbidden_actions": [
            "删除历史产物",
            "修改历史产物中的任何数值",
            "把越界窗口重新解释为有效 OOS",
            "把越界窗口纳入当前 OOS evidence aggregation",
            "为匹配协议而迁移/重写历史实验记录",
        ],
        "schema_status_field_note": (
            "窗口产物 schema **确有** status 列（本处取值均为 OK）。裁定允许「若 schema 支持"
            "则可增加状态」，但**优先级更低**：修改历史 CSV 会破坏 immutable evidence，"
            "故本轮选择 sidecar。原始 status 列一字未改，已逐文件登记 sha256。"
        ),
        "locked_oos_segment": {
            "range": {"start": oos_start.isoformat(), "end": oos_end.isoformat()},
            "half_open_semantics": "[start, end)",
            "declared_in": [
                "configs/split_config.yaml",
                "data/processed/OOS/segment_manifest.json",
            ],
            "read_allowed_research_phase": False,
        },
        "source_artifacts": {
            rel: {
                "sha256": _sha(ROOT / rel),
                "size_bytes": (ROOT / rel).stat().st_size,
                "mtime_utc": datetime.fromtimestamp(
                    (ROOT / rel).stat().st_mtime, tz=timezone.utc
                ).isoformat(),
                "modified_by_this_ruling": False,
            }
            for rel in ARTIFACTS
        },
        "scan_summary": {
            "windows_scanned": len(scanned),
            "windows_intersecting_locked_oos": len(violations),
            "methods": sorted(WINDOW_FILES),
        },
        "violations": violations,
        "window_scan": scanned,
        "verdict": "HISTORICAL_RESULTS_RETAINED_EVIDENCE_ELIGIBILITY_ISOLATED",
    }

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"locked OOS segment : [{oos_start.isoformat()}, {oos_end.isoformat()})")
    print(f"windows scanned    : {len(scanned)}")
    print(f"violations         : {len(violations)}")
    for v in violations:
        print(
            f"  {v['method']:9s} {v['window_id']} OOS [{v['oos_start']}, {v['oos_end']}) "
            f"∩ {v['overlap_days']}d  fully_inside={v['fully_inside_locked_segment']}"
        )
    print(f"verdict            : {manifest['verdict']}")
    print(f"written            : {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
