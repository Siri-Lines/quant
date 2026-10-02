# Evaluation Engine Phase 1 — Final Audit

- **审计类型**：只读审计（READ-ONLY AUDIT）。**未修改任何源码、配置、策略、数据、`results.tsv`、`svgresults.tsv`、`search_space.yaml`。**
- **审计角色**：Quantitative Research Infrastructure Auditor
- **审计对象**：`D:\Project\quant`
- **基准**：`knowledge/strategy-evaluation.md`（Evaluation Contract）+ `knowledge/quant-protocol.md` + `reports/evaluation-engine-phase1-design.md`
- **上一轮基线**：`reports/evaluation-implementation-gap-audit.md`（Phase 1 实施前）
- **本报告**：`reports/evaluation-engine-phase1-final-audit.md`
- **Phase 1 声明版本**：schema `EVAL-1.0.0` / method `METRICS-1.0.0`；`code_version` `12e79fe038ffee87a3326b9167b559d174342186af653d01d23e6bd654b915c9`

**本轮验证动作说明（verification only）**：
本审计执行了读操作与一次性验证脚本（VBT 年化行为实测、payload 构造、测试覆盖静态分析、A/B 差异核对、
`pytest --junitxml` 计数）。这些动作**不产生正式实验结果、不读取 OOS 数据、不写入任何持久化实验资产**。
唯一写入物为本报告。

---

## 1. Executive Summary

### 结论

```
Phase 1: CONDITIONAL PASS
```

**理由一句话**：Phase 1 交付的**评估库本身是正确的、契约是严密的、证据是可复现的**；
但它**尚未接入任何生产路径** —— 没有 CLI、没有被 `walk_forward.py` 使用、
OOS 相位门没有被任何现有取数路径消费。因此 Phase 1 的**运行期目标**
（唯一指标权威 / 强制 OOS 门 / 生产输出无静默 NaN）**均未达成**。

已达成的是**架构与契约**；未达成的是**部署与强制**。

### 三条最重要的发现

| # | 发现 | 性质 |
|---|---|---|
| **CF-1** | **OOS 门是「可选的、无人使用的」强制**：`governance.load_segment_series` 在**全部生产代码中零调用**；真实取数路径 `utils.load_close` + `utils.slice_range` 仍**完全无门控**。研究阶段读取 OOS **仍然不会报错**。<br>**且验收测试 `test_A10_oos_cannot_influence_research` 是绿的** —— 它由「函数会抛 + 源码含某字符串」构成，与真实保护力无关（§10.2b）。 | 🔴 阻断 |
| **CF-2** | **指标权威未部署**：`walk_forward.py:170–217` 仍由 **VectorBT 直接计算全部 5 个生产指标**。规范引擎仅被 `tests/` 引用。VBT 的「降级」是**架构性的，不是运行性的**。 | 🔴 阻断 |
| **CF-3** | **Trial Count 无权威**：`experiments/*_is_trials.csv` 文件名按方法固定（**每次运行覆盖**）、**无 `experiment_id` 列**；`experiments/*.json` 的 `experiment_id` 为 `None`；`results.tsv` 只有聚合量、无 trial 数。**多次搜索的历史会被静默销毁**。 | 🔴 阻断 |

### 一条最重要的非发现（避免误判）

**指标引擎的单元测试质量是好的**：17 个核心指标中 **13 个使用手工推导的字面量期望值**，
而非复述实现公式。设计要求的 `tests/fixtures/reference_values.json` 虽未创建，
但其实质要求已由测试内联字面量满足。**「测试幻觉」不在指标单元层**，而在验收层与集成层（见 §13）。

---

## 2. Phase 1 Scope

### 2.1 授权范围（回顾）

| 项 | 内容 |
|---|---|
| 必做 | 数据/输出/状态契约 + 核心绩效 + 核心风险 + IS_Train/IS_Validate/OOS + Schema 版本化 + 审计元数据 + 单测/集成/验收 + WFO 兼容适配层 |
| 必不做 | Monte Carlo、参数稳定性、DSR、多重检验、Trial Count 权威、Regime、Stress、Concentration、Risk of Ruin、自主发现 |
| 硬约束 | 指标计算不得依赖 VBT；`starting_capital` 显式；WFO **仅失败路径**可改；成功路径数值逐位不变；`results.tsv` / `svgresults.tsv` / `search_space.yaml` 不得改 |

### 2.2 实际交付（代码级）

| 交付物 | 规模 |
|---|---|
| `scripts/quantlab/evaluation/` 11 模块 | 4,491 行 |
| `scripts/quantlab/versioning.py` | 221 行 |
| 修改文件 | **仅 2 个**：`scripts/walk_forward.py`（失败路径）、`scripts/quantlab/utils.py`（纯新增 `write_json_strict`） |
| `tests/` 9 文件 + `conftest.py` + `pytest.ini` | 3,196 行 / 252 用例 |
| 契约常量 | `YEAR_DAYS=365`、`EVALUATION_TIER=CORE`、`DEFAULT_SORTINO_MAR=0.0`(UNRATIFIED)、`REPRO_TOLERANCE={rtol:1e-9, atol:1e-12}` |
| 状态词汇 | 7 `MetricStatus` + 3 `RatificationStatus` + 36 `ReasonCode` + 9 `FailureCondition` |
| 指标 | 25（17 核心 + 8 支撑） |

### 2.3 范围外（本审计确认**确实未实现**）

Monte Carlo / 参数稳定性 / DSR / 多重检验 / Trial Count 权威 / Regime / Stress / Concentration /
Risk of Ruin / 自主发现。在输出契约中以 `NOT_PERFORMED` + `PHASE2_SCOPE` 显式占位，**不静默缺席**。

> `deflated_sharpe` 与 `statsmodels` 仍未安装 → DSR 前置依赖缺失（环境变更，需另行授权）。

---

## 3. Design vs Implementation

逐条核对 `reports/evaluation-engine-phase1-design.md` §19.1 文件计划。

| 设计项 | 实现 | 判定 |
|---|---|---|
| `evaluation/{__init__,status,contracts,metrics,engine,adapters,governance,schema,wfe,legacy}.py` | 全部交付 | ✅ **MATCH** |
| `scripts/walk_forward.py`：**`run_backtest` 委托指标引擎** | **未委托**；仍由 VBT 直算（`:170–217`） | 🔴 **DEVIATION（重大）** |
| `scripts/evaluate.py` — **NEW：CLI 入口（单段 / 三段 / 从 WFO JSON）** | **未交付** | 🔴 **MISSING** |
| `scripts/quantlab/utils.py`：新增 `write_json_strict()` + `code_version_of_sources()` | `write_json_strict` ✅；`code_version_of_sources` → 落在**新文件** `versioning.py`（`code_version_manifest`） | 🟡 **DEVIATION（良性）** |
| `log_result.py` / `split_engine.py` / `verify_isolation.py` / `configs/` / `data/` / `experiments/` / `results.tsv` NO CHANGE | 全部 sha256 未变 | ✅ **MATCH** |
| `tests/` 结构（unit/ negative/ integration/ oos/ regression/ acceptance/ + `fixtures/reference_values.json`） | 合并为 9 文件；**无** `negative/`、`oos/` 独立目录（OOE 测试并入 `integration/` 并加 `oos` 标记）；**`tests/fixtures/reference_values.json` 未创建** | 🟡 **DEVIATION（结构）** |
| 设计未列出的新增：`wfo_adapter.py` | 已交付（只读桥接） | 🟢 **ADDITIVE** |

### 3.1 关于「委托指标引擎」的偏离 —— 必须明确记录的架构冲突

设计 §19.1 明确要求 `run_backtest` **委托规范指标引擎**（其目的即「让 VBT 从权威降级为对账基准」）。
**实现没有这样做**，原因是**授权 §15 禁止改动 WFO 成功路径**（仅允许失败路径 `NaN → None + status`）。

→ **这是授权收窄了设计，不是实现失败。** 但后果必须如实记录：

> **设计 §3.1 的核心架构目标（单一指标权威）在 Phase 1 结束时尚未达成。**
> 达成的是「指标引擎可作为权威」的能力；未达成的是「指标引擎就是权威」的事实。

### 3.2 关于 `scripts/evaluate.py` 缺失

没有 CLI 意味着：**除了 pytest，没有任何方式运行评估引擎**。
这不只是「少一个入口」——它使 Phase 1 的全部契约无法被应用到真实数据上，
并与 §13 的「真实数据未验证」互为因果。

---

## 4. Test Evidence

### 4.1 测试结果（权威口径）

```
（JUnit XML，本审计重跑）
TOTAL: 252 tests, 0 failures, 0 errors, 0 skipped, 22.3s
```

| 标记 | 数量 |
|---|---|
| `unit` | 122 |
| `integration` | 75（含 10 个 `oos`） |
| `oos` | 10 |
| `regression` | 30 |
| `acceptance` | 25 |

### 4.2 测试**证明了**什么

| 已证明 | 证据形式 |
|---|---|
| 17 个核心指标在合成输入上数值正确 | 13/17 用手工推导字面量；4/17 为定义式复述（见 §13.3） |
| 指标引擎与 VectorBT 在等价口径上逐位一致 | 8 组随机组合，max\|ΔSharpe\|=7.1e-14、max\|ΔMDD\|=4.4e-15、max\|ΔTotalRet\|=5.6e-17、Trades/WinRate 精确 0 |
| `metrics.py` 不加载 vectorbt | **干净子进程**中断言 `'vectorbt' not in sys.modules` |
| JSON 序列化失败即关闭 | `dumps_strict` / `write_json_strict` 对 NaN/±inf/`np.float64("nan")` 抛异常 |
| 病态输入不产生 NaN | 28 个负例：空/单点/NaN/inf/naive tz/非单调/重复/索引不一致/笔数不足… |
| 强制 `.shift(1)` 防前视 | 代码 + `verify_isolation` 检查 1 |
| WFO 成功路径字节中性 | 见 §5 |
| 历史层不编造 | 只导入 5 项已证指标，其余 `NOT_RECONSTRUCTABLE`（实测 60 导入 / 240 不可重建） |
| 未改动资产未被改动 | 15 文件 sha256 对基线逐位一致 |

