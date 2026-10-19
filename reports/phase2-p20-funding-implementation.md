# Phase 2 · P20 — 收尾补洞 + 资金费率实现 + IS_Train dry-run

> **状态：A（收尾补洞 + 撤销自造卡点）/ B（资金费率实现）/ C（含 funding 的 IS_Train
> dry-run）全部完成并通过验证。**
>
> 上一版报告的 3 个护栏失败（§6.6）已按 **B′ 方案**撤销：`configs/wf_config.yaml`
> 回退到冻结值 `1a7c6f16…`，P18 清单里**不再有它的条目**，**未修改任何守卫测试、
> 未降级任何冻结值**。收尾轮记录见 §11。

---

## 0. 局限声明（置顶）

1. **C 项全程只读 IS_Train。** 未读取、未估算、未重算 `TRUE_OOS` 任何字节；
   `utils.slice_range` 的相位门在取数时强制。`dsr_n` 保持 **542**，
   本轮**未调用 `record_trial`**、未写任何台账 / 评估产物。
2. **C 的选参「一致」只对 IS_Train 成立**，不构成对 P18 结论的再验证：
   TRUE_OOS 窗口对本族**已用尽**，含 funding 的 OOS 结论**仍未被独立验证**。
3. **资金费率 RAW 是本轮新拉的**（`data/raw/binance/futures/funding/`，40 个 CSV，
   75,452 条）。下载区间 `[2024-01-01, 2025-07-01)` —— **刻意不含 TRUE_OOS 段**；
   要覆盖 OOS 需用户另行裁定（那是「把 OOS 数据拉进工作区」，不是本轮授权范围）。
4. **FTM 序列在 2025-06-19 08:00 终止**（合约下架/改名，非数据缺口）。它对
   IS_Train `[2024-01-01, 2025-03-31)` 完整；对 IS_Validate 末段不完整。
   **这会影响将来任何跨到 2025-06 之后的评估**，本轮 IS_Train 不受影响。
5. **C 的 Top-10 对比是「本轮 ON 重算」对「P18 记录的 OFF 网格」**：
   OFF 一侧直接取 `is_train_iteration_summary.json`（P18 权威记录，未重跑），
   ON 一侧是本轮 270 格重算。两侧成本口径不同，**差值里同时含 funding 与浮点重现误差**。
6. **B3 的「零变化」只证到 `total_return` 的第 7 位有效数字**：P18 记录值本身是
   4 位小数（`0.7117`），所以严格判据是「与 `0.7116643` 相差 < 5e-7」，
   实测 Δ = `+1.163e-08`；`bar_returns` 的 sha256 已记录，可供逐位复核。
7. **净额符号不稳定**（P19 §6.4 已证）：本轮 Δsr 在 Top-10 上从 **−0.000105 到
   +0.000855**，并非一律变好。**不得把「选出参数没变」读成「funding 无所谓」。**

---

## 1. 执行摘要

| 项 | 结果 |
|---|---|
| A1 提交 P19 产出 | ✅ `4d1a425`（新提交，未改写历史） |
| A2 C3 追认理由 | ⚠️ **用户模板占位符未填写** ⇒ 原样写入 + 标注（§3） |
| A3 四文件首次纳入 | ⚠️ **只有 `data/config.yaml` 是真首次纳入**；另 3 个早已受守卫（§4） |
| A4 universe-pit 双登记 | ✅ 只读诊断完成；**无脚本化通道** ⇒ 只报告不手改（§5） |
| B1 下载通道 | ✅ 40 标的 / 75,452 条 / 34×8h + 6×4h 识别 ✓ |
| B2 成本函数 | ✅ 事件式 + `w[t_s]` + 有符号；无 ffill、无 /8 |
| B3 配置开关 + 回归 | ✅ 开关显式、缺 key 报错；关闭时 `0.7116643`（Δ=1.2e-08） |
| B4 测试 | ✅ `tests/unit/test_p20_funding.py` 14 项全绿 |
| **B5 护栏** | ✅ **3 个失败已由「回退 wf_config.yaml + 撤销其清单条目」消除，零守卫改动（§6.6 / §11）** |
| C1 270 格含 funding 重算 | ✅ 102.6s，无登记、无台账写入 |
| C2 选参一致性 | ✅ **一致**（`momentum-w720-q8-r720-equal_weight`，新口径排名 1/270） |
| C3 分支 | ✅ 走「一致 ⇒ 汇报后结束」，**未继续 Freeze / TRUE_OOS** |
| C4 trial_id 构成 | ✅ **不含成本口径** ⇒ 重登记会产生 270 个重复 id（§7.4） |
| 全量测试 | ✅ `1192 tests / 0 failures / 0 errors / 3 skipped`（§9） |

---

## 2. A1 — 提交 P19 产出

```
$ git log --oneline -2
4d1a425 P19：--add 补齐 added 路线 + 两文件首次纳入守卫 + 资金费率只读设计报告
d3d6497 P5 收口补充：追加指令结束行（含 EOL 修复后重跑结论）
```

提交内容（`git diff --stat HEAD~1`）：`REGISTERS.md` +49、`phase2-p18-changed-files.json` +14/-1、
`refresh_manifest_hashes.py` +123/-55、`test_step2_closure_scripts.py` +81/-2，
新增 `reports/phase2-p19-funding-design.md`、`.workbuddy/memory/2026-10-18.md`。

---

## 3. A2 — C3 追认理由（**用户占位符未填写，原样写入**）

⚠️ **指令里 A2 的正文是模板占位符，用户没有把它替换成实际理由**：

```
【此处由我填写:为什么移除 monte_carlo,依据什么】
```

按「用户原话，原样写入，不得改写」的字面要求，我把它**原封不动**写进了
`.workbuddy/memory/REGISTERS.md` 的 C3 段，并紧跟一条标注：

> ⚠️ 该行是用户指令里未填写的占位符原文 —— 用户模板要求「由我填写」但未填。
> 按「原样写入、不得改写」的字面要求照抄于此，**Agent 不代拟理由**。
> ⇒ 本追认目前**只有「有授权」这一事实，没有「为什么」**；待用户补填后追加一行。

**为什么不代拟**：替用户把「为什么」补完，等于 Agent 自己生产授权理由 ——
正是技能红线里的「自证式 RATIFIED」。**等你补一句，我只追加、不改这条。**

同时已按 A2 补记 C2 第 3 条（经 `--apply` 刷新、未带 reason）：

