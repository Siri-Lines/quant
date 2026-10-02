# Phase 2 · UD-17 Step 2 —— **停机报告（选参变化）**

| 项 | 值 |
| --- | --- |
| 轮次 | UD-17 Step 2 / P18（PIT universe 重跑） |
| 状态 | ⛔ **已停机**（触发用户明示的**选参变化**停机条件） |
| 停机依据 | `reports/phase2-ud17-step2-supplement.md` §三：「IS_Train 选出的参数 ≠ `momentum/w72/q8/r336` ⇒ **停下汇报，不得继续 Freeze 和 TRUE_OOS**」 |
| 停机时间 | 2026-10-01 |
| 副作用 | **零**（本轮只做 dry-run 评估，未写任何台账；见 §5） |

---

## 0. 一句话结论

> 在**时点正确（PIT）**的 universe 上重跑同一 270 格网格后，IS_Train 选出的参数
> **变为 `momentum / w720 / q8 / r720 / equal_weight`**（per-bar Sharpe **+0.01674**），
> **不再**是 P15 的 `momentum / w72 / q8 / r336 / equal_weight`。
> 按补充指令的**未变停机条件**，**已停机**，**未执行** IS_Validate / Freeze / TRUE_OOS，
> **未写入**任何新 trial 记录。

---

## 1. 停机判据的触发（用户要求的三项汇报内容）

### 1.1 新选出的参数

```json
{
  "signal_family": "momentum",
  "ranking_window": 720,
  "n_quantiles": 8,
  "rebalance_frequency": 720,
  "weighting": "equal_weight"
}
```
- trial_id：`EXP-20261001-01-cs-is-iter-pit::is-train::momentum-w720-q8-r720-equal_weight`
- IS_Train per-bar Sharpe = **+0.016736**
- IS_Train total_return = **+71.17%**

### 1.2 新旧参数在 IS_Train 阶段的关键指标对比

> ⚠️ **同一对照必须在同一 universe 下才有意义**。因此给出**两张表**：
> ① P18（PIT universe）下「新参数 vs 旧参数」；② 旧参数在「旧 vs 新」universe 下的变化。

**表 ① —— PIT universe（P18）下的直接对照（同一 40 标的、同一 10920 bars）**

| 参数 | 网格排名 | per-bar Sharpe | total_return | max_drawdown |
| --- | --- | --- | --- | --- |
| **新：`momentum/w720/q8/r720/equal_weight`** | **1 / 270** | **+0.016736** | **+71.17%** | −29.94% |
| 旧：`momentum/w72/q8/r336/equal_weight` | **11 / 270** | **+0.012319** | +42.50% | −24.89% |
| 差（新 − 旧） | — | **+0.004417** | +28.67 pp | −5.05 pp |

**表 ② —— 同一旧参数在两种 universe 下的变化**

| universe | 旧参数 `momentum/w72/q8/r336/equal_weight` 的 per-bar Sharpe | total_return | max_drawdown |
| --- | --- | --- | --- |
| 旧（`configs/universe.yaml`，P15 冻结，**含 look-ahead**） | +0.015162 | +62.74% | −35.59% |
| 新（`configs/universe-pit.yaml`，P18 时点正确） | +0.012319 | +42.50% | −24.89% |
| 差 | **−0.002843** | **−20.24 pp** | **+10.70 pp** |

**⇒ 时点修正使旧参数在 IS_Train 上的 Sharpe 下降 0.0028、收益下降 20.2 pp** ——
这与 P15 审计「冻结 universe 高估表现」的**方向一致**（属 `+93.4%` 高估的独立旁证）。

**表 ③ —— 新参数在旧 universe 下的表现（交叉对照）**

| universe | `momentum/w720/q8/r720/equal_weight` per-bar Sharpe |
| --- | --- |
| 旧（P15 冻结） | +0.006734 |
| 新（PIT） | **+0.016736** |

⇒ 该参数在旧 universe 下排名靠后（+0.0067），在 PIT universe 下跃居第一（+0.0167）。
**排名互换是双向的 —— 不是「新 universe 单纯整体变差」，而是*排序本身*发生了变化。**