### 4.3 测试**没有**证明什么（关键）

| 未证明 | 说明 |
|---|---|
| **引擎在真实市场数据上正确** | **无任何测试读取 `data/raw/*.parquet`**。全部指标/集成测试使用 `np.random.default_rng` 合成夹具。 |
| 真实 1h BTC/USDT 的缺失 bar、实际成交笔数、真实权益曲线下的行为 | 同上 |
| OOS 门在现实中阻止了任何事 | 门的函数有单测，但**门在生产中零调用**（§10） |
| 任何**生产输出**是无 NaN 的 | 生产输出仍由 VBT 路径产生；且 CSV 格式无法区分 NaN/None（§7.3） |
| 8 个支撑指标正确 | **零断言**（§13.2） |
| `BACKTEST_FAILED` 可达 | 该理由码**从未被任何生产代码产生**，也无测试触发（§7.4） |
| DSR 输入可被收集 | §14 |
| 「测试层级可运行」 | `test_A23_A25_all_test_tiers_exist_and_are_runnable` **只检查目录存在 + 正则数 `def test_`**，并不运行任何层级（§13.5） |

### 4.4 测试构成（静态/行为比）

| 文件 | 用例 | 静态或子进程型 |
|---|---|---|
| `test_acceptance_criteria.py` | 23 | **18（78%）** |
| `test_legacy_and_wfo.py` | 23 | 6 |
| `test_wfo_regression.py` | 17 | 8 |
| `test_contracts_and_schema.py` | 35 | 3 |
| `test_segments_and_oos.py` | 16 | 1 |
| `test_vbt_reconciliation.py` | 18 | 2 |
| `test_metrics_core.py` | 28 | 0 |
| `test_metrics_negative.py` | 28 | 0 |
| `test_status_contract.py` | 25 | 0 |
| **合计** | **213 函数 / 252 用例** | **38（18%）** |

> **验收层 78% 是「读源码找字符串」** —— 这是本审计最重要的覆盖质量发现（§13.1）。

---

## 5. Regression Evidence

### 5.1 A/B 回归（授权 §19 要求）

**方法**：`reports/evaluation/regression/refresh_ab.py` 一条命令：
反向还原改动前语义 → 同配置双跑 → 逐字节/逐值比对。

**A/B 是否可能空转（vacuous）？—— 审计已核验：不会。**
`_pristine_walk_forward.py` 与 `scripts/walk_forward.py` 实测差异 **134 行**，且差异**完全落在**：
模块 docstring、`run_backtest` docstring、`metric_status`/`errors` 初始化、3 个 `except` 分支、
零成交分支、失败时追加的 3 个键、`is_trials` 失败记录、窗口记录 2 个附加键、局部状态常量块。
**未触碰** `from_signals` 调用、`total_return`/`sharpe_ratio`/`max_drawdown`/`count()`/`win_rate()` 计算、
`build_signals`、`generate_windows`、`rank_key`、`aggregate`。

**结果**：

| 产物 | 判定 |
|---|---|
| `walk_forward_rolling_windows.csv` | **逐字节相同** |
| `walk_forward_rolling_is_trials.csv` | **逐字节相同** |
| `walk_forward_expanding_windows.csv` | **逐字节相同** |
| `walk_forward_expanding_is_trials.csv` | **逐字节相同** |
| `walk_forward_rolling.json` | 既有值差异 **0**；新增键 **16** |
| `walk_forward_expanding.json` | 既有值差异 **0**；新增键 **16** |

`windows.csv` 含逐窗 IS/OOS 起止与选定参数 → 字节相同即证明
**时间顺序、IS/OOS 边界、rolling/expanding 结构、选定参数、WFE 数值与状态均未变。**

### 5.2 已证明（回归层面）

- WFO 成功路径 **逐位不变**（且证明过程非空转）。
- 4 个 CSV **逐字节不变**；2 个 JSON **既有值零差异**，仅纯新增。
- `verify_isolation.py` 2 方法 × 6 检查 **全 PASS**（退出码 0）。
- `walk_forward.py --self-test` **ALL PASS**：含 expanding IS 起点固定 / 终点单调扩张 /
  OOS 长度恒 60d / OOS 窗口互不重叠 / rolling IS 恒 180d / 逐窗平移 60d / 两模式 OOS 结构一致。
- 15 个未改动文件 sha256 对 `phase1_baseline.json` **逐位一致**。

### 5.3 尚未证明（回归层面 —— 必须与上节区分）

| 未证明 | 原因 |
|---|---|
| **失败路径在真实失败下正确** | 当前产物中 **210/210 trials 全部 `eligible=True`**，无一次失败 → **失败分支在真实运行中从未被执行**。失败路径仅由合成单测覆盖（零成交），**`BACKTEST_FAILED`（VBT 抛异常）从未被触发**。 |
| A/B 覆盖「有失败 trial」的运行 | 若失败发生，`is_trials` 行会多出 `win_rate`/`metric_status`/`failed_metrics` 键 → **CSV 列集合改变**，成功路径的字节中性证明不覆盖此情形。 |
| JSON 的 16 个新增键被下游正确消费 | 无消费方（§10） |
| 改动在**其他时间框架/数据段**下中性 | A/B 仅在当前 `configs/wf_config.yaml` 与当前数据集上运行 |
| `verify_isolation` 通过 ⇒ OOS 未被滥用 | 它只检查「IS trials 无 oos 列 / 参数为 IS 最优 / 无重叠 / 可复现 / 自报无泄漏 / WFE 状态一致」；**不检查「谁读过 OOS」** |

---

## 6. Metric Authority Audit

### 6.1 逐项权威性判定

| 指标 | 是否有「明确、唯一、可追溯」的权威路径 | 实际生产计算方 | 判定 |
|---|---|---|---|
| **Sharpe** | 有：`metrics.sharpe` + `metric_methods_documentation()` 显式声明 `return_frequency` / `annualization_factor` / `risk_free_rate` / `volatility_estimator` / `missing_handling` / `min_obs` / `method_version` | **VectorBT**（`walk_forward.py:200`） | ⚠️ **定义已确立，未部署** |
| **Max Drawdown** | 有：`metrics.max_drawdown`（带符号、`equity_currency` 基准） | **VectorBT**（`:207`） | ⚠️ 同上 |
| **Total Return** | 有：`metrics.total_return`，分母**强制** `starting_capital`（`denominator_source="explicit_starting_capital"`） | **VectorBT**（`:181`，`init_cash` 语义正确） | ⚠️ 同上 |
| **Trade Count** | 有：`metrics.trade_count`，口径 = `closed_trades`，且同时透出 `entries/exits/open_trades/total_positions/pnl_basis` | **VectorBT**（`:183` `trades.count()`） | ⚠️ 同上 |
| **Win Rate** | 有：`metrics.win_rate`（仅已平仓笔） | **VectorBT**（`:217`） | ⚠️ 同上 |
| **Annualization** | 有：`resolve_annualization`，`factor = 365 days / bar_delta`，附自洽交叉校验 + `observed_factor`/`agreement` | 生产仅**回显** `utils.annualization_factor(timeframe)`（`:950`），**无一致性校验** | ⚠️ 部分 |

### 6.2 「VectorBT 是否已从权威降级为对账基准？」

**结论：架构上已降级，运行上未降级。**

| 层面 | 状态 | 证据 |
|---|---|---|
| 评估包内部 | ✅ **已降级** | `metrics/engine/status/contracts/schema/governance/wfe/legacy/wfo_adapter` **均无 `import vectorbt`**；干净子进程验证 `vectorbt not in sys.modules` |
| 生产回测路径 | 🔴 **未降级** | `walk_forward.py` 仅 `from quantlab import utils`；5 个指标全部由 VBT 直算 |

### 6.3 隐藏路径 —— 明确列出

**存在隐藏路径依赖 VBT 计算最终指标。** 清单如下：

| 文件:行 | 内容 |
|---|---|
| `scripts/walk_forward.py:170` | `pf = vbt.Portfolio.from_signals(...)` |
| `scripts/walk_forward.py:181` | `total_return = float(pf.total_return())` |
| `scripts/walk_forward.py:200` | `sharpe = float(pf.sharpe_ratio())` |
| `scripts/walk_forward.py:207` | `max_dd = float(pf.max_drawdown())` |
| `scripts/walk_forward.py:183` | `n_trades = int(trades.count())` |
| `scripts/walk_forward.py:217` | `win_rate = float(trades.win_rate())` |
| `scripts/smoke_vbt_backtest.py:22` | 独立 VBT 回测脚本 |
| `scripts/smoke_vectorbt.py:13` | 独立 VBT 冒烟脚本 |

且 `experiments/*.json` 实测**不含** `cagr` / `volatility` / `calmar` / `profit_factor` / `sortino` /
`turnover` / `transaction_cost` / `skewness` / `kurtosis` → **25 个新指标一个都没有进入任何生产产物**。

### 6.4 权威性的二阶风险

**状态词汇表存在两份实现（无单一真相源）**：

- `quantlab.evaluation.status.MetricStatus`（Enum，7 态）
- `walk_forward.py:301–305` 的**局部字符串常量** `METRIC_STATUS_COMPLETED = "COMPLETED"` 等

两者字符串恰好兼容，但**不是同一对象、无导入关系**。生产写入方不引用契约枚举 ⇒
契约的枚举一旦演进（新增状态、改名），生产产物不会自动跟随，且**没有任何机制会发现这种漂移**。

---

## 7. NaN / Failure-State Audit

### 7.1 生产代码是否仍可能静默写入 `float("nan")`

| 位置 | 判定 |
|---|---|
| `scripts/walk_forward.py` **生产段** | ✅ **无** `float("nan")`（`:1158` 属 `_selftest_ranking` 夹具） |
| `scripts/quantlab/evaluation/` | ⚠️ **1 处**：`contracts.py:421` `sc = float("nan")` |
| `scripts/download_data.py` / `audit_data.py` / `build_manifest.py` / `split_engine.py` | ✅ 无 |

