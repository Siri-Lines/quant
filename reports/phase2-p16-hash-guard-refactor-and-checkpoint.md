# P16 — 哈希守卫机制重构 + 历史检查点归档

> **轮次**：Phase 2 / P16（2026-09-27）
> **授权**：「授权：哈希守卫机制重构 + 历史检查点归档」（三部分）+ 策略开发提示词两条硬性要求
> **性质**：**机制重构 + 归档 + 协议约定**。**不新增/修改任何评估裁定，不改变任何历史事实，不重跑任何实验。**
> **最终测试**：全量 **1102 cases / 1099 passed / 0 failed / 3 skipped**；守卫 **129 cases / 0 failed / 3 skipped**。

---

## 0. 一眼结论

| 部分 | 交付物 | 验收标准 | 结果 |
|---|---|---|---|
| ① 统一查询替代 successorN 链 | `tests/regression/test_wfo_regression.py` 新增查询函数族与校验原语 | **判定结果零变化** | ✅ 129 cases 逐条一致；81 个被声明文件新旧解析 **0 处不一致**；全量 1102 cases **集合完全相同** |
| ② P4–P10 历史检查点归档 | `reports/phase2-checkpoint-p4-p10.json` + 构建脚本 | 逐文件校验通过后**原样封存** | ✅ 8 份 manifest / **72 条 checked = 72 passed** / verdict **PASS** |
| ③ 攒批提交写进协议 | `knowledge/phase2-canonical-protocol.md` §21sexies | 只写文档、无代码 | ✅ 协议 `1.0.11` → **`1.0.12`**（PATCH） |
| 附：策略开发两条硬性要求 | 同文件 §21septies | — | ✅ |

**新发现缺陷 1 项**：归档构建脚本初版直接写盘未接线，被既有 `test_phase2_p14_write_script_coverage_is_complete` 抓出 → 已修（**守卫正常工作，非守卫缺陷**）。

---

## 1. 第一部分：把「逐轮 successor 手工链」改成「自动扫描最新声明值」

### 1.1 重构前的病

每一轮 phase 测试里都手写一段镜像判断链：

```python
if phase == "PHASE_2_P15":
    ...
elif phase == "PHASE_2_P14":
    ...
elif phase == "PHASE_2_P13":
    ...
# ……一直到 P4，共 12 段
```

后果：**同一件事实（「某文件当前应匹配哪个哈希」）被抄写了 12 遍**。每开一轮就要在**所有**旧链里插一段 `successorN`，漏插就会把「被后续期合法改动的文件」误判成漂移。

### 1.2 重构后的语义

> **一个文件当前应匹配的权威哈希 = 该文件在全部清单里最后一次被声明为「变更后」的值。**
> 不区分「第几轮声明的」，只取时间线上最新的一条。

### 1.3 新增的统一查询函数族

| 函数 | 作用 |
|---|---|
| `_PHASE_ORDER_NEWEST_LAST` | 从旧到新的期次列表（单一事实来源） |
| `_AFTER_KEYS = ("sha256_after", "sha256")` | 兼容两套键名（P4/P5/P6/P13 用前者，P9–P12/P14/P15 用后者） |
| `_record_after_hash(rec)` | 从一条记录里取出「变更后」哈希 |
| `_latest_declared_record(rel)` | **核心**：该文件在全部清单里最后一次被声明为「变更后」的记录（含归档兜底） |
| `_latest_declared_after(rel)` / `_latest_declared_phase(rel)` | 上述记录的两个投影 |
| `_phase15_declared_record(rel)` | 单独取 Phase 1.5 端点的记录 |
| `_latest_declared_record_with_phase15(rel)` | 并入 Phase 1.5 的完整「最新」查询 |
| `_latest_protocol_version_after()` | 最近一期声明的协议终点版本 |

### 1.4 新增的统一校验原语

| 原语 | 作用 |
|---|---|
| `_ancestor_endpoint_record(rel, *, skip)` | 「紧邻上一期端点」查询（`skip` 之后**截断**，不越位） |
| `_verify_latest_successor(rel)` | 统一 successor 判定（替换全部手写块） |
| `_check_self_linked_record_chain(rel)` | 单条记录自洽性（起点衔接链） |
| `_endpoint_and_origin_chain_ok(rel)` | 「端点 + 起点」双查合一 |
| `_p4_exception_chain_ok(rel, rec)` | P4 历史遗留下的已知例外（自指 / P9 占位 `changed=false` / P6 双链） |

### 1.5 被替换的测试（判定内容一字未改）

