# Phase 2 Protocol Ratification —— D1–D15 最终裁定落地与漂移审计

```text
report_id        : RPT-PHASE2-PROTOCOL-RATIFICATION
report_version   : 1.0.0
generated_at_utc : 2026-09-24
authority        : USER explicit grant (逐字引用见 §1)
scope            : Protocol ratification only —— NOT Phase 2 implementation
protocol_ref     : knowledge/phase2-canonical-protocol.md (QUANT-PHASE2-PROTOCOL v1.0.1)
deliverable_kind : 新增（不覆盖 reports/phase2-protocol-reconciliation.md）
```

> **本报告不做任何实施。** 它把已批准的用户裁定固化为可审计记录，并证明本轮
> **未触碰**生产代码 / 配置 / 数据 / 历史实验 / locked OOS。

---

## 1. Scope

### 1.1 本轮授权范围（逐字引用）

用户在 2026-09-24 给出以下显式批准，本报告全部条款的效力均来源于此：

> 「我现在明确批准 D1–D15。以下内容即为本项目当前的正式用户裁定（USER RATIFICATION）。
> 不得再次要求我确认这些 D 项。但是：**批准 Protocol ≠ 授权实施 Phase 2。**」

### 1.2 与上一轮被拒绝任务书的区别（**关键**）

| 维度 | 上一轮任务书（被拒绝） | 本轮（已执行） |
|---|---|---|
| `RATIFIED` 的来源 | 任务书**自己预写**裁定结论并要求落成 `RATIFIED` | 用户在任务书中**显式写出**「我现在明确批准 D1–D15」 |
| 内部冲突 | #1 要求改生产代码 vs #2/#34 要求 byte-identical，**不可同时满足** | 明确划界：改 `knowledge/` + 新增测试 ✅；改生产代码/配置/数据 ❌ |
| 无法完成时的处置 | 无规定（暗示硬做） | 明示：登记 `IMPLEMENTATION_REQUIRED` / `MIGRATION_REQUIRED`，**不擅自修改** |

**判定**：上一轮拒绝是正确处置。当时把预写结论落成 `RATIFIED` 会产出
**虚假批准记录**，违反项目「不得猜测 / 不得补造 / 不得回填」的最高纪律。
本轮之所以可执行，正是因为用户**直接给出了**批准原文。

### 1.3 本轮允许 / 禁止

**允许**（且已执行）：修改 `knowledge/` canonical protocol 与治理文档；
新增 protocol / contract / static reconciliation 测试。

**禁止**（已遵守）：修改 `data/**`、`experiments/**`、`configs/**`、`results.tsv`、
`svgresults.tsv`、历史实验结果、历史 OOS 数据、策略源码、`search_space.yaml` 实际内容、
`walk_forward.py` 生产逻辑、`versioning.py`、`trials.py`、`evaluation/*.py`、production engine、
DSR 接线。

**特别禁止**：读取 locked OOS `[2025-07-01, 2026-09-01)`。已遵守（证明见 §24）。

---

## 2. Input Reconciliation

### 2.1 输入文件

| 输入 | 角色 | 本轮动作 |
|---|---|---|
| `reports/phase2-protocol-reconciliation.md`（1195 行） | 历史输入，含 D1–D14 原始登记 | **不改**（历史资产） |
| `reports/phase2-overall-gate-review.md` | 历史输入，Gate 审查（10 CONFLICT / 15 UNKNOWN / 16 USER_DECISION） | **不改** |
| 用户 2026-09-24 任务书 | 授权来源 + D15 新增裁定 | 消费 |
| `knowledge/quant-protocol.md` 等 6 份既有知识文档 | 既有协议体系 | **不改**（sha256 见 §23） |

### 2.2 命名决策（**需显式说明**）

任务书 §30 的 deliverables 把报告名写作 `reports/phase2-protocol-reconciliation.md`，
但该文件**已存在**（1195 行，上一轮产物，历史输入）。

**决策**：**不覆盖该文件**，另建 `reports/phase2-protocol-ratification.md`（本文件）。

**理由**：覆盖会销毁上一轮的登记册（13 CONFLICT / 18 UNKNOWN / 14 USER_DECISION /
8 IMPLEMENTATION_REQUIRED），使 D1–D14 的**原始问题描述**丢失 —— 而 D 项裁定的
可审计性恰恰依赖于「原始问题 → 裁定结论」的对照。这与「历史不可变」原则一致。

### 2.3 D 项数量差异说明

- 上一轮登记 **D1–D14**（14 项）。
- 本轮任务书裁定 **D1–D15**（15 项，新增 **D15 = Strategy / Experiment Lineage**）。

---

## 3. D1–D15 Decision Table（**全部 = RATIFIED**）

**状态分类学**（协议 §18）：`NOT_SPECIFIED / SPECIFIED / RATIFIED / IMPLEMENTED / WIRED / READY / EXECUTED`。
下表 `Decision` 列 = 批准轴（`RatificationStatus`）；`Implementation` 列 = 计算/落地轴。
**两轴正交，禁止合并**（`RATIFIED` 不蕴含 `IMPLEMENTED`）。

| D | 主题 | Decision | Implementation | 落点（协议节） | 测试 |
|---|---|---|---|---|---|
| **D1** | Canonical P1–P10 numbering（β 口径） | **RATIFIED** | `SPECIFIED` | §1.1–§1.4 | `test_d1_*` |
| **D2** | 分层 Trial Definition + Matrix | **RATIFIED** | `SPECIFIED` | §2.1–§2.5 | `test_d2_*` |
| **D3** | DSR N 定义 + 五计数分离 | **RATIFIED** | `SPECIFIED` | §3.1–§3.6 | `test_d3_*` |
| **D4** | WFA_HOLDOUT vs TRUE_OOS | **RATIFIED** | `SPECIFIED` | §4.1–§4.5 | `test_d4_*` |
| **D5** | IS_Validate 生命周期 + FREEZE gate | **RATIFIED** | `SPECIFIED`（接线缺 → IR-7/IR-10/IR-12） | §5.1–§5.5, §14 | `test_d5_*` |
| **D6** | P2 = Risk Aggregation Layer | **RATIFIED** | `SPECIFIED` | §6.1–§6.5 | `test_d6_*` |
| **D7** | P3 = TRUE_OOS Single Evaluation | **RATIFIED** | `SPECIFIED` | §7.1–§7.4 | `test_d7_*` |
| **D8** | Search Space Authority | **RATIFIED** | `SPECIFIED`（冲突 → IR-8/IR-9） | §8.1–§8.4 | `test_d8_*` |
| **D9** | Evaluation Tier 契约 | **RATIFIED** | `SPECIFIED`（代码侧已 fail-closed） | §9.1–§9.5, §10 | `test_d9_*` |
| **D10** | Canonical 文档唯一 + migration note | **RATIFIED** | `SPECIFIED`（物理删除 → MR-1） | §17.4–§17.5 | `test_d10_*` |
| **D11** | 三配置版本轴拆分 | **RATIFIED** | `SPECIFIED`（违规 → IR-1） | §11.1–§11.3 | `test_d11_*` |
| **D12** | `code_version` 覆盖义务 | **RATIFIED** | `REQUIRED_LATER`（→ IR-2） | §11.4–§11.6 | `test_d12_*` |
| **D13** | Orphan requirement 重新归属 | **RATIFIED** | `SPECIFIED` | §10.1 | `test_d13_*` |
| **D14** | Append-only TSV Trial Ledger schema | **RATIFIED** | `SPECIFIED`（缺列 → IR-6） | §20.1–§20.6 | `test_d14_*` |
| **D15** | 轻量 Experiment Lineage | **RATIFIED** | `SPECIFIED` | §12.1–§12.9, §13 | `test_d15_*` |

