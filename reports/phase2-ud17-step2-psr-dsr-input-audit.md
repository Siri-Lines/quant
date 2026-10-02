# P18 / UD-17 Step 2 —— PSR(N=1) 与 DSR(N=542) 输入逐项核对 + 测试改动 diff + 敏感性披露

- **报告 ID**：`P18-PSR-AUDIT-1.0.0`
- **生成日**：2026-10-02
- **性质**：**收尾核对（verification），不新增实验**。全部数字取自既有产物；
  仅对 PSR 做**独立重算**（只读），未改动任何生产公式或数据。
- **依据产物**：
  - `reports/phase2-cross-sectional-pit-true-oos/final_summary.json`（DSR/PSR 记录）
  - `reports/phase2-cross-sectional-pit-is-train/is_train_iteration_summary.json`（IS_Train shape / 选参）
  - `scripts/quantlab/evaluation/dsr.py`（`DSR-1.0.0`，权威实现）

---

## 一、PSR(N=1) 与 DSR(N=542) 的**完整输入**

两个数来自**同一次 DSR 计算**的两种 N 取值（`_run(N)` / `_run(1)`），
差异**仅**在 `trial_count`。

| 输入项 | 值 | 来源 / 口径 |
| --- | --- | --- |
| **观测数 T** | **10920** | **IS_Train** 逐 bar 数（`is_train_shape = [10920, 40]`） |
| **年化因子 AF** | **8760.0** | 1h ⇒ `YEAR_DAYS/bar_interval_days = 365/(1/24)` |
| **收益序列** | **逐 bar**（`frequency="per_bar"`） | 选定版（`momentum/w720/q8/r720/equal_weight`）在 **IS_Train** 上的逐 bar 策略收益；`cs.bar_returns(close, tw, fees=0.001, slippage=0.0005)` |
| **per-bar Sharpe** | **0.016736090499436907** | `mean(returns)/std(returns, ddof=1)`；**未年化** |
| **偏度 γ3** | **−0.12896821235353695** | `population_moments`（**总体**估计量，`ddof=0`） |
| **峰度 γ4（raw）** | **14.730699496276841** | **原始**四阶标准化矩（正态 = 3），非超额 |
| **trial_count N（DSR）** | **542** | `COUNT(unique trial_id WHERE counts_toward_dsr_n==true)`（协议 §3.1） |
| **trial_count N（PSR）** | **1** | 反事实对照：N=1 ⇒ `E[max Z_1]=0` ⇒ DSR 退化为未折扣 PSR |
| **return_frequency** | `"1h"` | 信息性字段 |
| **annualization_factor** | `null` | 因 `observed_sharpe` 声明 `per_bar`，**不需要** AF（单位声明制） |

### 关于「逐 bar 还是逐调仓期」

**逐 bar**，明确无歧义：
- T = 10920 = IS_Train 全部 1h bar 数（**不是**调仓期数）；
- 收益序列是**逐 bar 策略收益**（含持仓 bar 的 0 收益与非调仓 bar 的持有收益）；
- 调仓频率 720h 只影响**权重何时变化**，不改变「收益按 bar 记账」这一事实 ⇒
  720h 网格在 10920 bar 上仅约 **15 次**调仓，但 DSR 的 T 仍是 **10920**。
- **⚠️ 这正是不确定性的来源**：T=10920 让 σ(SR) 显得很小（`0.00958`），
  但**~15 次调仓**意味着独立下注数远小于 T ⇒ DSR/PSR 的「有效样本」被高估。
  该局限已在 `evidence_status` 说明中披露（统计功效很低）。

### 关于「OOS 实际 bar 数与起止日期」

**注意**：DSR/PSR 用的是 **IS_Train** 序列，**不是 OOS**。为免混淆，一并列出 OOS 事实：

| 段 | n_obs（bar） | observed_range | declared_range |
| --- | --- | --- | --- |
| **IS_Train**（DSR 输入） | **10920** | — | `[2024-01-01, 2025-03-31)` |
| IS_Validate | 2160 | `2025-04-01T00:00:00Z → 2025-06-29T23:00:00Z` | `[2025-04-01, 2025-06-30)` |
| **TRUE_OOS** | **10248** | `2025-07-01T00:00:00Z → 2026-08-31T23:00:00Z` | `[2025-07-01, 2026-09-01)` |

