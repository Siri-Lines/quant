# Phase 2 P10 —— DSR / Multiple Testing 接线交付说明

**日期**：2026-09-25
**授权**：用户任务书《DSR / Multiple Testing 接线》
**范围**：落地 D2/D3 已裁定的 Trial 定义、`dsr_n` 去重计数、把已发生的 MA 交叉评估登记为第一条真实 trial、接通 DSR 计算、系统写入台账、补边界测试。
**协议版本**：`1.0.5` → `1.0.5`（`NO_CHANGE` —— 本轮全部是**既有裁定的实现**，无新裁定）

---

## 一、DSR 现在怎么算的

### 1.1 N 的口径（这是本轮真正接线的地方）

```
dsr_n = COUNT( unique trial_id  WHERE  counts_toward_dsr_n == true )
```

- **计数单位是唯一 `trial_id`**，不是 dataframe 行数、不是窗口数、不是执行次数、不是模拟次数。
- `counts_toward_dsr_n` **不是调用方传入的字段**：它由协议 §2.4 的 13 类操作矩阵**派生**。台账写入入口 `TrialLedger.record_trial()` 的签名里**没有** `counts_toward_dsr_n` / `selection_opportunity` 两个形参 —— 传了直接 `TypeError`。这就是「不要让『这次是否计入 N』成为调用方自报字段」的落点。
- §2.4 矩阵（`quantlab.trials.TRIAL_KIND_MATRIX`，逐字转写）：

| 计入 N（`true`） | 不计入 N（`false`） | 未知（`None`） |
|---|---|---|
| T-01 单次 IS 网格回测<br>T-02 WFO 逐窗参数搜索（展开为 T-01 集合）<br>T-07 手工单次回测 | T-03 窗口本身<br>T-04 Multiple Testing 假设检验<br>T-05 Bootstrap<br>**T-06 Monte Carlo**<br>T-08 Walk-Forward 汇总<br>T-09 指标计算<br>T-10 报告生成<br>T-11 OOS 终局评估<br>T-12 Data audit | **T-13 历史不可追溯记录** |

- **T-13 = `None`，不是 `False`**。`None` 表示 UNKNOWN，§3.4 禁止把「不知道」折叠成「不算」。台账里缺列的旧账本读回空串，同样按 UNKNOWN 处理 —— `counts_toward_dsr_n_unknown_rows` 会把这类行数如实回显，**不会**被当成 0 悄悄并入 N。

### 1.2 五个计数独立可算（§3.2 / §2.3）

`five_counts()` / `dsr_n_from_ledger()` 同时产出并回显：

| 计数 | 定义 | 本轮实际值 |
|---|---|---|
| `execution_count` | 执行次数（行级出现次数） | 1 |
| `trial_count` | `is_trial == true` 的唯一 trial_id 数（读矩阵，不读调用方字段） | 1 |
| `unique_parameter_count` | 唯一参数指纹数 | 1 |
| `selection_opportunity_count` | `is_selection_opportunity == true` 的唯一 trial_id 数 | 1 |
| **`dsr_n`** | `counts_toward_dsr_n == true` 的**唯一 trial_id** 数 | **1** |

「三条计数必须可独立计算」在测试里被钉住（`test_five_counts_are_independently_computable`）：构造 5 次执行 / 4 个唯一 trial / 2 个唯一参数 / 2 个选择机会 / `dsr_n=2` 的台账，并验证**重复 trial_id 的行不会抬高 N**。

### 1.3 DSR 本体（B LP2014）

```
DSR = Φ( (SR_obs − SR*) / σ(SR) )
SR* = E[max Z_N] · σ(SR)          ← 多重检验修正项
```

- 计量数学（`deflated_sharpe_ratio` / `expected_max_z` / `sharpe_standard_error`）**本轮未改动** —— 只改了 N 的**读数来源**（从行级 `executed_trials` 改为 `dsr_n_from_ledger` 去重）。
- DSR 输入序列 = **IS_Train 逐 bar 策略收益**（`pos_t = target_{t-1}`、含 fees+slippage），与权益曲线同一套口径；Sharpe / 偏度 / 峰度 / 样本量**同源**取自这条序列（`frequency="per_bar"`）。
- `dsr.py` 新增**归属校验** `_experiment_dsr_trial_ids`：一个 experiment 若自己没贡献过任何计入 N 的 trial，则 `TRIAL_COUNT_NOT_CREDIBLE` —— 防「没有选择机会却报 DSR」。
- DSR 产出 JSON 里带回 `definition` / `definition_version` / `forbidden_n_sources` / `how_to_read`，使 N 的**计算依据**与值一同暴露。

---

## 二、当前 N 是多少

**`dsr_n = 1`**

| 项 | 值 |
|---|---|
| 唯一 `trial_id` | `EXP-20260925-01-ma-first-pass::is-train::12-26` |
| `trial_kind` | `T-01`（单次 IS 网格回测，固定窗固定组合） |
| `counts_toward_dsr_n` | `True`（由 §2.4 矩阵派生） |
| `selection_opportunity` | `True` |
| 台账文件 | `experiments/trial_ledger.tsv`（38 列，`TRIAL-LEDGER-1.1.0`，append-only TSV） |