- `test_untouched_files_match_frozen_baseline`（各期特有分支仍保留，**但它们校验的是「起点不可追溯性」，不属于 successor 链**）
- `test_declared_not_in_baseline_files_match_their_after_hash`
- `test_all_phase2_p4/p5/p6/p7/p8/p9/p10/p11/p12_declared_changes_are_verified`
- 三处协议版本测试（`p12/p13/p15_records_protocol_patch_bump`）改用 `_latest_protocol_version_after()`

### 1.6 等价性证明 —— **这是重构唯一验收标准**

**证据 ①（守卫文件逐条一致）**

| | cases | passed | failed | skipped |
|---|---|---|---|---|
| 重构前（`before.xml`） | 129 | 126 | 0 | 3 |
| 重构后（`guard_final.xml`） | 129 | 126 | 0 | 3 |

`(classname, name)` **集合完全相同**，逐条状态相同。

**证据 ②（新旧两条实现逐条 diff）**

用一个独立脚本对**每一个**被任一清单声明的文件，同时跑：
- **旧实现**：P4–P16 全期扫描；
- **新实现**：P11+ 主扫描 + 归档兜底；

比较两者给出的 `(phase, sha256_after)`：

```
文件总数: 81
解析结果不一致数: 0
RESULT: EQUIVALENT
```

**证据 ③（全量回归逐条对比）**

| | cases | passed | failed | skipped |
|---|---|---|---|---|
| P16 登记前（`final_full.xml`） | **1102** | 1093 | 6 | 3 |
| P16 登记后（`after_full_p16.xml`） | **1102** | **1099** | **0** | 3 |

`(classname, name)` **集合完全相同**（`set(old) == set(new)` 为 `True`）。状态变化**恰为 6 条**，全部是「失败 → 通过」：

| 测试 | 变化 | 原因 |
|---|---|---|
| `test_phase2_p12_records_protocol_patch_bump` | failed → passed | P16 登记后版本链自洽 |
| `test_phase2_p13_records_protocol_patch_bump` | failed → passed | 同上 |
| `test_phase2_p15_records_protocol_patch_bump` | failed → passed | 同上 |
| `test_phase2_p15_manifest_is_wellformed` | failed → passed | 改为「最近一期优先」语义 |
| `test_all_phase2_p12_declared_changes_are_verified` | failed → passed | 同上 |
| `test_untouched_files_match_frozen_baseline[knowledge/phase2-canonical-protocol.md]` | failed → passed | 补 P16 分支 |

> **结论：没有任何一条测试的判定结果发生「因重构而变」的变化。** 6 条失败本身就是「改了协议/守卫却未登记」的**真实漂移**（守卫正确报警），登记后自然转绿。

---

## 2. 第二部分：历史检查点归档（P4–P10）

### 2.1 归档范围

**P4 到 P10**（严格照用户授权原文）。未擅自扩大；用户保留「以后再逐步扩大」的权利。

### 2.2 封存前的一次性逐文件校验

8 份 manifest 共 **72 条**条目，逐条校验：文件存在 / 登记了变更后哈希 / 理由非空 / before–after 关系成立。三类**书面豁免**被正确识别（不视作失败）：

1. `covered_by_hash_guard: false`（本轮新增产物）
2. `not_snapshotted_before_p4: true`（首纳条目）
3. 自指文件 / 带 `baseline_note` 的报告类条目

**结果：72 checked / 72 passed / verdict = PASS。**

| # | phase | manifest | changed | added | prod | checked | passed | sha256 |
|---|---|---|---|---|---|---|---|---|
| 1 | PHASE_2_P4 | `reports/phase2-p4-baseline.json` | 0 | 0 | 32 | 0 | 0 | `eae044d19f60…` |
| 2 | PHASE_2_P4 | `reports/phase2-p4-changed-files.json` | 15 | 8 | 0 | 23 | 23 | `4417e957e6be…` |
| 3 | PHASE_2_P5 | `reports/phase2-p5-changed-files.json` | 5 | 6 | 0 | 11 | 11 | `369db08fbaf1…` |
| 4 | PHASE_2_P6 | `reports/phase2-p6-changed-files.json` | 4 | 2 | 0 | 6 | 6 | `f0a33cba3869…` |
| 5 | PHASE_2_P7 | `reports/phase2-p7-changed-files.json` | 6 | 2 | 0 | 8 | 8 | `16a6662f6fbd…` |
| 6 | PHASE_2_P8 | `reports/phase2-p8-changed-files.json` | 5 | 1 | 0 | 6 | 6 | `d55dfac33a18…` |
| 7 | PHASE_2_P9 | `reports/phase2-p9-changed-files.json` | 4 | 4 | 0 | 8 | 8 | `a3bb6eccbc26…` |
| 8 | PHASE_2_P10 | `reports/phase2-p10-changed-files.json` | 6 | 4 | 0 | 10 | 10 | `3eca711814b4…` |

