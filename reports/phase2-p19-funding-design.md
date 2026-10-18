# Phase 2 · P19 — 登记通道补洞 + 资金费率成本模型设计（**只读设计，未实现**）

> 本轮性质：**一轮批处理**（C1 实现 / C2 待确认 / C3 只读 / D 只读设计）。
> **未消耗 OOS、未注册 trial、`dsr_n` 保持 542、未改台账与研究配置、未进入实现。**

---

## 0. 局限声明（必读，置于一切结论之前）

1. **D2 的数值不来自仓库内的 RAW。** 仓库 `data/raw/binance/futures/*.parquet` 里
   **完全没有资金费率数据**（列名并集只有 `close/date/high/low/open/volume`；
   `find data -iname "*fund*"` 为空）。本轮 D2 用的 62,830 条费率是**当场调
   `/fapi/v1/fundingRate` 实时抓取**的，**未落盘入 RAW、未进 manifest**。
   ⇒ **这组数字无法从仓库逐字节复现**，只能作为「量级探针」，**不得引用为评估结果**。
2. **D2 只覆盖 `IS_Train`**（`[2024-01-01, 2025-03-31)`），**没有读取、没有估算、没有触碰
   `TRUE_OOS` 一个字节**。任何「资金费率对 TRUE_OOS 结论的影响」在本轮**均属未知**。
3. **D2 是单配置、单路径的点估计**，不是分布。统计功效极低（只有 5 个季度）；报告里
   给出的 t 值仅用于说明「与 0 不可区分」，**不构成显著性检验**（没有预先定假设、
   没有多重检验校正、样本在时间上强相关）。
4. **D2 的净额符号不稳定**，且是两条 ~0.072 量级腿相减的**残差**（残差/毛额 = 2.4%）。
   ⇒ **不得把「净额接近 0」读成「资金费率可忽略」**。压力测试（§6.4）显示同一份数据下
   净额可从 −0.40% 变到 +0.67%，即总收益的 −5.6% 到 +9.5%。
5. **D2 未建模的项**：借币/融券成本、强平与保证金、交易所对费率的上下限截断、
   `markPrice` 与 `close` 的基差（本项目用权重法，不需要价格，故此项不进入计算，
   但意味着**无法用 markPrice 交叉校验名义价值**）、下单冲击、资金费率的
   「预测-结算」信息时点（本轮用实际结算值，**无未来信息**）。
6. **D2 用的是「常数分数权重」记账**（`tw` 在两次再平衡之间保持不变），隐含每 bar
   静默再平衡。真实持仓的币数量固定、名义价值会随价格漂移。两种记账的 funding 差异
   是二阶的，但**未量化**。
7. **C3 的结论是「未找到」，不是「不存在」。** 历史会话检索工具返回 0 条
   （`conversation_search` 两次均空），仓库内可检索的只有任务书与 Agent 自己写的
   日志。**「仓库里没有」≠「用户没说过」**。
8. **本报告不构成任何裁定。** 所有 §7 的推荐都是**建议**，须由用户在指令文件里明文
   确认后才生效（技能红线：修改护栏/口径须人类明文授权，Agent 不得自行判定）。

---

## 1. 本轮做了什么 / 没做什么

| 项 | 状态 |
|---|---|
| C1 `--add` 的 `added` 路线 | ✅ **已实现**，`36 passed`（见 §2） |
| C2 两个文件正式登记 | ✅ **已执行**（2 条 `--add` + 1 条 `--apply` 刷新；`--check` = 一致，见 §3） |
| C3 授权来源核查 | ✅ 只读完成，结论 = **未找到明文授权** → 用户**追认**，已登记（见 §4） |
| D1 数据/成本模型/对齐算法 | ✅ 只读完成（见 §5） |
| D2 IS_Train 量级估算 | ✅ 只读完成（见 §6） |
| D3 待决定事项 | ✅ 已列（见 §7），**其中 b 项指出了用户初步看法的 5 处漏洞** |
| 实现资金费率 | ❌ **未做**（本指令明确「停机，不进入实现」） |

---

## 2. C1 — `--add` 的 `added` 路线（已实现）

### 2.1 语义（两条路线，零新增开关）

| 前置条件 | 区块 | 条目形状 | 含义 |
|---|---|---|---|
| 有上期端点 | `changed` | `{sha256_before, sha256_after, change:"MODIFIED", reason}` | **与改动前逐项一致**（回归项） |
| 无上期端点 | `added` | `{sha256, covered_by_hash_guard:false, change:"ADDED", reason}` | 首次纳入（§17），**下一轮**才进守卫参数化列表 |

共同约束不变：`--reason` 必填（缺 ⇒ RC=1）、已存在条目 ⇒ 拒绝（幂等）、dry-run 默认、
`--apply` 才写盘、写盘**沿用原文件行尾**（`newline=""` + 手工落 EOL，不强制 LF）、
对历史期仍需 `--allow-historical`。

**未新增任何 CLI 选项；`changed` 路线的 before 解析逻辑（`prev_endpoint`）一行未动。**

### 2.2 一处必要的连带变更（**必须先说**）

`tests/unit/test_step2_closure_scripts.py` 已被 **P18 的 `added` 块**登记，
C1 动了它 ⇒ 按纪律「改测试文件也算改文件，本轮动它须同登当期清单」，它必须被登记。

`--check` 已如实报出：

```
[refresh] reports/phase2-p18-changed-files.json: 陈旧 1 条
    [added] tests/unit/test_step2_closure_scripts.py
        sha256: 32ce8089cc20ac1c… -> bf31348b982c2704…   
[refresh] 合计陈旧条目: 1（期=p18，最新=p18）
```

**但 `--add` 拒绝它**（实测）：

```
[refresh] --add 失败：tests/unit/test_step2_closure_scripts.py 已在该清单的 added 块中
（幂等保护）—— 已列条目的哈希刷新请用 --apply（不要重复新增）
```

原因：`prev_endpoint` 排除**目标期及之后**的期，而该文件只在**目标期 P18** 的 `added` 里
⇒ 「无上期端点」本应走 `added` 路线，但它已在 `added` 中 ⇒ 幂等保护拒绝。
**→ 该文件的正确通道是 `--apply`（刷新已列条目），不是 `--add`。** 这暴露一个
真实缺口：**刷新通道不携带 `reason`**（§8-9）。

⇒ 因此 C2 实际是 **2 条 `--add` + 1 条 `--apply` 刷新**（后者无法带理由，
理由以本报告 §3.3 与当天日志代偿）。

---

## 3. C2 — 正式登记（**已执行**：2 条 `--add` + 1 条 `--apply` 刷新）

**用户已确认三条原文（2026-10-18，会话内）。执行结果：**

| # | 文件 | 通道 | 区块 | 结果 |
|---|---|---|---|---|
| 1 | `.workbuddy/skills/governance-guard-driven-implementation/SKILL.md` | `--add --apply` | `added` | ✅ 写入，`sha256=1d0caa10…` |
| 2 | `scripts/quantlab/refresh_manifest_hashes.py` | `--add --apply` | `added` | ✅ 写入，`sha256=3fb86bde…` |
| 3 | `tests/unit/test_step2_closure_scripts.py` | **`--apply` 刷新** | `added`（原有条目） | ✅ `32ce8089… → bf31348b…` |

清单文件的字节级影响：**13 insertions / 1 deletion**，行尾 `297 CRLF / 0 裸 LF`（沿用原行尾，
未整体改写）——见 §附录 A-6。