**对 `contracts.py:421` 的裁定**：该行是 `validate_input` 内的**局部哨兵** —— 当
`starting_capital` 非数值时置 `nan`，令紧随的 `math.isfinite(sc)` 判定失败并追加错误。
**该值不返回、不落盘、不进入任何输出**，因此**不构成契约违反**。
但它与项目自身「禁止 NaN」的红线风格不一致，属**代码卫生问题（NEW_RISK, 低）**：
长期看会训练读者容忍 NaN 字面量。建议改为 `None` + 显式分支。

### 7.2 指标失败是否产生三元组

✅ **是**，且**双向**强制：

- 构造处 `metrics._metric()`：声明成功但无值 → 自动降级 `FAILED` + `COMPUTATION_ERROR`；
  非有限 → `FAILED` + `NON_FINITE_INPUT`。
- 校验处 `schema.validate_metric_result()`：独立复核 I1–I8。
- `WARNING` **保留数值**（已算出但需注意），与「算不出来」严格分离。

### 7.3 JSON 序列化是否 `allow_nan=False`

✅ **是**（`write_json_strict` / `dumps_strict`）。且 `utils.write_json` **刻意保持不变**（允许 NaN，向后兼容）。

🔴 **但契约只覆盖 JSON。CSV 路径存在已证实的空洞**：

`tests/regression/test_wfo_regression.py` 中的
`test_pandas_csv_serializes_nan_and_none_identically` **断言 `NaN` 与 `None` 在 CSV 中序列化完全相同**。
→ 在 `is_trials.csv` / `windows.csv` 中，**`None` 与 `NaN` 不可区分；重新读取时两者都变回 `NaN`**。

**后果**：授权 Q1 的「消除静默 NaN」在**生产实际读取的那条路径上不成立**。
`verify_isolation.py` 读的正是这些 CSV。若未来出现失败 trial，CSV 将出现空单元格 → 重读为 NaN →
而没有任何闸门会拦截。

### 7.4 失败是否可被上层识别

| 通道 | 可识别性 |
|---|---|
| JSON（新引擎） | ✅ `value=None` + `status` + `reason`，`allow_nan=False` 兜底 |
| WFO 失败窗口 | ✅ `metric_status` / `failed_metrics` / `error` + 窗口级 `is_metrics_status`/`oos_metrics_status` |
| CSV | ⚠️ `status` 只存在于 JSON；CSV 无状态列 |

🔴 **`ReasonCode.BACKTEST_FAILED` 是死码**：定义于 `status.py:204`、被 `schema.py:273` 的 I4 白名单允许，
**但没有任何生产代码会产生它**（`walk_forward.py` 用的是局部常量 `COMPUTATION_ERROR` / `NO_TRADES`）。
契约宣称的受控失败码中有一个**不可达**，且无测试触发。

### 7.5 绕过三元组的输出路径

| 路径 | 是否绕过 | 说明 |
|---|---|---|
| 新引擎 → JSON | ❌ 未绕过 | 三层防线 |
| `walk_forward.run_backtest` 返回值 | ⚠️ **部分** | 成功路径**只有 5 个裸 float，无 status/reason**；三元组仅在失败时出现 |
| `is_trials.csv` / `windows.csv` | 🔴 **绕过** | 无 status 列；NaN/None 不可区分（§7.3） |
| `walk_forward.py` 的 `aggregate`（`np.nanmean` 等） | ⚠️ | 有 truthiness 守卫，但空输入时 `np.nanmean` 可产 NaN；`wfe_mean` 等在无有效窗口时可为 `None`（`float(...) if list else None`） |

**判定**：**存在生产路径绕过三元组契约** —— 具体是 CSV 产物与 `run_backtest` 成功路径。

---

## 8. Starting Capital Audit

### 8.1 是否为显式数据契约字段

✅ **是**。`EvaluationInput.starting_capital: float`（`contracts.py:273`，frozen dataclass，**无默认值**）。
`validate_input` 强制「必填、有限、> 0」，否则 `MISSING_STARTING_CAPITAL`。

### 8.2 Total Return 分母

✅ `final_value / starting_capital - 1`（`metrics.total_return`，`denominator_source="explicit_starting_capital"`）。

实测判别力验证（测试内）：equity `[9985.02, 10100, 10230]`、`starting_capital=10000`
→ 正确值 `0.023`，错误值（用 `equity[0]`）`0.02453`，**断言两者不等**。
这使「禁止反推」成为有区分力的约束，而非形式主义。

### 8.3 是否仍存在通过 `equity[0]` 反推初始资金的代码

**全仓库扫描 `iloc[0]` / `equity[0]` / `.iat[0]`，结论：不存在作为资金来源的用法。**

| 出现位置 | 用途 | 判定 |
|---|---|---|
| `scripts/verify_isolation.py:66` | `pool.sort_values(...).iloc[0]` — 取 IS 最优行（选择逻辑） | ✅ 无关 |
| `scripts/download_data.py:353` | 打印日期范围 | ✅ 无关 |
| `evaluation/adapters.py:119,128` | **禁止性文档**（说明不得反推） | ✅ 声明 |
| `evaluation/contracts.py:6,8,9` / `metrics.py:410,1331` / `legacy.py:76` / `wfo_adapter.py:56` / `__init__.py:24` | 同上 | ✅ 声明 |

**适配器 fail-closed**：`adapters.from_portfolio` 在拿不到 `pf.init_cash` 时
抛 `MISSING_STARTING_CAPITAL`，**绝不**回退到 `equity[0]`。
`test_A03_starting_capital_is_explicit` 静态断言 `adapters.py` **不含 `iloc[0]`**（可执行代码层面）。

### 8.4 生产路径

`walk_forward.py` 将 `init_cash` 传入 `from_signals(init_cash=...)`，
并用 VBT 的 `pf.total_return()`（其分母即 `init_cash`）。实测 `experiments/*.json` 含
`init_cash` 字段。**生产路径无 `equity[0]` 反推。**

**判定：🟢 RESOLVED（引擎侧 + 生产侧均无违规）。**

---

## 9. Annualization Audit

### 9.1 当前定义

```
annualization_factor = YEAR_DAYS(365) / bar_interval_days
1D=365  4h=2190  1h=8760  15m=35040
```

权威值**由配置 timeframe 推导**（不从索引推断）。实现并存两处等价推导并**交叉校验**：
`365 / bar_delta` 与 `bars_per_day(tf) × 365` 必须一致，否则抛异常（`contracts.py:224–228`）。

### 9.2 逐项核查

| 项 | 状态 | 证据 |
|---|---|---|
| **timeframe normalization** | ✅ | `normalize_timeframe_token`：`D→d`、`H→h`、`W→w`；`m`/`M` 刻意不动（分钟 vs 月语义不同）。`timeframe_input` 保留原始写法、`timeframe_normalized` 标记是否归一。 |
| **VBT `year_freq`** | ⚠️ | 实测 `vbt.settings.returns['year_freq'] == '365 days'`（**默认值**）。项目**未显式传入**。→ 与 `YEAR_DAYS=365` 的一致性**靠默认值巧合**，非契约保证。 |
| **annualization agreement** | ✅ 机制正确 | 6 组实测（下表） |
| **不规则 index** | ✅ 设计正确 | 见 §9.3 |
| **365 / 365.25** | ✅ **365** | `YEAR_DAYS: int = 365`；断言 `"365.25" not in 可执行代码`（已剥离 docstring/注释）。**无 UNRATIFIED 残留。** |

### 9.3 不规则索引实测（本审计新跑，verification only）

| 场景 | factor | observed | agreement |
|---|---|---|---|
| declare 1h / data 1h | 8760 | 8760 | ✅ True |
| declare 1h / data **2h** | 8760 | 4380 | 🔴 **False** + 警告 |
| declare 1h / data **30min** | 8760 | 17520 | 🔴 **False** + 警告 |
| declare 1h / **随机丢 7% bar** | 8760 | 8760 | ✅ True |
| declare 1h / **连续缺 700 根** | 8760 | 8760 | ✅ True |
| declare 1h / data **1D** | 8760 | 365 | 🔴 **False** + 警告 |

**结论**：`agreement` 对**系统性频率不匹配**（真实的年化口径错误）**能检出**；
对**随机/连续缺失**不告警是**正确的**——因为按 bar 年化的因子确实仍是 8760，
缺失 bar 影响的是观测数而非年化因子。

并已实测：即便 7% 缺失，VBT `sharpe_ratio()` 仍与 `mean/std(ddof=1)×√8760` 一致到 **4.3e-14**。

### 9.4 剩余风险（NEW_RISK）

🔴 **生产路径不做 agreement 校验**：`walk_forward.py:950` 只是
`"annualization_factor": utils.annualization_factor(timeframe)` —— **回显配置推导值**，
而 VBT 实际使用的年化取决于 `freq=close_index_freq(close)`（`:245`，含**中位间隔兜底**）
与 VBT 的 `year_freq` 默认值。**没有任何代码校验这两者一致。**

→ 这正是上一轮审计的 **B-1 阻断项**。Phase 1 在**引擎内**修好了它（`agreement`），
但**生产写入方仍走未校验路径**。当前数据集（规则 1h）下二者恰好一致，**属巧合而非保证**。

**判定：engine 侧 🟢 RESOLVED；production 侧 🟡 PARTIALLY_RESOLVED。无 UNRATIFIED 项。**

---

## 10. OOS Gate Audit

### 10.1 明确结论

```
OOS enforcement:  PARTIALLY_ENFORCED（可选的、无生产消费者的强制）
```

**理由**：门**是真实代码**（`governance.py`，`raise OOSAccessDenied`），且**真的消费**
`segment_manifest.json` 的 `read_allowed_research_phase` 与 `lock` 字段。
但**没有任何生产代码调用它** —— 因此对**项目实际的数据访问**，强制力为零。

不是 `DECLARATIVE_ONLY`（模块内确有 raise），也不是 `CODE_ENFORCED`（无人使用）。
准确表述：**「强制存在，但不在路径上」（opt-in enforcement, zero adopters）**。

### 10.2 关键证据

