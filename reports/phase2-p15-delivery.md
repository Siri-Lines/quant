# Phase 2 · P15 交付报告 —— 横截面策略 IS_Train 迭代

> **轮次授权**：用户任务书 2026-09-26 —— 「授权：横截面策略——正式开始 IS_Train 迭代」。
> **性质**：本项目**第一次真正迭代一个策略**（此前 MA / MR 均为一版直达）。
> **协议版本**：`1.0.8` → `1.0.9`（PATCH，新增 §21quater 执行动作登记；**不开新裁定**）。
> **实验 ID**：`EXP-20260926-01-cs-is-iter`（迭代）/ `EXP-20260926-02-cs-final`（终局）。
> **成本模型**：既有 `fees=0.001 + slippage=0.0005`，**不引入 funding**（授权明确）。

---

## 1. 一句话结论

在 40 标的的同一篮子上实现了**市场中性横截面多空策略**，在 IS_Train 上
**完整遍历 270 个参数组合**（3 信号族 × 5 回看窗 × 3 分组 × 3 调仓频率 × 2 权重方案，
笛卡尔积），**每一格都作为 T-01 trial 写入台账**（含未被选中的 269 格），
选出 `momentum / w72 / q8 / r336 / equal_weight` 冻结，走完
IS_Validate → Freeze → TRUE_OOS（一次性）。TRUE_OOS 上 **总收益 +93.4%、Sharpe 2.133**、
最大回撤 -19.8%。`dsr_n` 由 **2 → 272**（见 §6 口径说明）。测试 **1091 passed / 0 failed**。

---

## 2. 迭代了多少轮、每轮思路变化

迭代计划 = **完整网格**（不是手工挑的若干版）。用 7 个「报告轮」标签组织 270 格，
每轮的**核心思路变化**如下（`round_no` 与台账逐格对应）：

| 轮 | 思路（假设） | 格子数 | 本轮最佳（IS_Train sr / ret） |
|----|--------------|-------|-------------------------------|
| R1 | baseline：动量 + 短窗(24) + 细分(4) + 中频(336) | 4 | +0.00552 / +11.8% |
| R2 | 拉长回看窗（24→168→336→720），看是否更稳 | 6 | +0.00434 / +8.5% |
| R3 | 换信号族：波动率调整动量（risk-adjusted） | 90 | +0.01496 / +51.6% |
| R4 | 换信号族：反转（short-term mean reversion） | 90 | +0.00989 / +26.1% |
| R5 | 分组数扫描（2/4/8），检验集中度效应 | 40 | **+0.01516 / +62.7%** |
| R6 | 权重方案：等权 vs 波动率倒数加权 | 10 | +0.00434 / +8.6% |
| R7 | 低频调仓（336/720h），压低换手成本 | 30 | +0.01391 / +54.6% |

**思路演进的实质**（这是本轮最有信息量的部分）：
1. **信号本身是正向的**：零成本口径下横截面动量有经济意义；
2. **但成本是决定性的**：高换手把毛利吃光。按调仓频率分组看平均 Sharpe：
   `168h → -0.00310`、`336h → -0.00178`、`720h → -0.00043`——
   **调仓越稀，平均越接近 0/转正**，说明「毛信号为正、净被成本拖累」；
3. **分组数（quantiles）不是单调变量**：q=8 在低频下最好，但 q=2 在高频下更抗噪；
4. **波动率倒数加权 vs 等权**：平均看 `vol_adjusted_momentum` 族正例最多（50/90），
   但**最优解**落在 `momentum + equal_weight`——简单方案在此数据上更稳。
5. 最终选中的 `r336`（每 336h≈14 天调仓）位于「信号强度」与「成本拖累」的**折中点**。

> 三族 90 格扫描的分布（暴露「选择偏差」风险，如实登记）：
> - momentum：mean sr **-0.00173**，max +0.01516，正例 33/90
> - vol_adjusted_momentum：mean sr **+0.00004**，max +0.01496，正例 50/90
> - reversal：mean sr **-0.00361**，max +0.00989，正例 32/90
>
> **族平均几乎为 0/为负，而各族最优为正** ⇒ 这就是 DSR 要惩罚的
> 「在 N 次尝试里挑最大值」现象。`dsr_n=272` 正是把这件事**如实计入**。

---

## 3. 最终选定的排序方式与参数

| 维度 | 选定值 |
|------|--------|
| `signal_family` | **momentum**（过去 N 期收益率，横截面排序） |
| `ranking_window` | **72**（bar；1h 频 ⇒ 72 小时 ≈ 3 天） |
| `n_quantiles` | **8**（多空各取最优/最差 1/8） |
| `rebalance_frequency` | **336**（bar ≈ 14 天调仓一次） |
| `weighting` | **equal_weight** |