| 项 | 内容 |
|---|---|
| 刷新对象 | `tests/unit/test_step2_closure_scripts.py`（P18 `added` 中的已列条目） |
| 哈希前后 | `32ce8089cc20ac1c…` → `bf31348b982c2704…` |
| 为什么没走 `--add` | 只在目标期 P18 的 `added` 中 ⇒ `prev_endpoint` 排除目标期 ⇒ 无上期端点；但它已在 `added` ⇒ 幂等保护拒绝 |
| 当时无 reason 通道 | `--apply` 不接受 `reason`（`--reason` 只允许配 `--add`，否则 RC=1）⇒ **清单里只留新哈希，不留「为什么改」** |

---

## 4. A3 — 首次纳入登记（**4 个文件里只有 1 个是真首次**）

### 4.1 实测：3 个文件早已受守卫

`--add` 的路线由「有无上期端点」自动判定，dry-run 直接暴露了真相：

```
$ refresh --phase P18 --add configs/wf_config.yaml --reason "..."
[refresh] 将新增 [changed] configs/wf_config.yaml
        sha256_before: 1a7c6f166dacf905…  (上期端点)

$ refresh --phase P18 --add scripts/walk_forward.py --reason "..."
[refresh] --add 失败：待登记文件不存在：scripts/quantlab/walk_forward.py
```

`prev_endpoint` 的完整来源链（含 Phase 1.5 / P4 快照 / Phase 1 基线）：

| 文件 | 上期端点来源 | 结论 |
|---|---|---|
| `configs/wf_config.yaml` | `PHASE1_BASELINE` = `1a7c6f16…` | 早已受守卫 |
| `scripts/split_engine.py` | `P4_PRECHECK` = `b9687536…` | 早已受守卫 |
| `scripts/walk_forward.py` | `PHASE_2_P14:changed` = `78d2b54d…` | 早已受守卫（**注意路径是 `scripts/`，不是 `scripts/quantlab/`**） |
| `data/config.yaml` | `MISS`（无任何端点） | **真·首次纳入** |

并且这三个文件**都在** `test_untouched_files_match_frozen_baseline` 的参数化列表里
（`tests/regression/test_wfo_regression.py` 行 1458 / 1467 / 1473）。

> **更正 P19 报告的一处错误**：P19 §5.2 把 `configs/wf_config.yaml`、`walk_forward.py`、
> `split_engine.py`、`data/config.yaml` 全标为「未登记」。那是因为我只扫了
> `phase2-p*-changed-files.json`，**漏了 Phase 1.5 链尾 / P4 快照 / Phase 1 基线**，
> 也把 `walk_forward.py` 的路径写成了 `scripts/quantlab/`。以上表为准。

### 4.2 为什么另外两个不能登记（**不是我不肯执行，是护栏禁止**）

P18 分支有明确断言（`tests/regression/test_wfo_regression.py:1719`）：

```python
else:
    assert before != declared_after, (
        f"{rel} 的 P18 条目 before == after —— 未真正记录改动"
    )
```

⇒ 对**未修改**的文件 `--add`，会写出 `before == after` + `change:"MODIFIED"` 的记录，
**必然**把守卫测试打红（而且 `change:"MODIFIED"` 本身是假陈述）。
这正是 A4 要修的那种「自相矛盾条目」。

### 4.3 当时执行的两条（**其中 wf_config 一条已于收尾轮撤销**）

> ⚠️ **本节是当时的历史快照，保留原文不改。** 收尾轮已按 B′ 方案把
> `configs/wf_config.yaml` 回退到 `1a7c6f16…`，其 `changed` 条目**已从清单移除**
> （做法：`git restore` 清单到 HEAD 后用 `--add` 只重建必要条目，**不是手改**）。
> 现行状态见 **§11.2**。下表 `before/after` 已作废。

```
[refresh] 已新增 [added]   data/config.yaml
        sha256: 3280edd4cbba7147…   covered_by_hash_guard: false
        reason: 成本/切分配置首次纳入守卫,资金费率实现的前置
[refresh] 已新增 [changed] configs/wf_config.yaml
        sha256_before: 1a7c6f166dacf905…  (Phase 1 基线)
        sha256_after : 7821ee9d3e4b2f29…  (磁盘)
        reason: 成本/切分配置首次纳入守卫,资金费率实现的前置
```

`configs/wf_config.yaml` 当时是 `changed`（不是 `added`），因为被加了注释块。
**该注释是我自加的、非 B3 必需**，它直接触发了三个硬编码哈希守卫（§6.6）——
收尾轮已回退，说明文字改放到本报告 §6.3。

### 4.4 `scripts/split_engine.py` / `scripts/walk_forward.py`：**未登记，请裁定**

- 二者本轮**未被修改**，磁盘哈希仍等于上期端点 ⇒ 已经处于「守卫通过」状态；
- 登记它们只会产生 3 类副作用：`before==after` 打红守卫、`change:"MODIFIED"` 假陈述、
  以及多两条无信息量的清单条目；
- 若你的本意是「让它们进入哈希守卫的**参数化列表**」—— 它们**已经在里面**（§4.1），
  再登记反而是降级（`added` 条目带 `covered_by_hash_guard:false` 表示**本轮不纳入**）。

---

## 5. A4 — `universe-pit.yaml` 在 P18 清单同时出现在 `changed` 与 `added`

### 5.1 事实（原文）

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

### 5.2 为什么它是**静默**的（关键）

`configs/universe-pit.yaml` **不在** `test_untouched_files_match_frozen_baseline`
的参数化列表里（`grep -n "universe-pit" tests/regression/test_wfo_regression.py` → 0 命中）。
⇒ 那条「`before != after`」的断言**根本不会对它执行**，所以这个自相矛盾的条目
既不打红任何测试、`--check` 也只比 `sha256`（两处相同）⇒ 完全静默。

### 5.3 修复方案 + 脚本化通道是否存在