> 第 1 行是 **P4-baseline**：它的 `production_code` 区块是 32 个文件的**开工前快照**，**不构成「被声明为变更后」**，因此不做「变更后」校验（0 checked 是正确的）。

### 2.3 归档产物

- **文件**：`reports/phase2-checkpoint-p4-p10.json`（只读封存）
  - sha256 = `d650a4644b2a1373f9fe4b229e1be3ef954cb51fca57e0563fb4acf7148ab94b`
  - 内容：8 份 manifest 的 **`manifest_raw` 原文** + 每份的 `entry_checks` + `manifest_sha256` + `sealed_at_utc`（`2026-09-27T01:17:47Z`）+ `code_version`
- **构建脚本**：`scripts/build_phase2_checkpoint_p4_p10.py`
  - sha256 = `3ab7c4b3fe833314240ec22dcf5b0639df4612f001a18e99bc00646b92a60698`
  - 只读原 manifest；写盘经 `guarded_write_json`

### 2.4 归档后的查询语义

```
_latest_declared_record(rel):
    主扫描 _SCAN_PHASES（只含 P11 起）
    未命中 → 回退 _sealed_checkpoint_after(rel)（从归档读 P4–P10 端点）
```

- 此后**不再逐文件回溯扫描已归档部分**（省算力、语义不变）。
- 查询历史真相**直接打开归档文件看**，不需要一套还在运行的机制去验证它。

### 2.5 ⚠️ 一条关键约束（本轮踩到过）

> **归档索引只扫 `changed` / `added` 区块，绝不索引 P4-baseline 的 `production_code`。**

`production_code` 是「**开工前快照**」，不是「被声明为变更后」。若索引它，`verify_isolation.py`（只在 Phase 1.5 声明过）、`adapters.py`（只在 `production_code` 里）会被误判成漂移 —— 实测曾导致 126 passed 掉线，剔除后复原。

### 2.6 归档**不改变、不删除任何历史事实**

- 原 8 份 manifest **一字未改**、仍可读；
- 归档只是把「**验证机制持续对它保持警觉**」变成「**一次性验证后封存**」；
- 归档**不自描述**：其内部记的 `manifest_sha256` 是**封存时**各原 manifest 的哈希（历史事实），而非自身哈希；自身哈希登记在 `reports/phase2-p16-changed-files.json`。

### 2.7 风险量化（归档后只覆盖 P11+ 的影响）

- 有 **25 个文件**的「最后声明」落在 P4–P10 区间内。
- 其中**磁盘哈希与 P4–P10 端点不符者 = 0 个**。
- 且归档 `manifest_raw` 保留了完整原文 ⇒ 任何未来需要回溯的查询都完全可复现。

---

## 3. 第三部分：把「攒够几个小改动再一起提交」定为标准工作方式

### 3.1 协议条款 §21sexies（新增）

> **日常小修复、小裁定尽量攒到 2–3 个一起提交为一轮**，不要发现一个就开一轮。
> **五类必须立刻处理**、不受攒批约束的严重问题：look-ahead（未来函数/时点不一致）、look-ahead 数据泄漏、冻结/隔离被破坏、历史事实被改写、fail-open 判定。

**不需要代码实现** —— 只写进协议文档（已按要求执行）。

### 3.2 协议条款 §21septies（新增，策略开发两条硬性要求）

**要求 ①：可优化参数必须放在信号生成函数里，禁止放进指标计算函数。**

- 所有用 `IntParameter` / `DecimalParameter` / `CategoricalParameter` 声明的可优化参数，
  **只能在 `populate_entry_trend` / `populate_exit_trend` 里被引用**，
  **禁止**出现在 `populate_indicators`。
- **原因**：指标计算函数结果会被**缓存**，不随每个 hyperopt epoch 重算；若参数出现在这里，
  hyperopt 跑几百 epoch 实际一直用同一组初始值 —— **不报错、表面正常，但优化完全没生效**。
- **义务**：写完代码后必须**人工检查每一个声明的可优化参数**，确认它在信号生成函数里，
  并在**交付报告里逐个列出核对结果**。