**汇总**：

```text
D1–D15 Decision         = RATIFIED  (15/15)
D1–D15 Implementation   = NOT_STARTED / REQUIRED_LATER
```

---

## 4. Canonical Phase Map（D1）

### 4.1 唯一 active 编号（β）

| ID | Capability | 状态 |
|---|---|---|
| **P1** | Performance | `P1_READY` |
| **P2** | Risk Aggregation | `NOT_PERFORMED` |
| **P3** | TRUE OOS Single Evaluation | `NOT_PERFORMED` |
| **P4** | Walk-Forward Analysis | `P4_READY` |
| **P5** | Monte Carlo | `NOT_PERFORMED` |
| **P6** | Multiple Testing / Statistical Correction | `NOT_PERFORMED` |
| **P7** | Parameter Stability | `NOT_PERFORMED` |
| **P8** | Regime Analysis | `NOT_PERFORMED` |
| **P9** | Stress Testing | `NOT_PERFORMED` |
| **P10** | Concentration / Risk of Ruin | `NOT_PERFORMED` |

**DSR** = P6 层内的 statistical correction 组件，`is_phase: false`，**不占 P 编号**。

### 4.2 三口径登记（**不得混读**）

| 口径 | 来源 | 性质 | 处理 |
|---|---|---|---|
| **α** | `reports/phase2-entry-gate.md` | 历史组件编号，与 canonical 在 **8 项**上不同 | `HISTORICAL_SUPERSEDED` + migration map |
| **β** | `reports/phase2-p1-performance-audit.md`、`phase2-p4-walk-forward-audit.md` | 与 canonical **逐项一致** | `COMPATIBLE` |
| **γ** | `phase1-final-audit.md`、`implementation-gap-audit.md` | **优先级/严重度分层**，独立命名空间 | `SEPARATE_NAMESPACE`（引证须写 `γ-P0`） |

### 4.3 Migration Map 计数更正（**本轮修正一处文字错误**）

`historical_numbering_migration.mappings` 实际含 **8 项 `changed: true`**
（P2/P3/P5/P6/P7/P8/P9/P10；P1、P4 为 `changed: false`）。

v1.0.0 正文误写作「7 项」⇒ v1.0.1 更正为 8 并加迁移注记。
**`mappings` 表本身从未改动**，故不构成裁定变更（patch，依 §16.2）。

### 4.4 α → canonical 映射（8 项 changed）

| α 记作 | canonical | 变化 |
|---|---|---|
| P1 Performance | P1 Performance | — |
| P2 Monte Carlo | **P2 Risk Aggregation** | ✅ |
| P3 Parameter Stability | **P3 TRUE OOS Single Evaluation** | ✅ |
| P4 Walk-Forward | P4 Walk-Forward | — |
| P5 Multiple Testing | **P5 Monte Carlo** | ✅ |
| P6 DSR | **P6 Multiple Testing / Statistical Correction** | ✅ |
| P7 Regime | **P7 Parameter Stability** | ✅ |
| P8 Stress | **P8 Regime Analysis** | ✅ |
| P9 Concentration | **P9 Stress Testing** | ✅ |
| P10 Risk of Ruin | **P10 Concentration / Risk of Ruin** | ✅ |

> 注意 α 中 **DSR 曾占 P6 编号** —— 这正是 canonical 要消除的：DSR 是 P6 **层内**的组件。

**历史报告不得机械替换**：原文保留，靠 migration map 解释。

---

## 5. Trial Definition（D2）

### 5.1 四层分离

```text
Execution            实际执行的一次计算 / 回测 / 模拟
Trial                一次可比较的研究尝试
Selection Opportunity 研究者据结果决定继续/修改/淘汰/选择的机会
Statistical Trial     计入 DSR N 的 Trial
```

### 5.2 Trial Contract（7 必需字段）

`trial_id` / `experiment_id` / `trial_kind` / `execution_id` / `parameter_hash` /
`trial_status` / `counts_toward_dsr_n` —— 缺一**不得**计为 Trial。

### 5.3 Trial Definition Matrix（13 类操作）

| operation | is_exec | is_trial | is_selection_opp | **counts_toward_dsr_n** | reason |
|---|---|---|---|---|---|
| `T-01` 单次 IS 网格回测 | ✅ | ✅ | ✅ | **true** | 单次参数候选评估 |
| `T-02` WFO 逐窗参数搜索 | ✅ | ✅（展开 T-01 集） | ✅ | **true** | 每组合是独立选择机会 |
| `T-03` WFO 窗口本身 | ❌ | ❌ | ❌ | **false** | 窗口是 Trial 的**属性** |
| `T-04` Multiple Testing 假设检验 | ✅ | ❌ | ❌ | **false** | **消费** N，不**产生** N |
| `T-05` DSR 一次计算 | ✅ | ❌ | ❌ | **false** | 统计校正 |
| `T-06` MC 单次重采样 | ✅ | ❌ | ❌ | **false** | 同一策略的分布刻画；计入会失真（10⁴ 量级） |
| `T-07` Parameter Stability 扰动 | ✅ | ✅ | ✅ | **true** | 每扰动点是独立参数候选 |
| `T-08` Regime 分层 | ✅ | ❌ | ❌ | **false** | 既有结果重切分 |
| `T-09` Stress 场景回测 | ✅ | ❌ | ❌ | **false** | 合成扰动，不参与参数选择 |
| `T-10` Concentration 分析 | ✅ | ❌ | ❌ | **false** | 分析而非实验 |
| `T-11` OOS 单次终局评估（P3） | ✅ | ❌ | ❌ | **false** | 终局**消费**，只读一次 |
| `T-12` 定稿重跑 / 复现跑 | ✅ | ❌ | ❌ | **false** | 不产生新假设 |
| `T-13` 历史不可恢复项 | UNKNOWN | UNKNOWN | UNKNOWN | **UNKNOWN** | **禁补造** |

