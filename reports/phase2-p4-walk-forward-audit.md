# Phase 2 P4 —— Walk-Forward Analysis 实施与验收审计

- **阶段**：`PHASE_2` · 工作包 **P4 = Walk-Forward Analysis**
- **授权**：Phase 2 P4 授权 §一–§二十 + 用户对 C1–C7 的裁决
- **日期**：2026-09-23
- **判定**：**`P4_READY`**
- **停止**：本报告出具后**立即停止**，不进入 P5 / P6 / DSR / 其他 Phase 2 组件（§二十）

---

## 0. 结论摘要

P4 把「WFO 逐窗产物」提升为**正式评估能力**，交付一条可审计且可复现的链路：

```
RAW parquet → access 相位门 → VBT 组合模拟 → evaluation.metrics（唯一指标权威）
    → 逐窗 IS 寻优 / 锁参 / OOS 评估 → Window 契约（§五 + §42.3 + C3 两维度）
    → 聚合（§十五 / §42.5） → 严格 JSON + CSV
```

三条硬语义被显式实现，且都有**真实数据**证据：

| # | 语义 | 实现 | 真实证据 |
|---|---|---|---|
| 1 | `evaluation_tier` 用协议 §4 受控词汇，未声明 = `null + NOT_PERFORMED`（C1） | `validate_protocol_evaluation_tier()`（fail-closed） | 8/8 窗口与顶层均为 `null` / `NOT_PERFORMED` |
| 2 | 研究边界（维度 A）与 OOS 证据资格（维度 B）**两个独立谓词**，互不覆盖（C3） | `wfa.classify_window()` | 历史 6 窗同时覆盖 `(T,F)` / `(F,F)` / `(F,T)` 三种组合 |
| 3 | `OOS_BOUNDARY_VIOLATION` 是**治理**码而非指标失败码（C2） | `ReasonCode` 38 → 39，**不**入 `FAILED_REASON_CODES` | 历史 WF_04/05/06 真实触发；合法窗口不触发 |

**关键回归结论**：A/B 对照 `PASS`，既有数值**零差异**（`json_differences == []`），新增仅 additive；
27 份受保护历史资产哈希**全部未变**；`svgresults.tsv` 全程不存在。

---

## 1. §十九 九步验收逐项证据

### ① 全量测试 0 failed / 0 error / 0 skipped

| 项 | 值 |
|---|---|
| 总计 | **634 passed / 0 failed / 0 error / 0 skipped** |
| 基线（P1 收尾） | 555 passed |
| 增量 | +79（P4 新增 78 + 回归守卫 1） |

P4 新增测试分布：

| 文件 | 数量 | 覆盖 |
|---|---|---|
| `tests/unit/test_p4_wfa_contract.py` | 39 | C1 / C3 / C4 / §五 / §六 / §九 / §十五 / §42.5 |
| `tests/integration/test_p4_wfa_oos_boundary.py` | 20 | Q2 历史资格、C2 触发/反向、§四 OOS 门 |
| `tests/integration/test_p4_real_parquet_wfa.py` | 19 | 真实 parquet 端到端（真子进程） |
| `tests/regression/test_wfo_regression.py` | +1 | P4 变更清单强制校验 |

### ② P1 回归全部通过

- `tests/regression/` 全绿；`test_verify_isolation_still_all_pass`、`test_wfo_self_tests_still_pass` 通过。
- P1 的 `metric_authority`、`trial_ledger`、失败契约（`value=null + status + reason`）断言全部保持。
- `tests/unit/test_no_silent_nan_contract.py` 全绿（正式 JSON 零 NaN 字面量）。

### ③ OOS Gate 通过 `access.guard_range()`，无绕过

- 链路：`walk_forward.py:1032` 声明 `RESEARCH` → `utils.slice_range` → `access.guard_range`。
- 实测：`RESEARCH` 相切 OOS → `SegmentAccessDenied`；未声明相位 → `PhaseNotDeclared`（fail-closed）；
  `FROZEN_EVALUATION` → 放行（`FROZEN_EVALUATION_ALLOWS_LOCKED_SEGMENT`）。
