# Phase 2 — P1 Performance 实现审计报告

**报告版本**：`P1-PERF-AUDIT-1.0.0`
**生成时间（UTC）**：2026-09-23
**授权依据**：《Phase 2 — P1 Performance Implementation Authorization》§1–§31
**代码版本锚**：`code_version = f70fddc25e71be05bcb54e2ccfff51fce92973cb7beab468cfe294fa14ce736d`
**上一锚点**：DSR 交付时 `code_version = ca2966b5…`（Phase 1.5 为 `532155fc…`）

---

## §1 Scope（范围）

本次授权的实现范围**严格限定**为 **P1 Performance Metrics Engine**。

### §1.1 已实施

| 项 | 内容 | 状态 |
|---|---|---|
| 指标引擎 | `scripts/quantlab/evaluation/metrics.py`（授权 §3 的 14 项最小指标集） | 已实施 |
| 统一契约 | `{value, status, reason, method_version, unit, ratification, n_observations, …}` | 已实施 |
| 失败契约 | `value=null + status(NOT_PERFORMED / INSUFFICIENT_DATA / NOT_APPLICABLE / FAILED) + reason` | 已实施 |
| 生产接线 | `walk_forward` → `evaluation.projection` → `metrics.py` → 结构化指标输出 | 已接线（Phase 1.5 建立，P1 验证未破坏） |
| 边界测试 | 13 类退化输入 × 14 项指标的真实测试矩阵 | 已实施（39 项） |
| 多周期对账 | 15m / 1h / 4h / 1D × 多随机种子 | 已实施（30 项） |

### §1.2 明确**未**实施（授权 §1/§28）

`P2 Risk`、`P3 OOS/Generalization`、`P4 Walk-Forward 增强`、`P5 Monte Carlo`、`P6 Multiple Testing`、`P7 Parameter Stability`、`P8 Regime`、`P9 Stress`、`P10 Concentration/Risk of Ruin`、`Autonomous Discovery` — **全部零实现**。

围栏由 `tests/acceptance/test_acceptance_criteria.py::test_no_phase2_features_were_implemented` 强制：禁止出现
`monte_carlo` / `parameter_stability` / `deflated_sharpe` / `regime` / `stress` / `concentration` / `risk_of_ruin`
模块文件；并以 **AST 扫描**（而非子串扫描）确认无 `deflated_sharpe` / `statsmodels` 导入。该测试在本轮全量套件中通过。

> **DSR 不因 `DSR_READY` 自动扩权**：`P1` 期间 DSR 保持 `NOT_PERFORMED`，未接入生产链路（见 §13.1）。

---

## §2 Metrics Implemented（已实现指标）

授权 §3 的 14 项最小指标集**全部实施且全部可计算**：

| # | 指标 | 授权条款 | 实现函数 | 生产可用 |
|---|---|---|---|---|
| 1 | Total Return | §5 | `metrics.total_return` | ✅ |
| 2 | CAGR | §6 | `metrics.cagr` | ✅ |
| 3 | Annualized Return | §7 | `metrics.annualized_return` | ✅ |
| 4 | Volatility | §8 | `metrics.volatility` | ✅ |
| 5 | Sharpe | §9 | `metrics.sharpe` | ✅ |
| 6 | Sortino | §10 | `metrics.sortino` | ✅（`UNRATIFIED`） |
| 7 | Max Drawdown | §11 | `metrics.max_drawdown` | ✅ |
| 8 | Calmar | §12 | `metrics.calmar` | ✅ |
| 9 | Profit Factor | §13 | `metrics.profit_factor` | ✅ |
| 10 | Win Rate | §14 | `metrics.win_rate` | ✅ |
| 11 | Average Win | §15 | `metrics.average_win` | ✅ |
| 12 | Average Loss | §15 | `metrics.average_loss` | ✅ |
| 13 | Trade Count | §16 | `metrics.trade_count` | ✅ |
| 14 | Turnover | §17 | `metrics.turnover` | ✅（`UNRATIFIED`） |

**附带支撑指标**（Phase 1/1.5 既有，P1 未改动）：`max_drawdown_duration`、`recovery_time`、`transaction_costs`、
`downside_deviation`、`average_drawdown`、`longest_underwater_period`、`skewness`、`kurtosis_excess`、
`kurtosis_raw`、`worst_period_return`、`best_period_return`。

生产 payload 每个段产出 **25 项指标**（`PHASE1_METRICS` 17 + `SUPPORTING_METRICS` 8），真实数据上
`I1–I8` 违规 **0 条**（§8.3）。

**§11「最差回撤期间」的可定位性**（P1 补齐验证）：该四项要求由三处共同满足 —
`max_drawdown` 返回 `peak_date` / `trough_date`（最深回撤区间的峰值与谷底）、
`max_drawdown_duration` 返回峰值→谷底自然日、`recovery_time` 返回谷底→首次收复自然日 +
`recovery_date`；`drawdown_analysis()` 另暴露完整 `episodes` 与 `max_dd_episode`。
本轮新增测试 `test_worst_drawdown_period_is_named_and_locatable` 用可手算的 7 点权益曲线
逐一定位（峰 `2024-01-03` 130 → 谷 `2024-01-04` 91 → 收复 `2024-01-07`），
并验证 `max_dd_episode` 与 `max_drawdown` 的日期/深度逐位一致。

---

## §3 Mathematical Definitions（数学定义）

