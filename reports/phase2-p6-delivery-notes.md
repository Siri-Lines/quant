# Phase 2 P6 交付说明 —— IR-10 修复（IS_Validate 强制锁定）

**日期**：2026-09-24  **授权**：用户任务书（本轮范围 5 条 / 明确不做 3 条）

---

## 改了什么

**核心变化一句话**：`IS_Validate completed` 从「调用方传的布尔值」变成「系统写入的台账记录」，且该记录**不可逆**；TRUE_OOS 入口不再接布尔参数，只按记录判定。

### 1. 新增 `scripts/quantlab/evaluation/is_validate.py`（`ISV-0.1.0`）

产生与校验「验证已完成」的**唯一**权威。

| 函数/类 | 作用 |
|---|---|
| `run_is_validate(symbol, timeframe, config, ctx, *, ledger=...)` | **系统执行**一次 IS_Validate（取数复用 `governance.load_segment_series(..., Segment.IS_VALIDATE, phase=RESEARCH)`，走 G1–G7 同一道门），成功后写入完成记录。这是产生「已完成」的唯一途径。 |
| `IsValidateLedger` | append-only JSON 台账，默认 `experiments/is_validate_ledger.json`。 |
| `IsValidateLedger.append_completion(...)` | 写完成记录。`written_by` **硬编码**为 `SYSTEM` —— 该方法**没有** `written_by` 形参，调用方无法伪造系统身份。 |
| `IsValidateLedger.append_revocation(...)` | 撤销 = **追加一条记录**，不删除历史。 |
| `require_is_validate_completed(exp_id)` | fail-closed 前置检查，三步：experiment_id 非空 → 有完成记录 → 记录确由系统写入（`written_by == SYSTEM`）。 |

**两条不变式**（对应用户第 2 条要求）：

- **不可逆**：完成后不能把状态写回未完成。撤销以追加表达，撤销后 `is_validate_record()` 返回 `None`（= 未完成），但 **`run_is_validate` 会拒绝重跑**（`IS_VALIDATE_ALREADY_CLOSED`）—— 因为 `is_closed()` 只看「是否完成过」，不看是否被撤销。所以「撤销 + 重跑」这条变相重开验证窗口的路径被堵死。
- **一次性**：同一 experiment 只允许闭环一次，无论是否撤销。需要重新验证须新建 Experiment ID（与协议 §14.2 同源规则）。

### 2. `scripts/quantlab/evaluation/oos.py`

- **删除**形参 `is_validate_completed: bool`，改为 `is_validate_ledger: IsValidateLedger | None = None`（台账注入点，便于测试隔离）。
- `_build_checklist` 的 `is_validate_completed` 一项改为调 `require_is_validate_completed(exp_id)`；捕获 `IsValidateError` 并把失败原因写进 `details`，使九项前置仍能一次看全。
- 产出新增 `governance.is_validate_record` 回显（记录 `written_by` / `executed_at`），证明前置来自记录而非声明。
- 模块 docstring 的「本版如实暴露该参数，不假装已解决」已删除，替换为 IR-10 修复说明。

**注意**：旧调用 `evaluate_true_oos(..., is_validate_completed=True)` 现在会抛 `TypeError`（fail-closed，不是静默忽略）。这是刻意的 —— 留个「兼容形参」等于留下后门。

### 3. `scripts/quantlab/evaluation/__init__.py`

导出面新增 `is_validate` 子模块及 12 个符号（`run_is_validate` / `require_is_validate_completed` / `IsValidateLedger` / `SYSTEM_WRITER` 等）。

### 4. 协议措辞

`knowledge/phase2-canonical-protocol.md`：`1.0.2` → **`1.0.3`**（patch，依 §16.2 属「wording / documentation」）。改了四处：

- 文件头加 v1.0.3 迁移注记；
- §5.4 注明 `IS_VALIDATE_COMPLETED` 的自证形式是系统写入记录；
- §5.5 现状登记表新增两行（completion 来源 = 系统写入；状态不可逆），并把 IR-10 行从「未锁」修订为「无可信状态来源、已修复」；
- §19.1 IR-10 行标注已修复。

**为什么改了措辞（按用户要求事后一句话说明）**：§19.1 原先把 IR-10 描述成「锁定 `read_allowed_research_phase`」，但协议 §14.3 明确规定 RESEARCH 相**可读** `IS_Validate` —— 给它加磁盘锁会与 §14.3 直接冲突。缺口的实质是「没有服务端可验证的『验证已完成』状态」，所以修复的是**状态来源**，不是**段可读性**。因此把措辞改为与已实施语义一致，**没有**给段加锁。

---

## 测试结果

| 项目 | 结果 |
|---|---|
| 全量 | **833 passed / 0 failed / 0 skipped**（基线 821） |
| `(classname, name)` 集合差 | **消失 0**，新增 12 |
| P2 已有测试（`test_p2_risk_aggregation.py`） | 28/28 通过，**未改动** |
| P3 已有测试 | 13 → 20 项，原 13 项**全部保留**（见下） |
| 回归守卫 `test_wfo_regression.py` | 43/43 通过 |

**用户点名的两条场景**（逐条对号）：