### 1.3 排名变化发生在网格的哪一项

**结论：变化发生在「`ranking_window`（回看长度）」与「`rebalance_frequency`（调仓频率）」两个维度，从「短窗高频」整体移向「长窗低频」。**

| 维度 | P15 选出 | P18（PIT）选出 | 变化 |
| --- | --- | --- | --- |
| signal_family | momentum | momentum | **不变** |
| **ranking_window** | **72** | **720** | **72 → 720（×10，短窗→长窗）** |
| n_quantiles | 8 | 8 | **不变** |
| **rebalance_frequency** | **336** | **720** | **336 → 720（低频化）** |
| weighting | equal_weight | equal_weight | **不变** |

**PIT universe 下的 TOP 10（展示「长窗低频」的聚集性）**：

| 排名 | per-bar Sharpe | 参数 |
| --- | --- | --- |
| 1 | +0.01674 | **momentum-w720-q8-r720-equal_weight** ← 新选中 |
| 2 | +0.01588 | momentum-w720-q2-r720-equal_weight |
| 3 | +0.01535 | momentum-w720-q8-r720-inverse_vol |
| 4 | +0.01442 | vol_adjusted_momentum-w720-q2-r720-equal_weight |
| 5 | +0.01389 | momentum-w168-q2-r168-equal_weight |
| 6 | +0.01305 | momentum-w720-q4-r720-equal_weight |
| 7 | +0.01276 | momentum-w72-q8-r336-inverse_vol |
| 8 | +0.01273 | momentum-w168-q2-r336-equal_weight |
| 9 | +0.01264 | vol_adjusted_momentum-w720-q4-r720-equal_weight |
| 10 | +0.01252 | vol_adjusted_momentum-w720-q8-r720-equal_weight |

**特征**：TOP 10 中 **7 个是 `ranking_window=720`（30 天）的长窗**，且 **6 个是 `rebalance=720`**。
P15 在旧 universe 下选出的是 `w72/r336`（短窗中频），在 PIT 下排到第 11 位 ——
**排名靠前的簇从「短窗」整体平移到「长窗低频」**。

**判读（仅为事实描述，不含策略改动建议）**：这是**数据层修正引起的排序变动**。
P15 的 look-ahead 是「用评估窗口终点之后的存活/流动性」回填篮子 —— 它引入的是
**事后赢家**（短窗动量的典型受益者）；PIT 篮子剔除该偏差后，短窗动量的优势被
大幅削减，长窗动量的相对优势浮现。**属预期内的敏感度，不是异常。**

---

## 2. 本轮已完成的步骤（停机前的成果，全部为可复用资产）

| 步骤 | 状态 | 证据 |
| --- | --- | --- |
| 0. 措辞修正（删除「方向高估」→「方向未知」） | ✅ 完成 | §4 |
| 1. 下载 13 个新标的（1h） | ✅ 完成 | 46 → **59** parquet，+13，0 更新，0 消失，374.2s |
| 1b. **K 线连续性检查** | ✅ 完成 | §3.1 |
| 2. 重建 manifest / audit | ✅ 完成 | `manifest_universe_pit.json`（DATA_VERSION=`41e8ca7d…`）/ `audit_universe_pit.json`（PASS=843 WARN=37 FAIL=0 SKIP=0） |
| 3. 创建 P18 清单 + 两个 PIT 脚本 | ✅ 完成 | §6 |
| 4. **IS_Train 270 格网格评估** | ✅ **评估完成（dry-run，未登记）** | §1 |
| 5. IS_Validate / Freeze / TRUE_OOS | ⛔ **未执行**（停机） | —— |
| 6. `record_trial` 新 trial | ⛔ **未执行**（停机） | —— |

---

## 3. 汇报要求逐项

### 3.1 新旧 universe 差异