| 指标 | 公式 | 口径要点 |
|---|---|---|
| Total Return | `ending_capital / starting_capital - 1` | 分母**显式** `starting_capital`，**永不** `equity[0]`（§5） |
| CAGR | `(ending/starting) ** (1/years) - 1` | `years = (index[-1] - index[0]) / YEAR_DAYS(365)`，**不由 bar 数推算**（§6） |
| Annualized Return | `mean(bar_return) * AF` | **算术**外推，无复利假设（§7） |
| Volatility | `std(bar_return, ddof=1) * sqrt(AF)` | 默认 `ddof=1`，逐 bar 收益（§8） |
| Sharpe | `(mean(r) - rf_bar) / std(r, ddof=1) * sqrt(AF)` | `rf_bar = risk_free_annual / AF`；回显 `risk_free_rate_annual` / `_per_bar` / `return_frequency` / `volatility_estimator`（§9） |
| Sortino | `(mean(r) - MAR) / DD * sqrt(AF)`，`DD = sqrt(mean(min(r-MAR,0)^2))` | `MAR=0.0` 但 `UNRATIFIED` → `WARNING` + `MAR_CONVENTION_UNRATIFIED`（§10） |
| Max Drawdown | `(equity / equity.cummax() - 1).min()` | **带符号（负）**，基准为计价货币权益曲线（§11） |
| Calmar | `CAGR / abs(MDD)` | `MDD == 0` → `NOT_APPLICABLE / ZERO_DRAWDOWN`，**无除零、无 inf**（§12） |
| Profit Factor | `Σ PnL(+) / abs(Σ PnL(-))` | 净口径（PnL 已扣费）；`gross_loss == 0` → `NOT_APPLICABLE / NO_LOSING_TRADES`，**不写 Infinity**（§13） |
| Win Rate | `wins / closed_trades_with_valid_pnl` | 默认 `closed` 口径；`positions` 口径显式可辨（§14） |
| Average Win / Loss | `mean(PnL | PnL>0)` / `mean(PnL | PnL<0)` | 已平仓、净口径；无对应交易 → `INSUFFICIENT_DATA`/`NOT_APPLICABLE`，**不写 0**（§15） |
| Trade Count | `closed_trades`（默认） | 同时暴露 `entries` / `exits` / `closed_trades` / `open_trades` / `total_positions`（§16） |
| Turnover | `sum(abs(Size*(entry+exit price))) / mean(equity)` | 单位 = 倍数（x）；`UNRATIFIED` → `WARNING`；回显 `turnover_definition` / `_formula` / `_unit` / `_source` / `_status`（§17） |

### §3.1 §7 CAGR vs Annualized Return — **不是同一个定义**（P1 补齐）

授权 §7 要求「必须澄清是否同一定义；若两字段都保留，必须在 reason/文档中说明区别」。本轮**两个通道都补齐**：

1. **代码文档（docstring）**：`cagr` 与 `annualized_return` 互相交叉引用，并以对照表说明
   `cagr` 为**几何复利**（仅依赖首末权益 + 实际观测跨度）、`annualized_return` 为**算术逐 bar 外推**
   （仅依赖逐 bar 均值 + 年化因子）。
2. **机器可读文档**：`metric_methods_documentation()` 新增键 `cagr_vs_annualized_return`
   （`same_definition: false`，两侧的 `formula` / `compounding` / `duration_source` / `depends_on`，
   以及 `convergence` / `divergence`）。该键随评估 payload 落盘，可被独立审计。

**收敛条件的精确表述（本轮修正的错误主张）**：二者**不存在精确等价点**，仅在 `r -> 0` 的一阶极限下重合
（`(1+r)^AF - 1 = r*AF + O(r^2 * AF)`）。此前文档曾写作「恰好一年且恒定收益时相等」——
该主张**是错的**，已在正文与 `metric_methods_documentation()` 中同时改正，并由
`test_cagr_and_annualized_return_agree_only_to_first_order` 锁定反例：
`r=2e-4`、恰好 1 年（AF=8760）时 `cagr=4.766` vs `annualized_return=1.752`，相对差 >100%。

---

## §4 Input Contract（输入契约）

- **输入构造**：`EvaluationInput`（frozen dataclass）+ `build_input_from_arrays()` 便利构造器。
- **权威年化**：`resolve_annualization(timeframe, index)` — 权威来源是**配置 timeframe**，
  索引仅用于暴露分歧（不一致 → `WARNING` + `ANNUALIZATION_MISMATCH`）。缺 `timeframe` 时
  **拒绝推断**并抛 `EvaluationInputError`（授权 §3 禁止从索引推断权威年化）。
- **时间轴**：`DatetimeIndex` 必须 UTC、单调、无重复；naive/非 datetime/乱序/重复一律拒绝。
- **段**：`IS_Train` / `IS_Val` / `OOS`，半开 `[start, end)`。
- **逐笔口径**：`TRADE_BASIS_CLOSED`（默认）与 `TRADE_BASIS_POSITIONS`（VBT 等价）**都必须显式命名**，
  口径写入每个指标结果的 `trade_basis` 字段，禁止无标注引用。
- **起始资金**：必须显式传入且 `> 0` 且有限。验证链路为
  `contracts.validate_input`（结构性，字符串错误）→ `adapters.from_portfolio`（缺失时抛
  `PortfolioExtractionError`，**拒绝用 `equity[0]` 顶替**）→ 指标层 `FAILED` 兜底。