**只 4 类计入 `N`**：T-01 / T-02 / T-07（+ T-13 永久 UNKNOWN）。
这是 DSR 可审计性的**唯一**来源。

### 5.4 强制禁令

不得把 MC simulation / bootstrap sample / stress scenario / walk-forward window /
OOS evaluation **自动**等同于 Trial。

---

## 6. DSR N Definition（D3）

### 6.1 唯一路径

```text
DSR_N = COUNT(unique trial_id WHERE counts_toward_dsr_n == true)
```

**计数单位是唯一 `trial_id`，不是 dataframe 行数。**

### 6.2 五计数必须分离

```text
execution_count ≠ trial_count ≠ unique_parameter_count
                ≠ selection_opportunity_count ≠ dsr_n
```

### 6.3 绝对禁止的 N 来源

`len(df)` / number of windows / executions / rows / simulations ——
即便数值偶然相等，也**必须**走 §6.1 定义路径。

### 6.4 历史 N

```text
历史 DSR N = UNKNOWN   （永久，不得补造）
```

不得从 `210 executions` / `35 parameter hashes` / `6 WFA windows` 推断。

**可执行证据**：`walk_forward_<method>_is_trials.csv` 表头为
`window_id,fast_window,slow_window,total_return,sharpe,max_drawdown,trades,win_rate,eligible`
—— **无 `experiment_id` 列**，且文件名只取决于 method（多次运行互相覆盖）
⇒ `historical_assessment()['rows_attributable_to_experiment_id'] == 0`（已测）。

### 6.5 未来必须记录

`dsr_n` / `dsr_n_status` / `dsr_n_source` / `dsr_n_definition_version`，
`dsr_n_status ∈ {COMPUTED, NOT_PERFORMED, UNKNOWN}`。

### 6.6 六倍歧义（登记，不解决）

```text
executed_trials = 210
n_param_hashes  =  35
ratio           = 6.0 = n_windows
```

这是「三计数必须独立」的**存在理由**，不是待修 bug。

---

## 7. WFA vs TRUE OOS（D4）

### 7.1 术语

| 术语 | 语义 |
|---|---|
| `WFA_HOLDOUT` | P4 rolling/expanding 留出；`evaluation_type = IN_SAMPLE_HOLDOUT` |
| `TRUE_OOS` | locked / final unseen evaluation |
| `LOCKED_OOS` | TRUE_OOS 的物理存储形态 |

**禁止**称 P4 留出为 `TRUE_OOS` / `LOCKED_OOS` / `FINAL_OOS`。

### 7.2 判定不变式

```text
若 WFA_HOLDOUT 区间 ⊂ IS_TRAIN 区间  ⇒  WFA_HOLDOUT ≠ TRUE_OOS
```

**实测**（当前 `wf_config`：start 2024-01-01 / 8 窗 / is150 / oos30 / step30）：
8 窗 train+test **全落 `IS_Train`（[2024-01-01, 2025-03-31)）内**，最晚 test 结束 `2025-01-25`
⇒ 当前 P4 全部 `oos_*` 均为 `WFA_HOLDOUT`。

### 7.3 字段兼容

`oos_*` / `is_*` **保留为历史 schema 字段**（不改名，保历史可比性），
但语义**必须**由 `evaluation_type` 显式声明。解读前**先读 `evaluation_type`**。

### 7.4 WFE 语义

```text
WFE = WFA Holdout Efficiency   （不得读作项目级 TRUE OOS 泛化）
```

---

## 8. IS_Validate Lifecycle（D5）

### 8.1 定义与区间

`IS_Validate = frozen validation segment`，`[2025-04-01, 2025-06-30)`。

### 8.2 五条强制规则

1. 与 `IS_Train` 明确分离
2. 在策略最终冻结前用于 validation
3. 只允许按本协议规定执行
4. **不能被用于继续搜索参数**
5. **不能被反复读取形成隐性 selection loop**

### 8.3 生命周期

```text
IS_Train → Research/Search → IS_Validate → Freeze Strategy → TRUE_OOS
```

### 8.4 FREEZE gate

`TRUE_OOS = one-shot`。进入前必须证明 `IS_VALIDATE_COMPLETED` / `IS_VALIDATE_PASSED` /
`PARAMETER_FROZEN`，否则 `TRUE_OOS_ELIGIBLE = false`。

### 8.5 现状缺口（登记）

| 事实 | 值 | backlog |
|---|---|---|
| `IS_Validate.read_allowed_research_phase` | `true`（**未锁**） | **IR-10** |
| 是否有代码强制 `PARAMETER_FROZEN` | **否** | **IR-7** |
| `IS_Validate` 是否被评估过 | **从未** | — |
| 相位门对**退化区间**（宽度 ≤ 0） | **fail-open 放行** | **IR-12**（本轮新发现，见 §22.3） |

---

## 9. Evaluation Tier（D9）

| 项 | 值 |
|---|---|
| 协议受控词汇 | `EXPLORATORY` / `MAJOR_CANDIDATE` / `FINAL_CANDIDATE` |
| 禁止冒充 | `CORE` / `ROBUSTNESS` / `STATISTICAL` / `FULL`（= `INTERNAL_METRIC_TIER`） |
| 声明时点 | 研究**开始前**（`wf_config` / experiment config） |
| 不可变更性 | `tier = immutable for that experiment`；**禁止**事后下调（`MAJOR_CANDIDATE → EXPLORATORY`） |
| 未声明时 | `null` + `NOT_PERFORMED`（**不代填**内部名） |
| 代码侧强制 | `validate_protocol_evaluation_tier()` fail-closed 抛 `ProtocolTierError` |
| 当前状态 | `PROTOCOL_EVALUATION_TIER = None`；`PROTOCOL_EVALUATION_TIER_STATUS = "NOT_PERFORMED"` |

**已验证**：代码 `PROTOCOL_EVALUATION_TIERS` 与协议词汇表**逐字一致**；
`CORE` 等内部名被 `ProtocolTierError` 拒绝；`INTERNAL_METRIC_TIER != 任何协议 tier`。

---

## 10. Search Space Authority（D8）

### 10.1 必需属性

`canonical source` / `version` / `hash` / `effective timestamp`。

### 10.2 一致性不变式

生效 search space **必须**与记录中的 `search_space_version` / hash 一致。
不一致 ⇒ `DECLARATION_MISMATCH`，**禁止静默接受**。

### 10.3 版本化三件套

| 字段 | 语义 |
|---|---|
| `search_space_version` | 人工声明的版本标识 |
| `search_space_hash` | 对**生效网格**（笛卡尔积 + 过滤后）规范化 sha256 |
| `parameter_grid_hash` | 对**原始定义**（过滤前）规范化 sha256 |

