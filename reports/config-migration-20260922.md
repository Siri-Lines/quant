# 配置迁移报告（修正版 · 含 B1–B5 裁决落地）

- **报告日期**：2026-09-22（20:20 更新）
- **任务类型**：架构迁移（配置读取路径 `data/splits/` → `configs/`）+ WFO 参数裁定
- **CONFIG_VERSION**：`CONFIG-20260922-V01`
- **执行状态**：✅ **五项裁决全部落地，阻断级冲突 B1 已解除。** 8 窗全部合规，`strict` 边界检查实测 0 越界。

---

## 0. 前置条件核验（实测）

| # | 声明 | 实测证据 | 判定 |
|---|---|---|---|
| 1 | `configs/split_config.yaml` 已填入（path / 1h / 三段日期） | 349 B，mtime 20:09；path 正确；三段日期正确 | ✅ 落盘 |
| 2 | `configs/search_space.yaml` 仅 `double_ma_cross` | 231 B，仅 1 个 family | ✅ 落盘 |
| 3 | 附录 H 在 `knowledge/quant-protocol.md` | 第 3068 行「附录 H：配置文件规范」 | ✅ |
| 4 | `wf_config.yaml` 字段迁移由我负责 | 本轮已完成（含参数裁定） | ✅ |

> 本轮前置条件**全部落盘**。上一轮「片段未落盘」问题未复现。

---

## 1. 五项裁决落地

### B1 ✅ 授权修改 WFO 参数 —— 已完成

`configs/wf_config.yaml` 的 `walk_forward` 参数已按裁定修改：

| 参数 | 原值 | **新值** | 说明 |
|---|---|---|---|
| `start` | `2024-07-01` | **`2024-01-01`** | 对齐 IS_Train 起点 |
| `n_windows` | `6` | **`8`** | |
| `is_length_days` | `180` | **`150`** | |
| `oos_length_days` | `60` | **`30`** | |
| `step_days` | `60` | **`30`** | |
| `min_trades_is` | `30` | `30` | 未变（裁定值同前） |
| `min_trades_oos` | `10` | `10` | 未变（裁定值同前） |

**其他字段逐项核验「原样保留」**（对照 `data/splits/wf_config.yaml`）：

| 字段 | 值 | 核验 |
|---|---|---|
| `parameter_grid` | fast `[5,8,10,12,15,20]` × slow `[20,26,30,40,50,60]` | ✅ `[SAME]` |
| `require_fast_lt_slow` | `true` | ✅ `[SAME]` |
| `ranking` | sharpe / total_return / max_drawdown，ascending `[false,false,false]` | ✅ `[SAME]` |
| `wfe.denominator_min_abs_sharpe` | `0.1` | ✅ `[SAME]` |
| `symbol` | `BTC/USDT:USDT` | ✅ `[SAME]` |
| `timeframe` | `1h` | ✅ `[SAME]` |
| `init_cash` | `10000` | ✅ `[SAME]` |
| `costs` | fees `0.001` / slippage `0.0005` | ✅ `[SAME]` |
| `config_version` | `CONFIG-20260922-V01` | 新增（授权） |
| `refit_frequency` | `per_window` | 保留（B4：不读取） |
| `boundary_policy` | `strict` | 新增（非参数安全开关） |

**8/8 保留字段全部 `[SAME]`，0 差异。**

---

## 2. 8 窗完整区间表（纯日期推算 + 真实代码实测双重验证）

**IS_Train = `[2024-01-01, 2025-03-31)`（455 天）**

### rolling（`configs/wf_config.yaml` 的 `method`）

| 窗口 | IS 起点 | IS 终点 | OOS 起点 | OOS 终点 | IS 长 | OOS 长 | 越界检查 |
|---|---|---|---|---|---|---|---|
| WF_01 | 2024-01-01 | 2024-05-30 | 2024-05-30 | 2024-06-29 | 150 | 30 | ✅ OK |
| WF_02 | 2024-01-31 | 2024-06-29 | 2024-06-29 | 2024-07-29 | 150 | 30 | ✅ OK |
| WF_03 | 2024-03-01 | 2024-07-29 | 2024-07-29 | 2024-08-28 | 150 | 30 | ✅ OK |
| WF_04 | 2024-03-31 | 2024-08-28 | 2024-08-28 | 2024-09-27 | 150 | 30 | ✅ OK |
| WF_05 | 2024-04-30 | 2024-09-27 | 2024-09-27 | 2024-10-27 | 150 | 30 | ✅ OK |
| WF_06 | 2024-05-30 | 2024-10-27 | 2024-10-27 | 2024-11-26 | 150 | 30 | ✅ OK |
| WF_07 | 2024-06-29 | 2024-11-26 | 2024-11-26 | 2024-12-26 | 150 | 30 | ✅ OK |
| WF_08 | 2024-07-29 | 2024-12-26 | 2024-12-26 | **2025-01-25** | 150 | 30 | ✅ OK |