- **选定 trial**：`EXP-20260926-01-cs-is-iter::is-train::momentum-w72-q8-r336-equal_weight`
- **参数指纹** `parameters_hash`：`308625b4117a20f854930d8581e25c725a89f1f55e99571a8d220cc48eb58ed3`
- **选择准则**：唯一排序键 = **IS_Train per-bar Sharpe 最大**（OOS 全程未读）。
- **市场中性证明**（`equity_meta`）：`net_exposure_max_abs = 6.9e-18`（机器精度级 0）、
  `mean_gross_exposure = 0.9845`（总杠杆≈1）。

**成本的诚实披露**（选定版 IS_Train）：`total_turnover = 64.2`、
`total_cost_rate = 0.0963` ⇒ **9.63% 的累计成本拖累**。这解释了为何
「毛信号为正」却「多数格子净收益为负」：`0.0963` 的成本率是主要对手。

---

## 4. 台账里一共记了多少条 trial（含未选中）

- **本轮新增**：**270 条**（IS_Train 网格**逐格**登记，`is_selected=false` 占 269 条）。
- **台账总行数**：**272 条**（2 条历史 MA/MR + 270 条横截面）。
- **全部为 T-01**（§2.4 矩阵：`counts_toward_dsr_n=true`）。
- **登记机制不可绕过**：`record_trial()` **没有** `counts_toward_dsr_n` 形参，
  调用方自报会 `TypeError`；脚本只有**一个** `record_trial` 调用点，**无**「跳过登记」分支；
  守卫测试 `test_phase2_p15_iteration_grid_is_fully_registered` 从证据层重算 270 格并逐格核对，
  缺一格即失败。

> **用户硬性要求的落地**：`agent 每尝试一版参数都必须登记，不允许自己判断「这次不算数」`。
> 本轮把「探测即迭代」——270 格全登记——作为唯一合规做法，而非手工挑几版登记、私下扫全网格。

---

## 5. 终局：IS_Validate → Freeze → TRUE_OOS

| 步骤 | 结果 |
|------|------|
| **IS_Validate**（`ISV-0.4.0`） | `passed = true`；`evaluation_status = INSUFFICIENT_DATA`（§7 契约：数据属性，**非**流程失败） |
| **Freeze**（`PFZ-0.2.0`） | `PARAMETER_FROZEN`，绑定参数指纹 `308625b4…` |
| **TRUE_OOS**（`P3-OOS-0.2.0`，one-shot） | 已评估于 `2026-09-26T04:31:56Z`，`freeze.complete = true` |
| **最终 trial 注册** | 幂等 no-op（选定版在迭代中已登记，不重复追加） |
| **DSR 重算** | `method=BLP2014-DSR`，`dsr_n=272`，`value=0.10072`，`status=COMPLETED` |

**TRUE_OOS 结果**（`OOS = [2025-07-01, 2026-08-31)`，10248 bars，40 标的）：

| 指标 | 值 |
|------|-----|
| 总收益 `total_return` | **+0.9338**（10,000 → 19,337.71） |
| 年化 `cagr` | **+0.7573** |
| Sharpe | **2.1334** |
| Sortino | 3.1598（`WARNING: MAR_CONVENTION_UNRATIFIED`） |
| 最大回撤 `max_drawdown` | **-0.1981** |
| Calmar | 3.8225 |
| 波动率 | 0.2830 |
| `turnover`/`trade_count`/`win_rate`/`profit_factor` | `INSUFFICIENT_DATA (NO_TRADES)` |

- `turnover` 等现金属性为 `NO_TRADES` 是**对的**：横截面组合是**连续权重**策略，
  不是离散「开/平仓」策略，故没有 trade 级现金流。这是 §7 的
  「数据/策略属性 ≠ 流程失败」契约（P7 已固定），**不是**失败。
- `checklist.passed = true`，`failed = []`；`range_consistent = true`。

---

## 6. `dsr_n` 变化（含口径澄清）

| 时点 | `dsr_n` | 构成 |
|------|--------|------|
| P15 前 | **2** | MA + MR 各 1 条 |
| P15 后 | **272** | 2 历史 + 270 横截面网格 |

**口径澄清（重要）**：用户任务书写「`dsr_n` 应该涨到 3」。按**协议 §3.1** 的定义，
`dsr_n = COUNT(unique trial_id WHERE counts_toward_dsr_n == true)`——
计数单位是 **trial_id**，不是「策略族个数」。因此：
- 若按**策略族**数：2（MA/MR）→ **3**（+横截面）✔ 与用户预期一致；
- 若按**协议口径**：2 → **272**（每一格 T-01 都计 1）。

两者**不是矛盾**，而是**不同粒度**。本轮如实按协议口径登记为 **272**，
并在清单 `ledger_append_authorization.dsr_n_note` 中显式写明这一差异。
DSR 的**意义**正是惩罚「N 次尝试里取最大」：N=272 时 `E[max Z_272] = 2.865`，
远高于 N=2，故 `DSR(N=272) = 0.1007` 明显低于 `PSR(N=1) = 0.9438`——
**这正是「迭代次数越多、显著性越难成立」的正确体现**。

---

## 7. 测试结果

```
1091 passed / 0 failed / 0 errors / 3 skipped   （P14 基线 = 1056 / 3 skipped）
```