- 静态检查：`walk_forward.py` 不含 `bypass_access` / `skip_guard` / `current_exemption` 等绕过写法。
- **⚠️ 已上报缺口（未擅自修）**：`access._range_of()` 用 `getattr(rng,"start")` 取值，传入 plain
  dict 时取不到属性 → `intersected=()` → 走 `NO_DECLARED_SEGMENT_INTERSECTION` → **静默放行**。
  生产路径只传 `utils.TimeRange`（`slice_range` 的签名即 `rng: TimeRange`），故**当前不受影响**；
  该行为已冻结为可观测事实（`test_known_gap_gate_fail_open_for_dict_ranges`）并在此报告，留待裁定。

### ④ 指标一律来自 `evaluation.metrics`

- `wfa.py` 内无 `import vectorbt`、无 `vbt.` 调用（静态断言）。
- 产物 `metric_authority.authority == "quantlab.evaluation.metrics"`，
  `vectorbt_role == "portfolio_simulation_and_reconciliation_only"`。
- 逐窗 6 个字段（`sharpe` / `total_return` / `max_drawdown` / `trades` / `win_rate` / `cagr`）
  全部由引擎投影产出，并带 `canonical_provenance`。

### ⑤ 单窗 WFE + 聚合 WFE + 状态 + 理由 + 分布/计数

真实数据（`configs/wf_config.yaml`，rolling，8 窗）：

| 项 | 值 |
|---|---|
| `wfe_definition` | `oos_sharpe / is_sharpe`（§47 WFE Method） |
| `wfe_status`（聚合级） | `VALID`，`scope=aggregate_observation_availability` |
| `wfe_status_counts` | `{VALID: 7, UNSTABLE_DENOMINATOR: 1}` |
| `wfe_valid_count` / `wfe_unstable_count` | 7 / 1 |
| `wfe_mean` / `wfe_median` | 3.3403141433861063 / −0.002829770784462012 |
| `wfe_min` / `wfe_max` | −3.56642648555449 / 23.42259586352087 |
| `wfe_distribution` | 7 项（**仅 VALID**） |

逐窗（`A`=研究边界，`B`=locked OOS 相交）：

| 窗口 | A | B | integrity | eligible | WFE | wfe_status | IS CAGR | OOS CAGR |
|---|---|---|---|---|---|---|---|---|
| WF_01 | T | F | OK | T | −3.5664 | VALID | 1.2156 | −0.8096 |
| WF_02 | T | F | OK | T | 1.7441 | VALID | 0.4114 | 0.7975 |
| WF_03 | T | F | OK | T | 3.8746 | VALID | −0.2492 | −0.5843 |
| WF_04 | T | F | OK | T | −1.8415 | VALID | −0.3367 | 0.8395 |
| WF_05 | T | F | OK | T | `null` | UNSTABLE_DENOMINATOR | −0.0220 | −0.0231 |
| WF_06 | T | F | OK | T | 23.4226 | VALID | 0.0401 | 18.3695 |
| WF_07 | T | F | OK | T | −0.0028 | VALID | 1.8196 | −0.0571 |
| WF_08 | T | F | OK | T | −0.2483 | VALID | 1.6953 | −0.3036 |

- §六「不得只给裸 WFE 数字」：每个窗口同时带 `wfe_status`；分母不足时 `wfe=null` + 受控理由。
- §十五「不得只给 `np.nanmean`」：聚合暴露 `total/valid/invalid/excluded/evaluated`、
  `excluded_window_ids`、`invalid_window_ids`、`exclusion_reasons`、三组状态计数。
- 独立重算：逐窗 `wfe == oos_sharpe / is_sharpe`（`rtol=atol=1e-12`）；
  `wfe_mean/median/min/max` 与分布逐项一致。

### ⑥ 真实 parquet 端到端

- `sys.executable scripts/walk_forward.py --method rolling --no-trial-ledger --outdir <仓库外>`，
  **真子进程**、退出码 0；三件套落盘：JSON / `_windows.csv`（31 列）/ `_is_trials.csv`（10 列）。