**要求 ②：必须运行内置的未来函数检测工具作为独立自检，不能仅凭代码审查自证清白。**

- 策略写完、参数优化完成后，必须运行框架自带的偏差检测工具
  （`lookahead-analysis`、`recursive-analysis`），并将**原始输出完整贴出**，
  不能只口头总结「没问题」。
- 若检测报出偏差，必须先修复、重新检测确认通过，再继续后续参数优化或回测，
  **不允许跳过或用「我觉得逻辑是对的」代替工具检测结果**。

---

## 4. 协议变更

| 项 | 值 |
|---|---|
| 文件 | `knowledge/phase2-canonical-protocol.md` |
| 版本 | `1.0.11` → **`1.0.12`** |
| change_class | **PATCH**（wording/additive，不改任何既有裁定） |
| sha256_before | `194103a2ca4c1d24089ad7d945388e414bf58c4145f6196b2f4c58b77be11366` |
| sha256_after | `786eb1e52156b9bf4d43adc38c7d56cb2ce1dfbbfa7cef6a693fcf6881ac3f39` |
| 新增 | §21sexies（攒批提交）、§21septies（策略开发两条硬性要求） |
| 未改 | 任何判定逻辑 / 阈值 / 公式 / 门槛 —— **全部一字未动** |

---

## 5. 清单登记

`reports/phase2-p16-changed-files.json`（sha256 `00505e5b65a74371…`）登记本轮全部改动：

| 区块 | 文件 | 说明 |
|---|---|---|
| `changed` | `tests/regression/test_wfo_regression.py` | 自指（`self_referential: true` + `baseline_note`），不动点豁免 |
| `changed` | `knowledge/phase2-canonical-protocol.md` | before `194103a2…` → after `786eb1e5…` |
| `added` | `scripts/build_phase2_checkpoint_p4_p10.py` | `covered_by_hash_guard: false`（下一轮正式纳入） |
| `added` | `reports/phase2-checkpoint-p4-p10.json` | 同上 |

同时把 `("PHASE_2_P16", "phase2-p16-changed-files.json")` 追加进 `_PHASE_ORDER_NEWEST_LAST`、
`_authorized_change()` 的优先级链（`P16 > P15 > … > P4`）。

---

## 6. 测试结果

| 范围 | cases | passed | failed | skipped |
|---|---|---|---|---|
| 守卫文件（`test_wfo_regression.py`） | 129 | 126 | 0 | 3 |
| **全量（`tests/`）** | **1102** | **1099** | **0** | **3** |

- 与 P15 基线（1099 passed / 3 skipped）**一致**：本轮为机制/文档/归档轮，**无新增测试用例**、**无测试消失**。
- 3 个 skipped 与重构前完全相同（2 个 `test_untouched_files_match_frozen_baseline` 参数化 + 1 个 P11）。

---

## 7. 本轮新发现的缺陷

| # | 缺陷 | 严重度 | 状态 |
|---|---|---|---|
| 1 | `scripts/build_phase2_checkpoint_p4_p10.py` 初版**直接写盘却未接线**（未走 write-before 防护） | 低（工具脚本） | **已修** —— 改用 `guarded_write_json` |

> **性质说明**：这是**既有守卫正常工作**（`test_phase2_p14_write_script_coverage_is_complete` 用 AST 判定写盘能力并抓出），**不是守卫的缺陷**。它恰好证明了 P14 引入的写入前防护机制在真实新增脚本时会生效。

---

## 8. 未做（明确边界）

- ❌ 不改变任何历史事实、不删除任何已归档信息
- ❌ 不因重构放松任何现有验证的严格程度（等价性已证明零变化）
- ❌ 不讨论「归档范围要不要更大」（先 P4–P10 跑通，用户保留以后逐步扩大的权利）
- ❌ 不重跑任何实验、不改任何评估裁定、不动 `dsr_n`

---

## 9. 相关文件

| 文件 | 角色 | sha256（前 16） |
|---|---|---|
| `tests/regression/test_wfo_regression.py` | 重构核心（守卫） | `7371b844242420dd` |
| `reports/phase2-checkpoint-p4-p10.json` | P4–P10 归档（只读） | `d650a4644b2a1373` |
| `scripts/build_phase2_checkpoint_p4_p10.py` | 归档构建脚本 | `3ab7c4b3fe833314` |
| `reports/phase2-p16-changed-files.json` | P16 清单 | `00505e5b65a74371` |
| `knowledge/phase2-canonical-protocol.md` | 协议 `1.0.12` | `786eb1e52156b9bf` |
