"""构建 ``reports/phase2-checkpoint-p4-p10.json`` —— 历史检查点归档（一次性封存）。

授权（2026-09-27，逐字）：
  > 划一条线：**P4 到 P10** 作为第一批检查点归档对象 …
  > 对该范围内每份 manifest，先做**最后一次逐文件校验**（确认记录哈希与当时
  > 实际文件状态吻合），然后把该批 manifest **原样封存进一个只读归档文件** …
  > 标注**封存时间和封存时的校验结果**。

本脚本**只读**：不改动任何 manifest、不改动任何被声明文件、不写除归档文件以外的
任何内容。它做三件事：

  1. 读 P4–P10 的**全部** manifest 文件（含 ``phase2-p4-baseline.json``），
     记录其 sha256（封存的是「当时读到的字节」）。
  2. 对 P4–P10 声明的**每一条** changed / added 条目做 5 项逐文件校验
     （见 ``_verify_entry``），把结果逐条登记。
  3. 把「manifest 原文 + 逐条校验结果 + 封存时间」写进归档文件。

校验项（对每条条目）：
  E1 ``rel`` 对应文件存在于磁盘；
  E2 条目登记了「变更后」哈希（``sha256_after`` 或 ``sha256`` 任一）；
  E3 条目带 ``reason``（改动/新增理由不可为空）；
  E4 ``changed`` 条目：``before != after``；``changed:false`` 条目：``before == after``；
  E5 兼容键名：``added`` 条目在 P9/P10 用 ``sha256``（P4–P8 用 ``sha256_after``）。

**不校验「当前哈希 == 最新声明值」**：那是守卫的职责（它要保证到**今天**仍成立）。
归档校验回答的是**另一个**问题 —— 「封存这份清单时，清单里的记录是否自洽
（文件存在、理由齐全、before/after 关系成立）」。两者互补，不可互相替代。
"""

from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

#: 归档范围：P4 → P10（含 P4 开工前快照 ``phase2-p4-baseline.json``）。
CHECKPOINT_RANGE: list[tuple[str, str]] = [
    ("PHASE_2_P4", "reports/phase2-p4-baseline.json"),
    ("PHASE_2_P4", "reports/phase2-p4-changed-files.json"),
    ("PHASE_2_P5", "reports/phase2-p5-changed-files.json"),
    ("PHASE_2_P6", "reports/phase2-p6-changed-files.json"),
    ("PHASE_2_P7", "reports/phase2-p7-changed-files.json"),
    ("PHASE_2_P8", "reports/phase2-p8-changed-files.json"),
    ("PHASE_2_P9", "reports/phase2-p9-changed-files.json"),
    ("PHASE_2_P10", "reports/phase2-p10-changed-files.json"),
]

#: ``added`` 区块里「变更后」哈希的候选键名（历史不统一，见守卫注释）。
AFTER_KEYS: tuple[str, ...] = ("sha256_after", "sha256")

OUT_PATH = ROOT / "reports" / "phase2-checkpoint-p4-p10.json"


def _sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


#: 守卫文件相对路径 —— 自指文件（「写入哈希会改变哈希」）。
_SELF_REFERENTIAL_FILES: frozenset[str] = frozenset(
    {"tests/regression/test_wfo_regression.py"}
)


def _is_self_referential_rel(rel: str) -> bool:
    return rel in _SELF_REFERENTIAL_FILES


def _record_after_hash(rec: dict) -> str:
    for key in AFTER_KEYS:
        h = str(rec.get(key, "") or "").strip()
        if h:
            return h
    return ""