### 3.1 `SKILL.md`（`added` 路线，已写入）

- 磁盘 `sha256`：`1d0caa10f65c4baea3e824907f9a12d798c6b4c4db0795f8bc766e263555d996`
- **写入的 reason**：

  > P19 首次纳入守卫（§17：added + covered_by_hash_guard:false，下一轮才正式纳入哈希守卫）。治理技能文档：护栏驱动的实现流程（三分类 / 红线=修改护栏须指令文件中人类明文授权、Agent 不得自行判定 / 登记通道 --add）；2026-10-07 自用户级技能目录移入本仓库路径。

### 3.2 `refresh_manifest_hashes.py`（`added` 路线，已写入）

- 磁盘 `sha256`：`3fb86bde5f9ef17d0ba5e8216f15509551d5ff5c9d9bf6e87f766dd72f5b83ea`（**含 C1 改动**）
- **写入的 reason**：

  > P19 首次纳入守卫（§17：added + covered_by_hash_guard:false）。期次清单哈希治理工具：刷新已列条目（--apply，沿用原行尾）+ 显式新增条目（--add，changed/added 双路线：有上期端点=changed、无=added；before 程序化解析；reason 必填）。此前仅见于 §21ter reviewed_exclusions（无哈希），不受哈希守卫监控。

### 3.3 `test_step2_closure_scripts.py`（`--apply` 刷新，已写入）

- `sha256`：`32ce8089cc20ac1c…` → `bf31348b982c27048e9be199a6ba7678d38eed3637f4f8393f278fe1473a67e1`
- **该条无法携带 reason**（刷新通道无 `reason` 字段），**理由由本文件记录**：

  > P19 C1 为 --add 补齐 added 路线时同步改写本文件的 --add 测试段：新增 added 条目形状/缺理由拒绝/已列拒绝/dry-run 不写盘/--apply 沿用 CRLF 五项，并把原 changed 路线测试强化为断言 `block=="changed"` 与四键集合；删除已不成立的「无上期端点必须拒绝」用例。被测对象即 `refresh_manifest_hashes.py`（C1 同轮改动）。

### 3.4 收尾复查

```
$ refresh_manifest_hashes.py --check
[refresh] reports/phase2-p18-changed-files.json: 一致
[refresh] 合计陈旧条目: 0（期=p18，最新=p18）
RC=0
```

---

## 4. C3 — P5 把 `monte_carlo` 移出禁止清单的授权来源（只读结论）

### 4.1 结论

**仓库内没有找到用户指令里的明文授权。** 按红线**未自行补登记**，已提交用户裁定。

**用户裁定（2026-10-18，会话内）**：**追认** —— 「当时确实授权过」。
⇒ 本轮据此在 `REGISTERS.md` 追加一句追认登记（**只追加、不改历史**）。
**⚠️ 用户未给出具体理由**；本报告**不代为拟写理由**，登记文本如实写明
「理由未提供」，留待用户后补。这是有意的：**不得让 Agent 替人类把理由补完**
（否则又回到「自证式 RATIFIED」）。

### 4.2 检索证据（逐处）

| 检索对象 | 结果 |
|---|---|
| `reports/phase2-p5-monte-carlo-order.md`（任务书，87 行） | `grep -n "禁止清单\|§11"` **0 命中**。`monte_carlo` 的 4 处命中（行 70/71/83/84）全部是模块名/占位块名，**无一处涉及「从禁止清单移除」** |
| 同文件 §7 表格「守卫登记」行（原文） | 「守卫参数化列表为显式清单…`refresh_manifest_hashes.py` 只刷已列条目、**不新增条目** ⇒ 本任务新增文件**无需也不动清单**」—— 说的是**不动清单**，与「移除 `monte_carlo`」是相反方向 |
| `.workbuddy/memory/2026-10-04.md`（指令开始行，全文 1 行） | 「…只读核查→实现 stationary bootstrap…**不碰OOS、不写台账、不改配置**」—— 无相关内容 |
| `.workbuddy/memory/2026-10-05.md`（指令结束行） | 含「首跑3护栏失败已修（**§11授权修订**+§21ter接线+Q5消除NaN构造）」—— **这是 Agent 自己写的收尾日志，不是用户的授权语句** |
| `conversation_search`（两次，分别检索 P5 移除 monte_carlo / §11 授权修订） | **0 条结果**（历史会话不可检索） |

### 4.3 关键区别（须写清，否则追认会追错对象）

若当时确曾发生「把 `monte_carlo` 从 §11 禁止清单移除」这一动作，那么**证据链断在**：
- **动作**：确有其事（`test_no_phase2_features_were_implemented` 的清单现在是改过的）；
- **授权**：**无人类明文**，只有 Agent 事后在日志里的「§11授权修订」自述。

⇒ 这正是「**自证式 RATIFIED**」的形态：Agent 既做了改动，又自己写了「已授权」。

**请用户裁定其一**（**已裁定 = 选项 1 追认**）：
1. **追认**（写明「P5 当时我确实授权移除 `monte_carlo`，理由 = …」）⇒ 我再补登记一句到
   `REGISTERS.md`（只追加，不改历史）；← ✅ **用户已选此项**（理由未随来，登记留待补）
2. **不追认** ⇒ 需评估是否把 `monte_carlo` **退回禁止清单**并重跑
   `test_no_phase2_features_were_implemented`（**这是新的实现轮，不在本轮**）；
3. **无法判定** ⇒ 在 `REGISTERS.md` 记「授权来源存疑，待补」，**不动作**。

### 4.4 已执行的追认登记（追加到 `REGISTERS.md`）

> **P5 `monte_carlo` 移除 §11 禁止清单 — 授权追认（2026-10-18）**
> 用户于 P19 会话内明确追认：「当时确实授权过」⇒ 该移除**有**人类授权，此前
> 证据链缺失（仓库内仅存 Agent 自写的「§11授权修订」日志，不构成授权证据）。
> **具体理由用户未提供，留空待补；Agent 不代拟。** 本条为**追认**，不是
> 「Agent 自行判定为授权修订」—— 判定者为人类，时间戳在事实之后。

---

## 5. D1 — 只读核查

### 5.1 RAW 里资金费率数据的现状

**结论：一条都没有。**

| 检查 | 结果 |
|---|---|
| `data/raw/binance/futures/*.parquet` 列名并集 | `['close','date','high','low','open','volume']` —— **无任何 funding 字段** |
| `find data -iname "*fund*"` | **0 个文件** |
| parquet 文件数 | 59（其中 53 个 `-1h` K 线文件） |
| `scripts/download_data.py` 的端点 | **只有 `/fapi/v1/klines`**，无 funding 分支 |
| K 线覆盖（IS_Train） | 40 符号各 **10,920 bars、0 缺失**（合计 436,800） |

⇒ **必须新增下载通道。** 端点实测可达（`GET /fapi/v1/fundingRate`，200，
返回 `{symbol, fundingTime, fundingRate, markPrice, rateType}`），
与 P13 的摸查结论一致（`reports/phase2-p13-funding-rate-recon.md` §1–§2）。

#### 40 个 PIT universe 符号逐个确认（本轮实测，IS_Train 段）

抓取 62,830 条结算记录（`2024-01-01 00:00` → `2025-03-31 00:00` UTC 含端点）。
IS_Train 的 bar 区间是半开的 `[2024-01-01, 2025-03-31)`，落在区间内 **62,790 条**。

