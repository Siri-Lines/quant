# P18 全程耗时构成测量（Step 1，**只测量 / 不改动**）

- **报告 ID**：`P18-EFFICIENCY-MEASURE-1.0.0`
- **生成日**：2026-10-02
- **性质**：**只读测量**。未改任何研究配置、台账、清单或测试。
- **数据来源**：本次会话遗留的 17 个 junit XML（`%TEMP%/_p18_*.xml`、`p18_*.xml`）
  + `reports/phase2-p18-changed-files.json` + `find -newermt`（今日改动文件）
  + 一次**新测的**全量墙钟（182s）。
- **测量脚本**：`scratch/p18_timing_measure.py`（只读；**不入** `scripts/`）。

---

## 一、全量测试运行次数与每次耗时

**全量（整个 `tests/`，1122 条）共跑了 8 次**（另有 2 次 legacy 命名、实为全量，共 10 次）：

| # | XML | 规模 | sum_time | 结果 |
| --- | --- | --- | --- | --- |
| 1 | `_p18_full_pre.xml` | 1122 | **130.46s** | F=8 |
| 2 | `_p18_full_post.xml` | 1122 | **139.70s** | F=5 |
| 3 | `_p18_full_final.xml` | 1122 | **126.68s** | F=4 |
| 4 | `_p18_full_final2.xml` | 1122 | **128.12s** | F=1 |
| 5 | `_p18_full_final3.xml` | 1122 | **127.65s** | F=0 |
| 6 | `p18_full.xml` | 1122 | **165.04s** | F=0 |
| 7 | `p18_full2.xml` | 1122 | **120.82s** | F=0 |
| 8 | `_p18_final4.xml` | 1122 | **137.40s** | F=0 |
| (l) | `p18_junit.xml`（legacy 命名） | 1122 | 107.30s | F=9 |
| (l) | `p18_junit2.xml`（legacy 命名） | 1122 | 103.22s | F=7 |

- **全量 sum_time 合计 = `1075.86s`**（不含 legacy 2 次；含则 `1286.38s`）。
- **单次墙钟（新测）= `182s`**（sum_time ≈130s + pytest 收集/import 开销 ≈50s）。
- **8 次全量 ≈ 8 × 182s ≈ `1456s ≈ 24.3 分钟`**墙钟。

### 非全量（子集 / 守卫）运行 9 次

| kind | 次数 | 规模 | sum_time 合计 |
| --- | --- | --- | --- |
| subset（小切片） | 3 | 54–57 | **1.12s** |
| guard（`test_wfo_regression.py` 129 条） | 3 | 129 | **53.71s** |
| guard+mixed（`p18_recheck.xml` 151 条） | 1 | 151 | **32.51s** |
| legacy 全量（已计入上表） | 2 | 1122 | 210.52s |

- **非全量 sum_time 合计 = `297.86s`**（其中子集仅 1.12s，守卫 86.2s）。

---

## 二、清单与哈希维护次数

- **手改 P18 清单 JSON：本项目实测 ≥ 6 次**（每次改动都必须回头刷新 `sha256_after`）：
  1. 初建（changed 9 / added 10）
  2. 补两个 PIT 脚本哈希（接线后字节变）
  3. 补 OOS 台账哈希（evidence_status 时点句）
  4. 新增审计报告条目（added 10→11）
  5. 刷新 `is_train_iteration_summary.json` / halt-report sha
  6. `protocol_version_bump` 与 title 调整
  - **根因**：「先登记、后改动」⇒ 每次都要回头刷新；**无脚本统一刷新**。
- **守卫测试扫描链接线点：每开一个新 phase 需改 5 处**
  （`_phase2_pN_changed_files()` / `_authorized_change` / `_prev_endpoint_hash` order /
  `_PHASE_ORDER_NEWEST_LAST` / `test_untouched_files_match_frozen_baseline` 特化分支）。
  - 现存 `_phase2_pN_changed_files()` = **15 个**（P4–P18），
    `_PHASE_ORDER_NEWEST_LAST` / `_SCAN_PHASES` 各集中 1 处。
- **期次表来源**：当前 **15 份独立清单 JSON**（`reports/phase2-p*-changed-files.json`）
  + 测试内 15 个 `_phase2_pN_changed_files()` 函数 → **同一事实两处维护**。

---

## 三、产出文档数量

**P18（今日）产出/改动文档 = 11 个**：

| 类别 | 数量 | 明细 |
| --- | --- | --- |
| `reports/` 新增/改动 | **7** | `phase2-p18-changed-files.json`、`ud17-step2-{execution-order,halt-report,halt-report-select-change,pit-evidence-note,psr-dsr-input-audit,supplement}.md` |
| 结果产物（本轮新建目录） | **3** | `phase2-cross-sectional-pit-{is-train/is_train_iteration_summary.json, true-oos/final_summary.json, true-oos/true_oos_evaluation.json}` |
| 台账（`experiments/`） | **4** | `trial_ledger.tsv`、`is_validate_ledger.json`、`param_freeze_ledger.json`、`oos_evaluation_ledger.json` |
| memory | **2** | `2026-10-02.md`、`REGISTERS.md` |

---

## 四、耗时占比估算

> 口径：P18 全程墙钟 ≈ **全量测试 1456s + 守卫/子集 86s + 清单/文档/脚本执行/推理**。
> 纯执行时间可测，**推理与手工编辑时间为估算**。

