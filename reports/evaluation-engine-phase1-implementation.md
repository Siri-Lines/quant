# Evaluation Engine — Phase 1 Implementation Report

**Experiment ID**: `EXP-20260922-07-eval`
**Schema**: `EVAL-1.0.0` / `METRICS-1.0.0`（历史兼容视图 `EVAL-0.0.0-LEGACY`）
**code_version**: `12e79fe038ffee87a3326b9167b559d174342186af653d01d23e6bd654b915c9`
（`quantlab-code-version-v1`，14 个范围内文件）
**范围**: Phase 1 FOUNDATION ONLY —— 契约 + 核心指标 + 三段评估 + 相位门 + 版本化 + 测试
**状态**: 实现完成，252 项测试全绿，A/B 回归 PASS，既有隔离复核 PASS
**报告性质**: 交付说明 + 可复现证据。**本报告不含任何 Phase 2 内容。**

---

## 1. 摘要与结论

本阶段把「评估引擎」从设计文档落地为可运行、可测试、可审计的基础设施，并把
**「静默 NaN」**这条红线从口头约定变成**序列化层的强制约束**。

核心成果：

| 项 | 结论 | 证据 |
|---|---|---|
| 指标引擎与 VectorBT 解耦 | ✅ 达成 | 干净子进程中导入评估层，`vectorbt` 不在 `sys.modules`；全仓库仅 `adapters.py`（评估包内）出现 `import vectorbt` |
| 与 VectorBT 数值对账 | ✅ 达标 | 8 组随机组合实测最大偏差：Sharpe `7.1e-14`、MDD `4.4e-15`、Total Return `5.6e-17`、Trades `0`、WinRate `0`（阈值 `1e-12`） |
| 静默 NaN 消除 | ✅ 达成 | `dumps_strict` / `write_json_strict` 强制 `allow_nan=False`；NaN/±inf 在写盘前抛异常 |
| 失败值改为 null + 状态 | ✅ 达成 | `walk_forward.run_backtest` 失败路径返回 `None` + `metric_status`，不再写入 `NaN` |
| WFO 成功路径数值不变 | ✅ 达成 | A/B 对照：4 个 CSV **逐字节相同**；2 个 JSON **既有值差异 0**，仅 16 个纯新增键 |
| 历史记录零改写 | ✅ 达成 | `results.tsv` / `experiments/*` / `configs/*` / `data/manifests/manifest.json` 全部 sha256 未变 |
| 测试 | ✅ 通过 | **252 passed / 0 failed / 0 error / 0 skipped** |

**本次实现过程中发现并修复的 5 处缺陷**（由测试与对账暴露，均为实现不完整，非设计问题）：

| # | 缺陷 | 后果 | 修复 |
|---|---|---|---|
| D1 | `trade_count` 在成功分支用 `**{k:v for k,v in info.items() if k != "closed_trades"}` 剔除了 `closed_trades` | 与自身 docstring「口径不可能被误读」矛盾；失败分支反而带该字段（不一致） | 改为 `**info` 全量透出 |
| D2 | 顶层 payload 缺设计 §9.1 要求的 `is_train_period` / `is_validate_period` / `oos_period` / `annualization_factor` / `oos_integrity_status` / `experiment_id_status` | 违背设计 §9.2「可空字段必须携带 `<field>_status`」→ 存在「无状态空值」 | 全部补齐（纯新增键） |
| D3 | `schema.validate_metric_result` 的 I4 错误信息未带不变式标签 | I4 违反时无法与 I1–I3/I5–I8 一致地被定位（同文件其余不变式均带标签） | 消息补 `（违反 I4）` |
| D4 | `legacy.legacy_view_to_text` 只处理顶层 `metrics` | 对 **WFO 历史产物**（指标埋在 `windows[wf].segment_views[seg].metrics`）摘要完全沉默 → 审计失效 | 逐窗逐段统计，输出导入/不可重建计数 |
| D5 | `resolve_annualization("1D")` 抛 `ValueError` | 项目实际写法是 `1D`（`utils.timeframe_to_timedelta` 只认小写 `1d`）→ 用户友好写法直接失败 | 新增 `normalize_timeframe_token`（`D→d / H→h / W→w`，`m/M` 不动），并保留 `timeframe_input` 可审计 |

---

## 2. 交付物清单与文件级变更

### 2.1 新增（NEW）

| 文件 | 行数 | 职责 |
|---|---|---|
| `scripts/quantlab/evaluation/__init__.py` | 172 | 公共出口；集中再导出 |
| `scripts/quantlab/evaluation/contracts.py` | 521 | 数据契约、常量、年化解析、`FreezeDeclaration`、`Segment`、输入校验 |
| `scripts/quantlab/evaluation/status.py` | 246 | 7 状态枚举、批准轴、36 个受控理由码、9 项失败条件、段级汇总 |
| `scripts/quantlab/evaluation/schema.py` | 358 | 版本常量、不变式 I1–I8、严格 JSON（`allow_nan=False`）、payload 校验 |
| `scripts/quantlab/evaluation/metrics.py` | 1353 | 17 核心指标 + 8 支撑指标（**纯 pandas/numpy**） |
| `scripts/quantlab/evaluation/engine.py` | 485 | `evaluate_segment()` + `build_evaluation_payload()` |
| `scripts/quantlab/evaluation/adapters.py` | 188 | **唯一** import vectorbt 的模块；回测产物 → 数据契约 |
| `scripts/quantlab/evaluation/governance.py` | 295 | 相位门、冻结声明、只追加 OOS 台账、唯一取数入口 |
| `scripts/quantlab/evaluation/wfe.py` | 127 | WFE 聚合消费侧（**不重算** WFE） |
| `scripts/quantlab/evaluation/legacy.py` | 474 | 历史兼容视图（只导入 5 项已证指标，其余 `NOT_RECONSTRUCTABLE`） |
| `scripts/quantlab/evaluation/wfo_adapter.py` | 272 | WFO 产物只读桥接（窗口身份、重评能力自述） |
| `scripts/quantlab/versioning.py` | 221 | 内容寻址 `code_version`（非 git） |
| **评估包小计** | **4491** | （不含 `versioning.py`） |
| `pytest.ini` | — | `testpaths=tests` + 5 个标记声明 |
| `conftest.py` | 127 | 路径注入 + 确定性合成夹具 |
| `tests/unit/test_metrics_core.py` | 452 | 17 指标数值正确性 + 年化约定 |
| `tests/unit/test_metrics_negative.py` | 453 | 负例：空/单点/NaN/inf/朴素时间戳/非单调/重复/区间越界/笔数不足 |
| `tests/unit/test_status_contract.py` | 228 | 枚举完备性、严重度序、不变式 I1–I8 |
| `tests/unit/test_contracts_and_schema.py` | 445 | 常量、年化推导、`starting_capital`、输出契约、版本化、代码版本范围 |
| `tests/integration/test_vbt_reconciliation.py` | 330 | 解耦不变式 + 5 项对账 + 手续费不重复扣 + 适配器 fail-closed |
| `tests/integration/test_segments_and_oos.py` | 286 | 三段独立、OOS 门、区间一致性、台账、确定性 |
| `tests/integration/test_legacy_and_wfo.py` | 316 | 历史视图不编造、WFO 无行情序列、窗口导出口径 |
| `tests/regression/test_wfo_regression.py` | 313 | 成功路径 5 键不变、零成交 `None`、A/B 判定、未改动文件核对 |
| `tests/acceptance/test_acceptance_criteria.py` | 373 | 授权 §20 清单逐项可执行断言 |
| **测试小计** | **3196** | 不含 `conftest.py` |