| 结算频率 | 结算小时（UTC） | 符号数 | 每符号条数 | 覆盖率 | 最大间隔 |
|---|---|---|---|---|---|
| 8h（3 次/天） | `00 / 08 / 16` | **34** | 1,366 | **100.0%** | 8.0h |
| 4h（6 次/天） | `00 / 04 / 08 / 12 / 16 / 20` | **6** | 2,731 | **100.0%** | 4.0h |

- **34 个 8h 符号**：1000LUNC、1000PEPE、1000SHIB、ADA、APT、ARB、ATOM、AVAX、BAKE、
  BCH、BLUR、BNB、BTC、DOGE、DOT、DYDX、ETC、ETH、FIL、FTM、GALA、ICP、INJ、LINK、
  LTC、NEAR、OP、SEI、SOL、STORJ、STX、SUI、WLD、XRP
- **6 个 4h 符号**：**1000BONK、BIGTIME、MEME、ORDI、TIA、TRB**
- **无缺口**：每个符号的首条 = `2024-01-01 00:00`、末条 = `2025-03-31 00:00`，
  条数恰好等于按其自身周期推算的期望值（1,366 / 2,731），最大间隔 = 自身周期。
- **零未来信息**：全部为**已结算**记录，`fundingTime` 即结算时刻。

> ⚠️ **P13 的预判在本轮被实测证实**：`phase2-p13-funding-rate-recon.md` §2.3 正文写
> 「实测：8 小时一期…间隔唯一值 `[8.0]`」，但紧接着警告「不可据此假设全体都是 8h」。
> **本轮实测：6/40 是 4h。** ⇒ 任何硬编码 `/8` 或「一天 3 次」的实现都会算错这 6 个符号。

#### 一个必须处理的脏数据（本轮踩到并已定位）

`fundingTime` **不总是整点毫秒**：62,830 条里有 **437 条带 `+1ms` 偏移**
（例：`2024-01-05 00:00:00.001`，占 16.0% 的时间戳行）。
直接 `reindex`/`intersection` 会**静默落空**（首次对齐只匹配到 2,293/2,731 个时刻，
未匹配的 438 行被填 0 ⇒ 净成本被低估 30%）。

**处置**：`fundingTime.floor("h")` 归一后，同 symbol 同小时**重复数 = 0**（无累加需求），
匹配数 2,730/2,731；剩下 1 条 **`2025-03-31 00:00`** 是 IS_Train 半开区间的右端点，
**按定义应排除** ⇒ 有效未匹配 = **0**。这条必须做成**断言**，不能靠人眼。

#### 费率分布（62,790 条，落在 IS_Train bar 上）

| 统计量 | 值 |
|---|---|
| mean | `8.595e-05` |
| median | `1.0000e-04` |
| std | `2.6424e-04` |
| min | `-0.030000` |
| max | `0.004500` |
| 正费率占比 | 83.37% |
| 零费率占比 | 1.17% |

---

### 5.2 现有成本模型：在哪、怎么算、应接在哪一层、会动谁

#### (1) 位置与算法

| 层 | 文件 | 内容 |
|---|---|---|
| 配置 | `configs/wf_config.yaml` | `costs: {fees: 0.001, slippage: 0.0005}` —— **唯一配置来源** |
| 数学 | `scripts/quantlab/strategies/cross_sectional.py` `signals_to_equity()` / `bar_returns()` | 见下 |
| 消费 | `scripts/run_cross_sectional_iteration{,_pit}.py`、`run_cross_sectional_final{,_pit}.py` | 日志写 `(无 funding)`、产出 JSON 写 `"funding": null` |
| 声明缺口 | `scripts/quantlab/evaluation/risk.py:73` | `"funding_cost": "项目成本模型缺 funding（既有审计已登记）；P2 不发明"` |

**算法原文**（`cross_sectional.py:333-341`）：

```python
w = tw.shift(1).fillna(0.0)                       # w_t = tw_{t-1}
rets = c.pct_change().fillna(0.0)
gross_pnl = (w * rets).sum(axis=1)
turnover = (w - w.shift(1).fillna(0.0)).abs().sum(axis=1)
cost = turnover * (float(fees) + float(slippage))
pnl = gross_pnl - cost
```

- **手续费/滑点口径**：`turnover = Σ_i |Δw_i|`，乘一次 `(fees + slippage)`。
  因为 `|Δw|` 同时计入买腿与卖腿，这等价于**双边各收 `fees+slippage`**；
  一次完整往返（建仓再平仓）成本 = `2 × (0.001 + 0.0005) = 0.003` × 名义。
- **时序**：`w_t` 是**在 (t-1, t] 期间持有**的仓位；其收益在 bar `t` 实现。

#### (2) 应接在哪一层

**必须接在 `signals_to_equity` / `bar_returns` 的「逐 bar P&L 拼装层」，不能接在信号层。**
理由三条：

1. funding 是**对名义价值**收的，需要**有符号权重**（多付空收），信号层没有仓位；
2. funding 是**时间点事件**，需要一条与 bar 索引对齐的独立时间序列，信号层不持有；
3. 它必须与 `gross_pnl[t]`、`cost[t]` **落在同一行**，否则 `(1+pnl).cumprod()` 的复利
   顺序会被打乱（P11-D1 的教训就是「同一份产出里两套口径混用」）。

#### (3) 会改动哪些**已登记**文件

| 文件 | 守卫登记 | 需要的改动 | 性质 |
|---|---|---|---|
| `scripts/download_data.py` | ✅ P13/P14 `changed` | 新增 `/fapi/v1/fundingRate` 分支（分页 `limit≤1000` + 限频退避 + `strip_proxy_env` 复用） | 数据接入 |
| `scripts/build_manifest.py` | ✅ P13/P14 `changed` | 清单加 `data_kind: klines\|funding` 维度，否则 funding 文件游离于清单外 | 数据接入 |
| `scripts/audit_data.py` | ✅ P13 `changed` | 新增 funding 审计规则（间隔一致性、`\|rate\|>1%` 告警、符号命名对齐 `exchangeInfo`） | 数据接入 |
| `scripts/quantlab/strategies/cross_sectional.py` | ✅ P15 `added` | `signals_to_equity(..., funding=None)` + 对齐 + 符号项；docstring 的「不含 funding」改写 | **口径变更（核心）** |
| `scripts/run_cross_sectional_iteration_pit.py` | ✅ P18 `added` | 传 funding、日志 `funding=on`、产物 `"funding": {...}` | 接线 |
| `scripts/run_cross_sectional_final_pit.py` | ✅ P18 `added` | 同上 | 接线 |
| `scripts/run_cross_sectional_iteration.py` / `_final.py` | ✅ P15 `added` | 同上，或显式标 `legacy` 不动 | 接线 |
| `scripts/quantlab/evaluation/risk.py` | ✅ P5 `added` | `funding_cost` 说明由「缺」改为「已实现 + 口径版本」 | 文档 |
| `configs/wf_config.yaml` | ❌ **未登记** | 新增 `costs.funding` 块 | **无守卫保护** |
| `configs/split_config.yaml`、`configs/universe-pit.yaml` | ✅ P18 | **不需要改** | — |
| `scripts/split_engine.py` | ❌ **未登记** | 段清单若含 funding 则需动 | 无守卫保护 |
| `data/config.yaml` | ❌ **未登记** | 新增 `funding:` 配置块 | 无守卫保护 |
| `scripts/quantlab/walk_forward.py` | ❌ **未登记** | 若 funding 要穿过 WF，需动 | **无守卫保护（走查核心！）** |
| **新文件**：funding 读取/对齐模块 | 新 | 建议 `scripts/quantlab/data/funding.py` | 首次纳入 `added` |

