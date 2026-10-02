# Evaluation Engine — Phase 1 Implementation Design

**Status:** DESIGN ONLY — NOT AUTHORIZED FOR IMPLEMENTATION  
**Role:** Evaluation Engine Architect  
**Date:** 2026-09-22  
**Parent Contract:** `knowledge/strategy-evaluation.md`（Evaluation Contract）  
**Parent Protocol:** `knowledge/quant-protocol.md`（最高优先级）  
**Upstream Audit:** `reports/evaluation-implementation-gap-audit.md`  
**Upstream Diagnostic:** `reports/PIPELINE_SMOKE_TEST_REPORT_v2.md` §11

> **本文件是设计，不是实现。**
> 本文件未修改任何源码 / 配置 / 实验记录 / `results.tsv` / 策略代码 / 研究日期 / OOS 边界。
> 未运行任何新实验，未计算任何新的研究结果，未读取 OOS。
> 实施须另行显式授权。

---

## 0. 启动确认（协议 §0.3）

| 项 | 内容 |
|---|---|
| 协议版本 | `knowledge/quant-protocol.md` v1.1；子契约 `strategy-evaluation.md`、`data-pool.md`、`autonomous-discovery.md` |
| Experiment ID | **N/A —— 本任务不产生实验**（设计与研究实验分离，协议 §54） |
| 研究假设 | **N/A —— 本任务不提出策略假设** |
| 引擎选择 | **不适用**。本设计定义的是**引擎无关**的评估层；VBT 为当前唯一回测数据源，Freqtrade 为执行层（Decision A） |
| 是否触碰 OOS | **否**。仅设计 OOS 访问边界，未读取任何 OOS 数据 |
| 已知风险 | ① `run_backtest()` 静默 NaN 已违反协议 §5 / Rule 11；② `annualization_factor` 语义此前未定义（本设计 §5.4 已实测厘清）；③ 项目**非 git 仓库**，`code_version` 无现成来源 |

---

## 1. Executive Summary

### 1.1 一句话

> 设计**最小安全的 Evaluation Engine Phase 1**：把「回测产物」转换为「标准化、可机读、
> 带显式状态、可被 WFO 与未来 Monte Carlo/DSR/报告复用的评估结果」，
> **不改变策略逻辑、回测引擎、WFO 引擎、数据版本、既有研究结论与历史实验记录**。

### 1.2 五个核心设计判断

| # | 判断 | 依据 |
|---|---|---|
| **J1** | 指标计算必须**脱离 VectorBT**，成为纯 pandas/numpy 的**唯一权威实现**，VBT 数值降为**对账基准** | Audit §4「`run_backtest()` 是唯一指标入口且零测试覆盖」；契约要求「ONE canonical implementation」 |
| **J2** | 每个指标输出必须是 **`{value, status, reason}` 三元组**，`NaN` 一律非法 | 协议 §5 / Rule 11；Audit §22.1 已定位 3 处静默 NaN |
| **J3** | **数据契约必须显式携带 `starting_capital`**，禁止从 `equity[0]` 反推 | 实测：`eq.iloc[0] = 9985.02 ≠ init_cash = 10000`，两者给出的 total_return 相差 0.57% |
| **J4** | OOS 边界是 **`RESEARCH` / `FROZEN_EVALUATION` 两相门**，**不是**一刀封锁 | Decision D；`data/processed/OOS/segment_manifest.json` **已存在** `read_allowed_research_phase:false` + `lock` 声明，只缺消费者 |
| **J5** | Phase 1 **只做加法**：新增 `scripts/quantlab/evaluation/` 子包；对 `walk_forward.py` 的改动**唯一处**是「失败路径」`NaN → null + status`，成功路径逐位不变 | 验收要求「existing WFO numerical behavior remains unchanged」 |

### 1.3 交付物边界

```
Phase 1 交付                        Phase 1 明确不交付
────────────────────────────        ────────────────────────────
Evaluation Data Contract            Monte Carlo
Evaluation Status Contract          Parameter Stability
Core Metric Engine (17 指标)         DSR / Trial Count 治理
evaluate_segment() 三段评估          Regime / Stress / Concentration
Evaluation Output Contract          Equity Curve 滚动分析
schema versioning                   报告生成器
WFO / WFE 集成消费                   自主策略发现
Historical Compatibility Adapter
tests/ 基础设施
```

### 1.4 预期成果（可度量）

| 层 | 当前（Audit §30.2） | Phase 1 完成后 |
|---|---|---|
| 绩效指标 | 🔴 5/15 | 🟢 15/15 + 方法论文档化 |
| 风险指标 | 🔴 1/11 | 🟡 7/11（MDD 全套 + Vol + Downside + Worst Period） |
| 输出契约 §42 | 🔴 ≈15% | 🟡 ≈45%（42.1/42.2/42.3/42.6 完整；42.4/42.5/42.7 留空但**带显式状态**） |
| 静默 NaN | 🔴 存在 3 处 | 🟢 0 处（`json.dump(allow_nan=False)` 硬约束） |
| IS_Validate | 🔴 无消费者 | 🟢 可独立评估 |
| OOS 门 | 🔴 声明式 | 🟡 可执行两相门 + 冻结声明 + 评估计数台账 |
| tests/ | 🔴 不存在 | 🟢 `unit/ integration/ acceptance/` 三目录 |

---

## 2. Current Baseline

### 2.1 已核实的仓库事实（本设计的前提）

| 事实 | 证据 |
|---|---|
| `scripts/` 无 evaluation/metrics/robustness 模块；无 `tests/` 目录；无 pytest/pyproject | `ls` / `grep`（Audit §25） |
| `walk_forward.py:151-199 run_backtest()` 只返回 5 个指标 | 代码阅读 |
| 3 处静默 NaN（`sharpe` / `max_dd` / `win_rate`） | `walk_forward.py:178-191` |
| `is_trials.csv` 异常分支写 `sharpe: NaN` 等 | `walk_forward.py:428-431` |
| WFE 逐窗 + 5 个聚合标量已存在；**无 `wfe_distribution` / `wfe_status_counts` 结构** | `walk_forward.py:799-820` |
| `IS_Validate` 段无任何代码消费者 | `grep -rn "is_validate" scripts/` → 仅 `utils.SPLIT_SEGMENT_ALIASES` |
| `read_allowed_research_phase` / `lock` **无代码读取** | `grep -rn "read_allowed_research_phase\|research_phase" scripts/ configs/` → **0 命中** |
| **项目非 git 仓库** | `git rev-parse --short HEAD` → `fatal: not a git repository` |
| 依赖：scipy 1.18.1 已装；`statsmodels` / `deflated_sharpe` **未装** | `importlib` 探测 |
| `results.tsv` 18 列，**已冻结**（Decision B） | Decision B |
| `run_backtest` 是**唯一**指标计算入口 | Audit §25.4 |

### 2.2 本设计新做的实测（决定契约形态的关键证据）

以下为本设计过程中**新执行**的读取型验证（无副作用、未写任何文件）：

**(a) VectorBT Sharpe 年化口径 —— 实测钉死**

| freq | VBT 隐含年化因子（ddof=1） | `utils.annualization_factor(tf)` |
|---|---|---|
| `1h` | **8760.000** | 8760 |
| `15min` | **35040.000** | 35040 |
| `4h` | **2190.000** | 2190 |
| `1D` | **365.000** | 365 |

根因：`vbt.settings.returns['year_freq'] = '365 days'`，`annualization = year_freq / bar_freq`。
默认 `risk_free = 0.0`、`ddof = 1`；`pf.returns()` 是 **bar 频**（不是日频）。

**(b) 精确复现验证 —— 证明可直接采用 VBT 公式作为权威口径**

```
Sharpe:  manual = rets.dropna().mean() / rets.dropna().std(ddof=1) * sqrt(AF)
         vs pf.sharpe_ratio()          → 差 7.1e-14（仅浮点误差）
MDD:     manual = (equity / equity.cummax() - 1).min()
         vs pf.max_drawdown()          → 差 5.6e-16（仅浮点误差）
```

**(c) `total_return` 口径陷阱 —— 实测发现**

```
init_cash        = 10000
eq.iloc[0]       = 9985.017481269355     ← 已扣首根 K 线手续费/滑点
final/init - 1   = -0.208495899035685    ← == pf.total_return()
final/eq0  - 1   = -0.2073082471321881   ← 若从 equity[0] 反推，错 0.57%
```

→ **数据契约必须显式携带 `starting_capital`。**

**(d) 逐笔交易明细可用 —— 实测确认**

`pf.trades.records_readable`，14 列，60 笔 Closed：

```
['Exit Trade Id','Column','Size','Entry Timestamp','Avg Entry Price','Entry Fees',
 'Exit Timestamp','Avg Exit Price','Exit Fees','PnL','Return','Direction','Status','Position Id']
```

- `sum(PnL) = -2084.95899035685` **恰等于** `final - init` → **`PnL` 已扣手续费**（费用是组成部分，非可加项）。
- `Entry Fees + Exit Fees = 1031.98` → 可作 `transaction_costs` 权威来源。
- `Status ∈ {Closed, Open}` → 可区分 `closed_trades` / `open_trades`。
- `gross_profit = 849.11` / `gross_loss = -2934.07` → Profit Factor 可直接算。

**(e) 权益序列长度**

`pf.value()` / `assets()` / `cash()` / `returns()` 长度均 == bars（3000/3000）。
**无 `pf.position()`**（`AttributeError`）。

### 2.3 必须上报的**阻断级**设计问题（按要求不猜测）

> **B-1 `annualization_factor` 语义此前确有歧义，但已被本设计实测消除，现降级为「需确认的约定」。**

- **旧状态**：`utils.annualization_factor(tf)` = `bars_per_day(tf) × 365`，**被写入 WFO JSON
  但从不参与任何计算**（`grep` 仅 2 处命中：定义 + 写盘）。`run_backtest` 的 Sharpe 来自
  `pf.sharpe_ratio()`，其年化由 `freq` 参数（`close_index_freq()` 由索引推导）决定，与
  `annualization_factor` **无代码关联**。
- **实测结论**：两者**数值恰好相等**（因 VBT 也用 365 天年），但这是**约定巧合，非契约保证**。
  若索引不规则导致 `pd.infer_freq` 失败，`close_index_freq()` 会走「中位间隔」兜底
  → 可能与 `bars_per_day(tf)` 不一致，**静默产生年化口径分歧**。
- **本设计处置（不猜测，改为显式钉死）**：
  1. 年化因子**只有一个定义式**：`AF = year_freq_seconds / bar_delta_seconds`，`year_freq = 365d`；
  2. 输出**同时**记录 `annualization_factor`、`annualization_source`（`index_derived` /
     `timeframe_declared`）、`annualization_agreement`（布尔）；
  3. 两者不一致 → 该指标 `status = WARNING`，`reason = ANNUALIZATION_MISMATCH`；
  4. **实现时必须显式向 VectorBT 传 `year_freq`**，不再依赖隐式默认。
- **仍待人工确认**：365 天 vs 365.25 天。**本设计沿用项目现值 365 天**（改动会破坏历史可比性）。

---

## 3. Phase 1 Scope

### 3.1 范围内（6 个模块）

```
① Evaluation Data Contract          ← 输入契约
        ↓
② Evaluation Output Contract        ← 输出契约 + schema 版本
        ↓
③ Evaluation Status / Failure Contract
        ↓
④ IS / Validation / OOS Evaluation  ← evaluate_segment()
        ↓
⑤ Core Performance Metrics (15)     ← 唯一权威实现
        ↓
⑥ Core Risk Metrics (MDD 全套 + Vol + Downside + Worst Period)
```

### 3.2 范围外（明确后置，但**必须预留接口**）

| 后置组件 | Phase 1 必须预留的接口 |
|---|---|
| Monte Carlo | 输出契约预留 `robustness.monte_carlo` **可选块**（§9.4）；指标引擎须暴露「逐笔 PnL / bar 收益序列」供重采样 |
| Parameter Stability | 预留 `robustness.parameter_stability`；须能从 `evaluate_segment` 被**同一参数邻域多次调用**（幂等 + 无状态） |
| WFA / WFE | Phase 1 **只做消费侧**（§12）；聚合接口 `aggregate_wfe(windows)` |
| DSR | 预留 `statistical` 块；**Phase 1 须先产出 skewness / kurtosis**（`scipy.stats` 已装）以满足 DSR 输入 |
| Trial Count | 预留 `statistical.trial_count*`；**权威源未决**，Phase 1 只留字段 + `NOT_PERFORMED` |
| Regime | 输出契约预留 `robustness.regime_analysis`；评估须接受**外部提供的分档掩码** |
| Stress | 预留 `robustness.stress_test` / `cost_sensitivity` |
| Concentration | **Phase 1 已具备输入**（逐笔明细含 Timestamp/Side/PnL）→ 预留 `concentration` 块 |
| Autonomous Discovery | `evaluate_segment()` 须为**纯函数式、可被程序批量调用**，无 CLI 依赖 |

### 3.3 明确不做

- ❌ 不实现任何后置组件（即使代码量很小）
- ❌ 不新增策略族（`search_space.yaml` 的 3 族声明**保持不接入**）
- ❌ 不修改任何参数值、日期、边界
- ❌ 不接入 `results.tsv`（冻结）
- ❌ 不做报告生成器

---

## 4. Evaluation Data Contract

### 4.1 设计原则

1. **只用仓库已产出的数据**。每字段必须标注真实来源函数。
2. **不发明字段**。凡「听起来有用」但无来源者，标 `UNSOURCED` 并**不进 Phase 1 必填**。
3. 需要形状转换的，**显式标注 adapter**。

### 4.2 契约定义

契约对象：`EvaluationInput`（`contracts.py`，`@dataclass(frozen=True)`）

#### A. 时序数据（必填）