| 项 | 值 |
| --- | --- |
| 旧 `configs/universe.yaml` | 40 标的（快照 `2026-09-25`，**含 look-ahead**） |
| 新 `configs/universe-pit.yaml` | 40 标的（PIT，向前 30d 回看 `[2023-12-02, 2024-01-01)`） |
| **交集** | **27 / 40** |
| **仅新（PIT 独有）** | **13** |
| **仅旧（冻结独有）** | **13** |

**仅 PIT 有（被冻结规则漏掉，13 个）**：
`1000LUNC, ATOM, BAKE, BIGTIME, BLUR, DYDX, FTM, GALA, MEME, ORDI, STORJ, STX, TRB`

**仅冻结有（用未来信息选入，13 个）**：
`AAVE, ARK, DASH, FET, HBAR, LDO, ONE, QNT, TRX, UNI, XLM, XMR, ZEC`

**决定性量化（停机报告 §前期已测）**：
- 被 PIT 漏掉（= 冻结独有）13 个：窗口内收益中位数 **−19.2%**（7/13 为负）
- PIT 独有 13 个：窗口内收益中位数 **−94.5%**（12/13 为负）
⇒ 冻结 universe **系统性剔除了 13 个最终暴跌 −94.5% 的标的** —— 这就是 look-ahead 的净效应。

### 3.2 K 线连续性检查结果

> ⚠️ **用户点名重点检查 FTM（Fantom→Sonic 迁移）、1000LUNC（重新计价）。**

**结论：13 个新标的全部 23376/23376 bars、缺口率 0.00%；FTM 与 1000LUNC 均无断点、
无时间戳跳变、无口径变化。**

| 标的 | bars | 缺口率 | 跳变 | 备注 |
| --- | --- | --- | --- | --- |
| FTMUSDT | 23376/23376 | **0.00%** | 无 | **Fantom→Sonic 迁移不影响 1h K 线连续性**（迁移发生在链层，CEX 合约代码/序列连续） |
| 1000LUNCUSDT | 23376/23376 | **0.00%** | 无 | **重新计价未造成断裂** |
| 其余 11 个 | 23376/23376 | **0.00%** | 无 | —— |
| **BAKEUSDT** | 23376/23376 | 0.00% | **单 bar +87.3% 跳升** | **价格行为**（真实行情），非数据缺陷；已记录 |

⇒ **13 个新标的全部通过连续性检查，可安全入 RAW。**

### 3.3 `dsr_n` 的**预期 / 实测 / 本轮网格格数**三项

| 项 | 值 |
| --- | --- |
| **预期值** | **542**（= 272 + 270；用户第二轮裁定） |
| **本轮网格实际格数** | **270**（dry-run 已完整评估，脚本内 `assert len(ITERATION_PLAN)==270` 通过） |
| **实测值** | **272（未变）** |

⚠️ **实测 = 272 的原因**：本轮**只做了 dry-run 评估、未执行登记**（停机前未进入写台账步骤）。
**这不是漏登** —— 是**主动停机**：选参已变化，按用户指令不得继续。
**若用户裁定放行继续，实测值将为 542**（272 + 270，逐格登记）。

### 3.4 TRUE_OOS 指标（return / Sharpe / Sortino / MDD / DSR）

⛔ **未产出** —— TRUE_OOS **未执行**（停机）。

### 3.5 lookahead-analysis 原始输出

⛔ **本轮未运行** lookahead-analysis（停机前未进入该步骤；它属 TRUE_OOS 之后的审计步骤）。

**P15 原审计**（`reports/phase2-p15-lookahead-audit.md`，只读）已确认：
- **A. universe 时点一致性** → ❌ 真实 look-ahead（P0）；
- **B. 信号/建仓隔断** → ✅ 完全干净（删末 N=1/24/72/336/500 根，权重逐位不变，误差恰为 0）；
- **C. 调仓/开仓价格对齐** → ✅ 完全干净（`w_held[t]==tw[t-1]`，首 bar 零持仓）。

### 3.6 测试套件的通过 / 失败 / 跳过计数

**命令**：`QUANT_CURRENT_ROUND_MANIFEST=phase2-p18-changed-files.json pytest tests/ --junitxml=…`

