# P5 Monte Carlo 稳健性诊断报告

- **报告 ID**：`P5-MONTE-CARLO-DIAGNOSIS-1.0.0`
- **生成日**：2026-10-05
- **任务书**：`reports/phase2-p5-monte-carlo-order.md`（以该文件为准）
- **机器可读全文**：`reports/phase2-p5-monte-carlo/monte_carlo_results.json`

---

> ## ⚠️ 局限（必须先行）
>
> **Monte Carlo 重采样不能衡量参数选择的过拟合** —— 那是 DSR / PBO 的职责。
> 本报告回答的只是：「若历史以相同分布重演，P18 选中配置的指标分布如何」。
> **P5 只做诊断，不设通过门槛**（任务书 §2：门槛等真实数据之后再定 ——
> 现在设门槛就多了一个研究者自由度）。

## 0. 系统时钟起止（两行）

```
[指令开始] 2026-10-04 14:32:23 +0800
[指令结束] 2026-10-05 20:15:00 +0800（见 .workbuddy/memory/2026-10-04.md / 2026-10-05.md）
```

- MC 正式运行耗时：**63.2 s**（15 组 = 3 块长 × 5 种子 × 10000 次，含 IS_Train 序列重算）；
  UTC `2026-10-05T11:54:24 → 11:55:27`。
- 全量测试（`run_tests.py --full`）：见 §5。

## 1. 对象与方法

| 项 | 值 |
|---|---|
| 选中配置 | `EXP-20261001-01-cs-is-iter-pit::is-train::momentum-w720-q8-r720-equal_weight`（momentum, w=720, q=8, **r=720**, equal_weight） |
| 数据 | **IS_Train** 段逐 bar 收益（10920 bar；运行时按 P18 终局同一路径重算；`ResearchPhase.RESEARCH`，**不碰 OOS、不切 FROZEN_EVALUATION**） |
| 成本 | fees=0.001 / slippage=0.0005；universe-pit.yaml（40 币）；AF=8760（1h） |
| 方法 | **stationary bootstrap**（Politis & Romano 1994）；块长几何分布，期望块长 = 调仓间隔 |
| 块长 | 720 bar（= 调仓间隔）× {**0.5, 1, 2**} = **{360, 720, 1440}**（让每个块 ≈ 一个持仓周期，保留持仓相关性） |
| 重采样 | **10000 次/组**；种子 `{2026100401..2026100405}`（5 个，固定并写入结果） |
| 指标 | 年化 Sharpe、total_return、max_drawdown（口径与 `metrics.py` 权威引擎逐字一致，测试对账差 < 1e-12） |

**原始 IS_Train 实测**（对账锚点）：per-bar Sharpe `0.016736090499436907`
（= 台账登记值，逐位一致）；年化 Sharpe `1.5664`；总收益 `+71.17%`；MDD `-18.11%`。

## 2. 验收结果（任务书 §5 四条，全部通过）

| # | 验收 | 结果 | 证据（`tests/unit/test_monte_carlo_p5.py`，9 用例全绿） |
|---|---|---|---|
| 1 | 合成 i.i.d.：95% 区间覆盖率合理 | **PASS** | 120 条独立正态序列（n=2000，iid bootstrap 各 300 次）：**覆盖率 0.933–1.00**（二项 95% 带 [0.917, 0.983]，断言带 [0.85, 1.00] 含 bootstrap 高阶误差余量；种子固定 ⇒ 确定性） |
| 2 | 自相关/波动聚集：块宽于 iid 且块长越大越宽 | **PASS** | AR(1) φ=0.998 + GARCH(1,1)（n=10920）：sharpe 宽度 **2.89 → 59.3 → 69.7 → 73.3**（iid→360→720→1440，严格单调）；total_return 同理（0.09→552→2318→3640）。**照实记录**：max_drawdown 是极值统计量，实测对块长**非单调**（0.085→0.101→0.106→0.094），不纳入单调断言 |
| 3 | 同种子两次运行逐位相同 | **PASS** | `json.dumps` 逐字节相等（含全部分位数与占比）；不同种子 ⇒ 结果必不同 |
| 4 | 不写 trial 台账、dsr_n 不变 | **PASS** | ①静态：`monte_carlo.py` 源码（剥离 docstring）无 `record_trial`/`trial_ledger`/`experiments`/`quantlab.trials`；②集成：MC 运行前后 `trial_ledger.tsv` **sha256 逐字节不变**、`dsr_n=542` 不变 |

## 3. 诊断数值（正式运行，每块长取种子中位 run；全 15 组见 JSON）

### 年化 Sharpe（原始 = 1.566）

| 块长 | q05 | q50 | q95 | **P(Sharpe ≤ 0)** |
|---|---|---|---|---|
| 360（0.5×） | 0.167 | 1.560 | 2.923 | **3.24%** |
| **720（1×=调仓间隔）** | **0.325** | **1.560** | **2.773** | **2.11%** |
| 1440（2×） | 0.539 | 1.556 | 2.578 | **0.80%** |

### 总收益（原始 = +71.2%）

| 块长 | q05 | q50 | q95 |
|---|---|---|---|
| 360 | +0.7% | +70.1% | +200.6% |
| **720** | **+6.7%** | **+70.0%** | **+181.5%** |
| 1440 | +15.3% | +70.4% | +159.8% |

### 最大回撤（原始 = -18.1%）

