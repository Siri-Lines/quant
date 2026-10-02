# Phase 2 P9 —— 首个真实策略接入（MA 交叉跑通完整流程）

> 授权：用户任务书（2026-09-25）。**目标不是找能赚钱的策略**，是验证
> `IS_Train → IS_Validate → Freeze → TRUE_OOS` 这条流水线能不能在**真实策略**上
> 完整跑通一次。结果好坏不重要。

---

## 1. 用的什么参数

| 项 | 值 |
|---|---|
| `strategy_id` | `ma_crossover` |
| `strategy_version` | `ma_crossover-0.1.0` |
| `experiment_id` | `EXP-20260925-01-ma-first-pass` |
| 参数 | `{"fast_window": 12, "slow_window": 26}` |
| 参数来源 | `configs/wf_config.yaml` 既有 `parameter_grid` 中的一组（**未做任何搜索**） |
| 标的 / 周期 | `BTC/USDT:USDT` / `1h` |
| 段边界 | 沿用既有声明（`configs/split_config.yaml` + `segment_manifest.json`），**未重定义** |
| 成本 | `fees=0.001`、`slippage=0.0005`（取自 `data/config.yaml`） |
| `starting_capital` | `10000.0` |

**策略逻辑（刻意最小）**：快线 `SMA(12)` 上穿慢线 `SMA(26)` → 持仓；
下穿 → 空仓。**只做多**，无止损、无仓位管理（固定 1.0 仓位）、无过滤条件、无做空。

**验证过的参数**：
- `score` 段 bars = **10920**；在market = 5740 bar；换仓 **474** 次；`total_return = -0.3844`（仅供人看，不参与任何门）。
- `IS_Validate` 段 bars = **2160**（与声明段应有 bar 数一致）。
- `TRUE_OOS` 段 bars = **10248**；在market = 5272 bar；换仓 435 次。

---

## 2. 真实权益曲线（本轮**硬性要求**）

### 改动
P3 与 IS_Validate 原有的权益输入是**同一个占位符**（两处同源副本）：
`equity = close/close[0] * capital` —— 「买入并持有 close」的代理权益。

本轮新增**可选**注入路径：

| 文件 | 改动 |
|---|---|
| `scripts/quantlab/evaluation/oos.py` | `evaluate_true_oos(...)` 新增 `equity: pd.Series \| None = None`；`_equity_from_close(close, cap)` → `_resolve_equity(equity, close, cap, segment=TRUE_OOS_SEGMENT)`；新增 `_resolve_equity` |
| `scripts/quantlab/evaluation/is_validate.py` | `run_is_validate(...)` 新增 `equity: pd.Series \| None = None`；同构替换 + 新增 `_resolve_equity` |
| `scripts/quantlab/strategies/ma_crossover.py` | **新增**：`MACrossoverParams` / `compute_signals` / `signals_to_equity` / `build_equity_for_segment` |
| `scripts/quantlab/strategies/__init__.py` | **新增**：策略适配层包入口 |
| `scripts/run_ma_crossover_first_pass.py` | **新增**：完整流程可复现脚本 |

**时序正确性（唯一转换点 `signals_to_equity`）**：
```
position_held_t = target_position_{t-1}          # shift(1)，无未来函数
r_t             = close_t / close_{t-1} - 1
cost_t          = |position_held_t - position_held_{t-1}| * (fees + slippage)
equity_t        = equity_{t-1} * (1 + position_held_t * r_t - cost_t)
equity_0        = starting_capital
```
即：**在场内跟随价格变动、不在场内权益不变**；首 bar 归属为 0（保守，不把「从无到有」误算成收益）。

**为什么强校验而非对齐/重排**：`_resolve_equity` 在收到 `equity` 时做**索引逐位一致性**校验，不一致直接抛（`FreezeViolation` / `FreezeError`）。原因是权益与观测段错位会**静默**产出错误指标，而 TRUE_OOS 是一次性终局评估、不存在「下次再修」的机会。

**`equity=None`（默认）逐位保持原行为** ⇒ 既有 44 项 P3 单测、127 项协议测试不受影响。

