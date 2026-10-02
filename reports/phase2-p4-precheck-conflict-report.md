# Phase 2 — P4 Walk-Forward：只读预检 + 冲突报告

- **报告日期**：2026-09-23
- **对应授权**：`# Phase 2 — P4 Walk-Forward：授权实施` §一–§二十
- **当前状态**：`P4_PRE_IMPLEMENTATION_STOPPED`（**未写任何生产代码**，停在 §二.5 强制停手点）
- **停手依据**：授权 §二.5「如果发现 P4 的协议定义与当前代码存在冲突：**立即停止，先报告冲突，不自行裁定**。」
  另有 §七「如果现有 ReasonCode 不够：**先报告，不自行增加。**」、§十五「如果项目协议没有规定某一个字段：**不要擅自扩大契约。先报告。**」
- **基线快照**：`reports/phase2-p4-baseline.json`（15149 bytes，本次复核**零漂移**）
- **本文件性质**：纯取证 + 冲突登记 + 待裁定问题清单。**不含任何实施结论。**

---

## §0 结论摘要

| # | 事项 | 性质 | 阻塞 P4 实施 |
|---|---|---|---|
| **C1** | `evaluation_tier` 词汇表冲突（协议 `EXPLORATORY/MAJOR_CANDIDATE/FINAL_CANDIDATE` vs 代码 `CORE/ROBUSTNESS/STATISTICAL/FULL`），且代码默认填充与 Phase 1 设计 Q5 决策相反 | 协议 ↔ 代码冲突 | 🔴 **是** |
| **C2** | 无登记的 `ReasonCode` 表达「OOS 边界违规」；历史违规只以自由文本 `classification` 存在，`engine.py` 还在产自由文本 reason | 契约缺口（§七 禁自由文本） | 🔴 **是** |
| **C3** | 「OOS 完整性」判据**不唯一**：现行代码判据（须落在 `IS_Train` 内）与历史资格裁定判据（只看 locked OOS 相交）对 **WF_02/WF_03 给出相反结论** | 协议/裁定 ↔ 代码冲突（**实测**） | 🔴 **是** |
| **C4** | 协议 §21 要求的逐窗 **train CAGR** 在产物中缺失（现有 `is_total_return` ≠ CAGR） | 协议强制字段缺失 | 🟡 需确认写盘形态 |
| **C5** | 协议 §42.5 的 `wfe_status_counts` / `wfe_distribution` 与 §47 的 `WFE Method` 未进入 WFO 产物（聚合函数已存在但未接线） | 协议强制字段缺失 | 🟡 需确认挂载位置 |
| **C6** | P4 是否翻转 `engine.py:383` 的 `robustness.walk_forward_status`（`NOT_PERFORMED` → 实际状态） | 与 §十九⑧ A/B 判据冲突 | 🟡 需裁定 |
| **C7** | §五 的 `train_start/train_end/test_start/test_end` 与既有 `is_*`/`oos_*` 命名关系 | 命名裁定（低风险） | 🟢 否 |

**未发现冲突的项（已逐项实测确认，可直接按现状使用）**：

- **WFE 定义唯一且已文档化**：`evaluation/wfe.py:40` `WFE_DEFINITION = "oos_sharpe / is_sharpe"`，与 `walk_forward.py:687` `wfe = float(num) / float(is_sharpe)`、`configs/wf_config.yaml:76–83` 注释三者一致 → 满足协议 §22「The exact WFE formula must be explicitly documented by the implementation」，**不存在多定义歧义**。
- **WFE 聚合口径已隔离不稳定分母**：`wfe.py:87` 仅 `VALID` 进入分布，`UNSTABLE_DENOMINATOR` 排除 → 满足 §22「must not be treated as an ordinary valid WFE observation」。
- **生产 WFA 主路径确实过 OOS 门**：`walk_forward.py:1024` 声明 `RESEARCH` 相位；`:574` / `:657` 两次 `utils.slice_range` → `utils.py:388` `access.guard_range` → `access.py:688` fail-closed 抛 `SegmentAccessDenied`；`main()` `:1189` 捕获后 `return 7`。另有 `:1132–1179` 的 `IS_Train` 边界前置检查（`strict` → `return 5`，`trim` → `return 6`）。**无旁路**。
- **P4 不重实现指标的前提已成立**：`walk_forward.py:226–234` → `adapters.from_portfolio` → `projection.project_wfo_metrics` → `evaluation.metrics`；VectorBT 只做组合模拟（§八 满足）。
- **§十六 的 6 个历史越界窗口保持标记状态**：sidecar `violations` 6 条（WF_04/05/06 × rolling/expanding），全部 `oos_evidence_eligible=false`；`window_scan` 12 条。

