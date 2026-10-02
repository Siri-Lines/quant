"""一次性脚本：生成 reports/phase2-p15-changed-files.json（横截面策略迭代轮）。

用守卫自身的 `_prev_endpoint_hash` 推导每个文件的真实 `sha256_before`，
避免手抄错误（P13 曾因手抄端点而断链）。

**位置**：`.tools/`（非 `scripts/`、非 `tests/`），与 P14 生成器同规格。

**用法**：`./vbt/.venv/Scripts/python.exe .tools/gen_phase2_p15_manifest.py`
"""
from __future__ import annotations

import datetime as dt
import hashlib
import importlib.util
import json
from pathlib import Path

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
    "scripts/quantlab/frozen_preflight.py": (
        "把默认「当前轮」清单由 P14 推进到 P15（`_DEFAULT_CURRENT_ROUND_MANIFEST`）；"
        "生产脚本据此把写入授权对到本轮清单，而非已过期的 P14 清单。"
    ),
    "scripts/quantlab/trials.py": (
        "**P15-D1 缺陷修复**：`TrialLedger.append` 原先只在文件为空时写表头 ⇒ "
        "当 schema 由 38 列 additive 扩到 47 列后，旧账本收到 47 列新行会变成"
        "「38 列表头 + 47 列行」的损坏状态，`load()` 抛 ParserError。"
        "新增 `_migrate_header_if_needed`：按 §20.6 把旧表头与既有行**补空串**"
        "对齐到当前列数（additive/backward compatible，不改任何既有字段值）。"
    ),
    # ---- 后继续任：因 P15 事实前进而必须同步的历史守卫（P15 授权改动）----
    "tests/unit/test_dsr_n_multiple_testing.py": (
        "**后继续任同步**：该文件含「生产 dsr_n == 2」的活体事实断言；P15 合法把 "
        "dsr_n 推到 272（270 条横截面网格），断言必须随事实前进为 272 且注明由来。"
    ),
    "tests/unit/test_p13_cross_sectional_infrastructure.py": (
        "**后继续任同步**：把两条「P13 本身未写策略 / 未注册 trial」的负向断言"
        "改为**只看 P13 自己的清单**（而非当前文件系统状态），以便 P15 首次真正"
        "实现横截面策略时不被历史断言误伤；并放宽「台账恰好 2 条」为「≥2 且历史行仍在」。"
    ),
    "scripts/quantlab/strategies/__init__.py": (
        "导出 `cross_sectional` 策略符号（P15 第三个真实策略，加 `cs_`/`CS_` 前缀避免同名冲突）。"
    ),
    "knowledge/phase2-canonical-protocol.md": (
        "版本 1.0.8 → 1.0.9（PATCH）：新增 §21quater 迁移注记，说明 P15 把"
        "「横截面策略 IS_Train 迭代」这一**执行动作**登记为已发生，不改任何裁定。"
    ),
    "tests/regression/test_wfo_regression.py": (
        "守卫链扩展至 P15（`successor15` 块 + P15 专项守卫 + P14 `dsr_n==2` 断言"
        "随事实前进为「P14 当时为 2」）。"
    ),
    # ---- 四份生产台账：本轮**以 append 模式增长**（非重写） ----
    # 它们全部命中冻结清单，故必须由**当期**清单 `changed` 显式授权
    # （§21ter.3(a)：历史轮登记不授权本轮写入）。
    "experiments/trial_ledger.tsv": (
        "P15 迭代在 IS_Train 上尝试 270 个参数组合，逐格追加一条 T-01 trial"
        "（append-only）。既有 2 条历史行逐字节不变。"
    ),
    "experiments/is_validate_ledger.json": (
        "P15 终局对横截面组合权益执行 IS_Validate，系统追加一条记录（append-only）。"
    ),
    "experiments/param_freeze_ledger.json": (
        "P15 终局冻结选定版参数，系统追加一条 PARAMETER_FROZEN 记录（append-only）。"
    ),
    "experiments/oos_evaluation_ledger.json": (
        "P15 终局执行 TRUE_OOS（一次性），系统追加一条记录（append-only）。"
    ),
}

SELF_REF = {"tests/regression/test_wfo_regression.py"}