> **注意**：`configs/wf_config.yaml`（唯一成本配置来源）与 `scripts/quantlab/walk_forward.py`
> （走查核心）**都不在任何期次清单里** ⇒ 改它们不会有任何守卫报警。见 §8-2/§8-3。

---

### 5.3 结算时刻如何对齐 bar / 名义价值取哪一刻 / 符号约定

#### 事实约束（本轮实测，不是假设）

- 结算时刻 ∈ `{00,04,08,12,16,20}` UTC（**全部 40 个符号都是这 6 个小时的子集**）。
- **34 个 8h（`00/08/16`，3 次/天）+ 6 个 4h（全部 6 个小时，6 次/天）** ⇒ **混排**。
- bar 是 1h、UTC、左闭右开 `[t, t+1)`；`w_t = tw_{t-1}` 是在 `(t-1, t]` 持有的仓位。
- `fundingRate` 是**对标记价格**收的**比率**（不是金额）。

#### ✅ 推荐算法（A：事件式对齐 + 「进入时刻的仓位」）

```text
输入：funding 长表 (symbol, fundingTime_ms, fundingRate)；bar 索引 idx；有符号权重 w
1. t_s = fundingTime.floor("h")                      # 去掉 +1ms 偏移（437 条），不四舍五入
2. assert 同一 symbol 的 t_s 无重复                   # 若有 ⇒ 求和并留痕；禁止静默取一
3. assert t_s.hour ∈ {0,4,8,12,16,20}                # 结构断言：不满足 ⇒ 硬失败
4. assert 相邻 t_s 差分 ∈ {4h, 8h} 且等于该 symbol 的周期（从数据自身推断，不硬编码）
5. 半开区间过滤：t_s ∈ [seg.start, seg.end)          # 右端点排除（本轮那 1 条）
6. 透视成宽表 rate[t, symbol]，reindex 到 idx，**不 ffill、不 bfill**
7. funding_cost[t] = Σ_i w[i,t] * rate[i,t]          # w 有符号：多正、空负
8. pnl[t] = gross_pnl[t] - turnover_cost[t] - funding_cost[t]
9. 后置断言：matched_events == 期望事件数 且 未匹配 == 0
```

**为什么用 `w[t_s]`（而不是 `w[t_s+1]`）**：`w[t_s]` 是在 `(t_s-1, t_s]` 持有的仓位，
即**结算瞬间账上真实存在的仓位**；`tw[t_s]`（= `w[t_s+1]`）是结算**之后**才建立的仓位。
现实顺序是「先结算、后调仓」，所以用 `w[t_s]`。

**为什么事件式天然免疫 4h/8h 混排**：每条记录自带自己的费率，**全程不做 `/8` 的除法**，
不存在「把 8h 费率套到 4h 符号上」的风险。这也是推荐它的主要理由。

**逐符号周期必须从数据推断**（`fundingTime` 差分），**禁止硬编码**：
P13 §2.3 的警告与本轮实测（6/40 是 4h）都指向同一件事。

#### 备选 B：用「再平衡后的仓位」`w[t_s+1] = tw[t_s]`

- 差异**只在「再平衡恰落在结算小时」时出现**：本轮实测 **16 / 10,920 小时**，
  Δ净 P&L = `1.18e-05`（净额的 **0.34%**、总收益的 **0.0017%**）。
- 若采纳，必须**写死并在测试里钉住**，不能两种混用。
- 适用场景：若将来把结算建模为「调仓时一并结算」。

#### 备选 C：摊销式（把费率摊到它覆盖的每根 bar）

- 做法：`acc[t] += rate / n_bars_covered`，`n_bars_covered` = 从上一条 `fundingTime`
  到本条之间的 bar 数（4h ⇒ 4 根，8h ⇒ 8 根）。
- **优点**：不需要整点匹配，天生处理 4h/8h 与缺口；能得到逐 bar 的成本曲线。
- **缺点**：把**离散的当日现金流**抹成连续流，与实际扣款时刻不符；若中间有数据缺口，
  会把缺口期间的费率摊错；无法直接对账「某一天到底扣了多少」。
- 适用场景：只在对账口径要求「逐 bar 成本归因」时才用，**不作为权益口径**。

#### ⛔ 明确禁止的两条

1. **禁止 `reindex(..., method="ffill")`**：8h 费率会被前推到 8 根 bar 上，
   成本**放大 8 倍**（4h 符号放大 4 倍）。这是本项最可能犯的错。
2. **禁止「缺记录填 0」而不加区分**：必须分开
   - 「该 symbol 在该小时**本无结算**」⇒ 结构性 0，合理；
   - 「该有结算但**数据缺失**」⇒ **`INSUFFICIENT_DATA` 硬失败**，不得静默为 0
     （「沉默的默认值」纪律）。

#### 名义价值取哪一刻

- 本项目权重是**权益的分数** ⇒ 名义价值 = `|w[t_s]| × equity[t_s]`。
  在**收益空间**里这就是 `-w[t_s] · rate[t_s]`，**不需要任何价格**。
- 取 `equity[t_s]`（bar `t_s` 收盘时、即 `gross_pnl[t_s]` 同一行的权益），
  因为结算发生在 `t_s`，此前的 P&L 已计入。
- **交叉校验的损失**：正因为不需要价格，**无法用 API 返回的 `markPrice` 校验名义价值**。
  建议在数据接入时**仍落盘 `markPrice`**（不改计算），供将来独立对账——
  P13 §4-4 也建议「记录而不假设」。
- 若将来改为「币数量记账」，则须用 `markPrice[t_s]`（**不是 `close`**）——
  资金费率按标记价计，这是口径的一部分。

#### 符号约定

- **`rate > 0` ⇒ 多头付、空头收**（Binance USDT-M 永续）。
- 记 `w` **有符号**（多 `+`、空 `−`）⇒ `funding_cost[t] = Σ_i w[i,t] · rate[i,t]`，
  **正 = 付出、负 = 收入**，与 `turnover_cost` 同号方向（都是 `pnl` 的减项）。
- **必须用测试钉住的两个退化例**：
  - 全多头（`w>0`）+ 全正费率 ⇒ `funding_cost > 0`（付钱）；
  - 全空头（`w<0`）+ 全正费率 ⇒ `funding_cost < 0`（收钱）。

---

## 6. D2 — IS_Train 影响估算（**仅量级**）

### 6.1 回归验证（先证明探针复现了 P18）

| 项 | 探针 | P18 记录 |
|---|---|---|
| `total_return`（无 funding） | **0.7116643** | 0.7117 ✅ |
| 累计 `gross_pnl` | 0.6299523 | — |
| 累计 `fees+slippage` 成本 | **0.0345000** | — |
| 配置 | `momentum / w720 / q8 / r720 / equal_weight`，`fees=0.001`、`slippage=0.0005` | 同 ✅ |
| 毛暴露均值 / 多空各 | 0.933974 / 0.466987 / 0.466987 | — |
| 最大 \|净敞口\| | `2.78e-17` | — |

### 6.2 多空分别算再相加

| 项 | 值（15 个月累计，占初始资本） |
|---|---|
| **多头侧付费** `Σ w⁺·rate` | **+0.0707344** |
| **空头侧收费** `Σ |w⁻|·rate` | **+0.0741569** |
| **净成本 = 多头付 − 空头收** | **−0.0034224**（负 = **净收入**） |
| 毛资金流 = 多头付 + 空头收 | **+0.1448913** |
| 含 funding 的 `total_return` | **0.7175790** |
| Δ 总收益 | **+0.0059147**（相对 **+0.831%**） |