### expanding（`--method expanding`）

| 窗口 | IS 起点 | IS 终点 | OOS 起点 | OOS 终点 | IS 长 | 越界检查 |
|---|---|---|---|---|---|---|
| WF_01 | 2024-01-01 | 2024-05-30 | 2024-05-30 | 2024-06-29 | 150 | ✅ OK |
| WF_02 | 2024-01-01 | 2024-06-29 | 2024-06-29 | 2024-07-29 | 180 | ✅ OK |
| WF_03 | 2024-01-01 | 2024-07-29 | 2024-07-29 | 2024-08-28 | 210 | ✅ OK |
| WF_04 | 2024-01-01 | 2024-08-28 | 2024-08-28 | 2024-09-27 | 240 | ✅ OK |
| WF_05 | 2024-01-01 | 2024-09-27 | 2024-09-27 | 2024-10-27 | 270 | ✅ OK |
| WF_06 | 2024-01-01 | 2024-10-27 | 2024-10-27 | 2024-11-26 | 300 | ✅ OK |
| WF_07 | 2024-01-01 | 2024-11-26 | 2024-11-26 | 2024-12-26 | 330 | ✅ OK |
| WF_08 | 2024-01-01 | 2024-12-26 | 2024-12-26 | **2025-01-25** | 360 | ✅ OK |

### 裁定要求的 4 项验证 —— 全部通过

| 验证项 | 结果 |
|---|---|
| 每个 IS 区间长度 = 150 天 | ✅ rolling 全部 150 天（唯一值 `{150}`）；expanding 按设计递增（150→360） |
| 每个 OOS 区间长度 = 30 天 | ✅ 两种方法全部 30 天 |
| 最后一个窗口的 OOS 结束日 ≤ 2025-03-31 | ✅ **2025-01-25**，距边界还差 65 天 |
| 任何窗口不与 IS_Validate 或 OOS 重叠 | ✅ **重叠数 = 0** |

**补充验证**：OOS 窗口互不重叠 ✅；窗口 IS 与自身 OOS 无重叠 ✅；`status` 全 `OK` ✅

### 真实代码实测（非仅推算）

```
边界策略             : strict
IS_Train             : {'start': '2024-01-01T00:00:00+00:00', 'end': '2025-03-31T00:00:00+00:00'}
检查是否启用         : True
生成/保留/丢弃窗口   : 8 / 8 / 0
越界条目             : 0（全部窗口都在 IS_Train 内）
→ 退出码 0（此前旧参数为退出码 5）
```

**B1 阻断级冲突已解除。**

---

## 3. B2 ✅ timeframe 修改确认

| 文件 | 修改前 | **修改后** | 行号 |
|---|---|---|---|
| `configs/split_config.yaml` | `timeframe: "15m"` | **`timeframe: "1h"`** | 18 |
| `data/splits/wf_config.yaml` | `timeframe: "1h"` | `timeframe: "1h"` | 74 |

✅ 两处现已**一致为 `1h`**。

**只改了 `timeframe` 一处值**，其余字段未动。三段日期复测不变：

| 段 | 区间 | 天数 |
|---|---|---|
| IS_Train | `[2024-01-01, 2025-03-31)` | 455 |
| IS_Validate | `[2025-04-01, 2025-06-30)` | 90 |
| OOS 🔒 | `[2025-07-01, 2026-09-01)` | 427 |

---

## 4. B3 / B4 / B5 ✅ 保持现状（已确认）

- **B3**：`data/processed/{IS_Train,IS_Validate,OOS}/` 仅含 `segment_manifest.json` + `README.md`，**未生成任何 parquet**。`mode = LOGICAL_ONLY_NO_DATA_COPY` 保持。
- **B4**：`refit_frequency: per_window` 字段保留在 `configs/wf_config.yaml`，**代码不读取**，行为等价，未新增实现。
- **B5**：**未向 `results.tsv` 追加任何行**（本轮为参数裁定 + 验证，非实验执行）。

---

## 5. 零行为变更证明（更新版）

### 为什么需要「用旧参数」做对照

WFO 参数已按 B1 变更，**窗口数从 6 变 8 是预期的**——因为 `start`/`n_windows`/`is`/`oos`/`step` 全都改了，窗口结构必然不同。因此**不能**直接用新参数产物与迁移前归档比对来判断「引擎是否被改坏」。

**正确做法**：用**旧参数**（临时对照配置，不写入 `configs/`）跑一遍，与迁移前归档比对。这才能隔离出「迁移本身」的影响。

### 对照结果

命令：`walk_forward.py --wf <临时旧参数配置> --boundary-policy off`