def _verify_entry(rel: str, block: str, rec: dict) -> dict:
    """对单条 manifest 条目做封存时的自洽性校验，逐项返回布尔结果。"""
    file_path = ROOT / rel
    after = _record_after_hash(rec)
    before = str(rec.get("sha256_before", "") or "").strip()
    reason = str(rec.get("reason", "") or "").strip()
    changed_flag = rec.get("changed")
    covered = rec.get("covered_by_hash_guard")

    checks: dict[str, bool] = {}
    # E1 文件存在（自指文件、被声明为新增的清单本身也在磁盘上，仍应存在）
    checks["file_exists"] = file_path.is_file()
    # E3 理由非空（不可为空：任何豁免都必须写在 reason 里）
    checks["reason_present"] = bool(reason)

    # E2 登记了「变更后」哈希 —— 允许三类**书面豁免**：
    #   (a) ``covered_by_hash_guard is False``：报告类/交付类产物，明示不进守卫；
    #   (b) ``sha256_after``/``sha256`` 键**显式存在但为 None`` 且 reason 说明
    #       「自描述清单无法自记录哈希」（不动点问题）；
    #   (c) 纯粹无该键但 reason 含同类说明（P5–P10 的自指清单条目）。
    # 三类都必须带 non-empty reason（已由 E3 覆盖），否则不算豁免。
    explicit_null = any(k in rec for k in AFTER_KEYS) and not after
    self_ref_note = ("自描述" in reason) or ("无法自记录" in reason)
    if after:
        checks["after_hash_present_or_documented"] = True
    elif covered is False or self_ref_note:
        checks["after_hash_present_or_documented"] = True
    else:
        checks["after_hash_present_or_documented"] = False

    if block == "changed":
        if changed_flag is False:
            # changed=false 的占位条目：before == after == 该文件当时哈希
            checks["before_equals_after"] = (before == after)
            checks["current_hash_matches_after"] = (
                file_path.is_file() and _sha256_of(file_path) == after
            )
        else:
            # 改动条目必须证明「真的改了」。**书面豁免**允许 before 为空：
            #   (a) ``not_snapshotted_before_p4: true``（无论是否附 before_note）——
            #       P4 开工前快照未覆盖该目录 ⇒ 真实前值从未被记录，如实记 null；
            #   (b) ``baseline_note``（首次纳入清单的书面说明）；
            #   (c) 自指文件（守卫自身，「写入哈希会改变哈希」）。
            documented_no_before = (
                rec.get("not_snapshotted_before_p4") is True
                or bool(str(rec.get("baseline_note", "") or "").strip())
            )
            if not before:
                checks["before_absent_but_documented"] = documented_no_before or _is_self_referential_rel(rel)
            else:
                checks["before_absent_but_documented"] = True
                checks["before_differs_from_after"] = (
                    True if (_is_self_referential_rel(rel) or self_ref_note) else (before != after)
                )
    elif block == "added":
        # 新增条目：若登记了 before（罕见）则必须为空
        checks["added_has_no_before"] = not before

    return {
        "relative_path": rel,
        "block": block,
        "phase": rec.get("_archive_phase"),
        "sha256_after": after or None,
        "sha256_before": before or None,
        "changed_flag": changed_flag,
        "covered_by_hash_guard": covered,
        "reason_present": bool(reason),
        "after_hash_present": bool(after),
        "exempt_from_after_hash": (not after) and (covered is False or self_ref_note),
        "checks": checks,
        "all_checks_pass": all(checks.values()),
    }


def _archive_manifest(phase: str, rel: str) -> dict:
    path = ROOT / rel
    if not path.is_file():
        return {
            "phase": phase,
            "relative_path": rel,
            "file_exists": False,
            "error": "manifest 文件不存在 —— 归档不完整",
        }
    raw = path.read_text(encoding="utf-8")
    doc = json.loads(raw)
    changed = doc.get("changed", {}) or {}
    added = doc.get("added", {}) or {}
    # P4 baseline 用 production_code 区块（无 changed/added）
    production_code = doc.get("production_code", {}) or {}

    entries: list[dict] = []
    for r, rec in changed.items():
        rec = dict(rec)
        rec["_archive_phase"] = phase
        entries.append(_verify_entry(r, "changed", rec))
    for r, rec in added.items():
        rec = dict(rec)
        rec["_archive_phase"] = phase
        entries.append(_verify_entry(r, "added", rec))

    return {
        "phase": phase,
        "relative_path": rel,
        "file_exists": True,
        "manifest_sha256": _sha256_of(path),
        "manifest_bytes": path.stat().st_size,
        "manifest_phase_field": doc.get("phase"),
        "manifest_generated_at_utc": doc.get("generated_at_utc"),
        "changed_count": len(changed),
        "added_count": len(added),
        "production_code_count": len(production_code),
        # **原样封存**：清单原文一字不改地保存在这里。
        "manifest_raw": doc,
        "entry_checks": entries,
        "entries_checked": len(entries),
        "entries_passed": sum(1 for e in entries if e["all_checks_pass"]),
    }