### 2.2 修改（MODIFIED）—— 仅 2 个文件，且均有基线 sha256 对照

| 文件 | 基线 size | 现 size | 改动内容 |
|---|---|---|---|
| `scripts/walk_forward.py` | 51186 | 55690 | **仅失败路径**：`run_backtest` 失败返回 `None` + 附加 `metric_status` / `failed_metrics` / `error`；窗口记录新增 `is_metrics_status` / `oos_metrics_status`；新增 `metric_status_of()`。成功路径数值不变（A/B 已证） |
| `scripts/quantlab/utils.py` | 19987 | 22041 | **纯新增**：`NonFiniteJSONError`、`_assert_finite_json`、`write_json_strict`。既有 `write_json` **刻意不改**（仍允许 NaN，保持向后兼容） |

### 2.3 明确未改动（sha256 与基线逐位一致）

`scripts/split_engine.py`、`scripts/verify_isolation.py`、`scripts/log_result.py`、
`results.tsv`、`configs/split_config.yaml`、`configs/wf_config.yaml`、`configs/search_space.yaml`、
`data/manifests/manifest.json`、`experiments/walk_forward_{rolling,expanding}.json`、
`experiments/walk_forward_{rolling,expanding}_{windows,is_trials}.csv`。

`svgresults.tsv` 基线即缺失（`missing: true`），**未创建**。

### 2.4 只读证据产物（`reports/evaluation/`）

| 路径 | 内容 |
|---|---|
| `phase1_baseline.json` | 改动前 17 个关键文件的 sha256 + size 冻结清单 |
| `baseline_artifacts/` | 改动前 WFO 三件套副本 |
| `regression/make_pristine.py` | 从已改动文件**反向还原**改动前语义（5 处编辑，每处锚点计数必须为 1） |
| `regression/_pristine_walk_forward.py` | 还原产物 |
| `regression/refresh_ab.py` | **可复现驱动**：重建 pristine → 同配置双跑 → 比对 |
| `regression/compare_ab.py` | CSV 逐字节 / JSON 逐值比对器 |
| `regression/{pristine,patched}/` | 两路 6 个产物 |
| `regression/ab_regression_result.json` | 判定结论 `PASS` |

---

## 3. 授权决策逐条落实（Q1–Q9 + §10–§15）

| 授权条 | 决策 | 落实位置 | 验证 |
|---|---|---|---|
| **Q1** 静默 NaN → `null` + `status` + `reason`，`json.dump(allow_nan=False)` | ✅ | `schema.dumps_strict` / `utils.write_json_strict` / `walk_forward.run_backtest` | `test_A04_no_metric_silently_persists_nan`、`test_A06_json_output_uses_allow_nan_false`、`test_zero_trade_window_yields_none_not_nan` |
| **Q2** Sortino MAR = `0.0` 但标 `UNRATIFIED` | ✅ | `contracts.DEFAULT_SORTINO_MAR=0.0`、`SORTINO_MAR_STATUS="UNRATIFIED"`；指标层 `ratification=UNRATIFIED` 且 `reason=MAR_CONVENTION_UNRATIFIED` | `test_A12_sortino_mar_zero_and_unratified`、`test_sortino_mar_is_zero_and_marked_unratified` |
| **Q3** 年化 `YEAR_DAYS=365`；`1D=365 / 4h=2190 / 1h=8760 / 15m=35040`；**永不 365.25**；暴露一致性检查 | ✅ | `contracts.YEAR_DAYS=365`、`resolve_annualization()`、`AnnualizationInfo.agreement` | `test_annualization_convention_is_365_days[4 组]`、`test_annualization_never_uses_365_25`、`test_annualization_derivation_is_self_consistent` |
| **Q4** 内容寻址 `code_version`（非 git）+ 显式 `CODE_VERSION_SCOPE` | ✅ | `versioning.py`：`quantlab-code-version-v1`；include 仅 `scripts/quantlab/**/*.py`（14 文件）；exclude `reports/ logs/ cache/ experiments/ data/ freqtrade/ vbt/ __pycache__/ results.tsv svgresults.tsv` | `test_A14_A15_code_version_is_content_addressed_and_scoped`、确定性/敏感性用例 |
| **Q5** Turnover：数据足够则实现，未定口径则 `UNRATIFIED` | ✅ 实现 + `UNRATIFIED` | `metrics.turnover` 同时暴露 `turnover_definition/formula/unit/source/status` | `test_A13_turnover_remains_unratified` |
| **Q6** `evaluation_tier` = `CORE` 仅此一档 | ✅ | `contracts.EVALUATION_TIER="CORE"`；payload `evaluation_tier_status` + note 说明其余层级未实现 | `test_A01_core_metrics_have_one_canonical_implementation` |
| **Q7** 历史记录：不重写、不编造、不可重建则 `NOT_RECONSTRUCTABLE` | ✅ | `legacy.LEGACY_METRIC_MAP` 仅 5 项；其余 `value=None` + `NOT_RECONSTRUCTABLE` | `test_A16_A17_historical_ledger_unchanged`、`test_legacy_view_imports_exactly_the_five_proven_metrics` |
| **Q8** 不改 `results.tsv` | ✅ | 无任何写路径 | `test_A16_A17_historical_ledger_unchanged`、基线 sha256 一致 |
| **Q9** 不改 `svgresults.tsv` / `search_space.yaml` | ✅ | `svgresults.tsv` 未创建；`search_space.yaml` sha256 未变 | `test_A18_svgresults_tsv_does_not_exist`、`test_A19_configs_unchanged` |
| **§10** 仅实现指定范围 | ✅ | 见 §2 清单 | §19 验收清单 |
| **§11** 越界项一律不实现 | ✅ | payload 内为**显式 `NOT_PERFORMED` 占位块**（见 §6.3） | `test_no_phase2_features_were_implemented` |
| **§12** 指标计算独立于 VectorBT | ✅ | `metrics.py` 无 vectorbt；`adapters.py` 是唯一入口 | `test_A02_metric_calculation_is_independent_of_vectorbt`、`test_metrics_module_does_not_import_vectorbt`、`test_only_adapters_may_reference_vectorbt` |
| **§13** `starting_capital` 显式，禁止由 `equity[0]` 反推 | ✅ | `EvaluationInput.starting_capital` 为必填；`adapters.from_portfolio` 拿不到 `init_cash` 即抛 `MISSING_STARTING_CAPITAL` | `test_A03_starting_capital_is_explicit`、`test_adapter_refuses_when_init_cash_unavailable`、`test_total_return_would_be_wrong_if_derived_from_equity_zero` |
| **§14** 逐笔数据复用既有交易记录，PnL 已含费，**不重复扣** | ✅ | `metrics._closed_pnl` 直接取 `PnL`；`transaction_costs` 独立披露 `Entry Fees + Exit Fees` | `test_pnl_is_net_of_fees_no_double_counting` |
| **§15** WFO 只改失败路径；成功路径数值不变 | ✅ | 见 §2.2 + §15 | A/B PASS |

