# Phase 2 P8 交付说明 —— UD-8 + UD-9（小修）

- **日期**：2026-09-24
- **授权**：用户任务书（UD-8 / UD-9 小修）
- **清单**：`reports/phase2-p8-changed-files.json`
- **协议**：`knowledge/phase2-canonical-protocol.md` `1.0.4` → `1.0.5`（patch）

---

## 1. 改了什么

### 1.1 UD-8 —— `append_completion.passed` 改为必填

**文件**：`scripts/quantlab/evaluation/is_validate.py`（`ISV-0.2.0` → `ISV-0.3.0`）

```python
# 之前
passed: bool = False,
# 现在
passed: bool,          # 必填，keyword-only，无默认值
```

**为什么不只是「改个默认值」**：原默认值 `False` 看似 fail-closed，但它的实际
后果是**把一次程序疏漏伪装成一次判定结论** —— 漏传与「明确判为不通过」在台账
里产生**结构完全相同**的记录，事后审计无法区分。改为必填后漏传直接 `TypeError`
（fail-fast），且**在写盘之前**抛出 ⇒ 台账里不留半条记录。

**调用点核查（授权第 1 条「同步检查代码库里所有现有调用点」）**：

| 调用点 | 位置 | 状态 |
|---|---|---|
| `run_is_validate` | `is_validate.py:517` | 本就显式传 `passed=bool(passed)` + `passed_reasons=...` —— **生产行为不变** |
| `_seeded_ledger` | `tests/unit/test_p3_true_oos.py:105` | 新增 `passed` 关键字参数（默认 `True`）并显式传值 |
| `append_completion` 直调 | `test_p3_true_oos.py:597` | 本就显式传 `passed=True` |
| `test_require_is_validate_passed_requires_system_record` | `test_p3_true_oos.py` | 依赖旧默认值改传 `passed=False`（语义不变） |

全库 grep 确认**无遗漏调用点**（`append_completion` 仅上述 4 处）。

### 1.2 UD-9 —— 冻结台账存参数原文（additive）

**文件**：`scripts/quantlab/evaluation/param_freeze.py`（`PFZ-0.1.0` → `PFZ-0.2.0`）

新记录字段：

```json
{
  "record_kind": "PARAMETER_FROZEN",
  "experiment_id": "...",
  "written_by": "SYSTEM",
  "parameters": "{\"fast\": 12, \"slow\": 26, \"fee\": 0.001}",   // ← 新增（原文）
  "parameters_hash": "<sha256 of parameters>"                      // ← 保留（指纹）
}
```

- **指纹用途不变**：`assert_parameters_match` 的快速比对仍是**字符串相等**，不需要解析原文。
- **原文用途**：事后审计 —— 直接回答「当初冻结的到底是哪组参数」，不必依赖外部文档。
- **二者同源**：新增 `param_text(parameters)`（canonical JSON，即 `param_hash` 所哈希的那个串）；`param_hash = sha256(param_text(...))`。因此「原文」与「指纹」在**构造上**不可能互相矛盾 —— 除非记录被事后手工篡改。
- **新增自检** `verify_freeze_record(rec)`：由 `rec["parameters"]` 重算指纹并比对，抓「改原文没改指纹 / 改指纹没改原文」两种篡改。
- **additive 边界**：既有字段一个不少；旧「指纹-only」记录**仍然有效**（`require_parameters_frozen` 与 `assert_parameters_match` 照常工作），只是 `verify_freeze_record` 返回 `False`（= 无原文可校验，**不是**不一致）。

### 1.3 协议 patch（`1.0.4` → `1.0.5`）

- 新增 v1.0.5 迁移注记，一句话说明 UD-8 / UD-9 两项小修及 patch 依据。
- §5.5 契约段追加两段：① 冻结记录「原文 + 指纹并存且同源」语义（含 `verify_freeze_record` 与 additive 声明）；② 固定口径「凡判定结果类字段一律不得有默认值」。
- **未新增任何裁定**：判据、门槛、允许/禁止均未变 ⇒ §16.2 patch。