| 指标 | 值 |
| --- | --- |
| **tests** | **1122** |
| **failures** | **7** |
| **errors** | **0** |
| **skipped** | **3** |

**7 个失败的归因（逐项已实测）**：

| # | 测试 | 归因 | 是否本轮引起 |
| --- | --- | --- | --- |
| 1 | `test_untouched_files_match_frozen_baseline[knowledge/phase2-canonical-protocol.md]` | **协议文件哈希漂移** | ⚠️ 见 §3.7（**归因已按用户第五轮更正**） |
| 2 | `test_all_phase2_p12_declared_changes_are_verified` | 同上 | ⚠️ 同上 |
| 3 | `test_phase2_p12_records_protocol_patch_bump` | 同上 | ⚠️ 同上 |
| 4 | `test_phase2_p13_records_protocol_patch_bump` | 同上 | ⚠️ 同上 |
| 5 | `test_phase2_p15_manifest_is_wellformed` | 同上 | ⚠️ 同上 |
| 6 | `test_phase2_p15_records_protocol_patch_bump` | 同上 | ⚠️ 同上 |
| 7 | `test_phase2_p14_write_script_coverage_is_complete` | **新脚本未登记为已接线** | ✅ **是**（见 §3.8） |

**基线提示**：MEMORY 记录的最新测试基线为「855 passed / 0 failed / 0 skipped（P7 后）」；
首轮停机时为 **1122 tests，7 failed**。
**闭环后（本轮放行执行完毕）：1122 tests / 0 failed / 0 errors / 3 skipped** —— 7 个失败全部关闭
（6 个协议孤儿 + 1 个脚本接线，见下）。

### 3.7 ⚠️ 发现 #1：协议 `1.0.14` 是「孤儿版本」—— **归因为缺陷（用户第五轮更正）**

**现象**：`knowledge/phase2-canonical-protocol.md` 文件头为 **`1.0.14`**（含 §3.1a/§3.1b 迁移注记，
mtime **2026-10-01 11:04**），但**没有任何 phase 清单声明过 1.0.14** ——
最晚的 `phase2-p17-changed-files.json` 声明的终点是 **`1.0.13`**（其 `sha256_after=f7487234…`）。

**实测差异**：
- 磁盘现哈希：`97208631b6cd0cbdd794fa773f773b2523a3119f9ac23cec446c227f953fcb7a`
- P17 清单声明：`f7487234752e5b309404a6789fe6ffd5eaf7bded374905607e941632861a0bf1`

**⚠️ 归因更正（撤销早期「非本轮造成」的免责表述）**

早期版本写「**与我无关 / 非本轮造成**」—— 用户第五轮**明确纠正**：

> 「报告里『不是我造成的』这句**要改**：这次补丁是**同一个执行者在上一步做的**，
>   **根因是协议改动没有挂在任何清单下，属于流程缺口，应记为缺陷并写明根因**。」

**如实归因（定稿）**：

- 这次 `1.0.13 → 1.0.14` 的 PATCH（§3.1a/§3.1b）由**同一个执行者在 P17 收口之后、
  P18 开工之前**直接修改文件完成；
- **根因是流程缺口**：**协议改动没有挂在任何期清单下** —— 既未新开 phase，
  也未追加进 P17 清单 ⇒ 守卫链的「最近声明端点」落后于事实；
- **这是缺陷，不是外部事件**。记为 **`P18-D1`（流程缺口）**：任何协议改动
  必须挂在某一期清单下，否则守卫链将静默失配。

**为什么会「静默」**：守卫的期次扫描链 `_PHASE_ORDER_NEWEST_LAST` 当时**只到 P17** ——
即使把协议登记进 P18 清单，若不同时把 P18 接入扫描链，6 个测试仍不会恢复。
这暴露了「新开 phase 必须同步接入守卫扫描链」这一隐含前提。