| 检查 | 结果 |
|---|---|
| 门的函数有实现？ | ✅ `governance.py:108 read_allowed_in_phase`、`:143 assert_segment_readable`、`:174 load_segment_series`、`:78 class OOSAccessDenied` |
| 谁调用门？ | 🔴 **仅 `evaluation/__init__.py` 的 re-export 与 `tests/`**。`grep` 全 `scripts/`：**零生产调用**。 |
| 真实取数路径有无门控？ | 🔴 **无**。`utils.load_close`（`:469`）与 `utils.slice_range`（`:359`）**不读任何 lock 字段**（本审计确认 Phase 1 只向 `utils.py` 新增了 `write_json_strict`）。 |
| 谁在无门控下读数据？ | `walk_forward.py:752 load_close` → `:480/:556 slice_range`；`verify_isolation.py:87 load_close` → `:95 slice_range(close, oosr)`；`smoke_vbt_backtest.py:58` |
| `read_allowed_research_phase` 真的被消费？ | ⚠️ **仅被未被调用的门消费**。manifest 声明存在，但**没有代码路径强制它**。 |
| 是否存在「只写在 JSON/README 但无 enforcement」的声明式锁？ | 🔴 **是**。`data/processed/OOS/segment_manifest.json` 的 `read_allowed_research_phase: false` 与 `lock.policy: "OOS_LOCKED_DURING_RESEARCH"` 对真实取数**无约束力**。 |
| 评估台账 `OOSLedger` 有记录吗？ | 🔴 **无**。台账只在测试里被写入（`tmp_path`）。**生产从未写过一条记录** ⇒ 「OOS 被读过几次」**不可回答**。 |

### 10.2b 最关键的一条：验收测试 `test_A10` 是绿的，但 OOS 仍未受保护

`tests/acceptance/test_acceptance_criteria.py:129–139`：

```python
def test_A10_oos_cannot_influence_research():
    with pytest.raises(governance.OOSAccessDenied):
        governance.assert_segment_readable("OOS", RESEARCH_PHASE)   # ① 证明函数会抛
    src = inspect.getsource(governance)
    assert "load_close" in src            # ② 证明源码里有这个字符串
    engine_src = (PKG / "engine.py").read_text(encoding="utf-8")
    assert "load_close" not in engine_src # ③ 证明 engine.py 里没有这个字符串
```

三条断言**全部为真**，测试**通过**。但它们只证明：
① 那个函数**若被调用**会抛异常；② 源码文本里存在 `load_close`；③ `engine.py` 不取数。

**它们都没有、也无法证明「门在实际数据路径上」。**
与此同时 `walk_forward.py:752 → :556` 正无门控地读取 OOS。

> ⇒ **「OOS 不能影响研究」这一验收项的绿色状态，与其真实保护力无关。**
> 这是本审计发现的**最具代表性的「测试覆盖幻觉」样本**（见 §13.1）。

### 10.3 四个问题的直接回答

| 问题 | 答案 |
|---|---|
| 1. OOS 是否可以在 Research Phase 被读取？ | 🔴 **可以**。`utils.load_close` + `slice_range` 无门控，任一新脚本均可读取且**不会报错、不会告警**。 |
| 2. OOS 是否可以参与参数搜索？ | ✅ **当前不能** —— 但原因是**排序只读 IS trials**（`verify_isolation` 检查 1/2 实测 PASS），**不是门阻止**。且该性质**无强制力**：任何新脚本都可自行把 OOS 加入排序键。 |
| 3. OOS 是否可以参与策略选择？ | ⚠️ **当前不成体系** —— 项目**没有策略选择层**。「不能」是「没有选择逻辑」的副产品。 |
| 4. OOS 是否只能在 Frozen Evaluation 阶段读取？ | 🔴 **不是**。`FROZEN_EVALUATION` 分支存在且要求完整 `FreezeDeclaration`，但 `FreezeDeclaration` **在生产中从未被构造**；且该分支只在 `load_segment_series` 内，而后者无生产调用。 |

### 10.4 相位权限矩阵（**当前实际**，非设计意图）

| 相位 | 允许读取什么 | 依据 | 强制力 |
|---|---|---|---|
| `RESEARCH` | **实际上：全部段**（含 OOS），因为无门控路径存在 | `utils.load_close/slice_range` | 🔴 **无** |
| `FROZEN_EVALUATION` | 设计：允许 OOS + 强制 `FreezeDeclaration` + 台账追加 | `governance.load_segment_series` | 🔴 **不可达**（无调用方 + 无 `FreezeDeclaration` 生产者） |
| **参数选择** | **应当**：仅 IS_Train（+ IS_Validate） | IS-only 排序（`rank_key` 读 `is_trials`） | 🟡 **事实成立、无强制** |
| **最终评估** | **应当**：OOS 仅一次、冻结后 | `parameters_locked` 字段 + 单次 `run_backtest(oos_series)` | 🟡 事实成立、**无台账、无计数** |

### 10.5 附带发现：OOS 已被反复读取且无记录

`scripts/verify_isolation.py` 每次执行都会 `load_close` 全量 + `slice_range(OOS)` + **重算 OOS 回测**
（`:87–95`）。该脚本在本审计与上一轮的测试中被反复执行。
由于**台账从不写入**，「OOS 历史上被评估过多少次」**没有任何记录**。
这不一定构成泄漏（不参与选择），但**破坏了「OOS 只评估一次」的可审计性**。

**判定：OOS 门为 🔴 阻断项（阻断正式研究）。**

---

## 11. Walk-Forward Audit

| 审计项 | 结论 | 证据 |
|---|---|---|
| 成功路径数值逐位不变 | ✅ **是** | A/B：4 CSV 逐字节相同；2 JSON 既有值差异 0（且证明非空转，差异 134 行且限于失败路径） |
| 失败路径 `NaN → None + status` | ✅ **是**（代码层面） | `run_backtest` 3 个 `except` + 零成交分支 → `None` + `metric_status`/`failed_metrics`/`error`；`is_trials` 失败记录 NaN→None |
| 时间顺序未变 | ✅ | `windows.csv` 字节相同（含逐窗 IS/OOS 起止） |
| IS/OOS boundary 未变 | ✅ | 同上 + `verify_isolation` 检查 3 PASS + self-test「OOS 窗口互不重叠」PASS |
| rolling / expanding 行为未变 | ✅ | `windows.csv` 两模式字节相同；self-test 全部结构断言 PASS（expanding IS 起点固定/终点单调扩张；rolling IS 恒 180d/逐窗平移 60d；两模式 OOS 结构一致） |
| WFE 未发生未授权语义变化 | ✅ | `windows.csv` 的 `wfe`/`wfe_status` 列字节相同；`aggregate` 既有值差异 0；`verify_isolation` 检查 6 PASS |
| 窗口生成未被重写 | ✅ | `generate_windows` 在 A/B 差异集中**未出现** |

### 11.1 但必须记录的三点保留意见

1. 🔴 **失败路径在真实运行中从未被执行**：当前 210/210 trials `eligible=True`，
   `is_trials.csv` 基线**无 NaN**（`test_baseline_trials_csv_has_no_nan` 证实）。
   ⇒ 那次「NaN → None」的迁移**只有代码证明，没有生产观测证明**。
2. ⚠️ **失败会改变 CSV schema**：失败记录含 `win_rate`/`metric_status`/`failed_metrics` 键，
   成功记录不含 → **失败运行与成功运行的 `is_trials.csv` 列集合不同**。
   「成功路径字节中性」的证明**不覆盖混合情形**。
3. ⚠️ **WFE 语义仍需人工裁定项**：`wfe_config.denominator_min_abs_sharpe=0.1` 为可用性阈值，
   与协议 §22 的一致性**在本轮未逐字复核**（属 Phase 2 统计层事项）。

---

## 12. Remaining Implementation Gaps

### 12.1 Phase 2 实施前能力缺口矩阵（任务书 §6 要求）