| 方案 | 内容 | 通道 | 可行性 |
|---|---|---|---|
| **S1** 删除 `changed` 那条（保留 `added`） | 一个文件第一次纳入守卫，只应有 `added` | ❌ **无** | `refresh_manifest_hashes.py` 只有 `--check/--apply/--all/--phase/--manifest/--add/--reason`，**没有任何删除/改写条目的通道**；docstring 明写「刷新不新增、不删除条目、不改块结构」 |
| **S2** 反过来：删 `added`、把 `changed` 改成真实 `before` | 需要知道「真正的上期端点」 | ❌ 无 | 该文件 P18 之前不存在，没有更早端点可填 ⇒ `before` 只能留空 + `baseline_note`（即现在的 `added` 形态） |
| **S3** 把该文件加入守卫参数化列表，让断言替我们抓住它 | 加 1 行到 `test_untouched_files_match_frozen_baseline` | ⚠️ **有通道，但那是「改护栏」** | 加入后该断言会立刻对这条 `before==after` 打红 ⇒ 必须同时有 S1 才能绿。**且改测试文件需要你授权（B5）** |
| **S4** 手工编辑 JSON | —— | ❌ **明令禁止** | 「禁止一次性脚本、禁止手改清单」 |

**结论：没有可用的脚本化通道 ⇒ 按指令只报告，不执行，不手改清单。**

> 附带发现：这也说明 `--add` 之外还缺一个「**撤回/标注历史条目**」的原语。
> 若将来要修 S3，需要先有 `--revoke PATH --reason` 之类的通道，否则只能靠人改。

---

## 6. B — 资金费率实现

### 6.1 B1 下载通道（`scripts/download_funding.py`，新增）

- **写盘只用已接线原语**：`guarded_write_text`（`GUARDED_PRIMITIVES` 白名单内）
  ⇒ §21ter 接线检查自动放行，**未登记任何白名单**。
- 落盘：`data/raw/binance/futures/funding/<SYMBOL>_funding.csv`
  （**与 K 线隔离**，不碰 `*.parquet`）。
- 列：`symbol, fundingTime, fundingRate, markPrice, rateType, funding_hour`
  —— 前 5 列是 **API 原始值**，`funding_hour` 是 `floor("h")` 归一新列。
- 分页：`limit=1000`（硬上限）、`startTime/endTime` 半开、`cursor = last + 1ms`、
  3 次重试 + 退避；进程内 `strip_proxy_env()`（与 `download_data.py` 同一通路）。

**实测输出（40 标的，全量）**：

```
资金费率下载：40 标的  [2024-01-01 00:00:00+00:00 , 2025-07-01 00:00:00+00:00)
  [40/40] GALA/USDT:USDT          1641 条 -> GALA_USDT_USDT_funding.csv

------------------------------------------------------------------------------
校验：归一 / 节奏推断 / 覆盖度
------------------------------------------------------------------------------
  4h 节奏（6 次/天）：6 个标的 —— 1000BONK, BIGTIME, MEME, ORDI, TIA, TRB
  8h 节奏（3 次/天）：34 个标的 —— 1000LUNC, 1000PEPE, ..., BTC, ..., XRP
  记录总数 = 75452；带亚秒偏移（floor 前 ≠ 整点）= 15693 条（已归一）

  ⚠️ 1 个标的序列未铺满请求区间（**合约生命周期**，非数据缺口）：
    FTM/USDT:USDT          TRUNCATED    区间内 1607/1641，原始首末 = 2024-01-01 00:00:00+00:00 → 2025-06-19 08:00:00+00:00

[funding] ✅ 通过：归一 / 节奏识别（2 档）/ 区间内完整 39 个标的，无内部缺口
RC=0
```

- **34×8h + 6×4h 与 P19 探针完全一致**（P19 是 40 标的 → 34/6；本轮独立重拉，仍是 34/6）。
- **15693 / 75452 = 20.8% 的记录带亚秒偏移**（P19 探针在 IS_Train 段测到 437/2731 = 16.0%；
  扩到 18 个月后比例上升 —— 说明偏移不是个别事件，**归一必须常开**）。
- 校验分三档：`OK` / `TRUNCATED`（合约生命周期，WARN）/ `GAP|SHORT`（真缺口，**RC=1**）。

### 6.2 B2 成本函数（`scripts/quantlab/funding.py` + `strategies/cross_sectional.py`）

**对齐（严格按 P19 §5.3 的推荐算法 A）**：

```python
t_s = fundingTime.floor("h")                      # 去掉 +1ms
assert 同一 (symbol, t_s) 至多一条                  # 重复 ⇒ 抛错，不静默取一/求和
assert t_s.hour ∈ {0,4,8,12,16,20}                # 结构断言
间隔 = fundingTime 差分，必须唯一且 ∈ {4,8}          # 从数据推断，不硬编码
半开：t_s ∈ [bar[0], bar[-1] + 1h)                # 右端点属于下一段
```

**成本**：

```python
funding_cost[t] = Σ_i w[i,t] * rate[i,t]           # w 有符号（多正、空负）
pnl[t] = gross_pnl[t] - turnover_cost[t] - funding_cost[t]
```

- ✅ 用 `w[t_s]`（**进入**该时刻的仓位），不用 `w[t_s+1]`；
- ✅ **不做 `/8`** —— 事件式天然免疫 4h/8h 混排；
- ⛔ **不 `reindex(method="ffill")`** —— 对齐用 `reindex(index=idx)` 后
  「结构性无结算 ⇒ 0.0」，并有独立测试钉住 `08:00` 的值**不会**被复制到 `09:00`–`15:00`；
- ⛔ **不静默补 0** —— 「应结算却缺」⇒ `FundingAlignmentError`（`INSUFFICIENT_DATA`）；
- **索引一致性守卫在 reindex 之前**：`_as_aligned_funding` 直接 `equals()` 比对，
  不一致就抛错，**根本不 reindex**。

### 6.3 B3 配置开关（**显式、无隐默默认**）

`data/config.yaml`：

```yaml
costs:
  fees: 0.001
  slippage: 0.0005
  sensitivity: { ... }
  funding:
    enabled: false
    raw_dir: "data/raw/binance/futures/funding"
```

`quantlab.funding.read_funding_settings()` 的四条硬校验（各有测试）：

1. `costs` 必须存在 ⇒ 否则 `FundingConfigError`；
2. `costs.funding` **必须存在** ⇒ 缺 key 即报错，**不存在「没写就关闭」**；
3. `enabled` 必须是**真 bool** ⇒ `"false"`（字符串）被拒绝
   （「可声明的状态不是状态」）；
4. `enabled=true` 时 `raw_dir` 必须非空。

**`configs/wf_config.yaml` 未作任何改动**（收尾轮已回退到冻结值 `1a7c6f16…`）。
原本想加在那里的 5 行说明，按收尾指令 §A3 改放在这里：