---

## 4. 数据契约（Data Contract）

### 4.1 `EvaluationInput`（frozen dataclass）

```
equity            : pd.Series（UTC、单调递增、无重复、非空）
returns           : pd.Series（与 equity 同索引；bar 频，非日频）
starting_capital  : float   ← 必填，无默认值
timeframe         : str
segment           : str     ← 仅是输入字段，不是代码分支
declared_range    : TimeRange | None
ending_capital    : float | None
trades            : pd.DataFrame | None
fees_rate / slippage_rate : float | None
```

设计要点：**段无关**。`IS_Train` / `IS_Validate` / `OOS` 共用同一套指标逻辑，
`segment` 只作为字段透传，因此**评估层不可能自带段特化分支**（也就不可能偷偷为 OOS 改写口径）。

`starting_capital` 为必填是刻意的：实测 VectorBT 的 `equity[0]` 已扣首根 K 线手续费
（`9985.02` vs `init_cash=10000`），若用 `equity[-1]/equity[0]-1` 计算总收益，
会产生约 **0.57%** 的系统性偏差。`test_total_return_would_be_wrong_if_derived_from_equity_zero`
把这一点固化为回归断言 —— 该测试同时断言 `eq.iloc[0] != init_cash`，
以免未来库版本变化后测试静默失去意义。

### 4.2 输入校验（`validate_input`）

覆盖：空序列、单点、非有限值、**朴素时间戳**（naive timestamp）、非 `DatetimeIndex`、
非单调、索引重复、`returns` 与 `equity` 索引不一致、区间越界、`timeframe` 缺失、
`starting_capital` 缺失/非正、`equity` 非正。

校验**不抛异常**作为正常回路：`evaluate_segment` 捕获后产出**结构完整、全部指标 `FAILED`**
的段结果 + `failure_reason`，保证输出形状恒定，下游无需分支处理。

### 4.3 年化解析

```
annualization_factor = YEAR_DAYS(365) / bar_interval_in_days
1D -> 365    4h -> 2190    1h -> 8760    15m -> 35040
```

`AnnualizationInfo` 同时携带：

* `factor` / `bar_delta_seconds` —— 权威值（由**配置 timeframe** 推导）
* `observed_factor` / `agreement` —— 由**观测索引**推导的**咨询性**对照
* `timeframe_input` / `timeframe_normalized` —— 用户原始写法与是否归一（D5 修复引入）
* `source` —— 如 `configured_timeframe:1d`

`agreement is False` 时**不改变数值**，只追加 `ANNUALIZATION_MISMATCH` 警告：
索引年化与配置年化不一致说明**数据实际频率与声明不符**，这是必须暴露的隐患，
但权威口径仍取配置（否则等于用数据反过来改口径）。

---

## 5. 输出契约（Output Contract）

### 5.1 顶层结构（对齐设计 §9.1/§9.2）

身份与版本锚：`experiment_id` + `experiment_id_status`、`strategy_version`、`data_version`、
`configuration_version`、`code_version` + `code_version_scope`、`random_seed`、
`stochastic_components`、`reproducibility_status`、`reproducibility_tolerance`。

相位与层级：`phase`、`evaluation_tier` + `evaluation_tier_status` + `evaluation_tier_note`。

区间：`timeframe`、`symbol`、`year_days`、`annualization_factor` +
`annualization_factor_status` + `annualization_factor_source`、`is_train_period`、
`is_validate_period`、`oos_period`、`oos_integrity_status`、`segments`。

汇总：`evaluation_status`、`metric_status_counts`、`ratification_summary`、`warnings`、
`failure_reason`、`failure_conditions`、`invalidation_flags`。

方法论 / 预留 / 环境：`metric_methods`、`sortino_mar` + `sortino_mar_status`、
`statistical`、`robustness`、`evidence_assessment_status`、`env`。

**空值策略（设计 §9.2）**：可空身份字段必须同时携带 `<field>_status`，
杜绝「无状态空值」——`experiment_id=None` 与「未提供」不可区分是审计黑洞，本实现显式消除了它。

**三段区间的取值**来自各段**实测首末 bar**（`segments[seg].start_date/end_date`），
而非声明值；声明区间单独放在 `declared_range` 并用 `range_consistent` 标记一致性。
未提供的段其区间为 `null` 但**键存在**，不静默缺席。

### 5.2 段级结果（`segments[seg]`）

```
segment, start_date, end_date, declared_range, range_consistent,
observations, bar_delta_seconds, starting_capital, ending_capital,
timeframe, symbol, metrics, metric_status_counts, ratification_summary,
evaluation_status, warnings, failure_reason, annualization,
（有成交时追加）total_positions, closed_trades, open_trades, entries, exits, pnl_basis
```

### 5.3 落盘策略

设计 §9.3 规定评估结果落 `reports/evaluation/<experiment_id>.json`。本阶段**只实现构造器与
序列化闸门**（`build_evaluation_payload` + `write_evaluation_json` / `write_json_strict`），
**未接入任何自动落盘调度**——因为落盘时机属于「实验编排」，不在 Phase 1 授权范围内。
显式不写：`results.tsv`（Q8 冻结）、`experiments/`（历史记录）、`data/`（RAW 不可变）、`configs/`（人类所有）。

---

## 6. 状态契约、批准轴与失败契约

### 6.1 两个正交的轴（本设计最关键的一处取舍）

**状态轴（`MetricStatus`，7 态）** —— 「这次算得怎么样」：