| 产物 | 迁移前归档 sha256 | 本轮对照 sha256 | 结果 |
|---|---|---|---|
| `walk_forward_rolling_is_trials.csv` | `e49cc249b3729e08…` | `e49cc249b3729e08…` | ✅ **逐字节一致** |
| `walk_forward_rolling_windows.csv` | 24 列 × 6 行 | 25 列 × 6 行 | ✅ **24 个共有列逐格一致** |

`windows.csv` 列数差异：**新增 1 列 `wfe_status`**（Round 2 引入），原有 24 列数值零变化。

> **结论：迁移（读 configs/ 三层回退 + 三段支持 + 边界约束）未改变任何回测数值。**
> 唯一变化是新增的 `wfe_status` 列——这是 Round 2 已交付的功能，非本次迁移引入。

### 新参数下的结果可解释性

新参数 8 窗的 `is_bars` 全为 **3600**（= 150 天 × 24 bar/天），`oos_bars` 全为 **720**（= 30 × 24）——与 1h timeframe 完全吻合，无缺 bar、无错位。

WF_05 的 `wfe_status = UNSTABLE_DENOMINATOR`、`wfe = null`：因 `|IS Sharpe| = 0.083966 < 0.1`（阈值），**Round 2 的 WFE 分母保护在真实数据上正确触发**。

---

## 6. 三段边界与行数（不变）

配置来源：`configs/split_config.yaml`（`configs`），`config_version = CONFIG-20260922-V01`

| 段 | 时间区间（UTC 半开） | 天数 | 行号区间 | Bar 数 | 完整度 |
|---|---|---|---|---|---|
| **IS_Train** | `[2024-01-01, 2025-03-31)` | 455 | `[0, 10919]` | **10920** | 100.00% |
| **IS_Validate** | `[2025-04-01, 2025-06-30)` | 90 | `[10944, 13103]` | **2160** | 100.00% |
| **OOS** 🔒 | `[2025-07-01, 2026-09-01)` | 427 | `[13128, 23375]` | **10248** | 100.00% |

> 1h，BTC/USDT:USDT，RAW 总行数 23890。三段完整度均 100.00%。

**填空**：
- IS_Train：`2024-01-01` 至 `2025-03-31`，共 **10920** 行
- IS_Validate：`2025-04-01` 至 `2025-06-30`，共 **2160** 行
- OOS：`2025-07-01` 至 `2026-09-01`，共 **10248** 行

---

## 7. 向后兼容逻辑说明

### 7.1 配置来源回退（`utils.resolve_config_path`）

```
优先级：显式 --split/--wf  >  configs/  >  data/splits/
```

判据 `is_usable_config_file()` = **存在 且 是文件 且 size > 0 字节**。**0 字节视为「未填写」自动回退**（修复了上轮空文件导致 PIPELINE FAIL 的根因）。

显式路径不可用 → 直接报错（不静默回退）；两边都不可用 → `FileNotFoundError`。

**实测 4 条路径全部符合预期。**

### 7.2 字段名兼容（`utils.get_split_segment`）

```
is_train    <-  is_train | is
is_validate <-  is_validate | validate | is_val
oos         <-  oos
```

只映射键名，不改值、不改半开区间语义。旧两段配置实测兼容：`is` → `IS_Train`，布局标签 `TWO_WAY`。

### 7.3 新的 `boundary_policy`（非参数开关）

| 取值 | 行为 |
|---|---|
| `strict`（默认） | 越界 → 报错退出（码 5），不执行回测 |
| `trim` | 丢弃越界窗口；全越界 → 报错（码 6） |
| `off` | 不检查（对照旧行为用，报告显式标注 `检查是否启用: False`） |

可用 `--boundary-policy` 覆盖。**不参与任何参数选择 / 排序 / 阈值逻辑。**

---

## 8. 遗留问题清单

### 🟢 已解决
- ~~B1 WFO 越界（5/6 窗口）~~ → **已解除**，8 窗 0 越界
- ~~B2 `split_config.yaml` timeframe 不一致~~ → **已统一为 1h**
- ~~`configs/wf_config.yaml` 缺 9 字段~~ → **已补齐**

### 🟡 待观察（不阻断）
- **L1 OOS 样本量偏小**：30 天窗口下，多个窗口的 OOS 成交笔数 < `min_trades_oos=10`（WF_02 仅 6 笔、WF_06 仅 4 笔），引擎已正确打出 `[WARN] OOS 指标不可靠`。这是**设计取舍**：窗口变短（180→150、60→30）换来了 8 窗覆盖，代价是每窗样本量下降。**建议后续评估是否改用 `oos_length_days=45` 或提高 `step_days`。**
- **L2 WFE 均值失真风险**：新参数下 WFE 分布极偏（最小 `-3.57`，最大 `23.42`，均值 `3.34`，中位 `-0.0028`）。均值被 WF_06 的 23.42 严重拉动。**中位数比均值更能代表集中趋势。** 这是 WFO 短窗口的固有特性，非 bug。
- **L3 `IS->OOS 退化幅度 = 1.0607`**：IS Sharpe 均值 0.9944，OOS 均值 -0.0603。**OOS 表现接近 0 甚至略负**——符合「ENGINE TEST 双均线」的预期，不代表真实策略结论。