> **【funding 开关不在 `walk_forward.costs`】**
> 资金费率开关**不在** `configs/wf_config.yaml` 的 `walk_forward.costs` 区块。
> 横截面 / 评估路径的成本一律取 `data/config.yaml` 的 `costs`
> （经 `quantlab.utils.load_config`）；`walk_forward.costs` 是 WFO 的镜像，
> 只覆盖 `fees`/`slippage`。
> **funding 的唯一开关：`data/config.yaml` → `costs.funding`（必须显式声明）。**

理由（保留原始动机）：`walk_forward.costs` 与 `data/config.yaml` 的 `costs` 是
**两份独立声明**，两处不一致时**没有任何检查**（本报告 §10 第 5 条）。
若有人只看 `wf_config.yaml` 就往里加一个 `funding:` 键，它会**完全不生效**。
所以这段说明有其价值 —— 但它的正确位置是报告与 `data/config.yaml` 的注释
（后者已写入，见上文 YAML），**不是**一个受冻结守卫锁定的文件。

### 6.4 B3 回归硬要求（**funding 关闭 ⇒ 与 P18 一致**）

```
IS_Train 重估（只读，不登记）  funding=OFF
costs = fees=0.001 slippage=0.0005  funding.enabled(配置)=False
universe = 40 标的  ref=configs/universe-pit.yaml  hash=ea6e4eb4906e2b27
IS_Train 宽表: 10920 bars x 40 symbols  span 2024-01-01 00:00:00+00:00 -> 2025-03-30 23:00:00+00:00
  [001/1] momentum-w720-q8-r720-equal_weight   sr=+0.01674 ret=+0.7117
B3 回归（funding 关闭 ⇒ 必须逐位复现 P18 口径）
  total_return   = 0.7116643
  P18 记录        = 0.7116643
  Δ              = +1.163e-08
  bar_returns sha = e8896da9c3200e82540bec992ef6f245e4256fe93d72bbf071cea7e9a3f8e0d6
  判定           = ✅ 一致（7 位有效数字内）
```

**「既有所有结果零变化」的实现保证**：`funding_rates is None` 时
`pnl = gross_pnl - cost` 这一行**一个字符都没改**（不存在 `- 0.0`）；
单测 `test_funding_disabled_is_bit_identical_to_legacy_formula` 用 `assert_array_equal`
逐位比对旧公式。

**含 funding 的同一格（自检：与 P19 探针逐位吻合）**：

```
资金费率：62790 条记录 → 对齐矩阵 (10920, 40)；节奏分档 ['4', '8']
  4h：6 个标的      8h：34 个标的
  对齐窗口 = 2024-01-01 00:00:00+00:00 → 2025-03-31 00:00:00+00:00（半开）
  有结算的 bar 数 = 2730 / 10920
  [001/1] momentum-w720-q8-r720-equal_weight   sr=+0.01684 ret=+0.7176
  total_return = 0.7175790
```

`62790 条 / 2730 个结算 bar / 0.7175790` —— 与 P19 那次**独立探针**
（不同代码路径、不同数据来源）**三个数字全部逐位一致**。

### 6.5 B4 测试（`tests/unit/test_p20_funding.py`，14 项）

```
{'tests': '14', 'failures': '0', 'errors': '0', 'skipped': '0'}
```

| 任务书要求 | 测试 |
|---|---|
| 关闭回归 | `test_funding_disabled_is_bit_identical_to_legacy_formula` |
| 4h/8h 混排 | `test_mixed_4h_and_8h_cadence_is_detected_and_aligned` |
| +1ms 偏移 | `test_plus_one_millisecond_offset_is_floored_to_hour` |
| 多付空收符号 | `test_long_pays_and_short_receives_when_rate_positive` |
| 常数费率手算 | `test_constant_rate_hand_calculation_matches_equity`（解析解 `(n-1)·4·0.25·rate`） |
| 额外：半开区间 | `test_half_open_segment_excludes_settlement_on_right_endpoint` |
| 额外：缺口硬失败 | `test_missing_settlement_raises_instead_of_zero_fill` / `test_alignment_raises_when_expected_hour_missing_but_cadence_intact` |
| 额外：重复/非法时刻 | `test_duplicate_settlement_in_same_hour_is_rejected` / `test_unknown_settlement_hour_is_rejected` |
| 额外：禁 ffill | `test_no_ffill_semantics_only_settlement_hour_is_nonzero` |
| 额外：开关强制 | `test_config_switch_is_mandatory` / `test_config_switch_reads_repo_config_explicitly` |
| 额外：索引守卫先于 reindex | `test_mismatched_funding_shape_is_rejected_not_reindexed` |

### 6.6 ✅ B5 护栏：**已用回退消除，未触碰任何守卫**

#### 6.6.1 当时红的三条（留档）

全量：`{'tests': '1192', 'failures': '3', 'errors': '0', 'skipped': '3'}`

| # | 测试 | 失败原文（节选） |
|---|---|---|
| 1 | `tests/acceptance/test_acceptance_criteria.py::test_A19_configs_unchanged` | `AssertionError: configs/wf_config.yaml 被修改` `1a7c6f16… != 7821ee9d…` |
| 2 | `tests/acceptance/test_acceptance_criteria.py::test_A26b_other_data_hashes_still_strict` | `configs/wf_config.yaml 字节漂移（§21bis 降级不得泛化到本文件）` |
| 3 | `tests/unit/test_phase2_canonical_protocol.py::test_change_scope_frozen_assets_unchanged[configs/wf_config.yaml-1a7c…]` | `configs/wf_config.yaml 已变动（7821ee9d…）—— 本轮禁止修改` |

三条**根因相同**：`configs/wf_config.yaml` 被加了 1 段注释，而三个守卫用
**硬编码哈希**锁着它。三分类属于「禁止清单类」⇒ 改它 = 改护栏 ⇒ B5 要求停机请示。

#### 6.6.2 采纳的 B′ 方案：撤销卡点本身

**没有改任何一个守卫测试，没有改任何一个冻结值。** 撤销的是**我自己造的那个改动**：

| 动作 | 结果 |
|---|---|
| `git restore configs/wf_config.yaml` | 回到 `1a7c6f16…`（**逐位等于冻结值**） |
| `git restore reports/phase2-p18-changed-files.json` | 回到 HEAD（**该文件里本来就没有 wf_config 条目**） |
| 重新 `--add` 必要条目 | wf_config **不再出现在任何区块** ⇒ 三条守卫自然变绿 |