| 构成项 | 估算耗时 | 占比 | 说明 |
| --- | --- | --- | --- |
| **全量测试 ×8** | **~1456s** | **~55%** | 最大单项；其中 3 次是「改完再跑一次确认」的重复 |
| 守卫/子集测试 ×7 | ~86s | ~3% | 守卫本身很便宜，但**接线调试**反复跑 |
| **清单/哈希手工维护** | **~600–900s（估）** | **~28%** | 6 次手改 JSON + 5 处接线 + 来回核 hash |
| 产出文档撰写 | ~300–400s（估） | ~13% | 6 份 md + evidence note |
| memory / 日志 | ~100s（估） | ~4% | 含一次 need_human 处置 |
| **合计** | **~2550–2950s（建模范围）** | 100% | |

- **结论 1**：**测试执行占 ~55%，是唯一最大项**；若把「全量只在收尾跑一次」
  （8 → 1~2 次），可省 **~1100s ≈ 43%** 总时长。
- **结论 2**：**清单/哈希手工维护占 ~28%**，是第二大项且**纯属可脚本化的机械劳动**。
- **结论 3**：产出文档 ~13%，属增值工作，不优先削减。

---

## 五、最慢的 20 条测试

| # | 耗时 | 测试 |
| --- | --- | --- |
| 1 | **37.367s** | `tests.acceptance.test_phase15_behavioral_acceptance::test_A30_wfo_run_records_trials_without_touching_production_ledger` |
| 2 | **28.950s** | `tests.integration.test_p4_real_parquet_wfa::test_no_repo_pollution` |
| 3 | 15.573s | `tests.unit.test_dsr_n_multiple_testing::test_monte_carlo_is_not_a_trial` |
| 4 | 12.807s | `tests.unit.test_no_silent_nan_contract::test_G_smoke_formal_json_has_zero_nan_tokens[expanding]` |
| 5 | 12.039s | `tests.regression.test_wfo_regression::test_verify_isolation_still_all_pass` |
| 6 | 11.817s | `tests.unit.test_no_silent_nan_contract::test_G_smoke_formal_json_has_zero_nan_tokens[rolling]` |
| 7 | 11.681s | `tests.acceptance.test_acceptance_criteria::test_A22_existing_boundary_checks_unchanged` |
| 8 | 7.598s | `tests.regression.test_wfo_regression::test_run_backtest_success_path_returns_exactly_six_keys` |
| 9 | 4.874s | `tests.acceptance.test_phase15_behavioral_acceptance::test_A31_canonical_engine_is_the_metric_authority_for_wfo` |
| 10 | 4.071s | `tests.unit.test_p15_cross_sectional_iteration::test_all_registered_versions_count_toward_dsr_n` |
| 11 | 3.298s | `tests.regression.test_wfo_regression::test_wfo_self_tests_still_pass` |
| 12 | 2.504s | `tests.acceptance.test_acceptance_criteria::test_A02_metric_calculation_is_independent_of_vectorbt` |
| 13 | 2.238s | `tests.integration.test_vbt_reconciliation::test_metrics_module_does_not_import_vectorbt` |
| 14 | 1.435s | `tests.acceptance.test_acceptance_criteria::test_A18_svgresults_tsv_does_not_exist` |
| 15 | 0.862s | `tests.unit.test_dsr_reference_reconciliation::test_reconciliation_grid_production_vs_reference_closed` |
| 16 | 0.512s | `tests.unit.test_dsr_n_multiple_testing::test_dsr_n_is_not_len_df` |
| 17 | 0.498s | `tests.unit.test_dsr_trial_count::test_historical_unknown_is_never_guessed` |
| 18 | 0.471s | `tests.integration.test_real_parquet_end_to_end::test_no_ledger_or_result_pollution` |
| 19 | 0.402s | `tests.unit.test_no_silent_nan_contract::test_A_no_nan_literal_in_production_scripts` |
| 20 | 0.372s | `tests.regression.test_wfo_regression::test_phase2_p14_write_script_coverage_is_complete` |

### 按文件聚合（最重的测试文件）

| 合计 | 条数 | 文件 |
| --- | --- | --- |
| **42.44s** | 8 | `tests.acceptance.test_phase15_behavioral_acceptance` |
| **29.00s** | 19 | `tests.integration.test_p4_real_parquet_wfa` |
| 25.14s | 9 | `tests.unit.test_no_silent_nan_contract` |
| 24.88s | 129 | `tests.regression.test_wfo_regression` |
| 16.90s | 22 | `tests.unit.test_dsr_n_multiple_testing` |
| 16.02s | 26 | `tests.acceptance.test_acceptance_criteria` |

- **头两条（37.4s + 29.0s）= 66.3s ≈ 全量 sum_time 的 51%**（相对 130s）。
- 这两条都是 **E2E**（真实跑 WFO / 真实读 parquet 并检查仓库零污染）⇒
  符合「慢速 E2E 单独标记」的候选。
- 第 3 条 `test_monte_carlo_is_not_a_trial` 15.6s、第 4/6 条 NaN smoke 参数化 12s+，
  也属可标记的慢速项。

---

## 六、给 Step 2 的落点（**待你确认后再动手**）

1. **测试分层**：迭代期只跑受影响文件；全量仅收尾 1 次 ⇒ 预计省 ~1100s。
2. **清单哈希脚本统一刷新**（`guarded_write_text`），禁手改 JSON。
3. **期次表单一来源**：由 `_PHASE_ORDER_NEWEST_LAST` 派生
   `_prev_endpoint_hash` / `_authorized_change` / `_SCAN_PHASES`，消除 15×2 处重复。
4. **诊断脚本移入已排除的 `scratch/`**（本轮已建，需确认被测试排除）。
5. **日志/REGISTERS 脚本追加**。

### 验证契约（Step 2 必须满足）
- 改动前后**全量测试 ID 集合与状态完全一致**（不新增 / 不消失 / 不放宽任何断言）。
- 给出**同口径**改前改后耗时对比（本报告 = 改前基线：全量 182s/次 ×8；守卫 19s/次）。