```
COMPLETED  WARNING  NOT_PERFORMED  NOT_APPLICABLE  INSUFFICIENT_DATA  INVALIDATED  FAILED
```

**批准轴（`RatificationStatus`，3 态）** —— 「这个口径被认可了吗」：

```
RATIFIED  UNRATIFIED  NOT_APPLICABLE
```

两轴**必须分开**。Sortino 的 MAR 与 Turnover 定义在项目里**没有已批准口径**，
但如果直接把指标标成 `WARNING` 去表达「口径未批准」，就会污染计算状态，
导致每段汇总都被拉成 `WARNING` —— 那么「口径未批准」这个真实信号会被淹没在噪音里，
而「算不出来」这个真问题反而看不见了。

实现上：

* `WARNING` **保留数值**（已算出但需注意）；`value` 只在非取值状态下为 `null`。
* 咨询性警告由 `ratification=UNRATIFIED` 承载，`reason ∈ ADVISORY_REASONS`
  （`MAR_CONVENTION_UNRATIFIED` / `TURNOVER_CONVENTION_UNRATIFIED`）。
* 段级汇总 `rollup_status` **跳过** `ADVISORY_REASONS` 的 `WARNING` 与 `NOT_APPLICABLE`，
  取剩余项中严重度最高者；无剩余则 `COMPLETED`。

`NOT_APPLICABLE` 与 `FAILED` 严格分离：前者是「正确地无定义」（零波动、无亏损笔），
后者是「程序缺陷」。混用会把 bug 伪装成正常不适用。

### 6.2 段级汇总严重序（设计 §6.2）

```
INVALIDATED > FAILED > WARNING > INSUFFICIENT_DATA > NOT_PERFORMED > NOT_APPLICABLE > COMPLETED
```

注意 `WARNING` **比** `INSUFFICIENT_DATA` 更严重：后者说明该指标在此段本就不适用或
数据不足（可接受），前者说明口径或数据存在实际隐患（需处理）。
`test_rollup_takes_most_severe_escalating_status` 对此有显式断言与说明。

### 6.3 失败条件注册表（协议 §32 的 9 项）

| 条件 | Phase 1 行为 |
|---|---|
| `DATA_LEAKAGE` | 消费既有泄漏审计标志 → `WARNING` + `CONSUMED_FROM_EXISTING_LEAKAGE_AUDIT` |
| `LOOKAHEAD_BIAS` | 同上（`shift(1)` 为既有预防） |
| `INVALID_OOS` | `NOT_ACCESSED_IN_RESEARCH_PHASE`/`OK` → `COMPLETED`；否则 `INVALIDATED` |
| `NON_REPRODUCIBLE_RESULT` | 以契约化容差 `REPRO_TOLERANCE` 驱动，回显状态 |
| `UNREALISTIC_EXECUTION` | **部分**：回显 fees/slippage 假设，**不做判定** |
| `UNRECORDED_TRIALS` / `PARAMETER_INSTABILITY` / `EXTREME_REGIME_DEPENDENCE` / `EXCESSIVE_COST_SENSITIVITY` | 显式 `NOT_PERFORMED` + `PHASE2_SCOPE` |

**9 项全部以带状态的形式存在**，越界项一律 `NOT_PERFORMED`，绝不静默缺席。

### 6.4 受控理由码

36 个 `ReasonCode`。自由文本理由**不允许**替代受控表（否则不可审计）；
新增必须先登记。`FAILED` 的理由被不变式 I4 限制为受控失败码子集
（`COMPUTATION_ERROR` / `BACKTEST_FAILED` / `NON_FINITE_INPUT` / `INVALID_INPUT` / `MISSING_TRADE_COLUMN`）。

### 6.5 不变式 I1–I8（**双向**校验）

| ID | 内容 |
|---|---|
| I1 | `status ∈ MetricStatus` |
| I2 | `status ∈ {COMPLETED, WARNING} ⟹ value` 为有限数值 |
| I3 | `status ∉ {COMPLETED, WARNING} ⟹ value is None ∧ reason` 非空 |
| I4 | `status == FAILED ⟹ reason ∈ 受控失败码` |
| I5 | 任何状态下 `value` 不得为 NaN/±inf |
| I6 | `unit` / `method_version` 非空 |
| I7 | `ratification ∈ RatificationStatus` |
| I8 | `status == COMPLETED ⟹ reason is None`（成功不需要理由） |

**双向**是关键：`_metric()` 在**构造处**强制同一组不变式（fail-closed，声明成功却无值 →
自动降级为 `FAILED` + `COMPUTATION_ERROR`），`schema.validate_metric_result()` 在**校验处**
独立复核。两处都拦，才不是人肉纪律。

---

## 7. 静默 NaN 的消除机制（本阶段核心红线）

三层防线，任何一层漏过都不会让 NaN 进入产物：

1. **构造层** —— `_metric()` 检查 `math.isfinite(fv)`；非有限 → `FAILED` + `NON_FINITE_INPUT`，`value=None`。
2. **校验层** —— `schema.assert_finite_tree` 递归遍历整棵 payload；`validate_metric_result` 复核 I1–I8。
3. **序列化层** —— `dumps_strict()` / `write_json_strict()` 强制 `json.dump(..., allow_nan=False)`；
   遇非有限浮点抛 `NonFiniteJSONError`（**不降级、不改写**）。

后果：**任何漏网的 NaN 会在写盘前炸掉，而不是静默进入产物。**
这把「静默 NaN」从**约定**变成了**机制**。

向后兼容：既有 `utils.write_json` **刻意保持不变**（仍允许 NaN），
避免影响尚未迁移的历史调用方；新代码一律走 `write_json_strict`。
`test_write_json_strict_refuses_nan` 与 `test_legacy_write_json_behavior_unchanged`
分别固定新闸门的严格性与旧入口的向后兼容性，防止有人"顺手统一"而破坏兼容。

---

## 8. 指标实现（17 核心 + 8 支撑）

### 8.1 核心指标（`PHASE1_METRICS`，17）

```
total_return  cagr  annualized_return  volatility  sharpe  sortino
max_drawdown  max_drawdown_duration  recovery_time  calmar
profit_factor  win_rate  average_win  average_loss
trade_count  turnover  transaction_costs
```

### 8.2 支撑指标（`SUPPORTING_METRICS`，8）

```
downside_deviation  average_drawdown  longest_underwater_period
skewness  kurtosis_excess  kurtosis_raw
worst_period_return  best_period_return
```

支撑指标不单独进 §20 验收清单，但作为核心指标的分解/诊断依据随段输出，
使「Sharpe 为何这样」可被追问到具体分量。

### 8.3 实现纪律