---

## §1 授权范围复核（只读确认，不扩权）

| 授权条款 | 本次预检确认状态 |
|---|---|
| §一 只做 P4；DSR **保持** `NOT_PERFORMED` | `experiments/trial_ledger.tsv` **不存在** → `evaluation/dsr.py:441` 走 `trial_ledger:(missing)` 分支；`engine.py:414–416` `dsr_status=NOT_PERFORMED`。**未触碰** |
| §一 禁止 MC / PSR / Parameter Stability / Multiple Testing / Regime / Stress / Concentration / RiskOfRuin / 自主发现 / 策略搜索 | `engine.py:79–80` `phase2_placeholder_blocks()` 维持占位；`engine.py:383–384` 仅 `walk_forward_status` 与 `wfe` 两个名额与 P4 相关，其余保持 `NOT_PERFORMED`。**未触碰** |
| §四 两相 OOS Gate 保持 | `access.py:621–647` `FROZEN_EVALUATION` 放行 / `RESEARCH` 拒绝 / 未声明相位 fail-closed。**未触碰** |
| §十 Trial Count 只读、不创建 | `walk_forward.py:772` `DEFAULT_TRIAL_LEDGER="experiments/trial_ledger.tsv"`；`:1332–1402` 为写入路径（`--no-trial-ledger` 可跳过）。**未执行任何写入** |
| §十一 历史资产保护 | 32 个 `scripts/` 文件 + 3 configs + 18 data + 6 experiments **sha256 零漂移**（§6 附录） |

---

## §2 只读基线（不可变快照）

快照文件：`reports/phase2-p4-baseline.json`

```
generated_at_utc / phase / production_code(32) / protected_configs(3) / protected_data(18)
protected_experiments(6) / protected_results_tsv / svgresults_tsv / oos_eligibility_sidecar
reports/evaluation/phase1_baseline.json / reports/evaluation/phase15_changed_files.json
reports/evaluation/regression/ab_regression_result.json
code_version / vectorbt_version / python_version / ab_verdict
```

**本次复核（重新 sha256 对比）**：

| 类别 | 条目数 | 异常 |
|---|---|---|
| `scripts/**/*.py` 生产代码 | 32 | **NONE** |
| `configs/`（`wf_config.yaml` / `split_config.yaml` / `search_space.yaml`） | 3 | **NONE** |
| `data/`（raw/manifest/splits） | 18 | **NONE** |
| `experiments/`（6 个 WFO 产物） | 6 | **NONE** |
| `svgresults.tsv` | — | `{"missing": True}`（仍不存在） |
| `code_version` | — | `f70fddc25e71be05bcb54e2ccfff51fce92973cb7beab468cfe294fa14ce736d` |
| `ab_verdict`（Phase 1.5 基线） | — | `PASS` |

**结论**：进入 P4 前无任何未登记的代码/配置/数据/历史产物变更。§二.3 的基线冻结成立。

---

## §3 现状盘点（已有能力 vs 缺口）

### 3.1 已实现且可直接复用

