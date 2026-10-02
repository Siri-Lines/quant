# Phase 2 Entry Gate

| 字段 | 值 |
|---|---|
| 门禁时间 | 2026-09-23（GMT+8） |
| 上游 | Phase 1.5 Ruling（Q1–Q5，见 `reports/phase2-entry/policy-rulings.md`） |
| 检查项来源 | 任务书 §八（Infrastructure / Data / Experiment / Statistical prerequisites） |
| 取值域 | 仅允许 `READY` · `BLOCKED` · `PARTIAL` · `NOT_IMPLEMENTED` |
| **门禁判定** | **`PHASE2_BLOCKED`** |
| 硬阻断项数 | **1**（见 §5） |

> 本报告只做**门禁判定**。**未**开始 Monte Carlo、**未**开始 DSR、**未**开始参数稳定性、
> **未**运行任何新策略研究、**未**修改 OOS。

**判定速览**

| 组 | READY | PARTIAL | BLOCKED | NOT_IMPLEMENTED | 组结论 |
|---|---|---|---|---|---|
| Infrastructure | 8 | 0 | 0 | 0 | ✅ 全绿 |
| Data | 6 | 0 | 0 | 0 | ✅ 全绿 |
| Experiment | 2 | 3 | 0 | 0 | ⚠️ 机制可用，历史产物缺锚 |
| Statistical prerequisites | 1 | 0 | **1** | 2 | ❌ **有硬阻断** |

---

## 1. Infrastructure

| # | 检查项 | 判定 | 证据 |
|---|---|---|---|
| I-1 | OOS Gate = `CODE_ENFORCED` | **`READY`** | 门禁位于**唯一数据切片咽喉** `utils.slice_range()` → `access.guard_range()`；`RESEARCH` 相位下读 OOS 抛 `SegmentAccessDenied`；`walk_forward.py` 启动声明相位、退出码 7；`scripts/verify_isolation.py` 独立法证复核（既有 6 项 + 第 7 项越界报告） |
| I-2 | metrics authority = wired | **`READY`** | 权威 `metrics.py`（**禁止** import vectorbt，有测试守住）/ 对账基准 `vectorbt` / 投影 `projection.py` 三角色代码层分离；`run_backtest` 数值一律经 `adapters → projection → metrics`；payload 声明 `metric_authority` + 每窗 `canonical_provenance`。10 用例对账（含真实数据）**PASS**，最大偏差 `sharpe 7.64e-14` / `total_return 3.89e-16` / `max_drawdown 1.55e-15` |
| I-3 | trial ledger = available | **`READY`** | `quantlab/trials.py` 只追加账本（30 列 / 5 态）+ `historical_assessment()`；`walk_forward.py` 默认写入（`--trial-ledger` / `--experiment-id` / `--no-trial-ledger`），运行后读回计数。采用者：唯一 WFO 入口 + A/B（隔离账本）+ 验收 A30。**默认账本文件将于下一次真实生产 WFO 时创建**（本阶段刻意未跑生产以免覆写已发布产物） |
| I-4 | starting_capital = explicit | **`READY`** | `starting_capital` 为显式数据契约字段；**禁止**由 `equity[0]` 反推（首根权益已扣费，实测 9985.02 vs 10000，偏差 ~0.57%）。验收 A32 + `test_A03` 绿 |
| I-5 | annualization = explicit | **`READY`** | 年化权威 = **配置 timeframe**（`utils.annualization_factor` / `bars_per_day`），索引仅用于**暴露分歧**（`ANNUALIZATION_MISMATCH`）。VBT 侧年化因子实测与之一致（1h=8760 / 4h=2190 / 1D=365）。验收 A33 绿 |
| I-6 | NaN handling = explicit | **`READY`** | Q5 已落地：正式结果 JSON 走 `write_json_strict`（`allow_nan=False`，fail-closed）；聚合层弃用 `np.nan*` 改 `_finite_values()` 显式过滤 + 计数并写入 `warnings`；`validate_input` 移除 NaN 哨兵（NR-8 关闭）。契约测试 9 项 + 成功路径逐位兼容证据 `PASS` |
| I-7 | VBT = reconciliation only | **`READY`** | `metrics.py` 不 import vectorbt（`test_metrics_module_does_not_import_vectorbt` 绿）；对账契约 `rtol=atol=1e-12`，精确字段（笔数/胜率）逐位相等；`vectorbt_role = reconciliation_baseline_only（不是权威实现）` |
| I-8 | historical OOS violations = isolated | **`READY`** | Q2 已落地：`reports/evidence-eligibility/historical_oos_boundary_violations.json` 标记 6 个 `HISTORICAL_OOS_BOUNDARY_VIOLATION`，`oos_evidence_eligible = false`；原产物字节改动 **0**；独立重算 + 基线哈希双重校验（`tests/integration/test_historical_oos_eligibility.py`，6 项绿） |

