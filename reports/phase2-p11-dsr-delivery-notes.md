# Phase 2 P11 交付报告 —— 第二个真实策略（均值回归），推进 DSR N

- **日期**：2026-09-25
- **授权**：用户任务书「授权：第二个真实策略——均值回归，跑通完整流程，推进 DSR N」
- **协议版本**：`1.0.5`（**未变更**，`change_class: NO_CHANGE`）
- **变更清单**：`reports/phase2-p11-changed-files.json`
- **前序**：P10（DSR / Multiple Testing 接线，`dsr_n=1`）

---

## 1. 用的什么参数

**均值回归（`mean_reversion`）** —— 刻意与第一个策略（趋势跟随类双均线交叉）**不同类**：趋势跟随押注「偏离会延续」，均值回归押注「偏离会回归」。

| 项目 | 取值 |
|---|---|
| `strategy_id` / `strategy_version` | `mean_reversion` / `mean_reversion-0.1.0` |
| 参数 | `window=20`、`threshold=1.5`、`exit_threshold=None`、`allow_short=True` |
| 参数个数 | **4 个，全部是最少的**（滚动窗口长度、偏离阈值、平仓阈值、是否允许做空） |
| 未加的东西 | **不加止损、不加仓位管理、不加过滤条件**（用户明文要求） |
| 标的 / 周期 | `BTC/USDT:USDT`，`1h`（与第一个策略一致，便于横向比较） |
| 成本 | `fees=0.001`、`slippage=0.0005`（与第一个策略同一套） |
| 起始资金 | `10000.0` |
| 数据窗口 | 沿用现有划分，**未重新定义边界**：IS_Train `[2024-01-01,2025-03-31)` / IS_Validate `[2025-04-01,2025-06-30)` / TRUE_OOS `[2025-07-01,2026-09-01)` |

**参数是直接取的一组常见值，没有做任何搜索、没有任何参数比较**（用户明文）。`window=20` 约等于 1 天，`threshold=1.5` 是常见的 z 分数门槛。

逻辑：对价格偏离滚动均值的程度做 z-score 判定 —— `z < −threshold` 做多、`z > +threshold` 做空（`allow_short=False` 时不开空）、`|z| <= exit_threshold` 回到平仓，中间是**滞回带**（保持上一状态，避免在阈值附近反复抖动）。

**真实权益曲线**：基于实际持仓逐 bar 计算（`pos = target.shift(1)` + 换手成本），延续第一个策略已经验证过的做法，**不用占位符**。

---

## 2. 每一步台账是否成功写入

| 步骤 | 台账文件 | 结果 |
|---|---|---|
| ① IS_Train 定参（不搜索） | — | ✅ 计算完成（10920 bar） |
| ② IS_Validate | `experiments/is_validate_ledger.json` | ✅ **系统写入**（`IsValidateLedger`，`written_by=SYSTEM` 硬编码） |
| ③ 冻结参数 | `experiments/param_freeze_ledger.json` | ✅ **系统写入**，记录绑定参数指纹 `parameters_hash` |
| ④ TRUE_OOS 评估 | `experiments/oos_evaluation_ledger.json` | ✅ **系统写入**（one-shot） |
| ⑤ 注册新 trial | `experiments/trial_ledger.tsv` | ✅ 追加第 2 行（append-only，第 1 行逐字节不变） |

**关于「二次运行显示未执行」——这不是失败，是系统写入状态正确的表现**：

流程脚本的**第一次**运行在 Step 5（注册 trial）阶段崩溃，但 ②③④ 三份台账**已经写入**。因此**第二次**运行的摘要里：

```
steps.is_validate.executed = false   → IsValidateAlreadyClosed
steps.freeze.executed      = false   → ParametersAlreadyFrozen
steps.true_oos.executed    = false   → EvaluationAlreadyPerformed
```

这正是「可声明的状态不是状态」原则落地的结果 —— 前置条件由**系统写入的 append-only 记录**判定，不由调用方自报。撤销**不会**重新开放窗口；如需换参数必须新建 Experiment ID。**这是设计意图，不是缺陷**（易被误读为流程坏了，故登记为 P11-D4，见第 6 节）。

---

## 3. TRUE_OOS 结果