| 能力 | 当前状态 | 代码位置 | 协议要求 | 缺口 | 风险等级 | Phase 2 是否需要 |
|---|---|---|---|---|---|---|
| CAGR | 🟡 **引擎内 IMPLEMENTED / 生产 NOT_DEPLOYED** | `evaluation/metrics.py:cagr` | EVAL §7 | 未进入任何产物；无消费者 | 中 | ✅ 需要（落盘 + 接入） |
| Annualized Return | 🟡 同上 | `metrics.py:annualized_return` | EVAL §6 | 同上 | 中 | ✅ |
| Volatility | 🟡 同上 | `metrics.py:volatility` | EVAL §6 | 同上 | 中 | ✅ |
| Sharpe | 🟡 定义 IMPLEMENTED / **生产仍为 VBT** | `metrics.py:sharpe`；`walk_forward.py:200` | EVAL §8 | **权威未部署**；生产无 `risk_free` 参数 | **高** | ✅ 需要（委托引擎） |
| Sortino | 🟡 IMPLEMENTED + `UNRATIFIED` | `metrics.py:sortino` | EVAL §9 | MAR 口径未批准；未进入产物 | 中 | ✅ |
| MDD | 🟡 IMPLEMENTED / 生产仍 VBT | `metrics.py:max_drawdown`；`:207` | EVAL §10 | 权威未部署；无 drawdown 明细（start/trough/end/recovery） | 中 | ✅ |
| Calmar | 🟡 IMPLEMENTED | `metrics.py:calmar` | EVAL §11 | 未进入产物 | 低 | ✅ |
| Profit Factor | 🟡 IMPLEMENTED | `metrics.py:profit_factor` | EVAL §12 | 未进入产物 | 低 | ✅ |
| Trade Count | 🟡 IMPLEMENTED / 生产仍 VBT | `metrics.py:trade_count`；`:183` | EVAL §6 | 权威未部署 | 中 | ✅ |
| Turnover | 🟡 IMPLEMENTED + `UNRATIFIED` | `metrics.py:turnover` | EVAL §6 | 口径未批准 | 中 | ✅（先裁定口径） |
| **Monte Carlo** | 🔴 **NOT_IMPLEMENTED** | 占位 `engine.py:deferred_component_block("monte_carlo")` | EVAL §17/§18 | 全部（方法/模拟数/seed/重采样单位/百分位） | 中 | ✅ |
| **Parameter Stability** | 🔴 **NOT_IMPLEMENTED** | 占位 `robustness.parameter_stability` | EVAL §19/§20 | 全部（±20% 扰动、≤30% 阈值、`PARAMETER_INSTABILITY`） | 中 | ✅ |
| WFA/WFE | 🟢 **IMPLEMENTED（生产可用）** | `walk_forward.py` + `evaluation/wfe.py` | EVAL §21/§22 | 预留块预留但 `wfe` 消费侧未接线；`wfe_status_counts` 在 `wfe.py` 有、在生产产物无 | 低 | 🟡 接线即可 |
| **Regime Analysis** | 🔴 **NOT_IMPLEMENTED** | 占位 `robustness.regime_analysis` | EVAL §26 | 全部（分档掩码输入、制度定义） | 中 | ✅ |
| **Stress Testing** | 🔴 **NOT_IMPLEMENTED** | 占位 `robustness.stress_test` | EVAL §27 | 全部；且已知执行缺陷（FT 滑点无效） | 中 | ✅ |
| **Multiple Testing** | 🔴 **NOT_IMPLEMENTED** | 占位；`statistical` | EVAL §23 | 全部 | **高** | ✅ |
| **Trial Count** | 🔴 **NOT_IMPLEMENTED（且无权威源）** | 占位 `engine.py:409–413`；原始数据 `is_trials.csv` | EVAL §24 | 6 个分项全缺；**无 experiment_id 链接；产物被覆盖** | **高** | ✅ 需要（先建记录） |
| **DSR** | 🔴 **NOT_IMPLEMENTED** | 占位 `statistical.dsr` | EVAL §25 | 全部；且 `deflated_sharpe` / `statsmodels` **未安装** | **高** | ✅ |
| **Concentration** | 🔴 **NOT_IMPLEMENTED** | 占位 `concentration_analysis` | EVAL §29 | 全部（逐笔明细已具备，可实施） | 中 | ✅ |
| **Risk of Ruin** | 🔴 **NOT_IMPLEMENTED** | 占位 `risk_of_ruin` | EVAL §14（"when appropriate"） | 全部 | 低-中 | 🟡 视裁定 |
| Reproducibility | 🟡 **PARTIAL** | `versioning.py`（新）；`evaluation/schema.py` | EVAL §33/§34/§47 | `code_version` 有但**未写入任何产物**；`config_version` 未写入 WFO 输出；复现比对仅 OOS `total_return` 单指标 | 中 | ✅ |
| **Report Generation** | 🔴 **NOT_IMPLEMENTED** | 仅 `knowledge/prompt/generate-report.md`（提示词，非实现） | EVAL §43 | 全部（无 report generator 代码） | 低 | ✅ |

> 图例：🟢 生产可用 / 🟡 引擎内已实现但未部署 / 🔴 未实现。
> **「引擎内已实现」≠「能力可用」** —— 这是本表最重要的区分。

### 12.2 对上一轮缺口审计的逐项重分类

| 上一轮缺口项 | 新分类 | 依据 |
|---|---|---|
| Performance Metrics（15 项 → 原实现 5 项） | 🟢 **RESOLVED（引擎层）** / 🟡 **PARTIALLY（部署层）** | 25 指标已实现；**未部署、未落盘** |
| Risk Metrics（MDD 明细 / 分布 / 恢复） | 🟡 **PARTIALLY_RESOLVED** | `max_drawdown_duration`/`recovery_time`/`average_drawdown`/`longest_underwater_period` 已实现；**drawdown 的 start/trough/end 三点未输出** |
| Monte Carlo | 🔴 **UNRESOLVED** | 仅占位 |
| Parameter Stability | 🔴 **UNRESOLVED** | 仅占位 |
| Walk-Forward | 🟢 **RESOLVED** | 生产可用 + A/B 证明未破坏 |
| WFE | 🟢 **RESOLVED（生产）** / 🟡 **PARTIAL（消费侧接线）** | `wfe.py` 提供 `wfe_distribution`/`wfe_status_counts`，但 WFO 产物未接线 |
| Multiple Testing | 🔴 **UNRESOLVED** | 仅占位 |
| Trial Count | 🔴 **UNRESOLVED** + 🆕 **NEW_RISK** | 见 §14 |
| DSR | 🔴 **UNRESOLVED** | 占位 + 依赖缺失 |
| Regime Analysis | 🔴 **UNRESOLVED** | 仅占位 |
| Stress Testing | 🔴 **UNRESOLVED** | 仅占位；FT 滑点缺陷仍在 |
| Concentration | 🔴 **UNRESOLVED** | 仅占位（输入已具备） |
| Risk of Ruin | 🔴 **UNRESOLVED** | 仅占位 |
| Reproducibility | 🟡 **PARTIALLY_RESOLVED** | `code_version` 方案落地但未写入产物；复现比对仍单指标 |
| Report Generation | 🔴 **UNRESOLVED** | 无生成器 |
| Evaluation Status 枚举 | 🟢 **RESOLVED** | 7 态 + 批准轴 + 36 理由码（**但 11 个无测试**，§13.2） |
| Output Contract §42 | 🟡 **PARTIALLY_RESOLVED** | 契约已实现（~60 键）且可校验；**但无任何产物符合它** |
| Failure Condition 数组 | 🟢 **RESOLVED（结构）** / 🟡 **PARTIAL（真实覆盖）** | 9 项全在，4 项有判定，5 项 `NOT_PERFORMED`；`BACKTEST_FAILED` 死码 |
| OOS 锁（声明式） | 🟡 **PARTIALLY_RESOLVED** | 门实现了，**但零采纳 → 实际仍未强制** |
| IS_Validate 无消费者 | 🔴 **UNRESOLVED** | 至今无任何评估逻辑读取 IS_Validate（`grep` 仅命中边界约束与名称映射） |
| Tests（原先不存在） | 🟢 **RESOLVED（结构）** / 🟡 **PARTIAL（真实覆盖）** | 252 用例，但见 §13 |
| Report Integration | 🔴 **UNRESOLVED** | — |
| `statsmodels` / `deflated_sharpe` 缺失 | 🔴 **UNRESOLVED** | 环境变更，需授权 |

### 12.3 本轮新增风险（NEW_RISK）

| # | 新风险 | 严重度 |
|---|---|---|
| NR-1 | **评估包零生产消费者**：无 CLI、无 import ⇒ 契约无法作用于真实数据 | 🔴 高 |
| NR-2 | **两份状态词汇表**（`status.py` 枚举 vs `walk_forward.py` 局部字符串），无单一真相源、无漂移检测 | 🟡 中 |
| NR-3 | **CSV 的 NaN/None 不可区分**（项目自证）⇒ NaN 契约在生产读取路径上失效 | 🔴 高 |
| NR-4 | **OOS 从未被台账记录**，但 `verify_isolation` 每次执行都重算 OOS ⇒ 「OOS 只评估一次」不可审计 | 🟡 中 |
| NR-5 | **失败会使 `is_trials.csv` 列集合改变** ⇒ 成功/失败运行的产物 schema 不稳定 | 🟡 中 |
| NR-6 | **8 个支撑指标零测试**，其中 `skewness`/`kurtosis` 是 DSR 的必需输入 | 🟡 中 |
| NR-7 | **11/36 理由码无任何断言**，含生产会产生的 `INSUFFICIENT_TRADES` / `ZERO_DENOMINATOR` / `MISSING_TRADES_TABLE` 等 | 🟡 中 |
| NR-8 | `contracts.py:421` 使用 `float("nan")` 作哨兵（无契约违反，但与红线风格冲突） | 🟢 低 |
| NR-9 | `search_space.yaml` **仍无任何脚本消费**（上一轮已记录，Phase 1 未处理） | 🟢 低 |
| NR-10 | `BACKTEST_FAILED` 为死码 ⇒ 契约宣称的受控失败码中有不可达项 | 🟡 中 |

---

## 13. Critical Coverage Gaps

> 前提：**252 passed ≠ 评价系统已完成。** 以下按「测试数量多但关键逻辑未覆盖」逐条给出。

### 13.1 CG-1（最严重）验收层 78% 为静态源码检查

`test_acceptance_criteria.py`：23 个函数中 **18 个**通过 `read_text()` / `inspect.getsource()` /
`subprocess` 断言**源码文本**，而非行为。例：

- `test_A02_metric_calculation_is_independent_of_vectorbt` — 检查 `metrics.py` 源码不含 `import vectorbt`
  （行为证据在 `test_metrics_module_does_not_import_vectorbt`，那条是好的）
- `test_A11_annualization_is_explicitly_365_days` — 断言源码含 `"YEAR_DAYS: int = 365"` 字符串
- `test_A16_A17_historical_ledger_unchanged` / `test_A19` / `test_A20` / `test_A21` / `test_A26` — 哈希/字符串比对

**最典型的危害示例（见 §10.2b）**：验收入口 `test_A10_oos_cannot_influence_research`
由「函数会抛异常 + 源码含 `load_close` 字符串 + `engine.py` 不含该字符串」三条**文本/局部断言**构成，
**全部通过**，而**真实 OOS 读取路径全程无门控**。
即：**该验收项的绿色状态不携带任何关于真实保护力的信息。**

**风险**：源码文本断言可被「无害改写」击穿（改注释、重命名变量即失败），
同时对**真正的行为回归毫无防御力**（例如把 `metrics.sharpe` 换成一个恒返回 1.0 的实现，
只要不出现禁用字符串，多数验收项照旧通过）。

### 13.2 CG-2 8 个支撑指标完全无断言

`downside_deviation` / `average_drawdown` / `longest_underwater_period` /
`skewness` / `kurtosis_excess` / `kurtosis_raw` / `worst_period_return` / `best_period_return`
在 `tests/` 中出现次数 **均为 0**。

它们**每次评估都会计算**（25 指标），但**没有任何测试**验证其数值、边界（零波动、单点、无负收益）
或存在性。而 `skewness` / `kurtosis` 恰是 **DSR 的必要输入**（设计 §3.2 明确要求 "Phase 1 须先产出 skewness / kurtosis"）。
⇒ **DSR 的输入数据既无产物、也无测试。**