| 组件 | 位置 | 能力 |
|---|---|---|
| WFE 聚合消费侧 | `evaluation/wfe.py:50–121` `aggregate_wfe()` | 返回 `wfe_definition` / `wfe_denominator_min_abs_sharpe` / `wfe_valid_count` / `wfe_unstable_count` / **`wfe_status_counts`** / **`wfe_distribution`** / `wfe_mean|median|min|max` / `status` / `reason` / `n_windows_considered` / `status_inferred` |
| WFO 只读桥接 | `evaluation/wfo_adapter.py`（272 行） | `wfo_window_identity` / `wfo_summary` / `wfo_wfe_block` / `wfo_reevaluation_capability` / `evaluate_wfo_window_export` / `WFO_REEVALUATION_BLOCKED_REASON="WFO_REEVALUATION_REQUIRES_WINDOW_INPUT_EXPORT"` |
| 窗口生成 | `walk_forward.py:486–532` `generate_windows()` | rolling / expanding，纯 timedelta |
| 边界检查 | `walk_forward.py:74–94` / `:97–111` | `check_windows_within_is_train` / `filter_windows_within_is_train` |
| 逐窗执行 | `walk_forward.py:540–763` `run_window()` | IS 寻优 → 锁参 → OOS 单次评估 → WFE |
| WFE 状态常量 | `walk_forward.py:354–357` | `DEFAULT_WFE_MIN_ABS_SHARPE=0.1` / `WFE_STATUS_VALID="VALID"` / `WFE_STATUS_UNSTABLE="UNSTABLE_DENOMINATOR"` |
| 历史资格 sidecar | `reports/evidence-eligibility/historical_oos_boundary_violations.json` | `schema_version="EVIDENCE-ELIGIBILITY-1.0.0"` / `policy.decision="RETAIN_HISTORY_ISOLATE_ELIGIBILITY"` / `verdict="HISTORICAL_RESULTS_RETAINED_EVIDENCE_ELIGIBILITY_ISOLATED"` / 6 violations / 12 window_scan |

### 3.2 WFO 产物**当前**字段（实测）

`walk_forward_{method}_windows.csv` 列（`walk_forward.py:1480–1508`，25 列）：

```
window_id, method, status, is_start, is_end, oos_start, oos_end, is_bars, oos_bars,
fast_window, slow_window, parameters_locked, oos_touched_for_selection,
is_sharpe, is_total_return, is_max_drawdown, is_trades,
oos_sharpe, oos_total_return, oos_max_drawdown, oos_trades,
wfe, wfe_status, n_warnings, warnings
```

`walk_forward_{method}.json` 顶层键（`walk_forward.py:1409–1470`）：

```
generated_at, engine, engine_note, symbol, timeframe, method, bars_per_day,
annualization_factor, data_version, config_hash, wf_config_hash, wf_config_path,
wf_config_source, split_config_path, split_config_source, wf_config_version,
is_train_boundary, boundary_semantics, costs, init_cash, parameter_grid,
n_param_combos, min_trades_is, min_trades_oos, ranking, ranking_spec, wfe_config,
metric_authority, trial_ledger, windows, aggregate, leakage_audit, env
```

`aggregate` 键（`:1284–1309`）：`n_windows_total`, `n_windows_evaluated`, `is_sharpe_mean`, `oos_sharpe_mean`, `wfe_denominator_min_abs_sharpe`, `wfe_valid_count`, `wfe_unstable_count`, `wfe_mean`, `wfe_median`, `wfe_min`, `wfe_max`, `oos_total_return_mean`, `oos_sharpe_positive_ratio`, `is_oos_degradation`

### 3.3 §五 要求字段 × 现状对照

| §五 要求字段 | 现状 | 备注 |
|---|---|---|
| `window_id` | ✅ `windows.csv` / `windows[]` | — |
| `train_start` / `train_end` | ⚠️ 语义等价物 `is_start` / `is_end` | 命名不同（见 C7） |
| `test_start` / `test_end` | ⚠️ 语义等价物 `oos_start` / `oos_end` | 命名不同（见 C7） |
| `is_train_period` | ❌ 缺失（`engine.py:460` 有顶层同名字段） | 见 C7 |
| `is_validate_period` | ❌ 缺失（`engine.py:461` 有顶层同名字段） | 见 C7 |
| `oos_period` | ❌ 缺失（`engine.py:462` 有顶层同名字段） | 见 C7 |
| `evaluation_tier` | ❌ 缺失 + **词汇表冲突** | **C1** |
| `oos_integrity_status` | ❌ 缺失 + **判据不唯一** | **C3** |
| `oos_evidence_eligible` | ❌ 缺失 + **判据不唯一** | **C3** |