| 块长 | q05 | q50 | q95 |
|---|---|---|---|
| 360 | -34.5% | -21.3% | -14.2% |
| **720** | **-32.1%** | **-21.0%** | **-14.2%** |
| 1440 | -29.3% | -21.2% | -14.2% |

### 读法（诊断性陈述，非门槛判定）

1. **中位无偏**：三档块长的 Sharpe/总收益中位均 ≈ 原始值（1.556–1.560 vs 1.566；
   70.0–70.4% vs 71.2%）—— bootstrap 中心不偏。
2. **左尾**：块长 720（调仓间隔）下，Sharpe 95% 区间下界 **0.325 > 0**；
   P(Sharpe≤0) = **2.1%**。块长越大（保留越多自相关结构）左尾越浅
   （P(≤0)：3.2% → 2.1% → 0.8%）、区间越窄且上移 —— 与「持仓周期相关性
   被更长块保留」一致。
3. **回撤**：三档块长的 MDD 5% 分位 ≈ **-32% ~ -34%**（原始 -18.1% 的
   约 1.8 倍）—— 分布重演下更深回撤是常态路径，非异常。

### Monte Carlo 误差（跨 5 种子的分位数波动，任务书 §3）

| 量 | 块长 360 | 块长 720 | 块长 1440 |
|---|---|---|---|
| Sharpe q50 极差 / std | 0.030 / 0.012 | 0.035 / 0.014 | 0.022 / 0.009 |
| Sharpe q05 极差 | 0.020 | 0.025 | 0.037 |
| P(Sharpe≤0) 极差 | 0.0031 | 0.0025 | 0.0024 |

⇒ 10000 次重采样下，分位数估计的**种子间波动 ≈ 0.01–0.04**（Sharpe 量纲）、
P(≤0) 波动 < 0.4 个百分点 —— 分位数报至小数点后两位已覆盖 MC 误差。

## 4. 治理与合规记录（如实）

1. **§11 授权修订**：`monte_carlo` 从 `test_no_phase2_features_were_implemented`
   的禁止清单移除（任务书 = 显式授权文书；与 2026-09-23 DSR 先例同构，
   修订登记已写入测试 docstring）。其余 Phase 2 组件仍禁止。
2. **§21ter 写盘接线**：runner 写盘**只经已接线原语**（`utils.write_json` /
   `frozen_preflight.guarded_write_text`）⇒ P14 覆盖测试自动合规，未新增登记。
3. **Q5（无 NaN）**：初版 5 处 NaN 字面构造被 `test_A_no_nan_literal_in_production_scripts`
   抓获 ⇒ 已消除（`take_along_axis` 整数方案替代 NaN-哨兵 ffill；除零自然产生
   的非有限值由汇总层如实计数剔除，`n_nan` 显式上报）。
4. **P18 清单**：新增 `tests/acceptance/test_acceptance_criteria.py`（changed，
   授权修订）与 4 个 P5 新文件（added，`covered_by_hash_guard: false`）条目。
   ⚠️ **说明**：`refresh_manifest_hashes.py` 只刷**已列条目**、不能新增条目，
   而授权修订必须登记新条目 —— 故条目为**程序化创建**（哈希由磁盘实时计算，
   未手抄任何字符；写盘前过 `assert_writable(intent=AUTHORIZED_CURRENT_ROUND)`）。
   已列条目的哈希刷新全部走 refresh 脚本（`--check` = 一致）。
5. **台账**：未写任何台账；`dsr_n=542` 前后不变（JSON 内含前后 sha256 证据）。

## 5. 测试与耗时

- 新增测试：`tests/unit/test_monte_carlo_p5.py`（9 用例；两条重量级已登记
  `tests/slow_tests.txt`：AR+GARCH 单调性 6.5s、iid 覆盖率 4.9s）。
- 终局全量：`run_tests.py --full`（run #详见下表，以 XML 判定）：

| 运行 | EXIT | `[safe-delete]` | 汇总 |
|---|---|---|---|
| 全量（修复后，终局） | **0** | **0** | **1151 passed, 3 skipped**（XML `tests=1154 failures=0 errors=0`；含 P5 新 9 例） |
| 全量（首跑，修复前） | 1 | 0 | 1148 passed / 3 failed / 3 skipped —— 3 失败均为治理护栏，逐项修复见 §4 |

- **历史**：首跑全量 3 失败（§11 禁止清单 / §21ter 未接线 / Q5 NaN 构造）——
  均为治理护栏对新代码的正常响应，逐项修复见 §4。

## 6. 落点

| 文件 | 角色 |
|---|---|
| `scripts/quantlab/evaluation/monte_carlo.py` | 核心：stationary bootstrap（iid=块长 1 特例）、向量化指标、分位数汇总。纯函数、固定种子、无 IO、无台账接触面 |
| `scripts/run_monte_carlo_p5.py` | runner：IS_Train 序列重算 → 3 块长 × 5 种子 × 10000 次 → JSON + README（写盘只经已接线原语） |
| `tests/unit/test_monte_carlo_p5.py` | 验收测试（§5 四条 + 对账 + 静态边界 + 退化输入拒绝） |
| `reports/phase2-p5-monte-carlo-order.md` | 任务书（先于实现落盘） |
| `reports/phase2-p5-monte-carlo/` | 结果（`monte_carlo_results.json` 机器可读全文 + `README.md` 人读摘要） |
| `tests/slow_tests.txt` | 登记两条 P5 慢测试 |
| `reports/phase2-p18-changed-files.json` | P5 授权修订与新文件的守卫登记（见 §4.4） |