- `experiment_id = UNREGISTERED-MA_CROSSOVER_WFO-rolling-CONFIG-20260922-V01`（§九 第 1 问）。
- `is_train_boundary`：`strict` 策略，`windows_generated=8 / kept=8 / dropped=0`，`violations=[]`。
- `leakage_audit.OOS_leakage_detected = False`。
- 严格 JSON：无 `NaN` / `Infinity` 字面量；CSV 与 JSON 逐窗交叉一致。
- 两次独立运行结果一致（可复现）；确定性由 `--no-trial-ledger` + 固定网格保证。

### ⑦ 历史资产保护

| 对象 | 结果 |
|---|---|
| `configs/*`（3 份 YAML） | **UNCHANGED**（哈希同 P4 开工快照） |
| `data/*`（18 份含 RAW / manifest） | **UNCHANGED** |
| `experiments/*`（6 份历史 WFO 产物） | **UNCHANGED**（一字未改） |
| `results.tsv` | **UNCHANGED** |
| `svgresults.tsv` | **仍不存在**（P4 未创建） |
| Q2 sidecar（`historical_oos_boundary_violations.json`） | **UNCHANGED** |
| 受保护项合计校核 | **27/27 一致，DEVIATIONS: NONE** |

未重跑历史生产 WFO、未改写 `svgresults.tsv`（C2 第 11 条、C3 第 4/5 条）。

### ⑧ A/B 回归：既有值不变 + 新增仅 additive

判定 **`PASS`**（`reports/evaluation/regression/ab_regression_result.json`）。

| 产物 | 差异 | 超容差单元格 | 最大绝对偏差 | 最大相对偏差 | 精确相等违反 |
|---|---|---|---|---|---|
| `walk_forward_rolling.json` | **0** | — | 2.736e-13 | 9.036e-14 | 0 |
| `walk_forward_rolling_windows.csv` | — | 0 | 2.771e-13 | 1.041e-13 | 0 |
| `walk_forward_rolling_is_trials.csv` | — | 0 | 7.949e-14 | 1.579e-13 | 0 |
| `walk_forward_expanding.json` | **0** | — | 1.501e-13 | 5.038e-14 | 0 |
| `walk_forward_expanding_windows.csv` | — | 0 | 1.510e-13 | 5.038e-14 | 0 |
| `walk_forward_expanding_is_trials.csv` | — | 0 | 1.039e-13 | 5.196e-13 | 0 |

- 全部偏差在项目对账契约 `rtol=atol=1e-12` 内；逐笔字段（`trades`/`win_rate`/`status`/`wfe_status`）
  **零偏差**；`columns_removed_in_patched == []`；`columns_added_undeclared_in_patched == []`。
- additive 列（双侧剔除）：`cagr`、`is_cagr`、`oos_cagr`、`window_boundary_valid`、
  `locked_oos_intersection`、`oos_integrity_status`、`oos_evidence_eligible`。
- additive JSON 键（每窗 2 + 顶层 7）：`is_metrics.cagr`、`oos_metrics.cagr`、
  `wfa_contract`、`wfe`、`experiment_id`、`evaluation_tier`、`evaluation_tier_status`、
  `evaluation_tier_vocabulary`、`evaluation_tier_note`。

### ⑨ 本审计报告

即本文件。

---

## 2. C1–C7 裁决落实情况