---

## §4 冲突与缺口登记

### C1 — `evaluation_tier` 词汇表冲突 🔴 阻塞

**协议侧**

- `knowledge/strategy-evaluation.md:154–158`：
  > `# 4. Evaluation Tier`
  > Every strategy evaluation must declare an `evaluation_tier` before evaluation begins.
  > Supported tiers:
  > `## 4.1 EXPLORATORY` / `## 4.2 MAJOR_CANDIDATE` / `## 4.3 FINAL_CANDIDATE`
- `knowledge/strategy-evaluation.md:1294–1306`（`## 42.3 Data / Split Integrity`）把 `evaluation_tier` 与 `is_train_period` / `is_validate_period` / `oos_period` / `oos_integrity_status` 并列列为**必须输出字段**——这正是授权 §五 的字段清单来源。

**代码侧**

- `scripts/quantlab/evaluation/contracts.py:101–105`
  ```python
  #: Phase 1 唯一评估层级（授权 §6）。
  EVALUATION_TIER: str = "CORE"
  #: 未来层级（授权 §6 明确 OUT OF SCOPE，此处仅登记名称，不实现）。
  DEFERRED_TIERS: tuple[str, ...] = ("ROBUSTNESS", "STATISTICAL", "FULL")
  ```
- `contracts.py:346`：`EvaluationContext.evaluation_tier: str = EVALUATION_TIER` → **默认即非空**，故 `engine.py:443–448` 恒输出 `evaluation_tier="CORE"` + `evaluation_tier_status="COMPLETED"`，`:449–452` 附注「Phase 1 仅支持 CORE；ROBUSTNESS / STATISTICAL / FULL 为未来层级，未实现」。
- **协议词汇在代码侧零引用**：`grep -rn "EXPLORATORY\|MAJOR_CANDIDATE\|FINAL_CANDIDATE" scripts/ tests/ configs/` → **0 命中**（仅 `reports/evaluation-implementation-gap-audit.md:148,1176` 两处历史审计文字）。
- **与已记录决策相反**：`reports/evaluation-engine-phase1-design.md:1664` Q5 的建议是「Phase 1 **不填**，置 `NOT_PERFORMED` + reason」；现实现却默认填 `CORE` + `COMPLETED`。

**冲突实质**：协议定义了 `evaluation_tier` 的**受控取值集**（3 个），代码使用了该集合之外的 4 个名字。授权 §五 要求 P4 的 Window 模型表达该字段 → P4 无法在不裁定的情况下选值。

**可选路径**

| 选项 | 内容 | 风险 |
|---|---|---|
| **A** | 直接沿用现有常量值 `CORE` | 把非协议取值写入新产物；§4「Supported tiers」被绕过 |
| **B** | 输出 `null` + `status="NOT_PERFORMED"` + 登记理由码 | 与 Phase 1 设计 Q5 一致、与 §42.7「若输出不可用须显式状态」一致；但需一个登记 ReasonCode（与 C2 同源问题） |
| **C** | 映射到协议词汇（需人工指定本实验线属于 EXPLORATORY / MAJOR_CANDIDATE / FINAL_CANDIDATE） | 需人工声明研究层级；一旦声明，§4.2/§4.3 的必需组件范围随之生效（会牵连 P4 之外的模块） |

**建议**：**B**（不发明、不覆盖协议词汇，且与已记录决策一致）。**最终由用户裁定。**

---

### C2 — 无登记的 OOS 边界违规 `ReasonCode` 🔴 阻塞

**协议/授权侧**

- 授权 §七：缺失/无效/计算失败/**OOS 违规**/**历史边界违规**必须以 `status + reason` 表达，且「**No free-text reasons — must use registered `ReasonCode`**」；「如果现有 ReasonCode 不够：**先报告，不自行增加。**」

**代码侧**