产出：`reports/phase2-real-strategy-02/true_oos_evaluation.json`

| 指标 | 值 | 说明 |
|---|---|---|
| `n_observations` | 10248 | |
| `evaluation_status` | `INSUFFICIENT_DATA` | 判据语义：**数据/策略属性**，不是流程失败 |
| `total_return` | **−0.9612699882434413** | 消耗 `equity` ⇒ **策略的** |
| `max_drawdown` | −0.9614083504593264 | 消耗 `equity` ⇒ **策略的** |
| `cagr` | −0.9379211009989867 | 消耗 `equity` ⇒ **策略的** |
| `calmar` | −0.9755699547969203 | 消耗 `equity` ⇒ **策略的** |
| `sharpe` | −0.4264445684348114 | ⚠️ 消耗 `returns` ⇒ **受 P11-D1 污染** |
| `volatility` | 0.4194045073325627 | ⚠️ 同上 |
| `sortino` | −0.5973750463303904（带 WARNING） | ⚠️ 同上 |
| `skewness` | −0.08198250711981965 | ⚠️ 同上 |
| `kurtosis_raw` | 12.708949793912913 | ⚠️ 同上 |

**结果很难看（几乎亏光）—— 但按授权要求，没有因为结果难看而调整任何判定逻辑、阈值或 DSR 公式。** 均值回归在这个标的/周期上表现差是**数据事实**，被如实记录（包括把「难看」如实写入清单的 reason）。

对照：IS_Train 上的表现同样为负 —— `total_return=−0.9620…`、`per_bar_sharpe=−0.08498363712469136`、`n_bars_in_market=2922 / 10920`、`n_bars_long=1394`、`n_bars_short=1528`、换手 2037 次、总成本率 3.066。

---

## 4. `dsr_n` 变化后的 DSR 值与相对未折扣时的差异

### 4.1 `dsr_n`：1 → 2

```
dsr_n_before_this_run = 1
trial_rows_before_this_run = 1
注册后：dsr_n = 2
  execution_count=2 / trial_count=2 / unique_parameter_count=2 / selection_opportunity_count=2
  dsr_n_source = trial_ledger(unique trial_id with counts_toward_dsr_n==true; rows_true=2, unique_ids=2)
```

**N 的两个贡献者**（逐行可审计，来自 `dsr_n_contributors`）：

| trial_id | trial_kind | strategy_id | sharpe_per_bar |
|---|---|---|---|
| `EXP-20260925-01-ma-first-pass::is-train::12-26` | T-01 | `ma_crossover` | −0.009513543753470632 |
| `EXP-20260925-02-mr-second-pass::is-train::20-1.5` | **T-01** | `mean_reversion` | −0.08498363712469136 |

> **注册口径（关键）**：登记的是 **T-01**（IS_Train 上的**参数候选评估** = 一次**选择机会**），**不是** T-11（TRUE_OOS 终局评估）。§2.4 明裁 T-11 的 `counts_toward_dsr_n=false` —— 把验证算成「又试了一个」会虚增 N。`record_trial` **没有** `counts_toward_dsr_n` 形参（传即 `TypeError`），该值只由 §2.4 矩阵派生。

### 4.2 折扣现在**真实生效**（可验证的算术恒等式）

`N=1` 时 `E[max Z_1] = 0`（特例）⇒ 折扣项为零 ⇒ DSR ≡ 未折扣 PSR。
`N=2` 时 `E[max Z_2] = 0.519755344280594 > 0` ⇒ `SR* > 0` ⇒ DSR **严格低于** PSR。

为让「折扣在生效」不只是一个数字，脚本额外算了**同一条收益序列在 N=1 下的反事实**（未折扣 PSR），并给出差值：

**均线交叉（`ma_first_pass`，`reports/phase2-dsr-01/dsr_evaluation.json`，本轮按 N=2 重算）**