### 13.3 CG-3 部分指标测试为「定义复述」而非独立推导

设计承诺 `tests/fixtures/reference_values.json`（**手工推导的参考值**）—— **未创建**。
逐项统计（本审计自动分类）：

| 类别 | 数量 | 例子 |
|---|---|---|
| **手工推导字面量**（有独立判别力） | **13 / 17** | `total_return`（`10230/10000-1`）、`cagr`（365 天 10000→12100 期望 0.21）、`max_drawdown`、`profit_factor`、`calmar` |
| **公式复述**（只锁定定义，不独立验证） | **3 / 17** | `annualized_return`（`mean(r)*8760`）、`sortino`、`turnover` |
| **混合** | 1 / 17 | `win_rate_average_win_average_loss` |

**裁定**：对**定义型**指标（`annualized_return`）复述公式可接受；
但**该做法使「实现对、定义也对」这一更高要求无法被判据**。
整体质量**尚可（13/17 独立）**，不构成「测试幻觉」的主要来源。

### 13.4 CG-4 零真实数据验证

`grep tests/ : read_parquet | load_close` → **共 3 处、2 个文件，且全部是源码字符串断言**
（`test_segments_and_oos.py:142` 断言 `engine.py` **不含** `load_close`；
`test_acceptance_criteria.py:136/138` 断言 `governance.py` **含**、`engine.py` **不含**）。
**没有任何测试真正读取 `data/raw/*.parquet`。**

⇒ 引擎在**真实 BTC/USDT 1h 数据**（真实缺失 bar、真实成交笔数、真实权益曲线）上的行为
**完全未经验证**。全部数值结论（含 7.1e-14 的对账）都来自 `np.random.default_rng` 合成数据。

### 13.5 CG-5 存在名不副实的测试

`test_A23_A25_all_test_tiers_exist_and_are_runnable`：名字含 `_are_runnable`，
实际只 `assert (ROOT/"tests"/tier).is_dir()` + 正则统计 `^def test_` 数量 ≥ 20。
**它不运行任何测试层级。** 这是「覆盖幻觉」的教科书式样本。

同理 `test_A18_svgresults_tsv_does_not_exist` 断言文件不存在（恒真型断言，价值低）。

### 13.6 CG-6 库函数有测试、但流程无测试

| 有测试的库能力 | 缺少的流程验证 |
|---|---|
| `OOSLedger` 只追加、拒绝重复评估 | **生产从未写入台账** ⇒ 「OOS 只评估一次」在流程上无验证 |
| `FreezeDeclaration` 完整性校验 | **生产从未构造过 `FreezeDeclaration`** ⇒ 冻结流程不可达 |
| `assert_segment_readable` 拒绝 OOS | **生产从未调用** ⇒ 门无效 |
| `write_evaluation_json` fail-closed | **无成功写入 + 回读的端到端测试** |
| `evaluate_segment` 三段独立 | 从未在真实数据上跑过三段 |

**这些测试证明「这些函数若被调用会正确工作」；它们**不**证明「流程受到保护」。**

### 13.7 CG-7 mock / 合成数据掩盖真实数据问题

- 全部 equity/returns/trades 均为合成；
- `make_trades` 按 VBT `records_readable` 的**14 列 schema** 合成 —— 这是**按实现方 schema 造夹具**，
  若真实 VBT 版本的列名/`Status` 取值变化，夹具仍「正确」，测试仍通过。
- 无任何测试覆盖「真实 parquet 读取 → 引擎」这一段（该段目前**根本不存在**，见 CG-4）。

### 13.8 Critical Coverage Gaps 汇总（按严重度）

| # | Gap | 严重度 | 影响 |
|---|---|---|---|
| CG-1 | 验收层 78% 静态源码检查 | 🔴 | 行为回归无防御；文本改写即失效 |
| CG-4 | 零真实数据验证 | 🔴 | 引擎真实表现未知 |
| CG-6 | 库有测试、流程无测试（OOS 门/台账/冻结） | 🔴 | 安全机制未被证明有效 |
| CG-2 | 8 支撑指标零断言（含 DSR 输入） | 🟡 | DSR 基础不可信 |
| CG-3 | 4/17 指标测试为定义复述 | 🟡 | 定义与实现可能同错 |
| CG-5 | 名不副实的测试 | 🟡 | 掩盖层级未运行的事实 |
| CG-7 | 合成夹具按实现方 schema 构造 | 🟢 | 实现漂移时夹具不报警 |

---

## 14. Trial Count / DSR Readiness

> 本审计**不实现 DSR**，仅做架构审计。

### 14.1 九个问题逐条回答

**1. 当前项目在哪里记录 Trial Count？**

三处，且**没有一处在语义上是 Trial Count**：

| 位置 | 内容 | 问题 |
|---|---|---|
| `experiments/walk_forward_{rolling,expanding}_is_trials.csv` | 每方法 **210 行**（6 窗 × 35 组合），含 `eligible` 列 | **文件名按方法固定 ⇒ 每次运行覆盖**；**无 `experiment_id`** |
| `experiments/walk_forward_*.json` → `n_param_combos` | `35`（配置网格大小） | 只是**配置量**，非执行量 |
| `results.tsv` | 5 行 × 18 列，含 `n_windows`、`oos_sharpe_mean`、`wfe_mean` 等聚合 | **无任何 trial 数量列** |

**2. 是否能保证 unsuccessful trials 被计入？**

⚠️ **代码层面能，当前运行中不适用。**
写入逻辑 `walk_forward.py:1036` 会落盘**全部** `trial_rows`（含 `eligible=False`），
这确实是本项目的强项。**但实测当前产物 `eligible` 全部为 `True`（210/210）**
⇒ **「失败 trial 被保留」这一能力从未在真实运行中被触发过**（无观测证据）。

**3. 是否存在「只记录最终策略」的情况？**

❌ **不存在**（这一点做得好）。`is_trials.csv` 保留全网格 210 行，不是只留最优。

**4. 是否存在多个 Agent / 多次搜索导致 trial history 丢失？**

🔴 **是。这是确定的结构性缺陷。**
`walk_forward.py:1036–1037`：
```python
trials_path = outdir / f"walk_forward_{method}_is_trials.csv"
pd.DataFrame(trial_rows).to_csv(trials_path, ...)
```
文件名**只取决于 `method`**。因此：
- 第二次以 `--method rolling` 运行 → **覆盖**第一次的全部 210 行；
- `results.tsv` 的 **2 条** rolling 记录（`EXP-20260922-01-rolling`、`EXP-20260922-03-rolling-repair`）**只对应最后一份 trial 文件**；
- `EXP-20260922-01-rolling` 的 trial 历史**已不可恢复**；
- 多 Agent / 多次搜索**必然互相销毁历史**。

**5. `results.tsv` 是否足以作为 Trial Count authority？**

🔴 **不足够。** 它记录的是**每实验的聚合量**（`n_windows`、`oos_sharpe_mean`、`wfe_mean`、
`oos_positive_ratio`、`leakage_detected`、`status`、`notes`），
**没有 trial 级记录、没有 per-window trial 数、没有 configured/executed/valid/selected 分项**，
且**无法回填**（其对应的 trial 文件已被覆盖）。

**6. 如果不足，最小需要增加什么数据结构？**

最小可用方案（**仅描述，未实施**）：一张**只追加**的 trial 账本，至少含：

```
trial_ledger.tsv （append-only，不得覆盖）
  experiment_id        # 与 results.tsv 主键对齐
  run_id               # 同一 experiment 的多次运行
  window_id            # WF_01..WF_n
  param_hash / params  # 或 param_json
  status               # COMPLETED / FAILED / REJECTED
  eligible             # 是否通过 min_trades 等门槛
  metric_status_json   # 逐指标状态（承接三元组契约）
  code_version
  data_version
  config_version
  logged_at_utc
```

关键设计约束（均为当前缺失）：
- **只追加**（`results.tsv` 已是 append-only，可复用其 `log_result.py` 机制）；
- **键必须含 `experiment_id`**（当前 `is_trials.csv` 完全没有）；
- **必须区分 uncertain→failed 与 rejected-by-threshold**（当前只有单个 `eligible` 布尔）；
- **必须记录 `configured` 与 `executed` 两个量**（当前只有 `n_param_combos`=配置量）。

**7. DSR 未来需要哪些输入？**

| DSR 输入 | 说明 |
|---|---|
| 观测 Sharpe `SR` | 待检验策略的 Sharpe |
| **试验次数 `N`** | 全部**已尝试**的独立配置数（多重检验的分母） |
| Sharpe 的**横截面方差** `Var(SR_n)` | 试验间离散度 |
| 收益序列**偏度** `γ3` | 非正态修正项 |
| 收益序列**峰度** `γ4` | 非正态修正项 |
| 观测数 `T` | 样本长度 |
| 基准/零假设 Sharpe `SR_0` | 通常 0 |
| **有效独立试验数** | 需处理试验间相关性（多由试验相关矩阵估计） |

**8. 哪些输入当前已经存在？**

| 输入 | 是否可得 | 来源 |
|---|---|---|
| `SR`（逐窗/逐 trial） | ✅ | `is_trials.csv:sharpe`（210 个，实测 mean `-0.649`、std `1.159`） |
| **Sharpe 横截面方差** | ✅ **可推导** | 同上 `std=1.1587` ⇒ `Var≈1.343` |
| 偏度 / 峰度 | 🟡 **引擎可算，产物无** | `metrics.skewness` / `kurtosis_*` 在 payload 中存在（实测 `-0.0273` / `0.2199` / `3.2199`），**但不存在于任何 WFO 产物** |
| `T`（观测数） | ✅ | 由窗口长度与 timeframe 可得 |
| 收益序列 | ✅ | 可由 `load_close` + `slice_range` 重算（**但这是被门控缺失的路径**） |

**9. 哪些输入缺失？**

