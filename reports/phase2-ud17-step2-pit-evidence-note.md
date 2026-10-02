# Phase 2 · UD-17 Step 2 —— PIT 重跑的 `evidence_status` 依据说明

| 项 | 值 |
| --- | --- |
| 日期 | 2026-10-02 |
| 对象 | `EXP-20261001-02-cs-final-pit`（OOS 台账记录） |
| 标注 | `evidence_status = TRUSTED`（写入前锁定，跑完不因结果好坏更改） |
| 授权 | UD-17 Step 2 第四轮用户裁定 |

本文件是 OOS 台账 `evidence_status` 标注所引用的**依据说明**（`references`）。
它只说明「这条 TRUE_OOS 记录应当如何被解读」，不改变记录本身的任何字段。

---

## 1. 为什么与 P15 的 `UNTRUSTED_REFERENCE` 不同

P15 的 `EXP-20260926-02-cs-final` 被判 `UNTRUSTED_REFERENCE`，原因是
**universe 构建存在时点不一致的 look-ahead**（用评估窗口终点之后的
`status==TRADING` + `quoteVolume24h` 快照选币 ⇒ 事后回填赢家）。

本轮（P18）**修掉了这个缺陷**：universe 改为**向前 30d 回看窗口**
`[T0-30d, T0)`（T0 = `2024-01-01T00:00Z`），只使用 T0 **时点可获取**的
`/fapi/v1/klines` 历史 K 线作为唯一时点事实源。

因此本轮记录的缺陷性质与 P15 **不同**，应标 `TRUSTED` **并附以下限制**。

---

## 2. 必须随 `TRUSTED` 一起披露的限制

### 2.1 候选池残余幸存者偏差（未量化，**不存在下界**）

- 候选池取自**当前** `exchangeInfo` 快照（655 个 USDT 永续，COIN 过滤后）。
- 「排名零未来信息」：排名所用的 30d 成交量 / 上市时长均取自 T0 之前，无 look-ahead。
- **残余偏差**：候选池只含**至今仍上市**的合约。**已彻底下架、从 `exchangeInfo`
  消失**的合约不在池内 —— 这部分**数量未知、未量化、不存在下界**。
  （旧表述「下界 = 60」已于第三轮更正删除：那 60 个 SETTLING 合约中
  **59 个本来就在池内、参与过排名，不算缺失**。）
- 入选 40 标的中，当前状态为 `SETTLING` 的有 **3 个（7.5%）**：
  `BAKEUSDT`、`FTMUSDT`、`STORJUSDT`。
- **残余偏差的大小与方向均未知；不得描述为可忽略，也不得描述为不构成问题。**

### 2.2 偏差方向未知

早期版本曾写「方向高估」，已按第四轮指令**全部删除**并改为「**偏差方向未知**」。
理由：幸存者偏差通常使人高估，但本轮存活者（至今 `TRADING`）中**同时包含**
在 T0 时点尚未进入前列、之后才崛起的合约，残余净效应**无法先验判定方向**。

### 2.3 统计功效很低（用户明示的预期管理）

调仓频率 `rebalance_frequency = 720`（每 720 根 1h bar 调仓一次）：

| 段 | bars | 调仓次数（turnover>0） | 计划调仓点 |
| --- | --- | --- | --- |
| IS_Train | 10920 | **15** | 16 |
| IS_Validate | 2160 | **2** | 3 |
| TRUE_OOS | 10248 | **14** | 15 |

- TRUE_OOS 与 IS_Train 的调仓次数**同量级（14 vs 15）** ⇒ 泛化检验的**样本极小**。
- 叠加 `dsr_n = 542` 的多重检验折扣（DSR 仅 0.0917），
- **结论：本轮结果「过了」是弱证据，「没过」也是弱证据。**
  这轮更适合用来**验证流程与治理链是否走通**，**不适合**用来判断是否存在 alpha。
  用户原话（第五轮）：「**这轮更适合用来验证流程，不适合判断有没有 alpha。**」

### 2.4 成本模型

- 含手续费 `fees=0.001` 与滑点 `slippage=0.0005`；
- **不含 funding**（P15 明确不做，P18 沿用）—— 对永续多空策略，这是已知近似。

### 2.5 口径并存（历史遗留，非本轮引入）

`profit_factor` / `trade_count` / `win_rate` / `transaction_costs` / `turnover`
在 TRUE_OOS 里为 `INSUFFICIENT_DATA`：其口径基于**成交/持仓**，而横截面组合
是**连续权重**策略，无离散成交记录。这是**数据/策略属性**，不是流程失败
（`IS_VALIDATE_PASSED` 的纯流程判定已明确区分二者）。

---

## 3. 未纳入标注的事项（用户裁定保留待办）

- 「新选参由规则选出」这一事实本身**不构成**额外保留：选参规则（IS_Train
  per-bar Sharpe 最大）在评估前固定、OOS 从未参与选择。
- 但 `dsr_n` 已包含**两组** 270 格网格（P15 + P18），DSR 折扣已按此计入。

---

## 4. 引用

- `reports/phase2-p15-lookahead-audit.md` —— P15 look-ahead 的原始审计。
- `reports/phase2-ud17-step2-execution-order.md` —— 本轮执行顺序。
- `reports/phase2-ud17-step2-supplement.md` —— 第三轮补充指令（C2 更正）。
- `reports/phase2-ud17-step2-halt-report-select-change.md` —— 首轮停机报告。
- `reports/phase2-cross-sectional-pit-true-oos/true_oos_evaluation.json` —— 被标注的评估产物。
