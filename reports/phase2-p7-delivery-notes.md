# Phase 2 P7 交付说明 —— IS_VALIDATE_PASSED 判据 + IR-7 修复

授权：用户任务书（2026-09-24）。范围三项、禁区三项（见文末「明确不做」）。

---

## 一、改了什么

### 1. `IS_VALIDATE_PASSED` = 纯流程完整性检查（新增判据）

**没有引入任何性能/指标阈值。** 判据是三个流程条件，缺一即 `NOT_PASSED`：

| 条件 | 含义 | 判定方式 |
|---|---|---|
| P1 未中途报错 | 执行没有中途失败 | 段级 `evaluation_status` ∉ {`FAILED`, `INVALIDATED`}，且 `failure_reason` 为空 |
| P2 未跳过应覆盖的数据段 | 观测区间覆盖声明区间 | 观测首 bar ≤ 声明起点；观测末 bar < 声明终点 |
| P3 未跳数据 | 观测数 == 应有 bar 数 | `n_observations` == `(声明区间秒数) / (bar 秒数)`，`bar` 数用 `utils.bars_per_day` |

实现落在 `scripts/quantlab/evaluation/is_validate.py`（版本 `ISV-0.1.0` → `ISV-0.2.0`，additive）：
`_judge_is_validate_passed`（纯函数）+ `is_validate_passed_record` / `is_validate_passed` /
`require_is_validate_passed`；`run_is_validate` 把判定结果写进完成记录，并在 payload 里
回显 `passed` / `passed_limitations`。

**定位与局限（已写进协议 §5.4 / §5.5 与本模块常量，且可被测试检查）**：
`PASSED` **只**代表 IS_Validate 流程被完整执行过，**不代表策略质量**。它不评估收益 /
Sharpe / 回撤或任何阈值；**反例方向已明文写死**：策略表现差 + 流程完整 → `PASSED`，
策略表现好 + 流程没走完 → `NOT_PASSED`。将来若要加性能门槛，**必须新的裁定**并作为
**独立**判据，不得并入本条判定（并入等于在无裁定的情况下抬高进入 `TRUE_OOS` 的门槛）。

### 2. IR-7：`PARAMETER_FROZEN` 从调用方自报改为系统写入的不可逆台账

**参照 IR-10 的模式**。新增 `scripts/quantlab/evaluation/param_freeze.py`（`PFZ-0.1.0`）：

- `freeze_parameters(...)` —— 产生「参数已冻结」的**唯一**入口；`written_by` **硬编码**
  `SYSTEM`（**无对应形参**，无法伪造系统身份）；记录**绑定参数指纹**
  `parameters_hash = sha256(canonical_json(parameters))`（键序无关、内容敏感）。
- `ParamFreezeLedger` —— append-only；`append_revocation` 为**追加事实**，不删历史。
- `require_parameters_frozen` —— 三步 fail-closed：`experiment_id` 非空 / 有冻结记录 /
  记录确由系统写入。
- `assert_parameters_match` —— 证明「手上的参数 == 被冻结的那组」，指纹不同即拒。
  这正是「**冻结后尝试修改参数**」的**可判定落点**。
- **不可逆 + 参数不可变**：同一 Experiment 一旦冻结，再次 `freeze_parameters`
  （无论换不换参数）都抛 `PARAMETERS_ALREADY_FROZEN`；撤销**不重开**冻结窗口
  （否则「撤销 + 换参数重冻结」会成为改参数的旁路）。**要调参数必须新建 Experiment**
  （协议 §14.2）。

`oos.py` 的 `_build_checklist`：`items["parameters_frozen"]` **不再**读
`FreezeDeclaration.parameters_frozen`，改为 `require_parameters_frozen(exp_id)`
（捕获 `ParamFreezeError` 写入 details，使九项前置可一次看全）。`evaluate_true_oos`
新增注入点形参 `param_freeze_ledger`；产出 `governance` 新增 `param_freeze_record` 回显。
**`FreezeDeclaration.parameters_frozen` 字段保留**（协议 §2.2 字段兼容），但不再是判据。

### 3. 顺带修复：`test_phase2_canonical_protocol.py` 补进哈希守卫

该文件此前只在 P6 清单 `first_time_entries` 里登记为 `covered_by_hash_guard: false`，
后续改动**无人校验**。本轮把它正式纳入 `test_untouched_files_match_frozen_baseline`
的参数化列表，并在 `reports/phase2-p7-changed-files.json` 落一条带真实
`sha256_after` 的条目（`sha256_before` 留空 + `baseline_note` 说明，因为 P7 是它的
**首次纳入期**；从 P7 起它是可追溯端点）。

### 4. 协议 patch：`1.0.3` → `1.0.4`（一句话说明）