三者是**整空间**指纹；`param_hash()` 是**单组合**指纹。**不可互换。**

### 10.4 现状冲突（登记）

| 事实 | 值 |
|---|---|
| `configs/search_space.yaml` 是否被消费 | **否**（全仓 `grep -rn 'search_space' scripts/` **零命中**） |
| 其声明网格 | `fast_period[8,12,16,20] × slow_period[24,32,40,50]` = **16 组** |
| 生效 `wf_config.parameter_grid` | `fast_window[5,8,10,12,15,20] × slow_window[20,26,30,40,50,60]` = **36 组**（过滤后 **35**） |
| backlog | **IR-9**（本轮**不改** `search_space.yaml`） |

---

## 11. Versioning（D11 / D12）

### 11.1 三独立版本轴

```text
strategy_config_version
data_config_version
evaluation_config_version
（+ 可选 protocol_version）
```

每版本必需 `version_id` / `content_hash` / `effective_at`。

### 11.2 现状违规（IR-1）

三份 `configs/*.yaml` 的 `config_version` **全同** `"CONFIG-20260922-V01"`（内容各异）
⇒ 版本轴实际失效，无法证明「哪次运行用了哪套配置」。

### 11.3 `code_version` 覆盖义务（D12）

> `code_version` 必须覆盖**所有改变实验行为的生产代码**，尤其 `walk_forward.py`。

至少覆盖：`metrics.py` / `wfa.py` / `walk_forward.py` / `engine.py` / `projection.py` /
`contracts.py` / `status.py`（具体以 dependency closure 为准）。

**要求**：WFO 逻辑变化 ⇒ `code_version` 必须变化。

### 11.4 现状违规（IR-2）—— **反例断言已冻结**

| 事实 | 依据 |
|---|---|
| `CODE_VERSION_SCOPE_INCLUDE = ("scripts/quantlab/**/*.py",)` | `versioning.py:56-58` |
| `scripts/walk_forward.py` **不在**该范围 | 同上（它是 WFO 生产主程序，83KB） |

```text
VERSIONING CONTRACT = RATIFIED
IMPLEMENTATION = REQUIRED_LATER
```

测试 `test_d12_code_version_scope_excludes_walk_forward_in_reality` 断言
`"scripts/walk_forward.py" not in scope` —— 若未来实施修好，该测试会**失败并提示翻转**。

### 11.5 修复顺序（强制 5 步）

```text
1. 更新 versioning scope
2. 更新 regression baseline
3. 重新计算 code_version
4. 更新合法变更链
5. 重新跑完整回归
```

**禁止**通过修改旧 baseline 掩盖变化。

---

## 12. Trial Ledger Contract（D14）

### 12.1 形态

**Append-only TSV**。**不创建 JSON Trial Ledger。**

### 12.2 至少支持的 16 字段

```text
trial_id / experiment_id / parent_experiment_id / strategy_id
trial_kind / parameter_hash / code_version / protocol_version
search_space_version / dataset_version / evaluation_type
counts_toward_dsr_n / selection_opportunity / status
timestamp / modification_reason
```

### 12.3 现状差异（IR-6）

当前 `LEDGER_COLUMNS` = **30 列**（`LEDGER_SCHEMA_VERSION = "TRIAL-LEDGER-1.0.0"`）。

**已含**：`trial_id` / `experiment_id` / `trial_kind` / `param_hash` / `code_version` /
`status` / `logged_at_utc` / `configuration_version` / `data_version`。

**缺失 8 项**（→ IR-6）：

```text
counts_toward_dsr_n        ← DSR 可审计性关键
selection_opportunity
parent_experiment_id
strategy_id
protocol_version
search_space_version
evaluation_type
modification_reason
```

> **`counts_toward_dsr_n` 不存在 ⇒ ``dsr_n`` 当前无法按 D3 路径计算** —— 这是 DSR 未接线的根本原因。

测试 `test_d14_ledger_cannot_compute_dsr_n_today` 断言该列**不存在** + 列数 = 30。
若未来 additive 扩展，该测试会失败并提示翻转。

### 12.4 演进规则

未来 schema 必须 **additive / versioned / backward compatible**。
本轮**不创建生产 ledger**，**不补造历史 ledger**。

---

## 13. Orphan Requirement Assignment（D13）

### 13.1 六条孤儿协议要求 → 归属

| 来源 | 要求 | canonical_phase | required_tier | 验证方式 | status |
|---|---|---|---|---|---|
| **§28** | Transaction Cost Sensitivity | P1 层（成本模型） | MAJOR_CANDIDATE+ | 重复回测 + 成本扰动 | `SPECIFIED` / `NOT_IMPLEMENTED` |
| **§30** | Equity Curve Analysis | P1/P2 层 | FINAL_CANDIDATE | 权益曲线 + 回撤/恢复 | `SPECIFIED` / 部分（P1 已产相关指标） |
| **§31** | Strategy Complexity Assessment | 设计治理层 | MAJOR_CANDIDATE+ | 复杂度登记 + 审查 | `SPECIFIED` / `NOT_IMPLEMENTED` |
| **§32** | Failure Mode Analysis | P1 层（`FailureCondition` 9 项） | MAJOR_CANDIDATE+ | 失败条件枚举 + 显式失败 | `SPECIFIED` / 部分（9 项已定义） |
| **§33·§34** | Reproducibility | 全层（版本轴） | MAJOR_CANDIDATE+ | `code_version` + 复现跑 | `SPECIFIED` / 部分（IR-2 未闭） |
| **§36** | Complete Evidence Assessment | 证据层 | FINAL_CANDIDATE | 证据清单完整性 | `SPECIFIED` / `NOT_IMPLEMENTED` |
| **§50** | Configuration Governance | 配置层（IR-1） | 全 tier | config_version 三轴化 | `SPECIFIED` / `NOT_IMPLEMENTED`（IR-1） |

**结论**：**不存在 `UNOWNED REQUIREMENT`**。每条都有 `canonical_phase` + `required_tier` +
`verification_method` + `status`。

### 13.2 Tier × Requirement Matrix

3 tier × 22 requirement 完整矩阵见协议 §10.1。要点：

- `FINAL_CANDIDATE` **必须**要求 TRUE OOS Evaluation（P3）、Regime / Stress /
  Concentration / Risk of Ruin、Equity Curve Analysis、Complete Evidence Assessment。
- `EXPLORATORY` 的 Optional 项**可省略**，但**必须显式记录理由**，不得静默跳过。

---

## 14. Strategy Identity（D15）

```text
strategy_id      = 稳定 lineage 标识（不是版本号）
strategy_name    = 人类可读，描述策略逻辑
strategy_version = 策略逻辑版本
```

示例：`STR-EMA-001` / `Dual EMA Trend Following` / `1.2.0`。