| 字段 | 类型 | 单位 | 频率 | 必填 | 来源 | 含义 | 缺失行为 |
|---|---|---|---|---|---|---|---|
| `equity` | `pd.Series[float64]` | 计价货币(USDT) | bar 频，UTC 索引 | ✅ | `pf.value()` | 每 bar 末的账户权益（已含费用与滑点） | 空/非有限 → `INVALID_INPUT` → 段 `FAILED` |
| `returns` | `pd.Series[float64]` | 小数（0.01=1%） | bar 频，UTC | ✅ | `pf.returns()` | 逐 bar 简单收益率 | 不丢弃；**NaN 计数入 `returns_dropped`** |
| `bar_delta` | `pd.Timedelta` | — | — | ✅ | 由 `equity.index` 推导（中位间隔） | 单 bar 时长，年化分母 | 无法推导 → `INSUFFICIENT_DATA` |

> **索引要求**：`DatetimeIndex`、tz-aware UTC、**严格单调递增**、`len ≥ 2`、无重复。
> 违规 → `EvaluationInputError`（不静默修复）。

#### B. 交易数据（条件必填）

| 字段 | 类型 | 单位 | 频率 | 必填 | 来源 | 含义 | 缺失行为 |
|---|---|---|---|---|---|---|---|
| `trades` | `pd.DataFrame` | 见下 | 逐笔 | ⚠️ 条件必填 | `pf.trades.records_readable` | 逐笔成交明细 | 缺失 → 全部 trade-derived 指标 `INSUFFICIENT_DATA`，段状态降为 `WARNING` |

`trades` 列契约（**14 列，逐列固定语义**）：

| 列 | 类型 | 单位 | 含义 |
|---|---|---|---|
| `Entry Timestamp` / `Exit Timestamp` | `datetime64[ns,UTC]` | — | 开/平仓时间（`Exit` 可为 NaT = 未平仓） |
| `Avg Entry Price` / `Avg Exit Price` | `float64` | USDT | 均价 |
| `Size` | `float64` | 标的数量 | 仓位规模 |
| `Entry Fees` / `Exit Fees` | `float64` | USDT | 单边费用（含滑点成本入价后的显性 fee） |
| `PnL` | `float64` | USDT | **净盈亏，已扣费用** |
| `Return` | `float64` | 小数 | 逐笔收益率 |
| `Status` | `str` | — | `Closed` / `Open` |
| `Direction` | `str` | — | `Long` / `Short`（当前恒 `Long`，`can_short=False`） |
| `Position Id` / `Exit Trade Id` | `int64` | — | 标识 |

#### C. 资金与成本（必填）

| 字段 | 类型 | 单位 | 必填 | 来源 | 含义 | 缺失行为 |
|---|---|---|---|---|---|---|
| `starting_capital` | `float64` | USDT | ✅ **关键** | `wf.init_cash` / `pf.init_cash` | 初始资金。**`total_return` 的分母** | 缺失 → 拒绝评估（不得从 `equity[0]` 反推） |
| `ending_capital` | `float64` | USDT | ✅ | `equity.iloc[-1]` | 期末权益 | — |
| `fees_rate` | `float64` | 小数（单边） | ✅ | `wf.costs.fees` | 手续费率（回显 + 审计锚） | 缺失 → `NOT_PERFORMED` 但**不阻断**（非指标） |
| `slippage_rate` | `float64` | 小数（单边） | ✅ | `wf.costs.slippage` | 滑点率（同上） | 同上 |

> ⚠️ **`starting_capital` 是本契约最重要的防御点**。实测 `equity[0] ≠ init_cash`，
> 用 `equity[0]` 作分母会让 `total_return` 静默偏 0.57%（本样本）。

#### D. 段与来源元数据（必填）

| 字段 | 类型 | 必填 | 来源 | 含义 |
|---|---|---|---|---|
| `segment` | `Segment` 枚举 | ✅ | 调用方显式传入 | `IS_Train` / `IS_Validate` / `OOS` |
| `start_date` / `end_date` | `pd.Timestamp`(UTC) | ✅ | 由 `equity.index[0]` / `[-1]` 实测 | **实测值**（非声明值），用于与声明区间一致性校验 |
| `declared_range` | `TimeRange` | ✅ | `split_config.yaml` 段 | 声明区间，用于一致性断言 |
| `timeframe` | `str` | ✅ | `wf.timeframe` | 年化因子来源 |
| `symbol` | `str` | ✅ | `wf.symbol` | 审计锚 |
| `data_version` | `str` | ✅ | `data/manifests/manifest.json` | 数据快照锁 |
| `configuration_version` | `str` | ✅ | `configs/*.yaml:config_version` | 配置锁 |

#### E. 可选字段（有真实来源，但非 Phase 1 必填）

| 字段 | 类型 | 来源 | 状态 | 说明 |
|---|---|---|---|---|
| `exposure` | `pd.Series[bool]` | 由 `trades` 的 `[Entry Timestamp, Exit Timestamp)` 区间合成 | ⚠️ `DERIVED` | **adapter 需求**：VBT 无直接 positions 序列（`pf.position()` 不存在）。用逐笔区间投影，未平仓段延伸至 `end_date` |
| `turnover` | `float64` | 由 `trades` 的 `Size × Price` 汇总 | ⚠️ `NEW_DEFINITION` | **项目无既有定义** → 见 §12 与 §24 待裁定 |
| `positions` | — | — | ❌ `UNSOURCED` | 无可用来源，**不进契约** |
| `benchmark_returns` | `pd.Series` | — | ❌ `UNSOURCED`（Phase 1） | 协议 §31 需要，但 Phase 1 不接线 |

### 4.3 Adapter 清单

| Adapter | 从 | 到 | 位置 | 说明 |
|---|---|---|---|---|
| `VbtPortfolioAdapter` | `vbt.Portfolio` | `EvaluationInput` | `adapters.py` | 唯一 VBT 耦合点；集中所有 VBT API 调用，便于未来换引擎 |
| `LegacyWfoJsonAdapter` | `walk_forward_*.json` | `LegacyEvaluationView` | `legacy.py` | 历史兼容（§11） |
| `ExposureSynthesizer` | `trades` + `end_date` | `exposure` 序列 | `adapters.py` | 显式标注为「合成量」，输出带 `derived: true` |

> **设计意图**：`metrics.py` **永不 import vectorbt**。所有 VBT 依赖收敛到 `adapters.py` 一个文件。
> 这使指标引擎可单测（用合成 fixture），也使未来接入 Freqtrade 只需新增一个 adapter。

---

## 5. Core Metric Contract

### 5.1 通用约定（对所有 17 指标生效）

| 维度 | 约定 |
|---|---|
| **收益频率** | bar 频（与 `equity.index` 一致），**非日频、非月频** |
| **年化因子** | `AF = year_freq / bar_delta`，`year_freq = 365 days`；同 §2.3 钉死 |
| **无风险利率** | `risk_free = 0.0`（与 VBT 默认一致，显式传入并记录） |
| **收益序列构造** | `ret[t] = equity[t]/equity[t-1] - 1`，**直接采用 `pf.returns()`** 以保逐位一致 |
| **缺失值处理** | `dropna()` 后计算；丢弃计数记入 `data_quality.returns_dropped`；**不插补** |
| **非有限值** | `±inf` 视为数据错误 → 该指标 `FAILED` + `reason=NON_FINITE_INPUT`。**绝不输出 inf** |
| **最小样本** | `MIN_OBS = 2`（std 需 ≥2 个观测）；不足 → `INSUFFICIENT_DATA` |
| **精度** | 全程 `float64`；**不做中间轮次舍入**；仅序列化时保留完整精度 |
| **输出** | 见 §5.3 三元组 |
| `method_version` | 每指标携带，如 `sharpe@1.0.0`，值变更时必须递增 |

### 5.2 Phase 1 指标总表（17 项）

| # | 指标（契约字段名） | 单位 | 输入 | 频率/年化 | 现值或新增 |
|---|---|---|---|---|---|
| 1 | `total_return` | 小数 | `ending_capital`, `starting_capital` | — | 已有（口径修正） |
| 2 | `cagr` | 小数 | 同上 + 实际年数 | 实际区间 | **新增** |
| 3 | `annualized_return` | 小数 | bar 收益均值 × AF | bar/AF | **新增** |
| 4 | `volatility` | 小数 | bar 收益 std(ddof=1) × √AF | bar/AF | **新增** |
| 5 | `sharpe` | 无量纲 | bar 超额收益均值 / std(ddof=1) × √AF | bar/AF | 已有（方法论文档化） |
| 6 | `sortino` | 无量纲 | bar 超额收益均值 / 下行偏差 × √AF | bar/AF | **新增** |
| 7 | `max_drawdown` | 小数（**带符号，负**） | `equity` | bar | 已有（保留符号约定） |
| 8 | `max_drawdown_duration` | 天 | `equity` | bar | **新增** |
| 9 | `recovery_time` | 天 | `equity` | bar | **新增** |
| 10 | `calmar` | 无量纲 | `cagr`, `max_drawdown` | — | **新增** |
| 11 | `profit_factor` | 无量纲 | `trades.PnL` | 逐笔 | **新增** |
| 12 | `win_rate` | 小数 | `trades.PnL` | 逐笔 | 已有（口径明确化） |
| 13 | `average_win` | USDT | `trades.PnL > 0` | 逐笔 | **新增** |
| 14 | `average_loss` | USDT | `trades.PnL < 0` | 逐笔 | **新增** |
| 15 | `trade_count` | 笔 | `trades` | 逐笔 | 已有（字段名补齐） |
| 16 | `turnover` | 无量纲（倍数） | `trades` | 逐笔 | **新增 + 需裁定定义** |
| 17 | `transaction_costs` | USDT | `Entry Fees + Exit Fees` | 逐笔 | **新增** |

补充（支撑 DSR / 契约 §13，Phase 1 顺带产出，零额外成本）：
`skewness`、`kurtosis`、`worst_period`、`downside_deviation`、`average_drawdown`。

### 5.3 指标输出形态（强制）

```python
# 每个指标统一为此形态
{
  "value":  0.2341 | None,
  "status": "COMPLETED" | "WARNING" | "NOT_PERFORMED" | "NOT_APPLICABLE"
            | "INSUFFICIENT_DATA" | "INVALIDATED" | "FAILED",
  "reason": None | "<ReasonCode>",
  "unit":   "ratio" | "days" | "USDT" | "count" | "dimensionless",
  "method_version": "sharpe@1.0.0",
  "annualization": 8760 | None,
  "n_observations": 10890 | None,     # 实际参与计算的样本数
  "derived": false                     # true = 由合成量（如 exposure）得出
}
```

**不变式（由 `validate_metric()` 强制，单测覆盖）：**

| 不变式 | 说明 |
|---|---|
| `I1` | `status == COMPLETED` ⟺ `value is not None` 且为**有限浮点** |
| `I2` | `value is None` ⟹ `status != COMPLETED` 且 `reason is not None` |
| `I3` | `status == FAILED` ⟹ `reason` 必须含异常类型 |
| `I4` | `status == INSUFFICIENT_DATA` ⟹ `reason` 必须含 `n_observations` 与阈值 |
| `I5` | **任何情况下 `value` 不得为 `NaN` / `±inf`** |
| `I6` | `unit` / `method_version` 永不为空 |

### 5.4 Sharpe Contract（逐项满足契约 §8）

| 要素 | 取值 | 证据/理由 |
|---|---|---|
| **Return Frequency** | bar 频（1h → 1h） | 实测 `pf.returns().index.freq == <Hour>` |
| **Annualization Factor** | `AF = year_freq / bar_delta`，`year_freq = 365 days` → 1h = **8760** | 实测反推 8760.000；= `utils.annualization_factor('1h')` |
| **Risk-Free Rate** | `0.0`，**显式传入并写入输出** | 实测 VBT 默认 `risk_free = 0.0` |
| **Volatility Estimator** | 样本标准差 `ddof=1`，对 **bar 收益**（`dropna` 后） | 实测复现差 7.1e-14 |
| **Missing Return Handling** | `dropna()`，**不插补**；计数上报 | 与 VBT 一致 |
| **Minimum Sample** | `n ≥ 2` | std 自由度需要 |
| **公式** | `(mean(r) − rf_bar) / std(r, ddof=1) × √AF` | 实测逐位复现 |

**边界情形：**

| 情形 | 处理 |
|---|---|
| `n < 2` | `INSUFFICIENT_DATA`，`reason=INSUFFICIENT_OBSERVATIONS`，`value=None` |
| `std == 0`（恒定权益） | `NOT_APPLICABLE`，`reason=ZERO_VOLATILITY`（**不是** `inf`，**不是** `0`） |
| 含 NaN（dropna 后仍 <2） | 同上 `INSUFFICIENT_DATA` |
| 含 `±inf` | `FAILED`，`reason=NON_FINITE_INPUT` |
| 年化不一致（§2.3） | `WARNING`，`reason=ANNUALIZATION_MISMATCH`，**仍输出 value** |

### 5.5 Sortino Contract（逐项满足契约 §9）

| 要素 | 取值 | 理由 |
|---|---|---|
| **Target / MAR** | **`0.0`（逐 bar），即年化目标 0%** | ⚠️ **项目无既有约定** → 本设计**推荐** `0.0`，**必须人工批准**（§24 Q2） |
| **Downside Deviation** | `sqrt( mean( min(r − MAR, 0)^2 ) )`，**分母为全部 n**（非仅负收益个数） | 采用下行偏差（deviation）而非下行半标准差（semi-deviation）；与协议 §9「下行标准差」相符且更常用 |
| **Annualization** | 同 Sharpe，`× √AF` | 与 Sharpe 保持同一口径便于比较（协议 §9 要求「同时报告」） |
| **Minimum Sample** | `n ≥ 2`，且**至少 1 个 `r < MAR`** | 全为正收益时下行偏差为 0 |
| **公式** | `(mean(r) − MAR) / DD × √AF` | — |