### 🔵 未接入（信息级）
- **L4 `configs/search_space.yaml` 仍未接入任何脚本**：`max_trials_total: 16`、`max_candidates: 3` 等值不生效。参数网格仍来自 `wf_config.yaml` 的 `parameter_grid`（35 组合）。这符合「不新增功能」约束。
- **L5 `refit_frequency` 仍无消费者**（B4 决议：保持现状）。
- **L6 `knowledge/configuration-protocol.md` 不存在**：任务书若引用该名，实指 `knowledge/quant-protocol.md` 附录 H。

### ⚪ 流程说明
- **`results.tsv` 未追加**（B5 决议）。本轮是参数裁定 + 结构验证，未产生正式实验结果。

---

## 9. 测试证据汇总

| # | 测试 | 命令 | 结果 |
|---|---|---|---|
| E1 | 语法编译 | `python -m py_compile …` | ✅ COMPILE OK |
| E2 | 内置自检 | `walk_forward.py --self-test` | ✅ **ALL PASS**（ranking 6 + WFE 6 + 窗口 7） |
| E3 | 8 窗推算（rolling） | 纯日期计算 | ✅ 8/8 OK |
| E4 | 8 窗推算（expanding） | 纯日期计算 | ✅ 8/8 OK |
| E5 | 重叠检查 | 与 IS_Validate / OOS / 自身 | ✅ **0 重叠** |
| E6 | **实跑 strict（rolling）** | `walk_forward.py` | ✅ **退出码 0**，越界 0，8 窗全评估 |
| E7 | **实跑 strict（expanding）** | `--method expanding` | ✅ 退出码 0，越界 0 |
| E8 | 结构断言 | 核对产物 CSV | ✅ IS=150d/3600bars，OOS=30d/720bars，全 `OK` |
| E9 | **零行为变更（旧参数对照）** | `--wf <旧参数> --boundary-policy off` | ✅ `is_trials.csv` **逐字节一致**；24 列逐格一致 |
| E10 | 隔离校验 | `verify_isolation.py` | ✅ rolling + expanding 各 6 项全 PASS |
| E11 | 三段边界复测 | `split_engine` / `parse_split_segments` | ✅ 455 / 90 / 427 天，未变 |
| E12 | RAW 完整性 | 8 文件哈希比对 manifest | ✅ **一致 8 / 改变 0** |
| E13 | DATA_VERSION | — | ✅ `c20c4abc…` **未变** |
| E14 | 字段保留核验 | 对照源 `wf_config` | ✅ 8/8 `[SAME]` |

### 最终文件哈希

| 文件 | sha256 |
|---|---|
| `configs/wf_config.yaml` | `1a7c6f166dacf90555d3b6b44a47353238ffbc533befaa616a99fc1bb5e5d6a2` |
| `configs/split_config.yaml` | `972d5280537f1ffc393f1eba7d25d30db60e59a42e3f6b378496db49bae255f8` |
| `configs/search_space.yaml` | `1bc55a8de63c5cc603f94e93cd676b8f8559a425fc2a5af036415b5f5b8625ec` |
| `scripts/quantlab/utils.py` | `938a4add63acdf12775f27769d6b2bfb91401c43cf48bc04882e5bd9a883a339` |
| `scripts/split_engine.py` | `b96875367cfba00f9d9084dbb888df98b395b76c555675d361e9cb256b492c56` |
| `scripts/walk_forward.py` | `de0d7b7bf936deb9d088f06666bfbdeed949bb21b25a9e648357ae6daef1eb4a` |

---

## 10. 声明

- ✅ **未读取 OOS 数据做参数选择**；OOS 仅用于参数锁定后的评估，泄漏审计 `False`
- ✅ **未修改 `configs/search_space.yaml` 的任何值**
- ✅ **未引入任何新策略**（仍只有 `MA_CROSSOVER_WFO`）
- ✅ **未修改任何回测逻辑 / 信号 / 指标 / 手续费 / 滑点**
- ✅ **RAW 未被触碰**（8/8 哈希一致），**DATA_VERSION 未变**
- ✅ **未发现新的阻断级冲突**
- ✅ `data/processed/OOS/segment_manifest.json` 含 `lock` 块（`OOS_LOCKED_DURING_RESEARCH`）

**当前状态：等待你审核。未进入端到端试运行。**