### §4.1 P1 修复：I4 受控失败码白名单缺口（**真实缺陷**）

| 项 | 内容 |
|---|---|
| **现象** | `total_return` / `cagr` / `calmar` 在起始资金为 `0` / 负 / `NaN` / `inf` 时返回 `FAILED + MISSING_STARTING_CAPITAL`；该理由码**不在** `schema.validate_metric_result` 的 I4 白名单内 ⇒ **违反 I4** |
| **检出方式** | 穷举敌意输入（22 个场景 × 25 个指标）后对每个结果调用 `validate_metric_result`：修复前 **12 条 I4 违规**，修复后 **0 条** |
| **修复** | `scripts/quantlab/evaluation/schema.py`：把内联元组提为具名常量 **`FAILED_REASON_CODES`**（并导出），补入 `ReasonCode.MISSING_STARTING_CAPITAL` |
| **行为变更** | **无**。修复只放宽校验白名单，不改变任何指标已产出的 `value` / `status` / `reason`；`MISSING_STARTING_CAPITAL` 本就是 `ReasonCode` 登记的受控码，且被 `validate_input` 与 `adapters` 共同使用 |
| **回归锚点** | `test_invalid_starting_capital_fails_closed_for_every_stakeholder`（4 个非法值 × 3 指标 × I4 校验）、`test_failed_reason_codes_are_always_controlled_codes`（全谱系前向闸门） |

> **前向防护**：`test_failed_reason_codes_are_always_controlled_codes` 对全部 25 项指标在 15 个退化场景下
> 收集所有 `FAILED` 理由码，断言其必为 `FAILED_REASON_CODES` 的子集——未来新增指标若误用自由文本 reason
> 会被立即抓住。

---

## §5 Production Wiring（生产接线）

授权 §20 要求确认链路 **`Backtest → metrics.py → Structured Metrics → Evaluation Output`**，
且 VBT **不得**成为生产数值来源。

**证据（可复现）**：

1. **来源声明**：`walk_forward.run_backtest(..., provenance_sink=…)` 产出的 provenance 声明为
   - `engine = "quantlab.evaluation.metrics"`
   - `metric_values_source = "canonical_engine"`
   - `vectorbt_role = "portfolio_simulation_and_reconciliation_only"`
   - `trade_basis = "positions"`（已发布口径）、`default_trade_basis_when_unspecified = "closed"`
   ▶ 验收测试 `tests/acceptance/test_phase15_behavioral_acceptance.py::test_A31_canonical_engine_is_the_metric_authority_for_wfo`（本轮通过）
2. **单一权威实现**：`metrics.py` 内 `vectorbt` 字样仅出现在**文档字符串中的禁令陈述**（第 4 行
   「**不得 import vectorbt**」），无任何 import。`scripts/quantlab/evaluation/` 包内**仅** `adapters.py`
   可 import vectorbt —— 由 `test_only_adapters_may_reference_vectorbt`（AST/行首扫描）强制。
   该规则的作用域是 `evaluation/` 包；`scripts/quantlab/utils.py:723` 有一处 **guarded 可选版本探测**
   `try: import vectorbt as vbt`（写入环境指纹），属评估层之外的既有行为，非 P1 引入、不参与任何数值计算。
3. **换权威 ≠ 换数值**：A31 同时断言 canonical 与 VBT 在 `total_return` / `sharpe` / `max_drawdown`
   上差 ≤ `1e-12`，`trades` 整数完全相等。
4. **`projection.py`** 在输出中落盘 `vectorbt_role = "portfolio_simulation_and_reconciliation_only"`，
   使「VBT 只是参照」这一事实随产物可审计。
5. **P1 对 `walk_forward.py` 的改动量 = 0**（见 §11.1 足迹）⇒ 授权 §21「若改动则必须停下报告」的前置条件不成立。

---

## §6 OOS Governance（OOS 治理）

- **两相模型**：`RESEARCH`（研究相，**禁读 OOS**）与 `FROZEN_EVALUATION`（冻结评估相，OOS 门层面可达）。
- **强制点**：唯一数据切片咽喉 `utils.slice_range()` 调用 `access.guard_range()`；`load_segment()` /
  `declared_segment_range()` 为受治理读原语。**不存在** `utils.load_close()` / `slice_range()` 旁路。
- **实测（真实数据）**：
  - `RESEARCH` 相下读取 `OOS` 段 → 抛 `access.SegmentAccessDenied`（**内核级拒绝**，非「约定不读」）；
  - `FROZEN_EVALUATION` 相下 OOS 段**门层面可达**，且该测试**不实际读取**任何 OOS 数据（零数据消耗）；
  - 真实 payload `oos_integrity_status = "NOT_ACCESSED_IN_RESEARCH_PHASE"`。
- **历史产物资格**：`reports/evidence-eligibility/historical_oos_boundary_violations.json` 中 **6 条**记录
  全部仍为 `status = HISTORICAL_OOS_BOUNDARY_VIOLATION`、`oos_evidence_eligible = false`；
  其中 WF_04 / WF_05 / WF_06 保持越界定性，**未被 P1 授予任何 OOS 证据资格**。
- 覆盖套件：`tests/integration/test_segments_and_oos.py`（18 项）+ `test_real_parquet_end_to_end.py`
  中的相位门用例，本轮**全部通过**。

---

## §7 VBT Reconciliation（与 VectorBT 对账）