**边界情形：**

| 情形 | 处理 |
|---|---|
| 无任何 `r < MAR`（DD = 0） | `NOT_APPLICABLE`，`reason=NO_DOWNSIDE_OBSERVATIONS`，`value=None`（**不得输出 inf**） |
| `n < 2` | `INSUFFICIENT_DATA` |
| MAR 未获批准 | 仍计算（用 `0.0`）但**强制** `status=WARNING`，`reason=MAR_CONVENTION_UNRATIFIED` |

> **不静默选约定**：MAR 无论取何值，都会 ① 在设计中显式声明 ② 写入输出 `sortino_target_mar`
> ③ 列入待批准清单。这是「显式化 + 可审计」，不是「静默选择」。

### 5.6 Drawdown Contract（满足契约 §10 / 协议 §10）

| 要素 | 决策 | 理由 |
|---|---|---|
| **计算基准** | **权益曲线（计价货币），不是收益率序列** | ① 复现 VBT `max_drawdown()` 逐位一致（差 5.6e-16）② 回撤持续期/恢复期需要时间轴与运行峰值 ③ 对不规则采样良定义 |
| **公式** | `dd[t] = equity[t] / cummax(equity)[t] − 1`；`MDD = min(dd)`，**带符号（负）** | 保留符号以避免与既有产物口径冲突（历史 JSON 已存负值） |
| **Peak / Trough** | `peak = argmax` 前的峰值位置；`trough = argmin(dd)` | — |
| **Duration** | `trough − peak`（自然日）；**若样本结束仍在回撤中**，则为 `end_date − peak` 并置 `ongoing: true` | 协议 §10 要求明确 |
| **Recovery** | 首次 `equity[t] ≥ equity[peak]`（`t > trough`）的时间 | — |
| **Worst Drawdown Period** | 由 `(peak, trough, recovery)` 三元组定义的最深一次回撤区间 | 协议 §10 "Worst Drawdown Period" |

**「永不恢复」的明确定义（协议 §10 强制）**：

```python
recovery_time = {
  "value": None,
  "status": "COMPLETED",               # 计算本身成功执行
  "reason": "NOT_RECOVERED_BY_END_OF_SAMPLE",   # 明确的空值理由
  "recovered": False,
  "recovery_end": None
}
```

> 这是 §5.3 不变式 `I2` 的**受控例外**：`reason` 提供完整语义，
> 且契约 §10 明确要求「必须明确写 Not recovered by end of sample」。
> **绝不把「未恢复」静默写成 `0` 或 `null` 无理由。**

### 5.7 Trade-Level Metrics Contract（满足契约 §12）

**口径区分（实测确认 VBT 会区分）：**

| 概念 | 定义 | 来源 |
|---|---|---|
| `entries` | 开仓信号/成交次数 | `len(entries)` 或 `Status` 全量行数 |
| `exits` | 平仓信号/成交次数 | `len(exits)` |
| `closed_trades` | **已平仓**交易对数 | `trades[Status == 'Closed']` |
| `open_trades` | 期末**未平仓** | `trades[Status == 'Open']` |
| **`trade_count`（契约字段）** | **= `closed_trades`** | 与 VBT `trades.count()` 一致（实测 60 == 60） |

> **明确定义 `trade_count = closed_trades`** 并在输出中同时给出
> `entries` / `exits` / `closed_trades` / `open_trades`，使口径**不可能被误读**。

| 指标 | 公式 | 样本范围 | 边界情形 |
|---|---|---|---|
| `profit_factor` | `Σ PnL(PnL>0) / |Σ PnL(PnL<0)|` | **closed only** | 无亏损 → `NOT_APPLICABLE` + `reason=NO_LOSING_TRADES`（**不输出 inf**）；无交易 → `INSUFFICIENT_DATA` |
| `win_rate` | `count(PnL > 0) / count(PnL ≠ 0)` | **closed only** | 0 笔 → `INSUFFICIENT_DATA`；全为 0 → `INSUFFICIENT_DATA` |
| `average_win` | `mean(PnL[PnL > 0])` | **closed only** | 无盈利笔 → `NOT_APPLICABLE` |
| `average_loss` | `mean(PnL[PnL < 0])` | **closed only** | 无亏损笔 → `NOT_APPLICABLE` |
| `transaction_costs` | `Σ(Entry Fees + Exit Fees)` | all rows | 恒有值（可为 0.0，`COMPLETED`） |
| `turnover` | 见下 | — | — |

**PnL 语义警告（实测）**：`PnL` **已扣手续费**。因此
`profit_factor` 是**净口径**。设计选择：**保持净口径**（更保守、与 `total_return` 自洽），
并在输出中标注 `"pnl_basis": "net_of_fees"`，**同时**提供
`profit_factor_gross`（把 `Entry Fees + Exit Fees` 加回）作为可选对账量。

**`turnover` —— 项目无既有定义，本设计提出并经批准后实施：**

```
turnover = Σ|notional_traded| / mean(equity)
其中 notional_traded 逐笔 = Size × (Avg Entry Price + Avg Exit Price)
```
单位：**倍数（×）**。理由：可加、可比、与 `costs/notional` 直接相乘可交叉验证成本。
⚠️ **标记为 `NEW_DEFINITION`，需人工批准（§24 Q3）。**

---

## 6. Failure / Status Contract

### 6.1 状态枚举（7 个）

取自任务书 §13 的 6 个 + 契约 §5 的 `NOT_APPLICABLE`（语义不可合并）：

| 状态 | 含义 | `value` | `reason` |
|---|---|---|---|
| `COMPLETED` | 计算成功且有效 | 有限浮点 | 可选 |
| `WARNING` | 计算成功但存在实质不稳定，必须上报 | 有限浮点 | **必填** |
| `NOT_PERFORMED` | 未执行 | `None` | **必填** |
| `NOT_APPLICABLE` | 逻辑上不适用（如零波动、无亏损笔） | `None` | **必填** |
| `INSUFFICIENT_DATA` | 数据不足 | `None` | **必填**（含 n 与阈值） |
| `INVALIDATED` | 结果存在但不可信（泄漏 / OOS 违规 / 复现失败） | `None` | **必填** |
| `FAILED` | 计算抛异常 | `None` | **必填**（含异常类型） |

> `NOT_APPLICABLE` 与 `FAILED` 必须分离：前者是**正确地无定义**，后者是**程序缺陷**。
> 混用会把 bug 伪装成「正常不适用」。

### 6.2 段级 `evaluation_status` 汇总规则（确定性、可测试）

```
INVALIDATED  >  FAILED  >  WARNING  >  INSUFFICIENT_DATA  >  NOT_APPLICABLE  >  COMPLETED
（左侧优先；取段内所有指标状态的最左者）
```

例外：若**全部**指标为 `NOT_PERFORMED` → 段状态 `NOT_PERFORMED`。

### 6.3 失败场景 → 行为矩阵（强制确定性）

```
指标无法计算
     ↓
status = INSUFFICIENT_DATA / NOT_APPLICABLE / FAILED
value  = null
reason = 显式
```
**绝不出现** `metric = NaN, status = completed`。

| # | 场景 | 触发点 | 指标层行为 | 段层行为 | 是否阻断下游 |
|---|---|---|---|---|---|
| F1 | **回测失败**（`from_signals` 抛异常） | adapter | 全部指标 `FAILED` | `FAILED` + `failure_reason` | ✅ 阻断（不产出评估输出） |
| F2 | **单个指标计算失败** | `metrics` | 该指标 `FAILED`，其余继续 | `FAILED` 汇总 | ✅ 输出但标 `INVALIDATED` 供下游拒绝 |
| F3 | **交易笔数不足** | `trades` | trade-derived → `INSUFFICIENT_DATA` | `INSUFFICIENT_DATA` | ❌ 不阻断（阈值来自既有 `min_trades_is/oos`） |
| F4 | **观测数不足**（n<2） | `returns` | return-derived → `INSUFFICIENT_DATA` | `INSUFFICIENT_DATA` | ❌ |
| F5 | **输入非法**（索引非单调/重复/非 UTC/空） | `contracts.validate()` | —— | `EvaluationInputError` → `NOT_PERFORMED` | ✅ 阻断 |
| F6 | **NaN 输入** | `returns` | 先 `dropna`；仍不足 → F4 | —— | ❌ |
| F7 | **±inf 输入** | 任一 | `FAILED` + `NON_FINITE_INPUT` | `FAILED` | ✅ |
| F8 | **零波动 / 零亏损 / 无下行** | 计算 | `NOT_APPLICABLE` + 专用 reason | 不降级 | ❌ |
| F9 | **OOS 完整性失败**（相位违规 / 重复评估 / 冻结声明不全） | `governance` | 全部 OOS 指标 `INVALIDATED` | `INVALIDATED` | ✅ 阻断 OOS 结论 |
| F10 | **复现比对超容差** | `reproducibility` | 受影响指标 `INVALIDATED` | `INVALIDATED` | ✅ |

### 6.4 序列化硬约束（消除静默 NaN 的核心机制）

```python
json.dump(payload, fh, allow_nan=False, ...)   # 关键：禁止 NaN/Infinity 字面量
```

- 自定义 `StrictEncoder`：遇非有限浮点 → **抛 `NonFiniteValueError`**（不降级、不改写）。
- 序列化前执行 `walk_metrics()` 全量校验 `I1–I6`。
- 后果：**任何漏网的 NaN 会在写盘前炸掉，而不是静默进入产物。**
  这是把「静默 NaN」从**约定**变成**编译期式约束**的关键手段。

### 6.5 失败条件注册表（协议 §32 的 9 项）—— Phase 1 覆盖范围

| 失败条件 | Phase 1 | 依据 |
|---|---|---|
| `DATA_LEAKAGE` | 🟡 消费既有 `leakage_audit`（OOS 子集） | 已有 |
| `LOOKAHEAD_BIAS` | 🟡 `shift(1)` 预防为既有；新增**索引/时间戳合法性断言** | 部分 |
| `INVALID_OOS` | 🟢 **新增**（相位门 + 冻结声明 + 评估计数） | §8 |
| `NON_REPRODUCIBLE_RESULT` | 🟢 **新增**（契约化容差 + 全指标比对） | §15 |
| `UNRECORDED_TRIALS` | ❌ NOT_PERFORMED（Phase 2） | — |
| `PARAMETER_INSTABILITY` | ❌ NOT_PERFORMED（Phase 2） | — |
| `EXTREME_REGIME_DEPENDENCE` | ❌ NOT_PERFORMED（Phase 2） | — |
| `EXCESSIVE_COST_SENSITIVITY` | ❌ NOT_PERFORMED（Phase 2） | — |
| `UNREALISTIC_EXECUTION` | ⚠️ 部分（记录 `fees`/`slippage` 回显；无判定） | 部分 |

**输出字段 `failure_conditions: []` 必须存在**（当前完全缺失）。
Phase 1 未实现的项一律写入 `{"condition": "PARAMETER_INSTABILITY", "status": "NOT_PERFORMED", "reason": "PHASE_2_SCOPE"}`。

---

## 7. IS / Validation / OOS Architecture

### 7.1 唯一入口

```python
def evaluate_segment(
    *,
    inp: EvaluationInput,          # §4 契约
    ctx: EvaluationContext,        # 版本锚 + 相位 + tier
    metric_set: MetricSet = PHASE1_METRICS,
) -> EvaluationResult:
    """纯函数。同一 inp+ctx 必然产生逐字节相同的输出（§15）。"""
```

**设计要点：**

1. **纯函数**：无全局状态、无 IO、无随机、不读文件（`EvaluationInput` 已含全部数据）。
   → 单测友好、可批量调用（未来供参数邻域 / Monte Carlo / 自主发现复用）。
2. **段无关**：`segment` 是**输入字段**，不是代码分支。**三段共用同一套指标逻辑**
   → 满足「without duplicating metric logic」。
3. **不自己切片**：切片由调用方（`utils.slice_range` + 相位门）完成后传入，
   → 评估层**不可能**越过 OOS 门自行取数。

### 7.2 三段一致性保证

| 保证 | 机制 |
|---|---|
| 同一套指标代码 | 只有 `metrics.py` 一个实现；`grep` 不得出现第二处 Sharpe 公式 |
| 同一套年化口径 | `AF` 由 `timeframe` 统一推导 |
| 同一套边界语义 | 复用 `utils.slice_range`（半开区间，禁用 `loc[start:end]`） |
| 段身份不可丢失 | `EvaluationResult.segment` 为**必填枚举**；序列化后校验 |
| 段顺序固定 | `IS_Train → IS_Validate → OOS`（复用 `split_engine.SEGMENT_ORDER` 顺序） |

### 7.3 段输出必需字段（任务书 §14 明确要求）

```python
{
  "segment": "IS_Train",
  "start_date": "2024-01-01T00:00:00+00:00",
  "end_date":   "2025-03-30T23:00:00+00:00",
  "declared_range": {...},            # 与实测一致性断言
  "range_consistent": true,
  "observations": 10920,              # bars
  "returns_observations": 10919,
  "trade_count": 42,
  "bar_delta_seconds": 3600,
  "annualization_factor": 8760,
  "metrics": { ... },                 # §5
  "evaluation_status": "COMPLETED",
  "warnings": [],
  "failure_reason": null
}
```

### 7.4 IS_Validate 的接入（补齐 Audit P0-6）

- `IS_Validate` 的声明区间**已存在**于 `configs/split_config.yaml`（2025-04-01 ~ 2025-06-30，90d）
  与 `data/processed/IS_Validate/segment_manifest.json`（2160 bars）。
