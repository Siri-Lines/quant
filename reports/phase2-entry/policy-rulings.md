# Phase 1.5 收尾裁定记录（Q1–Q5）

| 字段 | 值 |
|---|---|
| 阶段 | `PHASE_1.5_RULING` → 向 Phase 2 移交 |
| 上游 | Phase 1.5 Infrastructure Closure（停机判定 `INFRASTRUCTURE_CLOSED`） |
| 本文件作用 | 记录 5 项未决事项的**裁定**与**执行动作**，作为 Phase 2 Entry Gate 的依据 |
| 执行边界 | 只做裁定与前置准备；**不实现**任何 Phase 2 模块；**不**新策略研究；**不**读 OOS 选参 |
| 冻结文件 | `configs/` · `data/` · `experiments/` · `svgresults.tsv` · `results.tsv` · 策略代码 —— 本阶段**均未修改** |

**裁定总览**

| 编号 | 事项 | 裁定 | 执行状态 |
|---|---|---|---|
| Q1 | 台账表头不一致（18 vs 8 vs 9 列） | **保留现有 18 列** | ✅ 已固化（本文 §1） |
| Q2 | WF_04/05/06 越界历史产物 | **保留历史 + 隔离证据资格** | ✅ sidecar manifest 已建立（§2） |
| Q3 | `statsmodels` / `deflated_sharpe` | statsmodels **就绪**；deflated_sharpe **`DEPENDENCY_BLOCKED`** | ✅ 已验证并记录（§3） |
| Q4 | VBT / Freqtrade 成本诊断 | **采用此前裁定，不再深挖** | ✅ 已固化（§4） |
| Q5 | `walk_forward.py` 静默 NaN | **改显式失败契约 + 硬约束 allow_nan=False** | ✅ 已修复并验证（§5） |

---

## 1. Q1 —— 台账表头

### 1.1 事实核对（先纠正一处命名歧义）

裁定原文把 18 列文件称作 `svgresults.tsv`。**实测本项目的实际布局是：**

| 文件 | 是否存在 | 列数 |
|---|---|---|
| `results.tsv`（项目根目录） | **存在**，5 行数据 | **18 列** |
| `svgresults.tsv` | **不存在**（Phase 1 基线即标 `missing: true`） | — |

即：**18 列的台账实体是 `results.tsv`**。本裁定的适用范围据此落到 `results.tsv`；
`svgresults.tsv` 保持「不存在」这一事实（且按裁定**不得**因此被创建或迁移）。

`results.tsv` 现有 18 列：

```
timestamp_utc  experiment_id  stage  engine  method  symbol  timeframe  data_version
config_hash  is_range  oos_range  n_windows  oos_sharpe_mean  wfe_mean
oos_positive_ratio  leakage_detected  status  notes
```

### 1.2 裁定

> **保留现有 18 列。**

**明确禁止：**

- ❌ 覆盖历史表头
- ❌ 重排历史列
- ❌ 删除历史列
- ❌ 为了匹配协议而强制迁移旧实验

**未来若需要新 schema，必须同时满足三条：**

1. **additive extension** —— 只允许**追加**列，不得改动/删除既有列；
2. **versioned schema** —— 新布局必须有显式版本号（与旧布局可区分、可判定）；
3. **backward-compatible projection** —— 必须提供从旧 18 列到新布局的**只读投影**，
   使历史行仍可被正确解读，而不是被重写。

> **历史实验不得被重写。** 任何「对齐协议」的动机都不构成改写历史记录的理由。

### 1.3 执行动作

- 本阶段**未触碰** `results.tsv`（sha256 与 Phase 1 冻结基线逐位一致，见 Gate §Data）。
- 裁定以本文件固化；未来 schema 变更须另开裁定并留下 versioned 迁移方案。
- 与协议 §12.1（9 列含 `dsr`）的冲突**不通过改写历史解决**，而是记录为「未批准的口径差异」。

---

## 2. Q2 —— WF_04 / WF_05 / WF_06 越界历史产物

### 2.1 问题定性

这是一条**数据治理**问题，不是计算错误。这 3 个窗口（两种方法各 3 个）生成于
**OOS 相位门建立之前**（产物 mtime `2026-09-22T18:45Z`；相位门于 Phase 1.5 才接线到
`utils.slice_range`）。因此：