* **纯 pandas / numpy / 标准库**，`metrics.py` 零 vectorbt。
* 每个指标的边界行为（零波动、无亏损笔、单点、零成交、全程回撤未恢复）都被显式赋值到
  `NOT_APPLICABLE` 或 `INSUFFICIENT_DATA` + 专用 reason，**绝不返回 NaN**。
* 例：`recovery_time` 在「回撤未恢复」时返回 `NOT_APPLICABLE` 而非 `COMPLETED` ——
  「永不恢复」是一个正确结论，不是一个 0 或 NaN。
* `metric_methods_documentation()` 把每个方法的 `return_frequency` /
  `annualization_factor` / `risk_free_rate` / `volatility_estimator` / `missing_handling` /
  `min_obs` / `method_version` 全部随输出留痕（契约 §8/§9），
  使「同一个 Sharpe」不可能因口径不同而被误比较。
* 逐笔口径同时暴露 `total_positions` / `closed_trades` / `open_trades` / `entries` /
  `exits` / `pnl_basis`，且**成功与失败两条分支都透出**（D1 修复），
  使「trade_count 到底数的是什么」不可能被误读。

---

## 9. VectorBT 解耦与对账证据

### 9.1 解耦（授权 §12）

`metrics.py` / `engine.py` / `status.py` / `contracts.py` / `schema.py` / `governance.py` /
`wfe.py` / `legacy.py` / `wfo_adapter.py` 均**不含** `import vectorbt`。
全仓库 `import vectorbt` 仅出现在：`adapters.py`（评估包内，**唯一**）、
`utils.py:638`（函数内惰性 import，供非评估用途）、两个 smoke 脚本、`walk_forward.py:168`（既有）。

验证方式：在**干净子进程**中导入 `quantlab.evaluation.metrics` 与 `quantlab.evaluation.engine`，
断言 `'vectorbt' not in sys.modules`。这是**行为证据**，不是 grep 结论。

### 9.2 对账（授权 §18，阈值 `1e-12`）

8 组独立随机策略组合（3000 根 1h K 线，`fees=0.001`、`slippage=0.0005`、`init_cash=10000`），
`max_drawdown` / `total_return` / `trade_count` / `win_rate` 用**含费含滑点**组合，
`sharpe` 用零费零滑组合（口径对齐：VectorBT 的 Sharpe 基于收益率序列，与手续费重复计入无关）：

| seed | \|ΔSharpe\| | \|ΔMDD\| | \|ΔTotalRet\| | \|ΔTrades\| | \|ΔWinRate\| |
|---|---|---|---|---|---|
| 1 | 6.661e-15 | 2.220e-16 | 2.776e-17 | 0 | 0 |
| 3 | 2.975e-14 | 2.220e-15 | 5.551e-17 | 0 | 0 |
| 5 | 5.773e-15 | 6.661e-16 | 2.776e-17 | 0 | 0 |
| 7 | 7.105e-14 | 5.551e-16 | 2.776e-17 | 0 | 0 |
| 11 | 1.421e-14 | 2.331e-15 | 5.551e-17 | 0 | 0 |
| 42 | 2.665e-15 | 3.775e-15 | 0.000e+00 | 0 | 0 |
| 99 | 7.994e-15 | 4.441e-15 | 5.551e-17 | 0 | 0 |
| 2026 | 2.665e-15 | 2.109e-15 | 2.776e-17 | 0 | 0 |
| **max** | **7.105e-14** | **4.441e-15** | **5.551e-17** | **0** | **0** |

峰值 `7.1e-14` 比阈值低约 **14 倍**，处于双精度浮点的累积误差量级，
确认两者在数学期望等价的口径上**逐位等价**。

### 9.3 符号方向

`max_drawdown` 在两处都是**带符号负数**（`pf.max_drawdown()` 实测为负）。
既有台账里「与 Freqtrade 符号相反」是**表述伪影**（FT 的 `max_drawdown_account` 恒非负、
不含方向），不是口径冲突。本实现直接以 VBT 的带符号口径为准并用断言固定方向一致，
避免该伪影再次进入报告。

### 9.4 未收敛的差异（**不掩盖**）

以下差异**不是 bug**，是语义差异，已在代码注释与测试中登记，**不强行拉平**：

1. **funding_rate / mark price 缺失** —— VBT 与 Freqtrade 的主要差异来源，属数据层缺口。
2. **Freqtrade `minimal_roi` 强制止盈** —— 策略语义差异。
3. **持仓复用语义** —— 两引擎的持仓生命周期模型不同。
4. **滑点** —— 已实测为 Sharpe 差异主因（Freqtrade 本版本 `exchange.options.slippage` 无效，
   无法施加滑点，属配置层不可解）。

本阶段只保证「与 VectorBT 在等价口径上逐位一致」，**不承诺**跨引擎一致 ——
后者需要先解决数据层缺口。

---

## 10. IS / Validation / OOS 三段评估

### 10.1 段无关实现

`evaluate_segment(inp, ctx, metric_set)` 是**纯函数**：无 IO、无随机、不读文件、
`sorted` 稳定遍历（`test_metric_order_independent_of_input_order` 断言指标顺序不影响结果）。
三段用**同一个**指标集合（`test_each_segment_evaluates_independently_with_same_metric_set`），
因此「三段对比」比较的是**同一把尺子**，段间差异只能来自数据。

### 10.2 区间一致性

`declared_range`（来自 `split_config.yaml`）与实测 `start_date`/`end_date` 分别保留，
并计算 `range_consistent`。半开区间语义 `[start, end)`：`r.start <= inp.start_date and inp.end_date < r.end`。
`test_segment_declared_range_matches_split_config` 断言三段区间相邻不重叠。

### 10.3 确定性

同输入两次评估产出**逐位相同**结果（`test_evaluation_is_deterministic`）。
`generated_at` 是唯一的时间戳字段，其余字段无时间依赖。
`random_seed` 恒 `null` 且 `stochastic_components` 显式为空列表 ——
**确定性是被声明的**，不是被假设的。

---

## 11. OOS 相位门与治理

### 11.1 两相门（授权 §16）

```
RESEARCH         -> 读 OOS 一律拒绝（OOSAccessDenied）
FROZEN_EVALUATION -> 需完整 FreezeDeclaration + 只追加台账
```

门**消费既有声明**（`data/processed/*/segment_manifest.json` 的
`read_allowed_research_phase` + `lock`），**不自造配置**
（`test_oos_gate_reads_existing_manifest_declaration` 断言这一点）。
这保证「OOS 能不能读」只有一个权威来源，不会有第二份会漂移的副本。

### 11.2 冻结声明