**强制**：`strategy_id ≠ trial_id` 且 `strategy_id ≠ experiment_id`。

---

## 15. Experiment Identity（D15）

```yaml
Experiment:
  experiment_id
  parent_experiment_id
  strategy_id
  code_version
  strategy_version
  parameter_version
  search_space_version
  dataset_version
  protocol_version
  evaluation_tier
  test_result
  status
  modification_reason
  timestamp
```

---

## 16. Experiment Lineage（D15）

### 16.1 图结构

```text
                EXP-A
          ┌───────┴───────┐
       EXP-A2           EXP-A3
          │
       ┌──┴──┐
    EXP-A4  EXP-A5
```

Lineage **只通过 `parent_experiment_id` 形成**。

### 16.2 关系基数

```text
one strategy → many experiments → many trials
```

### 16.3 轻量化（**强制**）

**不得**建 graph database / Strategy Tree service / lineage database / 复杂 ORM /
复杂 genealogy engine / 人工 `Strategy_A_v17/v18/v19` 命名体系。

**只需** `strategy_id` / `strategy_name` / `strategy_version` / `experiment_id` /
`parent_experiment_id` / `modification_reason` / `trial_id`，加上既有的
`parameter_hash` / `code_version` / `dataset_version` / `search_space_version` /
`evaluation_tier`。

> **Lineage 是图结构，不是人工命名负担。**

### 16.4 Strategy Version ≠ Parameter Trial（**关键约束**）

```text
EMA fast=10/12/14 slow=30  ⇒  不应产生 Strategy v1/v2/v3
```

策略逻辑未变时，`strategy_version` **不因参数搜索递增**。正确模型：

```text
same Strategy → same Experiment(Lineage) → multiple Trials → different parameter_hash
```

**只有策略逻辑实质变化才产生新 `strategy_version`。**

---

## 17. Trial Identity（D15）

| 问题 | 由谁回答 |
|---|---|
| 「这些 Trial 如何产生的？」 | **Lineage** |
| 「我们进行了多少次可计入多重检验的机会选择？」 | **DSR** |

```text
DSR 统计的不是 strategy_id count
DSR 统计的不是 experiment_id count
DSR 统计的是 eligible trial count
```

因此 `Experiment Count ≠ DSR N` 且 `Strategy Count ≠ DSR N`。

---

## 18. Modification Reason（D15）

**受控词表（10 项）**：

```text
PARAMETER_CHANGE / BUG_FIX / RISK_CONTROL / FEATURE_ADDITION / MODEL_CHANGE
DATA_CHANGE / COST_MODEL_CHANGE / VALIDATION_RESPONSE / STRESS_TEST / OTHER
```

自由文本必须拆分 `modification_reason_code`（机器统计）+ `modification_reason_detail`（人类解释）。

**禁止**把不可审计的纯自由文本作为唯一 reason（如 `"看起来更好"` / `"Sharpe 太低"`）。

**历史没有记录 ⇒ 保持 `UNKNOWN`，不得推测。**

---

## 19. Strategy Naming（D15）

**必须**：人类可读 / 描述策略逻辑 / 稳定 / 不含结果 / 不含 Sharpe / 不含收益率 /
不含「最好/最优」。

**禁止**：`Best_BTC_Strategy` / `Highest_Sharpe` / `Final_Winner` / `Optimal_Strategy` /
`Profitable_Breakout`。

**推荐**：`Dual EMA Trend Following` / `Volatility Adjusted Momentum` /
`RSI Mean Reversion` / `Breakout with Volatility Filter`。

> **结果必须进入 evaluation，而不是 strategy name。**

---

## 20. Historical Compatibility（横向纪律）

### 20.1 Historical truth is immutable

**不得**：给历史实验补造 `trial_id` / `strategy_id` / `parent_experiment_id` /
`modification_reason`；把 `UNKNOWN` 改成推测值；根据文件名 / 参数相似性 / 实验结果 /
日期推测。

**历史数据缺失：`UNKNOWN` 就是合法且最终状态。**

### 20.2 历史 Lineage 现状

```text
strategy_id          = UNKNOWN
parent_experiment_id = UNKNOWN
modification_reason  = UNKNOWN
```

### 20.3 文档迁移（D10）

Canonical Protocol **最终只保留一份**；本轮**不删内容致 line reference 失效**。
采用 `canonical section + migration note + legacy reference map`。

物理删除 `quant-protocol.md` 双拷贝 ⇒ **独立 migration implementation 任务**（MR-1）。

---

## 21. Agent Autonomous Research Contract

未来 Agent 可 `generate strategy` / `modify strategy` / `run trial` / `create child experiment`，但：

**每一次策略逻辑修改必须**：`create new experiment` + `record parent_experiment_id` +
`record modification_reason` + `record strategy_version`。

**参数搜索则**：`same strategy lineage` + `different parameter_hash` + `new trial`。

**不得**把参数搜索伪装成 strategy evolution。

---

## 22. Protocol Tests

### 22.1 交付物

**新增** `tests/unit/test_phase2_canonical_protocol.py`
（sha256 `0a196b5b568a5c0f720bf4b38ad3c27bc81c6245d3b3ecc6a5387ce1747ec25f`）。

```text
tests = 126   failures = 0   errors = 0   skipped = 0
```

### 22.2 覆盖矩阵

| 主题 | 测试数 | 代表断言 |
|---|---|---|
| §0 授权出处 / 优先级 | 4 | 逐字包含用户批准原文；5 级优先级有序 |
| D1 Canonical Map | 6 | `len(map)==10`；DSR `is_phase:false`；8 项 migration |
| D2 Trial Definition | 18 | 13 类操作 `counts_toward_dsr_n` 逐项；3 计数独立 |
| D3 DSR N | 7 | `COUNT(unique trial_id …)`；禁止来源；历史 `UNKNOWN` |
| D4 WFA vs TRUE_OOS | 6 | ⊂ IS_TRAIN ⇒ ≠ TRUE_OOS；WFE 语义；锁定区间 |
| D5 IS_Validate | 7 | 5 规则；生命周期有序；FREEZE 三证明；门语义冻结 |
| D6/D7 P2/P3 | 10 | Risk Aggregation Layer；TRUE OOS one-shot |
| D8 Search Space | 4 | 四属性；`DECLARATION_MISMATCH`；三件套不可互换 |
| D9 Evaluation Tier | 8 | 三词表；内部名 fail-closed；immutable |
| D10 文档迁移 | 2 | 唯一 canonical；双拷贝登记 |
| D11/D12 Versioning | 8 | 三轴拆分；`walk_forward.py` **不在** scope（反例） |
| D13 Orphan | 4 | 6 条孤儿已指派；FINAL 必含 P3 |
| D14 Trial Ledger | 6 | 16 字段；缺 8 列（反例）；additive |
| D15 Lineage | 12 | 身份不可互换；参数搜索不增版本；命名规则；四层不合并 |
| §15 Evidence 双谓词 | 3 | 四象限全可表达；A 不借 B 的 reason |
| §17/§18 历史 & 状态 | 6 | 不可变；7 态；状态共存 |
| 实现对接常量 | 7 | tier 词汇一致；空 ledger ⇒ `NOT_PERFORMED` |
| 变更范围守卫 | 14 | 11 个冻结资产 sha256 + 3 项结构守卫 |
| **合计** | **126** | |