- 它们是**历史真实计算结果** → 保留；
- 但其 OOS 区间与**已声明并上锁的 OOS 段** `[2025-07-01, 2026-09-01)` 相交
  → **不得作为当前 OOS evidence 使用**。

### 2.2 裁定

> **不删除、不修改原始数值、不重新解释为有效 OOS、不进入当前 OOS evidence aggregation；
> 在报告中明确标记 `HISTORICAL_OOS_BOUNDARY_VIOLATION`。**

最终要求：**历史结果保留，但证据资格被明确隔离。**

### 2.3 表达方式的选择（为什么是 sidecar 而不是改 Status 字段）

裁定允许「如果当前产物 schema 支持状态字段，可以增加状态」。实测：

- 窗口产物**确有** `status` 列（滚动/扩张窗口 CSV 与 JSON 中均有，当前取值均为 `OK`）；
- **但**把 `OK` 改写成其它值需要**改写历史 CSV/JSON** → 会**破坏 immutable evidence**
  （原始产物必须逐字节可复现、可核对）。

因此按裁定给出的优先级，采用 **sidecar metadata / evidence eligibility manifest**：

| 项 | 值 |
|---|---|
| manifest | `reports/evidence-eligibility/historical_oos_boundary_violations.json` |
| 生成器 | `reports/evidence-eligibility/build_oos_eligibility_manifest.py` |
| 违反项数量 | **6**（rolling × {WF_04, WF_05, WF_06} + expanding × {WF_04, WF_05, WF_06}） |
| 原产物字节改动 | **0** |
| 校验测试 | `tests/integration/test_historical_oos_eligibility.py`（6 项） |

> 为什么落在 `reports/` 而不是产物旁边：`experiments/` 与 `data/` 在本阶段处于**冻结**
> 状态，未经授权不得写入。sidecar 因此落在 `reports/evidence-eligibility/`，
> 并通过登记**原产物 sha256** 保证「关联性」不因位置变化而丢失。

### 2.4 越界明细（实测，半开区间 `[start, end)`）

被锁 OOS 段：`[2025-07-01T00:00:00+00:00, 2026-09-01T00:00:00+00:00)`（`read_allowed_research_phase = false`）

| 方法 | 窗口 | 产物内 status | 窗口 OOS 区间 | 与锁段相交 | 相交天数 | 完全落在锁段内 |
|---|---|---|---|---|---|---|
| rolling | WF_04 | `OK` | `[2025-06-26, 2025-08-25)` | ✅ | 55.0 | 否（跨越锁段起点） |
| rolling | WF_05 | `OK` | `[2025-08-25, 2025-10-24)` | ✅ | 60.0 | **是** |
| rolling | WF_06 | `OK` | `[2025-10-24, 2025-12-23)` | ✅ | 60.0 | **是** |
| expanding | WF_04 | `OK` | `[2025-06-26, 2025-08-25)` | ✅ | 55.0 | 否 |
| expanding | WF_05 | `OK` | `[2025-08-25, 2025-10-24)` | ✅ | 60.0 | **是** |
| expanding | WF_06 | `OK` | `[2025-10-24, 2025-12-23)` | ✅ | 60.0 | **是** |

（窗口 WF_01–WF_03 的 OOS 均结束于 `2025-06-26` 之前，未越界。）

**证据资格：**

```json
{
  "classification": "HISTORICAL_OOS_BOUNDARY_VIOLATION",
  "oos_evidence_eligible": false,
  "eligible_as": ["historical_engine_record_only"],
  "generated_before_gate": true
}
```

即：这 6 个窗口**只能**被引用为「历史引擎记录」，**不能**被引用为 OOS 证据；
任何以它们为基础的 WFE / OOS 结论都必须降级或重跑。

### 2.5 独立复核

`tests/integration/test_historical_oos_eligibility.py` 不读 manifest 的结论，而是：

1. **独立重算**相交关系（只用 windows.csv + `segment_declared_range("OOS")`），与 manifest 比对；
2. 断言 manifest 登记的原产物 sha256 **同时**等于当前哈希与 Phase 1 冻结基线哈希
   （既证明原文件未改，也证明清单未过期）；