---

## 二、独立重算（逐 bar 年化口径）

### 2.1 独立重建（不调用生产 DSR 路径）

从 **RAW 数据**重新加载 PIT universe 的 40 个标的、在 IS_Train 段重建宽表
（`(10920, 40)`），重算选定版策略的逐 bar 收益，独立求 Sharpe 与总体矩：

| 量 | 独立重算 | 记录值 | 差 |
| --- | --- | --- | --- |
| per-bar Sharpe | `0.016736090499436907` | `0.016736090499436907` | **0.0** |
| skewness（pop） | `−0.12896821235353695` | `−0.12896821235353695` | **0.0** |
| kurtosis_raw（pop） | `14.730699496276841` | `14.730699496276841` | **0.0** |
| n_observations | `10920` | `10920` | **0.0** |

⇒ **收益序列与矩逐位复现**，DSR 输入来源可信。

### 2.2 PSR 双口径重算

Mertens SE：`σ(SR) = sqrt((1 − γ3·SR + (γ4−1)/4·SR²)/(T−1))`

| 口径 | 公式 | σ(SR) | z | **PSR** |
| --- | --- | --- | --- | --- |
| **逐 bar**（生产口径） | `z = SR_bar/σ(SR_bar)` | `0.009584842724936378` | `1.7460996470912877` | **0.9596031809338205** |
| **年化（正确）** | `SR_ann=√AF·SR_bar`，`σ_ann=√AF·σ_bar` | `0.897027…` | `1.7460996470912877` | **0.9596031809338205** |
| 年化（**错误**换算，仅示警） | 直接对 `SR_ann` 套 Mertens 再除 T | — | — | `1.0`（**不可用**） |

- **结论**：**逐 bar 与「年化正确换算」两种口径给出同一个 PSR = `0.9596031809338205`**，
  与记录值**逐位相同**。z 分数在两口径下不变（分子分母同乘 √AF）。
- 第三行演示**单位纪律**：若把 `SR_ann` 直接代入 Mertens 公式（不除 √AF），
  σ 会被错误放大，z 虚增 ⇒ PSR 假性坍缩到 1.0。这正是 `dsr.py` 用
  `_to_per_bar()` 单一换算通道、禁止未声明混用的原因。

### 2.3 DSR 独立重算

`E[max Z_N] = (1−γ)·Φ⁻¹(1−1/N) + γ·Φ⁻¹(1−1/(N·e))`，`γ = 0.5772156649015328606`，
Φ⁻¹ 用**独立二分法**实现（不调用生产 Acklam）。

| 量 | 独立重算 | 记录值 | 差 |
| --- | --- | --- | --- |
| σ(SR_bar) | `0.009584842724936378` | `0.009584842724936378` | **0.0** |
| E[max Z_542] | `3.076692932048904` | `3.0766929320489265` | `2.3e-14` |
| SR* = E[max Z]·σ | `0.02948961786661211` | `0.029489617866612326` | `2.2e-16` |
| z = (SR−SR*)/σ | `−1.330593284957616` | `−1.3305932849576385` | `2.2e-14` |
| **DSR** | `0.09166143661167087` | `0.09166143661166719` | **`3.7e-15`** |

⇒ **PSR 与 DSR 均独立复现至机器精度**（最大偏差 3.7e-15，纯浮点噪声）。
**未发现对不上的地方 ⇒ 不触发停机。**

---

## 三、本轮**所有测试文件改动**的前后 diff

> 覆盖 = `reports/phase2-p18-changed-files.json` 中 `changed` 块下的两个测试文件。
> 分类只有两种：**基线更新**（断言随**生产事实**前进，不变式不变）
> 与**断言放宽**（判定变松）。**本次没有任何一处放宽。**

### 3.1 `tests/unit/test_dsr_n_multiple_testing.py`