- Phase 1 将其接入：`evaluate_segment(segment="IS_Validate", ...)` 与另两段**无差别**。
- **不改变其用途定义**：`data-pool.md` §3 规定 `IS_Validate` 用于
  「candidate comparison / parameter selection / model refinement within the allowed research stage」
  → **属于研究阶段可读**（manifest 中 `read_allowed_research_phase: true` 已如此声明，本设计沿用）。
- Phase 1 **不实现**「通过 IS_Validate 才解锁 OOS」的强制联动
  （那是决策逻辑，属 Phase 2 / 研究流程层）。Phase 1 只保证**可以评估**，并把三段结果并列输出。

### 7.5 三段并列对比（契约 §15 / §44 所需）

同上 `EvaluationResult` 集合可自动生成契约 §44 的 Performance Table：

| Metric | IS_Train | IS_Validate | OOS |
|---|---|---|---|
| CAGR / Sharpe / Sortino / MDD / Calmar / PF / Trade Count / Turnover / Transaction Costs | ← 同字段 | ← 同字段 | ← 同字段 |

→ **一个输出契约即可填满契约 §44 的表**，无需各段特化代码。

---

## 8. OOS Governance

### 8.1 两相模型（Decision D 的落地）

```python
class ResearchPhase(str, Enum):
    RESEARCH = "RESEARCH"                     # 研究/发现相
    FROZEN_EVALUATION = "FROZEN_EVALUATION"   # 冻结评估相
```

| 相 | IS_Train | IS_Validate | OOS | 允许用途 |
|---|---|---|---|---|
| `RESEARCH` | ✅ | ✅ | ❌ **拒绝读取** | 假设生成、参数搜索、候选比较 |
| `FROZEN_EVALUATION` | ✅ | ✅ | ✅ **允许** | 终局指标、稳健性评估、最终报告 |

> **明确不做「一刀封锁」**：Decision D 要求 OOS 在冻结评估相**必须可用**。
> 因此本设计是**相位门（gate）**，不是**锁（lock）**。

### 8.2 消费既有声明（不新造机制）

`data/processed/<seg>/segment_manifest.json` **已经包含**：

```json
"read_allowed_research_phase": false,
"lock": {
  "locked": true,
  "policy": "OOS_LOCKED_DURING_RESEARCH",
  "unlock_condition": "仅在参数冻结并通过 IS_Validate 后，方可读取一次做终局评估。"
}
```

→ 本设计**读取并执行**这两项，**不新增配置文件、不新增配置字段**（避开配置治理）。
这是 Audit「Unknown 项 #2/#3（`read_allowed_research_phase` 无人读取）」的直接闭环。

### 8.3 可执行边界（最小实现，非密码学强制）

`governance.py` 提供：

```python
def load_segment_series(symbol, timeframe, config, segment, *, phase,
                        freeze: FreezeDeclaration | None) -> pd.Series
```

执行顺序（任一失败即拒绝，抛 `OOSAccessDenied`）：

| # | 检查 | 依据 |
|---|---|---|
| G1 | `phase == RESEARCH` ∧ `manifest.read_allowed_research_phase is False` → **拒绝** | manifest + 契约 §16 |
| G2 | `phase == FROZEN_EVALUATION` ∧ `freeze is None` → **拒绝** | `data-pool.md` §6 |
| G3 | `freeze` 必须 6 项全 `True`：`strategy_frozen`, `parameters_frozen`, `data_processing_frozen`, `execution_assumptions_frozen`, `transaction_costs_frozen`, `universe_frozen` | `data-pool.md` §6 |
| G4 | `freeze.experiment_id` 非空且格式合法 | 附录 K / `autonomous-discovery.md` §19 |
| G5 | 该 `experiment_id` **未评估过 OOS**（查 `oos_evaluation_ledger`） | 「OOS 只评估一次」 |
| G6 | OOS 结果的 `metrics[*].status` 一律**不得**回流为研究决策输入（结构性保证：研究相代码路径不导入 OOS 结果） | 契约 §16 |

### 8.4 OOS「评估一次」台账

```
experiments/oos_evaluation_ledger.json      ← append-only
{
  "evaluations": [
    {"experiment_id": "EXP-YYYYMMDD-NNN",
     "evaluated_at": "...", "segment": "OOS",
     "data_version": "...", "configuration_version": "...", "code_version": "...",
     "freeze_hash": "...",              # FreezeDeclaration 的 sha256
     "result_hash": "..."}
  ]
}
```

- **首次**评估：追加记录。
- **重复**评估同一 `experiment_id`：拒绝，抛 `OOSAlreadyEvaluated`，
  提示「须新建 Experiment ID」（`autonomous-discovery.md` Rule 7 / 附录 K）。
- **明确定位**：这是**审计闸门（audit gate）**，不是防篡改机制。
  它的价值是「第二次评估会留下痕迹并需显式越权」，符合「不隐藏、可审计」原则。
- **诚实声明**：拥有文件写权限者仍可绕过。本设计**不声称**提供密码学保证。
  协议 §16 的实质是**可审计**，不是**不可绕过**。

### 8.5 Phase 1 边界

- ✅ 实现：相位参数、G1–G5 检查、台账追加、`FreezeDeclaration` 数据类
- ❌ 不实现：IS_Validate → OOS 的**自动**解锁联动（需研究流程决策，Phase 2）
- ❌ 不实现：把 OOS 门接入 `walk_forward.py` 主循环（WFO 内 OOS 语义是**逐窗测试集**，
  与三段划分的 OOS **不是同一个概念** —— 见 §12.4 的重要区分）

---

## 9. Evaluation Output Contract

### 9.1 顶层结构

```jsonc
{
  "evaluation_schema_version": "EVAL-1.0.0",
  "metric_method_version": "METRICS-1.0.0",
  "generated_at": "2026-09-22T13:05:00+00:00",

  // ---- 身份与版本锚（契约 §42.3 / §42.6） ----
  "experiment_id": "EXP-20260922-07-eval",        // nullable + status
  "strategy_version": "DoubleMA_12_26@FROZEN",     // nullable + status
  "data_version": "c20c4abc4836f705f6cc0a1fb9e9c4ca0cbaf687a4098218cbcf26bd289ee16b",
  "configuration_version": "CONFIG-20260922-V01",
  "code_version": "CODE-<sha256-prefix>",          // 非 git（项目无 git），见 §15.4
  "random_seed": null,                             // Phase 1 确定性，显式声明
  "stochastic_components": [],
  "reproducibility_status": "COMPLETED",

  // ---- 相位与层级 ----
  "phase": "RESEARCH",
  "evaluation_tier": null,                         // + evaluation_tier_status
  "evaluation_tier_status": "NOT_PERFORMED",       // 需人工声明（§24 Q5）

  // ---- 区间 ----
  "is_train_period":   {"start": "...", "end": "..."},
  "is_validate_period": {"start": "...", "end": "..."},
  "oos_period":        {"start": "...", "end": "..."},
  "oos_integrity_status": "NOT_ACCESSED_IN_RESEARCH_PHASE",
  "timeframe": "1h",
  "symbol": "BTC/USDT:USDT",
  "annualization_factor": 8760,

  // ---- 三段结果 ----
  "segments": { "IS_Train": {...}, "IS_Validate": {...}, "OOS": {...} },

  // ---- 汇总 ----
  "evaluation_status": "COMPLETED",
  "warnings": [],
  "failure_reason": null,
  "failure_conditions": [],
  "invalidation_flags": [],

  // ---- 方法论留痕（§5.4 / 契约 §8/§9） ----
  "metric_methods": {
    "sharpe":  {"return_frequency": "1h", "annualization_factor": 8760,
                "risk_free_rate": 0.0, "volatility_estimator": "sample_std_ddof1",
                "missing_handling": "dropna", "min_obs": 2, "method_version": "sharpe@1.0.0"},
    "sortino": {"target_mar": 0.0, "mar_status": "UNRATIFIED", "...": "..."},
    "max_drawdown": {"basis": "equity_currency", "signed": true, "...": "..."},
    "turnover": {"definition": "...", "status": "NEW_DEFINITION_UNRATIFIED"}
  },

  // ---- 环境指纹（复用既有） ----
  "env": { "...": "utils.env_fingerprint() 原样" },

  // ---- Phase 2 预留（一律存在且带状态，不静默缺席） ----
  "statistical":  {"trial_count_status": "NOT_PERFORMED", "dsr_status": "NOT_PERFORMED"},
  "robustness":   {"walk_forward_status": "...", "wfe": {...},
                   "monte_carlo_status": "NOT_PERFORMED",
                   "parameter_stability_status": "NOT_PERFORMED",
                   "regime_analysis_status": "NOT_PERFORMED",
                   "stress_test_status": "NOT_PERFORMED",
                   "cost_sensitivity_status": "NOT_PERFORMED",
                   "concentration_analysis_status": "NOT_PERFORMED"},
  "evidence_assessment_status": "NOT_PERFORMED"
}
```

### 9.2 逐字段规格（关键字段）

| 字段 | 类型 | 必填 | 可空 | 来源 |
|---|---|---|---|---|
| `evaluation_schema_version` | `str` | ✅ | ❌ | 常量（§10） |
| `metric_method_version` | `str` | ✅ | ❌ | 常量 |
| `experiment_id` | `str` | ⚠️ | ✅（+status） | 调用方 / CLI |
| `strategy_version` | `str` | ⚠️ | ✅（+status） | 策略文件哈希（§11.4） |
| `data_version` | `str` | ✅ | ❌ | `data/manifests/manifest.json` |
| `configuration_version` | `str` | ✅ | ❌ | `configs/*.yaml:config_version` |
| `code_version` | `str` | ✅ | ❌ | §15.4 方案 |
| `random_seed` | `null` | ✅ | ✅（恒 null） | Phase 1 确定性 |
| `phase` | `str` | ✅ | ❌ | 调用方显式声明 |
| `evaluation_tier` | `str\|null` | ⚠️ | ✅（+status） | 调用方显式声明 |
| `segments[seg].metrics[name]` | `MetricResult` | ✅ | 见 §5.3 | 计算 |
| `segments[seg].evaluation_status` | `str` | ✅ | ❌ | §6.2 汇总 |
| `failure_conditions` | `list[obj]` | ✅ | ❌（可为 `[]`） | §6.5 |
| `warnings` | `list[str]` | ✅ | ❌（可为 `[]`） | 各层追加 |

**空值策略**：可空字段**必须**同时携带 `<field>_status`（如 `experiment_id_status`），
否则序列化校验失败。→ 不可能出现「无状态空值」。

### 9.3 产物落盘

| 产物 | 路径 | 说明 |
|---|---|---|
| 评估结果 JSON | `reports/evaluation/<experiment_id>.json` | **只读产物**；不进 `experiments/`（那是 WFO 产物目录） |
| 三段对比 CSV | `reports/evaluation/<experiment_id>_segments.csv` | 契约 §44 表 |
| 段 manifest 校验日志 | `reports/evaluation/<experiment_id>_checks.json` | 输入一致性/年化一致/索引合法性 |

> **明确不写**：`results.tsv`（Decision B 冻结）、`experiments/`（历史记录）、
> `data/`（RAW 不可变）、`configs/`（人类所有）。

### 9.4 Phase 2 扩展方式（不破坏兼容）

- 预留块（`statistical` / `robustness` / `concentration`）**在 Phase 1 即以带状态的形式存在**。
- Phase 2 只做**填充**，不新增顶层键、不改已有字段的类型或语义。
- 消费方规则：**遇到未知键必须忽略，遇到已知键缺失必须报错**（fail-closed）。
- 见 §10.3 的兼容矩阵。

---

## 10. Schema Versioning

### 10.1 版本标识

```
evaluation_schema_version : "EVAL-<MAJOR>.<MINOR>.<PATCH>"   首版 "EVAL-1.0.0"
metric_method_version     : "METRICS-<MAJOR>.<MINOR>.<PATCH>" 首版 "METRICS-1.0.0"
<metric>.method_version   : "<name>@<MAJOR>.<MINOR>.<PATCH>"   如 "sharpe@1.0.0"
```

**两个版本号必须分离**：结构（schema）与方法（metric）独立演进。
改了 Sharpe 的 ddof → `metric_method_version` 变，`schema` 不变。

### 10.2 变更规则

| 变更 | MAJOR | MINOR | PATCH |
|---|---|---|---|
| 删除字段 / 改字段类型 / 改字段语义 | ✅ | | |
| 新增**必填**字段 / 新增**枚举取值** | ✅ | | |
| 新增**可选**字段 / 新增预留块 | | ✅ | |
| 新增**指标**（不改既有字段） | | ✅ | |
| 修正文档 / 修正 reason 文案 | | | ✅ |
| **改变指标公式** | —— | —— | `metric_method_version` 递增（schema 不动） |

### 10.3 未来字段的兼容矩阵（演示「如何不破坏既有输出」）

| Phase 2 新增 | 方式 | 对 EVAL-1.0.0 消费者 |
|---|---|---|
| `robustness.monte_carlo` | 填充**已存在**的预留块 | ✅ 无影响（原为 `NOT_PERFORMED`） |
| `robustness.parameter_stability` | 同上 | ✅ |
| `robustness.wfe.wfe_distribution` | 填充**已存在**的 `wfe` 块 | ✅ |
| `statistical.dsr` | 填充 `statistical` | ✅ |
| `concentration.top5_contribution` | 填充 `concentration` | ✅ |
| `evidence_assessment` | 填充预留 | ✅ |
| 新增 `calmar_sortino`（假想新指标） | 新增**可选**字段 → `EVAL-1.1.0` | ✅ 旧消费者忽略 |
| 把 `max_drawdown` 改成非负 | **MAJOR** → `EVAL-2.0.0` | ⚠️ 旧消费者必须显式迁移 |

### 10.4 校验

- `schema.py: validate_schema(payload)`：必填存在性 + 类型 + 枚举合法性 + §5.3 不变式。
- `schema.py: assert_version_readable(payload, consumer_version)`：消费者声明其支持的
  MAJOR；不匹配 → 拒绝（fail-closed，不猜测）。