| # | 裁决 | 落实 | 证据 |
|---|---|---|---|
| **C1** | `null + NOT_PERFORMED`；不得把 `CORE/ROBUSTNESS/STATISTICAL/FULL` 映射为协议 tier | `contracts.py` 拆分 `INTERNAL_METRIC_TIER`（内部概念，值仍 `CORE`）与 `PROTOCOL_EVALUATION_TIERS`；`EvaluationContext.evaluation_tier` 默认 `None`；`validate_protocol_evaluation_tier()` fail-closed | 8/8 窗口 + 顶层 `null`；`"evaluation_tier": "CORE"` 不出现在产物；非法取值抛 `ProtocolTierError` |
| **C2** | 登记新 ReasonCode，不复用近邻码 | `OOS_BOUNDARY_VIOLATION`，总数 38 → 39，**不**入 `FAILED_REASON_CODES` | 真实触发（WF_04/05/06）+ 反向不触发；覆盖门测试同步更新 |
| **C3** | 两谓词并列，互不覆盖，四种组合可表达 | `classify_window()` 独立计算 A/B；**刻意移除**「A 借用 B 的码」的写法 | 历史数据覆盖 `(T,F)`/`(F,F)`/`(F,T)`；`WF_02/WF_03` A=F 但 B=F 且 `eligible=True`（Q2 不被推翻） |
| **C4** | 逐窗 train CAGR（JSON + CSV，走 `metrics.cagr`） | `WFO_FIELD_MAP` + `run_backtest` + `is_metrics` + `windows.csv(is_cagr,oos_cagr)` + `is_trials.csv(cagr)` | 8/8 窗口 CAGR 非空且 != `total_return` |
| **C5** | 新增顶层 `wfe` 块承载全部 `aggregate_wfe` 字段 | payload `wfe` = 聚合块的 WFE 部分（同一批 records + 同一阈值，避免两份漂移） | 18 个键，含 §42.5 全部字段 |
| **C6** | 不动 `engine.py` 的既有值 | `engine.py` 只改 tier 块（语义必需，C1），未触碰 `robustness.walk_forward_status` 占位 | A/B 零差异 |
| **C7** | 沿用既有 `is_*`/`oos_*` 命名，仅加 §五 新字段 | `WINDOW_FIELD_MAP` 显式登记「协议名 ↔ 既有名 / equivalent」 | `train_start == is.start` 等 4 条等价断言 |

### C3 的关键发现（必须同时展示两个结果）

对**历史**窗口用 P4 谓词重判：

| 窗口 | 维度 A（研究边界） | 维度 B（locked OOS） | 处理 |
|---|---|---|---|
| WF_01 | valid | false | 正常候选 |
| **WF_02 / WF_03** | **invalid**（旧配置下越出 IS_Train） | **false** | **A 与 B 结论不同 → 两者并列展示**；`eligible=True`，**不覆盖** Q2「合规历史证据」裁定 |
| WF_04/05/06 | invalid | **true** | `VIOLATION` + `OOS_BOUNDARY_VIOLATION` + `eligible=False`（§十三） |

- 维度 B 的违规集合与 Q2 sidecar **逐窗一致**（独立复现，不读 sidecar 结论）。
- **`window_boundary_reason` 的最终裁定（C1）**：用户裁定**暂不新增 ReasonCode**。
  `window_boundary_valid` 负责布尔判定；`window_boundary_reason` **可以为 `None`**；
  具体原因保留在 `window_boundary_detail`（诊断文本，非受控 reason）。
  理由：P4 已能明确区分「是否落在合法范围」「是否与 locked OOS 相交」「OOS evidence 是否 eligible」，
  再为单独的窗口边界失败扩张 `ReasonCode` 枚举属于无意义扩大协议面。
  契约层以 `window_boundary_reason_policy = "NOT_REGISTERED_BY_RULING"` 表达，
  **不再以 `known_gap` 形式登记**（它不是缺口，是有意的最小协议面）。
- **`oos_integrity_status` 词汇的最终裁定（C2）**：用户**批准**该三值枚举
  `OK` / `VIOLATION` / `NOT_ASSESSED`，并要求写入正式协议文档。已落地：
  - 协议新增 **§42.3.1** `oos_integrity_status` — controlled enumeration
    （`knowledge/strategy-evaluation.md#42.3.1`），含 5 条规则与唯一实现处指向；
  - 契约层批准状态由 `UNRATIFIED_PROTOCOL_LACKS_ENUM` 改为
    `RatificationStatus.RATIFIED`（与项目既有批准轴同词表），并新增
    `OOS_INTEGRITY_PROTOCOL_REF` 指向该协议小节；
  - 旧标记已在生产代码中**清除**（静态测试守住）。
  §42.3 的既有字段清单与全文其余部分**一字未改**，`strategy-evaluation.md:1305` 行号不变。

---

## 3. §十七 变更清单（逐文件）

完整机器可读清单：`reports/phase2-p4-changed-files.json`（含 `sha256_before`/`sha256_after`/理由）。
版本链条：`phase1_baseline[rel]` → `phase15_changed_files[rel].sha256_after` →
`phase2-p4-baseline.production_code[rel]` → `phase2-p4-changed-files[rel].sha256_after`。

### 生产代码（6 改 + 1 增）