| 量 | 值 |
|---|---|
| `sr_per_bar` | −0.009513543753470632 |
| `se_sharpe_per_bar` | 0.009574225237448686（**与 P10 逐位相同** ⇒ 计量路径未变） |
| `e_max_z`（N=2） | **0.519755344280594**（P10 时为 `0.0`） |
| `expected_max_sharpe_per_bar` | 0.004976254734510094 |
| `z_score` | **−1.51341733964073**（P10 时为 −0.9936619953601359） |
| **`dsr.value`** | **0.06508684163245033**（P10 时为 `0.16019372549222965`） |
| `undelegated_psr_counterfactual.value` | 0.16019372549222965 |
| **`difference_psr_minus_dsr`** | **0.09510688385977932** |
| `is_deflation_active` | **true** |

**均值回归（`mr_second_pass`，`reports/phase2-dsr-02/dsr_evaluation.json`，本轮新增）**

| 量 | 值 |
|---|---|
| `sr_per_bar` | −0.08498363712469136 |
| `se_sharpe_per_bar` | 0.009300296732084089 |
| `e_max_z`（N=2） | 0.519755344280594（**与 MA 共用同一个全局 N**） |
| `z_score` | −9.657489286845617 |
| **`dsr.value`** | **2.284624110567831e−22** |
| `undelegated_psr_counterfactual.value` | 3.1887303240623997e−20 |
| **`difference_psr_minus_dsr`** | **3.165884082956721e−20** |
| `is_deflation_active` | **true** |

**折扣机制验证**（可由算术独立复核）：
- `z_score`(N=2) − `z_score`(N=1) = `e_max_z` = 0.519755344280594 —— 两条实验都成立（MA：−0.9937 → −1.5134；MR：−9.1377 → −9.6575）。
- MA 的 DSR 从 **0.1602 降到 0.0651**（相对降幅 **−59.4%**），MR 的从 3.19e−20 降到 2.28e−22。
- `se_sharpe_per_bar` 在 N=1/N=2 之间**完全相同** ⇒ 折扣**只**来自 `SR*` 的上移，没有偷偷改动别的量。

> `diff` 的**大小**与策略表现有关（p 值量级小时差值必然小），但**方向与存在性**与表现无关：只要 N≥2，DSR < PSR 恒成立。

---

## 5. 测试结果

| 层次 | 结果 |
|---|---|
| **全量**（`pytest tests/`） | **942 passed / 0 failed / 0 errors / 0 skipped(强制) / 7 skipped** |
| 哈希守卫（`test_wfo_regression.py`） | **70 tests，0 failed**（P10 为 61 ⇒ +9） |
| 均值回归契约（`test_mean_reversion_strategy.py`） | **30 / 30 绿** |
| DSR N 多检验（`test_dsr_n_multiple_testing.py`） | **22 / 22 绿**（P10 为 18 ⇒ +4） |
| P11-D1 守卫（`test_p11_equity_returns_consistency.py`） | **4 / 4 正确 `xfail(strict=True)`**（缺陷存在 ⇒ 绿；修好后 strict XPASS ⇒ FAIL） |

**增量归因**（895 → 942，Δ=+47）：均值回归 30 + P11-D1 守卫 4 + DSR-N 新案例 4 + 守卫新增 9 = **47** ✓

**「无测试消失」验证**：按 `(classname, name)` **集合差**比对（不是按文件计数），关键模块计数与 P10 记录一致或增加：
`test_dsr_n_multiple_testing` 22（P10=18）、`test_dsr_trial_count` 11、`test_phase2_canonical_protocol` 126、`test_wfo_regression` 70（P10=61）。
守卫的 +9 = 5 个新测试函数 + 4 个新参数化条目（`tests/unit/test_dsr_n_multiple_testing.py` / `strategies/__init__.py` / `strategies/mean_reversion.py` / `tests/unit/test_mean_reversion_strategy.py` / `tests/regression/test_p11_equity_returns_consistency.py` 中的一个新增条目）。

**本轮契约测试发现的问题**（测试是发现工具，不只验收工具）：
- `test_index_mismatch_is_rejected` 起初**没有抛异常** —— `pd.Series(...).reindex(s.index)` 在长度相同时会**静默重排**，使原守卫的 `len(tgt) != len(s)` 永远不可达。修复：在 `reindex` **之前**加 `_raw.index.equals(s.index)` 前置检查（并在之后保留 fail-closed 后置检查）。
- `test_entry_direction_follows_deviation_sign` 起初失败 —— 「常量后阶跃」的构造使滚动标准差为 0 ⇒ 退化平仓。修复：改用**线性斜坡**输入。
- 跨策略逐字节等价比对时发现两模块的 `n_bars_in_market` **语义刻意不同**（`!=0` 含空头 vs `>0` 仅多头）⇒ 把它从共同键比较中显式排除，改为**分别断言各自定义**。