授权 §24 要求**多周期 / 多随机种子 / 多样本量**。本轮新增 30 项参数化测试
（`tests/integration/test_vbt_reconciliation.py`，累计该文件 **64 项**）。

**契约阈值**：`TOL = 1e-12`。**未为迎合阈值而修改任何公式。**

### §7.1 多周期多样本对账（最坏绝对偏差）

| 项目 timeframe | VBT freq | n | seed | AF | ΔSharpe | ΔVolatility | ΔMaxDD | ΔTotalReturn | ΔWinRate | ΔCount |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1h | `1h` | 3000 | 7 | 8760 | 7.11e-14 | 1.18e-15 | 5.55e-16 | 2.78e-17 | 0.00e+00 | 0 |
| 4h | `4h` | 1500 | 7 | 2190 | 2.75e-14 | 2.22e-16 | 1.67e-15 | 2.78e-17 | 0.00e+00 | 0 |
| 1D | `1D` | 500 | 7 | 365 | 7.99e-15 | 1.73e-17 | 1.11e-15 | 0.00e+00 | 0.00e+00 | 0 |
| 15m | `15min` | 4000 | 42 | 35040 | 0.00e+00 | 1.94e-16 | 4.77e-15 | 0.00e+00 | 0.00e+00 | 0 |
| 1h | `1h` | 600 | 42 | 8760 | 1.78e-15 | 2.36e-16 | 5.55e-16 | 1.04e-17 | 0.00e+00 | 0 |
| 4h | `4h` | 250 | 99 | 2190 | 2.00e-15 | 2.78e-17 | 8.88e-16 | 4.86e-17 | 0.00e+00 | 0 |
| **最坏** | | | | | **7.105e-14** | **1.180e-15** | **4.774e-15** | **4.857e-17** | **0** | **0** |

- 年化因子与 VBT 从 `freq` 推出的 bars-per-year **逐位一致**（35040 / 8760 / 2190 / 365）。
- `trade_count` 与 VBT `pf.trades.count()` **整数精确相等**；`win_rate` **逐位相等**。
- 全部指标最坏偏差 ≤ `7.11e-14` < `TOL(1e-12)` ⇒ **无需登记预期分歧**。

### §7.2 词元差异登记（真实踩坑，非理论）

VBT 的频率词元与项目 timeframe **不同名**：项目 `15m` 在 VBT 中必须写 `15min`（`freq="15m"` 抛
`Invalid frequency: 15m`）；`1d` 在新版 VBT 已废弃，须写 `1D`。测试以显式
`(our_tf, vbt_freq, n, seed)` 元组承载该映射，避免「对账通过」掩盖口径错配。

---

## §8 Real Data Validation（真实数据验证）

授权 §23 要求「至少使用真实 parquet 进行端到端验证，不得只用 synthetic fixture」。

### §8.1 数据源

`data/raw/binance/futures/` 下 **8 个真实 parquet**：
`BTC_USDT_USDT-{15m,1d,1h,4h}-futures.parquet`、`ETH_USDT_USDT-{15m,1d,1h,4h}-futures.parquet`。

本轮真实链路取 `BTC/USDT:USDT` `1h` `IS_Train` 段：

- 观测数 **10,920 根**，区间 `2024-01-01 00:00:00+00:00` … `2025-03-30 23:00:00+00:00`
- 声明区间（半开）`[2024-01-01 00:00, 2025-03-31 00:00)` ⇒ `index[0] >= start` ∧ `index[-1] < end` ✅
- 信号口径与 WFO 引擎一致（双均线 12/26 交叉），并**按契约 `.shift(1).fillna(False)`**

### §8.2 授权 §3 的 14 项在真实数据上的实际取值

| 指标 | status | value | reason | ratification |
|---|---|---:|---|---|
| total_return | COMPLETED | -0.389829 | — | RATIFIED |
| cagr | COMPLETED | -0.327219 | — | RATIFIED |
| annualized_return | COMPLETED | -0.330698 | — | RATIFIED |
| volatility | COMPLETED | 0.362190 | — | RATIFIED |
| sharpe | COMPLETED | -0.913051 | — | RATIFIED |
| sortino | **WARNING** | -1.297895 | `MAR_CONVENTION_UNRATIFIED` | **UNRATIFIED** |
| max_drawdown | COMPLETED | -0.503177 | — | RATIFIED |
| calmar | COMPLETED | -0.650305 | — | RATIFIED |
| profit_factor | COMPLETED | 0.810342 | — | RATIFIED |
| win_rate | COMPLETED | 0.334746 | — | RATIFIED |
| average_win | COMPLETED | 210.835825 | — | RATIFIED |
| average_loss | COMPLETED | -130.919245 | — | RATIFIED |
| trade_count | COMPLETED | 236.0 | — | RATIFIED |
| turnover | **WARNING** | 473.328258 | `TURNOVER_CONVENTION_UNRATIFIED` | **UNRATIFIED** |

**14 项全部产出**（无一 NOT_PERFORMED）；`cagr < annualized_return`（-0.3272 vs -0.3307），
与 §3.1 的「几何复合 vs 算术外推」区分一致（该样本年化为负、波动大，两定义方向相同但数值可辨）。

### §8.3 真实数据上的 VBT 对账与契约体检