- `evaluation/status.py:146–213` 共 **38** 个 `ReasonCode`。与治理相关的仅：
  `OOS_BLOCKED_IN_RESEARCH_PHASE` / `FREEZE_DECLARATION_REQUIRED` / `FREEZE_DECLARATION_INCOMPLETE` / `OOS_ALREADY_EVALUATED` / `SEGMENT_NOT_IN_SPLIT_CONFIG` / `PHASE_2_SCOPE` / `NOT_IMPLEMENTED_IN_PHASE_1`。
  → **没有任何**表达「窗口越出允许范围 / 与 locked OOS 相交」的码。
- `UNSTABLE_DENOMINATOR` **不是** `ReasonCode`，它只是 WFE 状态字面量（`walk_forward.py:357` / `wfe.py:35`）。
- 该违规目前**只以自由文本**存在：
  - sidecar `violations[].classification = "HISTORICAL_OOS_BOUNDARY_VIOLATION"`（字符串，未登记）
  - `engine.py:353`：`"reason": f"OOS_INTEGRITY:{oos_integrity_status}"` —— **自由文本拼接**，直接违反 §七。
- **新增码有硬门**：`tests/unit/test_reason_code_coverage.py:207` `assert len(all_codes) == 38`、`:208` `assert len(UNREACHABLE_REASON_CODES) == 5`、`:202` 要求「实现实际使用集合 == 全表 − 不可达白名单」。→ 任何新增码都必须同步修改该测试文件及其 `:193` 的历次变动登记注释。

**可选路径**

| 选项 | 内容 | 风险 |
|---|---|---|
| **i** | 登记新码（如 `OOS_BOUNDARY_VIOLATION`，必要时区分 `HISTORICAL_` 来源）+ 同步更新覆盖门测试 | 扩大受控词汇表；需用户批准（§七 明令） |
| **ii** | 复用 `OOS_ALREADY_EVALUATED` | 语义不符：该码意为「OOS 已被消费」，而非「窗口跨越边界」 |
| **iii** | 保持 sidecar 字符串，不登记 | 违反 §七；且 `engine.py:353` 的自由文本污染继续 |

**建议**：**i**（最小新增；并**顺带**把 `engine.py:353` 的自由文本 reason 换成登记码——这属既有违规修复，是否纳入 P4 需用户确认）。**最终由用户裁定。**

---

### C3 — 「OOS 完整性」判据不唯一；历史资格裁定与现行代码判据互相矛盾 🔴 阻塞

这是本次预检**最重要的发现**，且为**实测**结论。

**两个并存谓词**

| | 谓词 A：`IS_Train` 边界 | 谓词 B：locked OOS 相交 |
|---|---|---|
| 实现 | `walk_forward.py:74–94` `check_windows_within_is_train` | `access.py:591–597` `locked_segments_intersecting` |
| 判据 | 窗口的 IS 与 OOS **全部**落在 `IS_Train=[2024-01-01,2025-03-31)` 内 | 窗口的 OOS 是否与 `OOS=[2025-07-01,2026-09-01)` 相交 |
| 触发后果 | `strict` → `return 5`（`:1159`）；`trim` → `return 6`（`:1169`） | `access.guard_range` 抛 `SegmentAccessDenied` → `main()` `return 7`（`:1201`） |
| 配置 | `configs/wf_config.yaml:110` `boundary_policy: "strict"` | 段锁定：`OOS.is_locked_in_research=True`，`IS_Train` / `IS_Validate` 为 `False`（实测） |
| 历史资格引用 | — | sidecar `window_scan[].intersects_locked_oos`（Q2 裁定的资格依据） |

**实测差异**（用真实 `generate_windows()` + 两套判据对历史参数与当前配置重算，只读）

历史产物参数（`start=2024-07-01` / `n_windows=6` / `is=180` / `oos=60` / `step=60`）：

```
WF_01 IS[2024-07-01,2024-12-28) OOS[2024-12-28,2025-02-26)  within_IS_Train=True   locked=()          A=合规 B=合规
WF_02 IS[2024-08-30,2025-02-26) OOS[2025-02-26,2025-04-27)  within_IS_Train=False  locked=()          A=违规 B=合规  ← 判据冲突
WF_03 IS[2024-10-29,2025-04-27) OOS[2025-04-27,2025-06-26)  within_IS_Train=False  locked=()          A=违规 B=合规  ← 判据冲突
WF_04 IS[2024-12-28,2025-06-26) OOS[2025-06-26,2025-08-25)  within_IS_Train=False  locked=('OOS',)    A=违规 B=违规
WF_05 IS[2025-02-26,2025-08-25) OOS[2025-08-25,2025-10-24)  within_IS_Train=False  locked=('OOS',)    A=违规 B=违规
WF_06 IS[2025-04-27,2025-10-24) OOS[2025-10-24,2025-12-23)  within_IS_Train=False  locked=('OOS',)    A=违规 B=违规
```