**改动 1 —— `test_live_ledger_now_has_two_counting_trials` 期望值**

```diff
-    # P15 后的事实：2 历史（MA/MR）+ 270 横截面网格 = 272。
-    assert info["dsr_n"] == 272, (
-        f"生产 dsr_n 已变为 {info['dsr_n']}（期望 272）……"
+    # P18 后的事实：2 历史（MA/MR）+ 270 P15 横截面网格 + 270 P18 PIT 网格 = 542。
+    assert info["dsr_n"] == 542, (
+        f"生产 dsr_n 已变为 {info['dsr_n']}（期望 542）……"
     )
     assert info["counts_toward_dsr_n_unknown_rows"] == 0
     # 计入 N 的策略数：MA + MR + 横截面 = 3 个不同策略。
     assert len(strategies) == 3, ...
```
```diff
 def test_live_ledger_now_has_two_counting_trials():
     """……
       * **P15** … 逐格登记 T-01 trial ⇒ ``dsr_n`` 升至 **272**；
+      * **P18**（UD-17 Step 2 / LA-1，2026-10-02）在**时点正确（PIT）**的
+        universe 上重跑同一 270 格网格（`EXP-20261001-01-cs-is-iter-pit`），
+        逐格登记 T-01 trial ⇒ ``dsr_n`` 升至 **542**（272 + 270）。
+        用户裁定：dry-run 评估过的 270 格**已是被看过的尝试** ⇒ **N 必须包含**。
     """
```

- **分类**：**基线更新**。
- **理由**：`dsr_n` 是**生产事实**（账本行数），必然随真实实验前进。
  该测试的**设计意图本身就是**「dsr_n 变化时必须有人显式确认」——本轮即为确认。
- **不变式是否变化**：**未变**。`counts_toward_dsr_n_unknown_rows == 0`、
  `len(strategies) == 3`、`{"ma_crossover","mean_reversion","cross_sectional"} <= strategies`
  **一字未改** —— 策略集合仍恒为 3。**没有任何断言被放宽。**

### 3.2 `tests/regression/test_wfo_regression.py`

**改动 2 —— `test_evidence_status_annotation_does_not_change_dsr_n`**

```diff
-    P15 后 N = 272（2 历史 + 270 横截面网格）。
+    P18（UD-17 Step 2）后 N = 542 = 272（P15）+ 270（P18 PIT 网格）。
     """
     from quantlab.trials import TrialLedger
     led = TrialLedger(ROOT / "experiments" / "trial_ledger.tsv")
     info = led.dsr_n()
-    assert info["dsr_n"] == 272, f"dsr_n 必须保持 272（实际 {info['dsr_n']}）"
+    assert info["dsr_n"] == 542, f"dsr_n 必须保持 542（实际 {info['dsr_n']}）"
```

- **分类**：**基线更新**。
- **理由**：同 3.1 —— 断言对象是生产 `dsr_n`。测试语义（「标注不改 dsr_n」）
  要求硬编码当前基线；基线前进 ⇒ 必须同步，否则测试失去意义。
- **不变式是否变化**：**未变**（仍然是 `== ` 精确相等，未改成 `>=` 或容差）。
- **无放宽。**

**改动 3 —— `test_p15_trial_ledger_gains_column_but_stays_unannotated` 行数**

```diff
-    # P15 后：270 格 = 270 数据行。
-    assert len(rows) == 270, f"数据行必须是 270（实际 {len(rows)}）"
+    # P18 后：P15 的 270 格 + P18 PIT 的 270 格 = 542 数据行。
+    assert len(rows) == 542, f"数据行必须是 542（实际 {len(rows)}）"
     annotated = [r for r in rows if str(r[-1]).strip()]
     assert annotated == [], (...)
```

- **分类**：**基线更新**。
- **理由**：台账行数是生产事实。
- **不变式是否变化**：**不但未放宽，反而收紧了覆盖面** ——
  「`evidence_status` 列必须**全空**」这一断言现在覆盖 **542 行**（此前 272 行），
  且断言形式仍是 `annotated == []`（严格空集，非「多数为空」）。**无放宽。**