---

## 11. Historical Compatibility

### 11.1 硬约束

**新评估层不得要求重写历史结果。** `experiments/` 下 6 个文件与 `results.tsv` 6 行**保持不动**。

### 11.2 适配器

```
历史实验产物（walk_forward_*.json）
        ↓
LegacyWfoJsonAdapter
        ↓
LegacyEvaluationView            ← 与 EvaluationResult 严格区分
        ↓
（可选）ExplicitReEvaluation    ← 需显式授权，不得自动
        ↓
EvaluationResult（新契约）
```

### 11.3 `LegacyEvaluationView` 的语义

| 字段 | 处理 |
|---|---|
| `total_return` / `sharpe` / `max_drawdown` / `trade_count` / `win_rate` | 原样映射（**可重建**） |
| `cagr` / `sortino` / `calmar` / `profit_factor` / `volatility` / `turnover` / `average_win` / `average_loss` / `transaction_costs` / `*_duration` / `recovery_time` | `status="NOT_PERFORMED"`, `reason="METRIC_NOT_AVAILABLE_IN_LEGACY_ARTIFACT"`, `value=None` |
| `evaluation_schema_version` | `"EVAL-0.0.0-LEGACY"`，并置 `"is_legacy": true` |
| `reconstructable` | `false`（原始 equity/returns/trades **未持久化**，无法重算） |
| `reconstructable_by_rerun` | `true`（策略+参数+数据均已冻结且**实测确定性**） |

> **绝不伪造**：不得用 `total_return` 反推 CAGR（缺时长口径），
> 不得用 5 个标量反推 Sharpe 分布。**缺失即缺失，带状态。**
>
> **明确区分**：`LegacyEvaluationView` 与 `EvaluationResult` 是**两种类型**，
> 序列化带不同 `schema_version`，下游**不可能**误把历史视图当新评估。

### 11.4 策略版本（`strategy_version`）的历史问题

- 项目**非 git 仓库**（实测），无 commit SHA。
- **本设计提出**：`strategy_version = "STRAT-<sha256(策略源码文件)前12位>"`。
- 历史 WFO 产物**未记录** `strategy_version` → 历史视图该字段为
  `status="NOT_PERFORMED"`, `reason="NOT_RECORDED_AT_TIME_OF_RUN"`。
- ⚠️ 需人工批准该命名方案（§24 Q4）。

### 11.5 重跑历史实验的边界（重要）

- 重跑 IS_Train 段：**允许**（研究相可读）。
- 重跑 OOS 段以重建历史评估：**必须走 `FROZEN_EVALUATION` + 冻结声明 + 台账**
  → 且这是**追加一次 OOS 评估**，须新建 Experiment ID 还是复用历史 ID，
  **需人工裁定**（§24 Q6）。
- **Phase 1 不自动重跑任何历史实验。**

---

## 12. WFO / WFE Integration

### 12.1 铁律

**不重写 `walk_forward.py`。** 保留：窗口生成、边界检查（`strict/trim/off`）、
IS 隔离机制、排序逻辑、`_selftest_*`、产物结构。

### 12.2 三层接口

```
┌─────────────────────────────────────────────────────────────┐
│ WFO Engine — scripts/walk_forward.py（基本不动）              │
│   generate_windows() → run_window() → windows[] + trials[]    │
│   run_backtest() ← 【唯一 MODIFY 点】委托给指标引擎            │
└──────────────────────────┬──────────────────────────────────┘
                           │ (1) 指标消费接口
                           ▼
┌─────────────────────────────────────────────────────────────┐
│ Evaluation Engine — scripts/quantlab/evaluation/             │
│   metrics.sharpe(...)  metrics.max_drawdown(...)  ...        │
│   ✅ 唯一权威实现                                             │
└──────────────────────────┬──────────────────────────────────┘
                           │ (2) WFE 聚合接口
                           ▼
┌─────────────────────────────────────────────────────────────┐
│ WFE Aggregation — wfe.py                                     │
│   aggregate_wfe(windows) → 完整 §42.5 WFE 块                  │
└─────────────────────────────────────────────────────────────┘
```

### 12.3 接口 1：`run_backtest()` 委托（唯一 MODIFY 点，风险最高）

**当前**（`walk_forward.py:151-199`）：自行调用 VBT 并 try/except → `NaN`。

**设计后**：

```python
def run_backtest(close, entries, exits, fees, slippage, init_cash) -> dict:
    """返回字典的 **5 个键与键名完全不变**，值在成功路径下**逐位不变**。"""
    # 1) 仍然调用 vbt.Portfolio.from_signals（保证逐位一致）
    # 2) 仍然调用 pf.sharpe_ratio() / pf.max_drawdown() / pf.trades.count() /
    #    pf.trades.win_rate() / pf.total_return()
    # 3) 变化点：失败不再写 NaN，而是
    #    - 值 -> None（JSON null）
    #    - 追加到模块级/返回值的 _status 子字典 + 由调用方并入 window["warnings"]
    # 4) 新增键 "_status"（仅新增，不改既有键）
```

| 项 | 变更 |
|---|---|
| 返回键 `total_return/sharpe/max_drawdown/trades/win_rate` | ✅ **不变**（键名 + 成功路径值逐位不变） |
| 返回键 `_status`（新增） | ➕ 新增，`{"sharpe": "COMPLETED", ...}` |
| 失败路径 | 🔄 `NaN` → `None` + 状态 + `warnings` 条目 |
| `is_trials.csv` 异常分支 | 🔄 `sharpe: NaN` → `sharpe: ""` + `error` 列（**已在写 `error`**） |
| 参数选择逻辑（`rank_key`） | ❌ **不动**。`None`/NaN 已映射为最差值排最后，语义等价 |

> ⚠️ **明确申报**：这是 Phase 1 对既有产物**唯一**的数值/结构变更，
> 且**仅发生在失败路径**。成功路径由 §20 的回归测试证明逐位一致。
> **此变更需显式授权**（§24 Q1）。

### 12.4 接口 2：WFE 聚合（补齐 Audit 缺项）

**新增** `wfe.py`（**不改** `walk_forward.py` 的 WFE 计算）：

```python
def aggregate_wfe(windows: list[dict], threshold: float) -> dict:
    return {
      "wfe_definition": "oos_sharpe / is_sharpe",
      "wfe_denominator_min_abs_sharpe": threshold,
      "wfe_mean": ..., "wfe_median": ..., "wfe_min": ..., "wfe_max": ...,
      "wfe_valid_count": ..., "wfe_unstable_count": ...,
      "wfe_status_counts": {"VALID": n, "UNSTABLE_DENOMINATOR": m},   # ← 新增结构
      "wfe_distribution": [ ... ],                                     # ← 新增
      "wfe_distribution_note": "仅含 VALID；UNSTABLE 已排除",
      "n_windows_considered": ...,
    }
```

- `wfe_distribution` **只含 `VALID`**（与 `aggregate` 现有口径一致：不污染统计量）。
- `wfe_status_counts` 为**结构体**，覆盖契约 §42.5 的 `wfe_status_counts`。
- 可由 `walk_forward.py` **可选调用**（新增一个 JSON 键 `wfe_agg`），或由评估层独立消费。

### 12.5 ⚠️ 关键概念区分（防止设计错误）

**WFO 内部的 "OOS" ≠ 三段划分的 "OOS"。**

| | WFO 的 OOS | 三段划分的 OOS |
|---|---|---|
| 定义 | 每个 walk-forward 窗口的**测试段** | `configs/split_config.yaml` 的 `oos` 段 |
| 范围 | 8 个 30 天小窗（当前配置） | 2025-07-01 ~ 2026-09-01（427d） |
| 读取许可 | 参数锁定后**允许**（研究流程必需） | 研究相**禁止** |
| 裁决者 | `walk_forward.run_window` 的顺序纪律 + `verify_isolation` | §8 的相位门 |

→ **不可**把 §8 的相位门套到 WFO 的逐窗 OOS 上，否则 WFO 直接无法运行。
两者由不同机制守卫。**此区分必须写入实现注释与测试（§14）。**

（当前配置下 WFO 8 窗全部落在 IS_Train 内，故与三段 OOS **无重叠**；
但设计不能依赖当前参数值，必须依赖概念区分。`boundary_policy=strict` 已保证不越界。）

---

## 13. Existing Code Reuse

### 13.1 复用表（任务书 §20 要求格式）

| 现有模块 | 可复用函数 | 需要的重构 | 理由 | 风险 |
|---|---|---|---|---|
| `quantlab/utils.py` | `slice_range`, `TimeRange`, `to_utc`, `normalize_index_utc` | **无** | 半开区间语义 + UTC 已正确且被验证 | 无 |
| `quantlab/utils.py` | `load_config`, `load_close`, `load_raw`, `load_split_config_with_source`, `load_wf_config_with_source`, `parse_split_segments`, `resolve_config_path` | **无** | 配置来源解析已打通 | 无 |
| `quantlab/utils.py` | `business`: `bars_per_day`, `annualization_factor`, `timeframe_to_timedelta` | **无**（但接入时必须断言一致性，§2.3） | 禁止硬编码 96 | 低 |
| `quantlab/utils.py` | `write_json` | ⚠️ **增强**：新增 `StrictEncoder` + `allow_nan=False` 的**独立函数**（不改 `write_json` 默认行为） | 不破坏既有调用 | 低 |
| `quantlab/utils.py` | `config_hash`, `sha256_file`, `sha256_text`, `env_fingerprint`, `utc_now_iso`, `read_json` | **无** | 复现锚 | 无 |
| `walk_forward.py` | `build_signals` | **无** | 信号源（重评估时复用） | 无 |
| `walk_forward.py` | `run_backtest` | ⚠️ **最小重构**（§12.3） | 消除静默 NaN + 委托权威实现 | **高** → §20 回归测试缓解 |
| `walk_forward.py` | `rank_key`, `get_ranking_spec` | **无** | 属**选择逻辑**，非评估；语义已是 NaN→最差 | 无 |
| `walk_forward.py` | `generate_windows`, `check_windows_within_is_train`, `filter_windows_within_is_train` | **无** | WFO 结构 | 无 |
| `walk_forward.py` | `run_self_tests`, `_selftest_*` | **无** | 既有自检须保留可跑 | 无 |
| `split_engine.py` | `validate_split`, `coverage_for_range`, `expected_bars`, `SEGMENT_ORDER`, `SEGMENT_LABELS` | **无** | 段校验 + 顺序 | 无 |
| `verify_isolation.py` | 检查 1–6 全部 | **无（Phase 1）** | 独立隔离复核须保持原样 | 无 |
| `log_result.py` | `HEADER`, `append_row`, `row_from_wf` | **无** | `results.tsv` 冻结 → 完全不动 | 无 |
| `data/processed/*/segment_manifest.json` | `read_allowed_research_phase`, `lock`, `range`, `bars`, `data_version` | **无（改为被消费）** | 相位门的既有声明源 | 低 |
| `data/manifests/manifest.json` | `data_version` | **无** | 数据快照 | 无 |
| `VectorBT` | `value()`, `returns()`, `trades.records_readable`, `sharpe_ratio`, `max_drawdown` | **无** | 数据源 + 对账基准 | 低（收敛到 adapter） |

### 13.2 「ONE canonical implementation」保证机制

| 手段 | 说明 |
|---|---|
| **唯一模块** | 指标公式只允许出现在 `metrics.py`；`grep -rn "cummax\|ddof"` 只应有 1 处实现 |
| **唯一 VBT 耦合点** | `vectorbt` 只允许在 `adapters.py` import（禁止在 `metrics.py`） |
| **对账而非复制** | `run_backtest` 委托 `metrics`；VBT 内置值为**对账基准**，不是第二实现 |
| **测试守卫** | `test_no_duplicate_metric_impl.py`：扫描 `scripts/` 断言无第二个 Sharpe/MDD 公式 |
| **禁止 re-export** | `walk_forward.py` 不再定义任何指标公式 |

### 13.3 对账矩阵（VBT 值 vs 权威实现）

| 指标 | 关系 | 验收 |
|---|---|---|
| `sharpe` | **应完全一致**（实测差 7e-14） | `np.isclose(rtol=1e-12)` |
| `max_drawdown` | **应完全一致**（实测差 6e-16） | `np.isclose(rtol=1e-12)` |
| `total_return` | **应完全一致**（分子用 `starting_capital`） | `np.isclose(rtol=1e-12)` |
| `trade_count` | **应完全一致** | 相等 |
| `win_rate` | **应完全一致** | 相等 |

> 对账不一致 = 实现有缺陷 → 测试失败。**这是防止口径漂移的核心守卫。**

---

## 14. Test Architecture

### 14.1 目录结构（新建）