计算依据回显（`reports/phase2-dsr-01/dsr_evaluation.json`）：

```
dsr_n_source = trial_ledger(unique trial_id with counts_toward_dsr_n==true;
                            rows_true=1, unique_ids=1)
forbidden_n_sources = [len(df), number of windows, number of executions,
                       number of rows, number of simulations]
history_has_unknown_rows = false
historical_dsr_n = NOT_APPLICABLE
```

**N=1 的诚实含义（重要，必须写明）**：N=1 时 `E[max Z_1] = 0`，DSR 数学上**退化为未修正的 PSR** —— 即**本轮的 DSR 值尚未产生任何多重检验折扣**。这是 BLP2014 在 N=1 的正确行为，不是 bug；但它意味着**此刻的 DSR 数字不能当作「已修正多重检验」的证据**。真正的折扣要等到 N>1（后续策略逐个登记）才出现。这一点已写进产出 JSON 的 `intermediate.e_max_z = 0.0` 与 `known_approximations`。

---

## 三、这一次 MA 交叉的 DSR 值

**DSR = `0.16019372549222965`**（`status = COMPLETED`）

| 中间量 | 值 |
|---|---|
| `sr_per_bar`（观测 Sharpe，逐 bar） | `-0.009513543753470632` |
| `se_sharpe_per_bar` | `0.009574225237448686` |
| `e_max_z`（N=1 ⇒ 0） | `0.0` |
| `z_score` | `-0.9936619953601359` |
| `n_observations`（IS_Train bars） | `10920` |
| 偏度 / 峰度（原始） | `0.044970` / `21.812586` |

产出文件：`reports/phase2-dsr-01/dsr_evaluation.json`
生产台账：`experiments/trial_ledger.tsv`（1 行）

> 该次评估的 IS_Train 表现确实不好（Sharpe 为负、总收益 `-0.3844`、最大回撤 `-0.5060`）。**它仍被如实计入选机会** —— 用户任务书明确「不因 MA 交叉那次结果不好看就排除它不计入 N」。台账里的 `sharpe` / `total_return` / `max_drawdown` 是**如实记录的表现**，不是门槛。

补充归类说明：这次被计入 N 的是它在 **IS_Train 上的参数候选评估（T-01）**，**不是**它的 OOS 终局评估本身 —— 后者是 `T-11`，§2.4 明裁 `counts_toward_dsr_n = false`。

---

## 四、测试结果

| 套件 | 结果 |
|---|---|
| **全量**（`pytest tests/`） | **895 passed / 0 failed / 0 errors / 0 skipped** |
| 哈希守卫（`test_wfo_regression.py`） | **61 passed / 0 failed** |
| 新增 `test_dsr_n_multiple_testing.py` | 18 passed |
| 更新 `test_dsr_trial_count.py` | 11 passed |

**P9 基线 = 871**，本轮 **+24**。已做「无测试消失」的集合差校验：

- 11 个**预期新测试名**全部存在（翻转后的 3 条协议断言 + 3 条 `test_dsr_trial_count` 新/改名 + 2 条边界场景 + 3 条 P10 守卫测试）；
- 4 个**旧名全部消失**（改名而非静默删除）：`test_d14_ledger_cannot_compute_dsr_n_today`、`test_d3_historical_ledger_absent_on_disk`、`test_no_production_trial_ledger_was_created`、`test_executed_trials_count_all_attempts_not_only_success`。

**用户第 6 条要求的两个边界场景**（均已覆盖）：

1. **同一策略换参数重算算不算新 trial** —— `test_same_strategy_different_params_counts_as_new_trial`：同 `strategy_version` 下三组参数 = **3 个 trial**（D15 §12.7：参数搜索**不递增** `strategy_version`，而是产生新 trial）。反方向由 `test_duplicate_trial_id_rows_do_not_inflate_n` / `test_same_params_same_trial_id_is_not_a_new_selection_opportunity` 锚定：**同一 trial_id 的重复行不得抬高 N**。
2. **Monte Carlo 不得算作 trial** —— `test_monte_carlo_is_not_a_trial`：写入 **1000 次 T-06** 后 `dsr_n` **仍 = 1**；另有 `test_monte_carlo_kind_spec_says_false` 与 `test_bootstrap_and_stress_and_windows_are_not_trials`（把 §2.5 强制禁令钉死）。

其它覆盖：§2.4 矩阵完整性（13 类、只有 T-01/T-02/T-07 计入）、T-13 = UNKNOWN 不得折叠、未知 kind fail-closed、`record_trial` 拒绝自报 counts 标志、五计数分离、§3.3 禁止 N 来源、§20.1 append-only TSV、§20.2 八列、additive 兼容旧 30 列账本、缺账本时 `NOT_PERFORMED`。

