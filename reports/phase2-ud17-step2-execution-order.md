# Phase 2 · UD-17 Step 2 —— 执行指令（放行版，含三处修正）

| 项 | 值 |
| --- | --- |
| 轮次 | UD-17 Step 2（LA-1 修复）第二阶段 |
| 状态 | ✅ **已放行**（用户 2026-10-01 第二轮：「可以放行，但有一处预期值必须先改，另外两处补进指令」） |
| ⚠️ 优先级 | **`reports/phase2-ud17-step2-supplement.md`（补充指令）优先于本文件**；冲突时以补充指令为准 |
| 前置 | `reports/phase2-ud17-step2-halt-report.md`（停机报告） |
| universe | `configs/universe-pit.yaml`（40 标的，向前 30d PIT） |
| 授权边界 | **不改** `wf_config.yaml` 窗口/手续费/滑点；**不**调策略「救」结果；**不**接 MC/GA/BO |

> ⚠️ **本文件的 C2「下界 = 60」与 C1 停机判据已被补充指令取代**，见
> `reports/phase2-ud17-step2-supplement.md`。下方相关内容保留作历史记录，**执行以补充指令为准**。

---

## 0. 三处修正（用户第二轮明示，**逐条落实**）

### C1 —— `dsr_n` 预期值：**542**，不是 273

- **上一轮错误**：把预期值写成 273 —— 那隐含「不重跑网格、直接沿用 P15 参数」，
  与「选参变化就停机」互相矛盾。
- **本轮正确**：既然要在**新 universe** 上**重跑 IS_Train 网格**（270 格）再选参，
  **每一格登记一次 trial** ⇒ 预期 `dsr_n` = **272 + 270 = 542**。
- **登记要求**：
  - 沿用 `run_cross_sectional_iteration.py` 的**唯一登记路径** `_record_version`；
  - 网格展开 270 格 ⇒ 逐格 `record_trial(trial_kind="T-01")`；
  - 脚本**无**「跳过登记」分支；`counts_toward_dsr_n` 由 §2.4 矩阵派生，不由 agent 判断。
- **报告要求**：**同时给出预期值与实测值**。
- **⚠️ 停机判据（新增）**：若实测 `dsr_n` **仅 +1**（= 273）⇒ **漏登**，会低估多重检验，
  **停下排查**。

### C2 —— 候选池残余幸存者偏差：**不得写「零未来信息」**

- **正确措辞**：**「排名零未来信息；候选池仅含至今仍上市的合约（残余幸存者偏差，
  未完整量化）」**
- **写入位置**：`configs/universe-pit.yaml`（✅ 已改）+ 本报告（✅ 已改）+
  **新 trial 的记录**（待执行时必须含）。
- **量化（2026-10-01 第三轮修正，本项原写作「下界 = 60」，已作废）**：
  ① `SETTLING 且 onboardDate<=T0` 共 60 个，其中 **59 个在候选池内**（在池内、参与过排名
  ⇒ **不算缺失**），仅 1 个 `DEFIUSDT`（`underlyingType=INDEX`）不在池内；
  ② **已完全从 exchangeInfo 消失（彻底下架）的合约不可见，数量未知、未量化、不存在下界。**
  ③ 字段改名描述性：`settling_onboarded_before_t0_in_pool: 59`、
  `selected_currently_settling_count: 3`、`selected_currently_settling: [BAKEUSDT, FTMUSDT, STORJUSDT]`。
- **性质（2026-10-01 第四轮修订）**：该残余幸存者偏差的**大小与方向均未知** ——
  **不得**描述为"高估""可忽略""远小于 P15 原偏差"。已完全下架而不可见的合约中，
  很可能也有曾进入 top-40 者（入选 40 中当前已有 3 个 = 7.5% 处于 SETTLING）。
  ⇒ **不阻塞**（因其不影响点内信息的合法性），但**必须如实标注、不淡化**。

### C3 —— 上市不足 30 天的标的：**列出 + 说明规则**

- **结论**：入选 40 标的中，**0 个** onboard < 30 天（最短 = 1000BONK，**40 天**）。
- **已修缺陷**：首轮 `onboard_date_approx` **全部被左删失**为窗口起点 `2023-12-02`
  （固定探测窗口的伪影，非真实上市日）⇒ 已补 `true_onboard_date` + `days_listed_before_T0`
  （40/40），并在 `method_notes` / `limitations` 记录该陷阱。
- **当前规则**（明确写出）：
  | 环节 | 规则 |
  | --- | --- |
  | TRADING@T0 | `[T0-30d, T0)` 有 ≥ 90% 1h kline（≥ 648 根） |
  | onboard | 首根 kline openTime ≤ T0 |
  | 窗口截断 | kline < 648 根 ⇒ **排除出候选**（不参与排名） |

---

## 1. 执行步骤（按序）

### 步骤 1 —— 下载 13 个新标的（1h）

需下载（PIT 有、RAW 无）：
`1000LUNC, ATOM, BAKE, BIGTIME, BLUR, DYDX, FTM, GALA, MEME, ORDI, STORJ, STX, TRB`

- **⚠️ 用户提醒**：FTM（Fantom→Sonic 迁移）、1000LUNC（重新计价）等合约**历史可能有断点或
  口径变化** ⇒ **入 RAW 前先检查 K 线连续性**（缺失 bar、时间戳跳变、价格量级突变）。
- **限速**：沿用 `MAX_WORKERS=2` + `THROTTLE_S=0.6`，**别再撞 418**。
- 仅 1h（最小足迹）；写入 `data/raw/`。

### 步骤 2 —— 重建 manifest / audit 链

`build_manifest.py` / `audit_data.py`，指向 `configs/universe-pit.yaml`。

### 步骤 3 —— 跑 pipeline

1. **IS_Train 网格**（270 格，**逐格登记**）→ 记录实测 `dsr_n`；
2. **IS_Validate**；
3. **Freeze**；
4. **TRUE_OOS**（一次性）。
- **新 `experiment_id`**（**不复用** `EXP-20260926-01-cs-is-iter` / `EXP-20260926-02-cs-final`）。
- **⚠️ 停机判据**：IS_Train 选出参数 ≠ P15 的 `momentum/w72/q8/r336` ⇒ **停下报告**。

### 步骤 4 —— `record_trial` + `dsr_n` 核对

`dsr_n` 由 272 → **预期 542**（实测核对）。实测 +1 ⇒ 停下排查。

### 步骤 5 —— 原 P15 记录

保持 `UNTRUSTED_REFERENCE` **不变**（`experiments/oos_evaluation_ledger.json` 中
`EXP-20260926-02-cs-final`）。

---

## 2. 汇报要求（按 §21septies）

- 新旧 universe 标的差异；
- 新 TRUE_OOS 指标：**return / Sharpe / Sortino / MDD / DSR**；
- **测试 pass/fail/skip 计数**；
- **lookahead-analysis 原始输出**；
- **`dsr_n`：预期值（542）vs 实测值**（两行口径：协议口径 + 策略族数）。

---

## 3. 禁令（沿用）

- ❌ 不改 `wf_config.yaml` 窗口 / 手续费 / 滑点；
- ❌ 不调策略逻辑或参数「救」结果 —— **如实报告，不管好坏**；
- ❌ 不覆盖 / 复用原 P15 的 `experiment_id` / `trial_id`；
- ❌ 不把原 P15 记录从 `UNTRUSTED_REFERENCE` 改掉；
- ❌ 不接 Monte Carlo / GA / BO；
- ❌ 发现任何**可能影响结果判定的新问题**（类似 P11-D1）⇒ **停下汇报，不要自行决定**。