| 指标 | 本引擎（canonical） | VectorBT | 绝对偏差 |
|---|---:|---:|---:|
| sharpe | -0.9130507523173219 | -0.9130507523173655 | **4.363e-14** |
| max_drawdown | -0.5031770982999322 | -0.5031770982999306 | 1.554e-15 |
| total_return | -0.38982913589177837 | -0.389829135891778 | 3.886e-16 |
| volatility | 0.3621898542833419 | 0.3621898542833255 | 1.638e-14 |
| win_rate | 0.3347457627118644 | 0.3347457627118644 | **0.000e+00** |
| trade_count | 236.0 | 236.0 | **0.000e+00** |

- **指标总数 25**，`I1–I8` 违规 **0 条**；`evaluation_status = COMPLETED`
- `ratification_summary` 正确登记 `unratified_metrics = ["sortino","turnover"]`，`n_unratified = 2`
- 真实数据 E2E 测试文件 `test_real_parquet_end_to_end.py` 本轮 **10 项全通过**，其中包括
  「真实 RAW 文件不被修改」「不污染 `results.tsv` / `svgresults.tsv` / `experiments/` / `data/`」

---

## §9 Edge Case Tests（边界测试）

授权 §23 逐项对照。**新增真实测试模块** `tests/unit/test_p1_performance_gaps.py`（39 项），
另在 `test_vbt_reconciliation.py` 新增 30 项。**全部断言基于真实构造的输入与真实计算结果，无源码字符串检查。**

### §9.1 授权 §23 要求项 × 覆盖

| # | 要求 | 覆盖测试 | 关键断言 |
|---|---|---|---|
| 1 | empty data | matrix + `test_empty_data_yields_no_numbers_anywhere` | 14 项均 `value=None` 且必有 `reason` |
| 2 | single bar | matrix + `test_single_bar_std_metrics_are_insufficient_not_zero` | std 类 `INSUFFICIENT_DATA`/`INSUFFICIENT_OBSERVATIONS`（`min_obs=2`）；`total_return=0.0` 有定义 |
| 3 | zero volatility | matrix + `test_zero_volatility_sharpe_not_applicable_not_infinity` | `volatility=0.0`；`sharpe=NOT_APPLICABLE/ZERO_VOLATILITY`；**不写 inf、不写 0** |
| 4 | zero drawdown | matrix + `test_zero_drawdown_calmar_not_applicable_and_no_division_by_zero` | `mdd=0.0`；`calmar=NOT_APPLICABLE/ZERO_DRAWDOWN`（无除零） |
| 5 | no trades | matrix + `test_no_trades_reports_no_trades_not_zero_profit_factor` | `trade_count=NO_TRADES`；**不写 `profit_factor=0`** |
| 6 | all winning trades | matrix + `test_all_winning_trades_profit_factor_not_applicable_not_infinity` | `PF=NOT_APPLICABLE/NO_LOSING_TRADES`；`gross_loss=0.0`；**不写 Infinity** |
| 7 | all losing trades | matrix + `test_all_losing_trades_win_rate_zero_and_average_win_undefined` | `win_rate=0.0`（**有定义**）；`average_win=NOT_APPLICABLE/NO_WINNING_TRADES`（**不写 0**） |
| 8 | open trade | matrix + `test_open_trade_is_excluded_from_closed_metrics` | closed 口径 `trade_count=0.0`、`open_trades=2`；依赖收益分布的指标 `NO_TRADES`；`positions` 口径下 `count=2`、`win_rate=0.5` |
| 9 | NaN | matrix + `test_nan_returns_are_dropped_and_counted_never_imputed` | 丢弃并**计数披露**（`returns_dropped=299`），**绝不插值** |
| 10 | inf | matrix + `test_infinite_returns_fail_closed_not_infinity` | 4 项 std/收益类 `FAILED/NON_FINITE_INPUT`，`value=None` |
| 11 | zero starting capital | matrix + `test_invalid_starting_capital_fails_closed_for_every_stakeholder` | `FAILED/MISSING_STARTING_CAPITAL` + I4 合规 |
| 12 | negative starting capital | 同上（`-10000.0`） | 同上 |
| 13 | insufficient observations | matrix + `test_min_observations_boundary_is_exactly_two` + `test_insufficient_observations_degrades_std_metrics` | 1 根 → 降级；2 根 → 可达 `MIN_OBS`（波动率有定义、`n_observations=2`） |

**额外**（超出授权列举，为完整性而加）：
`non_finite_starting_capital`（NaN）、`trades_table_empty`、`inf_in_returns`、
`failed_reason_codes_are_always_controlled_codes`（I4 全谱系前向闸门）。

### §9.2 矩阵式契约体检

`test_p1_edge_case_matrix_holds_unified_contract` 以 **15 个退化场景 × 14 项指标** 参数化，
对每个结果调用 `schema.validate_metric_result` 并要求 **零违规**，同时断言
「非有限值永不出现」与「值-状态双向绑定」（`value!=None ⟺ status ∈ {COMPLETED, WARNING}`）。

---

## §10 A/B Regression（A/B 回归）

**执行**：`vbt/.venv/Scripts/python.exe reports/evaluation/regression/refresh_ab.py`
（pristine = 反向还原改动前语义；patched = 当前冻结代码；**完全相同的配置**对照运行）
**载明阈值**：`rtol = atol = 1e-12`；逐笔字段（`eligible` / `oos_touched_for_selection` /
`parameters_locked` / `status` / `trades` / `wfe_status` / `win_rate` / `window_id`）要求**精确相等**。