**组结论：`READY`（8/8）**

---

## 2. Data

| # | 检查项 | 判定 | 证据 |
|---|---|---|---|
| D-1 | RAW integrity | **`READY`** | `data/manifests/manifest.json` 登记 8 个 parquet，**8/8 sha256 实测一致**；`missing_count = 0`；`total_rows = 252838`；`total_bytes = 10161867`。manifest 自身哈希 = Phase 1 冻结基线 |
| D-2 | `DATA_VERSION` | **`READY`** | `c20c4abc4836f705f6cc0a1fb9e9c4ca0cbaf687a4098218cbcf26bd289ee16b`（非空；`test_data_version_unchanged` 绿） |
| D-3 | timeframe | **`READY`** | 正式 WFO 口径 = **`1h`**（`configs/split_config.yaml: timeframe: "1h"`，`bars_per_day = 24.0`，年化因子 8760）。RAW 同时提供 15m / 1h / 4h / 1d（BTC 与 ETH），供 Phase 2 稳健性使用 |
| D-4 | train boundary | **`READY`** | `IS_Train = [2024-01-01T00:00:00+00:00, 2025-03-31T00:00:00+00:00)`（半开；显式 `>=start` / `<end`） |
| D-5 | validation boundary | **`READY`** | `IS_Validate = [2025-04-01T00:00:00+00:00, 2025-06-30T00:00:00+00:00)` |
| D-6 | OOS boundary | **`READY`** | `OOS = [2025-07-01T00:00:00+00:00, 2026-09-01T00:00:00+00:00)`；`read_allowed_research_phase = false`；`lock.policy = OOS_LOCKED_DURING_RESEARCH`。三段时间**互不重叠**且连续覆盖 |

**组结论：`READY`（6/6）**

> 边界声明本身一致且可信。注意：**历史产物 WF_04/05/06 越入 D-6 声明的 OOS 段** ——
> 该事实已在 I-8 被隔离（不得作为 OOS 证据），不构成边界声明缺陷。

---

## 3. Experiment