3. 断言越界窗口在产物内的 `status` 仍为 `OK`（证明未改写 schema 状态字段）。

---

## 3. Q3 —— `statsmodels` / `deflated_sharpe`

### 3.1 做了什么 / 没做什么

**做了**：在量化环境 `vbt/.venv` 中安装依赖，并做导入 + 版本 + **语义**验证；
产出环境记录 `reports/phase2-entry/dependency-check.json`（生成器 `check_dependencies.py`）。

**没做**（严格遵守裁定）：
- 未计算任何策略的 DSR；
- 未读取任何策略数据；
- **未**因为装依赖而开始策略研究；
- **未**自行替换成未经批准的 DSR 实现。

### 3.2 环境信息

| 项 | 值 |
|---|---|
| Python | **3.13.13**（CPython） |
| 可执行文件 | `D:\Project\quant\vbt\.venv\Scripts\python.exe` |
| 环境 | `vbt/.venv`（量化环境；与 `freqtrade/.venv` **刻意分开**） |
| 包管理器 | `uv pip install` |
| 安装来源 | **PyPI**（经 uv 解析；本次未设代理环境变量） |
| 平台 | Windows-11-10.0.26200 |

### 3.3 `statsmodels` —— **READY**

| 字段 | 值 |
|---|---|
| package name | `statsmodels` |
| version | **0.15.0** |
| summary | Statistical computations and models for Python |
| requires-python | `>=3.10` |
| 关键依赖 | `numpy<3,>=1.23.5` · `scipy!=1.9.2,>=1.8` · `pandas!=2.1.0,>=1.4` · `patsy>=0.5.6` |
| `import statsmodels` | ✅ 成功，`__version__ = 0.15.0` |
| 随行安装 | `formulaic==1.2.2` · `interface-meta==2.0.1` · `patsy==1.0.3` · `wrapt==2.4.1` |

### 3.4 `deflated_sharpe` —— **`DEPENDENCY_BLOCKED`**

| 字段 | 值 |
|---|---|
| package name（PyPI） | `deflated-sharpe` |
| import 名 | `deflated_sharpe` |
| version | **0.1.0** |
| summary | Deflated Sharpe Ratio and statistical gates for quantitative strategy validation |
| author | Mnemox AI `<dev@mnemox.ai>` |
| home | `https://github.com/mnemox-ai/deflated-sharpe` |
| 依赖 | 仅可选 `scipy>=1.10`（**不依赖 statsmodels**） |
| `import deflated_sharpe` | ✅ 成功（模块可导入） |
| 判定 | ❌ **实现不符合预期 → `DEPENDENCY_BLOCKED`** |

**包名存在、可导入，但实现不是文献定义的 DSR。** 三条实测证据：

**证据 1 —— 返回值不是概率。** 文献（Bailey & López de Prado）中 DSR 是 `[0,1]` 的
**概率**（CDF 值）。本包返回的是 **z 统计量**（可与 0 比较的标准化差值），另给一个 p 值。
其 docstring 亦写明「DSR > 0 means the strategy likely has real alpha」，与概率语义冲突。
把返回值的第一个分量当 DSR 消费会**系统性误读**。

实测：

| observed_sr | num_trials | num_obs | 返回第 1 分量 | 返回第 2 分量(p) | 第 1 分量 ∈ [0,1] |
|---|---|---|---|---|---|
| 1.5 | 1000 | 2000 | **43.868513** | 0.0 | ❌ |
| 0.5 | 10 | 500 | 见记录 | 见记录 | ❌ |
| 2.0 | 5000 | 10000 | 见记录 | 见记录 | ❌ |

**证据 2 —— 单位不自洽，同一策略结论会翻转。** docstring 声明 `observed_sr` 为**年化**
Sharpe；但其内部阈值 `sr_max = e_max * sqrt(1/(num_obs - 1))` 的量纲是**逐 bar**。
于是同一策略（1h，年化因子 8760，N=1000 trials，T=2000 bars，年化 SR=1.5）：

| 传入口径 | 返回第 1 分量 | p 值 | 结论 |
|---|---|---|---|
| 年化 SR = 1.5 | **+43.87** | 0.0000 | 「极度显著」 |
| 逐 bar SR = 1.5/√8760 ≈ 0.01603 | **−2.40** | 0.9918 | 「不显著」 |