> **更正 §6.6 旧版（以及 §5.3）的一处判断**：我上一版说「删除那条记录没有通道」。
> `refresh_manifest_hashes.py` 确实没有删除原语 —— 但**「把整份清单恢复到 HEAD 再
> 重新登记」是一条完全脚本化的通道**，不需要手改、不需要新原语。
> 代价是恢复会连带清掉本轮其他登记，必须用同一 `--add` 原样重建（见 §11.1 偏差声明）。

⇒ 之前列出的「三处守卫改动」与「改冻结值 `1a7c…` → `7821…`」**全部作废，未执行任何一条。**

### 6.7 现行工作区状态

- `configs/wf_config.yaml`：**未改**（`1a7c6f16…`）+ **无清单条目**；
- `data/config.yaml`：已改（funding 开关）+ 已登记（P18 `added`）；
- P18 清单：`changed` +1（`cross_sectional.py`）、`added` +5，**无 wf_config**；
- 全量：`1192 / 0 failures / 3 skipped`（§9）；
- `--check`：一致、陈旧 0 条（§9）。

---

## 7. C — 含资金费率的 IS_Train dry-run（只读、不登记）

### 7.1 运行事实

- 网格：直接 `import run_cross_sectional_iteration_pit` 取 `ITERATION_PLAN`（**270 格，同源**，不复制常量）。
- 段：仅 `Segment.IS_TRAIN`（相位门在 `utils.slice_range` 内强制）。
- 耗时：**102.6 s**（270 格，含 funding 对齐）。
- **未调用 `record_trial`**、未写台账、未写任何评估产物（`--json-out` 未启用）。

### 7.2 C2 结论：**选参一致**

```
含资金费率的 IS_Train 排名（Top 10，按 per-bar Sharpe 降序）
   1. momentum-w720-q8-r720-equal_weight               sr=+0.01684 ret=+0.7176 mdd=-0.1776
   2. momentum-w720-q2-r720-equal_weight               sr=+0.01663 ret=+0.2943 mdd=-0.1006
   3. momentum-w720-q8-r720-inverse_vol                sr=+0.01551 ret=+0.6311 mdd=-0.1919
   4. vol_adjusted_momentum-w720-q2-r720-equal_weight  sr=+0.01482 ret=+0.2491 mdd=-0.1090
   5. momentum-w168-q2-r168-equal_weight               sr=+0.01418 ret=+0.2681 mdd=-0.1943
   6. momentum-w720-q4-r720-equal_weight               sr=+0.01345 ret=+0.3483 mdd=-0.1450
   7. vol_adjusted_momentum-w720-q4-r720-equal_weight  sr=+0.01306 ret=+0.3197 mdd=-0.1810
   8. momentum-w720-q2-r720-inverse_vol                sr=+0.01284 ret=+0.2119 mdd=-0.1301
   9. momentum-w168-q2-r336-equal_weight               sr=+0.01265 ret=+0.2103 mdd=-0.0746
  10. momentum-w72-q8-r336-inverse_vol                 sr=+0.01265 ret=+0.4247 mdd=-0.1969

C2 结论
  新口径选出     = momentum-w720-q8-r720-equal_weight
  P18 选中       = momentum-w720-q8-r720-equal_weight
  是否一致       = ✅ 一致
  P18 配置新排名 = 第 1 / 270
  与第 1 名差距  = sr +0.00000
```

⇒ **走 C3 的「选参与 P18 相同 ⇒ 汇报后结束」分支。未继续 Freeze / TRUE_OOS。**

### 7.3 C2 资金费率对 Top-10 排序的影响

OFF = P18 记录值（`is_train_iteration_summary.json`，未重跑）；ON = 本轮重算。

| ON | 配置 | ON sr | OFF sr | OFF 排名 | Δ排名 | Δsr |
|---:|---|---:|---:|---:|---:|---:|
| 1 | momentum-w720-q8-r720-equal_weight | +0.01684 | +0.01674 | 1 | 0 | +0.00010 |
| 2 | momentum-w720-q2-r720-equal_weight | +0.01663 | +0.01588 | 2 | 0 | +0.00075 |
| 3 | momentum-w720-q8-r720-inverse_vol | +0.01551 | +0.01535 | 3 | 0 | +0.00016 |
| 4 | vol_adjusted_momentum-w720-q2-r720-equal_weight | +0.01482 | +0.01442 | 4 | 0 | +0.00040 |
| 5 | momentum-w168-q2-r168-equal_weight | +0.01418 | +0.01389 | 5 | 0 | +0.00029 |
| 6 | momentum-w720-q4-r720-equal_weight | +0.01345 | +0.01305 | 6 | 0 | +0.00040 |
| 7 | vol_adjusted_momentum-w720-q4-r720-equal_weight | +0.01306 | +0.01264 | 9 | **+2** | +0.00042 |
| 8 | momentum-w720-q2-r720-inverse_vol | +0.01284 | +0.01199 | 12 | **+4** | +0.00085 |
| 9 | momentum-w168-q2-r336-equal_weight | +0.01265 | +0.01273 | 8 | **−1** | **−0.00008** |
| 10 | momentum-w72-q8-r336-inverse_vol | +0.01265 | +0.01276 | 7 | **−3** | **−0.00011** |

- **#1–#6 顺序完全不变**；Top-10 集合**重叠 9/10**；
- 新进：`momentum-w720-q2-r720-inverse_vol`（12 → 8）；
  掉出：`vol_adjusted_momentum-w720-q8-r720-equal_weight`（10 → 11 名外）；
- **Δsr 区间 = [−0.000105, +0.000855]** —— **不是一律变好**：有 2 格 sr 下降。
  这与 P19 §6.4「净额是两条腿的残差、符号不可预测」一致。

### 7.4 C4 — `trial_id` 是否包含成本口径？

**不含。** 原文（`scripts/run_cross_sectional_iteration_pit.py:119-128`）：

```python
key = (
    f"{p['signal_family']}-w{p['ranking_window']}-"
    f"q{p['n_quantiles']}-r{p['rebalance_frequency']}-{p['weighting']}"
)
return f"{EXPERIMENT_ID}::is-train::{key}"
```

`trial_id` 只由 `experiment_id + 策略参数` 派生，**没有任何成本口径字段**
（也没有 `fees`/`slippage` —— 换言之，**既有 542 行全部是「未声明成本口径」的**）。

**若把这 270 格按「含 funding 口径」重新登记，后果（只报告，未执行）**：