### 1.4 哈希守卫接链

- 新建 `reports/phase2-p8-changed-files.json`（`changed`=5 / `added`=1）。
- `tests/regression/test_wfo_regression.py`：新增 `_phase2_p8_changed_files()`；`_authorized_change` 优先级 `P8>P7>P6>P5>P4>P15`；`_prev_endpoint_hash` 链条头部插入 P8；`test_untouched_files_match_frozen_baseline` 增 `PHASE_2_P8` 分支；P4/P5/P6/P7 四个测试各加 P8 继任分支；新增 `test_all_phase2_p8_declared_changes_are_verified` / `test_phase2_p8_does_not_modify_previous_ledgers` / `test_phase2_p8_freeze_record_is_auditable_from_text` / `test_phase2_p7_completion_passed_is_mandatory`。

---

## 2. 测试结果

```
tests = 868   failures = 0   errors = 0   skipped = 0
（本轮基线 855 → 868，新增 13）
```

**「无测试消失」纪律**（`(classname, name)` 集合差）：

```
baseline = 855   new = 868
disappeared = 0   added = 13
```

新增 13 项：

| 组 | 测试 |
|---|---|
| **UD-8**（5 项） | `test_append_completion_passed_has_no_default`（签名 default 为空 + KEYWORD_ONLY）、`test_append_completion_rejects_missing_passed`（漏传 `TypeError`，**台账零记录、文件不生成**）、`test_append_completion_requires_explicit_passed_even_when_false`、`test_run_is_validate_always_passes_passed_explicitly`、`test_phase2_p7_completion_passed_is_mandatory`（回归层） |
| **UD-9**（6 项） | `test_freeze_record_stores_parameter_text_alongside_hash`（原文可读出 + 解析回来 == 冻结参数 + 重算指纹相符 + verify 为真）、`test_parameter_text_is_canonical_key_order_independent`、`test_verify_freeze_record_detects_tampering`（两种篡改均被识破）、`test_verify_freeze_record_is_false_for_legacy_hash_only_record`（additive）、`test_freeze_record_text_is_additive_not_a_second_source_of_truth`、`test_phase2_p7_freeze_record_is_auditable_from_text`（回归层） |
| **守卫接链**（2 项） | `test_all_phase2_p8_declared_changes_are_verified`、`test_phase2_p8_does_not_modify_previous_ledgers` |

**用户点名的两条场景**（授权第 3 条）均已覆盖：
- 「`passed` 缺失时报错」→ `test_append_completion_rejects_missing_passed` +
  `test_append_completion_passed_has_no_default`。
- 「台账记录里能读出参数原文且与指纹一致」→
  `test_freeze_record_stores_parameter_text_alongside_hash` +
  `test_freeze_record_text_is_additive_not_a_second_source_of_truth`。

其它确认：协议测试 `test_phase2_canonical_protocol.py` 127 项全通过；
`test_reason_code_coverage.py` 通过（`ReasonCode` 恒 39）；
回归层 `test_wfo_regression.py` 53 项全通过（49 → 53）。

---

## 3. 新发现的缺陷

### 3.1 「沉默的默认值」是一个**类别**缺陷，不止 `passed` 一处

UD-8 暴露的模式值得推广：**凡「判定结果 / 结论 / 决策」类字段，默认值都是缺陷**。
默认值把「未提供」与「明确提供了某个值」折叠成同一状态，使**程序疏漏**与
**实质性判定**在记录里不可区分。本项目里这类字段至少还有：

| 字段 | 当前是否有默认值 | 影响 |
|---|---|---|
| `append_revocation.invalidates_parameters` | 有（`False`） | 撤销理由的强度被折叠 |
| `append_revocation.invalidates_window` | 有（`False`） | 同上 |
| `freeze_parameters.strategy_id/version/...` | 有（`""`） | 归属信息可静默缺失 |

**建议（需新裁定，本轮不做）**：对「结论类」字段统一采用「必填（允许显式传
`False`/`""`）」而非「有默认值」。注意这不等于「不许为空」——`False` 仍是合法
判定结果，只是**必须被明确写出来**。