**同一策略、同一数据，仅因口径解释不同，结论相反**（`conclusion_flips = true`）。

**证据 3 —— 期望最大 Sharpe 未使用试验间离散度。** 文献中
`SR* = sqrt(Var(SR_n)) · E[max Z]`，其中 `Var(SR_n)` 是**各次试验 Sharpe 的横截面离散度**。
本实现完全没有该项，改用 `sqrt(1/(T-1))` 作为尺度。含义是隐含假设「所有试验的真实 SR 为 0
且其样本离散纯属估计噪声」；这与「按试验历史对多重检验做惩罚」的用途相悖 ——
对一个真正做过大量异质试验的项目，惩罚会被系统性低估。

**附带观察（不在判定依据内）**：该包同时导出 `RegimeDecayDetector`、`RegimeDetectorConfig`、
`benjamini_hochberg`、`min_backtest_length`、`gates` 等与 DSR 无关的能力，
是一个「多能力打包」而非聚焦、可审计的 DSR 参考实现（其 `RegimeDecayDetector`
还与 Phase 2 的 P7 Regime Analysis 职责重叠，会带来口径来源的混淆）。

### 3.5 处置（严格按裁定）

> **不自行替换成未经批准的 DSR 实现。** 因此：

- ❌ 未安装任何替代 DSR 库；
- ❌ 未自行实现 DSR 公式；
- ✅ 报告 **`DEPENDENCY_BLOCKED`**，交由用户裁定路线（见 Gate §Statistical prerequisites 与 §阻断项）。

**给裁定者的三条可选路线**（本文件不替用户选择）：
1. 批准**自研** DSR（按 Bailey & López de Prado 定义，附公式推导 + 对账测试）；
2. 指定并批准**另一个**库；
3. 把 P6 降级为 `NOT PERFORMED`（Phase 2 明确不输出 DSR）。

---

## 4. Q4 —— VBT / Freqtrade 成本诊断

### 4.1 裁定

> 采用此前裁定：**不再深挖 `funding_rate` / `mark price` 差异。**

两引擎**不是**要求指标逐位一致。正确关系是：

```
VectorBT      →  Statistical Research Engine
Freqtrade     →  Execution / Engineering Validation
```

**只要求：**

1. 信号逻辑**基本一致**；
2. Freqtrade 可以**正确加载策略**；
3. **execution / risk control** 可以工作。

**不要求**：`Sharpe_VBT == Sharpe_Freqtrade`、`MDD_VBT == MDD_Freqtrade`、
`Return_VBT == Return_Freqtrade`。

### 4.2 逐条核验

| 要求 | 实测 | 证据 |
|---|---|---|
| ① 信号逻辑基本一致 | ✅ | 研究侧 `walk_forward.py::sma/build_signals` 与工程侧 `DoubleMAStrategy` 同为双均线交叉；已知差异根因已在成本诊断中定位并归档 |
| ② FT 可正确加载策略 | ✅ | `freqtrade list-strategies --config user_data/config.json` → `DoubleMAStrategy` **Status = OK**；配置校验通过；`Freqtrade Version: freqtrade 2026.8`（Python 3.13.13 / CCXT 4.5.76） |
| ③ execution / risk control 可工作 | ✅ | `user_data/config.json`：`max_open_trades=3`、`stake_amount=unlimited`、`tradable_balance_ratio=0.99`、`trading_mode=futures`、`margin_mode=isolated`、entry/exit pricing 含 orderbook 深度检查；且存在 2 个成功回测产物（`user_data/backtest_results/backtest-result-2026-09-22_*.zip`） |

### 4.3 台账处置

> **本次成本诊断不补录到台账**，因为它不是一次正式 strategy trial。**报告保留即可。**

- 成本诊断的完整记录**保留**在 `reports/PIPELINE_SMOKE_TEST_REPORT_v2.md`
  （根因 A：Freqtrade 2026.8 无 `exchange.options.slippage` 支持 → 回测零滑点；
  根因 B：futures 缺 `funding_rate` / `mark price`；以及 30 根 warmup 差异）。
- `results.tsv` **未新增任何行**（sha256 与 Phase 1 基线逐位一致）。