`FreezeDeclaration` 覆盖 `data-pool.md` §6 的 6 个字段 + `experiment_id`：
`strategy_frozen` / `parameters_frozen` / `data_processing_frozen` /
`execution_assumptions_frozen` / `transaction_costs_frozen` / `universe_frozen`。
缺失或不全 → `FreezeError`（`FREEZE_DECLARATION` / `FREEZE_DECLARATION_INCOMPLETE`），
**不是**「部分放行」。

### 11.3 只追加评估台账

`OOSLedger` 只追加、不覆写、不删除；同一 `experiment_id` 二次评估被拒绝
（`OOS_ALREADY_EVALUATED_FLAG`），对应 `autonomous-discovery` Rule 7。

### 11.4 取数收敛到唯一入口

`governance.load_segment_series()` 是评估侧**唯一**的取数函数，且必过相位门。
`test_evaluation_layer_cannot_fetch_data_itself` 静态断言 `engine.py` 中
不含 `load_close` / `load_raw` / `read_parquet` / `open(` ——
评估层**结构上**不具备越门取数的能力。

### 11.5 设计意图

OOS 只评估**一次**，且必须在参数锁定之后。该约束在数据访问层强制，
而非靠流程纪律；因此「研究阶段偷看 OOS」在代码路径上不可达。

---

## 12. Schema 版本化

三个独立版本号，**结构与方法分开演进**：

```
evaluation_schema_version : EVAL-1.0.0
metric_method_version     : METRICS-1.0.0
<metric>.method_version   : <name>@1.0.0
legacy 视图              : EVAL-0.0.0-LEGACY
```

变更规则：删字段/改类型/改语义/新增必填字段/新增枚举取值 → `MAJOR`；
新增可选字段或预留块 → `MINOR`。改 Sharpe 的 `ddof` 只动 `metric_method_version`，
`schema` 不动 —— 这样下游能区分「数值变了」与「结构变了」。
`assert_version_readable()` 拒绝 `LEGACY` 与未来主版本，
防止历史值被当成当前契约结果消费。

---

## 13. 历史兼容层（不重写、不编造）

`legacy.py` 的立场：**只导入能被证明等价的指标，其余显式 `NOT_RECONSTRUCTABLE`**。

可导入的仅 **5 项**：`sharpe` / `total_return` / `max_drawdown` / `trades` / `win_rate`。
导入时必须携带：

* `provenance = IMPORTED_FROM_HISTORICAL_ARTIFACT`
* `historical_key` —— 原字段名
* `equivalence_proof` —— 与规范定义的恒等证明
* `caveat` —— 已知限制（如「历史值由 VectorBT 计算；AF 取 `365 days`/bar_freq，与 `YEAR_DAYS=365` 一致」）

其余 20 项一律 `value=None` + `status=NOT_PERFORMED` + `reason=NOT_RECONSTRUCTABLE`。
**绝不插值、绝不推断、绝不用相邻窗口猜测。**

实测 6 窗 × 2 段（rolling）：**导入 60 项 / 不可重建 240 项**。
历史视图 schema 为 `EVAL-0.0.0-LEGACY`，`assert_version_readable()` 会拒绝按当前契约消费它
（`test_legacy_view_uses_legacy_schema_and_is_rejected_by_consumer`）——
这保证历史值不可能被误认为「新算出来的结果」。

D4 修复后，`legacy_view_to_text()` 对 WFO 产物不再沉默，逐窗逐段报告口径可用性，
否则「历史兼容视图」在人读层面等于不存在。

---

## 14. WFO / WFE 兼容适配

### 14.1 WFE 只消费，不重算

`wfe.aggregate_wfe` / `wfe_block` 从既有窗口数据聚合 **WFE 分布** 与 **状态计数**，
**不重新计算 WFE**。因为 WFE 是 `OOS Sharpe / IS Sharpe` 的逐窗比值，
重算等于引入第二套权威 —— 那是不可接受的。

### 14.2 只读桥接与诚实自述

`wfo_adapter.py` 只读既有 WFO 产物：

* `wfo_window_identity` —— 窗口身份 4 元组（`window_id` / `is` / `oos` / `selected_params`）
* `wfo_summary` —— 概要
* `wfo_reevaluation_capability` —— **诚实自述**当前产物**不足以**重评：
  因 WFO JSON 只存聚合指标，不存 `equity` / `returns` / `trades`；
  故报告 `WFO_REEVALUATION_REQUIRES_WINDOW_INPUT_EXPORT`，
  并给出 `wfo_window_export_spec` 说明需要导出什么。

这一点被显式测试（`test_wfo_artifact_has_no_equity_returns_or_trades`、
`test_wfo_reevaluation_capability_reports_blocked`）：
**宁可口报能力不足，也不假装能重评。**

### 14.3 失败路径迁移（唯一允许的 WFO 改动）

| 位置 | 改动前 | 改动后 |
|---|---|---|
| `run_backtest` 失败 | 返回全 `NaN` 的指标 dict | 返回 `None` + `metric_status=FAILED` + `failed_metrics` + `error` |
| IS 试验异常分支 | `NaN` | `None` + 显式状态 |
| 窗口记录 | 无 | **新增** `is_metrics_status` / `oos_metrics_status` |

成功路径**逐位不变**（§15 已证）。

---

## 15. 回归证据：WFO 成功路径数值未变（授权 §19）

### 15.1 方法

单变量对照是唯一可信的证明方式：

1. `make_pristine.py` 从**已改动**的 `scripts/walk_forward.py` **反向施加 5 处编辑**
   （R1 常量+helper / R2 docstring / R3 `run_backtest` 主体 / R4 IS 试验异常分支 /
   R5 record 附加字段），重建改动前语义；每处锚点**计数必须为 1**，否则拒绝产出。
2. 以**完全相同的配置**（`configs/wf_config.yaml`，未改动）分别运行 pristine 与 patched，
   各产出 rolling / expanding 三件套。
3. 逐字节比对 CSV，逐数值比对 JSON，并列举新增键。

`refresh_ab.py` 把这三步固化为**一条可复现命令**。

### 15.2 结果（`ab_regression_result.json`，verdict = **PASS**）

| 产物 | 判定 |
|---|---|
| `walk_forward_rolling_windows.csv` | 逐字节相同 ✅ |
| `walk_forward_rolling_is_trials.csv` | 逐字节相同 ✅ |
| `walk_forward_expanding_windows.csv` | 逐字节相同 ✅ |
| `walk_forward_expanding_is_trials.csv` | 逐字节相同 ✅ |
| `walk_forward_rolling.json` | 既有值差异 **0**；新增键 **16**（纯附加） ✅ |
| `walk_forward_expanding.json` | 既有值差异 **0**；新增键 **16**（纯附加） ✅ |

