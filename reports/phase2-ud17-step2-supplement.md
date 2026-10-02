# Phase 2 · UD-17 Step 2 —— **补充指令（优先于 execution-order.md）**

| 项 | 值 |
| --- | --- |
| 发出时间 | 2026-10-01 第三轮 |
| 用户原话 | 「这是发给 Agent 的补充指令，放在 execution-order.md 之上，与它冲突时以这份为准」 |
| 优先级 | **高于 `reports/phase2-ud17-step2-execution-order.md`**；冲突以此为准 |
| 执行顺序 | **先做本文件的 C2 修正，再按 `execution-order.md` 往下走** |

---

## 一、C2 的「下界 = 60」不成立，先改再跑

用户判定：`survivorship_lower_bound_settling_onboarded_before_t0: 60` **不能叫「缺失合约的
下界」**。当前 `exchangeInfo` 共 658 个、候选池 655 个，`SETTLING` 的合约**大概率本来就在
池内、能参与 top-40 排名，并没有缺失**。真正缺失的是已从 exchangeInfo **完全消失**的合约，
这部分**目前没有计数手段**。

### ✅ 已完成的核实（2026-10-01）

**1. 60 个合约是否在 655 个候选池内？**

| 项 | 数量 |
| --- | --- |
| `SETTLING` 且 `onboardDate<=T0` | 60 |
| **在候选池内** | **59** ✅（在池内、参与过排名 ⇒ **不算缺失**） |
| **不在候选池内** | **1** = `DEFIUSDT`（`underlyingType=INDEX`，被 COIN 过滤排除） |
| 全部 `SETTLING` USDT 永续 | 130（129 在池内 / 1 不在池内，同 `DEFIUSDT`） |

**2. 入选 40 标的中当前 SETTLING 有几个？**

**3 个**：`BAKEUSDT`、`FTMUSDT`、`STORJUSDT`。（其余 37 个为 `TRADING`。）
—— 无需新下载，用已有结果即得。

### ✅ 已完成的措辞修改

- **删除**「下界 = 60」全部表述（含 `resolution_stats` 字段名）；
- 字段改名 → 描述性：`settling_onboarded_before_t0_in_pool: 59`、
  `selected_currently_settling_count: 3`、`selected_currently_settling: [...]`；
- 改写为权威原文：
  > 「候选池仅含当前 exchangeInfo 中的合约，其中含 **59** 个正在下架（SETTLING）的合约；
  > 已完全下架的合约不可见，**数量未知**。入选 40 个中有 **3** 个当前为 SETTLING。」
- **明确写出：已完全下架的合约数量未量化，不存在下界。**
- ✅ 已通过 `load_universe` 校验（40 标的）。

### ⚠️ 下游约束

**以上修改完成并通过 `load_universe` 校验后**，才能写入新 trial 记录。
**该 trial 记录里必须带上这条限制说明。**

---

## 二、`dsr_n` 停机判据放宽

| | 原判据 | **新判据** |
| --- | --- | --- |
| 触发停机 | 实测仅 `+1`（= 273） | **实测 `dsr_n` ≠ 272 + 本轮实际登记的网格格数** |

- **漏登几格都会低估多重检验**，不只漏成 `+1`。
- **报告须同时给出三项**：**预期值 / 实测值 / 本轮网格实际格数**。

---

## 三、保持不变的停机条件

**IS_Train 选出的参数 ≠ `momentum/w72/q8/r336` ⇒ 停下汇报，不得继续 Freeze 和 TRUE_OOS。**

汇报内容：
1. 新选出的参数；
2. 新旧参数在 **IS_Train 阶段的关键指标对比**；
3. **排名变化发生在网格的哪一项**。

---

## 四、其余按 `execution-order.md` 执行

下载 13 个新标的（**先查 K 线连续性，重点检查 FTM、1000LUNC 的断点或口径变化**；沿用
`MAX_WORKERS=2` 与限速）→ 重建 manifest/audit → IS_Train 网格逐格登记 → IS_Validate →
Freeze → TRUE_OOS（新 `experiment_id`）。

### 不要做的事

- ❌ 不修改 `wf_config.yaml` 及任何研究边界参数；
- ❌ 新结果变差时不调整策略逻辑或参数；
- ❌ 不顺带开始 Monte Carlo、GA/BO 或任何新功能；
- ❌ 不覆盖或删除 `universe.yaml` 与原 P15 记录；
- ❌ 发现任何可能影响结果判定的新问题，**停下汇报，不自行处理**。

### 汇报要求

1. 新旧 universe 差异；
2. K 线连续性检查结果；
3. **`dsr_n` 的预期/实测/网格格数 三项**；
4. TRUE_OOS 指标（**return / Sharpe / Sortino / MDD / DSR**）；
5. lookahead-analysis 原始输出；
6. 测试套件的**通过/失败/跳过计数**。

---

## 五、`evidence_status` 标注（**用户已核准**）

用户核准：这轮跑完后新结果的 `evidence_status` 标 **`TRUSTED`** 并**附限制说明**，
**不得**标成无条件干净。

**已核准的标注（2026-10-01 第四轮）**：
- 标 **`TRUSTED`** —— 因本轮**已消除 P15 的 P0 级 look-ahead**（UD-17/LA-1）；
- **必须附限制说明**（权威原文，**必须**带进新 trial 记录 + 报告）：
  > 「候选池仅含当前 exchangeInfo 中的合约，其中含 59 个正在下架（SETTLING）的合约；
  > 已完全下架的合约不可见，数量未知。入选 40 个中有 3 个（BAKE/FTM/STORJ，7.5%）当前为
  > SETTLING —— 这说明排名靠前的合约事后被下架并不罕见；已完全下架而不可见的合约中，
  > **很可能也有曾进入 top-40 者**。**残余偏差的大小与方向均未知，不得描述为可忽略或
  > 不构成问题。**」
- **不得**表述为「无条件干净」或「零未来信息」。
- **不得**描述残余偏差为「高估」「可忽略」「不构成问题」——**方向未知**。

### 锁定规则（用户明示）

- `evidence_status` 在**写入新 trial 记录前**锁定为 **`TRUSTED`（附上述限制）**；
- **跑完后不因结果好坏更改**；
- **仅在发现新缺陷时重新讨论**，且**须停下汇报**。