### 4.4 ⚠️ 需要用户裁定的一处既存事实（不擅自处理）

`results.tsv` **已经存在**一行与成本诊断相关的历史记录：

```
EXP-20260922-06-smoke | vectorbt_vs_freqtrade | DoubleMA_12_26_FIXED | PIPELINE_OK
```

它是 **2026-09-22 记录的历史行**，早于本次裁定。按「台账不得被改写 / 不得删除历史行」
的既有纪律（与本裁定 Q1 一致），**未予删除或修改**。

> **待裁定**：这一既存历史行是「保留并标注为非正式 trial」，还是「在后续 schema 版本中
> 以 additive 方式标注 `trial_kind=ENGINE_DIAGNOSTIC`」？本阶段**只报告、不动作**。

---

## 5. Q5 —— `walk_forward.py` 静默 NaN

### 5.1 现状核实（不凭记忆）

先实测，结论比「计划中」更细：

| 位置 | 实测状态 |
|---|---|
| `run_backtest` 的异常分支 | **已是** `None` + `metric_status` + `failed_metrics`（Phase 1 已改），**不是** NaN |
| 正式结果 JSON 的写出 | ❌ 用 `utils.write_json`（**允许** NaN → 可能静默写盘） |
| 聚合层 | ❌ 用 `np.nanmean / np.nanmedian / np.nanmin / np.nanmax` —— 语义是「**静默忽略**非有限值」 |
| `contracts.validate_input` | ❌ 用 `float("nan")` 作控制流哨兵（全项目唯一被构造出的 NaN；且导致重复报错） |
| 自检夹具 `_selftest_ranking` | 用 `float("nan")` 作**测试输入**（验证 NaN 在排序中排最后）—— 保留，非生产路径 |

### 5.2 裁定要求的落地

> 任何指标失败不得 `float("nan")` 然后静默写入正式结果。
> 必须 `value = null` + `status` + `reason`。
> 并且 `json.dump(..., allow_nan=False)` 继续作为**硬约束**。
> **成功路径必须保持数值逐位兼容；失败路径才允许行为改变。**

### 5.3 实施（三处）

1. **写盘硬约束**
   `scripts/walk_forward.py`：正式结果 JSON 由 `utils.write_json` 改为
   **`utils.write_json_strict`**（`allow_nan=False`；遇 NaN/±inf **抛 `NonFiniteJSONError`
   且不落盘**，fail-closed）。对有限值其输出字节与 `write_json` **完全相同**
   （同 `indent` / `ensure_ascii` / encoder），故成功路径不变。

2. **聚合层去「静默吞」**
   新增 `_finite_values(values) -> (list[float], n_excluded)`：显式过滤非有限值并
   **报告被排除的数量**；替换全部 `np.nan*` 聚合。非零即写入 `warnings`
   （**仅失败路径产生行为差异**，成功路径零变化）。
   数值兼容性已实测：全有限输入下 `np.mean` 与 `np.nanmean`（及 median/min/max）
   在 float64 下**逐位相同**（长度 1..257 抽样验证）。

3. **移除 NaN 哨兵（NR-8 关闭）**
   `scripts/quantlab/evaluation/contracts.py::validate_input`：
   `sc = float("nan")` → 显式 `sc: float | None` 分支。控制流靠「是否解析成功」表达。
   副作用修正：非数值 `starting_capital` 原本会被记**两次**错，现在恰好 **1 次**。

### 5.4 验证证据

**（a）成功路径逐位兼容 —— 已实测，`PASS`**

`reports/evaluation/regression/refresh_q5_compat.py` →
`reports/evaluation/regression/q5/q5_success_path_compat.json`

| 产物 | 结果 |
|---|---|
| 4 个 CSV（rolling/expanding × windows/is_trials） | **逐字节相同** |
| JSON 叶子路径数（两种方法） | pre 306 = post 306 |
| 新增键 / 删除键 | **0 / 0** |
| 除时间戳外的值变化 | **0** |
| 唯一差异 | `$.generated_at`、`$.env.generated_at`（时间戳） |

**（b）新增契约测试** `tests/unit/test_no_silent_nan_contract.py`（**9 项**）：