**改动 4 —— `test_p15_untrusted_annotation_does_not_affect_other_oos_records`**

```diff
-    annotated = [r for r in records if "evidence_status" in r]
-    assert len(annotated) == 1, f"恰好 1 条被标注（实际 {len(annotated)}）"
-    assert annotated[0]["experiment_id"] == "EXP-20260926-02-cs-final"
-    assert annotated[0]["evidence_status"]["status"] == "UNTRUSTED_REFERENCE"
+    annotated = {r.get("experiment_id"): r for r in records if "evidence_status" in r}
+    # 恰好两条被标注：P15 的 UNTRUSTED_REFERENCE + P18 的 TRUSTED。
+    assert set(annotated) == {
+        "EXP-20260926-02-cs-final",
+        "EXP-20261001-02-cs-final-pit",
+    }, f"被标注的记录集不符（实际 {sorted(annotated)}）"
+    # 逐条钉死 status（防互相污染）。
+    assert annotated["EXP-20260926-02-cs-final"]["evidence_status"]["status"] == (
+        "UNTRUSTED_REFERENCE"
+    )
+    assert annotated["EXP-20261001-02-cs-final-pit"]["evidence_status"]["status"] == (
+        "TRUSTED"
+    )
+    # 其余记录不得出现 evidence_status 键（保持零改动）。
+    for r in records:
+        if r.get("experiment_id") not in annotated:
+            assert "evidence_status" not in r, (
+                f"{r.get('experiment_id')} 不应被本轮触碰"
+            )
```

- **分类**：**基线更新**（计数 1→2）。
- **理由**：新记录 `EXP-20261001-02-cs-final-pit` 被**显式**追加 `TRUSTED`
  标注（用户授权，见 `evidence_status` 说明）⇒ 被标注的记录由 1 条变 2 条。
- **不变式是否变化**：**更强，非更弱** ——
  - 旧：`len == 1`（只数个数）+ 索引 `[0]` 的 status；
  - 新：**集合相等**（钉死**恰好是哪两条**）+ **两条各自的 status 逐一钉死**
    + **其余记录禁止出现该键**的显式循环。
  覆盖面与约束强度**均上升**。**无放宽。**

### 3.3 汇总判定

| # | 文件 | 测试 | 分类 | 不变式 | 放宽？ |
| --- | --- | --- | --- | --- | --- |
| 1 | `tests/unit/test_dsr_n_multiple_testing.py` | `test_live_ledger_now_has_two_counting_trials` | **基线更新** | 未变 | **否** |
| 2 | `tests/regression/test_wfo_regression.py` | `test_evidence_status_annotation_does_not_change_dsr_n` | **基线更新** | 未变 | **否** |
| 3 | `tests/regression/test_wfo_regression.py` | `test_p15_trial_ledger_gains_column_but_stays_unannotated` | **基线更新** | 覆盖收紧 | **否** |
| 4 | `tests/regression/test_wfo_regression.py` | `test_p15_untrusted_annotation_does_not_affect_other_oos_records` | **基线更新** | 约束增强 | **否** |

**放宽的单独列出理由** —— **无（0 条）**。
四处改动中，2 处是纯数字同步（不变式一字未改），2 处在同步数字的同时
**增强了断言覆盖面**（行数覆盖扩大、记录集改为集合相等 + 逐条钉死 + 负向断言）。

> **另注**：`tests/regression/test_wfo_regression.py` 本身作为**守卫链自指文件**
> 另有功能新增（`_phase2_p18_changed_files()` 等 5 处接线），但那是
> **新增功能**而非对既有断言的改动，不计入本表；其登记见 P18 清单
> `changed` 块的 `self_referential: true` 条目。

---

## 四、披露性敏感性：剔除 BAKE/FTM/STORJ

- **性质**：**纯披露**。冻结参数**不变**（`momentum/w720/q8/r720/equal_weight`），
  只在 OOS 段把 3 个当前为 `SETTLING` 的合约从 40 降至 37，
  用**同一套**权重构建与成本口径重算。**不改变主结论、不新建 experiment、不计入 dsr_n。**