当前 `configs/wf_config.yaml`（`start=2024-01-01` / `n_windows=8` / `is=150` / `oos=30` / `step=30`）：

```
WF_01…WF_08  全部 within_IS_Train=True  且 locked=()   → A=合规 B=合规（8/8 干净）
```

**冲突实质**

1. sidecar（Q2 已裁定）判 **WF_02 / WF_03 为合规证据**（`oos_evidence_eligible=true`，仅 WF_04/05/06 为 `HISTORICAL_OOS_BOUNDARY_VIOLATION`）；
2. 而**现行代码**的判据 A 会把 WF_02 / WF_03 判为越界（`boundary_policy=strict` 下直接 `return 5`，连 OOS 评估都不会发生）；
3. → 授权 §五 要求 P4 逐窗输出 `oos_integrity_status` / `oos_evidence_eligible`，§十五 要求输出 `excluded_windows` / `invalid_windows` 计数。**判据选 A 还是选 B，会让计数与既有历史裁定互相矛盾。**
4. 另：授权 §五 明确「**不要把 Validation 与 OOS 混为一谈**」。历史 WF_02 / WF_03 的 OOS 落在 `IS_Validate=[2025-04-01,2025-06-30)` 内——在谓词 B 下它们是**干干净净的 Validation 期窗口**，在谓词 A 下它们是**违规**。这正是"混为一谈"的现场。

**可选路径**

| 选项 | 内容 | 影响 |
|---|---|---|
| **A** | 统一采用谓词 A（`IS_Train` 边界） | 与现行代码一致，但**与 Q2 历史裁定冲突**：需重新裁定 WF_02/WF_03 的资格 |
| **B** | 统一采用谓词 B（locked OOS） | 与历史裁定一致，但与现行 `boundary_policy=strict` 语义不一致（会出现"P4 判合规、重跑却 exit 5"） |
| **C** | **两个谓词并列暴露、不合并**：如 `is_train_boundary_ok` + `locked_oos_clear`，`oos_evidence_eligible` 的定义由用户指定（或要求两者皆为真） | 既不改写历史裁定，也不掩盖现行代码判据；代价是字段数增加（是否属"擅自扩大契约"需用户确认） |

**建议**：**C**（信息最完整，且不擅自替用户改历史裁定的口径）。**最终由用户裁定。**

> 附注：当前配置下 8 窗在两谓词下均为合规，因此 P4 的真实数据 E2E **可以**在现行配置上跑出零违规结果（§十九③⑥⑦ 可满足）。C3 的争议只影响**历史窗口的资格重述**与**失败窗口的计数定义**。

---

### C4 — 协议 §21 要求逐窗 train CAGR，产物缺失 🟡 需确认

**协议**：`knowledge/strategy-evaluation.md:650–660`

> Each walk-forward window must identify:
> * training period; * testing period; * train Sharpe; * test Sharpe; ***train CAGR***;
> * test return; * test MDD; * trade count; * relevant execution statistics.

**现状**：`walk_forward.py:727–734` `is_metrics` 仅 `sharpe / total_return / max_drawdown / trades / win_rate`；CSV `:1496–1503` 同源。**无 `is_cagr`**。（`is_total_return` 是区间收益，与 CAGR 不是同一量：见 P1 审计 §3.1。）

**可行性**：P1 已交付权威 `evaluation.metrics.cagr`（`metrics.py`，`YEAR_DAYS=365`），补齐属授权 §八 允许的「调用 `evaluation.metrics`」。