| 缺失 | 阻断程度 |
|---|---|
| 🔴 **试验次数 `N` 的权威值** | **致命** —— DSR 的核心就是「N 是多少」。被覆盖的 trial 历史 + 无 `experiment_id` ⇒ 无法给出可信 N |
| 🔴 **`Var(SR_n)` 的可信版本** | 当前只能从**最后一次**运行的 210 个 trial 估计；跨实验的 trial 池已丢失 |
| 🔴 **有效独立试验数** | 需要 trial 参数相关性，当前无数据结构承载 |
| 🟡 **偏度/峰度的产物化** | 引擎有，产物无；需接线 |
| 🟡 **基准 Sharpe / 对比基线** | 未定义 |
| 🔴 **`deflated_sharpe` / `statsmodels`** | 未安装 |

### 14.2 判定

```
Trial Count Authority:  ABSENT
DSR Readiness:          NOT_READY（2 项致命缺失 + 2 项依赖缺失）
```

**关于 `results.tsv` 的补充**：按授权 Q8 它**不得修改**（且现为 18 列 vs 契约 §12.1 的 9 列，
该冲突仍未裁定）。因此 trial 账本**不能复用 `results.tsv` 的表结构**，
只能是**新增的独立只追加文件**——这不需要改动 `results.tsv`，与 Q8 无冲突。

---

## 15. Phase 2 Dependency Graph

```
                    ┌──────────────────────────────────────────────┐
   [P0] OOS gate 强制化 ────┐                                        │
        （门接入 utils 取数咽喉 / 或新增唯一取数入口）                  │
                             ├──► 正式研究的前置条件                   │
   [P0] Trial Ledger ────────┤     （可信 N、可审计 OOS 次数）          │
        （append-only + experiment_id）                              │
                             │                                        │
   [P0] 指标权威部署 ─────────┘                                        │
        （evaluate.py CLI + run_backtest 委托引擎）                     │
                             │                                        │
                             ▼                                        │
                  ┌──────────────────────┐                            │
                  │  可信评估基础（P0）    │                            │
                  └──────────┬───────────┘                            │
                             │                                        │
        ┌────────────────────┼────────────────────┐                   │
        ▼                    ▼                    ▼                   │
  ┌───────────┐      ┌──────────────┐     ┌──────────────┐           │
  │ P1 统计层  │      │ P1 稳健性层   │     │ P1 三段评估   │           │
  │ Trial Count│      │ Monte Carlo  │     │ IS_Validate  │           │
  │ Multiple   │      │ Param Stab.  │     │ 消费者       │           │
  │  Testing   │      │ Cost Sens.   │     │ 三段对比     │           │
  │ DSR        │      └──────┬───────┘     └──────┬───────┘           │
  └─────┬─────┘             │                    │                   │
        │                   │                    │                   │
        │  DSR 输入依赖：     │                    │                   │
        │  · N ◄── Trial Ledger                    │                   │
        │  · skew/kurt ◄── 支撑指标产物化 ───────────┘                   │
        │  · Var(SR_n) ◄── Trial Ledger                                │
        │                                                              │
        ▼                                                              │
  ┌────────────────┐                                                   │
  │ P2 诊断层       │                                                   │
  │ Regime / Stress│                                                   │
  │ Concentration  │                                                   │
  │ Risk of Ruin   │                                                   │
  │ Equity 诊断    │                                                   │
  └───────┬────────┘                                                   │
          │                                                            │
          ▼                                                            │
  ┌────────────────┐                                                   │
  │ P3 呈现层       │                                                   │
  │ Report Generator│ ◄──────────────────────────────────────────────┘
  │ 可视化增强      │      （报告生成依赖所有上游产出结构化产物）
  └────────────────┘
```

**关键依赖链（必须按序）**：

1. `Trial Ledger` **必须先于** `Trial Count` → `Multiple Testing` → `DSR`。
   **没有只追加、带 `experiment_id` 的账本，统计层无从下手。**
2. `OOS gate 强制化` **必须先于**任何「正式研究」。否则研究结论的合法性无保障。
3. `支撑指标产物化`（skew/kurt）**必须先于** `DSR`。
4. `IS_Validate 消费者` **必须先于**「FROZEN_EVALUATION 解锁前提」的实现
   （协议要求「先过 IS_Validate 再解锁 OOS」，而 IS_Validate 至今无任何消费者）。
5. `Report Generator` 依赖上游全部结构化产物存在 —— 当前**一个都没有落盘**。

---

## 16. P0 / P1 / P2 / P3 Classification

> **本表沿用任务书给定的分类框架，未擅自改动任何既有条目的归类。**
> 仅在表末以「建议调整（附理由，未执行）」形式提出意见，**不执行**。

### P0 — 阻止可信研究

| 项 | 状态 | 审计判定 |
|---|---|---|
| **OOS code-level enforcement** | 🟡 **PARTIAL** | 门存在但**零采纳**；`utils.load_close`/`slice_range` 无门控 ⇒ **仍阻断** |
| **数据泄漏** | 🟡 **PARTIAL** | OOS 泄漏有 `verify_isolation` 独立复核 ✅；`shift(1)` 防前视 ✅；**无独立 lookahead 检测器**；无 survivorship / 时间戳校验 ⚠️ |
| **指标错误** | 🟡 **PARTIAL** | 引擎指标与 VBT 对账 7.1e-14 ✅（合成数据）；**生产指标仍由 VBT 直算**、**无真实数据验证** ⚠️ |
| **成本模型错误** | 🔴 **UNRESOLVED** | FT 版本 `exchange.options.slippage` 无效 ⇒ FT 回测**无法施加滑点**（配置层不可解）；VBT vs FT Sharpe 差异主因；成本**未作为输出指标量化** |
| **starting capital** | 🟢 **RESOLVED** | 引擎侧必填 + fail-closed；生产侧用 `init_cash`；全仓库无 `equity[0]` 反推 |
| **annualization** | 🟡 **PARTIAL** | 引擎侧定义明确（365）+ agreement ✅；**生产写入方不做 agreement 校验**（B-1 未闭环） |
| **trial count integrity** | 🔴 **UNRESOLVED** | 无权威；产物被覆盖；无 `experiment_id` ⇒ **仍阻断** |

**P0 小结：7 项中 1 项已闭环（starting capital），5 项未闭环（OOS 门、成本模型、trial count、annualization、数据泄漏），1 项半闭环（指标错误 —— 引擎侧已证，部署侧未接线）。**

### P1 — 研究前必须完成

| 项 | 状态 |
|---|---|
| Monte Carlo | 🔴 未实现（仅占位） |
| Parameter Stability | 🔴 未实现（仅占位） |
| Multiple Testing | 🔴 未实现（仅占位） |
| DSR | 🔴 未实现（占位 + 依赖库缺失） |
| 完整 IS / Validation / OOS evaluation | 🟡 引擎支持三段，但 **IS_Validate 无消费者**、**三段从未在真实数据上跑过**、**无落盘** |
| Transaction Cost Sensitivity | 🔴 未实现（仅占位） |

### P2 — 正式研究前应该完成

Regime Analysis 🔴 / Stress Testing 🔴 / Concentration 🔴 / Risk of Ruin 🔴 / Equity Curve diagnostics 🟡（引擎有 equity 输入，无落盘与 rolling 诊断）。

### P3 — 后续增强

visualization enhancement / report presentation enhancement / additional diagnostics —— 均未开始（Report Generator 代码不存在）。

### 建议调整（**仅陈述理由，不执行**）

| 项 | 现分类 | 建议 | 理由 |
|---|---|---|---|
| **Trial Ledger（只追加账本）** | （不在给定框架内） | 应显式列为 **P0** | 它是 `Trial Count` / `Multiple Testing` / `DSR` 三项 P1 的共同前置；没有它，三项都无法可信实施。给定框架把 `trial count integrity` 列为 P0，但**未单列「账本」这一前置数据结构**。 |
| **`scripts/evaluate.py` CLI（引擎生产入口）** | （不在给定框架内） | 应显式列为 **P0 或 P1** | 无入口 ⇒ 契约无法作用于真实数据 ⇒ 「指标错误」「annualization」等 P0 项**无法被真正验证**。 |
| **支撑指标产物化（skew/kurt）** | （不在给定框架内） | 应显式列为 **P1** | 设计 §3.2 已将其定为 DSR 的前置；当前**既无产物也无测试**。 |

> 上述为**审计意见**，分类框架的**最终决定权在用户**。本审计**未修改任何代码或配置**。

---

## 17. Blocking Issues

**以下为阻断正式研究的问题（按严重度排序）：**

| # | 阻断项 | 证据 | 影响 |
|---|---|---|---|
| **B1** | **OOS 门未强制**（零生产采纳） | `governance.load_segment_series` 在 `scripts/` 中**零调用**；`utils.load_close`/`slice_range` 不读 lock；验收项 `test_A10` 虽绿但只做文本/局部断言（§10.2b） | 研究阶段可无告警读取 OOS ⇒ 研究结论合法性无保障 |
| **B2** | **指标权威未部署** | `walk_forward.py:181/183/200/207/217` 全部由 VBT 直算；评估包零 import | 「单一权威」未达成；规范引擎的 25 指标未进入任何产物 |
| **B3** | **Trial Count 无权威且历史被覆盖** | `is_trials.csv` 固定文件名覆盖；无 `experiment_id`；`experiments/*.json` `experiment_id=None`；`results.tsv` 无 trial 数 | DSR / Multiple Testing 缺失可信 N ⇒ 统计层不可实施 |
| **B4** | **无生产入口** | 设计 §19.1 要求 `scripts/evaluate.py`，**未交付** | 契约无法应用于真实数据；P0 的「指标错误」「年化」无法被真正验证 |
| **B5** | **零真实数据验证** | `tests/` 无任何 `read_parquet`/`load_close` 的真实调用 | 引擎真实表现未知；全部数值结论仅成立于合成数据 |
| **B6** | **NaN 契约在 CSV 路径失效** | 项目自证 `NaN` 与 `None` CSV 序列化完全相同 | 生产实际读取的 CSV 无法区分「无定义」与「NaN」 |
| **B7** | **IS_Validate 无消费者** | `grep IS_Validate scripts/` 仅命中边界约束与名称映射 | 协议要求的「先过 IS_Validate 再解锁 OOS」前提**不存在**；`FROZEN_EVALUATION` 分支不可达 |
| **B8** | **成本模型缺陷未解** | FT `exchange.options.slippage` 无效（代码级确认） | FT 侧回测无滑点；跨引擎口径不可比 |