| 用例 | 断言 |
|---|---|
| A | `scripts/` 生产代码**不得**出现 NaN 字面量构造（AST 扫描；剥离注释/文档字符串；排除 `_selftest_*` 夹具） |
| B | 正式结果 JSON 必须走 `write_json_strict`；不得再对正式结果调用非严格 `write_json` |
| C | `_finite_values` 过滤**且计数**（不许静默丢弃） |
| D | 新聚合与 `nan*` 在有限输入下**逐位相同** |
| E | `write_json_strict` fail-closed（抛异常且不留文件）；`write_json` 保持旧行为 |
| F | `validate_input` 无 NaN 哨兵，且非数值输入**恰好报 1 次**错 |
| G×2 | 真实 `--smoke` 运行的正式 JSON **零 NaN 令牌**（`json.loads(parse_constant=...)` 严格解析 + 令牌扫描） |
| H | Q5 兼容性证据必须存在且为 `PASS`（防证据腐烂） |

**（c）回归套件 —— 全绿，且总数上升**

| 套件 | Phase 1.5 关闭时 | 本次（Q5 后） |
|---|---|---|
| unit | 180 | **189** |
| integration | 85 | **96** |
| regression | 31 | **34** |
| acceptance | 33 | **33** |
| **合计** | **329** | **352** |

> 增量来源：`tests/unit/test_no_silent_nan_contract.py`（+9）、
> `tests/integration/test_historical_oos_eligibility.py`（+6）、
> `tests/integration/test_phase2_entry_gate_consistency.py`（+5）、
> regression 漂移校验补入 2 个文件（+2）与「清单内文件哈希强制校验」（+1）。
> 实测 `352 tests / 0 failures / 0 errors / 0 skipped`。

> 其中 regression 的 +2 来自把 `scripts/walk_forward.py` 与 `scripts/quantlab/utils.py`
> 补入「声明漂移校验」参数化列表 —— 这两个文件此前虽在 `phase15_changed_files.json`
> 中被声明，却**不在**校验列表里，其 `sha256_after` 从未被实际强制（声明形同虚设）。
> 补入后「声明之外的漂移会被抓住」才真正生效。

**（d）A/B 回归** —— 重跑后仍为 **`PASS`**（契约 `rtol=atol=1e-12`；精确字段违规 0；
新增键仅 Phase 1.5 声明项）。

### 5.5 变更登记

`reports/evaluation/phase15_changed_files.json` 已更新（**不覆盖** Phase 1 基线）：

| 文件 | sha256_before | sha256_after | 备注 |
|---|---|---|---|
| `scripts/walk_forward.py` | `de0d7b7b…`（= Phase 1 基线） | `f2b31b8b…` | 追加 `reason_q5`；保留 P0 阶段的 `sha256_after_p0 = bd532351…` |
| `scripts/quantlab/evaluation/contracts.py` | `29a82c71…`（**重建值**） | `bcf72988…` | 不在 Phase 1 基线内；`before` 由「反向还原唯一一处 Q5 改动」重建，重建后全文哈希与还原方法互验一致 |

---

## 6. 本阶段未修改清单（自查，逐条为实测）

| 对象 | 状态 | 核查方式 |
|---|---|---|
| `results.tsv` | 未改 | sha256 = Phase 1 基线 |
| `configs/split_config.yaml` | 未改 | sha256 = Phase 1 基线 |
| `configs/wf_config.yaml` | 未改 | sha256 = Phase 1 基线 |
| `configs/search_space.yaml` | 未改 | sha256 = Phase 1 基线 |
| `data/manifests/manifest.json` | 未改 | sha256 = Phase 1 基线 |
| `data/processed/*/segment_manifest.json` | 未改 | sha256 = Phase 1 基线 |
| `experiments/`（6 个产物） | 未改 | 6 个 sha256 = Phase 1 基线 |
| `svgresults.tsv` | 仍未创建 | 基线标记 `missing: true`，当前仍不存在 |
| 策略代码 | 未改 | `test_A20_strategy_code_unchanged` 绿 |
| OOS 数据 | 未读 | 相位门默认 `RESEARCH`；无选参行为 |

---

*本文件为 Q1–Q5 的裁定与执行记录。Gate Check 结果见 `reports/phase2-entry-gate.md`。*