**需确认**：新增字段的落地形态——
- (a) 仅 JSON（`windows[].is_metrics.cagr` + `is_metrics_status.cagr`）；
- (b) JSON **与** CSV 列（`is_cagr`）。
  (b) 会让 **`experiments/*_windows.csv` 的列集合变化**；历史文件不可改写（§十一），因此只对**新运行**生效，且 §十九⑧ A/B 必须接受"仅新增列"。

**建议**：(b)，但需用户确认 A/B 判据接受新增 CSV 列。

---

### C5 — 协议 §42.5 / §47 字段未进入 WFO 产物 🟡 需确认

**协议**：`knowledge/strategy-evaluation.md:1335–1356`（`## 42.5 Robustness`）

```
parameter_stability_status
parameter_stability_results

walk_forward_status
walk_forward_windows

wfe_status
wfe_mean
wfe_median
wfe_min
wfe_max
wfe_distribution
wfe_status_counts
```

另 `:1526`（§47 审计轨迹）列出 `WFE Method`。

**现状**：

- `walk_forward.py:1284–1309` `aggregate` 有 `wfe_valid_count` / `wfe_unstable_count` / `wfe_mean|median|min|max`，但**无** `wfe_status_counts` / `wfe_distribution` / `wfe_definition` / `wfe_status`（作为独立字段）。
- `evaluation/wfe.py:50–121` `aggregate_wfe()` **已实现全部缺失字段**，但 `walk_forward.py` **未调用**它：
  `grep -rn "aggregate_wfe\|wfe_block" scripts/ tests/` → 仅 `evaluation/wfe.py`（定义）、`evaluation/wfo_adapter.py`（`wfo_wfe_block`）、`tests/integration/test_legacy_and_wfo.py:214,225,234,241,248`。**生产脚本零引用。**

**需确认**：挂载位置——
- (a) 合并进现有 `aggregate` 块（保持 `wfe_mean` 等 6 个标量逐位不变，纯新增键）；
- (b) 新增顶层 `wfe` 块（§42.5 把 `wfe_*` 与 `walk_forward_status` / `walk_forward_windows` 归入同一 Robustness 块）。

**建议**：(b)——与 §42.5 的分块语义一致；同时把现有 6 个标量在 `aggregate` 中**原样保留**（additive，不改既有值）。

---

### C6 — P4 是否翻转 `engine.py` 的 `robustness.walk_forward_status` 🟡 需裁定

**现状**：`engine.py:382–386`

```python
robustness = phase2_placeholder_blocks()
robustness["walk_forward_status"] = MetricStatus.NOT_PERFORMED.value
robustness["wfe"] = deferred_component_block("wfe")
robustness["_note"] = "Phase 2 预留；Phase 1 仅 WFE 聚合消费侧可用（见 wfe.AggregateWFE）"
```

**冲突点**：授权 §十九⑧ 要求 A/B 判据为「既有值不变，新增字段仅 additive」。把 `walk_forward_status` 由 `NOT_PERFORMED` 改为实际状态属**既有值变更**，会让 Phase 1.5 时代的 evaluate 输出不再逐位一致。

**可选路径**

| 选项 | 内容 | 代价 |
|---|---|---|
| **A** | **不动 `engine.py`**。P4 交付独立完备的 WFA 产物（`walk_forward_*.json` 的 §42.3/§42.5/§47 字段）+ `wfo_adapter` 只读桥接 + 消费 `wfe.aggregate_wfe` | `engine.py` 里 `walk_forward_status` 仍为占位；需在报告中显式声明"WFA 能力在 WFO 产物侧完备、引擎侧仍占位" |
| **B** | 接线 `engine.py`，把 `walk_forward_status` 与 `wfe` 置为实际状态 | 属既有值变更，必须显式列入 A/B 变更清单（§十九⑧ 需附说明） |

**建议**：**A**——因为 §一 禁止扩权、§十七 要求最小改动、§十九⑧ 是硬判据。§3.1 已证明 `wfo_adapter` 提供了足够的只读桥接。**最终由用户裁定。**

---

### C7 — §五 的 `train_start/train_end/test_start/test_end` 命名 🟢 低风险