### 6.3 量级（只给量级，不给结论）

| 归一化 | 值 |
|---|---|
| 净 / 毛资金流 | **−2.36%**（两侧抵消掉 97.6%） |
| 净 / 毛暴露均值 | −0.3664% ⇒ **年化 −0.29%** |
| 毛资金流 / 毛暴露均值 | **年化 +12.41%** |
| 毛资金流 / (fees+slippage) | **4.20 ×** |
| 净 / (fees+slippage) | **−0.099 ×** |

**不稳定性的量级**：

| 项 | 值 |
|---|---|
| 分季度净 P&L | +0.004299 / +0.000190 / **−0.003252** / +0.001453 / +0.000733 |
| 正季度数 | **4 / 5** |
| 季度均值 ± std | +0.000684 ± 0.002711，**t = 0.56（n=5）** |
| 单次结算小时 σ | `4.055e-05` ⇒ 年化 σ ≈ **0.134%** |
| 单次最大付出 / 最大收入 | −0.000687 / +0.000380 |

⇒ **点估计在 +0.83%（收益），但统计上与 0 不可区分（t=0.56），单季最差 −0.33%。**

### 6.4 关键结构：净额是「两条腿相减的残差」

结算小时上的累计名义：多头 **1274.50**、空头 **1274.50**（完全对称）。
加权平均费率：多头 `5.5500e-05`、空头 `5.8185e-05`、非零全样本均值 `8.6966e-05`。

⇒ **净额 ≈ 0 是结构性的**（多空名义相等 ⇒ 常数费率下净额恒为 0）。
净额的**全部**来自「多空两侧持有标的的费率差」，而两侧差只有 `0.27e-05`。

压力测试（同一份数据，只改费率假设）：

| 假设 | 净成本 | 占原总收益 |
|---|---|---|
| 基线（实测） | −0.003422 | **−0.48%** |
| 两侧都拉到全样本均值 | **0.000000** | 0.00%（对称的必然结果） |
| **多头拉到均值**（长腿失去低费率优势） | **+0.036681** | **+5.15%** |
| **空头拉到均值** | **−0.040103** | **−5.64%** |
| 多头费率 ×2 | +0.067312 | **+9.46%** |
| 空头费率 ×2 | −0.077579 | **−10.90%** |

> **这张表是本轮最重要的一个结论**：同一份数据下，净额可以从 −0.40% 摆到 +0.67%
> （总收益的 −5.6% ~ +9.5%），**符号由「哪条腿持有高费率币」决定**。
> 因此 **「净额 +0.83% ≈ 0 ⇒ 资金费率可忽略」是错误推论**。
> 正确的说法是：**资金费率对总收益的量级是 ±10% 以内、符号不可预测**，
> 而在压力情形下（多头侧费率回归均值）**是 5% 量级的成本**。

---

## 7. D3 — 需用户决定的事项

### a) 加资金费率后，IS_Train 选参是否重做？

**推荐：不重做（至少不同轮）。**

理由：
1. **影响量级 < 选择噪声**：净额 +0.83%、毛额 12.4%，而 40 格之间的收益差异量级远大于此；
   D2 的 t=0.56 说明连「净额非零」都证不出来。
2. **重做会把 `dsr_n` 从 542 推到 582**（重跑 40 格 ⇒ 每格 1 条 T-01 ⇒ **基数 +40，不是 +1**），
   并把「同一配置可比」这个前提打碎 —— 代价远大于收益。
3. **但它有一个前提必须写进裁定**：见 b) 的漏洞 3。

**若用户仍要重做**，则必须同轮：登记 40 条 T-01、`dsr_n` 542 → 582、
重跑 `lookahead-analysis` / `recursive-analysis` 并贴原始输出。

**可选折中（推荐的具体形态）**：**只对 P18 选中的那 1 个配置**做含 funding 的 IS_Train
**复算**（1 格，不是网格）—— 这**不是参数搜索**，不增加搜索基数，
但必须作为「口径复算」独立登记（不是静默覆盖）。

### b) 对 P18 TRUE_OOS 做含资金费率重算，算不算重新使用 OOS？

**用户的初步看法**：属成本口径修正、不登记新 trial、`dsr_n` 保持 542、
不新增 OOS 评估、以修正注记保留前后两套数值（参照 P11-D1）。

**我的判断：机制可以照搬，性质标签必须换。有 5 处漏洞。**

#### 漏洞 1（最根本）：P11-D1 不是同类先例，类比不成立

| | P11-D1 | 本轮 |
|---|---|---|
| 旧值 | **是错的**（`returns` 取自标的 close，描述的是买入持有而非策略） | **在旧口径下是对的** |
| 修复性质 | 修一个**接线 bug** | **换一个成本模型** |
| 旧值是否仍「成立」 | 不成立（是 bug 产物） | **成立且完整**（少一项 ≠ 算错） |
| 正确标签 | `POST_PROCESSING_CORRECTION` | **`COST_MODEL_CHANGE`** |

把「新增一阶成本项」写成「修正」，会让后来者以为「加 funding 只是修了个 bug、
P18 的结论本来就是这个」——**从而抹掉「结论在含 funding 口径下尚未验证」这一事实**。
P11-D1 的注解文件自己写得很清楚：`"protocol_change": "NONE（修 bug 不改规则；无新裁定）"`。
**本轮有裁定**（成本模型变了一阶项），所以 `protocol_change` 不能是 `NONE`。

#### 漏洞 2：「不新增 OOS 评估」与「在 OOS 上算出新数值」自相矛盾

只要在 TRUE_OOS 段上跑一次含 funding 的评估，**OOS 数据上就多了一套数值**。
「不登记」不会让它不发生，只会让**记录看不见它**。而规则保护的不是「跑没跑」，
保护的是**选择性报告的自由度**：一旦 OOS 上有两套数字，就存在「挑好看的那套写进报告」
的空间；**不登记恰恰放大这个空间**（因为审计看不见这次重算）。

⇒ 正确做法不是「不登记」，而是**登记为独立类别**：
- `registers_new_trial: false`（✅ 同意 —— 确实没评估新参数候选，P11-D1 的
  `why_not_a_new_trial` 论证在这里同样成立）；
- `increases_dsr_n: false`（✅ 同意，**但见漏洞 3**）；
- **新增** `produces_second_value_set_on_oos: true` + `authorized_by: <用户指令位置>`
  + `supersedes: <哪套是当前口径>`。

#### 漏洞 3：「`dsr_n` 保持 542」是**结论**，但它依赖一个**前提**

`dsr_n` 是**多重检验的搜索基数**。542 不变 **当且仅当** 本轮及后续**不重做 IS_Train 选参**。
若 a) 最终决定重做选参，基数必须 +40。「542 不变」不能写成无条件结论 ——
**必须写成「前提：不重做 IS_Train 选参」**，并把这个前提放进裁定文本，否则 a) 与 b)
两条决定会互相打脸（b 说 542 不变，a 说重做网格）。

#### 漏洞 4：TRUE_OOS 窗口已用尽 ⇒ 这次重算**不是再验证**

`cross_sectional` 族的 TRUE_OOS 窗口 `[2025-07-01, 2026-09-01)` 已用尽（已登记）。
既然用尽，**再算一次不消耗新窗口**（这点用户是对的），但它同时意味着
**无法用新窗口验证「加 funding 后结论是否还成立」**。