### 22.3 **本轮测试发现的新缺陷（IR-12）**

`test_d5_phase_gate_semantics_frozen` 在编写中发现：**退化区间（宽度 ≤ 0）穿过
OOS 相位门被静默放行** —— 一个此前**未被登记的 fail-open**。

**实测证据**（`phase` 显式给出、进程内无 ungoverned 豁免）：

| 请求区间 | 结果 |
|---|---|
| `[2025-07-01, 2025-07-01+1ns)` | **RAISED** `PhaseNotDeclared` ✅ |
| `[2025-07-01, 2025-07-01+1h)` | **RAISED** `PhaseNotDeclared` ✅ |
| **`[2025-07-01, 2025-07-01)`（宽度 0）** | **ALLOWED** `NO_DECLARED_SEGMENT_INTERSECTION` ⚠️ |
| **`[t-2ns, t-1ns)`（宽度 1ns，落在 OOS 前）** | **ALLOWED** `NO_DECLARED_SEGMENT_INTERSECTION` ⚠️ |

**机制**（三环）：

```text
1. access._range_of()   不做 start < end 校验
   → 2. access._overlaps(a,b) = a[0] < b[1] and b[0] < a[1]
      对退化区间恒为 False（半开区间语义下数学上正确）
   → 3. access._decide()  sees intersected=() → 落兜底分支
      「请求区间不落在任何已声明段内（无法分类 -> 不阻止）」
      → 放行（而非 fail-closed）
```

**真实触发路径**：`utils.TimeRange.parse(t, t)`（宽度 0），或
`utils.slice_range(df, TimeRange.parse(t, t))` —— 后者**调用方没有** `.validate()`，
而 `TimeRange.validate()` 里恰好写着 `start >= end` 即非法。

**风险评估**：

- 当前**无数据泄漏** —— `slice_range` 对退化区间返回空切片。
- 风险在于**可区分性**：「执行了受门保护的查询但返回空」与「被门拒绝」在调用方看来
  不可区分；探测者可用退化区间确认某区间是否被门保护而不触发异常（信息侧信道）。
- 生产代码目前不构造退化区间（`walk_forward.py` 用配置派生的正宽度窗口），
  故实际暴露面小。

**处置**：**本轮不改内核**（修复需改 `access.py`，属禁止范围）⇒ 登记为
backlog **`IR-12`**，并把四条实测结果**冻结为测试事实**
（`test_d5_phase_gate_semantics_frozen` 第 3 条）。若未来收紧，该测试会失败并提示翻转。

### 22.4 测试纪律符合性

| 纪律 | 符合性 |
|---|---|
| 不运行新研究 | ✅ 仅调用纯函数 + 常量读取 |
| 不读 locked OOS | ✅ 只读 `segment_manifest.json` 元数据；不解引用 parquet |
| 不修改历史实验 | ✅ `experiments/**` 仅做「集合未变」断言 |
| 不生成生产实验结果 | ✅ 无 `experiments/` 写入 |
| 冻结资产 byte-identical | ✅ 11 个资产 sha256 逐一断言 |

### 22.5 测试发现的一处**协议自身**缺陷（已修）

`test_protocol_yaml_blocks_are_well_formed` 发现 §1.4 的 ``P10:`` 行末尾缺换行，
使下一行 `source_beta: [...]` 被**粘连**到 `P10` 行的 `note` 字符串末尾，
导致该 YAML 块的两个键塌成一个非法键。

**人眼看排版完全正常**，只有真正交给 YAML 解析器才会暴露 —— 这正是该守卫的价值。
已修复 + 加注。同类守卫现已常驻（该测试）。

---

## 23. Hash / Drift Audit

### 23.1 本轮**新增 / 修改**的文件

| 文件 | 类型 | sha256 |
|---|---|---|
| `knowledge/phase2-canonical-protocol.md` | **新增**（v1.0.0 → v1.0.1 patch） | `4ad6586433e741fec760106bab7bff71730633a96f548746ae14eb678c4bd077` |
| `tests/unit/test_phase2_canonical_protocol.py` | **新增** | `0a196b5b568a5c0f720bf4b38ad3c27bc81c6245d3b3ecc6a5387ce1747ec25f` |
| `reports/phase2-protocol-ratification.md` | **新增**（本文件） | **不在此处登记 —— 见 §23.4**（自指哈希是不动点问题，文件内不可能自洽） |

> **自指哈希说明（§23.4 要点）**：本报告登记变更清单，同时自己也**在**变更清单里
> ⇒ 若在本文件内写出自身的 sha256，写入动作本身会改变该哈希，产生**不动点问题**。
> 实测验证：反复「计算 → 回填 → 重算」**不收敛**（8 轮迭代后仍不相等；sha256 是强
> 单向函数，把自身哈希嵌入自身不存在可构造的不动点）。
> 因此本文件**不登记自身哈希**，与 `reports/phase2-p4-changed-files.json` 的
> `sha256_after = null` 是**同一结论的两种表述**。
> **闭环方式**：本报告的 sha256 由**下一个**阶段报告 / 变更清单登记。
> 在本轮内，唯一无法被内容寻址覆盖的文件就是本文件自身 —— 这是**如实登记**，
> 不是遗漏。
> 在上表之外，本报告本身**不登记**自身 sha256（理由见上方「自指哈希说明」）。
>
> **v1.0.0 → v1.0.1 变更内容**（指 canonical protocol）：仅两处 —
> （a）§1.4 正文「7 项」→「8 项」文字更正；
> （b）头部 `protocol_version` 递增 + 加迁移注记。
> **`mappings` 表与所有裁定内容均未改动。**

### 23.2 冻结资产（**全部 byte-identical**）