### 3.2 `verify_freeze_record` 的 `False` 有两种含义

`False` 既表示「原文与指纹不一致」（篡改）也表示「没有原文」（旧记录）。
调用方必须**额外**检查 `"parameters" in rec` 才能区分。当前实现已在 docstring
写明，但这是一个**容易误读的接口**：一个「审计结论」型函数用同一个返回值表达
「没事」与「没查」是危险的。**建议（需裁定）**：改为返回 `bool | None`
（`None` = 无原文），或返回带 `reason` 的结构。本轮**未改**，因为改返回类型是
破坏性接口变更，超出「小修」范围。

### 3.3 旧记录的「可审计性不可追溯补全」

UD-9 是 additive 的，因此**已经写过的**冻结记录不会有 `parameters` 字段。
当前生产环境还没有冻结台账（见 3.4），所以实际影响为零；但这条规则需要写明：
**一旦生产开始写冻结记录，事后无法为历史记录补原文**（那会破坏「记录不可变」）。
这不构成缺陷，只是 additive 变更固有的边界。

### 3.4 生产台账仍未产生（沿用 P7 观察）

`experiments/` 下仍只有 `walk_forward_*`，**没有** `is_validate_ledger.json` /
`param_freeze_ledger.json`。UD-8/UD-9 的全部语义目前只在测试里被行使。
这正是「下一轮该接真实策略」的直接理由。

### 3.5 `IR-2` 沿用未修（与 P7 同）

`walk_forward.py` 仍不在 `code_version` scope，故本轮的 `code_version` 不覆盖
本轮改动。属已登记缺口，未动。

---

## 4. 涉及文件

**生产代码**（`changed`）
- `scripts/quantlab/evaluation/is_validate.py` `40fd9c78…` → `05e84fc1…`
- `scripts/quantlab/evaluation/param_freeze.py` `95c38587…` → `6128a4c6…`
- `scripts/quantlab/evaluation/__init__.py` `e3af3503…` → `95617f43…`

**测试**
- `tests/unit/test_p3_true_oos.py` `8b0de712…` → `422cbc7c…`（35 → 44 项）
- `tests/regression/test_wfo_regression.py` `df774be0…` → `a4991a86…`（49 → 53 项）

**文档 / 清单**
- `knowledge/phase2-canonical-protocol.md` `1.0.4` → `1.0.5`（`25f27c82…` → `7b79714b…`）
- `reports/phase2-p8-changed-files.json`（新增）
- `reports/phase2-p8-delivery-notes.md`（本文件）

**未改动（对照）**：`oos.py`（P8 未触及）、所有历史清单、`configs/*`、
`results.tsv`、`data/manifests/*`、`experiments/walk_forward_*`。

---

## 5. 明确不做（按授权）

- 未开新的 IR 修复。
- 未接真实策略。
- 未开新协议裁定（仅 patch 号 + 一句话说明）。
- 未定义任何性能阈值。
- 未改 `IS_VALIDATE_PASSED` 判定语义（`INSUFFICIENT_DATA` 仍不算流程失败）。
- 3.1 / 3.2 两条建议**未实施** —— 它们需要用户裁定，且 3.2 属破坏性接口变更。

---

## 6. 下一步（唯一建议）

**接一个真实策略，跑一次完整流程**（`IS_Train → IS_Validate → Freeze → TRUE_OOS`）。

理由：治理骨架在本轮后已足够扎实 —— 三项 TRUE_OOS 证明（`IS_VALIDATE_COMPLETED`
/ `IS_VALIDATE_PASSED` / `PARAMETER_FROZEN`）全部有系统写入台账支撑、全部有
fail-closed 前置检查、全部有哈希守卫。但**这些机制至今从未被真实数据流经**
（见 3.4）。继续挖治理缺口的边际收益已经很低，而「机制在真实路径上是否可用」
这个问题的价值很高。

不做的事：不再新开 IR，不再列「还需要裁定什么」清单。