| # | 检查项 | 判定 | 证据 |
|---|---|---|---|
| E-1 | `experiment_id` | **`PARTIAL`** | **机制 READY**：`walk_forward.py` 解析来源并显式声明 —— CLI 传入 → `"cli"`；否则 `"derived_unregistered"` 且形如 `UNREGISTERED-<engine>-<method>-<cfg_ver>`（宁可标未登记，也不假装登记过）；账本每行携带。`results.tsv` 5 行均有 `experiment_id`。**限制**：已发布的 WFO 产物 JSON 中 `experiment_id = null`，且按冻结纪律**不得回填** |
| E-2 | `strategy_version` | **`PARTIAL`** | **机制 READY**：`_strategy_version() = f"{ENGINE_NAME}+sig-{sha256(sma+build_signals)[:12]}"`，写入账本每行。**限制**：历史产物 JSON 中 `strategy_version = null`，不得回填 |
| E-3 | `config_version` | **`READY`** | `configs/wf_config.yaml: config_version: "CONFIG-20260922-V01"`（同时存在于 `configs/split_config.yaml` 与三个 `segment_manifest.json`）；`configs/` 为首选源且 `is_usable_config_file()` 判据（存在 ∧ 是文件 ∧ size>0）已打通 |
| E-4 | `code_version` | **`READY`** | 内容寻址（项目**非** git 仓库）：`quantlab.versioning.code_version_hash()`，范围 `scripts/quantlab/**/*.py`，排除 `reports/ logs/ cache/ experiments/ data/ freqtrade/ vbt/ __pycache__/ results.tsv svgresults.tsv`。**当前值 = `532155fcebe01c3471ffe7e61d7b389c7f75949370780be30e0aba0ae3ccb5da`**（因 Q5 改了 `contracts.py` 而变化 —— 正是内容寻址应有的行为） |
| E-5 | trial count source | **`PARTIAL`** | **机制 READY**：唯一权威 = `experiments/trial_ledger.tsv`（只追加、30 列、5 态），`Trial Count = 已尝试总数`（`COMPLETED/REJECTED/FAILED/INVALID/ABORTED` 全部计入，另给 `selected` / `valid`）。**限制**：账本建立**之前**的历史实验计数**永久为 `UNKNOWN`/`PARTIAL`**（按裁定拒绝猜造），故 Phase 2 的 P5/P6 的 `N` **只能**对账本建立之后的实验计算 |

**组结论：`PARTIAL`** —— 机制全部可用；限制项**全部来自「历史产物缺字段且不得回填」**，
这是**冻结纪律的必然结果，不是缺陷**。

---

## 4. Statistical prerequisites

| # | 检查项 | 判定 | 证据 |
|---|---|---|---|
| S-1 | Monte Carlo infrastructure status | **`NOT_IMPLEMENTED`** | 按 Phase 1.5 授权，**未实现**任何 Monte Carlo。`quantlab/metrics.py` 中相关指标返回 `NOT_IMPLEMENTED_IN_PHASE_1` 三元组；`ReasonCode.PHASE_2_SCOPE` 在可达性白名单中且**未被任何代码产生**。属 Phase 2 的 **P2 交付物**，非门禁前置 |
| S-2 | DSR dependency status | **`BLOCKED`** | `statsmodels 0.15.0` **READY**；`deflated-sharpe 0.1.0` **可导入但实现不符预期** → `DEPENDENCY_BLOCKED`（证据见 §5）。按裁定**未**替换为未经批准的 DSR 实现。属 Phase 2 的 **P6 前置** |
| S-3 | parameter stability infrastructure status | **`NOT_IMPLEMENTED`** | 按授权**未实现**参数稳定性（`selected ±20%` / Sharpe degradation / performance surface）。属 Phase 2 的 **P3 交付物**，非门禁前置 |
| S-4 | WFO / WFE status | **`READY`** | WFO 基础设施已建成并通过验证：时间有序、无未来数据、IS/OOS 分离、逐窗报告（含失败窗）、WFE = OOS Sharpe / IS Sharpe（分母绝对值过小时置 `null` + `wfe_status=UNSTABLE_DENOMINATOR`）。`verify_isolation.py` 既有 6 项检查两种方法全 PASS；A/B 回归 PASS。**Phase 2 不得更改已验证的窗口参数** |

**组结论：`BLOCKED`（S-2）**

---

## 5. 门禁判定

### 5.1 判定

# `PHASE2_BLOCKED`

### 5.2 硬阻断项（**1 项**）

#### B-1 —— DSR 依赖 `deflated_sharpe` 实现不符合预期