**哈希守卫链变更**：`_authorized_change` / `_prev_endpoint_hash` 优先级扩为 **P11 > P10 > P9 > … > P4 > P15**；P4–P10 五个 declared-changes 测试各插入 `successor11` 检查块（最近一期优先）；新增 5 个 P11 测试。守卫的 `_prev_endpoint_hash` 还修掉一个**潜在缺口**：`added` 区块的历史键名不统一（P4–P6 用 `sha256_after`、P9–P11 用 `sha256`），此前只认前者 ⇒ 跨期追溯会断链，现两者都认。

---

## 6. 有没有新发现的缺陷

### 🔴 P11-D1（**严重**，本轮新发现）：注入的 `equity` 与 `returns` 断链

**位置**：`scripts/quantlab/evaluation/oos.py:355`、`scripts/quantlab/evaluation/is_validate.py:468`

```python
returns = close.pct_change().fillna(0.0)     # ← 恒定是「买入持有」，与注入的 equity 无关
```

**问题**：两个端点都接受 `equity=` 注入（用于「真实权益曲线」），`total_return` / `cagr` / `max_drawdown` / `calmar` / 回撤族 / `exposure` 确实消耗 `equity`；**但** `sharpe` / `sortino` / `volatility` / `downside_deviation` / `skewness` / `kurtosis_*` 消耗的是 `returns` —— 而 `returns` **仍然由 `close` 现算**，从未与注入的 `equity` 建立联系。

**后果**：一份评估报告里**一半指标描述策略，另一半描述买入持有**，而报告把它们并列呈现为同一策略的绩效。

**实测证据**（同一 `equity`、同一索引，只改 `returns`）：

| 指标 | `returns = buy&hold` | `returns = equity.pct_change()` |
|---|---|---|
| `sharpe` | **+0.7872** | **−2.9271** |
| `volatility` | 0.046773 | 0.025743 |
| `total_return` | −0.042280 | −0.042280（相同，消耗 equity） |
| `max_drawdown` | −0.056716 | −0.056716（相同，消耗 equity） |

**符号翻转**。另在真实流程数据上量化：MR 策略报告的 `sharpe=−0.4264` 是买入持有的，而策略自身逐 bar 收益对应的 Sharpe 量级完全不同（`sr_per_bar=−0.0850` vs 买入持有的 `−0.0095`）。

**为什么这是「自报缺陷」而不是「缺口」**：P9 的交付报告把注入的真实权益曲线表述为这些数字的驱动 —— 陈述与事实不符。

**为什么本轮不修**：修复会
1. 改变 P9/P10 **已产出**的证据文件（`reports/phase2-real-strategy-01/*`、`reports/phase2-dsr-01/*`）；
2. TRUE_OOS 是 **one-shot**，且已经被**消费**（`OOS_ALREADY_EVALUATED` 已锁）；
3. 修复等于改变**已批准的评估语义** ⇒ 须**新裁定**（用户明文「不因结果好坏调整判定逻辑」；反方向同理：不因发现缺陷就擅自改语义）。

**已做的处理**：以 `tests/regression/test_p11_equity_returns_consistency.py` 的 **4 项 `xfail(strict=True)`** 钉住 —— 现在绿（缺陷存在 ⇒ xfail 成立），**修好后会 strict XPASS 而 FAIL**，强制未来实践者翻转断言。其中两项用**静态源码断言**（先剥离 docstring/注释再扫 `returns = …` 的赋值必须引用 `equity`），避免被文档里的示例代码骗过。

### 🟡 P11-D2：Trial Ledger 的参数槽位不适用于均值回归

`TrialRecord` 只有 `fast_window` / `slow_window` 两个数值参数槽（为双均线交叉设的）。本轮把 `window` 塞进 `fast_window`、把 `threshold×10` 塞进 `slow_window`（`round(1.5*10)=15`）。后果：账本里的 `slow_window=15` **不是**任何真实参数，字面读会误解。规范参数记录在 `param_hash` 的 JSON 里（`mean_reversion:{"allow_short": true, "exit_threshold": null, "threshold": 1.5, "window": 20}`），但**需要从指纹反解**才能读到。