⇒ 注记文件必须明写：**「本重算不构成对该策略的再验证，只是同一窗口下的成本口径换算；
在该窗口上，含 funding 的结论未被独立验证过。」**

#### 漏洞 5：「保留前后两套数值」会制造引用歧义，且「结论不受影响」是预设结论

- 下游已有登记产物引用 P18 的数值：`reports/phase2-cross-sectional-pit-true-oos/final_summary.json`、
  `true_oos_evaluation.json`、`reports/phase2-cross-sectional-pit-is-train/is_train_iteration_summary.json`。
  若只在注记里并列两套、不标「哪套是当前口径」，**后续任何引用都可能取到旧值**。
  ⇒ 必须在注记里显式列「受影响的下游文件清单 + 哪套是当前口径」，作为**待办**（本轮不改
  那些文件，因为改了就要重跑守卫链）。
- **最重要的一条**：若事先声明「这只是口径修正、不影响结论」，就**预先锁定了结论**。
  D2 已证明符号不可预测（压力下 −5.6% ~ +9.5%）。若 OOS 恰好不利，可能出现
  「P18 通过 → 含 funding 后不通过」。**裁定只能声明「会重算并如实报告」，
  不得声明「结论不变」。**

**⇒ 我的建议（b 项的推荐方案）**：
允许重算 + 照搬 P11-D1 的**登记机制**（独立注解文件、旧值保留、四台账不动、
不注册 trial、`dsr_n` 不变），但把 `annotation_type` 定为
**`COST_MODEL_CHANGE` 而不是 `POST_PROCESSING_CORRECTION`**，并补 4 个字段：
`produces_second_value_set_on_oos`、`current_basis`（哪套是当前口径）、
`affected_downstream`（下游引用清单）、`conclusion_not_presupposed: true`。

### c) MA/MR 与 P15 是否重算？

**推荐：本轮都不重算；但必须同时裁定「口径统一策略」，否则族间不可比。**

- **`cross_sectional` 族（P15 → P18）**：P15 与 P18 共用同一 `signals_to_equity` ⇒
  加 funding 后，P15 的数值同样「口径不完整」。但 P15 的 OOS 窗口对**同族**已用尽 ⇒
  **不能再重算 P15 的 OOS**。⇒ 建议：P15 数值**冻结为历史口径**，在原产物旁加指针
  （不改字节），并在 `REGISTERS.md` 记一句「P15 为 pre-funding 口径」。
- **MA/MR 族**：若它们的成本模型同样只是 `fees+slippage`，则**也口径不完整**。
  ⇒ **只给 `cross_sectional` 加 funding、其余族不动的做法，会让族间收益不可比。**
  两条自洽路线，必须选一：
  1. **全族统一**（改所有族的 `signals_to_equity` 等价层）⇒ 一次性把口径拉齐，
     但触及更多已登记文件与更多历史数值；
  2. **分族标注**（每份产物标 `cost_basis: funding|fees+slippage`）⇒ 改动小，
     但**永久失去跨族直接比较的能力**。
  **推荐路线 2**（本轮范围最小、且不伪装可比性），并在裁定里明写「跨族比较需先对齐口径」。

### d) 是否改冻结协议条款？是否升协议版本？

**推荐：本轮不改、不升；实装轮升 `minor`。**

- 本轮只出设计、未实装 ⇒ **改条款会产生「规则已变但代码未跟」的不一致窗口**，不升。
- 实装轮：新增「成本模型含 `funding` 一项」+ 对齐约定 + 缺失数据判据 = **additive**
  ⇒ 按 §16.2 是 **`minor`**（新增条款，不改既有 `fees/slippage` 语义）。
- **不是 `major`**：没有改动任何既有语义（`fees/slippage` 的算法逐字不变）。
- **不是 `patch`**：不是改错字/措辞。
- **冻结校验（`frozen_preflight`）**：实装轮需在冻结参数里加
  「funding 数据版本 / DATA_VERSION」，否则「冻结」只冻结了 `fees/slippage`
  而没冻结 funding 数据来源 ⇒ 同一冻结参数可能对应两份不同收益。
  **这是本轮唯一的「协议结构性影响」，须在实装轮一并处理。**

---

## 8. 本轮发现但**没有动**的问题（按指令，单独列出，不顺手修）

| # | 问题 | 证据 | 严重度 |
|---|---|---|---|
| 1 | `phase2-p18-changed-files.json` 里 `configs/universe-pit.yaml` **同时**在 `changed` 与 `added` 两个块中。`changed` 条目的 `sha256_before == sha256_after == ea6e4eb4…`、`change: "无"` —— **正是 P14-D2 警告过的指纹**（上期端点误取到更晚的期），且与 `added`（首次纳入）语义**互斥**（一个文件不可能既「首次纳入」又「有上期端点」）。`--check` **不报错**（两处 sha256 相同）⇒ 该矛盾是**静默**的 | 见 §附录 A-4 | **高** |
| 2 | `configs/wf_config.yaml`（**唯一成本配置来源**，含 `fees/slippage`）**不在任何期次清单**中 ⇒ 不受哈希守卫监控，改它**零报警** | §5.2(3) 表 | **高** |
| 3 | `scripts/quantlab/walk_forward.py`（走查核心）**未登记**；`scripts/split_engine.py`、`data/config.yaml` 同样**未登记** | §5.2(3) 表 | **高** |
| 4 | `--check` **只查「已登记条目」**，对「磁盘上存在但完全未登记的文件」**不报警** ⇒ 新文件可以永久游离（C2 的两个文件就是靠人工点名才发现的） | §2.2 输出 | 中 |
| 5 | `--check` 曾报 **1 条陈旧**：`tests/unit/test_step2_closure_scripts.py`（`32ce8089… → bf31348b…`）—— C1 改测试所致，**已用 `--apply` 刷新**，现为「一致 0 条」 | §3.3/§3.4 | ✅ 已处置 |
| 6 | `reports/phase2-p13-funding-rate-recon.md` §2.3 正文「实测：8 小时一期…间隔唯一值 `[8.0]`」虽是抽样结论、且有警告，但**容易被截取前半句引用**；本轮实测 **6/40 是 4h**，建议补一句实测反例（**未改，等指令**） | §5.1 | 中 |
| 7 | `scripts/quantlab/evaluation/risk.py:73` 的 `funding_cost` 说明仍写「项目成本模型缺 funding（既有审计已登记）」⇒ 加 funding 后该句陈旧 | §5.2(1) | 低（实装轮处理） |
| 8 | `scripts/download_data.py` 只有 `/fapi/v1/klines`，**没有 funding 端点** ⇒ 本轮 D2 的数据只能实时抓、进不了 RAW，导致结果不可复现 | §5.1 | 中（实装轮第一件事） |
| 9 | **刷新通道不携带 `reason`**：`--apply`（刷新已列条目）会把 `sha256` 改成磁盘值，**无需任何理由**、也不留痕。⇒ 本轮第 3 个文件（测试）正是走这条路，**「谁、为什么改了这个已登记文件」在清单里完全查不到**，只能靠报告/日志代偿。这与 `--add` 强制 `reason` 的设计不对称：**新条目比旧条目受更严的审查**。建议实装轮给 `--apply` 加可选 `--reason`（写入 `refresh_log`），**本轮未动** | §2.2/§3.3 | **高**（审计缺口） |
| 10 | `--all --check` 报历史期合计 **77 条陈旧**（例：P9 的 `oos.py` / `is_validate.py` / 两个 `added` 条目）。历史快照本应「陈旧」，但**77 这个数字此前没有登记过基线**，无法判断是「正常的期次快照」还是「有历史条目被误刷」 | 附录 A-7 | 低（信息缺失） |
| 11 | 根目录 `_*.xml` **实际是 26 个，不是 24 个**（用户口径为 24）。全部 `mtime ≤ 2026-09-26 13:00`，**本轮未动未删**（且被 gitignore，`git ls-files` 计数 0）。口径差异需确认 | 附录 A-8 | 低（口径） |