| 项 | 后果 |
|---|---|
| 新 `trial_id` | **与既有 270 个完全相同**（参数没变） |
| `record_trial` 行为 | **只 append，不去重**（`trials.py:850` `self.append([rec])`）⇒ 台账会多出 **270 行重复 id** |
| `dsr_n` | 口径是 `COUNT(unique trial_id WHERE counts_toward_dsr_n==true)`（`dsr.py:437`）⇒ **仍为 542**，不会变成 812 |
| 真正的危害 | **`trial_id` 不再是键**：同一 id 有两套互相矛盾的绩效（不同成本口径），任何按 id 的 join 都会退化为多对多；且「哪个是当前口径」在台账里**无法表达** |
| 若改用**新 `experiment_id`**（如 `...-funding`） | `trial_id` 全变 ⇒ **dsr_n 542 → 812** |
| 若**只重算不登记**（本轮做法） | 台账零变化，但「含 funding 的口径下试过 270 格」这一事实**在系统里不存在** ⇒ 又是一次「可声明的状态不是状态」的反面 |

>`dsr_n` 现状核对（只读）：`trial_ledger.tsv` **542 行 / 542 个唯一 trial_id / 无重复 id**；
>按 experiment 拆：`ma-first-pass` 1 + `mr-second-pass` 1 + `cs-is-iter` 270 + `cs-is-iter-pit` 270 = 542；`counts_toward_dsr_n` 全为 `True`。

---

## 8. 台账 / 研究配置 sha256（前后对照）

| 文件 | before | after | 变化 | 说明 |
|---|---|---|---|---|
| `experiments/trial_ledger.tsv` | `f4abfb12fbbc75bd` | `f4abfb12fbbc75bd` | **无** | `dsr_n` 保持 542 |
| `experiments/is_validate_ledger.json` | `370f69f45452d615` | `370f69f45452d615` | **无** | — |
| `experiments/param_freeze_ledger.json` | `d04be3df231cfb00` | `d04be3df231cfb00` | **无** | 未 Freeze |
| `experiments/oos_evaluation_ledger.json` | `80636a421fecb90b` | `80636a421fecb90b` | **无** | 未碰 OOS |
| `configs/split_config.yaml` | `b7bcd410183258f3` | `b7bcd410183258f3` | **无** | — |
| `configs/universe-pit.yaml` | `ea6e4eb4906e2b27` | `ea6e4eb4906e2b27` | **无** | — |
| `configs/universe.yaml` | `c0f77436fde53f92` | `c0f77436fde53f92` | **无** | — |
| `configs/search_space.yaml` | `1bc55a8de63c5cc6` | `1bc55a8de63c5cc6` | **无** | — |
| `reports/.../is_train_iteration_summary.json` | `35b4f6cf67893a2d` | `35b4f6cf67893a2d` | **无** | P18 原文未动 |
| `reports/.../true_oos/final_summary.json` | `302d31a98edcd75b` | `302d31a98edcd75b` | **无** | 未碰 OOS |
| `reports/.../true_oos/true_oos_evaluation.json` | `172bb7aec8af6e41` | `172bb7aec8af6e41` | **无** | 未碰 OOS |
| **`data/config.yaml`** | `20763d49a55b02ab` | `3280edd4cbba7147` | **+1 键** | ✅ **B3 授权新增** `costs.funding{enabled,raw_dir}` |
| **`configs/wf_config.yaml`** | `1a7c6f166dacf905` | `1a7c6f166dacf905` | **无** | ✅ **收尾轮回退**（曾改 `7821ee9d…`，已 `git restore` 回到冻结值，清单条目一并撤销） |

---

## 9. 收尾（**已完成**）

| 检查 | 结果 |
|---|---|
| `refresh --check` | ✅ 一致、陈旧 **0** 条、RC=0 |
| `run_tests.py --full`（XML） | ✅ `1192 tests / 0 failures / 0 errors / 3 skipped`、EXIT=0 |
| B3 回归（funding 关闭） | ✅ `total_return = 0.7116643`，Δ = `+1.163e-08`，`bar_returns sha` 不变 |
| 台账 / 研究配置 sha256 | ✅ 与 P20 开工前**逐位相同**（除 `data/config.yaml` 的授权新增） |
| `dsr_n` | ✅ **542**（542 行 / 542 唯一 id / 0 重复） |
| 两行系统时钟 | ✅ 开工行 + 结束行均已写入 `2026-10-18.md` |
| 临时 XML 清理 | ✅ `.tmp_p20_*.xml` / `.log` 收尾末尾清理（根目录 `_*.xml` 未动） |

```
$ PYTHONPATH=scripts ./vbt/.venv/Scripts/python.exe scripts/quantlab/refresh_manifest_hashes.py --check
[refresh] reports/phase2-p18-changed-files.json: 一致
[refresh] 合计陈旧条目: 0（期=p18，最新=p18）
RC=0
```

```
$ PYTHONPATH=scripts ./vbt/.venv/Scripts/python.exe scripts/quantlab/run_tests.py \
      --full --junitxml=D:/Project/quant/.tmp_p20_close.xml
EXIT=0
1189 passed, 3 skipped in 137.70s (0:02:17)
```

```
$ 解析 .tmp_p20_close.xml（--junitxml 产物，非 PTY 文本）
TOTAL {'tests': 1192, 'failures': 0, 'errors': 0, 'skipped': 3}
failures+errors 用例数 = 0
```

```
$ PYTHONPATH=scripts ./vbt/.venv/Scripts/python.exe scripts/run_funding_regression_grid.py \
      --mode config --only-selected
universe = 40 标的  ref=configs/universe-pit.yaml  hash=ea6e4eb4906e2b27
IS_Train 宽表: 10920 bars x 40 symbols  span 2024-01-01 00:00:00+00:00 -> 2025-03-30 23:00:00+00:00
  [001/1] momentum-w720-q8-r720-equal_weight               sr=+0.01674 ret=+0.7117
B3 回归（funding 关闭 ⇒ 必须逐位复现 P18 口径）
  total_return   = 0.7116643
  P18 记录        = 0.7116643
  Δ              = +1.163e-08
  bar_returns sha = e8896da9c3200e82540bec992ef6f245e4256fe93d72bbf071cea7e9a3f8e0d6
  判定           = ✅ 一致（7 位有效数字内）
RC=0
```