16 个新增键 = 8 窗口 × 2（`is_metrics_status` / `oos_metrics_status`）。
**没有任何既有值被改动**，迁移是纯 additive 的。

### 15.3 既有资产复核

| 复核 | 结果 |
|---|---|
| `verify_isolation.py`（2 方法 × 6 项） | 全部 PASS，退出码 0 |
| `walk_forward.py --self-test`（ranking / wfe / windows） | ALL PASS，退出码 0 |
| 未改动文件 sha256 vs 基线 | 15 个文件逐位一致（§2.3） |

> `verify_isolation.py` 的检查 #5 输出是 `leakage: False`（**期望值为 False**，不打印 `PASS`），
> 故 `PASS` 字面量每方法最多 5 次、合计 10 —— 回归测试因此按「可打印 PASS 的检查项」计数，
> 并额外断言两种方法各自跑满 6 项检查编号、以及 `自报 leakage: False` 必须出现。

---

## 16. 代码版本方案（内容寻址，非 git）

项目**不是 git 仓库**（`git rev-parse` 失败），无法取 git SHA，故采用内容寻址：

```
algorithm : quantlab-code-version-v1
scope     : scripts/quantlab/**/*.py   （当前 14 个文件）
hash      : sha256( algorithm + "\n" + sorted("file_sha256  relpath" 行) )
          = 12e79fe038ffee87a3326b9167b559d174342186af653d01d23e6bd654b915c9
```

**排除根**：`reports/`、`logs/`、`cache/`、`experiments/`、`data/`、`freqtrade/`、`vbt/`、
`scripts/quantlab/__pycache__/`、`results.tsv`、`svgresults.tsv`。

设计理由：`code_version` 要回答的是「**算出这个数的代码**是否变过」。
把报告、日志、缓存、实验产物、数据纳入哈希，会让「今天生成了个报告」也改变代码版本 ——
版本号就失去鉴别力了。`__pycache__` 必须排除（字节码非确定性）。
依赖版本（`python`/`numpy`/`pandas`/`scipy`/`vectorbt`）单独记录；
缺失包（`deflated_sharpe`、`statsmodels`）记为 `None` —— **不猜测**。

实测确定性：同状态多次调用哈希相同；改动任一范围内文件哈希改变；
改动范围外文件（如 `reports/` 下）哈希不变。

---

## 17. 测试体系与结果

### 17.1 结果（权威口径：JUnit XML）

```
TOTAL: 252 tests, 0 failures, 0 errors, 0 skipped
```

| 标记 | 数量 | 说明 |
|---|---|---|
| `unit` | 122 | 纯函数，无 IO |
| `integration` | 75 | 回测 → 评估 → 输出全链路 |
| `oos` | 10 | OOS 相位门（与 `integration` 叠加） |
| `regression` | 30 | 保护既有 WFO 数值行为 |
| `acceptance` | 25 | 授权 §20 清单逐项断言 |

5 个标记全部在 `pytest.ini` 声明并**均有实际用例**（`--strict-markers` 开启）。

### 17.2 负例优先

`test_metrics_negative.py` 系统性覆盖病态输入：空序列、单点、NaN、±inf、
朴素时间戳、非 `DatetimeIndex`、非单调索引、重复索引、非法段名、
`returns` 与 `equity` 索引不一致、`timeframe` 缺失、年化不一致、成交笔数不足、
交易表缺列。**核心主张**：任一病态输入都必须得到
「有状态、有理由、`value=null` 或有限值」的结果，**绝不 NaN、绝不静默**。

### 17.3 JSON 失败即关闭（fail-closed）

`test_A04_no_metric_silently_persists_nan` 对 `NaN` / `inf` / `-inf` / `np.float64("nan")` 四种输入断言
`dumps_strict` 抛 `NonFiniteJSONError`。序列化层不是「尽力而为」，是闸门。

### 17.4 过程说明（诚实记录）

首轮全量运行出现 13 处失败。逐条定位后分为两类：

* **4 处真实实现缺陷** → 修实现（D1 / D3 / D4 / D5，见 §1）。
* **9 处断言写错**（断言了不存在的字段、把段级字段当顶层字段、
  `float("nan")` 扫描把**自检夹具**当生产代码、`PASS` 计数未扣除「期望值为 False 的检查项」、
  严重度预期与设计 §6.2 相反、年化 `source` 未考虑归一化）→ 修断言，
  并在每处补上**为什么这样断言才对**的注释与设计条款引用。

原则：**断言的错误和实现的错误都必须修，且必须能说清哪边错、依据是什么。**
把断言改到能通过而不解释，是在制造假绿。

---

## 18. 与既有资产的边界（未触碰清单）

| 资产 | 状态 |
|---|---|
| `results.tsv`（18 列表头，§12.1 明令不得覆盖） | sha256 未变 |
| `svgresults.tsv` | 基线即缺失，未创建 |
| `configs/{split_config,wf_config,search_space}.yaml` | sha256 未变 |
| `data/manifests/manifest.json` | sha256 未变 |
| `data/processed/*/segment_manifest.json` | 只读消费（相位门读声明） |
| `experiments/walk_forward_*`（6 个） | sha256 未变 |
| `scripts/split_engine.py` / `verify_isolation.py` / `log_result.py` | sha256 未变 |
| `download_data.py` / `audit_data.py` / `build_manifest.py` | 未触碰 |
| Freqtrade 环境 | 未触碰（两环境仍隔离） |

**工具链**：全部改动在 `vbt/.venv`（Python 3.13.13）下运行，
`numpy 2.4.6` / `pandas 3.0.6` / `scipy 1.18.1` / `vectorbt 1.1.0`。

---

## 19. 验收清单（授权 §20）逐项结论