| 文件 | sha256 | 状态 |
|---|---|---|
| `scripts/walk_forward.py` | `a1655466b5d542e8be0a9efe15f461594af38f1cab71106aa97cb13d67058a47` | ✅ 未变 |
| `scripts/quantlab/versioning.py` | `e696bcd5fe379f95774794b692410b3b318c0a466c43bf7924d5040f58ae3001` | ✅ 未变 |
| `scripts/quantlab/trials.py` | `5c04f97b119ea212b151977f55a0101ac0ca633fb3269034093dfb3b30aaddf0` | ✅ 未变 |
| `configs/wf_config.yaml` | `1a7c6f166dacf90555d3b6b44a47353238ffbc533befaa616a99fc1bb5e5d6a2` | ✅ 未变 |
| `configs/split_config.yaml` | `972d5280537f1ffc393f1eba7d25d30db60e59a42e3f6b378496db49bae255f8` | ✅ 未变 |
| `configs/search_space.yaml` | `1bc55a8de63c5cc603f94e93cd676b8f8559a425fc2a5af036415b5f5b8625ec` | ✅ 未变 |
| `results.tsv` | `5d5328eb9546ed1d6ae9c98bcc82df53405bebbb4a7acfa90db36f5419f11595` | ✅ 未变 |
| `knowledge/quant-protocol.md` | `a107fcaba1da83f76b4ea4eb10ca326d4aebb74076b68cb60c0f146dea9afb5b` | ✅ 未变 |
| `knowledge/strategy-evaluation.md` | `81e206054524f3c4fca4b2d6b6e2449d50ef86cfa19ad4c5dc6590fedbb3e693` | ✅ 未变 |
| `knowledge/autonomous-discovery.md` | `58813be6ab5af982b4830772342442444868d6b110d3803c02f6a041fcba77be` | ✅ 未变 |
| `knowledge/data-pool.md` | `99ba786afa941813d39c2d8bb51514010e820e89ee72f035ba563510a20660a7` | ✅ 未变 |

> 上述 11 项 sha256 同时被 `test_change_scope_frozen_assets_unchanged` 参数化断言。

### 23.3 未触碰证明

| 项 | 证据 |
|---|---|
| `svgresults.tsv` | **不存在**（与 `phase2-p4-baseline.json` 的 `svgresults_tsv={"missing": True}` 一致） |
| `experiments/**` | 恰为历史 6 个产物，无新增（`test_experiments_dir_artifacts_unchanged`） |
| `experiments/trial_ledger.tsv` | **不存在**（`test_no_production_trial_ledger_was_created`） |
| `data/raw/**/*.parquet` | mtime 全为 `Sep 22 17:48–17:54`（早于本轮 09-24）⇒ 未写 |
| `knowledge/*.md` 集合 | 恰 5 份（含新增 canonical）；其余 4 份 sha256 未变 |
| locked OOS `[2025-07-01, 2026-09-01)` | **未读取**（见 §24） |

### 23.4 自描述清单条目无法自记录哈希（本文件）

本报告是**描述变更清单的文件本身** ⇒ 无法在自身内容中记录自身的 sha256。

**这不是「约定」而是「不可能」——已实测**：

```text
反复执行「计算 sha256 → 回填到文件 → 重新计算」 8 轮，
registered 与 actual 始终不相等（每轮回填都会改变哈希，形成一个移动靶）。
→ 该自指方程不存在可构造的不动点（在 SHA-256 的强单向性下）。
```

**处置**：本文件**不登记自身哈希**，明确写「由下一个阶段报告登记」。

**依据**：与 P4 已确立的同类规则一致 —— `reports/phase2-p4-changed-files.json`
对自身记 `sha256_after = null`。两者是**同一结论的两种表述**。

**闭环要求**：一旦本报告**定稿**，其真实 sha256 必须登记在**下一个**阶段报告 /
变更清单中，否则「声明外漂移」守卫对本文件失效。

**本轮的诚实边界**：本轮内，唯一无法被内容寻址覆盖的产物就是本报告自身。
其余每一件新增 / 冻结资产都已在 §23.1 / §23.2 用 sha256 固定，
并同时被 `test_change_scope_frozen_assets_unchanged` 参数化断言。

---

## 24. Remaining UNKNOWN

| # | UNKNOWN | 为何无法解决 | 合法最终状态？ |
|---|---|---|---|
| U-1 | 历史 DSR `N` | `_is_trials.csv` 无 `experiment_id`；文件按 method 覆盖 | ✅ **永久 UNKNOWN**（D3 明文） |
| U-2 | 历史 `strategy_id` | 无任何直接证据 | ✅ 永久 |
| U-3 | 历史 `parent_experiment_id` | 无 lineage 记录 | ✅ 永久 |
| U-4 | 历史 `modification_reason` | 未记录 | ✅ 永久 |
| U-5 | `IS_Validate` 是否曾被评估 | 无生产调用点 | 待未来实施 |
| U-6 | `executed_trials=210` 与 `n_param_hashes=35` 的**哪个**是历史 N 的正确量级 | D3 未裁定前不可判定，且历史 N 本身已 UNKNOWN | ✅ 计数差异已登记为「存在理由」 |

> **全部 UNKNOWN 保持 UNKNOWN —— 本轮无任何一项被「解决」为推测值。**

---

## 25. Remaining USER_DECISION_REQUIRED

**D1–D15 已全部 RATIFIED**（用户 2026-09-24 显式批准）。以下为**新出现的**待裁定项
（本轮产生，尚未获批准）：

| # | 待裁定项 | 背景 | 建议 |
|---|---|---|---|
| **UD-1** | 是否实施 `IR-12`（退化区间 fail-open 收紧） | 本轮新发现，需改 `access.py` | 建议优先（安全边界） |
| **UD-2** | 协议物理删除双拷贝的**时点与方式** | D10 已裁定「最终只保留一份」，但删除时机未定 | 建议单独 migration 任务 |
| **UD-3** | `IR-1`…`IR-11` 的实施**顺序与批组** | 依赖关系已由 backlog 登记，但未排序授权 | 建议按 §11.5 五步 + 依赖 DAG 排序 |
| **UD-4** | Phase 2 实施的**下一次授权范围** | 本轮明确不授权实施 | 待用户单独下达 |

> **注意**：UD-1…UD-4 **不阻塞**任何已裁定事项；它们是「下一步做什么」的问题，
> 不是「协议内容是什么」的问题。

---

## 26. Implementation Readiness

### 26.1 Backlog 汇总（全部 `REQUIRED_LATER`）

**生产代码类（`IMPLEMENTATION_REQUIRED`）**

