# P5 任务书 —— Monte Carlo 基础设施（稳健性诊断）

- **报告 ID**：`P5-MONTE-CARLO-ORDER-1.0.0`
- **生成日**：2026-10-04
- **性质**：任务书（本文）。实现、验收与诊断结果以本文为准；后续修订须在此追加（不改写）。
- **约束总纲**：不新增协议章节（除非出现真实缺陷）；不改研究配置与任何台账；
  禁止改写历史；写守卫登记只用已有 `refresh_manifest_hashes.py`，不手改清单。

---

## 1. 目的

对一条**已有的**策略收益序列做重采样，给出**夏普、总收益、最大回撤**的分布，
作为**稳健性诊断**。

**它不是 trial**：不改变 `dsr_n`，不写 trial 台账（trial kind T-06 的既有裁定：
`is_execution=True / is_trial=False / counts_toward_dsr_n=False`）。

**局限（报告必须写明）**：Monte Carlo 重采样**不能衡量参数选择的过拟合** ——
那是 DSR / PBO 的职责。它回答的是「如果历史以相同分布重演，这个策略的
指标分布如何」，而不是「在 N 次尝试中挑最好者的虚高有多少」。

## 2. 设计裁定（用户给定，不可自行增删）

1. **阻塞长度**：取策略的调仓间隔（P18 是 **720 根 bar**），另报 **0.5 倍（360）**
   与 **2 倍（1440）** 作为敏感性。理由：让每个块大致对应一个持仓周期，
   保留持仓带来的相关性。
2. **P5 只做诊断，不设通过门槛**。门槛等有真实数据之后再定 —— 现在设门槛
   就多了一个研究者自由度。
3. **不碰 TRUE_OOS**：横截面策略族的 OOS 已被宣告用尽，在 P18 的 OOS 收益
   序列上再做 Monte Carlo 等于再看一次。**开发和验收只用 IS_Train 序列
   与合成数据。** 不读取任何 OOS，不切换 `FROZEN_EVALUATION` 阶段。

## 3. 方法

- **平稳 bootstrap（stationary bootstrap，Politis & Romano 1994）**：对一维
  策略 bar 收益序列重采样，**不重跑策略**。块长为几何分布，参数化为
  **平均块长 = 调仓间隔**；i.i.d. bootstrap 即平均块长 = 1 的特例（对照用）。
- 重采样 **10000 次**；随机种子**固定并写入结果**。
- 用 **5 个不同种子**重复，报告各分位数的波动，以量化 Monte Carlo 误差。
- **输出**：夏普、总收益、最大回撤的 **5% / 50% / 95% 分位**，以及
  **夏普 ≤ 0 的占比**。

## 4. 数据边界

- 只用 **P18 选中配置在 IS_Train 的收益序列**（运行时按 P18 终局脚本同一路径
  重算：`Segment.IS_TRAIN` + `ResearchPhase.RESEARCH`，不落任何 OOS 读取），
  以及**合成数据**。
- 台账只读（读 `dsr_n` 供「不变」证明），不写。

## 5. 验收

1. **合成 i.i.d. 序列**：对已知真值，95% 区间覆盖率在合理范围内。
2. **合成自相关 / 波动聚集序列**：块 bootstrap 的区间应**宽于** i.i.d. bootstrap，
   且**块长越大越宽**。
3. **同一种子两次运行结果逐位相同**。
4. **Monte Carlo 运行不写入 trial 台账，`dsr_n` 不变，并有测试证明**。

## 6. 执行顺序（用户给定）

1. **第一步**：把本任务书写入本文件，之后以该文件为准。
2. **先只读核查**：仓库里已有的 Monte Carlo 相关代码、桩和测试，列出现状，
   再动手实现。

## 7. 只读核查结果（2026-10-04，动手前完成）

| 项 | 现状 |
|---|---|
| `scripts/quantlab/trials.py` | `T06_MONTE_CARLO_RESAMPLE`（T-06）已定义；spec：`is_execution=True / is_trial=False / is_selection_opportunity=False / counts_toward_dsr_n=False` |
| `tests/unit/test_dsr_n_multiple_testing.py` | `test_monte_carlo_is_not_a_trial`（slow 清单内，11.31s）+ `test_monte_carlo_kind_spec_says_false` + `test_bootstrap_and_stress_and_windows_are_not_trials` —— **「MC 不算 trial」的边界测试已存在并通过** |
| `scripts/quantlab/evaluation/engine.py` | `"monte_carlo"` 是 Phase 2 预留占位块（`deferred_component_block` → `NOT_PERFORMED`）；**本任务不改 engine.py**（占位块由评估引擎消费，另行接线） |
| `scripts/quantlab/evaluation/metrics.py` | 模块级声明「Monte Carlo / 参数邻域 / 批量调用必须能安全复用它」（纯函数、无随机、无 IO）；口径：Sharpe=`mean/std(ddof=1)·√AF`、MDD=`(eq/eq.cummax()-1).min()` 带符号、total_return=`ending/starting-1` |
| **重采样实现** | **不存在**（无 bootstrap / stationary bootstrap 代码、无 runner、无 MC 测试）—— 本任务即实现它 |
| P18 选中配置 | `EXP-20261001-01-cs-is-iter-pit::is-train::momentum-w720-q8-r720-equal_weight`（momentum, w=720, q=8, **r=720**, equal_weight；fees=0.001/slip=0.0005；`configs/universe-pit.yaml` 40 币；台账 IS_Train per-bar Sharpe=0.016736090499436907 供对账） |
| IS_Train 收益序列 | 不落盘，按 P18 终局脚本同一路径运行时重算（`cs.bar_returns(close_tr, build_target_weights(...), fees, slippage)`）；TIMEFRAME=1h ⇒ AF=8760 |
| 守卫登记 | 守卫参数化列表为显式清单，新文件不登记即不受守卫（§17：`added`+`covered_by_hash_guard:false` 下一轮才纳入）；`refresh_manifest_hashes.py` 只刷已列条目、**不新增条目** ⇒ 本任务新增文件**无需也不动清单** |
| 台账 | `experiments/trial_ledger.tsv`（542 行）；MC 只读 |

## 8. 落点（依核查结果确定）

| 文件 | 角色 |
|---|---|
| `scripts/quantlab/evaluation/monte_carlo.py` | 核心模块：stationary bootstrap（iid=平均块长 1 特例）、向量化指标、分位数汇总。纯函数、固定种子、无 IO |
| `scripts/run_monte_carlo_p5.py` | runner：重算 P18 选中配置的 IS_Train 收益序列 → MC（3 块长 × 5 种子 × 10000 次）→ 写 JSON + MD 报告；读 `dsr_n`（只读，供「不变」证明） |
| `tests/unit/test_monte_carlo_p5.py` | 验收测试（§5 四条 + 指标口径与 metrics.py 对账 + 源码静态断言「不碰台账」） |
| `reports/phase2-p5-monte-carlo/` | 结果输出目录（JSON + 由 runner 生成的 MD） |
| `reports/phase2-p5-monte-carlo-diagnosis.md` | 诊断报告（含局限声明、耗时、时钟起止） |