### 实测验证（OOS 段 10248 bar）
```
in-market bars = 5272 / out-of-market bars = 4976
consecutive-flat violations = 0   -> 不在场内权益严格持平：True
equity[0] == starting_capital    : True   （首 bar 无归属）
OOS total_return = -0.481939    OOS max_drawdown = -0.592180
```

---

## 3. 每一步的台账记录是否成功写入

| 步骤 | 台账 | 首次写入 | 关键字段 |
|---|---|---|---|
| **IS_Train 定参** | — | — | 参数直接取常见值，不产生台账 |
| **IS_Validate** | `experiments/is_validate_ledger.json` | ✅ **首次产生生产记录** | `written_by="SYSTEM"`、`passed=true`、`passed_reasons=[]`、`n_observations=2160`、`evaluation_status=INSUFFICIENT_DATA`、`is_validate_version="ISV-0.3.0"` |
| **Freeze** | `experiments/param_freeze_ledger.json` | ✅ **首次产生生产记录** | `written_by="SYSTEM"`、`parameters='{"fast_window": 12, "slow_window": 26}'`（**原文**，UD-9）、`parameters_hash=57ce72bb4d9d…`、`parameters_keys=["fast_window","slow_window"]`、`strategy_id="ma_crossover"`、`param_freeze_version="PFZ-0.2.0"` |
| **TRUE_OOS** | `experiments/oos_evaluation_ledger.json` | ✅ **首次产生生产记录** | `status="COMPLETED"`、`result_hash=bca793873b92…`、`freeze_hash=18294546d1b9…` |

**这是两条台账（`is_validate_ledger.json` / `param_freeze_ledger.json`）历史上第一次真正产生生产记录** —— 此前它们只被测试跑过，`experiments/` 下从未出现过这两个文件。

### §14.1 九项前置全部通过（其中 2 项由**系统写入记录**满足）
```
strategy_frozen                    = true
data_processing_frozen             = true
execution_assumptions_frozen       = true
transaction_costs_frozen           = true
universe_frozen                    = true
freeze_declaration_complete        = true
is_validate_completed              = true   <- 系统写入记录（IR-10）：written_by='SYSTEM' executed_at=2026-09-25T02:02:55+00:00
parameters_frozen                  = true   <- 系统写入冻结记录（IR-7）：written_by='SYSTEM' parameters_hash=57ce72bb4d9d…
code_version_recorded              = true
experiment_lineage_recorded        = true
failed                             = []
passed                             = true
```
`evaluation_tier` 未声明 → `NOT_PERFORMED`（协议允许，非阻塞，只入 `details`）。

TRUE_OOS 产出中同时**回显**了两组系统写入记录（`governance.is_validate_record` /
`governance.param_freeze_record`）—— 证明前置来自记录而非调用方声明。

---

## 4. TRUE_OOS 最终的风险指标与收益结果

**`evaluation_status = INSUFFICIENT_DATA`**（原因见下）—— 但注意：这是**数据/策略属性**，
**不是流程失败**，`IS_VALIDATE_PASSED` 仍为 `true`（判据只认 `FAILED`/`INVALIDATED`）。

### P1 收益/风险指标（OOS，10248 bar）
| 指标 | 值 | status |
|---|---|---|
| `total_return` | **-0.481939** | COMPLETED |
| `cagr` | **-0.430061** | COMPLETED |
| `annualized_return` | -0.178853 | COMPLETED |
| `volatility` | 0.419405 | COMPLETED |
| `sharpe` | **-0.426445** | COMPLETED |
| `sortino` | -0.597375 | WARNING |
| `calmar` | -0.726234 | COMPLETED |
| `max_drawdown` | **-0.592180** | COMPLETED |
| `average_drawdown` | -0.383659 | COMPLETED |
| `max_drawdown_duration` | 398.17 | COMPLETED |
| `longest_underwater_period` | 413.67 | COMPLETED |
| `downside_deviation` | 0.299398 | COMPLETED |
| `skewness` | -0.081983 | COMPLETED |
| `kurtosis_excess` | 9.708950 | COMPLETED |
| `best_period_return` | +0.039883 | COMPLETED |
| `worst_period_return` | -0.048484 | COMPLETED |
| `trade_count` | `null` | **INSUFFICIENT_DATA** |
| `win_rate` / `average_win` / `average_loss` / `profit_factor` | `null` | **INSUFFICIENT_DATA** |
| `turnover` / `transaction_costs` | `null` | **INSUFFICIENT_DATA** |
| `recovery_time` | `null` | NOT_APPLICABLE |