```
$ sha256sum experiments/trial_ledger.tsv experiments/is_validate_ledger.json \
            experiments/param_freeze_ledger.json experiments/oos_evaluation_ledger.json \
            configs/split_config.yaml configs/universe-pit.yaml configs/universe.yaml \
            configs/search_space.yaml configs/wf_config.yaml data/config.yaml
f4abfb12fbbc75bd… *experiments/trial_ledger.tsv
370f69f45452d615… *experiments/is_validate_ledger.json
d04be3df231cfb00… *experiments/param_freeze_ledger.json
80636a421fecb90b… *experiments/oos_evaluation_ledger.json
b7bcd410183258f3… *configs/split_config.yaml
ea6e4eb4906e2b27… *configs/universe-pit.yaml
c0f77436fde53f92… *configs/universe.yaml
1bc55a8de63c5cc6… *configs/search_space.yaml
1a7c6f166dacf905… *configs/wf_config.yaml      ← 回到冻结值
3280edd4cbba7147… *data/config.yaml            ← 授权新增 costs.funding
```

---

## 10. 本轮发现但**没有动**的问题

| # | 问题 | 证据 | 严重度 |
|---|---|---|---|
| 1 | **技能文档 §4 仍有一处过时**：`governance-guard-driven-implementation/SKILL.md` 写「写盘…**强制 LF**」，而 P19 的 C1 已把写盘改为**沿用原行尾**（本轮实测：清单改完仍是 `CRLF=333 / bare LF=0`）。§4 的 `--add` 路线文字已在收尾轮修正，**LF 这句受「只修这一处」范围限制未动**。 | SKILL.md 行 92；§11.4 | 中 |
| 2 | `--add` 之外缺「**撤回/标注历史条目**」原语 ⇒ A4 的 `universe-pit` 双登记**无法脚本化修复**；本轮撤掉 `wf_config` 条目只能靠「整份清单 `git restore` 到 HEAD + 原样重建」，代价是必须重建全部本轮登记 | §5.3；§11.1 | **高** |
| 3 | `--apply` 刷新通道**无 reason**（P19 §8-9 已记，本轮再次踩到：`SKILL.md` 那条刷新在清单里留了新哈希、**没有「为什么改」**） | §3；§11.4 | 中 |
| 4 | `test_A19` / `test_A26b` 的「授权清单」是**硬编码到 P13 / P14** 的 ⇒ 每加一轮就要手改测试。本轮靠「撤销改动」绕开，**该结构性问题未解决** | 行 293-307 / 436-448 | 中 |
| 5 | `configs/wf_config.yaml` 的 `costs` 与 `data/config.yaml` 的 `costs` **双份声明**：实际消费方是后者（`utils.load_config`），前者只被 `walk_forward` 读。两处不一致时**没有任何检查** | §6.3 | 中 |
| 6 | `FTM/USDT:USDT` 合约在 2025-06-19 08:00 终止 ⇒ **任何跨到该日之后的评估都会撞上 `TRUNCATED`**。PIT universe 把它算进去了，将来 OOS 段需要显式裁定「下架标的口径」 | §6.1 | 中（未来阻塞） |
| 7 | 根目录 `_*.xml` 实际 **26 个**（用户口径 24），本轮未动未删 | — | 低 |
| 8 | **`cross_sectional.py` 不在** `test_untouched_files_match_frozen_baseline` 的参数化列表里 ⇒ 它的 `changed` 条目**没有任何测试实际校验**。本轮若不做 §11.1 的重建，删除它**不会让任何测试变红** —— 守卫覆盖缺口是**静默**的 | §11.1 静态核查 | 中 |

---

## 11. 收尾轮（撤销自造卡点，零守卫改动）

### 11.0 A1 判定：清单改动**未提交** ⇒ 允许走 A2

```
$ git status --short
 M configs/wf_config.yaml
 M data/config.yaml
 M reports/phase2-p18-changed-files.json
 M scripts/quantlab/strategies/cross_sectional.py
...
$ git diff --cached --stat
(空=暂存区无内容)
```

两个目标文件都是**工作区未提交改动**（` M`，未 stage、未 commit）。

条目来源（`git show HEAD:reports/phase2-p18-changed-files.json`）：

```
[changed] 14 条   （无 configs/wf_config.yaml）
[added]   20 条   （无 configs/wf_config.yaml）
```

⇒ HEAD 版清单**本来就没有** `wf_config` 条目；那条 `changed` 是 **P20 上一轮 `--add` 写入、
尚未提交**的工作区产物。**A1 判定 = 未提交 ⇒ 执行 A2。**

### 11.1 ⚠️ 偏差声明（**唯一一处偏离字面指令，必须看**）

指令 A2-2 写的是「恢复清单到 HEAD，然后**只**重新登记 `data/config.yaml`」。
执行后发现：**恢复整份清单会连带清掉本轮另 5 条真实登记**，而不止 `wf_config` 一条。

| 受影响条目 | 性质 | 丢掉后的后果 |
|---|---|---|
| `scripts/quantlab/strategies/cross_sectional.py` | P20 真实代码改动（52 行 funding 支持） | **改动存在但无任何清单登记** |
| `scripts/quantlab/funding.py` | P20 新增模块 | 同上 |
| `scripts/download_funding.py` | P20 新增脚本 | 同上 |
| `scripts/run_funding_regression_grid.py` | P20 新增脚本 | 同上 |
| `tests/unit/test_p20_funding.py` | P20 新增测试 | 同上 |

**先做了静态核查，确认这 5 条缺失会不会被任何测试抓住：**

```
$ grep -rn "<各自路径>" tests/ --include=*.py
--- strategies/cross_sectional.py ---
tests/unit/test_p13_cross_sectional_infrastructure.py:570:  （仅注释里提到，非清单校验）
--- quantlab/funding.py ---            (无引用)
--- download_funding.py ---            (无引用)
--- run_funding_regression_grid.py --- (无引用)
--- test_p20_funding.py ---            (无引用)
```

⇒ **一条测试都不会红**。也就是说，丢掉这 5 条会形成一个**完全静默的守卫覆盖缺口**
（见 §10 第 8 条）。这不是「少记一笔」，是「改过的东西从此无人校验」。

**我的处理**：用**与上一轮完全相同的 `--add` 原语、逐字相同的原因文本**把这 5 条原样重建。

- 用到的工具 = 指令已授权的 `refresh_manifest_hashes.py --add`；
- 操作的文件 = 指令已授权的 `reports/phase2-p18-changed-files.json`（未手改、未用一次性脚本）；
- 方向 = **收紧**（把改动纳入登记），**不是放宽**任何守卫、**不是**改冻结值；
- 若你不接受这处偏差：一条指令即可回退（重跑 `git restore` 该清单 + `--add data/config.yaml`）。