**改了什么**：§5.4 明确定义 `IS_VALIDATE_PASSED` 的判据（纯流程三条件 + 无性能阈值 +
`sanity check` 非 `selection filter` + `PASSED` 不代表策略质量 + 加门槛需新裁定 + 反例
方向）并写明 `PARAMETER_FROZEN` 绑定参数指纹；§5.5 现状登记表更新两行、`IR-7` 行由
「已登记 backlog」改为「已修复」、补 IR-7 契约段与 `IS_VALIDATE_PASSED` 局限段；
§19.1 `IR-7` 行标注已修复；文件头新增 v1.0.4 迁移注记。**未新增任何协议裁定。**

### 5. 哈希守卫接续

新建 `reports/phase2-p7-changed-files.json`（`changed`=6 / `added`=2），**不覆盖**
P4/P5/P6 端点；`test_wfo_regression.py` 加 `PHASE_2_P7` 分支（`_phase2_p7_changed_files` /
`_authorized_change` 优先级 P7 > P6 > P5 > P4 > P15 / `_prev_endpoint_hash` 链条头部 /
P4/P5/P6 三处继任分支 / 新增 `test_all_phase2_p7_declared_changes_are_verified` +
`test_phase2_p7_does_not_modify_previous_ledgers` + 三条 IR-7/PASSED 契约守卫）。

---

## 二、测试结果

- **全量：855 passed / 0 failed / 0 skipped**（P7 前基线 833）。
- **`(classname, name)` 集合差：消失 0，新增 22** —— 没有任何测试被改名/删除。
- 用户点名的两条场景（均新增，均通过）：
  - `test_parameters_frozen_without_system_record_is_rejected`
    —— 「调用方尝试直接声明已冻结但系统未记录」→ `FreezeViolation`，且
    断言 `parameters_frozen` **不在** `evaluate_true_oos` 签名里。
  - `test_parameters_cannot_be_changed_after_freeze`
    —— 「冻结后尝试修改参数」→ 换参数再冻结抛 `ParametersAlreadyFrozen`；
    改过的参数做指纹比对抛「参数指纹不匹配」。
- 其它新增关键用例：`test_frozen_parameters_state_is_irreversible`（撤销不重开）、
  `test_passed_judgment_ignores_insufficient_data_and_no_trades`（**INSUFFICIENT_DATA
  不算流程失败**，见下节）、`test_passed_judgment_is_pure_process_no_metric_threshold`
  （判定入参里**没有**指标参数 —— 阈值不可能被悄悄加进来）、
  `test_is_validate_passed_definition_has_no_threshold`（定义/局限常量含「无阈值」
  「不代表策略质量」「新的协议裁定」）。
- 协议测试：`test_phase2_canonical_protocol.py` **67 项全通过**（含新增
  `test_d5_is_validate_passed_is_pure_process_check`）。

---

## 三、新发现的缺陷

### 1. （本轮实现中暴露并已处理的**判定语义陷阱**）`INSUFFICIENT_DATA` 不是流程失败

第一版 `_judge_is_validate_passed` 把 `INSUFFICIENT_DATA` / `NOT_APPLICABLE` 也算作
「未中途报错」失败。实测立刻暴露：当前 P3 / IS_Validate 用的是**代理权益**
（buy-and-hold close，不跑真实回测），因此**天然没有交易**，`profit_factor` /
`win_rate` / `average_win` / `average_loss` / `trade_count` / `turnover` /
`transaction_costs` 七项全部 `NO_TRADES`，段级 rollup 因而是 `INSUFFICIENT_DATA`。

若按第一版判据，这个**占位实现**会永远 `NOT_PASSED`。更严重的是语义问题：
`NO_TRADES` 是**数据/占位策略的属性**，不是「流程没走完」。把它算作流程失败，
`IS_VALIDATE_PASSED` 就**偷偷变成了一个质量/口径门槛** —— 这正是用户明文禁止的。

**已处理**：`_FAILED_EVALUATION_STATUSES` 只保留 `FAILED` / `INVALIDATED`；
P1 另以段级 `failure_reason` 非空判定「中途报错」。并补
`test_passed_judgment_ignores_insufficient_data_and_no_trades` 把这一区分**固定为契约**
（反例方向写明：若未来有人把 `INSUFFICIENT_DATA` 加进失败集合，测试会立刻失败并提示不合法）。

### 2. （登记，未本轮处理）`IsValidateLedger.append_completion` 的 `passed` 默认值为 `False`

测试夹具需要「已有完成记录」但**不**要求文件真的跑过评估，因此
`append_completion` 的 `passed` 形参默认 `False`（fail-closed：不判即不通过）。
这意味着：**直接调用 `append_completion` 产生的记录，其 `passed` 恒为 False**，
除非显式传 `passed=True`。生产路径（`run_is_validate`）总是显式传判定结果，不受影响；
但这给「手工构造运行记录」留了一个**容易误用**的入口。