```
tests/
├── __init__.py
├── conftest.py                     # 共享 fixture：合成 equity/returns/trades
├── fixtures/
│   ├── synth_equity.py             # 确定性合成序列（种子固定）
│   └── reference_values.json       # 手工推导的参考值
├── unit/
│   ├── test_status_contract.py     # §5.3 不变式 I1–I6
│   ├── test_total_return.py
│   ├── test_cagr.py
│   ├── test_annualized_return.py
│   ├── test_volatility.py
│   ├── test_sharpe.py
│   ├── test_sortino.py
│   ├── test_max_drawdown.py
│   ├── test_drawdown_duration.py
│   ├── test_recovery.py
│   ├── test_calmar.py
│   ├── test_profit_factor.py
│   ├── test_win_rate.py
│   ├── test_average_win_loss.py
│   ├── test_turnover.py
│   ├── test_transaction_costs.py
│   ├── test_trade_count_semantics.py
│   ├── test_data_contract_validation.py
│   ├── test_strict_json_encoder.py        # allow_nan=False 行为
│   └── test_no_duplicate_metric_impl.py   # §13.2 守卫
├── negative/
│   ├── test_empty_returns.py
│   ├── test_single_observation.py
│   ├── test_zero_volatility.py
│   ├── test_zero_losses.py
│   ├── test_no_trades.py
│   ├── test_invalid_timestamps.py     # 非单调 / 重复 / naive tz
│   ├── test_nan_inputs.py
│   ├── test_infinite_values.py
│   ├── test_failed_backtest.py
│   └── test_not_recovered_drawdown.py
├── integration/
│   ├── test_backtest_to_evaluation.py     # adapter → engine → output
│   ├── test_schema_validation.py
│   ├── test_segment_three_way.py          # 三段共用同一逻辑
│   └── test_wfo_consumption.py            # WFO 窗口 → evaluate_segment
├── oos/
│   ├── test_research_phase_blocks_oos.py
│   ├── test_frozen_phase_allows_oos.py
│   ├── test_freeze_declaration_required.py
│   └── test_oos_evaluated_once.py
├── regression/
│   ├── test_wfo_numerical_unchanged.py    # §20 核心
│   ├── test_wfe_logic_unchanged.py
│   ├── test_boundary_checks_unchanged.py
│   └── test_verify_isolation_still_passes.py
└── acceptance/
    └── test_phase1_acceptance.py          # §22 全部验收项
```

外加 `pytest.ini`（仅新建，不改任何现有文件）。

### 14.2 数值测试纪律（关键）

> **参考值必须独立推导，严禁「跑一次代码把输出当期望值」。**

每个指标测试用 **3 类样本**：

| 类别 | 构造 | 校验点 |
|---|---|---|
| **解析可手算** | 恒定收益（如每 bar +0.1%）、单次回撤、全正收益 | 与手算闭式解比对（`rtol=1e-12`） |
| **退化** | 零波动、单观测、无交易、无亏损 | 断言状态与 reason（不是数值） |
| **随机但固定种子** | `np.random.default_rng(seed)` | 与 `reference_values.json` 比对 |

**对账测试（integration）**：合成大量 VBT portfolio，断言权威实现 == VBT 值（§13.3）。
**这是"定义正确性"的锚**，优先于自造期望值。

### 14.3 负例测试的最低要求（任务书 §21 逐项）

| 负例 | 断言 |
|---|---|
| 空收益序列 | `INSUFFICIENT_DATA` + `value is None` + reason |
| 单观测 | 同上 |
| 零波动 | `NOT_APPLICABLE` + `ZERO_VOLATILITY`，**且 value 非 inf** |
| 零亏损 | `profit_factor` → `NOT_APPLICABLE` + `NO_LOSING_TRADES`，**非 inf** |
| 无交易 | 全部 trade-derived → `INSUFFICIENT_DATA` |
| 非法时间戳 | `EvaluationInputError`（不静默修复） |
| NaN 输入 | `dropna` 后按剩余样本判定；计数上报 |
| inf 输入 | `FAILED` + `NON_FINITE_INPUT` |
| 回测失败 | 全部 `FAILED`；`failure_reason` 含异常类型 |
| 未恢复回撤 | `recovery_time.value is None` + `recovered=False` + reason |

### 14.4 回归测试（§20 的证明手段）

```
tests/regression/test_wfo_numerical_unchanged.py
```

**方法（单变量对照，本项目已验证的方法论）：**

1. 构造**旧参数的临时 wf 配置**（写入 `tests/` 下的临时目录，**不碰 `configs/`**）。
2. 用重构后的代码跑 `walk_forward.py --wf <临时配置> --boundary-policy off --outdir <临时目录>`。
3. 与 `experiments/walk_forward_rolling_{windows,is_trials}.csv` 归档比对：
   - `is_trials.csv` → **sha256 逐字节一致**（基线 `e49cc249…`）
   - `windows.csv` → 共有列**逐格一致**
   - `walk_forward_rolling.json` → 5 指标值**逐位一致**
4. **临时目录用后清理**（`[System.IO.Directory]::Delete`，因 safe-delete 拦截）。

> 无法逐字节比对 JSON 时（新增键），改为**字段级逐值比对**并显式列出新增键白名单。

### 14.5 WFE 与边界回归

| 测试 | 断言 |
|---|---|
| `test_wfe_logic_unchanged` | 用既有 JSON 的 windows 重算 WFE，与记录值逐位一致；`UNSTABLE_DENOMINATOR` 判定不变 |
| `test_boundary_checks_unchanged` | `strict/trim/off` 三策略在既有参数下结果不变（strict → 退出码 0） |
| `test_verify_isolation_still_passes` | 回归后跑 `verify_isolation.py`，6 项全 PASS |

---

## 15. Determinism

### 15.1 设计原则

**Phase 1 应「优选不含任何随机计算」。** 本设计**完全不含随机成分**。

| 维度 | 设计 |
|---|---|
| **随机性** | ❌ 无。`random_seed` 恒 `null`，`stochastic_components: []`。**显式声明**，不留默认 |
| **浮点行为** | 全程 `float64`；固定运算顺序；`std(ddof=1)` 明确；不使用 Python `sum()` 累加浮点（用 `numpy` 归约）；不中途舍入 |
| **排序** | 交易按 `(Entry Timestamp, Position Id)` 稳定排序（保证同一 `trades` 集合输出恒定）；段按 `IS_Train → IS_Validate → OOS` 固定顺序（复用 `split_engine.SEGMENT_ORDER`） |
| **时间戳顺序** | 断言索引**严格单调递增**；UTC tz-aware；重复/逆序 → `EvaluationInputError` |
| **字典键序** | 序列化时按**固定 schema 顺序**写出（非 `sort_keys`），保证逐字节可比 |
| **JSON** | `allow_nan=False`；`ensure_ascii=False`；`indent=2`；固定分隔符 |
| **依赖版本** | 记录于 `env`（复用 `env_fingerprint`），并**新增** scipy / numpy 显式记录 |
| **跨平台差异** | 声明 `REPRODUCIBILITY_LIMITATION`：不同 BLAS/numpy 版本下末位可能不同 → 比对走容差 |

### 15.2 确定性测试

| 测试 | 方法 |
|---|---|
| 幂等性 | 同输入连跑 3 次 → 输出 JSON **sha256 逐字节一致** |
| 序列无关性 | 打乱 `trades` 行序 → 排序后结果一致 |
| 段无关性 | 同一段重复评估 → 一致 |
| 跨进程 | 两个独立进程 → 一致 |

### 15.3 复现容差契约化

当前容差硬编码在 `verify_isolation.py:98`（`rtol=1e-9, atol=1e-12`），**非契约项**。

**设计**：提升为显式常量并写入输出：

```python
# contracts.py
REPRO_TOLERANCE = {"rtol": 1e-9, "atol": 1e-12}
```

- **沿用既有数值**（不新造），只是从「硬编码」变「具名常量 + 输出字段」。
- 输出记录 `reproducibility_tolerance`，使「什么算一致」可被审计。
- 未来若要放宽，是有记录的契约变更。

### 15.4 `code_version` 方案（项目无 git 的应对）

**问题**：项目非 git 仓库（实测 `fatal: not a git repository`）

**设计**：内容寻址版本

```
code_version = "CODE-" + sha256(
    concat(sorted([
        (relative_path, sha256_file(f))
        for f in glob("scripts/**/*.py")
    ]))
)[:16]
```

- 覆盖 `scripts/` 全部 `.py`（评估层 + 引擎 + 工具）。
- **排除** `freqtrade/`、`vbt/` 等 vendored / venv。
- 落在 `experiments/`? ❌ 否 → 只写入 `reports/evaluation/`。**不写入 `results.tsv`**。
- ⚠️ 需人工批准该方案（§24 Q4）。

---

## 16. Audit Trail

### 16.1 每次评估必须记录（契约 §47）

| 字段 | 来源 |
|---|---|
| `experiment_id` | 调用方 / CLI |
| `evaluation_schema_version` | 常量 |
| `metric_method_version` | 常量 |
| `segment` | 输入 |
| `data_version` | manifest |
| `configuration_version` | `configs/*.yaml` |
| `code_version` | §15.4 |
| `strategy_version` | 策略源码哈希 |
| `evaluation_status` | §6.2 |
| `warnings` / `failure_reason` | 各层 |
| `random_seed` | `null`（显式） |
| `phase` | 调用方 |
| `evaluation_tier` | 调用方（可空 + status） |
| `evaluation_method_versions` | 各指标 `method_version` 汇总 |
| `reproducibility_tolerance` | `REPRO_TOLERANCE` |
| `env` | `env_fingerprint()` + scipy |

### 16.2 审计问题可回答性（契约 §47 目标）

> **「Which data and methodology produced this metric?」**

| 问题 | 由什么字段回答 |
|---|---|
| 哪份数据？ | `data_version`（聚合哈希，252,838 行 / 8 文件） |
| 哪份配置？ | `configuration_version` + `metric_methods` 的成本/年化回显 |
| 哪版代码？ | `code_version` |
| 哪版策略？ | `strategy_version` |
| 哪个区间？ | `segments[seg].start_date/end_date` + `declared_range` + `range_consistent` |
| 什么口径？ | `metric_methods`（频率/年化/rf/估计量/MAR/ddof） |
| 是否可信？ | `evaluation_status` + `failure_conditions` + `invalidation_flags` |
| 能否复现？ | 上述全部 + `reproducibility_tolerance` + `random_seed` |

### 16.3 留痕边界

- ✅ `reports/evaluation/` 下的 JSON / CSV / checks JSON
- ❌ 不改 `results.tsv`（Decision B/C）
- ❌ 不写 `experiments/`
- ✅ `experiments/oos_evaluation_ledger.json` **仅** OOS 评估时追加（§8.4）

---

## 17. Report Integration

### 17.1 定位

契约 §43 要求 25 节报告。**Phase 1 不实现报告生成器**，
但必须保证「Phase 1 输出能填满哪些节」**有明确映射**。

### 17.2 映射表（任务书 §24 要求格式）

| Report Field（契约 §43） | Evaluation Field | Source | Status |
|---|---|---|---|
| §10 Performance Metrics | `segments[*].metrics.{total_return,cagr,annualized_return,volatility,sharpe,sortino,calmar,profit_factor,win_rate,average_win,average_loss,trade_count,turnover,transaction_costs}` | `EvaluationResult` | 🟢 **AVAILABLE** |
| §11 Risk Metrics | `segments[*].metrics.{max_drawdown,max_drawdown_duration,recovery_time}` + `worst_period` + `downside_deviation` | `EvaluationResult` | 🟡 **PARTIAL**（tail_loss / liquidity / leverage / ruin 属 Phase 2） |
| §7 IS / Validation / OOS Split | `is_train_period` / `is_validate_period` / `oos_period` + `range_consistent` | `EvaluationResult` | 🟢 **AVAILABLE** |
| §12 IS vs OOS | `segments.IS_Train.*` vs `segments.OOS.*` 并列 | `EvaluationResult` | 🟢 **AVAILABLE**（三段齐备，含 IS_Validate） |
| §44 Performance Table | 三段 × 指标矩阵 | `_segments.csv` | 🟢 **AVAILABLE** |
| §9 Backtest Methodology | `fees_rate` / `slippage_rate` / `metric_methods` | `EvaluationResult` | 🟢 **AVAILABLE** |
| §23 Reproducibility | `code_version` / `data_version` / `configuration_version` / `strategy_version` / `random_seed` / `reproducibility_status` / `env` | `EvaluationResult` | 🟢 **AVAILABLE** |
| §21 Failure Modes | `failure_conditions`（部分）+ `invalidation_flags` | `EvaluationResult` | 🟡 **PARTIAL**（4/9 条件） |
| §15 Walk-Forward Analysis | `robustness.walk_forward_status` + `wfe.*` | WFO 产物 + `wfe.py` | 🟡 **PARTIAL**（train CAGR 缺） |
| §13 Monte Carlo | `robustness.monte_carlo*` | — | 🔴 **BLOCKED**（Phase 2） |
| §14 Parameter Stability | `robustness.parameter_stability*` | — | 🔴 **BLOCKED**（Phase 2） |
| §16 Regime Analysis | `robustness.regime_analysis*` | — | 🔴 **BLOCKED**（Phase 2） |
| §17 Stress Testing | `robustness.stress_test*` | — | 🔴 **BLOCKED**（Phase 2） |
| §18 Multiple Testing | `statistical.trial_count*` | — | 🔴 **BLOCKED**（Phase 2，权威源未决） |
| §19 DSR | `statistical.dsr*` | — | 🔴 **BLOCKED**（Phase 2，依赖 Multiple Testing） |
| §20 Concentration | `robustness.concentration_analysis*` | — | 🔴 **BLOCKED**（Phase 2，但 Phase 1 已产出所需输入） |
| §24 Evidence Assessment | `evidence_assessment*` | — | 🔴 **BLOCKED**（Phase 2） |
| §1–§6, §8, §22, §25 | 研究叙事 / 假设 / 结论 | 人工撰写 | ⚪ **N/A（非评估层职责）** |

### 17.3 关键结论

> **Phase 1 完成后，25 节报告中 7 节从 BLOCKED/PARTIAL 变为 AVAILABLE，
> 3 节保持 PARTIAL，6 节仍 BLOCKED（全部属 Phase 2 范围）。**
>
> 且**所有 BLOCKED 节点都会在输出中以 `status="NOT_PERFORMED"` + reason 显式出现**，
> 报告层因此**可以**如实写出「未执行及原因」（协议 §29 / 契约 §45 强制），
> 而不是静默缺节。**这是 Phase 1 对报告层最重要的贡献：让"缺失"可被正确表述。**

---

## 18. Dependency Graph

### 18.1 Phase 1 主链