| 文件 | 性质 | 改动 |
|---|---|---|
| `scripts/quantlab/evaluation/wfa.py` | **新增** | WFA 契约层 `WFA-1.0.0`：§五 Window 字段与映射、C3 两维度分类、C1 tier 块、§六 单窗 WFE 分类、§十五 聚合、§九 15 问自描述 |
| `scripts/walk_forward.py` | 改 | 8 处：`locked_research_ranges()`；逐窗 `window_contract`；`wfa_contract`/`wfe`/`experiment_id` 顶层键 + tier 块；`cagr`（引擎产出）；`is_metrics` 投影；CSV 6 新列；`experiment_id` 无条件解析；顶层 `wfe` 复用聚合结果 |
| `scripts/quantlab/evaluation/contracts.py` | 改 | C1：`EVALUATION_TIER` → `INTERNAL_METRIC_TIER`；新增协议 tier 常量 + `ProtocolTierError` + 校验器 |
| `scripts/quantlab/evaluation/status.py` | 改 | C2：新增 `OOS_BOUNDARY_VIOLATION`（38 → 39），显式不计入 `FAILED_REASON_CODES` |
| `scripts/quantlab/evaluation/engine.py` | 改 | C1：tier 块改用 `ctx.evaluation_tier`，未声明 → `NOT_PERFORMED`；追加词汇/内部层级字段 |
| `scripts/quantlab/evaluation/projection.py` | 改 | C4：`WFO_FIELD_MAP` 追加 `cagr` |
| `scripts/quantlab/evaluation/__init__.py` | 改 | 导出面随 C1 与 `wfa` 更新（仅导出，无行为） |

### 测试（3 增 + 6 改）

| 文件 | 性质 | 改动 |
|---|---|---|
| `tests/unit/test_p4_wfa_contract.py` | 新增 | 39 项契约单测 |
| `tests/integration/test_p4_wfa_oos_boundary.py` | 新增 | 20 项历史资格 / C2 / OOS 门 |
| `tests/integration/test_p4_real_parquet_wfa.py` | 新增 | 19 项真实 parquet E2E |
| `tests/unit/test_contracts_and_schema.py` | 改 | C1 期望更新（内部名 != 协议名、默认不得填 CORE） |
| `tests/unit/test_metrics_negative.py` | 改 | 夹具 `evaluation_tier` `"CORE"` → `None` |
| `tests/unit/test_reason_code_coverage.py` | 改 | 38 → 39；不可达白名单 5 → 4 |
| `tests/acceptance/test_acceptance_criteria.py` | 改 | `codefiles` 追加 `wfa.py` |
| `tests/integration/test_vbt_reconciliation.py` | 改 | 导出面追加 `wfa` |
| `tests/regression/test_wfo_regression.py` | 改 | 5 键 → 6 键；冻结守卫支持**每期独立**变更清单 + 链条校验；A/B 新增键守卫改并集 |

### 协议文档（1 改，仅 C2 裁定授权）

| 文件 | 性质 | 改动 |
|---|---|---|
| `knowledge/strategy-evaluation.md` | 改 | **纯追加** §42.3.1：`oos_integrity_status` 受控枚举（`OK`/`VIOLATION`/`NOT_ASSESSED` + 5 条规则 + 唯一实现处指向 `quantlab.evaluation.wfa`）。§42.3 既有字段清单与全文其余部分**一字未改**，`:1305` 行号保持不变 |

### 回归工具与报告

| 文件 | 性质 | 改动 |
|---|---|---|
| `reports/evaluation/regression/make_pristine.py` | 改 | 登记 P4 additive 载荷键与逐窗路径（`is_metrics.cagr`、`oos_metrics.cagr`） |
| `reports/evaluation/regression/compare_ab.py` | 改 | 新增 `ADDITIVE_COLUMNS_EXCLUDED`（7 列，双侧剔除 + 结果记录） |
| `reports/evaluation/regression/ab_regression_result.json` + `pristine/` + `patched/` | **重跑刷新** | 收尾裁定改了生产代码后整体重跑，使 A/B 证据反映**最终**代码；结论仍 `PASS` |
| `reports/phase2-p4-baseline.json` | 新增 | P4 开工前只读快照（预检产出） |
| `reports/phase2-p4-precheck-conflict-report.md` | 新增 | 只读预检 + C1–C7 冲突登记（预检产出） |
| `reports/phase2-p4-changed-files.json` | 新增 | 本期变更清单（自描述，含 C1–C3 裁定落地记录与 `sha256_history`） |
| `reports/phase2-p4-walk-forward-audit.md` | 新增 | 本报告 |