### §10.1 结果：**结论 PASS**

| 产物 | 数值单元格 | 逐位相同 | 比率 | 最大绝对偏差 | 既有值差异 | 新增键 | 精确字段违规 |
|---|---:|---:|---:|---:|---:|---:|---:|
| `walk_forward_rolling.json` | 221 | 161 | 0.7285 | 2.736e-13 | **0** | 10 | **0** |
| `walk_forward_rolling_windows.csv` | 127 | 79 | 0.6220 | 2.771e-13 | **0** | 0 | **0** |
| `walk_forward_rolling_is_trials.csv` | 2240 | 1495 | 0.6674 | 7.949e-14 | **0** | 0 | **0** |
| `walk_forward_expanding.json` | 222 | 160 | 0.7207 | 1.501e-13 | **0** | 10 | **0** |
| `walk_forward_expanding_windows.csv` | 128 | 81 | 0.6328 | 1.510e-13 | **0** | 0 | **0** |
| `walk_forward_expanding_is_trials.csv` | 2240 | 1496 | 0.6679 | 1.039e-13 | **0** | 0 | **0** |

- **`json_substantively_identical` 六项全为真**；**既有值差异 0 条** ⇒ 无静默改写。
- 逐位相同比率 0.62–0.73、最大偏差 ~1e-13，与 Phase 1.5 建立的对账契约一致
  （根因：canonical 引擎与 VBT 浮点求和顺序不同，末位差异不可避免，故契约取 ≤1e-12）。
- 新增键仅有 `$.windows[*].canonical_provenance`、`$.metric_authority`、`$.trial_ledger`
  ——**均为 Phase 1.5/Q5 既有的 additive 迁移键**，本轮被 pristine 剥离后重新显形；
  **P1 未新增任何 WFO 产物键**。
- CSV 未逐字节相同 ⇒ 与 Phase 1.5 相同，属**已登记的契约迁移**（CSV 含浮点数值列），
  非 P1 引入的漂移；结构（列集合/行数/非数值单元格）完全一致。

### §10.2 P1 的 additive 变更登记（授权 §25）

P1 唯一的 additive 输出变更是 **评估 payload 的 `metric_methods` 新增键 `cagr_vs_annualized_return`**
（§3.1）。该键**不进入 WFO 产物**（故未出现在 §10.1 的新增键列表），仅落在评估 payload 的
`metric_methods` 中；既有键与既有数值**零改动**。按 §25「新字段必须纯附加」要求，此处显式列举。

---

## §11 Historical Asset Integrity（历史资产完整性）

### §11.1 P1 改动足迹（授权 §26）

以修改时间与哈希双向核对，P1 的**生产代码足迹恰好 3 个文件**，测试足迹 2 个文件：

| 文件 | 类型 | sha256（P1 后） | 说明 |
|---|---|---|---|
| `scripts/quantlab/evaluation/metrics.py` | 修改 | `a62aa12c397d07b39f6e3f4d239befac25e339792ef77813e97a34bbe95ee342` | §7 口径文档（docstring + `cagr_vs_annualized_return`）。**无行为变更** |
| `scripts/quantlab/evaluation/schema.py` | 修改 | `a922b789c6ec2c1d2de88a7b45e9c2b770da9bedca77f772583fc016c4f316c7` | 提出并补全 `FAILED_REASON_CODES`（§4.1）。**无行为变更** |
| `scripts/quantlab/evaluation/__init__.py` | 修改 | `66aa00e0a664a7d7bad1d7692a3b2f07b4700490770fc37d4f492f9654e1c939` | 导出 `FAILED_REASON_CODES` |
| `tests/unit/test_p1_performance_gaps.py` | 新增 | `e8c4076c79c5036b07338a581d4c96211030002749a494d295a44da2c6024810` | 39 项边界/缺口测试（541 行） |
| `tests/integration/test_vbt_reconciliation.py` | 修改 | `2218940a7b2bc1a1e718d526004e41da3d52e8f714290b9eb3f9d2dc11cc5a43` | 新增 §24 多周期对账 30 项 |

**未触碰**：`scripts/walk_forward.py`、`scripts/quantlab/utils.py`、`scripts/verify_isolation.py`、
`scripts/split_engine.py`、`scripts/log_result.py`、`configs/**`、`data/**`、`experiments/**`、
`results.tsv`、任何策略文件。

### §11.2 哈希复核结果

以 `reports/evaluation/phase1_baseline.json`（Phase 1 冻结基线）与
`reports/evaluation/phase15_changed_files.json`（Phase 1.5 声明变更）为**双重对基准**：

| 类别 | 文件数 | 结果 |
|---|---:|---|
| `phase1_baseline.json` 中、未被 Phase 1.5 声明修改的文件 | 13 | 全部 **OK**（含 `configs/*.yaml` ×3、`data/manifests/manifest.json`、`experiments/*` ×6、`results.tsv`、`scripts/log_result.py`、`scripts/split_engine.py`） |
| Phase 1.5 声明修改（对照 `sha256_after`） | 3 | 全部 **OK**（`utils.py`、`verify_isolation.py`、`walk_forward.py`） |
| Phase 1.5 声明「不在基线内」的变更 | 2 | 全部 **OK**（`evaluation/adapters.py`、`evaluation/contracts.py`） |
| `svgresults.tsv` | — | **仍不存在**（与基线记录的 `missing: true` 一致） |