| 项 | 内容 |
|---|---|
| 检查项 | S-2 DSR dependency status |
| 现象 | `deflated-sharpe==0.1.0`（PyPI，Mnemox AI）**包名存在、可导入**，但其 `deflated_sharpe_ratio()` **不是**文献定义的 DSR |
| 证据 1 | 返回值不在 `[0,1]`：传 `observed_sr=1.5, num_trials=1000, num_obs=2000` → 返回第一分量 **`43.868513`**（文献中 DSR 是概率/CDF 值，不是 z 统计量） |
| 证据 2 | **单位不自洽导致同一策略结论翻转**：docstring 声明 `observed_sr` 为**年化**，内部阈值量纲为**逐 bar**。同一策略（1h / N=1000 / T=2000 / 年化 SR=1.5）：年化传入 → **+43.87, p=0.0000**（「极度显著」）；逐 bar 传入 → **−2.40, p=0.9918**（「不显著」） |
| 证据 3 | 期望最大 Sharpe 未使用**试验间离散度** `Var(SR_n)`，改用 `sqrt(1/(T-1))` —— 对「按试验历史做多重检验惩罚」的用途会**系统性低估惩罚** |
| 影响面 | **Phase 2 P6（DSR）无法可靠实施**。P5（Multiple Testing）的链路 `Trial Count → Multiple Testing → DSR` 在 DSR 一节断开 |
| 已遵守的纪律 | **未**安装替代 DSR 库；**未**自行实现 DSR 公式；**未**开始任何策略研究 |
| 记录 | `reports/phase2-entry/dependency-check.json` |
| 需要的裁定 | 三选一：①批准**自研** DSR（按 Bailey & López de Prado 定义 + 对账测试）；②指定并批准**另一个**库；③把 P6 降级为 `NOT PERFORMED` |

### 5.3 不构成阻断、但**限定 Phase 2 可得结论**的约束（4 条）

> 这 4 条不是「基础设施待修复」，而是**冻结纪律与已生效裁定的必然结果**。
> 列在此处是为了让 Phase 2 的范围与结论边界**事先明确**，而不是事后解释。

| # | 约束 | 影响的 Phase 2 模块 | 处理方式 |
|---|---|---|---|
| C-1 | **历史 Trial Count = `UNKNOWN`**（账本建立之前的实验无法可靠恢复；按裁定禁止补造 `trial_id`） | P5 Multiple Testing、P6 DSR | `N` **只**对账本建立之后的实验计算；历史实验必须显式标注 `N=UNKNOWN`，不得估算、不得填 0 |
| C-2 | **WF_04/05/06 不可作为 OOS 证据**（`HISTORICAL_OOS_BOUNDARY_VIOLATION`） | P4 Walk-Forward（历史窗口）、任何引用历史 WFE 的结论 | 引用处必须标注资格受限；如需可信 OOS/WFE，须在相位门下**重跑**生成新产物 |
| C-3 | **`results.tsv` 存在 1 行既存诊断记录**（`EXP-20260922-06-smoke` / `vectorbt_vs_freqtrade` / `PIPELINE_OK`），早于 Q4 裁定 | 台账口径 | 按「不得改写历史」纪律**未删除未修改**；需裁定「保留并标注为非正式 trial」或「后续以 additive 方式标注 `trial_kind=ENGINE_DIAGNOSTIC`」 |
| C-4 | **台账表头 18 列 vs 协议 §12.1 的 9 列**为未批准的口径差异 | 全模块（任何写台账的产出） | 按 Q1 保留 18 列；未来 schema 必须 **additive + versioned + backward-compatible projection**，**不得**改写历史 |

### 5.4 明确**未**发生的事（防止误读 `BLOCKED`）

`PHASE2_BLOCKED` **不**意味着以下任何一项：

- ❌ 不意味着基础设施有问题 —— **Infrastructure 8/8 `READY`，Data 6/6 `READY`**；
- ❌ 不意味着没有可开工的部分 —— P1（Performance）/ P4（Walk-Forward）/ P7（Regime）/
  P8（Stress）/ P9（Concentration）/ P10（Risk of Ruin）**均不依赖**被阻断的 DSR 依赖；
- ❌ 不意味着 Phase 1/1.5 需要返工；
- ❌ 不意味着历史产物需要被改写。

它**只**意味着：**门禁清单中存在 1 个 `BLOCKED` 项（S-2），按门禁规则不得自动进入 Phase 2。**