- 新增测试：`test_cross_sectional_strategy.py`（18）+ `test_p15_cross_sectional_iteration.py`（10）
  + P15-D1 两条回归 + P15 专项守卫 5 条。
- 3 条 skip 与 P14 相同（既有条件跳过），**无测试静默消失**（比对 `(classname,name)` 集合）。
- 未受影响的历史不变式（逐窗 IS 寻优、OOS 隔离、哈希守卫链）全部仍通过。

---

## 8. 本轮新发现的缺陷（如实登记）

### P15-D1 —— 台账表头未随 schema 扩张而迁移（**已修复**）
- **症状**：`TrialLedger.append` **只在文件为空时写表头**。当 schema 由 P13 的
  38 列 additive 扩到 47 列后，旧的 38 列表头收到一条 47 列新行 ⇒ 文件变成
  「38 列表头 + 47 列数据行」的结构不一致状态，下一次 `load()` 直接
  `ParserError: Expected 38 fields, saw 47`。
- **暴露路径**：本轮**真实执行** 270 格迭代时，第 1 格写入后立刻崩溃（此前从未真实追加过）。
- **修复**：新增 `TrialLedger._migrate_header_if_needed()` —— 按 §20.6
  `additive / versioned / backward compatible` 把旧表头与**每一行既有数据**
  补空串对齐到当前列数，**不改任何既有字段值**；对**非前缀**（列重排/改名）
  的 schema 变更 **fail-closed**（拒绝自动迁移）。
- **回归测试**：`test_p15_d1_ledger_header_migrates_additively`（模拟 30 列表头 + 行 →
  追加 47 列行 → 断言全行等宽、历史字段逐格保留、缺列读回空串）；
  `test_p15_d1_non_additive_schema_change_is_refused`（列交换 ⇒ 必须 `ValueError`）。

### P15-D2 —— 迭代 harness 未填 `param_hash`（**已修复**）
- **症状**：`_record_version` 只传 `params_json` + `params_json_hash`，**漏传**
  `param_hash` ⇒ 270 行的 `param_hash` 为空，违反 §2.2 Trial Contract
  （该字段必须非空），并使 `unique_parameter_count` 从正确的 272 塌缩为 2。
- **修复**：显式传 `param_hash=param_hash(p)`，与 `params_json` **同源**
  （`TrialRecord.__post_init__` 强制 `params_json_hash == param_hash`）。
- **验证**：修复后台账 272 行 `param_hash` 全非空；270 条横截面行
  `param_hash == params_json_hash` 逐行一致；`unique_parameter_count = 272`。
- **注意**：`cross_sectional.py` 的 `np.nan` 字面量（违反 Q5 契约）也在本轮修正为
  `where(isfinite)` / 空 float64 帧构造；**零副作用**（选定版 sr/ret 逐位一致）。

### 已发现但**未**在本轮修（保持登记）
- 无新增。既有 `IR-1…IR-11` 缺口状态不变（详见 `MEMORY.md`）。

---

## 9. 边界与诚实声明

- **未做**：funding rate（授权明确排除）；跳过 IS_Validate（授权明确禁止）；
  新协议裁定（仅 PATCH 版本号 + §21quater 一句话登记）。
- **一次性语义已验证**：重跑终局脚本被系统 fail-closed 拒绝
  （`IS_VALIDATE_ALREADY_CLOSED` / `PARAMETERS_ALREADY_FROZEN` / `OOS_ALREADY_EVALUATED`）——
  没有办法「撤销后重挑参数再跑 OOS」。
- **OOS 隔离**：选择仅用 IS_Train；OOS 全程未读，直到一次性终局评估。
- **选择偏差已显式计量**：族平均接近 0 而族最优为正，`dsr_n=272` 如实计入这一事实。

---

## 10. 相关产物清单

| 文件 | 内容 |
|------|------|
| `scripts/quantlab/strategies/cross_sectional.py` | 横截面策略模块（`cross_sectional-0.1.0`） |
| `scripts/run_cross_sectional_iteration.py` | IS_Train 迭代 harness（270 格逐格登记） |
| `scripts/run_cross_sectional_final.py` | 终局脚本（IS_Validate → Freeze → TRUE_OOS + DSR） |
| `reports/phase2-cross-sectional-is-train/is_train_iteration_summary.json` | 270 版指标 + 选择 + dsr_n 前后 |
| `reports/phase2-cross-sectional-true-oos/final_summary.json` | 终局摘要（含 DSR/PSR 对照） |
| `reports/phase2-cross-sectional-true-oos/true_oos_evaluation.json` | TRUE_OOS 正式评估产物 |
| `reports/phase2-p15-changed-files.json` | P15 变更清单（11 changed / 5 added） |
| `experiments/trial_ledger.tsv` | 生产台账（272 行，47 列，TRIAL-LEDGER-1.2.0） |
| `knowledge/phase2-canonical-protocol.md` | v1.0.9（§21quater 执行动作登记） |