1. **「调用方尝试直接传 `is_validate_completed=True` 但系统未执行过验证」应被拒绝**
   → `test_is_validate_without_system_record_is_rejected`：空台账 → `FreezeViolation`，消息含「没有系统执行的 IS_Validate 完成记录」；并且**断言该形参已不在签名中**（`inspect.signature`），所以「传布尔值」这条路根本不存在。
   → `test_is_validate_record_from_non_system_writer_is_rejected`：台账里被手工塞进一条 `written_by="CALLER_DECLARED"` 的记录 → 同样被拒（同一判据在 P3 入口也生效，不出现第二套逻辑）。

2. **「验证完成后状态不可被覆写回 False 再重新触发」**
   → `test_revoked_is_validate_does_not_count_as_completed`：完成后写撤销记录 → ① 完成记录失效、P3 前置失败；② `is_closed()` 仍为真，`run_is_validate` 抛 `IS_VALIDATE_ALREADY_CLOSED`；③ 断言台账里历史记录未被删除（追加而非覆盖）。

另有 4 项配套：`test_run_is_validate_is_the_only_way_to_produce_completion`（真实 IS_Validate 段 E2E：2160 bar，观察区间落 `[2025-04-01, 2025-06-29T23:00)` 内，二次执行被拒）、`test_system_writer_is_not_a_parameter`、`test_run_is_validate_requires_experiment_id`、`test_default_is_validate_ledger_points_at_production_path`。

**关于「无测试消失」**：`test_is_validate_not_completed_is_rejected` 这个 ID 我**保留**了（原本可能被改名删掉）。它的旧语义是传 `False`，现在形参没了，于是改为「台账里没有完成记录」这一**更强**的等价条件。保留 ID 是为了让 ID 集合差不含任何「消失」项 —— 改名本身就是一种静默删除。

---

## 新发现的缺陷

1. **哈希守卫的 `added` 区块此前从不参与链条回溯**（本轮实际踩到）。
   `_prev_endpoint_hash` 只扫各期 `changed`。但 `evaluation/oos.py` 是 P5 **新增**（无 P4/P15 端点，其哈希记在 P5 `added` 里），P6 改它时链条直接断掉。已修复：改为同时扫 `changed` 与 `added`。
   *这个缺陷在本轮之前一直存在，只是没有「改一个 P5 新增文件」的案例触发它。*

2. **P5 清单里有一条「诞生即带 `sha256_before`」的结构不一致**（未修，登记）。
   `tests/regression/test_wfo_regression.py` 在 P5 的 `changed` 条目填了 `sha256_before = d1ab1fe8…`，该哈希**不是** P15/P4 端点，而是 P4 清单里它自己的 `sha256_after`。链条其实是对的，但「紧邻上一期端点」的判定需要同时考虑多个来源（P15 端点 / P4 端点 / P4 快照 / P15 新增端点），单点比较会误报。已在 P5 测试里改为**集合成员判定**并写明来源。**未改 P5 清单数字**（那会抹掉历史证据）。

3. **`tests/unit/test_phase2_canonical_protocol.py` 不在任何哈希守卫的参数化列表中**（未修，登记）。
   本轮改了它的断言（§5.5 的「本轮不做」→ 已修复契约），但它既不在 Phase 1 基线、也不在任何一期清单，`test_untouched_files_matches_frozen_baseline` 的参数化列表里没有它 ⇒ 改它不会被抓。
   已登记为 `first_time_entries`（含 `covered_by_hash_guard: false`）。建议下一轮把它补入参数化列表 —— 补入需要先在某一期清单里给它一条带 `sha256_after` 的 `changed` 条目。

4. **`experiments/is_validate_ledger.json` 目前不存在**（预期）。
   IS_Validate 从未在生产跑过（协议 §5.5 已登记）。本轮新增的台账文件要等第一次真实 `run_is_validate` 才产生。因此 P6 清单的 `not_modified_evidence` 里没列它（列了会是假的）。

---

## 涉及文件

**新增**
- `scripts/quantlab/evaluation/is_validate.py`
- `reports/phase2-p6-changed-files.json`（P6 端点清单）
- 本报告

**修改（既有）**
- `scripts/quantlab/evaluation/oos.py`（`dfdb7f56…` → `9698e5ab…`）
- `scripts/quantlab/evaluation/__init__.py`（`176132e6…` → `e25dad56…`）
- `tests/unit/test_p3_true_oos.py`（`5414fc55…` → `c31f98a8…`）
- `tests/regression/test_wfo_regression.py`（`0cd72137…` → `43bc03e1…`）
- `tests/unit/test_phase2_canonical_protocol.py`（首次纳入清单）
- `knowledge/phase2-canonical-protocol.md`（`1.0.2` → `1.0.3`）

**未改动**（对照）
- `scripts/quantlab/evaluation/governance.py`（`OOSLedger` 直接复用，未动）
- `data/processed/IS_Validate/segment_manifest.json`（**没有**给段加磁盘锁）
- `scripts/quantlab/access.py`（本轮未动）

---

## 下一步

1. 真实策略接入：`_equity_from_close` 目前是**代理权益**（P3/P6 同源），下一轮应换成真实回测权益。
2. `IS_VALIDATE_PASSED` 的通过判据（协议 §5.4 三证明之一）本轮**未定义阈值** —— 需要用户裁定「什么算通过」。
3. `IR-7`（无代码强制 `PARAMETER_FROZEN`）仍未做 —— 它是 §5.4 三证明里的最后一块。
4. 建议把 `tests/unit/test_phase2_canonical_protocol.py` 补入哈希守卫参数化列表（见「新发现缺陷 3」）。