**现状**：`windows.csv` / `windows[]` 用 `is_start` / `is_end` / `oos_start` / `oos_end` 表达同一语义（`is_*` = in-sample = train，`oos_*` = out-of-sample = test）。

**真正缺失**的是 6 个新语义字段：`is_train_period` / `is_validate_period` / `oos_period` / `evaluation_tier` / `oos_integrity_status` / `oos_evidence_eligible`。

**可复用参照**：`engine.py:460–463` 已在**评估引擎顶层**输出 `is_train_period` / `is_validate_period` / `oos_period`（由实测段首末 bar 回显，非声明值，见 `:369–376` 的 `_period()`）与 `oos_integrity_status`（默认 `NOT_ACCESSED_IN_RESEARCH_PHASE`，`:313`）。P4 应复用同一语义，而非另造。

**需确认**：是否①沿用既有命名并只新增上述 6 字段（并在产物中记录 `window_field_map` 说明 `is_* ≡ train_*`、`oos_* ≡ test_*`）；还是②额外增加 `train_start` 等 **4 个别名**。

**建议**：①（避免冗余与命名漂移；§十九⑧ 只要求 additive，不要求重命名）。

---

## §5 E2E 运行纪律（实施时必须遵守，先行登记）

P4 的真实数据 E2E 若直接调用 `walk_forward.py` 的 `main()`，会**写入受保护目录**。必须：

1. `--outdir` 指向仓库外临时目录（避免覆盖 `experiments/walk_forward_*.{json,csv}`）；
2. `--no-trial-ledger`（或在 `experiments/trial_ledger.tsv` 不存在的前提下也要避免创建它 —— `walk_forward.py:772` 默认路径就在 `experiments/`）；
3. 不改 `configs/wf_config.yaml` / `configs/split_config.yaml`（用 `--wf` / `--split` 指向只读副本，或直接用现行值）；
4. 事后复核 §2 的基线快照 sha256 必须仍然零漂移。

> 这一条**不是猜测**：`walk_forward.py:1312–1316` 会 `mkdir` 并在 `:1472/:1510/:1519` 写 3 个产物文件；`:1328–1402` 会追加 Trial Ledger。

---

## §6 附录：零副作用证据

1. **代码/配置/数据/历史产物零变更**：对基线快照内 32 + 3 + 18 + 6 个文件重新计算 sha256，全部与基线一致（`drift: NONE`）。
2. **本次预检全部为只读操作**：`Read` / `Grep` / `Glob`，以及两段只读 Python（读取 `configs/split_config.yaml`、调用 `generate_windows()` 与 `access.*` 纯函数、打印表格）。**未执行任何写盘**（`reports/phase2-p4-baseline.json` 与 `reports/phase2-p4-precheck-conflict-report.md` 为本次新增的报告文件，不属受保护资产）。
3. **未创建 `experiments/trial_ledger.tsv`**：`ls` 确认仍为 `No such file or directory`。
4. **未执行 DSR 接线**：`engine.py:414–416` 维持 `dsr_status=NOT_PERFORMED` / `dsr_reason=PHASE_2_SCOPE`。
5. **未触碰 sidecar**：`reports/evidence-eligibility/historical_oos_boundary_violations.json` sha256 与基线一致，6 条 violation 仍 `oos_evidence_eligible=false`。

---

## §7 停手声明

依据授权 §二.5 / §七 / §十五，本报告停在**冲突报告**这一步：

- **未修改任何生产文件**；
- **未新增任何 `ReasonCode`**（C2 待裁定）；
- **未新增任何产物字段**（C3 / C4 / C5 / C7 待裁定）；
- **未接入 WFA 到引擎**（C6 待裁定）。

**待用户裁定 C1 / C2 / C3 / C4 / C5 / C6 / C7 后方可进入实施（Task #51）。**

Phase 2 其余组件状态不变：P2 Risk / P3 OOS / P5 Monte Carlo / P6 Multiple Testing / P7 参数稳定性 / P8 Regime / P9 Stress / P10 Concentration·RiskOfRuin **全部 `NOT_PERFORMED`**，DSR 保持 `NOT_PERFORMED`（`dsr.py` 存在 `DSR_READY` 也不自动扩权）。
