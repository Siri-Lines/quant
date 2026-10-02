"""一次性脚本：生成 reports/phase2-p14-changed-files.json（正确端点版）。

用守卫自身的 `_prev_endpoint_hash` 推导每个文件的真实 `sha256_before`，
避免手抄错误（P13 曾因手抄端点而断链）。

**位置**：`.tools/`（非 `scripts/`、非 `tests/`）。它依赖 `tests/regression/
test_wfo_regression.py` 的私有 helper，故不适合放进生产代码目录；保留于此
以便该轮清单可复现（重跑需先恢复当时的文件内容，因为 `sha256_after` 取自
**当时**的文件字节）。

**用法**：`./vbt/.venv/Scripts/python.exe .tools/gen_phase2_p14_manifest.py`
"""
from __future__ import annotations

import datetime as dt
import hashlib
import importlib.util
import json
from pathlib import Path

# 本脚本位于 <repo>/.tools/ ⇒ 仓库根是它的上一级。
ROOT = Path(__file__).resolve().parent.parent


def sha(rel: str) -> str:
    h = hashlib.sha256()
    with open(ROOT / rel, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


spec = importlib.util.spec_from_file_location(
    "_guard", ROOT / "tests" / "regression" / "test_wfo_regression.py"
)
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)


REASONS = {
    "scripts/quantlab/__init__.py": "导出 `frozen_preflight` 子模块（§21ter 接线）。",
    # 注意：`scripts/quantlab/frozen_preflight.py` 是**本轮新增**，只出现在 `added`，
    # 不得同时出现在 `changed`（否则「新增」与「改动」自相矛盾，且 before 恒为 None）。
    "scripts/quantlab/utils.py": (
        "`write_json` / `write_json_strict` 默认接入 frozen-path preflight（§21ter）。"
        "新增 `preflight` / `intent` 形参，默认 `preflight=True`。"
    ),
    "scripts/build_manifest.py": (
        "写盘前显式 `assert_writable`（§21ter）。**P13-D1 事故的直接防护点**："
        "默认目标 `manifest.json` 现被 fail-closed 拒绝。"
    ),
    "scripts/download_data.py": (
        "`write_raw_parquet` 写盘前过 frozen-path 门（§21ter）。RAW 仍为独占写入领域。"
    ),
    "scripts/resolve_universe.py": "`--write` 写出前过 frozen-path 门（§21ter）。",
    "scripts/build_segment_manifests.py": (
        "写出 segment_manifest 前过 frozen-path 门，intent=`AUTHORIZED_CURRENT_ROUND`（§21ter）。"
    ),
    "scripts/walk_forward.py": "JSON / 两份 CSV 写出前过 frozen-path 门（§21ter）。",
    "scripts/recompute_p11d1_metrics.py": "recompute 产物写出前过 frozen-path 门（§21ter）。",
    "scripts/run_dsr_wiring.py": "DSR 接线产物写出前过 frozen-path 门（§21ter）。",
    "scripts/run_ma_crossover_first_pass.py": "MA 首轮摘要写出前过 frozen-path 门（§21ter）。",
    "scripts/run_mean_reversion_second_pass.py": "MR 二轮摘要写出前过 frozen-path 门（§21ter）。",
    "scripts/smoke_vbt_backtest.py": "冒烟产物写出前过 frozen-path 门（§21ter）。",
    "scripts/run_freqtrade_smoke.py": "freqtrade 冒烟 stdout 写出前过 frozen-path 门（§21ter）。",
    "scripts/log_result.py": (
        "`append_row` 写盘（append 模式）前过 frozen-path 门（§21ter）。"
        "**注意**：`results.tsv` 是受保护路径 —— append-only 是它的合法变更模式，"
        "但仍须显式授权（intent=`AUTHORIZED_CURRENT_ROUND`），不得默认放行。"
    ),
    "scripts/quantlab/evaluation/schema.py": (
        "`write_evaluation_json`（evaluation 包的中心写盘原语）写盘前过 "
        "frozen-path 门（§21ter）—— 所有 Evaluation Output 的汇聚点。"
    ),
    "scripts/quantlab/evaluation/governance.py": (
        "`OOSLedger.record_evaluation` 写盘前过 frozen-path 门（§21ter）。"
    ),
    "scripts/quantlab/evaluation/is_validate.py": (
        "`IsValidateLedger._write` 写盘前过 frozen-path 门（§21ter）。"
    ),
    "scripts/quantlab/evaluation/param_freeze.py": (
        "`ParamFreezeLedger._write` 写盘前过 frozen-path 门（§21ter）。"
    ),
    "scripts/quantlab/evaluation/oos.py": (
        "TRUE_OOS 结果文件写出前过 frozen-path 门（§21ter，locked OOS 相关）。"
    ),
    "scripts/quantlab/trials.py": (
        "`TrialLedger.append` 写盘前过 frozen-path 门（§21ter）；仍保持 append-only。"
    ),
    "knowledge/phase2-canonical-protocol.md": (
        "新增 §21bis（P13-D1 资产损失登记，独立成节）与 §21ter（写入前防护契约）；"
        "版本 1.0.7 → 1.0.8（PATCH）。"
    ),
    "tests/regression/test_wfo_regression.py": (
        "守卫链扩展至 P14（`successor14` 块 + P14 专项守卫 + manifest.json 语义断言）。"
    ),
    "tests/acceptance/test_acceptance_criteria.py": (
        "A26/A27 与 §21bis 语义断言对齐（manifest.json 走语义级）。"
    ),
    "tests/unit/test_phase2_canonical_protocol.py": (
        "`test_change_scope_frozen_assets_unchanged` 的 `walk_forward.py` 硬编码端点"
        "更新为 P14 端点（§21ter 接线导致该脚本被合法改动）。"
    ),
}