def main() -> None:
    changed: dict = {}
    for rel in REASONS:
        before = guard._prev_endpoint_hash(rel, skip="PHASE_2_P15")
        rec = {
            "sha256_before": before,
            "sha256_after": sha(rel),
            "changed": True,
            "reason": REASONS[rel],
        }
        if rel in SELF_REF:
            rec["sha256_before"] = None
            rec["sha256_after"] = None
            rec["self_referential"] = True
            rec["baseline_note"] = (
                "自指文件：无法登记自身哈希（不动点问题，实测 8 轮不收敛）。"
                "守卫跳过对其哈希校验。"
            )
        elif before is None:
            rec["sha256_after"] = sha(rel)
            rec["first_time_entry"] = True
            rec["baseline_note"] = (
                "首次纳入守卫：此前不在任何 phase 清单 / Phase-1 基线 ⇒ before 留空。"
            )
        changed[rel] = rec

    added = {
        "scripts/quantlab/strategies/cross_sectional.py": {
            "sha256": sha("scripts/quantlab/strategies/cross_sectional.py"),
            "covered_by_hash_guard": False,
            "reason": "横截面市场中性多空策略模块（P15 第三个真实策略）。",
        },
        "scripts/run_cross_sectional_iteration.py": {
            "sha256": sha("scripts/run_cross_sectional_iteration.py"),
            "covered_by_hash_guard": False,
            "reason": (
                "IS_Train 迭代 harness：270 格完整网格逐格评估并**逐格登记** trial"
                "（T-01，counts_toward_dsr_n 由 §2.4 矩阵派生）。"
            ),
        },
        "scripts/run_cross_sectional_final.py": {
            "sha256": sha("scripts/run_cross_sectional_final.py"),
            "covered_by_hash_guard": False,
            "reason": "终局脚本：IS_Validate → Freeze → TRUE_OOS（一次性）+ 重算 DSR。",
        },
        "tests/unit/test_cross_sectional_strategy.py": {
            "sha256": sha("tests/unit/test_cross_sectional_strategy.py"),
            "covered_by_hash_guard": False,
            "reason": "横截面策略模块单测（防未来函数 / 市场中性 / 网格登记不变式）。",
        },
        "tests/unit/test_p15_cross_sectional_iteration.py": {
            "sha256": sha("tests/unit/test_p15_cross_sectional_iteration.py"),
            "covered_by_hash_guard": False,
            "reason": "P15 迭代与登记契约测试（每版必登记、无跳过分支、dsr_n 口径）。",
        },
    }

    doc = {
        "phase": "PHASE_2_P15",
        "generated_at_utc": dt.datetime.now(dt.timezone.utc)
        .replace(microsecond=0)
        .isoformat(),
        "latest_update_reason": "横截面策略 IS_Train 迭代（用户授权 2026-09-26）",
        "authorization": "用户任务书：授权：横截面策略——正式开始 IS_Train 迭代",
        "purpose": (
            "在 40 标的宇宙上实现并迭代一个市场中性横截面多空策略："
            "① 每尝试一版参数/排序方式都登记为 T-01 trial；"
            "② 选出一版冻结，走 IS_Validate → Freeze → TRUE_OOS；"
            "③ 重算 DSR（dsr_n 应由 2 升至 3）。"
        ),
        "predecessor_ledgers": ["reports/phase2-p14-changed-files.json"],
        "version_chain": "phase1 -> phase15 -> p4 -> ... -> p13 -> p14 -> p15",
        "changed": changed,
        "added": added,
        # ---- P15 核心：台账因**追加**新 trial 而改变（append-only，非重写） ----
        "ledger_append_authorization": {
            "path": "experiments/trial_ledger.tsv",
            "mode": "APPEND_ONLY",
            "authority": "knowledge/phase2-canonical-protocol.md §20.1 + §21quater",
            "reason": (
                "P15 迭代在 IS_Train 上尝试 270 个参数组合，每格登记一条 T-01 trial。"
                "台账以 append 模式增长，既有 2 条历史行**逐字段不变**"
                "（append-only 不可销毁历史）。注：本轮实测暴露 P15-D1（表头未随"
                "schema 38→47 列迁移），已修复为 additive 表头迁移：旧表头与既有行"
                "补空串对齐，**不改任何既有字段值**。"
            ),
            "expected_new_rows": 270,
            "rows_before": 2,
            "rows_after_actual": 272,
            "actual_new_rows": 270,
            "dsr_n_before": 2,
            "dsr_n_after": 272,
            "dsr_n_note": (
                "协议 §3.1 的 dsr_n = COUNT(unique trial_id WHERE counts_toward_dsr_n==true)。"
                "每一个被尝试的参数网格（T-01）都计 1 ⇒ 272（2 历史 + 270 横截面网格）。"
                "用户任务书写的「应涨到 3」是指**策略族**由 2（MA/MR）增至 3（+横截面），"
                "而 dsr_n 的计数单位是 trial_id、不是策略族；两者口径不同，本清单按协议口径登记。"
            ),
        },
        "new_reports": {
            "reports/phase2-p15-delivery.md": (
                "P15 交付报告：迭代轮数、每轮思路变化、最终排序方式与参数、"
                "台账 trial 总数、dsr_n 变化、TRUE_OOS 结果、测试结果、新缺陷。"
            ),
            "reports/phase2-cross-sectional-is-train/is_train_iteration_summary.json": (
                "IS_Train 迭代摘要（270 版指标 + 选择结果 + dsr_n 前后）。"
            ),
            "reports/phase2-cross-sectional-true-oos/final_summary.json": (
                "终局摘要（IS_Validate / Freeze / TRUE_OOS / DSR）。"
            ),
            "reports/phase2-cross-sectional-true-oos/true_oos_evaluation.json": (
                "TRUE_OOS 正式评估产物。"
            ),
        },
        # ---- 终局（冻结 → 验证 → TRUE_OOS）的可审计回执 ----
        "cross_sectional_final": {
            "experiment_id": "EXP-20260926-02-cs-final",
            "selected_trial_id": "EXP-20260926-01-cs-is-iter::is-train::momentum-w72-q8-r336-equal_weight",
            "frozen_parameters": {
                "signal_family": "momentum",
                "ranking_window": 72,
                "n_quantiles": 8,
                "rebalance_frequency": 336,
                "weighting": "equal_weight",
            },
            "parameters_hash": "308625b4117a20f854930d8581e25c725a89f1f55e99571a8d220cc48eb58ed3",
            "is_validate_passed": True,
            "is_validate_status": "INSUFFICIENT_DATA（§7 契约：数据属性，非流程失败）",
            "param_frozen": True,
            "true_oos_oneshot": True,
            "true_oos_result_hash": "05f253c3fc7d2c283af3a4e060747b05d004f559a406622c19239027638cf638",
            "true_oos_metrics": {
                "total_return": 0.9337712854442493,
                "sharpe": 2.1334000054665467,
                "max_drawdown": -0.19811281198295083,
                "cagr": 0.7572892231380068,
                "n_observations": 10248,
            },
            "dsr": {
                "method": "BLP2014-DSR",
                "method_version": "dsr@DSR-1.0.0",
                "dsr_n": 272,
                "value": 0.10072056701593504,
                "status": "COMPLETED",
            },
            "note": (
                "TRUE_OOS 为一次性评估；重复运行被系统 fail-closed 拒绝"
                "（IS_VALIDATE_ALREADY_CLOSED / PARAMETERS_ALREADY_FROZEN /"
                " OOS_ALREADY_EVALUATED）。选定版 trial 在迭代中已登记，终局为幂等 no-op。"
            ),
        },
        "not_modified_evidence": [
            # 本轮**不重写**这些文件（只读 / 从未被本轮回写）。
            "data/manifests/manifest.json",
            "configs/universe.yaml",
            "configs/split_config.yaml",
            "data/raw/binance/futures",
        ],
        # ---- §21ter 写盘前防护的**跨轮累积**登记（本期新增两个已接线脚本）----
        "write_before_protection": {
            "module": "scripts/quantlab/frozen_preflight.py",
            "authority": "knowledge/phase2-canonical-protocol.md §21ter",
            "wired_scripts": [
                "scripts/run_cross_sectional_iteration.py",
                "scripts/run_cross_sectional_final.py",
            ],
        },
        "protocol_version_bump": {
            "file": "knowledge/phase2-canonical-protocol.md",
            "from": "1.0.8",
            "to": "1.0.9",
            "change_type": "PATCH",
            "reason": (
                "新增 §21quater 迁移注记：登记 P15「横截面策略 IS_Train 迭代」这一"
                "**执行动作**（及其 270 条 T-01 trial 的登记口径）。不开新裁定，"
                "不改任何判定逻辑/阈值/公式。"
            ),
            "sha256_before": guard._prev_endpoint_hash(
                "knowledge/phase2-canonical-protocol.md", skip="PHASE_2_P15"
            ),
            "sha256_after": sha("knowledge/phase2-canonical-protocol.md"),
            "protocol_version_before": "1.0.8",
            "protocol_version_after": "1.0.9",
            "change_class": "PATCH",
        },
    }

    out = ROOT / "reports" / "phase2-p15-changed-files.json"
    out.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {out}  changed={len(changed)} added={len(added)}")


if __name__ == "__main__":
    main()