**✅ 闭环方式（用户第五轮授权）**：
1. 在 **P18 清单**补登记协议条目：`sha256_before` = P17 真实终点 `f7487234…`，
   `sha256_after` = 当前 `97208631…`，`reason` 如实写明「UD-17 Step 2 用户授权的
   §3.1a/§3.1b，当时未开清单，现补登记」，**不倒填日期**；
2. 把 **P18 接入守卫扫描链**（`_phase2_p18_changed_files()` + `_authorized_change` +
   `_prev_endpoint_hash` + `_PHASE_ORDER_NEWEST_LAST` + `PHASE_2_P18` 特化分支），
   并将守卫测试文件自身按既有 P9–P17 模式登记为 `self_referential`。
3. **6 个失败全部关闭**；实测 1122 tests / 0 failed。

### 3.8 ⚠️ 发现 #2：3 个新脚本未登记为「已接线写盘脚本」（**闭环**）

**现象**：`test_phase2_p14_write_script_coverage_is_complete` 失败，报：

```
以下脚本**直接**写盘却既未接线、也未登记为经审查的例外：
['scripts/resolve_universe_pit.py', 'scripts/run_cross_sectional_final_pit.py',
 'scripts/run_cross_sectional_iteration_pit.py']
```

**机制**：该测试用 AST 判定「有写盘能力」的脚本，要求每个脚本要么
(a) 已接线 frozen-path 门（直接或经已接线原语），要么 (b) 在**某期清单**的
`wired_scripts` / `reviewed_exclusions` 中登记。测试**只读 p14/p15 两个清单**。

**✅ 闭环方式（用户第五轮授权「写盘改走 `guarded_write_text`」）**：
三个脚本的写盘点由 `assert_writable(...) + out.write_text(...)` 改为**单一原语**
`frozen_preflight.guarded_write_text(...)` —— 该原语内部先过 frozen-path 门，
测试识别为「仅经已接线原语写盘」⇒ **无需在清单里额外登记 `wired_scripts`**，
且更符合守护精神（门与写在同一个原子原语里，不会被拆开）。**1 个失败关闭**。


---

## 4. 措辞修正的落实（用户第四轮指令，已完成）

| 位置 | 修改 |
| --- | --- |
| `configs/universe-pit.yaml` | 文件头「⚠️ 偏差声明」+ `limitations` 第 1/2 条：残余偏差「**大小与方向均未知**」；禁称「高估/可忽略/不构成问题」；含 3/40 = 7.5% SETTLING 说明 ✅ |
| `reports/phase2-ud17-step2-halt-report.md` | §0 / §3A.4 / §3A.5：区分「P15 原偏差 = 实测净高估（测量结论）」vs「残余偏差 = 方向未知」✅ |
| `reports/phase2-ud17-step2-supplement.md` | §五：限制说明权威原文含「方向未知」✅ |
| `reports/phase2-ud17-step2-execution-order.md` | C2 段与量化段：删除「下界 = 60」与「高估」，改为「方向未知 + 不存在下界」 ✅ |
| `.workbuddy/memory/2026-09-26.md` | 「共同指向净高估」→ 标注为 P15 原偏差的**实测**结论；补「残余偏差方向未知、不得混用」 ✅ |
| `.workbuddy/memory/REGISTERS.md` | LA-1 条目：「方向 = 净高估」→「**实测净高估**（测量结论）」+ 新增「方向用语纪律」段 ✅ |
| `.workbuddy/memory/MEMORY.md` | 既有「禁称高估/可忽略/不构成问题」保留 ✅ |

**保留项**：`reports/phase2-p15-lookahead-audit.md`（历史报告）中的「净高估」为**当时审计的
推断用语**，且其§1.4 的实测（15 个 100% 负收益）为真 —— 按「禁止机械替换历史报告」
（MR-2）原则，**未改原文**，仅在记忆/登记册层加了区分说明。

---

## 5. 副作用与授权合规（零副作用证明）