SELF_REF = {"tests/regression/test_wfo_regression.py"}


def main() -> None:
    changed: dict = {}
    for rel in REASONS:
        before = guard._prev_endpoint_hash(rel, skip="PHASE_2_P14")
        after = sha(rel)
        rec = {
            "sha256_before": before,
            "sha256_after": None if rel in SELF_REF else after,
            "changed": True,
            "reason": REASONS[rel],
        }
        if rel in SELF_REF:
            rec["sha256_before"] = None
            rec["baseline_note"] = (
                "自指文件：无法登记自身哈希（不动点问题）。守卫跳过对其哈希校验。"
            )
        elif before is None:
            rec["first_time_entry"] = True
            rec["baseline_note"] = (
                "首次纳入守卫：此前不在任何 phase 清单 / Phase-1 基线 ⇒ before 留空。"
            )
        changed[rel] = rec

    added = {
        "scripts/quantlab/frozen_preflight.py": {
            "sha256": sha("scripts/quantlab/frozen_preflight.py"),
            "covered_by_hash_guard": False,
            "reason": "写入前防护内核（协议 §21ter）。",
        },
        "tests/unit/test_p14_frozen_path_preflight.py": {
            "sha256": sha("tests/unit/test_p14_frozen_path_preflight.py"),
            "covered_by_hash_guard": False,
            "reason": "P14 写入前防护测试（模拟冻结路径，不碰真实 locked OOS）。",
        },
    }

    doc = {
        "phase": "PHASE_2_P14",
        "generated_at_utc": dt.datetime.now(dt.timezone.utc)
        .replace(microsecond=0)
        .isoformat(),
        "latest_update_reason": "P13-D1 断裂的正式登记 + 通用写入前防护（用户授权 2026-09-26）",
        "authorization": "用户任务书：P13-D1 断裂的正式登记 + 通用写入前防护",
        "purpose": (
            "① 把 manifest.json 的冻结校验由字节级正式降级为语义级，并在协议中"
            "独立成节登记这次真实资产损失；② 建立通用写入前防护（frozen-path "
            "preflight），把所有写入类脚本的防护前移到写盘之前。"
        ),
        "predecessor_ledgers": ["reports/phase2-p13-changed-files.json"],
        "version_chain": "phase1 -> phase15 -> p4 -> ... -> p12 -> p13 -> p14",
        "changed": changed,
        "added": added,
        "regenerated_evidence": {
            "data/manifests/manifest.json": (
                "P13 曾就地覆盖（原始字节永久丢失，见 §21bis）。本轮**不重新生成**，"
                "仅将其冻结校验由字节级降级为语义级。"
            )
        },
        # 本轮新产出的交付报告（非策略证据；仅文档）。
        "new_reports": {
            "reports/phase2-p14-delivery.md": (
                "P14 交付报告：协议登记内容、台账记录、写入前防护实现、其它写入脚本"
                "纳入情况、测试结果、新发现缺陷。"
            )
        },
        # 这是本轮最重要的**语义登记**：manifest.json 的冻结校验方式由字节级
        # 正式降级为语义级（协议 §21bis）。单独成键，便于守卫直接断言，
        # 不淹没在 changed/regenerated_evidence 的散文里。
        "frozen_check_downgrade": {
            "path": "data/manifests/manifest.json",
            "from": "BYTE_IDENTICAL",
            "to": "SEMANTIC_DATA_VERSION",
            "authority": "knowledge/phase2-canonical-protocol.md §21bis",
            "data_version_archived": (
                "c20c4abc4836f705f6cc0a1fb9e9c4ca0cbaf687a4098218cbcf26bd289ee16b"
            ),
            "reason": (
                "Phase-1 原始字节在 P13 轮因 `build_manifest.py --universe` 的原地覆盖"
                "而**永久丢失**（不可逆、无字节相同副本）。这是**真实的历史资产损失**，"
                "不是常规变更；字节级断言已不可能满足。"
            ),
            "irreversible": True,
        },
        "write_before_protection": {
            "module": "scripts/quantlab/frozen_preflight.py",
            "module_version": "FROZEN-PREFLIGHT-0.1.0",
            "authority": "knowledge/phase2-canonical-protocol.md §21ter",
            "wired_scripts": sorted(
                rel for rel in REASONS if rel.startswith("scripts/")
            ),
            # §21ter 要求「所有写入类脚本」都接入。对仓库内**确有写盘能力**的脚本，
            # 下面两个是**经审查的例外**（不是遗漏）—— 记录在此以免被误认为漏网。
            # 判据：写入目标**在结构上不可能**是本仓冻结/受保护路径。
            "reviewed_exclusions": {
                "scripts/diskbench.py": (
                    "一次性磁盘基准诊断：只写入 `tempfile` 创建的临时目录，"
                    "写入路径在结构上不可能落入本仓冻结路径。"
                ),
                "scripts/fetch_freqtrade.py": (
                    "下载 Freqtrade 发行包到第三方 vendor 目录（`freqtrade/`），"
                    "不写本仓任何受冻结/受保护路径。"
                ),
            },
        },
        "not_modified_evidence": [
            # P14 是基础设施轮：写入前防护只**加**检查、不改台账内容。
            # 四份生产台账必须原样保留（由守卫从**证据层**强制，见 P14 专项测试）。
            "experiments/trial_ledger.tsv",
            "experiments/is_validate_ledger.json",
            "experiments/param_freeze_ledger.json",
            "experiments/oos_evaluation_ledger.json",
        ],
        "protocol_version_bump": {
            "file": "knowledge/phase2-canonical-protocol.md",
            "from": "1.0.7",
            "to": "1.0.8",
            "change_type": "PATCH",
            "reason": (
                "新增 §21bis（P13-D1 资产损失登记，独立成节）+ §21ter（写入前防护"
                "契约）。不开新裁定，不改判定逻辑/阈值/公式。"
            ),
            "sha256_before": guard._prev_endpoint_hash(
                "knowledge/phase2-canonical-protocol.md", skip="PHASE_2_P14"
            ),
            "sha256_after": sha("knowledge/phase2-canonical-protocol.md"),
            "protocol_version_before": "1.0.7",
            "protocol_version_after": "1.0.8",
            "change_class": "PATCH",
        },
    }

    out = ROOT / "reports" / "phase2-p14-changed-files.json"
    out.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {out}  changed={len(changed)} added={len(added)}")


if __name__ == "__main__":
    main()