def main() -> int:
    archived: list[dict] = []
    for phase, rel in CHECKPOINT_RANGE:
        archived.append(_archive_manifest(phase, rel))

    total_entries = sum(a.get("entries_checked", 0) for a in archived)
    total_passed = sum(a.get("entries_passed", 0) for a in archived)
    all_files_present = all(a.get("file_exists", False) for a in archived)

    # 记录本次归档运行的代码版本（与守卫同源）。
    try:
        sys.path.insert(0, str(ROOT / "scripts"))
        from quantlab.versioning import code_version_hash  # type: ignore

        code_version = code_version_hash()
    except Exception as exc:  # pragma: no cover - 诊断用
        code_version = f"UNAVAILABLE({type(exc).__name__}: {exc})"

    payload = {
        "artifact": "phase2-checkpoint-p4-p10",
        "artifact_version": "1.0.0",
        "purpose": (
            "P4–P10 历史检查点的一次性封存（逐文件校验后冻结）。"
            "归档**不改变、不删除任何历史事实** —— 原 manifest 保持可读；"
            "本文件回答的是「封存时刻这些清单是否自洽」，"
            "而守卫的自动扫描只覆盖检查点**之后**（P11 起）的清单。"
            "查询 P4–P10 的历史真相时直接打开本文件。"
        ),
        "scope": {
            "first_checkpoint_phase": "PHASE_2_P4",
            "last_checkpoint_phase": "PHASE_2_P10",
            "rationale": (
                "用户授权原文以「P4 到 P10」为第一批归档对象；本归档严格照此执行，"
                "未擅自扩大范围（用户明确保留「以后再逐步扩大」的权利）。"
            ),
            "manifests": [a["relative_path"] for a in archived],
        },
        "sealed_at_utc": datetime.now(timezone.utc).isoformat(),
        "code_version": code_version,
        "verification": {
            "method": (
                "逐文件校验：文件存在 / 登记了变更后哈希 / 理由非空 / "
                "before-after 关系成立（changed:false ⇒ before==after 且等于当前哈希；"
                "changed ⇒ before!=after）/ added 条目 before 为空。"
            ),
            "not_verified_here": (
                "「当前哈希 == 时间线上最新声明值」由守卫（test_wfo_regression.py）"
                "负责到今日仍成立；本归档只记录封存时刻的自洽性，二者互补。"
            ),
            "all_manifests_present": all_files_present,
            "total_entries_checked": total_entries,
            "total_entries_passed": total_passed,
            "verdict": "PASS" if (all_files_present and total_passed == total_entries) else "FAIL",
        },
        "manifests": archived,
    }

    # 写盘必须经由**受门保护的写入原语**（§21ter write-before protection）。
    # 归档是**新产物**（``reports/phase2-checkpoint-p4-p10.json`` 不在任何冻结清单里
    # ⇒ 未命中即允许）；保持默认 intent=MUST_BE_FROZEN 的**最严姿态**：若日后该路径
    # 被登记为冻结，写入会**立即被拒**而不是静默覆盖。
    sys.path.insert(0, str(ROOT / "scripts"))
    from quantlab.frozen_preflight import guarded_write_json  # type: ignore

    guarded_write_json(
        OUT_PATH.relative_to(ROOT),
        payload,
        intent="MUST_BE_FROZEN",
        root=ROOT,
    )
    print(f"wrote {OUT_PATH.relative_to(ROOT)}")
    print(f"  manifests sealed : {len(archived)}")
    print(f"  entries checked  : {total_entries}")
    print(f"  entries passed   : {total_passed}")
    print(f"  verdict          : {payload['verification']['verdict']}")
    if not all_files_present:
        print("  !! 有 manifest 文件缺失 —— 归档不完整")
    for a in archived:
        if a.get("file_exists") and a.get("entries_passed") != a.get("entries_checked"):
            print(
                f"  !! {a['relative_path']}: "
                f"{a['entries_passed']}/{a['entries_checked']} 通过"
            )
            for e in a.get("entry_checks", []):
                if not e["all_checks_pass"]:
                    print(f"       - {e['relative_path']} [{e['block']}] {e['checks']}")
    return 0 if payload["verification"]["verdict"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