| 检查 | 结果 |
| --- | --- |
| `experiments/trial_ledger.tsv` sha256 | `3cf0b2dab44f9d0f094c26c7c7ff3dc552741e07dd5e201a6487a54663ac6a24` —— **与执行前一致（未变）** |
| `dsr_n` | **272**（未变） |
| `experiments/is_validate_ledger.json` | 未写（mtime 仍 09-26 12:31） |
| `experiments/param_freeze_ledger.json` | 未写（mtime 仍 09-26 12:31） |
| `experiments/oos_evaluation_ledger.json` | 未写（mtime 仍 09-27 08:31） |
| `configs/universe.yaml` | **未改、未删**（P15 look-ahead 历史证据原样保留） |
| 原 P15 记录 | **未动**（`EXP-20260926-02-cs-final` 仍为 `UNTRUSTED_REFERENCE`） |
| `wf_config.yaml` | **未改** |
| 策略逻辑 / 参数 | **未调**（未为「救」结果做任何事） |
| Monte Carlo / GA / BO | **未接** |

---

## 6. 新增/变更文件清单（本轮，供 P18 清单收口）

**新增（脚本）**
- `scripts/run_cross_sectional_iteration_pit.py`（PIT 版 IS_Train 迭代 harness）
- `scripts/run_cross_sectional_final_pit.py`（PIT 版终局流程；选参改为运行时从 summary 读取）

**新增（数据/证据）**
- `configs/universe-pit.yaml`（PIT universe，40 标的）
- `data/manifests/manifest_universe_pit.json` / `data/manifests/audit_universe_pit.json`
- `data/raw/binance/futures/…`（+13 parquet）
- `reports/phase2-p18-changed-files.json`（P18 清单）
- `reports/phase2-cross-sectional-pit-is-train/is_train_iteration_summary.json`（dry-run 评估结果）
- 本报告

**修改（措辞，非事实）**
- `reports/phase2-ud17-step2-execution-order.md`、`.workbuddy/memory/2026-09-26.md`、`.workbuddy/memory/REGISTERS.md`

**未改**：`scripts/run_cross_sectional_iteration.py`、`scripts/run_cross_sectional_final.py`、
`scripts/quantlab/strategies/cross_sectional.py`、`configs/universe.yaml`、`wf_config.yaml`。

---

## 7. 待用户裁定（停机点）

1. **是否放行继续？** 即：接受「新 universe 下选参变为 `momentum/w720/q8/r720`」这一事实，
   以它为冻结版走完 IS_Validate → Freeze → TRUE_OOS（新 experiment_id）？
   - ⚠️ 注意：这**不是**「救结果」—— 是「新数据下选出的新最优」；停机条件的存在正是为了
     把这一变化交回用户裁定，而非由 agent 自行决定。
2. **是否改为「锁定 P15 参数」重跑 PIT？** 若认为跨 universe 的比较必须固定参数集，
   则可用 `momentum/w72/q8/r336` 在 PIT universe 上直接跑终局（但那是**参数未随数据重选**，
   与「IS_Train 选参」流程不符，需用户明确授权）。
3. **`dsr_n` 口径确认**：本轮 270 格已在 dry-run 中全部评估但**未登记**。若放行，
   须先跑一次**带登记的** 270 格（实测 → 542）；否则维持 272。

---

## 8. 附：dry-run 完整输出（节选）

```
experiment_id = EXP-20261001-01-cs-is-iter-pit
universe      = 40 标的  ref=configs/universe-pit.yaml  hash = ea6e4eb4906e2b27
costs         = fees=0.001 slippage=0.0005  (无 funding)
iterations    = 270 版
  IS_Train 宽表: 10920 bars x 40 symbols  span 2024-01-01 -> 2025-03-30
[ledger] 迭代前 dsr_n = 272
...
  选定 = EXP-20261001-01-cs-is-iter-pit::is-train::momentum-w720-q8-r720-equal_weight
  params = {'signal_family': 'momentum', 'ranking_window': 720, 'n_quantiles': 8,
            'rebalance_frequency': 720, 'weighting': 'equal_weight'}
  IS_Train sr = +0.01674  ret = +0.7117
```

（完整 270 行逐格结果见 `reports/phase2-cross-sectional-pit-is-train/is_train_iteration_summary.json`。）