---

## 附录 A：原始输出

### A-1 C1 测试（`tests/unit/test_step2_closure_scripts.py`）

```
$ PYTHONPATH=scripts python -m pytest tests/unit/test_step2_closure_scripts.py -q \
    --junitxml=D:/Project/quant/.tmp_p19_step2.xml
{'tests': '36', 'failures': '0', 'errors': '0', 'skipped': '0', 'time': '1.517'}
```

### A-2 守卫回归（`tests/regression/test_wfo_regression.py` + `tests/acceptance/test_acceptance_criteria.py`）

```
$ PYTHONPATH=scripts python -m pytest tests/regression/test_wfo_regression.py \
    tests/acceptance/test_acceptance_criteria.py -q --junitxml=D:/Project/quant/.tmp_p19_guard.xml
{'tests': '166', 'failures': '0', 'errors': '0', 'skipped': '3', 'time': '42.760'}
```

> 与 P5 收口时的基线（166 / 3 skipped）**逐项一致**，无新增跳过、无改名/消失
> （`(classname, name)` 集合未变）。

### A-3 `--check` 基线（C2 写盘前）

```
[refresh] reports/phase2-p18-changed-files.json: 陈旧 1 条
    [added] tests/unit/test_step2_closure_scripts.py
        sha256: 32ce8089cc20ac1c… -> bf31348b982c2704…   
[refresh] 合计陈旧条目: 1（期=p18，最新=p18）
RC=0
```

### A-4 P18 清单的 `universe-pit` 双登记（原文）

```json
// changed 块
"configs/universe-pit.yaml": {
  "sha256_before": "ea6e4eb4906e2b279392f99ddfc405d79f9fad59f78ae4a5ff7d945cbacf6fe4",
  "sha256_after":  "ea6e4eb4906e2b279392f99ddfc405d79f9fad59f78ae4a5ff7d945cbacf6fe4",
  "reason": "P18 的执行对象（PIT universe）。第四轮措辞（方向未知 + 7.5% SETTLING）已在 P18 开工前落定，本轮未再改",
  "change": "无"
}
// added 块（同一期、同一文件）
"configs/universe-pit.yaml": {
  "sha256": "ea6e4eb4906e2b279392f99ddfc405d79f9fad59f78ae4a5ff7d945cbacf6fe4",
  "covered_by_hash_guard": false,
  "baseline_note": "首次纳入守卫：P18；PIT universe（40 标的，向前 30d 回看）"
}
```

### A-5 D2 探针原始输出

**(a) 对齐修正前后**

```
原始索引 tz: UTC  行数: 2731
带亚秒偏移的索引数: 437 示例: [Timestamp('2024-01-05 00:00:00.001000+0000', tz='UTC'),
                              Timestamp('2024-01-07 08:00:00.001000+0000', tz='UTC'), ...]
floor 后重复（同 symbol 同一小时多次结算）: 0
修正后 fr2 shape: (2731, 40)  NaN: 46410
w index 范围: 2024-01-01 00:00:00+00:00 → 2025-03-30 23:00:00+00:00  n= 10920
修正后 matched 结算时刻数: 2730 （fr2 共 2731 ）
仍未匹配: 1 [Timestamp('2025-03-31 00:00:00+0000', tz='UTC')]   ← IS_Train 右端点，按半开区间排除
```
（修正前只匹配 2,293/2,731，未匹配 438 个时刻 ⇒ 净成本被低估约 30%）

**(b) 回归验证 + 含 funding 量级**

```
fees=0.001000 slippage=0.000500

[回归验证] 无 funding: total_return = 0.7116643  (P18 记录 0.7117…)
[回归验证] 累计 cost = 0.0345000
[回归验证] 累计 gross = 0.6299523

[含 funding] total_return = 0.7175790
Δ总收益 = +0.0059147   (相对 0.831%)
累计资金净 P&L = +0.0034224

多头侧付费 +0.0707344  空头侧收费 +0.0741569  相加(净成本) -0.0034224
毛资金流 +0.1448913  = fees+slip 的 4.20 倍
毛暴露均值 0.933974 → 净口径年化 -0.293% ; 毛口径年化 12.411%

--- 敏感性 ---
若多空费率差翻倍(反向): 净 = +0.0034224 → Δ收益 -0.831%
若两侧都按毛口径付费(最坏): 净成本 +0.1448913 (占原总收益 20.4%)
参考: 累计 gross_pnl = 0.6300, cost = 0.0345
```

**(c) 对齐变体 A/B**

```
A 前一时点仓位 w[s]                多头付=+0.070734  空头收=+0.074157  净P&L=+0.003422
B 再平衡后仓位 tw[s]               多头付=+0.070837  空头收=+0.074248  净P&L=+0.003411
A/B 仓位差异发生的小时数: 16 / 10920
A/B 最大净 P&L 差: 1.1770000000008163e-05
```

**(d) 稳定性与压力**

```
分季度稳定性（净 P&L 贡献）
  2024-03-31 : +0.004299
  2024-06-30 : +0.000190
  2024-09-30 : -0.003252
  2024-12-31 : +0.001453
  2025-03-31 : +0.000733
  合计: 0.003422      正季度数: 4 / 5

加权费率: long=5.549976e-05 short=5.818507e-05 非零全样本均值=8.696568e-05
结算小时上累计名义: long=1274.50 short=1274.50
  基线(实测)         净成本=-0.003422  占原总收益 -0.48%
  多头拉到均值         净成本=+0.036681  占原总收益 +5.15%
  两侧都到均值         净成本=+0.000000  占原总收益 +0.00%
  空头拉到均值         净成本=-0.040103  占原总收益 -5.64%
  多头×2           净成本=+0.067312  占原总收益 +9.46%
  空头×2           净成本=-0.077579  占原总收益 -10.90%
  多空互换           净成本=+0.003422  占原总收益 +0.48%

净资金 P&L 的波动（每次结算小时，n=2730）
mean=1.254e-06  std=4.055e-05  年化σ≈0.1342%
单次最大付出=-0.000687  单次最大收入=0.000380
季度净: mean=0.000684 std=0.002711  t=0.56 (n=5)
```

**(e) 40 符号结算周期（实测）**

```
小时 (0, 4, 8, 12, 16, 20) → 6 个: 1000BONK, BIGTIME, MEME, ORDI, TIA, TRB
小时 (0, 8, 16)            → 34 个: 1000LUNC, 1000PEPE, 1000SHIB, ADA, APT, ARB, ATOM, AVAX,
                                    BAKE, BCH, BLUR, BNB, BTC, DOGE, DOT, DYDX, ETC, ETH, FIL,
                                    FTM, GALA, ICP, INJ, LINK, LTC, NEAR, OP, SEI, SOL, STORJ,
                                    STX, SUI, WLD, XRP
每符号条数: 8h ⇒ 1,366 / 4h ⇒ 2,731；覆盖率均 100.0%；最大间隔 = 自身周期
```