```
Raw Backtest（VectorBT pf）
        │  value() / returns() / trades.records_readable
        ▼
┌───────────────────────────────┐
│ Evaluation Data Contract      │  contracts.py   J3: starting_capital
└───────────────┬───────────────┘
                ▼
┌───────────────────────────────┐
│ Core Metric Engine (17)       │  metrics.py     唯一权威实现
│  + Status/Failure Contract    │  status.py
└───────────────┬───────────────┘
                ▼
┌───────────────────────────────┐
│ Segment Evaluation            │  engine.py  evaluate_segment()
│  IS_Train / IS_Validate / OOS │  ← 相位门 governance.py (G1–G5)
└───────────────┬───────────────┘
                ▼
┌───────────────────────────────┐
│ Evaluation Output Contract    │  schema.py  EVAL-1.0.0
│  + strict JSON (no NaN)       │
└───────────────┬───────────────┘
                ▼
┌───────────────────────────────┐
│ WFO / WFE Integration         │  wfe.py  +  run_backtest 委托
└───────────────┬───────────────┘
                ▼
        Final Report（Phase 2）
```

### 18.2 未来扩展

```
Evaluation Output (EVAL-1.0.0)
      ├── Monte Carlo             → robustness.monte_carlo*        [Phase 2]
      ├── Parameter Stability     → robustness.parameter_stability* [Phase 2]
      ├── WFA / WFE               → robustness.wfe.*               [Phase 1 部分]
      ├── Regime                  → robustness.regime_analysis*    [Phase 2]
      ├── Stress / Cost           → robustness.stress_test*        [Phase 2]
      ├── Trial Count             → statistical.trial_count*       [Phase 2]
      ├── DSR                     → statistical.dsr*               [Phase 2]
      ├── Concentration           → concentration*                 [Phase 2]
      ├── Evidence Assessment     → evidence_assessment*           [Phase 2]
      └── Report Generator                                        [Phase 2]
```

### 18.3 依赖倒置约束（重要）

```
✅ 允许：walk_forward.py  →  metrics.py       （引擎依赖评估层）
❌ 禁止：metrics.py       →  walk_forward.py  （评估层不得依赖引擎）
✅ 允许：engine.py        →  utils.py
❌ 禁止：metrics.py       →  vectorbt         （VBT 只许出现在 adapters.py）
❌ 禁止：metrics.py       →  IO / 全局状态
```

**理由**：指标引擎必须是**纯函数**，才能被 Monte Carlo（万次调用）、
参数稳定性（邻域多次调用）、自主发现（批量调用）复用。
**一旦引入 IO 或引擎依赖，后续三个 Phase 都要重写。**

---

## 19. File-Level Implementation Plan

### 19.1 文件变更表（任务书 §27 要求格式）

| File | Action | Purpose | Risk | Dependency |
|---|---|---|---|---|
| `scripts/quantlab/evaluation/__init__.py` | **NEW** | 包入口 + 公开 API（`evaluate_segment`, `EvaluationInput`, 枚举） | 低 | — |
| `scripts/quantlab/evaluation/status.py` | **NEW** | `MetricStatus` / `EvaluationStatus` / 7 状态 / ReasonCode 词汇表 / `FailureCondition` | 低 | — |
| `scripts/quantlab/evaluation/contracts.py` | **NEW** | `EvaluationInput` / `EvaluationContext` / `SegmentSpec` / `FreezeDeclaration` / 校验 + `REPRO_TOLERANCE` | 低 | `status`, `utils` |
| `scripts/quantlab/evaluation/metrics.py` | **NEW** | **17 指标唯一权威实现**（纯 pandas/numpy，无 VBT、无 IO） | **中** | `status` |
| `scripts/quantlab/evaluation/engine.py` | **NEW** | `evaluate_segment()` 编排 + 段级状态汇总 | 中 | `metrics`, `contracts`, `status` |
| `scripts/quantlab/evaluation/adapters.py` | **NEW** | `VbtPortfolioAdapter` / `ExposureSynthesizer`（**唯一 VBT 耦合点**） | 中 | `contracts`, `vectorbt` |
| `scripts/quantlab/evaluation/governance.py` | **NEW** | `ResearchPhase` + G1–G5 相位门 + 冻结声明 + OOS 台账 | 中 | `contracts`, `utils` |
| `scripts/quantlab/evaluation/schema.py` | **NEW** | `EVAL-1.0.0` 常量 + 严格 JSON 编码器（`allow_nan=False`）+ 校验 | 低 | `status` |
| `scripts/quantlab/evaluation/wfe.py` | **NEW** | `aggregate_wfe()` → `wfe_status_counts` / `wfe_distribution` | 低 | `contracts` |
| `scripts/quantlab/evaluation/legacy.py` | **NEW** | `LegacyWfoJsonAdapter` → `LegacyEvaluationView` | 低 | `schema` |
| `scripts/evaluate.py` | **NEW** | CLI 入口（评估单段 / 三段 / 从 WFO JSON） | 低 | `evaluation` |
| `scripts/quantlab/utils.py` | **MODIFY（最小）** | 新增 `write_json_strict()` + `code_version_of_sources()`；**不改既有函数签名与默认行为** | 低 | — |
| `scripts/walk_forward.py` | **MODIFY（受控）** | ① `run_backtest` 委托指标引擎 + 失败路径 `NaN→None+status`；② 可选输出 `wfe_agg`。**不改窗口生成/边界/排序/隔离** | **高** | `evaluation` |
| `scripts/log_result.py` | **NO CHANGE** | `results.tsv` 冻结（Decision B） | — | — |
| `scripts/verify_isolation.py` | **NO CHANGE（Phase 1）** | 保持独立复核原样；未来可扩为全指标 | — | — |
| `scripts/split_engine.py` | **NO CHANGE** | 段校验复用即可 | — | — |
| `configs/*.yaml` | **NO CHANGE** | 参数归人类所有（协议 §49） | — | — |
| `data/splits/*.yaml` | **NO CHANGE** | 回退配置 | — | — |
| `data/**` | **NO CHANGE** | RAW 不可变 | — | — |
| `experiments/**` | **NO CHANGE** | 历史实验记录 | — | — |
| `results.tsv` | **NO CHANGE** | 冻结（Decision B） | — | — |
| `reports/**` | **NO CHANGE（只新增）** | 新产物写入 `reports/evaluation/` | — | — |
| `tests/**` | **NEW** | §14 测试套件 | 低 | — |
| `pytest.ini` | **NEW** | 测试配置 | 低 | — |

### 19.2 `scripts/walk_forward.py` 改动的逐行范围（受控证明用）

| 行区间（当前文件） | 内容 | 是否改动 |
|---|---|---|
| 1–54 | 模块 docstring / 引擎标识 | 加注释（说明委托） |
| 56–108 | 边界检查函数 | ❌ 不动 |
| 116–143 | `sma` / `build_signals` | ❌ 不动 |
| **151–199** | **`run_backtest`** | ⚠️ **改（委托 + 状态）** |
| 202–216 | `close_index_freq` | ❌ 不动 |
| 224–308 | 参数网格 / 排序 | ❌ 不动 |
| 316–362 | `generate_windows` | ❌ 不动 |
| 370–541 | `run_window` | ⚠️ 仅「把 `_status` 并入 `warnings`」 |
| 549–985 | `main` | ⚠️ 可选：追加 `wfe_agg` 键 |
| 988–1218 | 自检 / 工具 | ❌ 不动 |

> **改动面收敛证明**：`git diff` 不可用（非 git 仓库）→ 用「原始文件 sha256 vs 修改后 sha256
> + 逐行 diff 输出」留档，`diff` 仅应命中上表 ⚠️ 行区间。**此 diff 报告必须作为验收材料。**

---

## 20. Migration Plan

### 20.1 顺序（任务书 §28 的 9 步，含安全前置）

```
0. 【基线固化】冻结当前行为
   - 计算并留档 `walk_forward.py` / `utils.py` / `split_engine.py` / `verify_isolation.py` 的 sha256
   - 留档 WFO 产物基线：is_trials.csv sha256 = e49cc249…（既有）
   - 留存当前 JSON/CSV 作为「改动前参照」
        ↓
1. 【契约先行】新增 contracts.py / status.py / schema.py（**纯新增，零副作用**）
   - 此时不接线任何调用方 → 跑全量既有自检确认无影响
        ↓
2. 【指标引擎】新增 metrics.py
   - 先写 tests/unit + tests/negative（**测试先于接线**）
   - 对账测试（§13.3）必须先 PASS，才允许进入第 3 步
        ↓
3. 【单元测试闸门】tests/unit 全绿
        ↓
4. 【段评估】新增 engine.py + governance.py + adapters.py
   - 先只接 IS_Train 跑通 → 再 IS_Validate → 最后 OOS（走 FROZEN 相）
        ↓
5. 【集成测试】tests/integration 全绿（含三段一致性、schema 校验）
        ↓
6. 【WFO 接线】改 walk_forward.py（§12.3）
   - **唯一高风险步骤**
        ↓
7. 【回归测试】tests/regression 全绿（§14.4 逐字节/逐值比对）
        ↓
8. 【验收测试】tests/acceptance 全绿（§22）
        ↓
9. 【WFE 聚合接线】wfe.py 可选接入
```

### 20.2 如何证明「Phase 1 未改变既有回测 / WFO 数值行为」

**四重证据（缺一不可）：**

| 证据 | 方法 | 通过标准 |
|---|---|---|
| **E1 代码面收敛** | 对 `walk_forward.py` 做逐行 diff（原始 sha256 → 新版 sha256） | diff 仅命中 §19.2 的 ⚠️ 行区间 |
| **E2 产物逐字节** | 旧参数临时配置 + `--boundary-policy off` 重跑 → 比对归档 | `is_trials.csv` sha256 **逐字节一致**（`e49cc249…`） |
| **E3 产物逐值** | `windows.csv` 共有列、JSON 5 指标 | 逐格/逐位一致；新增键在**白名单**内 |
| **E4 独立复核** | 跑 `verify_isolation.py` | 6 项全 PASS，自报 `leakage=False` |

**外加 E5（反向证据）：**

| E5 | 方法 |
|---|---|
| **失败路径差异必须被观测到** | 构造一个必然失败的 backtest（如全 NaN close）→ 断言 `sharpe is None` + `status=FAILED`，**不是 NaN**。证明「修复生效」而非「改动没生效」 |

> **E5 与 E2/E3 的关系**：E2/E3 证明**没改坏**；E5 证明**确实改了该改的**。
> 只有两者同时成立，才叫「受控变更」。

### 20.3 自动化产物

- `reports/evaluation/phase1_migration_report.md`：记录 E1–E5 全部证据与哈希
- `reports/evaluation/phase1_line_diff.txt`：`walk_forward.py` 的逐行 diff 原文

---

## 21. Rollback Plan

### 21.1 可逆性保证（全部满足任务书 §29）

| 不可变项 | Phase 1 是否触碰 |
|---|---|
| RAW 数据 | ❌ 未触碰（只读） |
| `DATA_VERSION` (`c20c4abc…`) | ❌ 未变（不重跑 manifest） |
| 历史实验记录 `experiments/**` | ❌ 未写 |
| `results.tsv` | ❌ 未写 |
| OOS 边界（`configs/split_config.yaml`） | ❌ 未改 |
| WFO 参数（`configs/wf_config.yaml`） | ❌ 未改 |
| 策略代码 | ❌ 未改 |
| `configs/**` 全部 | ❌ 未改 |

### 21.2 回滚步骤（按风险面排序）

| 级别 | 触发条件 | 回滚动作 | 影响面 |
|---|---|---|---|
| **R0** | 仅评估层有缺陷 | 删除 `scripts/quantlab/evaluation/` + `tests/` → 系统回到基线 | **零**（新增目录，无人依赖） |
| **R1** | WFO 接线（步骤 6）出问题 | `walk_forward.py` 从基线副本还原（步骤 0 已留 sha256 + 副本） | WFO 恢复原行为 |
| **R2** | WFE 聚合接线出问题 | 移除 `wfe_agg` 键的写入 | WFO 产物回到原键集 |
| **R3** | 部分回滚（只回滚 `run_backtest`） | 恢复 `run_backtest` 原实现；保留 `evaluation/` 包（供独立使用） | 引擎原样，评估层仍可用 |

### 21.3 回滚的可验证性

- **R0/R3 天然可验证**：删掉新目录后跑 `tests/regression` 应全部「找不到模块」，
  而既有自检 `walk_forward.py --self-test` 必须仍 **ALL PASS**。
- **R1 可验证**：还原后 `is_trials.csv` sha256 必须回到 `e49cc249…`。
- **无数据迁移**：Phase 1 不引入任何需要回滚的数据格式迁移 → **回滚是纯代码操作**。

### 21.4 不可回滚点

**无。** Phase 1 不写任何 append-only 产物（除 `oos_evaluation_ledger.json`，
但它是**记录**而非**状态**，回滚代码不影响其历史记录的正确性）。

---

## 22. Acceptance Criteria

### 22.1 任务书 §30 逐项 + 客观判定方法