⇒ **无声明外漂移**。P1 亦未修改 `phase1_baseline.json` 或 `phase15_changed_files.json`。

### §11.3 历史 OOS 越界定性保持

`reports/evidence-eligibility/historical_oos_boundary_violations.json` 6 条记录**全部**保持
`HISTORICAL_OOS_BOUNDARY_VIOLATION` / `oos_evidence_eligible = false`（§6）。WF_04/05/06 未被授予 OOS 证据资格。

### §11.4 代码版本登记

| 阶段 | `code_version` |
|---|---|
| Phase 1.5 | `532155fc…` |
| DSR 前置 | `ca2966b5…` |
| **P1 Performance（本次）** | **`f70fddc2…`** |

变化原因：`evaluation/metrics.py`（文件内容变更）与 `evaluation/schema.py` / `__init__.py` 的内容寻址哈希变化。
`code_version` 的变动是**预期且已登记**的，不构成对历史的改写。

---

## §12 Known Limitations（已知限制）

1. **`profit_factor` 无 `trade_basis` 参数**：其 PnL 来源恒为 `records_readable` 的**已平仓**记录
   （`_closed_pnl`），不随 `trade_basis` 切换。授权 §13 仅要求「净口径 + 不写 Infinity」，均已满足；
   但需注意：生产链路以 `positions` 口径计算 `trade_count` / `win_rate` 时，`profit_factor` **仍是
   closed 口径**。此为口径并存而非错误，`metric_methods_documentation()["profit_factor"]["pnl_basis"]`
   已声明为 `net_of_fees`；**建议下一阶段（若获授权）显式登记该口径并存事实**。
2. **`cagr` 的分母**是**观测索引跨度**（`index[-1] - index[0]`），而非声明段长度
   （后者为半开区间，两者相差一个 bar）。已在 docstring 与 `metric_methods_documentation()` 中显式声明，
   不存在 bars-per-year 猜测；但引用者需知道「段声明长度 ≠ CAGR 分母」。
3. **`annualized_return` 与 `cagr` 无精确等价点**（§3.1）。二者不可互换引用；
   文档中已给出精确收敛条件（`r -> 0` 一阶极限）。
4. **Sortino 的 MAR=0.0 未获批准**、**Turnover 定义未获批准** ⇒ 二者恒为
   `WARNING + UNRATIFIED`，且 `rollup_status` 不因之升级段级状态（`ADVISORY_REASONS`）。
5. **算术年化在负总收益下的语义**：`annualized_return = mean(r)*AF` 对负收益序列给出的是
   「逐 bar 均值的线性外推」，与几何复合（`cagr`）差异可达 >100%（§3.1 反例）。
   该差异是**定义性**的，非缺陷。
6. **「仅 adapters 可 import vectorbt」的强制域**为 `scripts/quantlab/evaluation/` 包；
   `scripts/quantlab/utils.py:723` 存在 guarded 的可选版本探测 import（既有行为，不参与数值计算）。
7. **`MISSING_STARTING_CAPITAL` 在段级路径上不可达**：`evaluate_segment` 先经 `validate_input` 短路，
   结构性非法起始资金会整段降级为 `INVALID_INPUT`；指标级的 `MISSING_STARTING_CAPITAL` 仅在
   直接调用指标 API 时出现。修复后两条路径**均**满足 I1–I8。

---

## §13 Metrics Still UNRATIFIED / NOT_PERFORMED（未批准 / 未执行）

### §13.1 `NOT_PERFORMED`：DSR 与 Trial Count（授权 §27 — **必须保持未接线**）

| 项 | 实测证据 |
|---|---|
| `experiments/trial_ledger.tsv` | **不存在**（`ls` 确认 `No such file or directory`） |
| 生产 payload `statistical` | `trial_count_status = NOT_PERFORMED`、`trial_count_reason = PHASE_2_SCOPE`、`configured/executed/valid/selected/failed/rejected_trials = null` |
| 同上 | `dsr_status = NOT_PERFORMED`、`dsr_reason = PHASE_2_SCOPE`、`dsr = null` |
| payload 顶层 | `evidence_assessment_status = NOT_PERFORMED`（`reason = PHASE_2_SCOPE`） |
| payload 中 `dsr` 键 | **0 处**（除 `statistical.dsr = null` 占位外无任何 DSR 数值） |

⇒ DSR 保持 `NOT_PERFORMED`，**未因 `DSR_READY` 而自动扩权**，符合《Phase 2 — P1》§27。

### §13.2 `UNRATIFIED`（未经项目批准的口径）

| 指标 | status | reason | 本项目批准状态 |
|---|---|---|---|
| `sortino` | WARNING | `MAR_CONVENTION_UNRATIFIED` | `sortino_mar = 0.0`，`sortino_mar_status = UNRATIFIED` |
| `turnover` | WARNING | `TURNOVER_CONVENTION_UNRATIFIED` | `turnover_definition` / `_formula` / `_unit` / `_source` / `_status` 全部随结果回显 |

`ratification_summary` 把二者汇总为 `n_unratified = 2` 并附声明
「存在未经项目批准的约定；相关数值**不得**作为权威口径引用。」

### §13.3 未实现（授权外）

`DSR` 已实现但**未接线**（§13.1）；`Monte Carlo` / `Parameter Stability` / `Regime` / `Stress` /
`Concentration` / `Risk of Ruin` / `Multiple Testing` / `Autonomous Discovery` —— **未实现**（§1.2 围栏）。