影响面：低（`append_completion` 的 docstring 已写明这是刻意的 fail-closed 默认值，
且 `require_is_validate_passed` 会以「流程完整性检查未通过」明确拒绝）。
建议下一轮决定：是否让 `passed` 变为**必填**形参（编译期强制调用方表态），
或让 `append_completion` 内部自行调用 `_judge_is_validate_passed`（则测试夹具无法
构造「通过」记录，需另一条测试专用路径）。**本轮不改**，因为改它会影响 P6 已定稿的
`id_set_note` 与签名守卫，属独立决策。

### 3. （登记，未本轮处理）IR-7 台账的 `parameters_hash` 只绑定**指纹**，不存参数原文

刻意如此（避免台账成为「参数快照」的第二个事实来源）。代价是：**无法**从台账反查
「当初冻的是哪组参数」。要证明「我手上的参数就是被冻结的那组」必须调用
`assert_parameters_match(exp_id, params)` —— 即**需要调用方仍持有原参数**。
若将来需要「从台账重建参数」，须显式裁定并新增字段（属于对 §20 类 schema 契约的
additive 变更）。登记为**设计取舍**，不是缺陷，但需在下一轮已知。

### 4. （沿用 P6/UD-5 状态）`IR-2` 仍是 `code_version` 覆盖缺口

`walk_forward.py`（83KB 生产主程序）仍不在 `code_version` scope
（`versioning.py:56-58`）。本轮未触碰该文件，故未受影响；`IR-2` 保持
`REQUIRED_LATER`。

### 5. 台账 `experiments/` 下仍无 `is_validate_ledger.json` / `param_freeze_ledger.json`

两套系统的**生产台账此前从未产生过**（无生产调用点）。本轮所有测试都注入临时台账，
**未**在生产路径留下任何记录 —— 与 IR-10 轮一致，`IS_Validate` / 参数冻结
在生产上仍是「从未执行过」。这不是缺陷，是**如实状态**（协议 §5.5 已登记）。

---

## 四、涉及文件

**新增**
- `scripts/quantlab/evaluation/param_freeze.py`（IR-7 核心机制，`PFZ-0.1.0`）
- `reports/phase2-p7-changed-files.json`（P7 端点清单）
- `reports/phase2-p7-delivery-notes.md`（本文件）

**改动**
- `scripts/quantlab/evaluation/is_validate.py`（`ISV-0.1.0`→`ISV-0.2.0`：PASSED 判据）
- `scripts/quantlab/evaluation/oos.py`（IR-7 接线：`parameters_frozen` 改由台账判定）
- `scripts/quantlab/evaluation/__init__.py`（导出面）
- `knowledge/phase2-canonical-protocol.md`（`1.0.3`→`1.0.4`）
- `tests/unit/test_p3_true_oos.py`（20→35 项）
- `tests/unit/test_phase2_canonical_protocol.py`（P7 断言更新 + 1 项新增；首次纳入守卫）
- `tests/regression/test_wfo_regression.py`（P7 守卫分支 + 参数化列表补入协议测试）

**未改动**（已核）`data/manifests/manifest.json` / `configs/*.yaml` / `results.tsv` /
`experiments/walk_forward_*` / 前几期全部清单。

---

## 五、明确不做（与授权一致）

- **不定义任何性能阈值** —— `IS_VALIDATE_PASSED` 保持纯流程检查（第 1 条）。
- **不接真实策略** —— 仍用代理权益；因此 trade-based 指标仍是 `NO_TRADES`
  （这恰好触发并验证了上面缺陷 #1 的判定区分）。
- **不开新一轮协议裁定** —— 协议只按 patch 递增（`1.0.3`→`1.0.4`），一句话说明改了什么。

---

## 六、下一步（待用户裁定）

1. **UD-8（新）**：缺陷 #2 —— `IsValidateLedger.append_completion.passed` 是否改为必填，
   或让 `append_completion` 内部自行判定（影响测试夹具的构造方式）。
2. **UD-9（新）**：缺陷 #3 —— IR-7 台账是否需要支持「从台账重建参数」（当前只有指纹）。
3. 缺陷 #1 的判定区分已固定为契约；若用户认为 `INSUFFICIENT_DATA` 应算失败，
   **需显式裁定**（这会改变 `IS_VALIDATE_PASSED` 的语义，属 minor 以上的协议变更）。
4. 未动的既有待裁定项：UD-2（协议双拷贝物理收敛时点）、UD-3（`IR-1`…`IR-11` 实施顺序）、
   UD-4（下次授权范围）、UD-5/6/7（沿用 P6）。