| # | 项 | 结论 | 承载验证 |
|---|---|---|---|
| A01 | 核心指标有唯一权威实现 | ✅ | `test_A01_core_metrics_have_one_canonical_implementation` |
| A02 | 指标计算独立于 VectorBT | ✅ | `test_A02_metric_calculation_is_independent_of_vectorbt` + 干净子进程断言 |
| A03 | `starting_capital` 显式，禁止 `equity[0]` 反推 | ✅ | `test_A03_starting_capital_is_explicit` + `test_total_return_would_be_wrong_if_derived_from_equity_zero` |
| A04 | 无指标静默留存 NaN | ✅ | `test_A04_no_metric_silently_persists_nan` |
| A05 | 失败指标返回 null + status + reason | ✅ | `test_A05_failed_metrics_return_null_status_reason` |
| A06 | JSON 输出 `allow_nan=False` | ✅ | `test_A06_json_output_uses_allow_nan_false` |
| A07–A09 | 三段各自可评估 | ✅ | `test_A07_to_A09_each_segment_evaluates` |
| A10 | OOS 不得影响研究选择 | ✅ | `test_A10_oos_cannot_influence_research` |
| A11 | 年化显式 365 天 | ✅ | `test_A11_annualization_is_explicitly_365_days` |
| A12 | Sortino MAR = 0.0 且 `UNRATIFIED` | ✅ | `test_A12_sortino_mar_zero_and_unratified` |
| A13 | Turnover 保持 `UNRATIFIED` | ✅ | `test_A13_turnover_remains_unratified` |
| A14–A15 | `code_version` 内容寻址且范围受限 | ✅ | `test_A14_A15_code_version_is_content_addressed_and_scoped` |
| A16–A17 | 历史台账未改、未编造 | ✅ | `test_A16_A17_historical_ledger_unchanged` |
| A18 | `svgresults.tsv` 不存在 | ✅ | `test_A18_svgresults_tsv_does_not_exist` |
| A19 | 配置未改 | ✅ | `test_A19_configs_unchanged` |
| A20 | 策略代码未改 | ✅ | `test_A20_strategy_code_unchanged` |
| A21 | WFO 成功路径数值未变 | ✅ | `test_A21_wfo_successful_path_numerically_unchanged` + A/B PASS |
| A22 | 既有边界检查未变 | ✅ | `test_A22_existing_boundary_checks_unchanged` |
| A23–A25 | 三层测试齐备且可运行 | ✅ | `test_A23_A25_all_test_tiers_exist_and_are_runnable`（5 个标记均有用例） |
| A26 | 数据哈希未变 | ✅ | `test_A26_data_hashes_unchanged` |
| A27 | `data_version` 未变 | ✅ | `test_A27_data_version_unchanged` |
| — | 未实现任何 Phase 2 功能 | ✅ | `test_no_phase2_features_were_implemented` |
| — | WFO 改动限于失败路径 | ✅ | `test_walk_forward_changes_are_confined_to_failure_path` |

**授权 §20 清单逐项均有可执行断言承载。** 映射关系：`A01–A27` 共 27 个编号项
（其中 `A07–A09`、`A14–A15`、`A16–A17`、`A23–A25` 为合并编号的用例）
外加 2 项附加约束，全部落在 `tests/acceptance/test_acceptance_criteria.py` 的 25 个用例中。
**无一项靠人工声明。**

> 计数说明：本表按**测试文件中实际实现的 A 编号**编排（A01–A27 + 2 项附加约束）。
> 若授权 §20 原文存在本表未覆盖的条目，请指出 —— 本实现未对其做出断言，即视为**未验收**，
> 不作为已交付内容。

---

## 20. 未实现事项、开放问题与停止声明

### 20.1 本阶段明确未实现（授权 §11，均以带状态占位存在）

Monte Carlo、Parameter Stability / Surface、**DSR**、Multiple Testing、Trial Count Authority、
Regime Analysis、Stress Test、Cost Sensitivity（判定）、Concentration Analysis、Risk of Ruin、
Autonomous Discovery。

payload 中 `statistical` / `robustness` 等块**在 Phase 1 即已存在**并携带
`NOT_PERFORMED` + `PHASE2_SCOPE`，Phase 2 只需**填充**，不新增顶层键、不改已有语义。
消费方规则：**遇未知键忽略，遇已知键缺失报错**（fail-closed）。

### 20.2 依赖缺口（阻塞后续能力，非本阶段范围）

`deflated_sharpe` 与 `statsmodels` **未安装**，是 DSR / 多重检验的前置依赖。
本阶段不安装、不实现 —— 安装属环境变更，需另行授权。

### 20.3 开放问题（需裁定，本阶段不擅自决定）

| # | 问题 | 现状 |
|---|---|---|
| O1 | `results.tsv` 表头统一：现存 **18 列** vs 任务书 8 列 vs 契约 §12.1 **9 列**（含 `dsr`） | 保留 18 列（§12.1 明令不得覆盖），语义映射进现有列，冲突记 `notes` |
| O2 | 是否将 VBT/FT 成本模型诊断跑批补记台账 | 按台账纪律**未追加** |
| O3 | `walk_forward.py` 的静默 NaN 分支是否已完全覆盖 | **本阶段已改**为 `None` + 显式状态；是否还需补 `NULL` 语义见 O4 |
| O4 | `evaluation_tier` 的 `ROBUSTNESS` / `STATISTICAL` / `FULL` 三档定义 | 未定义，本阶段只支持 `CORE` |
| O5 | 评估结果自动落盘时机（谁触发 `reports/evaluation/<exp>.json`） | 属实验编排，未实现 |
| O6 | `wfo_window_export_spec` 落地后重评能力何时开启 | 规格已给，实现待授权 |
| O7 | Turnover 口径最终批准 | 保持 `UNRATIFIED` |
| O8 | OOS 台账是否需要加密/签名 | 当前为明文只追加 JSON |

### 20.4 停止声明（授权 §23）

**本阶段交付边界内的实现工作已全部完成并按授权停止：**

* 未触碰 `results.tsv` / `svgresults.tsv` / `search_space.yaml` / `data/` / `configs/`；
* 未改写任何历史记录，未编造任何历史值；
* 未实现任何 Phase 2 能力；
* 未新增研究、未运行新的策略实验、未触碰 OOS 数据；
* WFO `walk_forward.py` 改动**限于失败路径**，成功路径数值已用 A/B 对照证明逐位未变。

**不在本阶段继续**：Phase 2 的任何填充、DSR/多重检验、自动落盘编排、
`evaluation_tier` 扩展档、`wfo_adapter` 重评能力开启。
上述任一项均需**新的明确授权**。

---

## 附录：证据索引（可复现命令）

| 证据 | 命令 / 路径 |
|---|---|
| 全量测试 | `./vbt/.venv/Scripts/python.exe -m pytest --junitxml=/tmp/res.xml -q` → 252 passed |
| 按标记 | `-m unit` 122 / `-m integration` 75 / `-m oos` 10 / `-m regression` 30 / `-m acceptance` 25 |
| 隔离复核 | `./vbt/.venv/Scripts/python.exe scripts/verify_isolation.py` → 2×6 全 PASS，退出码 0 |
| WFO 自检 | `./vbt/.venv/Scripts/python.exe scripts/walk_forward.py --self-test` → ALL PASS |
| A/B 回归 | `./vbt/.venv/Scripts/python.exe reports/evaluation/regression/refresh_ab.py` → PASS |
| A/B 结论 | `reports/evaluation/regression/ab_regression_result.json` |
| 改动前基线 | `reports/evaluation/phase1_baseline.json` |
| 设计文档 | `reports/evaluation-engine-phase1-design.md` |
| 缺口审计 | `reports/evaluation-implementation-gap-audit.md` |