---

## 五、新发现的缺陷 / 必须登记的事项

### 5.1 真实覆盖缺口（已在本轮闭合，值得单独登记）

`scripts/quantlab/trials.py` 与 `scripts/quantlab/evaluation/dsr.py` **此前既不在** Phase 1 基线，**也不在** P4–P9 任何一期清单的 `changed` 区块 —— 与已登记的 **UD-5 同类**（一个文件游离在哈希守卫之外）。

**但「首次纳入」≠「没有起点」**：两者其实都有 P4 开工前快照端点 ——
- `trials.py` = `5c04f97b…`（`reports/phase2-p4-baseline.json#production_code`）
- `dsr.py` = `b8dfc351…`（同上）

本轮把它们正式纳入守卫列表，`sha256_before` 填**真实端点**（不是留空），并补 `baseline_note` 说明来源。这是「覆盖缺口」的实际后果：这两个文件自 P4 起就在生产链路上跑，但即便被人改动也**无人校验**；纳入守卫后才第一次有可追溯端点。

> 方法论教训：先前判断「`_prev_endpoint_hash` 返回 None ⇒ 留空」时，漏扫了 `phase2-p4-baseline.json` 的 `production_code` 区块 ⇒ 得出了错误的「无起点」结论，被守卫当场抓住（`AssertionError: trials.py 的 P10 sha256_before 留空但上期端点存在`）。**「覆盖缺口」的判据必须是「所有端点来源全部 miss」，不是「某个来源 miss」。**

### 5.2 「断言必须随事实前进」的第四个实例

`tests/integration/test_p4_real_parquet_wfa.py::test_no_repo_pollution` 原文断言 `experiments/trial_ledger.tsv` **必须不存在** —— 那是在「尚无生产账本」时写下的。本轮按授权**创建**了生产账本后，该断言既不再符合事实、也不再是正确目标。

已改为：① `after` 必须存在（账本是授权产物，不应消失）；② `before == after`（逐字节一致 ⇒ 本运行既未创建也未修改它）。

**没有弱化**：断言从「不得存在」变为「不得变动」，对「运行写账本」这一实际风险**覆盖同样严格**（真写了会因前后哈希不同被抓住）。这与上游 `changed == []` 的只读纪律是同一条不变式，只是针对一个**允许存在**的文件表达。

### 5.3 需用户裁定（登记，未擅改）

- **`IsValidateLedger` / `ParamFreezeLedger` 之外的第三个「系统写入」入口已就位，但 `TrialLedger` 自身仍无 schema 版本迁移器**：本轮 `LEDGER_SCHEMA_VERSION` 1.0.0 → 1.1.0 走的是 **additive + 向后兼容**（旧 30 列账本可读，缺失列读回空串）。若未来出现**破坏性** schema 变更，将需要一个显式的 migration 步骤 —— 当前未实现，属已知边界。
- **N=1 无折扣**（见第二节）—— 这是**事实登记**，不是缺陷；但意味着当下 DSR 数字容易被误读为「已修正多重检验」。已在产出 JSON 的 `known_approximations` 显式记录。是否需要更强的呈现层警告（例如 N≤1 时给 `deflated: false` 标志），**留待用户裁定**。
- **`run_dsr_wiring.py` 中 `data_version` 为硬编码常量**（`c20c4abc…`）：与台账记录一致，但未从 manifest 动态读取。属脚本级简化，生产链路若需复现应改为动态取值。

---

## 六、本轮未做（按授权）

- 未重新讨论 D1–D15 任何定义；
- 未因 MA 交叉结果难看而排除它（已如实计入）；
- 未开新协议裁定（`change_class = NO_CHANGE`，协议 `1.0.5` 未动）；
- 未处理 UD-12 / P9-D1。

---

## 七、产出清单

| 文件 | 性质 |
|---|---|
| `scripts/quantlab/trials.py` | §2.4 矩阵 + 38 列 schema + 去重 `dsr_n` + 系统写入入口 |
| `scripts/quantlab/evaluation/dsr.py` | N 读数改走去重入口 + 归属校验 + 依据回显 |
| `scripts/run_dsr_wiring.py` | 可复现执行脚本（幂等登记 + DSR 计算） |
| `experiments/trial_ledger.tsv` | **首次创建的生产台账**（1 行真实 trial） |
| `reports/phase2-dsr-01/dsr_evaluation.json` | DSR 结果 + N 依据 |
| `tests/unit/test_dsr_n_multiple_testing.py` | 18 项新边界测试 |
| `tests/unit/test_dsr_trial_count.py` | N 口径更新（11 项） |
| `tests/unit/test_phase2_canonical_protocol.py` | 3 条反例断言翻转 |
| `tests/integration/test_p4_real_parquet_wfa.py` | 账本断言随事实前进 |
| `tests/regression/test_wfo_regression.py` | P10 守卫接续 |
| `reports/phase2-p10-changed-files.json` | P10 哈希守卫清单 |