- **相位**：OOS 读取须 `phase=FROZEN_EVALUATION`（协议 §15.1）—— 已按此执行。

| 组合 | OOS total_return | MDD | ann. Sharpe |
| --- | --- | --- | --- |
| **BASE（40 标的）** | **+12.4628%** | **−16.8919%** | **0.534887** |
| **SENS（37，剔除 3 SETTLING）** | **+18.2931%**⚠️ | **−19.6419%** | **0.687203** |
| **Δ** | **+5.8303pp** | **−2.7500pp** | **+0.152316** |

- **⚠️ 事后子集，不得引用为业绩**：本 SENS 行（+18.29%）是**在已看过 BASE 结果之后**才构造的子集，属**事后（post-hoc）选择**，**不得**在任何地方引用为策略业绩、预期收益或可交易结果。它**只**用于回答一个问题：主结论是否由这 3 个合约支撑。
- **符号**：BASE 与 SENS **同号（均为正）** ⇒ **不标「脆弱」**。
- **方向**：剔除 3 个 SETTLING 后结果**反而更好**（收益与 Sharpe 均升、回撤略深）。
  ⇒ 这 3 个合约在 OOS 上是**拖累**而非支撑；主结论**不依赖**它们。
- **披露边界**：本敏感性只回答「主结论是否由这 3 个合约支撑」——
  答案是否定的。它**不**量化候选池残余幸存者偏差（后者**方向与大小均未知**）。

---

## 五、对 `evidence_status` 说明的补充

在 P18 记录（`EXP-20261001-02-cs-final-pit`）的 `evidence_status` 说明中补一句：

> **TRUSTED 的决定作于运行之前，系统标注于运行之后补写。**

含义：`TRUSTED` 是**运行前**基于「LA-1 已在构造层面修复」作出的**预先承诺**
（锁定了不因结果好坏而更改），系统对其的写入发生在运行**之后**，
是**事后补记**而非**事后追认**。二者时点不同，不得混为一谈——
这正是防止「结果好看就回头调状态」的纪律。

---

## 六、OOS 窗口用尽记录

> **该 OOS 窗口 `[2025-07-01, 2026-09-01)` 对横截面策略族（`cross_sectional`）
> 已用尽，不得再用于此族的新评估。**

- **已消费**：`EXP-20261001-02-cs-final-pit` 于 2026-10-02 在 `FROZEN_EVALUATION`
  相一次性评估该 10248 bar 窗口（`one_shot: true`）。
- **效力**：任何该族后续评估若再用此窗口，即构成**二次查看**（协议 §14.2 /
  D5 one-shot），必须**新建 Experiment Node** 并**不得**以该窗口结果作为
  选择依据；否则多重检验预算（`dsr_n`）被暗中污染。
- **他族不受限**：本用尽**仅**约束 `cross_sectional` 族；MA / MR 等族不受此条约束。

---

## 七、结论

1. **输入透明**：PSR/DSR 的全部输入（T=10920、AF=8760、逐 bar 序列、
   γ3=−0.1290、γ4=14.7307、N=1/542）**逐项可溯源**，且「逐 bar vs 逐调仓期」
   的混淆点已澄清（记账按 bar；调仓次数只是辅助说明，**不**等于有效下注数）。
2. **独立复现**：从 RAW 重建序列后，**PSR 与 DSR 均复现至机器精度**
   （最大偏差 3.7e-15）⇒ **未触发停机**，**未改任何公式**。
3. **测试改动**：4 处**全部为基线更新**，**0 处放宽**；其中 2 处同时**增强**断言。
4. **敏感性**：剔除 3 个 SETTLING 合约后 OOS 结果**同号且更优**（+12.46%→+18.29%⚠️）
   ⇒ **不标脆弱**，主结论**不依赖**这 3 个合约。⚠️ **+18.29% 是事后子集，不得引用为业绩**。
5. **治理**：`TRUSTED` 的「运行前决定 / 运行后补写」时点已注明；
   OOS 窗口对该策略族**已宣告用尽**。