### A-6 清单写盘后的字节级 diff（`reports/phase2-p18-changed-files.json`）

```
$ git diff --stat reports/phase2-p18-changed-files.json
  reports/phase2-p18-changed-files.json | 14 +++++++++++++-
  1 file changed, 13 insertions(+), 1 deletion(-)

$ python -c "raw=open(...,'rb').read(); print(raw.count(b'\n'), raw.count(b'\r\n'))"
LF 总数: 297   CRLF 总数: 297   裸 LF: 0        ← 行尾沿用原文件（未整体改写）
```

```diff
@@ -175,7 +175,7 @@
     "tests/unit/test_step2_closure_scripts.py": {
-      "sha256": "32ce8089cc20ac1c14681e6cc4b63976dd0b551fe1afb85216404244ee091cad",
+      "sha256": "bf31348b982c27048e9be199a6ba7678d38eed3637f4f8393f278fe1473a67e1",
       "change": "ADDED",
@@ -203,6 +203,18 @@
+    ".workbuddy/skills/governance-guard-driven-implementation/SKILL.md": {
+      "sha256": "1d0caa10f65c4baea3e824907f9a12d798c6b4c4db0795f8bc766e263555d996",
+      "covered_by_hash_guard": false,
+      "change": "ADDED",
+      "reason": "P19 首次纳入守卫（§17：added + covered_by_hash_guard:false，下一轮才正式纳入哈希守卫）。治理技能文档：护栏驱动的实现流程（三分类 / 红线=修改护栏须指令文件中人类明文授权、Agent 不得自行判定 / 登记通道 --add）；2026-10-07 自用户级技能目录移入本仓库路径。"
+    },
+    "scripts/quantlab/refresh_manifest_hashes.py": {
+      "sha256": "3fb86bde5f9ef17d0ba5e8216f15509551d5ff5c9d9bf6e87f766dd72f5b83ea",
+      "covered_by_hash_guard": false,
+      "change": "ADDED",
+      "reason": "P19 首次纳入守卫（§17：added + covered_by_hash_guard:false）。期次清单哈希治理工具：刷新已列条目（--apply，沿用原行尾）+ 显式新增条目（--add，changed/added 双路线：有上期端点=changed、无=added；before 程序化解析；reason 必填）。此前仅见于 §21ter reviewed_exclusions（无哈希），不受哈希守卫监控。"
     }
```

### A-7 `--all --check`（全期体检，只报告）

```
[refresh] reports/phase2-p9-changed-files.json: 陈旧 5 条（历史期 —— 陈旧属**预期**，守卫只认最新期）
    [changed] scripts/quantlab/evaluation/oos.py        8ab1d41c… -> 87cd1595…
    [changed] scripts/quantlab/evaluation/is_validate.py 55e4397c… -> 277088ef…
    [changed] tests/unit/test_phase2_canonical_protocol.py 26caa4fb… -> e9e08843…
    [added]   scripts/quantlab/strategies/__init__.py    3be8e98c… -> 9fda6954…
    [added]   scripts/run_ma_crossover_first_pass.py      b4c0ebcd… -> f53788e9…
[refresh] 合计陈旧条目: 77（期=ALL，最新=p18）
RC=0
```

### A-8 根目录 `_*.xml` 现状（未动未删）

```
$ ls _*.xml | wc -l
26                      ← 用户口径为 24，实际 26
$ git ls-files "_*.xml" | wc -l
0                       ← 全部被 gitignore（本地产物）
$ ls -lt _*.xml | head -3
-rw-r--r-- 1 Siri 197121 147017 Sep 26 13:00 _full.xml
-rw-r--r-- 1 Siri 197121  11554 Sep 26 12:51 _r2.xml
-rw-r--r-- 1 Siri 197121  25677 Sep 26 12:47 _u1.xml
```
全部 `mtime ≤ 2026-09-26 13:00` ⇒ **本轮（2026-10-18）未创建、未修改、未删除任何一个**。

### A-9 全量测试（`run_tests.py --full`，XML 为准）

**最后一次运行在 C2 写盘之后**（这是收尾判据；写盘前也跑过，结论相同）：

```
$ PYTHONPATH=scripts python scripts/quantlab/run_tests.py --full \
    --junitxml=D:/Project/quant/.tmp_p19_full2.xml
{'tests': '1178', 'failures': '0', 'errors': '0', 'skipped': '3', 'time': '133.562'}
第 2 行摘要: 1175 passed, 3 skipped in 156.26s (0:02:36)
skipped: ['test_untouched_files_match_frozen_baseline[scripts/quantlab/strategies/mean_reversion.py]',
          'test_untouched_files_match_frozen_baseline[tests/unit/test_mean_reversion_strategy.py]',
          'test_phase2_p11_registers_only_t01_not_t11']
```

> `1178 = 1175 passed + 3 skipped`，`failures=0 / errors=0`。
> 写盘前后两次运行**逐项相同**（`1178/0/0/3`），3 个 skip 与 P5 收口基线**同名同因**
> （2 个 `untouched_files` 冻结基线 + 1 个 `p11_registers_only_t01_not_t11`），
> **无新增 skip、无改名、无消失**。
> 写盘后重跑 `--check` 仍为「一致 / 陈旧 0 条」（测试未污染清单）。

### A-10 台账 / 研究配置 sha256（本轮**前后逐字节相同**）

| 文件 | before | after | 变化 |
|---|---|---|---|
| `experiments/trial_ledger.tsv` | `f4abfb12fbbc75bd` | `f4abfb12fbbc75bd` | **无** |
| `experiments/is_validate_ledger.json` | `370f69f45452d615` | `370f69f45452d615` | **无** |
| `experiments/param_freeze_ledger.json` | `d04be3df231cfb00` | `d04be3df231cfb00` | **无** |
| `experiments/oos_evaluation_ledger.json` | `80636a421fecb90b` | `80636a421fecb90b` | **无** |
| `configs/wf_config.yaml` | `1a7c6f166dacf905` | `1a7c6f166dacf905` | **无** |
| `configs/split_config.yaml` | `b7bcd410183258f3` | `b7bcd410183258f3` | **无** |
| `configs/universe-pit.yaml` | `ea6e4eb4906e2b27` | `ea6e4eb4906e2b27` | **无** |
| `configs/universe.yaml` | `c0f77436fde53f92` | `c0f77436fde53f92` | **无** |
| `configs/search_space.yaml` | `1bc55a8de63c5cc6` | `1bc55a8de63c5cc6` | **无** |
| `reports/phase2-cross-sectional-pit-is-train/is_train_iteration_summary.json` | `35b4f6cf67893a2d` | `35b4f6cf67893a2d` | **无** |
| `reports/phase2-cross-sectional-pit-true-oos/final_summary.json` | `302d31a98edcd75b` | `302d31a98edcd75b` | **无** |
| `reports/phase2-cross-sectional-pit-true-oos/true_oos_evaluation.json` | `172bb7aec8af6e41` | `172bb7aec8af6e41` | **无** |

> `dsr_n` 保持 **542**（`trial_ledger.tsv` 未追加任何行）。

---

## 9. 停机

**本轮到此停机，未进入实现。** 下一轮开工前需用户裁定 §7 的 a/b/c/d 四项；
其中 **b 项**建议按「`COST_MODEL_CHANGE` 而非 `POST_PROCESSING_CORRECTION` +
4 个补充字段」的形式出注解文件，而不是照抄 P11-D1 的性质标签。