### P2 风险层（`P2-RISK-0.1.0`，`risk_status=WARNING`）
| 指标 | 值 | status | reason |
|---|---|---|---|
| `exposure` | 0.999902 | WARNING | `NOT_RECORDED_AT_TIME_OF_RUN` |
| `leverage` | 16.595571 | WARNING | `NOT_RECORDED_AT_TIME_OF_RUN` |
| `risk_concentration` | 0.002683 | COMPLETED | — |
| `tail_risk` | 0.006688 | COMPLETED | — |
| `risk_adjusted_aggregation` | `null` | INSUFFICIENT_DATA | `INSUFFICIENT_OBSERVATIONS` |

`verdict_block.verdict = "LOW_RISK_SIGNAL"`（**RATIFIED 状态 = UNRATIFIED**：阈值 0.05/0.5
为本版经验值、未经项目批准，不得作为权威口径引用）。

P2 `out_of_scope` 明确登记了四项不做：`risk_of_ruin`（归 P10）、
`max_position_concentration`（归 P10）、`liquidity_risk`（需订单簿/成交量历史）、
`funding_cost`（成本模型缺 funding，既有审计已登记）。

---

## 5. 流程有没有卡在哪一步

**没有卡住。** 四个步骤全部一次跑通，无异常、无重试、无人工干预。

流程中**首次暴露**的问题列在下节 —— 它们都是「首次真实运行才显现」的类别，
不是阻断性问题。

---

## 6. 本轮新发现的缺陷（仅登记，未修）

### P9-D1（**口径不一致 —— 已存在，本轮首次被真实数据暴露**）
`evaluation_status = INSUFFICIENT_DATA`，而 `trade_count`/`win_rate`/`profit_factor`/
`turnover`/`transaction_costs` 全部为 `null + INSUFFICIENT_DATA`。

**原因**：`EvaluationInput.trades` 从未被填充 —— 本轮注入的是**权益曲线**，
但引擎的「有交易」类指标读的是 `trades`（成交明细），而不是权益。
真实权益与真实成交是两个不同对象，本轮只解决了权益。

**为什么是缺陷**：一个**真实**跑了 435 次换仓的策略，其 `trade_count` 报告 `null`，
这在语义上是**误导**的 —— 读者会以为「策略没交易」。实际情况是「引擎没收到成交明细」。

**建议方向**（需新裁定，本轮不做）：策略适配层同时产出 `trades`（或 positions 明细），
经 `build_input_from_arrays(trades=...)` 传入；`profit_factor` 的 `trade_basis` 口径
（既有 UD-5 已登记「恒 closed」）须一并处理。

### P9-D2（`P2` 元数据完备度未达协议 §6.5）
`metadata_completeness = {exposure: false, leverage: false, tail_risk: true, risk_concentration: true, risk_adjusted_aggregation: false}`
—— 5 项中 2 项完整。这是 P2 v0.1.0 的**已知**状态（release_note 自己声明了），
但本轮是**首次真实运行**把它从「文档陈述」变成「可观测事实」。
`risk_adjusted_aggregation = INSUFFICIENT_OBSERVATIONS` 需要的新裁定。

### P9-D3（`exposure`/`leverage` 的 `NOT_RECORDED_AT_TIME_OF_RUN`）
两者 `value` 都是**数值**（0.9999 / 16.60）却带 `WARNING + NOT_RECORDED_AT_TIME_OF_RUN`。
即：算出来了，但缺元数据登记。与 P9-D2 同源。