**未改动**：`configs/*`、`data/*`、`experiments/*`、`results.tsv`、`search_space.yaml`、
Q2 sidecar、`svgresults.tsv`（不存在）。

---

## 4. 裁定状态（三项收尾裁定已落地）

| # | 事项 | 裁定 | 落地 |
|---|---|---|---|
| **C1** | `window_boundary_reason` 是否新增专用 ReasonCode | **暂不新增** | 保持 `window_boundary_valid` 布尔 + `window_boundary_reason` 可为 `None` + 原因留在 `window_boundary_detail`；契约以 `window_boundary_reason_policy = "NOT_REGISTERED_BY_RULING"` 表达，**不再登记为 `known_gap`**；ReasonCode 总数保持 **39**（不扩张） |
| **C2** | `oos_integrity_status` 枚举是否批准 | **批准 `OK` / `VIOLATION` / `NOT_ASSESSED`** | 协议新增 **§42.3.1** 定义（唯一依据）；契约批准状态 → `RATIFIED`；旧 `UNRATIFIED_PROTOCOL_LACKS_ENUM` 标记**已清除**；新增 `OOS_INTEGRITY_PROTOCOL_REF` 指向 §42.3.1 |
| **C3** | 两套谓词是否统一 | **继续并列暴露，不统一** | `window_boundary_valid` / `locked_oos_intersection` / `oos_evidence_eligible` 三者独立；`WF_02/WF_03` 的 `window_boundary_valid == false` **不**导致 `oos_evidence_eligible == false`；无 A→B 或 B→A 的覆盖路径 |

### 仍开放（**非** P4 阻断项，**未**授权动手）

1. **OOS 门对 dict 区间 fail-open**（预检衍生，**非 P4 引入**）：`access._range_of()` 仅支持带
   `start`/`end` 属性的对象；dict 输入静默放行。生产路径只传 `TimeRange` 故不受影响，
   但任何以 dict 调 gate 的新代码会失去保护。已冻结为可见测试事实，**未擅自修改内核**。
2. `experiments/trial_ledger.tsv` 仍不存在 → `statistical.dsr_status = NOT_PERFORMED`（§一：P4 不得顺手接线）。
3. `search_space.yaml` 仍无脚本消费（与 P1 结论一致，未扩大范围）。

---

## 5. 明确**未**做的事（§一 / §二十）

- 未实现：P2 Risk / P3 OOS 单次评估 / P5 Monte Carlo / P6 Multiple Testing /
  P7 参数稳定性 / P8 Regime / P9 Stress / P10 Concentration·RiskOfRuin（全部保持 `NOT_PERFORMED`）。
- 未接线 DSR；未创建 `trial_ledger.tsv`；未修改 `svgresults.tsv`。
- 未重跑历史生产 WFO；未改写任何历史产物 / sidecar；未访问或重写历史 OOS 数据。
- 未调参、未扩参数网格、未改 `configs/*`；未新增研究实验。
- 未做任何「提高 WFE 好看程度」的处理：`UNSTABLE_DENOMINATOR` 窗口仍为 `null` 且**不入分布**。

---

## 6. 判定

> ### **`P4_READY`**（三项收尾裁定已落地，阶段关闭）

满足条件：
1. 全部测试 0 failed / 0 error / 0 skipped；
2. C1–C7 全部按裁决落地，并有正向 + 反向测试；收尾三项裁定同样有落地测试；
3. A/B 回归 `PASS`（裁决后已用最终代码重跑刷新证据），既有数值零差异、新增仅 additive；
4. 受保护历史资产哈希未变，`svgresults.tsv` 未创建；
5. 真实 parquet 端到端跑通，§九 15 问可答，WFE 可独立重算；
6. §十八 失败路径显式（`value=null + status + reason`，无 NaN 字面量）。

**本阶段到此停止。** 其余组件、DSR 接线与上述 3 项开放事项**均未授权动手**。