| # | 验收项 | 判定方法（客观、可自动化） |
|---|---|---|
| A1 | 核心指标有**唯一**权威实现 | `test_no_duplicate_metric_impl.py` PASS；`grep` 证明 `metrics.py` 外无指标公式；`metrics.py` 无 `import vectorbt` |
| A2 | **无静默 NaN** | ① `test_strict_json_encoder` PASS；② 负例测试断言 `value is None` + 非 COMPLETED；③ `json.dump(allow_nan=False)` 在全部产物路径生效 |
| A3 | IS / Validation / OOS 可**独立评估** | `test_segment_three_way` PASS；三段各产出完整 `EvaluationResult`；IS_Validate 有真实指标（非 NOT_PERFORMED） |
| A4 | OOS **不能**影响研究选择 | `test_research_phase_blocks_oos` PASS（`phase=RESEARCH` 读 OOS → `OOSAccessDenied`） |
| A5 | OOS 在**冻结评估**可用 | `test_frozen_phase_allows_oos` PASS（完整冻结声明 → 正常评估） |
| A6 | 评估输出**可机读** | `test_schema_validation` PASS；JSON 可被 `json.load` 严格解析（无 NaN 字面量） |
| A7 | 评估 schema **已版本化** | 产物含 `evaluation_schema_version="EVAL-1.0.0"` + `metric_method_version`；`assert_version_readable` 有测试 |
| A8 | 既有 **WFO 数值行为不变** | E2 sha256 逐字节一致 + E3 逐值一致（§20.2） |
| A9 | 既有**边界校验不变** | `test_boundary_checks_unchanged` PASS（`strict/trim/off` 行为一致） |
| A10 | 历史实验记录**未受触碰** | `experiments/**` 与 `results.tsv` 的 sha256 与步骤 0 基线**逐字节一致** |
| A11 | 所有新增核心指标**有单元测试** | 17 指标 × ≥3 类样本；覆盖率报告（`pytest --cov`）关键模块 ≥90% |
| A12 | 集成测试通过 | `tests/integration` 全绿 |
| A13 | 验收测试通过 | `tests/acceptance` 全绿 |
| **A14** | **确定性**（本设计新增） | 同输入连跑 3 次 → 输出 sha256 逐字节一致 |
| **A15** | **失败路径确实修复**（本设计新增） | E5：失败 backtest → `None` + `FAILED`，**非** NaN |
| **A16** | **annualization 一致性断言生效**（本设计新增） | `annualization_agreement` 字段存在；构造不一致样本 → `WARNING` + `ANNUALIZATION_MISMATCH` |
| **A17** | **概念区分已测试**（本设计新增） | 测试证明「WFO 逐窗 OOS 可读」与「三段 OOS 受相位门管」同时成立（§12.5） |

### 22.2 **不引入任何协议未定义的数值阈值**

| 阈值 | 来源 | 是否新造 |
|---|---|---|
| `min_trades_is` / `min_trades_oos` | `configs/wf_config.yaml`（30 / 10） | ❌ 复用 |
| `denominator_min_abs_sharpe` | 同上（0.1） | ❌ 复用 |
| `REPRO_TOLERANCE = rtol 1e-9, atol 1e-12` | `verify_isolation.py:98`（既有硬编码） | ❌ 提升为具名常量 |
| `MIN_OBS = 2` | std 自由度数学要求（非业务阈值） | ⚠️ **数学必然，非策略阈值** |
| `AF = 365d / bar_delta` | VBT 默认 + 项目现值 | ❌ 复用（待确认 365 vs 365.25） |
| Sharpe 降级 30% / ±20% 邻域 | 协议 §17 / 契约 §19-20 | ⏸ **Phase 2 使用，Phase 1 不涉及** |

> **明确未引入**：任何绩效门槛（如「Sharpe > 1 才算通过」）。
> Phase 1 只**度量**，不**判定策略好坏**。判定门槛属 Phase 2 / 人工。

---

## 23. Deferred Phase 2 Components

### 23.1 全部后置项（任务书 §25）

| # | 组件 | Phase 1 已预留的接口 | Phase 2 待决 |
|---|---|---|---|
| D1 | **Monte Carlo** | `robustness.monte_carlo*` 块 + 引擎暴露 bar 收益与逐笔 PnL | 重采样单元、模拟次数、seed、百分位约定（契约 §18 九项） |
| D2 | **Parameter Stability** | 引擎幂等可重复调用于参数邻域 | ±20% 邻域规则、≤30% 阈值、离散参数替代邻域 |
| D3 | **Parameter Surface** | 同上 | 可视化与 plateau 判定 |
| D4 | **Regime Analysis** | 评估接受外部掩码 | 制度定义（客观、事前后、可复现） |
| D5 | **Stress Testing** | `robustness.stress_test*` | 9 项场景定义 |
| D6 | **Concentration Analysis** | **输入已备**（逐笔含时间/方向/PnL） | Top-N 口径、year/month/asset/regime 分档 |
| D7 | **Multiple Testing** | `statistical.*` 块 | 搜索历史与假设计数的记录方式 |
| D8 | **Trial Count Authority** | `statistical.trial_count*` 六分项字段 | **权威源选型**（Experiment Registry? 从 `is_trials.csv` 重建? 需裁定） |
| D9 | **DSR** | `statistical.dsr*`；且 Phase 1 已产出 skew/kurt | `deflated_sharpe` 安装 + Trial Count 依赖 + 期望最大 Sharpe 假设 |
| D10 | **Risk of Ruin** | `metrics` 结构可扩展 | 头寸规模 / 杠杆假设 |
| D11 | **Autonomous Discovery** | `evaluate_segment()` 纯函数、可批量 | 假设生成、搜索空间执法、候选上限 |
| D12 | **Return Attribution** | 逐笔明细已备 | Leave-Top-N / Long-Short / Asset / Time 归因（协议 §30） |
| D13 | **Benchmark & Baseline** | `benchmark_returns` 契约位预留 | Buy&Hold 等基准数据源（协议 §31） |
| D14 | **Ablation Study** | 引擎可对多策略变体重复调用 | 组件定义（协议 §32） |
| D15 | **PBO / Purged CV** | — | 需多折结构（协议 §33/§34） |
| D16 | **Rolling Stability / Alpha Decay** | 引擎可对滚动窗口重复调用 | 窗口长度、decay 判定（协议 §35） |
| D17 | **Tail Risk (VaR/CVaR)** | bar 收益序列已备 | 置信水平、方法、频率（协议 §36） |
| D18 | **Equity Curve 落盘** | 序列已在内存 | 是否需要持久化（影响历史可重构性） |
| D19 | **Evidence Assessment** | `evidence_assessment*` | 7 维度 × 4 强度标签 |
| D20 | **Report Generator** | 输出契约已设计 | 25 节报告模板实现 |

### 23.2 Phase 1 必须**现在**就做对、否则 Phase 2 要重写的三件事

| # | 事项 | 若做错的后果 |
|---|---|---|
| **P1** | 指标引擎必须**纯函数、无 IO、无随机** | Monte Carlo 需调用上万次 → 有 IO/状态将无法复用 |
| **P2** | 数据契约必须携带 `starting_capital` 与**逐笔明细** | 缺则 CAGR / PF / Concentration / Attribution 全部无法算 |
| **P3** | 状态枚举必须**一期到位**（含 `INVALIDATED`） | 缺则 Phase 2 的「失败条件失效证据」无处安放，必须改 schema（MAJOR） |

---

## 24. Open Questions

**以下问题本设计**不自行决定**，须人工裁定后方可实施。**

| # | 问题 | 本设计的**建议** | 若不裁定会怎样 | 阻塞级别 |
|---|---|---|---|---|
| **Q1** | 是否授权 `walk_forward.py` 的**失败路径**变更（`NaN` → `None` + status）？成功路径逐位不变已由 E2/E3 保证 | 授权。这是消除「静默 NaN」红线违规的唯一入口（Audit P0-5） | 违反协议 §5 / Rule 11；Phase 1 核心目标之一无法达成 | 🔴 **阻断** |
| **Q2** | **Sortino MAR** 取何值？项目无既有约定 | `0.0`（逐 bar），并在输出标记 `UNRATIFIED` | 若自行选定并事后调整 → 违反「不得事后改方法论」（契约 Rule 12） | 🔴 **阻断**（可先带 WARNING 上线） |
| **Q3** | **Turnover** 定义？（项目无既有定义） | `Σ|notional| / mean(equity)`，倍数 | 无定义则不可计算，或各实现各自为政 | 🟡 中 |
| **Q4** | **`code_version` / `strategy_version`** 命名方案（**项目非 git 仓库**） | `CODE-<sha256(srcs)[:16]>` / `STRAT-<sha256(策略文件)[:12]>` | 契约 §55 的 7 要素复现无法成立 | 🟡 中 |
| **Q5** | 当前/历史实验的 **`evaluation_tier`** 取值？（契约 §4） | Phase 1 **不填**，置 `NOT_PERFORMED` + reason | tier 决定必需组件范围，影响「哪些可以 NOT_PERFORMED」的合规性 | 🟡 中 |
| **Q6** | 重跑历史实验以重建评估（尤其 OOS 段）是否允许？**须新建 Experiment ID 还是复用历史 ID？** | 允许重跑 IS_Train；OOS 重跑须走 FROZEN 相 + 台账 + **新建 ID** | 历史实验将永远只有 5 指标（评估价值受限） | 🟡 中 |
| **Q7** | 年化基准 **365 天 vs 365.25 天**？ | **沿用 365**（VBT 默认 + 项目现值）；改会破坏历史可比性 | 若将来改，会导致新旧 Sharpe 不可比 | 🟢 低 |
| **Q8** | `results.tsv` 表头是否统一为协议 §12.1 的 9 列？ | Phase 1 **不动**（Decision B 冻结）。若要统一，须单独立项做**受控迁移** | 台账仍与协议不一致（已知并已记录） | 🟢 低（Decision B 已裁定冻结） |
| **Q9** | `configs/search_space.yaml` 是死配置还是应接入？`max_trials_total: 16` / `max_candidates: 3` | 维持不接入；Trial Count 权威源裁定（D8）时一并处理 | 影响 D8 与协议 §24 | 🟢 低 |
| **Q10** | 是否把 `oos_evaluation_ledger.json` 放在 `experiments/`？（该目录现属 WFO 产物） | 放 `experiments/` 单文件，命名带 `ledger` 以示区分；或改放 `reports/` | 目录语义混淆 | 🟢 低 |

### 24.1 可先上线、后裁定的事项

以下三项**不阻断实施**，可按建议值先行并带显式 `UNRATIFIED` 标记（可审计、可回溯）：
**Q2（MAR）**、**Q3（Turnover）**、**Q7（365 天）**。

以下**必须裁定**：**Q1**（否则无法达成 A2/A15 验收）、**Q4**（否则契约 §55 无法满足）。

---

## 附录 A：本设计的证据清单

| 证据 | 位置 / 命令 | 用途 |
|---|---|---|
| VBT 年化因子 8760/35040/2190/365 | 本设计实测（§2.2a） | §5.4 Sharpe Contract |
| `vbt.settings.returns['year_freq'] = '365 days'` | 实测 | §5.4 / §24 Q7 |
| Sharpe 复现差 7.1e-14 | 实测（§2.2b） | §13.3 对账矩阵 |
| MDD 复现差 5.6e-16 | 实测 | §5.6 / §13.3 |
| `eq.iloc[0]=9985.02 ≠ init_cash=10000` | 实测（§2.2c） | **J3** / §4.2C |
| `sum(PnL) == final - init` | 实测（§2.2d） | §5.7 PnL 语义 |
| `Entry Fees + Exit Fees = 1031.98` | 实测 | §5.7 `transaction_costs` |
| `records_readable` 14 列 | 实测 | §4.2B |
| `pf.position()` 不存在 | 实测（AttributeError） | §4.2E |
| 项目非 git 仓库 | `git rev-parse` → fatal | §15.4 / Q4 |
| `read_allowed_research_phase` 无消费者 | `grep` → 0 命中 | §8.2 |
| `is_trials.csv` sha256 `e49cc249…` | 既有基线 | §20.2 E2 |
| scipy 1.18.1 已装；statsmodels/deflated_sharpe 未装 | 实测 | §23.1 D9 |

## 附录 B：与三项上游决策的一致性核对

| 决策 | 要求 | 本设计如何满足 |
|---|---|---|
| **Decision A**（VBT vs FT 无需求数值等价；`KNOWN_ENGINE_DIFFERENCE` 非阻断；不再追 funding/mark） | 不要求两引擎指标相等 | ✅ 设计**引擎无关**：`metrics.py` 不 import VBT；VBT 只是当前 adapter。**未提及、未设计**任何 funding_rate / mark_price 追查 |
| **Decision B**（`results.tsv` 18 列冻结） | 不改/不删/不重排/不覆盖/不强制套协议 schema | ✅ §19.1 `results.tsv` = **NO CHANGE**；§9.3 明确不写；变化走「版本化/映射」方式（`LegacyEvaluationView` + `EVAL-1.0.0`） |
| **Decision C**（诊断跑批不入台账/不入 Trial Count/不入 DSR/属 reports） | 诊断归 `reports/` | ✅ §9.3 产物落 `reports/evaluation/`；§12 集成不修改台账；诊断数据**不**进评估台账 |
| **Decision D**（OOS 不得影响研究，但冻结评估必须可用；不设一刀封锁） | 两相模型 | ✅ §8 相位门（gate）而非锁；G1 拒研究相、G2–G5 允冻结相；§8.5 明确不实现一刀封锁 |

## 附录 C：实施纪律声明

本设计任务中**未执行**以下任何操作：

- ❌ 未写入任何实现代码（`scripts/` 无新增/修改文件）
- ❌ 未修改任何现有源码
- ❌ 未修改 `configs/` / `data/splits/`
- ❌ 未修改 `experiments/` / `results.tsv` / `reports/` 既有文件
- ❌ 未修改策略代码
- ❌ 未改变 WFO 参数 / 切分日期 / OOS 边界
- ❌ 未以研究目的访问 OOS
- ❌ 未启动策略发现
- ❌ 未计算任何新的研究结果
- ❌ 未伪造任何缺失指标

**本设计中的全部 VectorBT 数值均来自读取型探测**
（构造合成序列 → 读取 VBT 输出 → 反推口径），
**未修改任何项目文件，未产生任何持久化产物**。

**唯一产出：本文件。**

---

**设计到此结束。等待显式授权后方可进入实施。**

> 实施前须先裁定 **Q1** 与 **Q4**（§24.1），
> 其余问题可按建议值先行并带 `UNRATIFIED` 标记。