### 🟡 P11-D3：`TrialRecord` 缺通用参数字段

与 D2 同源：schema 无 `params_json` 之类的通用槽位，导致任何非「双窗口」策略都必须把参数硬塞进语义不符的列。属 §20 类 schema additive 变更候选。

### 🟢 P11-D4：合法关闭的步骤在二次运行时被报为「未执行」

流程脚本第二遍运行输出 `steps.is_validate.executed=false` 等（附 `IsValidateAlreadyClosed` / `ParametersAlreadyFrozen` / `EvaluationAlreadyPerformed`）。语义上**正确**（系统写入状态不可重放），但摘要的字段名 `executed: false` 容易被误读为「这一步没做」。建议后续加 `status: "ALREADY_CLOSED"` 之类的显式字段（报告类 additive 改进，非协议问题）。

### ✅ 未受影响（已核对，无新缺陷）

- **DSR 计量数学未改动**：`se_sharpe_per_bar` 在 N=1/N=2 之间逐位相同。
- **append-only 保持**：账本第 1 行逐字节不变，30→38 列是 P10 的事，本轮不动 schema。
- **「可声明的状态不是状态」未回退**：`record_trial` 仍无 `counts_toward_dsr_n` 形参。
- **OOS 隔离未破**：`verify_isolation.py` 全通过（2 方法 × 6 检查）。

### 🧹 顺手清理（无语义影响）

**P11-D5**：`scripts/run_dsr_wiring.py` 遗留的未用 import `ParamFreezeLedger` 已删除（本轮新增 Step 4 时残留）。
属纯清理，不改变任何行为；清单中该文件的 `sha256_after` 已同步更新为 `ed4a4640…`，守卫复核通过。

---

## 7. 交付物

| 文件 | 内容 |
|---|---|
| `scripts/quantlab/strategies/mean_reversion.py` | 第二个真实策略（新增） |
| `scripts/quantlab/strategies/__init__.py` | 导出面扩展（保留历史无前缀名 + 新前缀别名） |
| `scripts/run_mean_reversion_second_pass.py` | 完整流程执行脚本（新增） |
| `scripts/run_dsr_wiring.py` | 参数化为实验无关的单一路径 + 折扣反事实 |
| `tests/unit/test_mean_reversion_strategy.py` | 30 项契约测试（新增） |
| `tests/regression/test_p11_equity_returns_consistency.py` | P11-D1 的 4 项 xfail-strict 守卫（新增） |
| `tests/unit/test_dsr_n_multiple_testing.py` | 18 → 22 项 |
| `tests/regression/test_wfo_regression.py` | 守卫链 P11 接续（61 → 70） |
| `experiments/trial_ledger.tsv` | 追加第 2 行（append-only） |
| `reports/phase2-real-strategy-02/second_pass_summary.json` | 流程执行摘要 |
| `reports/phase2-real-strategy-02/true_oos_evaluation.json` | TRUE_OOS 评估产出 |
| `reports/phase2-dsr-01/dsr_evaluation.json` | MA 的 DSR（按 N=2 重算） |
| `reports/phase2-dsr-02/dsr_evaluation.json` | MR 的 DSR（新增） |
| `reports/phase2-p11-changed-files.json` | 本轮变更清单 |

---

## 8. 一句话结论

第二个真实策略（均值回归）已按授权完整跑通：IS_Train 定参（不搜索）→ IS_Validate → 冻结 → TRUE_OOS → 注册为 **T-01** trial，**`dsr_n` 已从 1 变成 2**；折扣机制由「N=1 恒等」变为**可验证的非恒等**（`E[max Z_2]=0.5198`，MA 的 DSR 0.1602→0.0651，相对降 59.4%）；全量测试 **942 通过 / 0 失败**。同时发现一个**严重**缺陷 **P11-D1**（注入的 `equity` 未驱动 `returns`，导致 `sharpe` 等一半指标实际描述买入持有，实测可致符号翻转），已用 strict-xfail 守卫钉住、**按授权不擅自修复**，等待新裁定。