### P9-D4（**自指哈希守卫的显式豁免**，本轮新引入机制）
`tests/regression/test_wfo_regression.py` 是守卫本体，无法在清单中登记自己的
`sha256_after`（登记动作即改变内容 ⇒ 哈希失效；实测 8 轮不收敛）。

本轮把这一事实**显式化**：新增 `_SELF_REFERENTIAL_FILES` 豁免集，并在清单条目中
要求 `baseline_note` 显式声明自指性质 —— 豁免是**被声明的**，不是静默放行。
此前该文件在 P8 是靠「重新计算 + 回填」勉强闭环，不可持续。

### P9-D5（`scripts/run_ma_crossover_first_pass.py` 不在 `code_version` scope）
该脚本位于 `scripts/` 顶层，而 `CODE_VERSION_SCOPE_INCLUDE = ("scripts/quantlab/**/*.py",)`
—— 与既有 `scripts/*.py`（`walk_forward.py`、`split_engine.py` 等）惯例一致，
但意味着**流程编排脚本本身不被 `code_version` 覆盖**（与 IR-2 同类）。仅登记。

---

## 7. 测试结果

| 套件 | 结果 |
|---|---|
| 全量 | **871 passed / 0 failed / 0 errors / 0 skipped**（P8 基线 868 → 871，**+3**） |
| `tests/regression/test_wfo_regression.py` | 56 passed（P8 时 53，+3：P9 三项新测试） |
| `tests/unit/test_phase2_canonical_protocol.py` | 127 passed |
| `tests/unit/test_p3_true_oos.py` | 44 passed（未受影响） |

测试**未消失**：`(classname, name)` 集合差 —— 消失 0、新增 3。

### 本轮修改的测试
1. `tests/unit/test_phase2_canonical_protocol.py::test_experiments_dir_artifacts_unchanged`
   —— 期望集合新增三条系统写入台账（本轮被授权产出的生产记录，不是漂移）；
   `trial_ledger.tsv` 仍要求不存在（本轮未做参数搜索）。
2. `tests/regression/test_wfo_regression.py` —— P9 守卫接续（P9 > P8 > P7 > … 优先级、
   `_prev_endpoint_hash` 链条头部、P4–P8 各测试加 P9 继任分支、自指豁免机制）。

---

## 8. 明确未做（授权边界）

- ❌ **未做参数优化**：只有一组参数（12/26），无搜索。
- ❌ **未做多组参数比较**：第一次测试一组参数、一次流程。
- ❌ **未修改协议**：`knowledge/phase2-canonical-protocol.md` 保持 `1.0.5`
  （清单中 `protocol_version_bump.change_class = "NO_CHANGE"`，并有测试断言强制）。
- ❌ **未新增 IR**。
- ❌ **未因结果好坏调整任何判定逻辑或阈值**：`IS_VALIDATE_PASSED` 的判据
  （`_judge_is_validate_passed`）入参仍全部是流程量、**无任何指标数值**；
  本轮**未触碰**该函数。结果 `-0.48`（亏损）**没有**导致任何门槛放宽或收紧。

---

## 9. 产出物

| 文件 | 说明 |
|---|---|
| `reports/phase2-real-strategy-01/true_oos_evaluation.json` | P3 **首次真实策略 TRUE_OOS 终局评估**（`result_hash=bca793873b92…`） |
| `reports/phase2-real-strategy-01/first_pass_summary.json` | 逐步执行摘要（含各步台账写入结果 + OOS 指标 + P2 风险块） |
| `experiments/is_validate_ledger.json` | **首次生产记录**（IS_Validate） |
| `experiments/param_freeze_ledger.json` | **首次生产记录**（参数冻结 + 原文） |
| `experiments/oos_evaluation_ledger.json` | **首次生产记录**（TRUE_OOS 留痕） |
| `reports/phase2-p9-changed-files.json` | P9 变更清单（哈希守卫接续） |
| `scripts/quantlab/strategies/ma_crossover.py` | 策略实现（新） |
| `scripts/quantlab/strategies/__init__.py` | 策略适配层（新） |
| `scripts/run_ma_crossover_first_pass.py` | 完整流程脚本（新） |