---

## 18. Non-Blocking Issues

| # | 项 | 说明 |
|---|---|---|
| N1 | 两份状态词汇表 | `status.py` 枚举 vs `walk_forward.py` 局部字符串常量；字符串兼容但无导入关系、无漂移检测 |
| N2 | `ReasonCode.BACKTEST_FAILED` 死码 | 定义存在、I4 白名单允许，但无生产产生者、无测试触发 |
| N3 | 8 个支撑指标零断言 | 每次计算，从不被验证 |
| N4 | 11/36 理由码零断言 | 含生产会产生的 `INSUFFICIENT_TRADES`/`ZERO_DENOMINATOR`/`MISSING_TRADES_TABLE`/`NON_POSITIVE_EQUITY` 等 |
| N5 | 验收层 78% 静态检查 | 行为回归无防御 |
| N6 | `test_A23_A25_..._are_runnable` 名不副实 | 只检查目录存在，不运行层级 |
| N7 | `test_A18_svgresults_tsv_does_not_exist` 恒真 | 低价值断言 |
| N8 | `contracts.py:421` 用 `float("nan")` 作哨兵 | 无契约违反，但与项目红线的代码风格冲突 |
| N9 | `search_space.yaml` 仍无消费者 | 上一轮已记录，Phase 1 未处理 |
| N10 | OOS 从未被台账记录 | `verify_isolation` 每次执行重算 OOS ⇒ 「只评估一次」不可审计 |
| N11 | 失败会改变 `is_trials.csv` 列集合 | 成功/失败运行产物 schema 不一致 |
| N12 | `annualization` 一致性靠 VBT 默认值巧合 | 项目未显式传 `year_freq='365 days'` |
| N13 | `results.tsv` 表头冲突未裁定 | 18 列 vs 契约 §12.1 的 9 列（含 `dsr`）；按 Q8 不得改 |
| N14 | `deflated_sharpe` / `statsmodels` 未安装 | 环境变更需另行授权 |
| N15 | drawdown 缺 start/trough/end 三点 | 有 duration/recovery，但无角度/幅度细分明细 |

---

## 19. Phase 2 Preconditions

**在开始任何 Phase 2 工作之前，必须满足的前置条件（均为审计结论，非实施）：**

### 19.1 硬前置（P0，缺一不可）

| # | 前置条件 | 验收方式 |
|---|---|---|
| **P2-1** | **OOS 门成为路径上的强制**：把相位门接入**唯一取数咽喉**（`utils.load_close`/`slice_range` 或新的唯一入口），使任何读取 OOS 的行为必须过门；或在代码层保证不存在旁路。 | 存在一个**可执行**的负例：研究相位读 OOS **必然抛错**，且该负例在 CI 中运行 |
| **P2-2** | **Trial Ledger 落地**：只追加、含 `experiment_id`、区分 configured/executed/valid/selected/failed/rejected、记录逐指标状态；`is_trials.csv` 不再作为唯一载体。 | ledger 在两次连续运行后**行数单调增加**，且能回填历史 experiment 的 N |
| **P2-3** | **指标权威部署**：交付 `scripts/evaluate.py`（或等价入口），并完成 `run_backtest` → 引擎委托（或明确、有证据地记录「不委托」的裁定与代价） | 至少一份**真实数据**的评估产物落盘，且其数值与引擎单测口径一致 |
| **P2-4** | **真实数据端到端验证**：至少一个测试/流程用 `data/raw` 真实 parquet 跑通 `load → slice → evaluate → 落盘 → 回读` | 该验证存在且可重跑 |
| **P2-5** | **NaN 契约覆盖生产读取路径**：为 CSV 引入显式状态列，或停止以 CSV 作为失败状态的载体；确保 `None` 与 `NaN` 在产物层不可混淆 | 存在断言：失败指标在产物层可被区分 |
| **P2-6** | **IS_Validate 有消费者**：实现「先过 IS_Validate 才解锁 OOS」的前提条件 | `FROZEN_EVALUATION` 分支可达并有验证 |

### 19.2 软前置（应在 P1 之前完成）

| # | 条件 |
|---|---|
| S-1 | 统一状态词汇表（生产写入方引用契约枚举，而非局部字符串） |
| S-2 | 支撑指标产物化（`skewness` / `kurtosis` 进入产物，以供给 DSR） |
| S-3 | 补齐 11 个未覆盖理由码与 8 个未覆盖指标的行为测试 |
| S-4 | 生产路径显式传 VBT `year_freq`，并在 WFO 产物中做一次 agreement 校验 |
| S-5 | 裁定 `results.tsv` 表头冲突、`search_space.yaml` 去留、`Risk of Ruin` 是否适用 |

### 19.3 环境前置

| # | 条件 |
|---|---|
| E-1 | 安装 `deflated_sharpe` 与 `statsmodels`（**需用户授权环境变更**） |
| E-2 | 决定是否修复 Freqtrade 滑点缺口（或正式声明「FT 仅作交叉参考、不作权威」） |

---

## 20. Final Audit Conclusion

### 20.1 判定

```
Phase 1: CONDITIONAL PASS
```

**不是 PASS**：因为 Phase 1 的三项运行期目标（唯一指标权威、强制 OOS 门、生产输出无静默 NaN）
**均未在实际管道中达成**，且存在 8 项阻断正式研究的问题（§17）。

**不是 FAIL**：因为交付物本身质量达标 —— 契约严密、指标与 VBT 对账到 `7.1e-14`、
静默 NaN 有真正的三层闸门、历史层不编造、A/B 回归证明过程**非空转**且改动**确实限于失败路径**、
未改动资产逐位未变。**代码是对的；问题是它还没接上线。**

### 20.2 「四件事不能混为一谈」的逐项裁定

| 层次 | Phase 1 达成度 | 说明 |
|---|---|---|
| **代码已经实现** | 🟢 **达成（25 指标 / 11 模块 / 契约完整）** | 但缺 `evaluate.py`、缺 `run_backtest` 委托 |
| **测试已经覆盖** | 🟡 **部分达成** | 指标单元层质量好（13/17 手工推导）；**验收层 78% 静态**、8 指标零断言、11 理由码零断言 |
| **真实数据已经验证** | 🔴 **未达成** | **零** 真实 parquet 验证 |
| **正式研究已经证明** | 🔴 **未达成（且当前不可能达成）** | 无 CLI、无落盘、OOS 门无强制、Trial Count 无权威 |

### 20.3 与上一轮审计的关系

上一轮（Phase 1 前）判定「**唯一的指标计算实现是 `walk_forward.py` 的 5 个字段**，
`scripts/` 中不存在任何 evaluation/metrics 模块」。
本轮该结论**已改变**：25 个指标实现已存在 —— **但生产路径仍在用那 5 个 VBT 字段**。
即：**问题的形状从「没有引擎」变成了「有引擎但没接线」。**

### 20.4 最终建议

**唯一建议的下一步：**

```
等待用户授权 Phase 2
```

在此之前，**不建议**开始任何 Phase 2 能力实施（Monte Carlo / DSR / 参数稳定性 / 多重检验 /
Regime / Stress / Concentration / Risk of Ruin / 自主发现），
因为其共同前置（可信 OOS 边界、Trial 账本、部署的指标权威）**尚未成立**。

若要开始 Phase 2，建议的**顺序**是：
**先 P0 接线（B1–B4）→ 再真实数据验证（B5）→ 再 P1 统计层**。
**在 B1–B5 解决前，任何统计层结论都建立在不可信的基础上。**

---

## 附录 A：本审计执行的验证命令（全部为 verification only）

| 目的 | 命令 |
|---|---|
| 测试权威计数 | `./vbt/.venv/Scripts/python.exe -m pytest --junitxml=/tmp/res.xml -q` → 252 / 0 / 0 / 0 |
| 按标记计数 | `-m unit/integration/oos/regression/acceptance` → 122 / 75 / 10 / 30 / 25 |
| 隔离复核 | `python scripts/verify_isolation.py` → 2×6 全 PASS，退出码 0 |
| WFO 自检 | `python scripts/walk_forward.py --self-test` → ALL PASS |
| A/B 判定 | `python reports/evaluation/regression/compare_ab.py` → PASS |
| A/B 非空转核验 | `diff _pristine_walk_forward.py scripts/walk_forward.py` → 134 行差异，限于失败路径 |
| 生产消费者扫描 | `grep -rn "quantlab.evaluation" scripts/ --include=*.py` → **仅包内 + 注释** |
| 门采纳扫描 | `grep -rn "load_segment_series\|assert_segment_readable\|read_allowed_in_phase" scripts/` → **仅 re-export** |
| 初始资金扫描 | `grep -rn "iloc\[0\]\|equity\[0\]" scripts/` → 无资金来源用法 |
| 年化行为实测 | VBT `sharpe_ratio()` vs `mean/std×√8760` 在 6 种索引形态下的 agreement |
| 覆盖度静态分析 | AST/regex 统计静态断言占比、理由码/指标/状态断言覆盖 |
| DSR 输入可得性 | 扫描 WFO 产物与 engine payload 中的指标集合 |

## 附录 B：本审计**未**做的事

- ❌ 未修改任何源码、配置、策略、数据
- ❌ 未修改 `results.tsv` / `svgresults.tsv` / `search_space.yaml`
- ❌ 未运行正式策略研究
- ❌ 未进入 OOS 做研究
- ❌ 未实施任何 Phase 2 能力
- ❌ 未创建策略、未做策略优化
- ❌ 未修改正式实验结果
- ❌ 未判定 `Risk of Ruin` 等「when appropriate」项是否适用（留待用户裁定）
- ❌ 未裁定 `results.tsv` 表头冲突、`search_space.yaml` 去留（留待用户裁定）