| ID | 事项 | 需修改 |
|---|---|---|
| IR-1 | 三份 config 共用 `config_version` | 拆三轴 |
| IR-2 | `walk_forward.py` 不在 `code_version` 范围 | 扩 scope 至 dependency closure |
| IR-3 | `trials.py` 的 `configured_trials` 读不存在列 `expected_configured` | 修分支或补列 |
| IR-4 | `test_no_bypass_paths.py` 被引用但不存在 | 补测试 |
| IR-5 | `access._range_of()` 对 plain dict fail-open | 收紧类型校验 |
| IR-6 | Trial Ledger 缺 8 列（含 `counts_toward_dsr_n`） | additive + versioned 扩展 |
| IR-7 | 无代码强制 `PARAMETER_FROZEN` | 接线 `FREEZE_DECLARATION_REQUIRED` |
| IR-8 | 版本指纹未含 search space | 回显 `search_space_hash` |
| IR-9 | `search_space.yaml`(16) vs 生效 grid(35) authority 冲突 | 裁决单一 authority |
| IR-10 | `IS_Validate` 未锁定 | 锁 `read_allowed_research_phase` |
| IR-11 | Ledger 缺 `experiment_id` → 历史不可归属 | 未来运行写入 |
| **IR-12** | **退化区间穿过 OOS 门 fail-open** | **`_range_of()` 校验 `start < end`；`slice_range()` 补 `validate()`** |

**文档迁移类（`MIGRATION_REQUIRED`）**

| ID | 事项 |
|---|---|
| MR-1 | `quant-protocol.md` 双拷贝物理收敛（独立 migration 任务） |
| MR-2 | 历史报告 α 编号 migration note 注入（**不得机械替换**） |
| MR-3 | `phase2-entry-gate.md` 标注 `HISTORICAL_SUPERSEDED`（只加注，不删内容） |

### 26.2 依赖顺序（建议，待 UD-3 批准）

```text
1. IR-1（配置版本轴）  ─┐
2. IR-5 + IR-12（门收紧）─┼→ 安全边界先闭
3. IR-2 + IR-4（版本 & 守卫）─┘
4. IR-10 + IR-7（IS_Validate 锁 + FREEZE gate）→ 才能谈 TRUE_OOS
5. IR-6 + IR-11 + IR-3（Ledger）→ 才能谈 DSR
6. IR-8 + IR-9（Search Space authority）
7. DSR 接线（**最后**：`N` 是前面每步如何记 trial 的函数）
```

> **DSR 必须最后接**：论证见 `phase2-protocol-reconciliation.md` §11。
> 先做会固化错误的 `N` 语义。

### 26.3 就绪度判定

```text
Protocol readiness      = RATIFIED / COMPLETE
Implementation readiness = NOT_STARTED（0 项 backlog 被实施）
Research readiness       = NOT_STARTED（无新研究运行）
```

**本轮不进入任何 Phase 2 implementation。**

---

## 27. Stop Decision

### 27.1 Final Verification（任务书 §34 四项）

**A. Change Scope**

| 检查 | 结果 |
|---|---|
| `data/**` unchanged | ✅ parquet mtime 全 ≤ 09-22 |
| `experiments/**` unchanged | ✅ 恰历史 6 产物 |
| `configs/**` unchanged | ✅ 3 份 sha256 未变 |
| `results.tsv` unchanged | ✅ sha256 未变 |
| `svgresults.tsv` unchanged | ✅ 不存在（与 baseline 一致） |
| locked OOS unchanged | ✅ 未读取、未写 |

**B. Production**

| 检查 | 结果 |
|---|---|
| 生产研究代码 unchanged | ✅ 11 项冻结资产全部 byte-identical |
| 生产实验执行 = 0 | ✅ 无 `experiments/trial_ledger.tsv`；无新产物 |

**C. Protocol**

| 检查 | 结果 |
|---|---|
| `D1–D15 = RATIFIED` | ✅ 15/15 |
| `Implementation = NOT_STARTED` | ✅ |
| `Research = NOT_STARTED` | ✅ |
| `Production Wiring = NOT_STARTED` | ✅ |

**D. Historical**

| 检查 | 结果 |
|---|---|
| `UNKNOWN remains UNKNOWN` | ✅ 6 项 UNKNOWN 无一项被改写为推测值 |
| 历史报告未改写 | ✅ `phase2-protocol-reconciliation.md` / `phase2-overall-gate-review.md` sha256 未变 |
| 未补造 `trial_id` / `strategy_id` / `parent_experiment_id` / `modification_reason` | ✅ |

### 27.2 回归证据

```text
全量套件：763 passed / 0 failed / 0 error / 0 skipped
（基线 634 → 634 + 3（新增守卫）+ 126（本套件）= 763）

测试 ID 集合比对：protocol suite ⊂ full suite ✅（无测试消失）
```

### 27.3 停机

```text
PROTOCOL_RECONCILIATION_COMPLETE
Protocol: RATIFIED
D1–D15: RATIFIED
Implementation: NOT_STARTED
Research: NOT_STARTED
Production Data: UNCHANGED
Historical Assets: UNCHANGED
Locked OOS: UNTOUCHED
```

**立即停止。** 不因 Protocol 已 `RATIFIED` 而自动进入任何 Phase 2 implementation。

---

## 附录 A —— 授权记录（**效力来源，区别于自证式 RATIFIED**）

```text
granted_at   : 2026-09-24
granted_by   : USER
grant_scope  : D1–D15 protocol ratification
literal_text :
  「我现在明确批准 D1–D15。以下内容即为本项目当前的正式用户裁定（USER RATIFICATION）。
    不得再次要求我确认这些 D 项。但是：批准 Protocol ≠ 授权实施 Phase 2。」
```

**与上一轮「自证式 RATIFIED」的区别**：上一轮任务书**自己预写**裁定结论
（如「D1 正式采用 β numbering」）并要求据此输出 `RATIFIED` —— 那会把任务书的
预写内容伪装成用户批准，产出**虚假批准记录**，故被拒绝。
本轮用户**直接写出**批准原文，因此 `RATIFIED` 有可核验的效力来源。

## 附录 B —— 本报告未做的事（逐项）

```text
P2 / P3 / P5 / P6 / P7 / P8 / P9 / P10 实现              ❌ 未做
DSR production wiring                                     ❌ 未做
Trial Ledger production execution                         ❌ 未做
TRUE_OOS execution                                        ❌ 未做
production research                                       ❌ 未做
new parameter search / MC / stress / regime / OOS         ❌ 未做
读取 locked OOS [2025-07-01, 2026-09-01)                  ❌ 未做
修改生产代码 / 配置 / 数据 / 历史实验                        ❌ 未做
补造 trial_id / strategy_id / parent_experiment_id        ❌ 未做
把任何 UNKNOWN 改写为推测值                                 ❌ 未做
```

## 附录 C —— 相关文件

| 文件 | 关系 |
|---|---|
| `knowledge/phase2-canonical-protocol.md` | **本轮新增**，唯一权威协议（v1.0.1） |
| `tests/unit/test_phase2_canonical_protocol.py` | **本轮新增**，126 项契约测试 |
| `reports/phase2-protocol-reconciliation.md` | 历史输入，**未改** |
| `reports/phase2-overall-gate-review.md` | 历史输入，**未改** |
| `reports/phase2-p4-changed-files.json` | P4 阶段变更链（`sha256_after=null` 先例） |