---

## 6. 本阶段测试与回归证据

| 套件 | Phase 1.5 关闭时 | 本次（Q1–Q5 后） | 变化 |
|---|---|---|---|
| unit | 180 | **189** | +9（`test_no_silent_nan_contract.py`） |
| integration | 85 | **96** | +11（越界资格隔离 +6、门禁一致性 +5） |
| regression | 31 | **34** | +3（漂移校验补入 walk_forward.py / utils.py；+ 清单内文件哈希强制校验） |
| acceptance | 33 | **33** | — |
| **合计** | **329** | **352** | **+23** |

实测：**352 tests / 0 failures / 0 errors / 0 skipped**（权威计数取自 `--junitxml`）。

| 证据 | 路径 | 结果 |
|---|---|---|
| Q5 成功路径逐位兼容 | `reports/evaluation/regression/q5/q5_success_path_compat.json` | `PASS`（4 CSV 逐字节相同；JSON 306 叶子路径、值变化 0） |
| A/B 回归（重跑） | `reports/evaluation/regression/ab_regression_result.json` | `PASS`（1e-12；精确字段违规 0） |
| OOS 越界法证复核 | `scripts/verify_isolation.py` | 既有 6 项 PASS；第 7 项 `VIOLATION count=3`（历史产物，已隔离） |
| VBT 对账 | `reports/evaluation/phase15_vbt_reconciliation.json` | `PASS`（10 用例，含真实数据） |
| 依赖验证 | `reports/phase2-entry/dependency-check.json` | statsmodels `READY`；deflated-sharpe `DEPENDENCY_BLOCKED` |

---

## 7. 冻结文件自查（逐条实测）

| 对象 | 状态 | 核查方式 |
|---|---|---|
| `results.tsv` | 未改 | sha256 = Phase 1 冻结基线 |
| `configs/split_config.yaml` / `wf_config.yaml` / `search_space.yaml` | 未改 | 3 个 sha256 = Phase 1 冻结基线 |
| `data/manifests/manifest.json` | 未改 | sha256 = Phase 1 冻结基线 |
| `data/processed/*/segment_manifest.json` | 未改 | 3 个 sha256 = Phase 1 冻结基线 |
| `experiments/`（6 个产物） | 未改 | 6 个 sha256 = Phase 1 冻结基线（Q2 只做 sidecar） |
| `svgresults.tsv` | 仍未创建 | 基线标记 `missing: true`，当前仍不存在 |
| 策略代码 | 未改 | `test_A20_strategy_code_unchanged` 绿 |
| OOS 数据 | 未读 | 相位门默认 `RESEARCH`；无选参行为 |

**声明外漂移 = 0**（唯一漂移是 `walk_forward.py` 与 `contracts.py`，均已登记在
`reports/evaluation/phase15_changed_files.json`）。

---

## 8. 结论与停止

```
门禁判定：PHASE2_BLOCKED
硬阻断项：1 项
  B-1  DSR 依赖 deflated_sharpe 实现不符合预期（S-2 = BLOCKED）
```

**已按指示立即停止：**

- ❌ 未开始 Monte Carlo
- ❌ 未开始 DSR
- ❌ 未开始参数稳定性
- ❌ 未运行任何新策略研究
- ❌ 未修改 OOS
- ❌ 未进入 Phase 2 实施

**等待用户授权。** 需要裁定的最小集：

1. **B-1 的路线** —— 批准自研 DSR / 指定其它库 / 把 P6 降级为 `NOT PERFORMED`；
2. **C-3 的处置** —— `results.tsv` 既存诊断行的归属表达；
3. **是否授权分阶段开工** —— 若授权，建议顺序为 P1（Performance）→ P4（Walk-Forward）→
   P7/P8/P9/P10 → 待 B-1 解决后再做 P5 → P6；P2/P3 的基础设施可并行建设。

---

*报告结束。判定：`PHASE2_BLOCKED`（1 项硬阻断：DSR 依赖）。*