---

## §14 Test Results（测试结果）

**执行**：`vbt/.venv/Scripts/python.exe -m pytest -q --junitxml=_pytest_full.xml -p no:randomly`

### §14.1 全量套件（权威计数取自 JUnit XML，非 PTY 摘要）

```
FINAL TOTAL  tests = 555   failures = 0   errors = 0   skipped = 0   time ≈ 75–82 s
```

| 目录 | 数量 |
|---|---:|
| `tests/unit` | 358 |
| `tests/integration` | 130 |
| `tests/regression` | 34 |
| `tests/acceptance` | 33 |
| **合计** | **555** |

### §14.2 与基线的差额核对（可审计）

| 项 | 数量 |
|---|---:|
| DSR 交付时基线 | 486 |
| P1 新增：`tests/unit/test_p1_performance_gaps.py` | +39 |
| P1 新增：`test_vbt_reconciliation.py` §24 多周期对账（6 用例 × 5 断言组） | +30 |
| **P1 后合计** | **555** ✅（486 + 39 + 30 = 555） |

无删除、无跳过、无 xfail。

### §14.3 各验收步骤独立复核

| 步骤 | 命令 / 依据 | 结果 |
|---|---|---|
| ① 完整测试 | `pytest -q --junitxml=…` | **555 / 0 / 0 / 0** |
| ② 真实 parquet E2E | `pytest tests/integration/test_real_parquet_end_to_end.py` | **10 passed**（真实 8 个 parquet；IS_Train 10,920 根） |
| ③ VBT reconciliation | `pytest tests/integration/test_vbt_reconciliation.py` | **64 passed**（含新增 30 项多周期） |
| ④ A/B regression | `refresh_ab.py` | **PASS**（6 产物、既有值差异 0、`json_substantively_identical` 全真） |
| ⑤ OOS Gate | `pytest tests/integration/test_segments_and_oos.py` + 资格清单复核 | **18 passed**；6 条历史越界保持 `eligible=false` |
| ⑥ 历史资产 hash | 对 `phase1_baseline.json` + `phase15_changed_files.json` 双重核对 | **全部一致**；`svgresults.tsv` 仍缺失 |
| ⑦ 审计报告 | 本文件 | 已生成 |
| ⑧ Gate 判定 | 见 §15 | **`P1_READY`** |

### §14.4 `np.nan*` 家族残留检查（授权 §19）

`grep "np\.nanmean|nanmedian|nanmin|nanmax|nanstd|nansum|nanvar|nanprod|nancumsum"` 于
`scripts/quantlab/**/*.py`：**命中 0 处**。非有限值一律经 `_finite_values()` 收敛后显式判定，
正式 JSON 一律走 `dumps_strict` / `write_json_strict`（`allow_nan=False`）。

---

## §15 Gate Decision（门禁判定）

### §15.1 授权 §30 的 P1_READY 前置条件逐条核对

| §30 条件 | 实测 | 判定 |
|---|---|---|
| 代码完成（14 项指标全部实现） | 14/14 实现，真实数据上全部产出 | ✅ |
| **生产已接线**（非「只写了代码」） | `engine = quantlab.evaluation.metrics` / `metric_values_source = canonical_engine`（A31）；`projection.py` 落盘 `vectorbt_role` | ✅ |
| 测试全绿 | 555 passed / 0 failed / 0 error / 0 skipped | ✅ |
| 真实 parquet E2E 通过 | 10 passed，IS_Train 10,920 根真实数据 | ✅ |
| 无越权历史变更 | 3 文件生产足迹；13+3+2 项哈希全部一致；`results.tsv` / `configs/` / `data/` / `experiments/` 零触碰 | ✅ |
| 统一契约自洽（I1–I8） | 全谱系 0 违规（修复 I4 白名单缺口后） | ✅ |
| 无 NaN / Infinity 静默 | `np.nan*` 残留 0；退化场景全部走失败契约 | ✅ |
| DSR 保持未接线 | `trial_ledger.tsv` 不存在；`dsr_status = NOT_PERFORMED` | ✅ |
| 未越界实现 P2+ | 围栏测试通过；无 `monte_carlo` / `regime` / `stress` / … 模块 | ✅ |

### §15.2 判定

> # **`P1_READY`**

**理由摘要**：授权 §3 的 14 项指标全部实现且在**真实 parquet** 上端到端产出；
生产链路的数值权威已被声明并可由 provenance 独立核对（VBT 仅作参照）；
边界覆盖（§23 的 13 类退化输入）以真实测试矩阵锁定；
VBT 对账在 4 个时间框架 × 250–4000 样本上最坏偏差 `7.11e-14`（阈值 `1e-12`）；
A/B 回归 **PASS** 且既有值改动为 **0**；历史资产与 OOS 越界定性**零触碰**；
期间发现并修复了 1 个**真实契约缺陷**（I4 受控失败码白名单漏登 `MISSING_STARTING_CAPITAL`）。

### §15.3 停止条件

按授权 §31：完整测试 ①、真实 parquet E2E ②、VBT reconciliation ③、A/B regression ④、
OOS Gate ⑤、历史资产 hash ⑥、审计报告 ⑦、Gate 判定 ⑧ —— **八步全部执行完毕**。

**立即停止。不自动进入 P2 / P3 / P4 / P5。等待下一次明确授权。**