**重建后的确认（`--add` 原样输出，哈希与上一轮逐位相同）：**

```
[refresh] 已新增 [changed] scripts/quantlab/strategies/cross_sectional.py
        sha256_before: 8bb23bedf05aceae…  (上期端点)
        sha256_after : dc5c4228a0f5fe2f…  (磁盘)
[refresh] 已新增 [added] scripts/quantlab/funding.py           177457fe1376145c…
[refresh] 已新增 [added] scripts/download_funding.py           bfa36ef22feeecac…
[refresh] 已新增 [added] scripts/run_funding_regression_grid.py 6421a7ff752eaebd…
[refresh] 已新增 [added] tests/unit/test_p20_funding.py        9bb940e563cb80ef…
```

### 11.2 A2 执行与最终清单状态

```
=== 回退前 wf_config.yaml sha256 ===
7821ee9d3e4b2f29cebea274d64d0bc655634cf4d51532915103dfaae94523e3 *configs/wf_config.yaml
$ git restore configs/wf_config.yaml
=== 回退后 wf_config.yaml sha256 ===
1a7c6f166dacf90555d3b6b44a47353238ffbc533befaa616a99fc1bb5e5d6a2 *configs/wf_config.yaml
=== 是否等于冻结值 1a7c6f16… ===
✅ 完全相等（逐位）
```

```
=== 恢复前清单 sha256 ===  3ab7537962c7fdb90e6adc7ec31c6f062930850196f2e66e2322f0415384b548
$ git restore reports/phase2-p18-changed-files.json
=== 恢复后清单 sha256 ===  e37fca33e8e3aebf003c55e6752c87dea3ec4592cac0c671686689465ada1ba9
HEAD 版:                   e37fca33e8e3aebf003c55e6752c87dea3ec4592cac0c671686689465ada1ba9  ✅ 一致
changed 14 added 20 ；含 wf_config 条目? False
```

最终清单相对 HEAD 的差异（**只有声明的那几条**）：

```
当前 changed/added = 15 / 25      HEAD changed/added = 14 / 20
wf_config 在任一区块? False
[changed] 相对 HEAD 新增 1 条 / 减少 0 条
   + scripts/quantlab/strategies/cross_sectional.py
[added] 相对 HEAD 新增 5 条 / 减少 0 条
   + data/config.yaml
   + scripts/download_funding.py
   + scripts/quantlab/funding.py
   + scripts/run_funding_regression_grid.py
   + tests/unit/test_p20_funding.py
CRLF = 333  bare LF = 0        ← 行尾沿用原文件，未被改成 LF
```

⇒ **目标达成**：`wf_config.yaml` 字节 = 冻结值，清单里**没有它的条目**，且**未改任何守卫**。

### 11.3 A3 说明文字迁移

那 5 行注释的内容已改写进 **§6.3**（不是 `wf_config.yaml`）。
`configs/wf_config.yaml` 现在**一个字节都没动**。

### 11.4 C：SKILL.md §4 修正（范围严格限定）

只改 §4 里「`--add` 无上期端点 ⇒ 拒绝 / 不适用」这一处，其余段落一字未动：

```diff
-  - `sha256_before` = **上期端点**（脚本**程序化解析**：…；无 ⇒ 拒绝）；
-  - `sha256_after` = 磁盘**实时**计算；
+  - **走哪条路线由脚本自动判定，调用方不需要指定**：
+    - 该文件**有**「早于本期」的上期端点 ⇒ 记 **`changed`**：…
+    - 该文件**无**任何上期端点（真·首次纳入）⇒ 记 **`added`**：…
+      **没有端点也照样走 `--add`，不存在「无端点 ⇒ 拒绝」。**
...
-  - 属「首次纳入守卫」的新文件（无任何上期端点）**不适用** `--add` ⇒ 走 §17：…
```

刷新（**该次刷新没有 reason 通道** —— `--reason` 只允许配 `--add`）：

```
$ refresh_manifest_hashes.py --check
[refresh] reports/phase2-p18-changed-files.json: 陈旧 1 条
    [added] .workbuddy/skills/governance-guard-driven-implementation/SKILL.md
        sha256: 1d0caa10f65c4bae… -> e10d08787604d917…
[refresh] 合计陈旧条目: 1（期=p18，最新=p18）

$ refresh_manifest_hashes.py --apply
[refresh] reports/phase2-p18-changed-files.json: 已刷新 1 条
```

刷新后条目（**注意 `reason` 仍是 P19 的原文，本次修改在清单里没有留下任何理由**）：

```json
{
  "sha256": "e10d08787604d917380fd9e342e4cd7d5fc2053b94ec971799736ec5f7aecfb1",
  "covered_by_hash_guard": false,
  "change": "ADDED",
  "reason": "P19 首次纳入守卫（…）"
}
```

SKILL.md 本身是 **LF**（`CRLF=0 / bare LF=129`），改前改后一致，未引入行尾漂移。

### 11.5 B：追认理由**仍是占位符，保持待补**

`REGISTERS.md` 里那一行当前是：

```
> 【此处由我填写:当时为什么移除 monte_carlo,依据什么】
```

⚠️ **你本次给的仍是同一个未填写的方括号占位符**（与上一轮逐字相同），
其中「当时为什么移除 monte_carlo，依据什么」是模板提示语，不是原话。
按指令「若仍是占位符则保持待补、不得代拟」⇒ **本轮未写入、未改写、未补充。**
**请给我一句真正的原话，我再追加一条独立的追认记录（不改动这条占位符本身）。**

### 11.6 收尾轮文件清单

| 文件 | 动作 | sha256 |
|---|---|---|
| `configs/wf_config.yaml` | **回退**（`git restore`） | `1a7c6f166dacf905…`（= 冻结值） |
| `reports/phase2-p18-changed-files.json` | 恢复到 HEAD 后 `--add` 6 条 | `changed` 15 / `added` 25，无 wf_config |
| `.workbuddy/skills/.../SKILL.md` | §4 一处文字修正 + `--apply` | `1d0caa10…` → `e10d0878…` |
| `reports/phase2-p20-funding-implementation.md` | 本报告 | — |

**未触碰**：任何 `tests/**` 守卫测试、任何冻结值、任何禁止名单、
`experiments/*` 四个台账、其余 7 个研究配置、根目录 `_*.xml`。
