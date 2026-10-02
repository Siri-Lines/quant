# Phase 2 Overall Gate Check / Dependency Review

| 字段 | 值 |
|---|---|
| 报告 ID | `PHASE2-GATE-REVIEW-1.0.0` |
| 生成时间（UTC） | 2026-09-24T04:45:00+00:00 |
| 授权 | 《Phase 2 总体 Gate Check —— 只读审查，禁止实施》 |
| 性质 | **只读架构与依赖审查** |
| 最终状态 | **`PHASE2_GATE_REVIEWED`** |
| 期间写入的文件 | **本文件 1 个**（授权 §十七 要求交付的第 1 项）。未修改源码 / config / 协议 / 实验 / 数据 |

## 0. 只读纪律声明

本次审查**未**执行：修改任何源码、修改任何 config、修改 `search_space.yaml`、修改 `svgresults.tsv`、
修改 `experiments/`、修改 `data/`、修改历史实验、修改 OOS 边界、创建 Trial Ledger 生产记录、
运行正式策略研究、运行新的生产 WFO、接入 DSR、实施 P2–P10、安装新 Python 包、自行修复任何发现的问题。

本次**允许并使用**的手段：读取源码 / 协议 / knowledge / 现有报告、静态依赖分析、读取型测试检查、
构建依赖图、数据流检查、契约检查、**无持久化副作用**的只读探针（日期推算、CSV/JSON 读取、`ast`/`grep` 扫描）。

所有发现**只登记，不修复**。

---

## 1. 结论摘要（Headline）

本次审查发现 **6 项 P0 级（必须先裁定/解决）**、**10 项 P1 级**、**7 项 P2 级** 事项。
其中三项是**结构性**的，会改变「Phase 2 应该做什么」这一问题的答案：

### H-1 ⚠️ **Phase 2 至今从未评估过真正的 OOS 段，也从未评估过 IS_Validate**

`configs/wf_config.yaml` 的窗口参数（`start=2024-01-01`、`is_length=150d`、`oos_length=30d`、
`step=30d`、`n_windows=8`）推算出的 8 个窗口，其 **train 与 test 区间全部落在 `IS_Train`
（2024-01-01 → 2025-03-31）之内**，最晚的 test 区间结束于 **2025-01-25**。

> 推论：P4 的 `oos_sharpe` 是 **IS_Train 内部滚动留出（internal rolling holdout）**，
> 不是项目的 locked OOS 段；P4 的 WFE 度量的是 **样本内留出效率**，**不可读作 OOS 泛化能力**。
> 同时 **`IS_Validate`（2025-04-01 → 2025-06-30）从未被任何生产链路读取**。

这解释了为什么 P4 在 `access.RESEARCH` 相位下仍能通过 OOS 门（`NO_LOCKED_SEGMENT` 放行），
也把「P3 OOS 单次评估」从一个可选项变成**唯一会触及真 OOS 的组件**。

### H-2 ⚠️ **`P1…P10` 在任何协议文本中都不存在，且两份报告给出了互相矛盾的编号映射**

- `knowledge/quant-protocol.md`：`P1`–`P10` **零命中**；`Phase`/`Phase 2` **零命中**。
- `knowledge/strategy-evaluation.md` 等其余 5 个 knowledge 文件：`P[0-9]+` **零匹配**。
- 因此 **P1–P10 没有协议定义**，其含义完全由 `reports/` 承载——而 `reports/` 内部有**两套冲突编号**（见 §2）。

> 这在形式上使「实现 P5」这样的授权**不可执行**：无法确定 P5 指 Monte Carlo 还是 Multiple Testing。

### H-3 ⚠️ **DSR 的 `N`（Trial Count）存在 6 倍口径歧义，必须裁定**

同一个 `TrialLedger.counts()` 同时暴露两个都可自称权威的计数：

| 口径 | 来源 | 历史实测值 |
|---|---|---|
| `executed_trials`（逐窗累计行数） | `trials.py:239` `len(df)` | **210** |
| `n_param_hashes`（去重参数组合） | `trials.py:243` | **35** |

`experiments/walk_forward_rolling_is_trials.csv` 实测：`accumulated_rows=210`、`windows=6`、
每窗 **35** 个组合、去重 **35** 个组合 ⇒ 差异恰好 = 窗口数 **6 倍**。
协议 §13.1 的表述（「25 个参数组合就是 25 次 trials」，`quant-protocol.md:1718`）支持**去重口径**，
而 `reports/dsr-design.md:230-234` 选定的是**累计口径**。二者不可同时成立。

### H-4 **OOS 门的残余旁路缺一个被引用的守卫测试**

`scripts/quantlab/access.py:37` 与 `:306` 两处声明：残余旁路由
`tests/integration/test_no_bypass_paths.py` 的**结构性检查**约束。
**该文件不存在**，全仓无其它引用。→ 生产代码书写的安全声明**缺少可验证依据**。

### H-5 **`configs/search_space.yaml` 是死配置，且与生效参数网格互相矛盾**

- 无任何 `.py` 读取它（仅两个测试把它当"不该改动的冻结文件"校验 sha256）。
- 它声明的网格 `fast_period[8,12,16,20] × slow_period[24,32,40,50]` = **16 组**
  （与自述 `max_trials_total: 16` 自洽）；
- 而真正被消费的 `configs/wf_config.yaml:parameter_grid` = `fast_window[6值] × slow_window[6值]` = **36 组**（有效 35）。
- → **P7 Parameter Stability 的 search space 来源在事实上未定**（两个互斥候选，一个是死配置）。

### H-6 **三条协议强制要求没有归属阶段（orphan requirements）**

`strategy-evaluation.md` 要求、且被 §4.2/§4.3 tier 强制，但在**两套 P 编号里都没有对应项**：

| 协议条款 | 要求内容 | 被哪个 tier 强制 |
|---|---|---|
| §28 Transaction Cost Sensitivity（`strategy-evaluation.md:876`） | Base / Higher / Severe cost 三档 | MAJOR_CANDIDATE（§4.2:200） |
| §30 Equity Curve Analysis（`:930`） | equity/drawdown 曲线、rolling Sharpe/return/vol | FINAL_CANDIDATE（§4.3:223） |
| §31 Strategy Complexity（`:954`） | 复杂度评估 | §4 通用 |
| §15 IS/Validation/OOS 三段对比（`:458`） | IS_Train / IS_Validate / OOS 对比 | OPTIONAL 起（§4.1:168） |
| §32 Failure Conditions（`:977`） | 9 类失败条件清单 | §4.2:201 "Failure Mode Analysis" |

---

## 2. 命名前提：P 编号冲突（必须先裁定）

**标签纪律**：本节只报告冲突，**不替用户选择**。后续章节为可读性，一律以
**能力名**（如 `Monte Carlo`、`Parameter Stability`）为主键，并在括号内标注两套编号。

### 冲突双方

**口径 α —— `reports/phase2-entry-gate.md`（门禁报告）**

| P | 能力 | 引证 |
|---|---|---|
| P2 | **Monte Carlo** | `phase2-entry-gate.md:80`「Monte Carlo … 属 Phase 2 的 **P2 交付物**」 |
| P3 | **Parameter Stability** | `:82`「parameter stability … 属 Phase 2 的 **P3 交付物**」 |
| P5 | **Multiple Testing** | `:118`「P5 Multiple Testing、P6 DSR」 |
| P6 | **DSR** | `:81`「DSR … 属 Phase 2 的 **P6 前置**」、`:118` |
| P7 | **Regime** | `:128-129`「P7（Regime）… 不依赖被阻断的 DSR 依赖」 |
| P8 | Stress | `:129` |
| P9 | Concentration | `:129` |
| P10 | Risk of Ruin | `:129` |

**口径 β —— `phase2-p1-performance-audit.md` / `phase2-p4-walk-forward-audit.md`（P1/P4 审计）**

> `phase2-p1-performance-audit.md:28`
> ``P2 Risk`、`P3 OOS/Generalization`、`P4 Walk-Forward 增强`、`P5 Monte Carlo`、`P6 Multiple Testing`、`P7 Parameter Stability`、`P8 Regime`、`P9 Stress`、`P10 Concentration/Risk of Ruin`、`Autonomous Discovery` — **全部零实现**。`

> `phase2-p4-walk-forward-audit.md:279`
> `- 未实现：P2 Risk / P3 OOS 单次评估 / P5 Monte Carlo / P6 Multiple Testing /`
> `  P7 参数稳定性 / P8 Regime / P9 Stress / P10 Concentration·RiskOfRuin（全部保持 `NOT_PERFORMED`）。`

### 差异矩阵

| P | 口径 α（门禁） | 口径 β（P1/P4 审计） | 用户本轮任务书 | 是否冲突 |
|---|---|---|---|---|
| P1 | Performance | Performance | Performance | 一致 |
| **P2** | **Monte Carlo** | **Risk** | Risk / Single Evaluation | **冲突** |
| **P3** | **Parameter Stability** | **OOS 单次评估** | OOS Single Evaluation | **冲突** |
| P4 | Walk-Forward | Walk-Forward | Walk-Forward | 一致 |
| **P5** | **Multiple Testing** | **Monte Carlo** | Monte Carlo | **冲突** |
| **P6** | **DSR** | **Multiple Testing** | Multiple Testing / DSR | **冲突** |
| **P7** | **Regime** | **Parameter Stability** | Parameter Stability | **冲突** |
| P8 | Stress | Regime | Regime | 冲突（α:P8=Stress / β:P8=Regime） |
| P9 | Concentration | Stress | Stress | 冲突 |
| P10 | Risk of Ruin | Concentration/Risk of Ruin | Concentration / Risk of Ruin | 冲突 |

> **`CONFLICT`（CF-1，P0）**：P2/P3/P5/P6/P7/P8/P9 的所指在 α 与 β 下**互相矛盾**。
> 用户本轮任务书采用的是 **β**（P2=Risk、P3=OOS Single、P5=MC、P6=MT/DSR、P7=ParamStability）。
> 本报告后续一律以 **β 为主**，并在括号内标注 α 对照，**但不视为对冲突的裁定**。
> **`USER_DECISION_REQUIRED`**：以哪套为准、是否废弃另一套、`phase2-entry-gate.md` 是否需要标注为过期口径。

### 附带冲突：`C` 标签复用

`phase2-p4-precheck-conflict-report.md` 的 `C1–C7`（C1=`evaluation_tier` 词汇表、C2=ReasonCode 缺口、
C3=两谓词、C4=CAGR、C5=wfe 字段、C6=`engine.py`、C7=命名）与
`phase2-p4-walk-forward-audit.md:263-265` 的「收尾裁定 C1/C2/C3」（C1=`window_boundary_reason`、
C2=`oos_integrity_status` 枚举、C3=两谓词）**是两套不同标签**。同一字母指向不同事项。
→ `CONFLICT`（CF-2，P2，仅影响可读性，不影响正确性）。

---

## 3. Phase 2 依赖 DAG（按能力，非编号）

### 3.1 节点与依赖

```text
                                ┌──────────────────────────────────────────┐
   [外部输入]                    │  Evaluation Tier 声明（§4）               │
   ├── Data Pool (RAW parquet)   │  ← 是「哪些节点为必需」的选择器          │
   ├── Split Config (段边界)      │     不是数据依赖                          │
   └── WF Config (窗口/成本)      └──────────────────────────────────────────┘
                │                                    │ (scope 选择)
                ▼                                    │
   ┌────────────────────────┐                        │
   │  OOS Gate  (access.py) │◄── segment_manifest ───┤
   └────────────┬───────────┘    (read_allowed_* )   │
                │ (唯一时间过滤入口 slice_range)        │
                ▼                                    │
   ┌────────────────────────────────────────────┐    │
   │  Metrics Authority (evaluation/metrics.py)  │    │
   │  —— 段无关纯函数库；不 import vectorbt       │    │
   └───┬──────────┬──────────┬──────────┬────────┘    │
       │          │          │          │             │
       ▼          ▼          ▼          ▼             ▼
   ┌────────┐ ┌────────┐ ┌────────┐ ┌──────────────────────────┐
   │ P1     │ │ P2     │ │ P3     │ │ P4 Walk-Forward  [DONE]   │
   │Perf    │ │Risk    │ │OOS 单次 │ │ IS_Train 内滚动留出        │
   └───┬────┘ └───┬────┘ └───┬────┘ └────┬────────────────┬────┘
       │          │          │           │                │
       │   (7/11 §14 项已由 P1 引擎产出)  │                ▼
       │          │          │           │      ┌───────────────────┐
       │          │          │           └─────►│ Trial Ledger      │
       │          │          │                  │(experiments/       │
       │          │          │                  │ trial_ledger.tsv)  │
       │          │          │                  │ 唯一写入者:P4      │
       │          │          │                  └────────┬──────────┘
       │          │          │                           │
       │          │          │        ┌──────────────────┴────────────┐
       │          │          │        ▼                               ▼
       │          │          │  ┌───────────────────┐      ┌────────────────────┐
       │          │          │  │ Multiple Testing  │      │ (参数组合尝试)      │
       │          │          │  │ (P6β / P5α)       │      │  计数语义未定 ◄── P0│
       │          │          │  └─────────┬─────────┘      └────────────────────┘
       │          │          │            ▼
       │          │          │  ┌───────────────────┐
       │          │          │  │ DSR               │
       │          │          │  │ (P6 DSR; 算法READY)│
       │          │          │  └───────────────────┘
       │          │          │
       │          └──────────┴───────────┐
       │                                 ▼
       │                    ┌─────────────────────────┐
       │                    │ Monte Carlo  (P5β/P2α)   │◄── 需 returns/trades 序列
       │                    │  method-declared (§17)   │
       │                    └───────────┬─────────────┘
       │                                ▼
       │                    ┌─────────────────────────┐
       │                    │ Risk of Ruin (P10 之一)   │◄── 需结果分布（未文档化）
       │                    └─────────────────────────┘
       │
       ├──────────► ┌─────────────────────────────┐
       │            │ Parameter Stability (P7β/P3α) │◄── search space 来源未定 ◄── P0
       │            └─────────────────────────────┘
       │
       ├──────────► ┌─────────────────────────────┐
       │            │ Regime (P8β / P7α)           │◄── regime 定义/标注法未定义
       │            └─────────────────────────────┘
       │
       ├──────────► ┌─────────────────────────────┐
       │            │ Stress (P9β / P8α)           │◄── 需重跑引擎(cost/exec 扰动)
       │            └─────────────────────────────┘
       │
       └──────────► ┌─────────────────────────────┐
                    │ Concentration (P10 之一)      │◄── 需 trade 表（basis 未定）
                    └─────────────────────────────┘

   全部 ────────► ┌─────────────────────────────┐
                 │ Extended Evidence Gate (§39) │  ← 17 项，进入 Dry-run 前
                 │ Final Evidence Assessment(§26协议)│
                 │ Report Generator (§43)        │
                 └─────────────────────────────┘
```

### 3.2 依赖类型定义（本报告采用）

| 类型 | 判据 |
|---|---|
| **hard** | 缺少该前置，本节点**无法产出**其定义输出（不可能以"降级"方式继续） |
| **soft** | 缺少该前置，可产出但结果需标注降级/不完整 |
| **optional** | 仅在"适用时"（协议用词 where applicable / where relevant）才需要 |
| **reporting-only** | 只消费他人输出用于呈现，**无反向数据流**，不构成依赖 |

**判定纪律声明**：本节**不为"看起来相关"建立依赖**。每一条 hard 依赖都附协议或代码依据；
凡无依据者一律标 `UNKNOWN` 或 `INFERRED`（并说明推理链）。

### 3.3 节点表

| 节点 | prerequisites | inputs | outputs | consumers | blocking_dependencies |
|---|---|---|---|---|---|
| **OOS Gate** (`access.py`) | Split Config；`data/processed/*/segment_manifest.json` | 时间区间对象（`utils.TimeRange`） | 放行/拒绝判定 + 内存内 decision 记录 | 一切经 `utils.slice_range` 的读取 | **无**（已 `INFRASTRUCTURE_CLOSED`） |
| **Metrics Authority** (`evaluation/metrics.py`) | 无（纯函数） | `EvaluationInput`（returns + trades + starting_capital） | 25 项指标（17 契约 + 8 支撑） | P1 / P2 / P3 / P4 / P5 / P10 / DSR | **无** |
| **Projection** (`projection.py`) | Metrics Authority | `EvaluationInput` | WFO 字段映射（5 键 + `cagr`） | P4 | 无 |
| **Evaluation Engine** (`engine.py`) | Contracts；Metrics Authority | `EvaluationContext` | 全量 payload（含 `statistical.dsr_status` 声明） | **无生产消费者** | **生产零调用**（见 §13.4） |
| **P1 Performance** | Metrics Authority | 段收益/交易序列 | 25 项指标/段 | P2（soft）、P3（hard）、P4（hard）、P5（hard）、P10（hard） | 无 |
| **P2 Risk** | P1（**soft**：§14 的 11 项中 **7 项已由 P1 引擎产出**） | 同 P1 | §14 余下 4 项（Concentration / Liquidity / Leverage / Risk of Ruin） | 报告层 | **交付边界未定义**（P0，见 §4.2） |
| **P3 OOS 单次评估** | OOS Gate（**hard**）+ 参数冻结（**hard，未被强制**）+ **IS_Validate 通过（hard，从未执行）** | locked OOS 段收益/交易 | 一次性的 OOS 评估 | 报告层 / DSR（UNKNOWN） | **前置条件链未满足**（P0，见 §6） |
| **P4 Walk-Forward** | Data+Split+Gate（hard）；Metrics Authority（hard）；Projection（hard）；Trial Ledger（hard） | IS_Train 内滚动窗口 | 逐窗契约 + WFA 聚合 + WFE | 报告层；Trial Ledger | 无（已 `P4_READY`） |
| **Trial Ledger** (`trials.py`) | 无 | `TrialRecord` | `experiments/trial_ledger.tsv`（30 列） | Multiple Testing（hard）、DSR（hard） | **文件不存在；`N` 语义未定**（P0，见 §10） |
| **Monte Carlo** (P5β/P2α) | 回溯引擎 + 交易/收益序列（hard）；成本处理（hard）；seed（hard） | §17 声明的重采样对象 | §17 的 11 项分位/概率 + §18 的 9 项可复现项 | P10 RoR（**INFERRED**）、报告层 | **重采样单元与 `trade_basis` 冲突**（§7） |
| **Parameter Stability** (P7β/P3α) | **search space 定义（hard，未定）**；回溯重跑能力（hard） | selected params + 邻域 | §19/§20 结论 + `PARAMETER_INSTABILITY` | 报告层 | **search space 权威源未定**（P0，见 §8） |
| **Multiple Testing** (P6β/P5α) | **Trial Count 语义（hard）** | `N` | 多重检验上下文 | DSR（hard） | 同 Trial Ledger |
| **DSR** | Multiple Testing（hard，协议 §13 流程）；`N`；Sharpe；`T`；skew/kurt；`AF` | `DSRInput` 5 必填 + 2 可选 | 概率 + 中间量 + 近似声明 | 报告层 | **`N` 口径未定**（P0）；算法本身 `DSR_READY` |
| **Regime** (P8β/P7α) | Metrics Authority（hard）；**regime 定义与标注法（未定义）** | 按 regime 切分的收益 | §26 的 5 类结论 | 报告层 | **定义权威缺失**（P1，见 §9.1） |
| **Stress** (P9β/P8α) | **回溯引擎重跑能力（hard）**；成本模型（hard） | §27 的 9 类扰动 | 生存性结论 + `UNREALISTIC_EXECUTION` | 报告层 | 成本模型不含 funding（§13.3） |
| **Concentration** (P10 之一) | Metrics Authority（hard）；**trade 表 basis（未定）** | 逐笔贡献 / equity 曲线 | §29 的 8 项贡献指标 | 报告层 | `trade_basis` 双口径（§13.3） |
| **Risk of Ruin** (P10 之一) | **统计输入未定义** | §14 的 5 个相关性条件 | UNKNOWN | 报告层 | **算法与输入均未定义**（P1） |
| **Extended Evidence Gate** (§39) | 全部上述节点 | 17 项检查结论 | PASS/WARNING/FAIL/INSUFFICIENT | Dry-run 放行 | 依赖被依赖项 |

---

## 4. P2–P10 依赖矩阵（12 属性）

> 说明：`IS`/`OOS`/`WFO` 列表示"该组件**自身**是否需要读取该段"。凡协议未写明的，列 `UNKNOWN` 并注明。
> **不得**把"它可能被用于选择"当成"它依赖 OOS"。

| 能力（β 编号／α 编号） | 1 目标 | 2 输入 | 3 输出 | 4 评价对象 | 5 统计假设 | 6 读 IS | 7 读 OOS | 8 读 WFO | 9 需 Trial Count | 10 需 DSR | 11 需 MC | 12 影响 acceptance |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| **Performance**（P1／P1） | 计算核心绩效指标 | 段收益/交易序列 | 25 项指标 | **段** | 无（描述性） | 是（caller 决定段） | **UNKNOWN**（引擎段无关） | 否 | 否 | 否 | 否 | 是（§38 最小集、§4.1 起必需） |
| **Risk**（P2／—） | 风险评估 | 同 P1 | §14 共 11 项 | **段** | 无 | 是 | **UNKNOWN** | 否 | 否 | 否 | 否（除 RoR） | 是（§14） |
| **OOS 单次评估**（P3／—） | 对冻结候选做**唯一一次** OOS 评估 | **locked OOS 段** | OOS 绩效 | **候选** | 无（描述性） | 否（按定义只读 OOS） | **是——READ_ONLY_FROZEN** | 否 | 否 | **UNKNOWN** | 否 | 是（§15、§35 第 2/3 级） |
| **Walk-Forward**（P4／P4）✅ | 逐窗 IS 寻优→锁参→留出评估→WFE | IS_Train 内窗口 | 逐窗契约+聚合+WFE | **窗 / 实验** | 无（描述性） | **是** | **否（实测：留出全在 IS_Train 内）** | 自产 | 是（写账本） | 否 | 否 | 是（§4.2/§4.3 必需、§38） |
| **Monte Carlo**（P5／P2） | 重采样稳健性 | §17 声明的方法对应对象 | §17 的 11 项 | **候选** | **重采样假设（方法自声明）** | 适用时是 | **UNKNOWN**（§17/§18 未提 OOS） | 否（未文档化） | **UNKNOWN**（模拟是否算 trial 未定义） | 否 | — | 是（§4.2 必需、§39 Tail Risk） |
| **Multiple Testing**（P6／P5） | 计入选择效应 | `N`（假设/策略/参数组合数） | 选择调整上下文 | **实验** | **多重检验** | UNKNOWN | UNKNOWN | UNKNOWN | **是（hard）** | 否（其为 DSR 前置） | 否 | 是（§23、§4.2） |
| **DSR**（P6／P6） | 选择调整后的 Sharpe 可信度 | `observed_sharpe`,`N`,`T`,`skew`,`kurt`,`AF` | 概率 + 中间量 | **UNKNOWN**（candidate/experiment 未定义） | **非正态 + 多重检验 + 样本长度** | 设计示例 = `IS_Train` | **UNKNOWN**（设计文档未提） | 设计文档未提 | **是（hard）** | — | 否 | **UNKNOWN**（无文档） |
| **Parameter Stability**（P7／P3） | 是否依赖狭窄最优组合 | selected params + ±20% 邻域 | §19 区域结论、§20 阈值结论 | **候选 / 参数区域** | 无（描述性，但 §20 给出阈值启发式） | 适用时是 | **UNKNOWN** | **UNKNOWN** | **UNKNOWN**（扰动是否算 trial） | 否（§19/§20 未提） | 否（§19/§20 未提） | 是（§4.2 必需、`PARAMETER_INSTABILITY`） |
| **Regime**（P8／P7） | 跨市场状态表现 | regime 切分后的收益 | §26 的 5 类结论 | **regime 切片** | 无（描述性） | 适用时是 | **UNKNOWN** | 否 | UNKNOWN | 否 | 否 | 是（§4.3 必需、`EXTREME_REGIME_DEPENDENCE`） |
| **Stress**（P9／P8） | 执行条件恶化下的生存性 | 扰动后的回测结果 | 生存性结论 | **候选 × 场景** | 无（情景分析） | UNKNOWN | UNKNOWN | 否 | **UNKNOWN**（场景是否算 trial） | 否 | 否（§27 未提） | 是（§4.3 必需、`UNREALISTIC_EXECUTION`） |
| **Concentration**（P10／P9） | 表现集中度 | 逐笔贡献 / 时间切片 | §29 的 8 项 | **trade / 时间 / regime / 参数区** | 无（描述性） | 适用时是 | UNKNOWN | 否 | UNKNOWN | 否 | 否 | 是（§4.3 必需） |
| **Risk of Ruin**（P10／P10） | 破产风险 | **UNKNOWN**（§14 只给适用条件，无算法） | UNKNOWN | 候选 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | **UNKNOWN**（依赖关系未文档化） | 是（§14 列为风险项） |

---

## 5. DSR 接线位置分析

### 5.1 现有文档对"接线位置"的表述（逐字）

> `reports/dsr-design.md:516`
> `| **不接线** | DSR **不进入** `evaluate_segment` / 段级 rollup —— 接线属 Phase 2 P6，须另行授权 | 范围纪律 |`

> `reports/dsr-design.md:554`
> `- DSR 接入段级评估 / WFO 聚合 / 任何生产链路 —— P6 范围，另行授权；`

> `reports/dsr-implementation-audit.md:174`
> `DSR 接入段级评估（P6 属 Phase 2，须另行授权）。验收门`

**`CONFLICT`（CF-3）**：设计文档说的 "P6"，在 α 口径下 P6=DSR、在 β 口径下 P6=Multiple Testing。
唯一**无歧义**的表述是"接入**段级评估 / WFO 聚合**生产线——需另行授权"。

### 5.2 四个候选位置的对比

| 方案 | 内容 | dependency reason | 需要的额外输入 | 主要风险 | 结论 |
|---|---|---|---|---|---|
| **A** | P6 单独接入 | 无依据支持"能跳过 P1/P4"——DSR 需要 `observed_sharpe`，而契约示例取自 `metrics.sharpe(segment=IS_Train)`（`dsr-design.md:319`），即需 P1 产出 | P1 的 Sharpe | 若在 P1 之前接线，Sharpe 无权威来源 | **不成立**（缺 P1 依赖） |
| **B** | `P1 → P4 → P6` | P4 产出逐窗 IS/OOS Sharpe，可为段级/窗级 DSR 提供观测与 `T`；Trial Ledger 由 P4 写入 → `N` 可追溯 | P4 的逐窗产物 + Trial Ledger | 若在窗级接线，`N` 口径（35 vs 210）直接决定结果 | **可成立**（与本项目现状最贴合：P4 已产出账本行） |
| **C** | `P1 → P4 → P6 → 最终 Evaluation` | 同上，并把 DSR 作为 §35 Evidence Hierarchy 的"Statistical Validity"层输入 | 同上 + 最终评估装配 | 若最终评估已冻结，追加 DSR 属于"评价栈扩容"，须显式授权 | **可成立**（与 §35 证据层级一致） |
| **D** | 其他：先做 Multiple Testing 的 `N` 治理，再接 DSR | 协议 §13 把 DSR 置于 mutiple-testing 语境之内（`quant-protocol.md:1680-1683` `Raw Sharpe → Multiple-testing context → DSR result → Interpretation`） | 先裁定 `N` 语义 | 若无 `N` 治理，B/C 都建在未定义量上 | **推荐作为 B/C 的**前置**，非替代** |

**`USER_DECISION_REQUIRED`**：不选择。仅提示：**A 缺依据**；B/C 均可，差别在于是否纳入最终评估装配；
D 是 B/C 的前置条件（因为 `N` 未裁定）。

### 5.3 逐项回答任务书 §三 的检查清单

| 检查项 | 结论 | 依据 |
|---|---|---|
| **required inputs** | `observed_sharpe`、`trial_count`、`sample_size`、`skewness`、`kurtosis`、`return_frequency`（必填）+ `annualization_factor`、`expected_max_sharpe`（可选） | `reports/dsr-design.md:317-326`；代码 `dsr.py` 的 `DSRInput` |
| **data provenance** | Sharpe←`metrics.sharpe`；`N`←`trial_ledger.tsv`；`T`←`metrics.sharpe` 的 `n_observations`；skew/kurt←`dsr.population_moments()`（ddof=0，规范）；`AF`←`contracts.resolve_annualization` | `dsr-design.md:319-326`, `:188-223` |
| **trial_count 来源** | **唯一权威来源** = `experiments/trial_ledger.tsv`，经 `TrialLedger.counts(experiment_id)["executed_trials"]` | `dsr-design.md:233-234` |
| **Sharpe 来源** | 逐 bar 简单收益、`SR = mean/std(ddof=1)`；与 `metrics.sharpe` 同口径（VBT 对账偏差 7.1e-14） | `dsr-design.md:188-190` |
| **T 来源** | 参与估计的**非空逐 bar 观测数**（非交易日数、非年数） | `dsr-design.md:195-196`, `:199-200` |
| **AF 来源** | `contracts.resolve_annualization` / `utils.annualization_factor`，`YEAR_DAYS=365`（1h→8760、4h→2190、1D→365） | `dsr-design.md:191-194` |
| **OOS 是否参与 DSR** | **`UNKNOWN`** —— `dsr-design.md` 全文未提 OOS 是否参与；唯一线索是 `observed_sharpe` 的规范 source 示例用 `segment=IS_Train`（`:319`），但**未据此排除 OOS** | 无文档 |
| **candidate-level 还是 experiment-level** | **`UNKNOWN`** —— 两份 DSR 文档均**未使用** "candidate-level"/"experiment-level" 术语 | 无文档 |
| **是否需要 WFA aggregate** | 设计文档范围内**不需要**（WFO 聚合接入被明确列为不做）。但若采用方案 C（纳入最终装配）则需要，**具体形态未定义** | `dsr-design.md:516`, `:554` |
| **是否影响 strategy acceptance** | **`UNKNOWN`** —— 两份 DSR 文档均未提及。间接证据：§4.2 把 DSR 列为 MAJOR_CANDIDATE 的 **Required**（`strategy-evaluation.md:199`）→ **在 tier 意义上影响**；但"DSR 低到什么程度算不通过"**无任何阈值**（协议不提供绩效阈值） | `strategy-evaluation.md:199`；无阈值条款 |

### 5.4 ⚠️ 核心问题：DSR 的 `N` 究竟统计什么

任务书要求"不能假设参数组合数 / 已选策略数 / successful trials / WFO windows 中的任何一个就是 Trial Count"。
实测结果是：**当前项目里存在两个都可自称权威、且互相矛盾的口径，并且没有第三方权威裁决。**

| 候选口径 | 项目内证据 | 历史实测值 | 支持它的文本 | 反对它的文本 |
|---|---|---|---|---|
| **① 去重参数组合数** | `trials.py:243` `n_param_hashes`（注释明言"用于去重与**有效独立试验数**估计"） | **35** | 协议 `quant-protocol.md:1718`「25 个参数组合就是 25 次 trials，不是 1 次」 | — |
| **② 逐窗累计尝试数** | `trials.py:239` `executed_trials = len(df)`；`walk_forward.py` 的 `build_trial_records` 每个 (窗口, 组合) 写一行、`trial_id=f"{run_id}/{window_id}/{fast}x{slow}"` | **210** | `dsr-design.md:230-234`「N = 已尝试的 trial 总数（含全部状态）… 搜索 001..500 选中 500 ⇒ N = 500」；`dsr-implementation-audit.md:83-84` 同 | 协议 §13.1 的组合数表述；§24 要求区分 `configured/executed/valid/selected`（本口径等于把 executed 直接当 N） |
| ③ 已选策略数 | — | 1 | **无任何文本支持** | — |
| ④ successful trials | `counts()["by_status"]["COMPLETED"]` | 未测定 | **无文本支持**；§24 明确"Unsuccessful, rejected, or failed trials must not be silently excluded"（`:757`） | 明确被排除 |
| ⑤ WFO windows | `_windows.csv` 行数 | 6 | **无文本支持**；窗口是行的属性（`window_id`），不是行的主体 | — |

**量化差异**：`experiments/walk_forward_rolling_is_trials.csv` 实测 `accumulated_rows=210`、
`windows=6`、每窗 **35** 组合、去重 **35** 组合 ⇒ **②/① = 6.0 = 窗口数**。
即：**同一份历史研究，DSR 的 `N` 取 35 还是 210，相差 6 倍**，而 DSR 是 `N` 的单调函数
（`N` 越大 → `E[max z]` 越大 → DSR 越低）。

> **`CONFLICT`（CF-4，P0）+ `USER_DECISION_REQUIRED`**：
> 1. `N` 取 ①（35，去重组合）还是 ②（210，逐窗累计）还是第三种定义？
> 2. 若取 ②，是否承认"同一组参数在不同窗口被反复搜索"构成多次独立假设？（统计上这会高估选择压力）
> 3. 若取 ①，`counts()` 的 `executed_trials` 与 `n_param_hashes` 哪个是 DSR 的官方输入？（当前 `dsr-design.md` 指定的是 `executed_trials`）
> 4. 历史实验（账本建立前）的 `N` **永久为 `UNKNOWN`**（`phase2-entry-gate.md:118`、`trials.py:290`）
>    ⇒ **任何对既有 WFO 产物的 DSR 都是不可计算的**，除非用户另行裁定。

---

## 6. P2 / P3 / P4 关系（含重大发现）

### 6.1 ⚠️ 发现：P4 的"OOS"不是项目的 locked OOS 段

`configs/wf_config.yaml:23-33` 的窗口参数（`start=2024-01-01`、`is_length_days=150`、
`oos_length_days=30`、`step_days=30`、`n_windows=8`）推算：

```text
WF_01 IS 2024-01-01 → 2024-05-30 | TEST 2024-05-30 → 2024-06-29
WF_02 IS 2024-01-31 → 2024-06-29 | TEST 2024-06-29 → 2024-07-29
WF_03 IS 2024-03-01 → 2024-07-29 | TEST 2024-07-29 → 2024-08-28
WF_04 IS 2024-03-31 → 2024-08-28 | TEST 2024-08-28 → 2024-09-27
WF_05 IS 2024-04-30 → 2024-09-27 | TEST 2024-09-27 → 2024-10-27
WF_06 IS 2024-05-30 → 2024-10-27 | TEST 2024-10-27 → 2024-11-26
WF_07 IS 2024-06-29 → 2024-11-26 | TEST 2024-11-26 → 2024-12-26
WF_08 IS 2024-07-29 → 2024-12-26 | TEST 2024-12-26 → 2025-01-25

IS_Train     : 2024-01-01 → 2025-03-31 (不含)
IS_Validate  : 2025-04-01 → 2025-06-30 (不含)
locked OOS   : 2025-07-01 → 2026-09-01 (不含)
```

**全部 8 个窗口的 train 与 test 区间都落在 `IS_Train` 之内**（最晚 test 结束 2025-01-25）。

交叉验证：`experiments/walk_forward_rolling_windows.csv` 的实测区间来自旧配置（`start=2024-07-01`、
6 窗），其中 `WF_03` 的 test = `2025-04-27 → 2025-06-26`（落在 `IS_Validate`）、
`WF_04/05/06` 的 test 越过 `2025-07-01`（触及 locked OOS）。这解释了历史侧车
`reports/evidence-eligibility/historical_oos_boundary_violations.json` 的裁定
（`WF_04/05/06` = `VIOLATION`，`WF_02/03` 仅边界不合法而未触及 locked OOS）。

### 6.2 由此得到的语义结论

| 概念 | 实际含义 | 证据 |
|---|---|---|
| P4 的 `oos_sharpe` / `oos_*` | **IS_Train 内部滚动留出**的绩效 | §6.1 推算 + `walk_forward_rolling_windows.csv` 实测 |
| P4 的 WFE | **样本内留出效率**（in-sample holdout efficiency），**不可读作 OOS 泛化** | §6.1；`WFE_DEFINITION = "oos_sharpe / is_sharpe"`（`wfa.py:170`）中的 `oos` 指窗内留出 |
| P4 为何在 `RESEARCH` 相位通过 OOS 门 | 窗口不相交 locked 段 ⇒ `NO_LOCKED_SEGMENT` 放行 | `access.py` 判定序 + P4 实测 `oos_boundary_violations=[]` |
| **locked OOS 段是否被读过** | **从未**（427 天 / 10248 bars 全部未用） | `configs/split_config.yaml:11-13`；`data/processed/OOS/segment_manifest.json` |
| `IS_Validate` 是否被读过 | **从未**（90 天 / 2160 bars 全部未用） | §6.1 推算；生产链路无任何段评估调用（见 §13.4） |
| 协议 §15 三段对比（`:472`） | **在生产链路中从未执行** | 同上 |

### 6.3 关系的最终判定

对任务书给出的三种假设逐一检验：

| 假设 | 是否有数据依赖支持 | 判定 |
|---|---|---|
| `P2 → P3 → P4`（链式） | **否**。P2(Risk) 不产出任何被 P3 消费的量（Risk 是段级聚合，OOS 评估的输入是 OOS 段序列）；P3 不产出任何被 P4 消费的量（P4 自行完成逐窗留出评估，不读取 P3 结果） | **不成立** |
| `P1 → {P2, P3, P4}`（扇出） | **是**。P1 的 `metrics.py` 是**段无关纯函数库**，被 P2/P3/P4 同样消费；三者互不消费对方输出 | **成立** |
| `P1 → P3 → P4 → P2` | **否**。把 Risk 放在最后意味着 P2 依赖 P4 产物，但 §14 的风险指标是**段级**的，与 WFO 窗口无关；且其中 7 项已由 P1 引擎产出 | **不成立** |

**成立的表述（按实现而非文档推导）**：

```text
P1 Performance  ──作为库──┬──► P2 Risk            （§14 11 项中 7 项已由 P1 引擎产出）
   (段无关纯函数)          ├──► P3 OOS 单次评估     （唯一触及 locked OOS 的组件）
                          └──► P4 Walk-Forward      （IS_Train 内滚动留出；已完成）
```

**额外的结构性事实**：`P3 ⊄ P4`，也**`P4 ⊄ P3`** —— 二者的数据域**不相交**：
P4 只吃 `IS_Train`，P3 只吃 locked `OOS`。因此 P3 **不可被 P4 替代**（这是 H-1 的直接推论）。

**唯一的串行建议（是排序偏好，不是数据依赖）**：先做 P4（已有），再做 P3 —— 因为
`data/processed/OOS/segment_manifest.json` 的 `unlock_condition` 写明
"仅在参数冻结并通过 IS_Validate 后，方可读取一次做终局评估"，即 **OOS 只读一次**，
应当留到候选冻结之后再消费。

> **`CONFLICT`（CF-5，P0）**：`P2 Risk` 与 `P3 OOS 单次评估` 在**任何协议/knowledge 文本中都没有定义**
> （`P[0-9]+` 在 `knowledge/` 全目录零命中）。
> `P3 "OOS 单次评估"` 仅作为描述性短语出现在 `phase2-p4-precheck-conflict-report.md:85`
> （描述 P4 逐窗流程"IS 寻优 → 锁参 → OOS 单次评估 → WFE"）与
> `phase2-p4-walk-forward-audit.md:279`（未做清单）。
> 故上述判定是**从已实现的 P4 流水线与 P1 指标清单反推**的，**不是从规范推导**的
> → `USER_DECISION_REQUIRED`：确认 P2/P3 的交付边界，或正式承认二者为"边界未定义"。

### 6.4 P2 Risk 的重叠量化

`strategy-evaluation.md` §14（`:428-452`）列出的 11 项风险与 P1 引擎已实现的指标对比：

| §14 项 | P1 引擎是否已实现 | 依据 |
|---|---|---|
| Maximum Drawdown | ✅ `max_drawdown` | `metrics.py:91` |
| Drawdown Duration | ✅ `max_drawdown_duration` | `metrics.py:92` |
| Recovery Time | ✅ `recovery_time` | `metrics.py:93` |
| Volatility | ✅ `volatility` | `metrics.py:88` |
| Downside Volatility | ✅ `downside_deviation`（支撑指标） | `metrics.py:109` |
| Worst Period | ✅ `worst_period_return`（支撑指标） | `metrics.py:115` |
| Tail Losses | ⚠️ 部分（`worst_period_return` 只是最差单期） | `metrics.py:115` |
| Concentration Risk | ❌ 未实现 | — |
| Liquidity Risk | ❌ 未实现 | — |
| Leverage Risk | ❌ 未实现 | — |
| Risk of Ruin | ❌ 未实现 | — |

⇒ **§14 的 11 项中 7 项（含部分项意义上 6 项完整 + 1 项部分）已由 P1 引擎产出**；
真正未实现的 4 项中，**Concentration 与 Risk of Ruin 在 β 口径下被指派给 P10**
（此时 P2 只剩 Liquidity / Leverage 两项，而协议 §21 Capacity and Liquidity 又单独存在）。
→ **P2 的增量交付边界与 P1、P10 双向重叠，且无规范依据可判**
→ `CONFLICT`（CF-6，P0，与 CF-5 同源）。

---

## 7. Monte Carlo（P5β / P2α）依赖

### 7.1 作用于哪一种对象

协议 §17（`strategy-evaluation.md:519-547`）给出的**受支持方法论清单**：

```text
Trade Resampling
Return Resampling
Block Bootstrap
Residual Resampling
Position-Level Resampling
```

| 任务书问的对象 | 协议是否有定义 | 判定 |
|---|---|---|
| **trade-level MC** | ✅ `Trade Resampling` + `Position-Level Resampling` | **有定义** |
| **return-level MC** | ✅ `Return Resampling` + `Block Bootstrap` + `Residual Resampling` | **有定义** |
| **equity-level MC** | ❌ **清单中没有 equity/equity-curve 级别的重采样方法** | **协议未定义** → `UNKNOWN` |

⇒ 结论：协议把对象**交由方法声明决定**（"The exact method used must be documented"，`:531`），
不是单一对象。equity-level MC **在当前协议中不存在**。
→ `USER_DECISION_REQUIRED`：是否要把 equity-level 纳入（属协议扩张，须显式授权）。

### 7.2 输入来自 P1 还是 P2

协议**未声明**。但 §18 要求的可复现字段（`:551-563`）给出了强约束：

> `Input Sample Definition` / `Transaction Cost Treatment` / `Position / Exposure Treatment`

这三项必须是"回测产出的序列 + 已知成本处理"。项目内满足该契约的唯一入口是
`EvaluationInput`（returns + trades + starting_capital，`contracts.py:332-360`），
由 `metrics.py` 消费。⇒ **`INFERRED`（非文档化）**：MC 的输入与 P1 的输入是同一契约，
**来自 P1 层，而非 P2**。P2 不产出被 MC 消费的任何量。

### 7.3 逐项回答

| 检查项 | 结论 | 依据 |
|---|---|---|
| 是否需要 **closed trades** | **`UNKNOWN`/冲突**：§17 的 `Trade Resampling` 需要一个"trade"定义，而项目内部存在**两个并存口径**——生产 `trade_count`/`win_rate` 用 **positions**（`projection.py:65-75` 映射为 `trade_count(positions)`/`win_rate(positions)`），而 `profit_factor` 恒为 **closed** 口径（`profit_factor` 无 `trade_basis` 字段） | `projection.py:65-75`；`PROJECTION` 映射注 `(positions)` |
| 是否需要 **open trades** | **`UNKNOWN`**（协议与代码均无 open/closed 区分字段；`quant-protocol.md` 中 `closed trades`/`open trades` **零命中**） | 协议零命中 |
| 是否需要 **fees/slippage** | **是（hard）**：§18 强制声明 `Transaction Cost Treatment`；配置有 `fees: 0.001` / `slippage: 0.0005`（`configs/wf_config.yaml`） | `strategy-evaluation.md:561`；`wf_config.yaml` |
| 是否需要 **starting_capital** | **条件性（conditional）**：equity 级重建才需要；因 equity-level MC 未定义，故不构成无条件依赖。注意项目已有 `MISSING_STARTING_CAPITAL` 失败码 ⇒ 引擎层面确需 | `metrics.py`/`ReasonCode`；协议中 `starting_capital` **零命中** |
| 是否需要 **OOS** | **`UNKNOWN`**：§17/§18 完全未提 OOS。§16 只禁止把 OOS 用于**选择**，不禁止用于评估 | 协议零提及 |
| 是否需要 **WFA** | **`UNKNOWN`**：§17/§18 未提。**未文档化**⇒按本报告纪律**不建立依赖** | — |
| **输出哪些指标** | §17 的 11 项：Median/5/25/75/95 pct CAGR、Median/5/95 pct MDD、`Probability of Loss`、`Probability of Exceeding Historical MDD`、`Probability of Negative Final Return`（`:535-545`）。**百分位约定必须文档化** | `strategy-evaluation.md:535-547` |
| **是否影响最终 acceptance** | **是**：§4.2 把 Monte Carlo 列为 MAJOR_CANDIDATE 的 **Required**（`:193`）；§38 最小评估集包含 MC（`:1171`）；§39 Extended Evidence Gate 含 Tail Risk | `strategy-evaluation.md:193`, `:1171` |
| **模拟是否计入 Trial Count** | **`UNKNOWN`** —— §23 只提"hypotheses / strategies / parameter combinations"，未提 simulation。**若计入，`N` 将随模拟次数爆炸，DSR 立即失去意义** | `strategy-evaluation.md:720` |

---

## 8. Parameter Stability（P7β / P3α）依赖

| 检查项 | 结论 | 依据 |
|---|---|---|
| **search space 从哪里来** | **`CONFLICT`（P0）**：两个互斥候选并存 —— ① `configs/search_space.yaml`（**死配置**，声明 16 组网格）；② `configs/wf_config.yaml:parameter_grid`（**生效**，36 组网格、有效 35）。二者数值不同 | 见 H-5 与 §13.5 |
| **谁定义 search space** | 人（用户）。协议 §49 Human-Controlled Research Configuration（`strategy-evaluation.md:1598`）+ 协议附录 H.1 规定 `configs/search_space.yaml` 的职责字段（`quant-protocol.md:3146` 起，含 `max_trials_total`/`max_candidates`） | 同上 |
| **Agent 是否可以修改 search space** | **不可以**。`autonomous-discovery.md:63-82` 明文禁止 `increase search space solely because the initial search failed`；附录 I.3 禁止"减少 Trial Count"（`quant-protocol.md:3614`） | 逐字见引证 |
| **参数组合是否全部进入 Trial Ledger** | **文档要求"是"**（`autonomous-discovery.md:210-233` 要求 trial count 含 parameter variants / 失败试验；协议 §13.1 "必须记录…Number of failed experiments"）。**但实现未验证**：`experiments/trial_ledger.tsv` **不存在**，且 `counts()["configured_trials"]` 因引用不存在的列 `expected_configured` 而**恒为 `None`**（死分支，`trials.py:236-238`） | 见 §10.4 |
| **stability 是否基于 IS** | **`UNKNOWN`**：§19 只说"from the selected parameter value"，未说在哪个段度量；selected value 来自 IS 寻优 | `strategy-evaluation.md:585-591` |
| **是否允许使用 OOS** | **`UNKNOWN`**：§19/§20 未提段。§16 只禁止 OOS 用于**选择**；参数稳定性**评价**本身不构成选择，但**若不稳定结论反过来改选参数即构成污染** | `strategy-evaluation.md:500-507`, `:581-642` |
| **WFO 参数是否进入 stability** | **`UNKNOWN`**：§19/§20 未提 WFO。P4 每窗各选一组参数 ⇒ "selected parameter" 在 WFO 下**不是单一值** ⇒ 语义未定义 | — |
| **是否需要 Monte Carlo** | **否（无文档依赖）**：§19/§20 未提 MC。§20 的 "Sharpe degradation ≤ 30%" 需要"扰动后重跑引擎"，属**回溯重跑能力**依赖，不是 MC 依赖 | `strategy-evaluation.md:619-642` |
| **是否与 DSR 存在统计依赖** | **`UNKNOWN` 且高风险**：若每个扰动实验计入 Trial Count，则 P7 **直接改变 P6/DSR 的 `N`**。§19/§20 未回答"扰动是否算 trial" | 与 §7.3 同一类未决问题 |

**协议给出的阈值（只抄录，不新造）**：默认邻域 ±20%（`:585-591`，`default heuristic`）；
默认鲁棒性阈值 `Sharpe degradation ≤ 30%`（`:623-625`，`default heuristic rather than an absolute universal law`）；
替代阈值须满足 4 条（显式配置 / 记录理由 / 一致适用 / **不得在看到最终结果之后选择**，`:631-636`）。

---

## 9. Regime / Stress / Concentration / Risk of Ruin

### 9.1 Regime（P8β / P7α）

| 检查项 | 结论 | 依据 |
|---|---|---|
| **regime definition** | 维度清单有：bull/bear、high/low volatility、trending/mean-reverting、risk-on/risk-off、liquidity conditions、macroeconomic regimes。**但"如何定义每个 regime 的判定规则"未给出** | `strategy-evaluation.md:818-825` |
| **regime discovery** | **`UNKNOWN`**（无发现方法定义） | — |
| **regime labels** | **`UNKNOWN`**（无标注方法、无阈值、无来源） | — |
| 四条强制性质 | definition 必须：① objective ② **documented before evaluation where possible** ③ reproducible ④ **not selected post-hoc solely because they make the strategy look better** | `strategy-evaluation.md:827-832` |
| **train/test contamination** | **`UNKNOWN` —— 且这是本审查识别的最高泄漏风险点**：用全样本分位数/全样本聚类生成 regime 标签会使标签含未来信息，协议**未**明文禁止。§51 Data Leakage（`:1656`）只作一般性要求 | `strategy-evaluation.md:1656-1675` |
| **是否允许使用未来数据** | **无明文** → `UNKNOWN` | — |
| **是否需要 OOS** | **`UNKNOWN`**（§26 未提段） | — |
| **属于 descriptive 还是 acceptance gate** | **两者皆是**：§26 要求 descriptive 报告（strongest/weakest regime、dispersion、trade-count 差异、risk 差异）；同时 §4.3 FINAL_CANDIDATE **Required**，且 §26 给出失败条件 `EXTREME_REGIME_DEPENDENCE` | `strategy-evaluation.md:834-846`, `:220` |

### 9.2 Stress（P9β / P8α）

| 检查项 | 结论 | 依据 |
|---|---|---|
| **stress scenario 来源** | **`UNKNOWN`**：§27 要求"Stress scenarios must be documented"（`:864`），但**未指定来源**（预设库？人工？生成？） | — |
| **场景清单（协议给出的 9 类）** | higher slippage / higher transaction costs / delayed execution / wider spreads / reduced liquidity / higher volatility / missing trades / execution errors / unfavorable fills | `strategy-evaluation.md:852-862` |
| **参数** | **`UNKNOWN`**（无扰动幅度规定） | — |
| **cost shock** | ✅ 有（higher transaction costs） | `:855` |
| **slippage shock** | ✅ 有（higher slippage） | `:854` |
| **liquidity shock** | ✅ 有（reduced liquidity） | `:858` |
| **market regime shock** | **❌ 无独立项** —— 最接近的是 `higher volatility`（`:859`），但**"regime shock" 不等于 "higher volatility"** | `:852-862` |
| **是否重新运行策略** | **`INFERRED`（未明文）**：§27 的目的"determine whether the strategy survives realistic deterioration in execution conditions"（`:866`）在语义上要求重跑，但**协议未显式写出** | `:866` |
| **是否修改原始数据** | **不应修改**：`data-pool.md` §28 Data Integrity Failure（`:485-500`）+ RAW 唯一事实来源纪律 ⇒ 扰动必须是**运行期参数**而非改写 RAW。**协议 §27 未明文禁止** → 建议作为规则显式化 | `data-pool.md:485-500` |
| **是否生成新的 Trial** | **`UNKNOWN`**（§27 未提） | — |
| **是否影响 acceptance** | **是**：§4.3 FINAL_CANDIDATE **Required**（`:221`）；失败条件 `UNREALISTIC_EXECUTION`（`:872`） | `strategy-evaluation.md:221`, `:872` |

### 9.3 Concentration（P10 之一）

| 检查项 | 结论 | 依据 |
|---|---|---|
| **denominator** | **`UNKNOWN`**：§29 给出 8 个维度（one trade / small number of trades / one asset / one year / one month / one regime / one parameter region / one historical event）与 8 项报告量（Top1 contribution / Top5 contribution / best year / worst year / best month / worst month / contribution by asset / contribution by regime），但**未定义"contribution"的分母**（收益贡献？PnL 贡献？） | `strategy-evaluation.md:904-924` |
| **trade-level / position-level / time-level** | **三者皆有**：trade-level（Top1/Top5 trade）、time-level（year/month）、asset/regime/parameter-level。**但 trade 层的 basis 未定**（positions vs closed，见 §13.3） | `:915-924` |

### 9.4 Risk of Ruin（P10 之一）

| 检查项 | 结论 | 依据 |
|---|---|---|
| **使用哪个统计输入** | **`UNKNOWN`**：§14 只给"何时应评估"的 5 个相关性条件（position sizing / leverage / drawdown profile / liquidity / tail risk），**未给算法、未给输入** | `strategy-evaluation.md:444-452` |
| **与 Monte Carlo 的关系** | **`UNKNOWN`（未文档化）**。原理上 RoR 需要一个**结果分布**，而分布的唯一生成者是 MC ⇒ 存在**隐含依赖**，但**协议未写**。按本报告纪律：**不据此建立依赖**，标 `UNKNOWN` + `USER_DECISION_REQUIRED` | — |
| **与 starting_capital 的关系** | **`UNKNOWN`**：协议中 `starting_capital` **零命中**；项目代码有该概念（失败码 `MISSING_STARTING_CAPITAL`）且配置为 `init_cash: 10000`（**异名**，见 §13.3） | 协议零命中 |
| **是否需要 closed trades** | **`UNKNOWN`** | — |
| **是否需要 equity curve** | **`UNKNOWN`**（§30 Equity Curve Analysis 是**另一节**，且无 P 编号归属） | `strategy-evaluation.md:930` |

---

## 10. Trial Ledger 语义矩阵

### 10.1 事实基础

- 实现：`scripts/quantlab/trials.py`，schema 版本 `TRIAL-LEDGER-1.0.0`（`:58`），**30 列**（`:84-115`）。
- 文件：`experiments/trial_ledger.tsv` **当前不存在**（`DEFAULT_TRIAL_LEDGER` 定义于 `walk_forward.py:800`）。
- 写入者：**仅** `walk_forward.py:1419/1433`（`--no-trial-ledger` 可跳过）。
- 读取者：`walk_forward.py:1435`（回读权威计数）；`dsr.trial_count_from_ledger`（`dsr.py:420`，**未被生产调用**）。
- 现有 `trial_kind` 取值：**只有 `IS_SEARCH`**（`walk_forward.py:805` 定义常量，`:925` 使用；`trials.py:132` 默认值同为 `"IS_SEARCH"`）。

### 10.2 语义矩阵（按任务书 §八 的 10 问）

| # | 问题 | 结论 | 依据 / 标记 |
|---|---|---|---|
| 1 | **哪些 Phase 必须写** | 文档层面：`autonomous-discovery.md:235-243` 要求"All experiments must be recorded in `results.tsv`"；协议 §12.1 要求每次实验向 `results.tsv` 追加一行。**但"写 `trial_ledger.tsv`"这一具体义务在任何协议/knowledge 文本中都不存在** —— 它是项目自建机制 | `autonomous-discovery.md:235-243`；`quant-protocol.md:1650-1653`；**协议中 `Trial Ledger` 零命中** |
| 2 | **哪些只是读取** | 当前只有 DSR（设计层面）。另有 `walk_forward.py:1435` 的自我回读 | `dsr.py:420`；`walk_forward.py:1435` |
| 3 | **一个 strategy evaluation 是否对应一个 trial** | **否**。账本行 = (窗口, 参数组合)；`trial_id = f"{run_id}/{window_id}/{fast}x{slow}"` | `walk_forward.py:924` |
| 4 | **WFO window 是否算 trial** | **否**（当前实现）。`window_id` 是行的**属性**，不是行的主体 | 同上 |
| 5 | **parameter combination 是否算 trial** | **是**（当前实现）。每 (窗口,组合) 一行 | 同上 |
| 6 | **Monte Carlo simulation 是否算 trial** | **`UNKNOWN` —— 未定义** | §7.3 |
| 7 | **Stress scenario 是否算 trial** | **`UNKNOWN` —— 未定义** | §9.2 |
| 8 | **OOS evaluation 是否算 trial** | **`UNKNOWN` —— 未定义**（现有唯一 `trial_kind` 是 `IS_SEARCH`，`phase=RESEARCH`、`segment=is_train`） | `walk_forward.py:932` |
| 9 | **failed run 如何记录** | **已定义**：`TrialStatus` 5 态 = `COMPLETED` / `REJECTED` / `FAILED` / `INVALID` / `ABORTED`（`trials.py:65-78`），语义逐条注释；`total/executed_trials` 含**全部**状态 | `trials.py:26-33`, `:233-241` |
| 10 | **duplicate trial 如何处理** | **未处理**：`param_hash()` 的 docstring 自称"用于去重与有效独立试验数估计"（`trials.py:118`），但 `counts()` **不做去重**——`executed_trials = len(df)`（含重复），去重值另存为 `n_param_hashes` | `trials.py:118`, `:239`, `:243` |

### 10.3 ⚠️ 跨阶段语义分叉（P0）

任务书要求"**尤其不能让不同 Phase 对 trial 使用不同语义**"。当前状态是：

- 账本只有 `IS_SEARCH` 一种 `trial_kind`；
- 而 P5（MC 模拟）、P7（参数扰动）、P9（压力场景）、P3（OOS 评估）**各自是否需要写账本、以何种 `trial_kind` 写入，全部未定义**；
- 同时 P6/DSR 的 `N` **直接依赖**这些裁定（`N` 是 DSR 的单调输入）。

⇒ **这是一条横跨 P3/P5/P6/P7/P9 的共享关键路径**：
在裁定"什么算一个 trial"之前，**P6/DSR 无法接线**，且 P5/P7/P9 的实现会各自固化互不兼容的语义。

> **`CONFLICT`/`USER_DECISION_REQUIRED`（CF-7，P0）**：需要一次性裁定 6 项
> （MC 模拟 / 参数扰动 / 压力场景 / OOS 评估 / 定稿重跑 / 历史不可恢复项）各自是否计入 Trial Count，
> 以及对应的 `trial_kind` 词表。**建议在裁定前不得实现 P5/P6/P7/P9 中任何一项。**

### 10.4 附带登记：`counts()` 死分支

`trials.py:236-238` 的 `configured_trials` 读取列 `expected_configured`，
但该列**不在** `LEDGER_COLUMNS`（`:84-115`）中，且全仓仅有这两处出现。
⇒ **该分支恒返回 `None`**。而协议 §24（`strategy-evaluation.md:750`）明确要求区分
`configured_trials` / `executed_trials` / … ⇒ **§24 的一项分项计数永久无法产出**。
→ `BUG`（登记，不修）；与 CF-3（若列名本应是别的名字）一并待裁定。

### 10.5 附带登记：Trial Count 权威源冲突

| 文本 | 主张 |
|---|---|
| `quant-protocol.md:1653`（§12.1） | `results.tsv` 的**表头**包含 `trials_count`（即把计数写进该文件） |
| `strategy-evaluation.md:766-768`（§24） | "**The final report is a presentation layer. It must never become the source of truth for Trial Count.**" |

二者张力在于 `results.tsv` 是"研究记录系统"还是"展示层"——协议未表态。
→ `CONFLICT`（CF-8，P1，需裁定）。

---

## 11. Evaluation Tier 归属与泄漏

| 检查项 | 结论 | 依据 |
|---|---|---|
| **哪一个 Phase 负责设置** | **`UNKNOWN`** —— 无任何文本指定设置者；代码中无 setter（`contracts.py:135` `PROTOCOL_EVALUATION_TIER = None`） | `strategy-evaluation.md:156`；`contracts.py:135` |
| **tier 是输入还是输出** | **输入（declared）**，并在 §42.3 作为输出字段**回显** | `:156`「must declare an `evaluation_tier` **before evaluation begins**」；`:1301` 字段 |
| **tier 是否依赖 P1/P2/P3/P4** | **否**（且**不得**依赖）—— 它是"哪些组件必需"的**选择器**，方向是 `tier → 组件必需性`，反向即为泄漏 | `strategy-evaluation.md:164-240`（各 tier 的必需集） |
| **DSR 是否影响 tier** | **否** —— DSR 的必需性由 tier 决定（MAJOR_CANDIDATE 起 Required，`:199`），而非相反 | `:199` |
| **OOS 是否影响 tier** | **不应**（tier 须在评估开始前声明）。**但协议未明文禁止事后改 tier** | `:156`；**无禁止条款** |
| **是否存在 tier 提前泄漏** | **存在一个具体的政策缺口**：可以"事后把 tier 调低"以合法省略高 tier 的必需项。对照：§20 对 robustness threshold 明文禁止"selected after seeing the final result"（`:636`），**§4 对 tier 没有同类禁止** | `:631-636` vs `:154-240` |
| **P4 的现状** | `evaluation_tier = null` + `evaluation_tier_status = NOT_PERFORMED`（P4 已裁定），且 `INTERNAL_METRIC_TIER`（`CORE/ROBUSTNESS/STATISTICAL/FULL`）**不得冒充**协议 tier（`ProtocolTierError` fail-closed） | `contracts.py:117-127`, `:153`；P4 审计 §2 |

**结构性后果**：由于**没有任何产物声明 tier**，当前**无法判定任何已完成评估的"必需集"是什么**。
对 P2–P10 而言，这意味着"哪些组件必须做"在制度上是空白的。

> `USER_DECISION_REQUIRED`（CF-9，P1）：① 谁声明 tier、在哪个流程节点声明；
> ② 是否补一条"tier 不得在看到结果后下调"的禁止条款；
> ③ 是否要求所有 Phase 2 产物携带 tier（或显式 `NOT_PERFORMED` 理由）。

---

## 12. OOS 访问矩阵

### 12.1 基础事实

| 事实 | 值 | 依据 |
|---|---|---|
| locked 段 | `OOS` = `[2025-07-01, 2026-09-01)`，427 天 / 10248 bars | `configs/split_config.yaml:11-13` |
| 各段 `read_allowed_research_phase` | `IS_Train=True`、`IS_Validate=True`、`OOS=**False**`（含 `lock.policy=OOS_LOCKED_DURING_RESEARCH`） | `data/processed/*/segment_manifest.json` |
| 锁定判据 | `is_locked_in_research` ⟺ `read_allowed_research_phase is False`（缺省/`None` **不锁定**） | `access.py:354-355` |
| 门的判定序 | 无相交→放行；相交但无锁定段→放行；`FROZEN_EVALUATION`→放行；`RESEARCH`→**拒绝**；其它（未声明）→**拒绝**（fail-closed） | `access.py:600-647` |
| **保护范围（诚实边界）** | 仅封堵经 `utils.slice_range` 的切片。**对 `load_close()` 取回整条 RAW 后自行布尔掩码过滤的代码，门看不到** | `access.py:32-39` 原文 |
| 该残余旁路的约束机制 | 声明为 `tests/integration/test_no_bypass_paths.py` 的结构性检查 | `access.py:37`, `:306` |
| **该机制是否存在** | **❌ 不存在** | 实测：文件不存在，全仓无其它引用 |

### 12.2 逐组件 OOS 判定

| 组件 | 判定 | 理由 |
|---|---|---|
| **P1 Performance** | **CONDITIONAL** | `metrics.py` 是**段无关纯函数库**，本身不选段；实际可读性由 caller 声明的相位决定。P4 产物实测 `oos_integrity_status` 为 `OK`、`locked_oos_intersection=False`。**协议未规定 P1 的段规则** |
| **P2 Risk** | **CONDITIONAL** | 同 P1（同为段级聚合，段无关） |
| **P3 OOS 单次评估** | **READ_ONLY_FROZEN** | 按定义必须读 locked OOS；须在 `FROZEN_EVALUATION` 相位、参数冻结之后，且**只读一次**（manifest `unlock_condition`） |
| **P4 Walk-Forward** | **CANNOT_READ（真 OOS）** / **CONDITIONAL（窗内留出）** | 当前配置下窗口全落 `IS_Train` 内；`RESEARCH` 相位使任何与 locked 段相交的读取**硬失败**（`SegmentAccessDenied`）。历史旧配置下 `WF_04/05/06` 曾相交 → 已裁定 `VIOLATION` 且**不得作为 OOS 证据** |
| **P5 Monte Carlo** | **`UNKNOWN`** | §17/§18 未提 OOS。§16 只禁止"用于选择" |
| **P6 Multiple Testing** | **`UNKNOWN`** | §23 未提段 |
| **DSR** | **`UNKNOWN`** | §25 未提段；设计文档未提；规范示例用 `segment=IS_Train` |
| **P7 Parameter Stability** | **`UNKNOWN`** | §19/§20 未提段（见 §8） |
| **P8 Regime** | **`UNKNOWN`** —— 且**风险最高**（regime 标签若用全样本统计量即含未来信息） | §26 未提段 |
| **P9 Stress** | **`UNKNOWN`**（扰动本身是合成的，不涉真 OOS） | §27 未提段 |
| **P10 Concentration / RoR** | **`UNKNOWN`** | §29/§14 未提段 |
| **Extended Evidence Gate（§39 含 OOS 项）** | **READ_ONLY_FROZEN** | §39 把 OOS 列为必确认项 ⇒ 属冻结评估阶段 |

### 12.3 综合结论

**当前唯一被内核强制保护的边界是 OOS 段**（`read_allowed_research_phase=False`），
且保护方式是**相位 + 唯一时间过滤入口**。`IS_Validate` **未被锁定**，
意味着 IS_Validate 可被研究相自由读取——协议 §15 要求三段对比，但**协议未限制 IS_Validate 的读取时机**
⇒ 这本身不违规，但**一旦 P3 用 IS_Validate 调参即成污染**（§16 只保护 OOS，未保护 IS_Validate）。
→ 登记（P1）：**IS_Validate 的"准 OOS"地位未被保护**，与 §15.1 对 OOS 的封锁强度不对称。

---

## 13. 数据与成本模型一致性

### 13.1 权威链是否被正确保持（不得重引入 "VBT = ground truth"）

| 要求的角色 | 实现中的证据 | 判定 |
|---|---|---|
| `metrics.py` = AUTHORITATIVE | `projection.py` 写入 `"engine": "quantlab.evaluation.metrics"`、`"metric_values_source": "canonical_engine"`；生产 payload 有顶层 `metric_authority` | ✅ 保持 |
| `VectorBT` = RECONCILIATION BASELINE | `projection.py` 写入 `"vectorbt_role": "portfolio_simulation_and_reconciliation_only"` | ✅ 保持 |
| `Freqtrade` = EXECUTION / ENGINE VALIDATION | 未见被引入指标权威链 | ✅ 保持 |
| `metrics.py` 不 import vectorbt | 实测 `import quantlab.evaluation.metrics` 后 `"vectorbt" in sys.modules == False`；`grep "import vectorbt"` 在 `evaluation/` 仅命中 docstring | ✅ 保持 |

**本次审查未发现任何 Phase 2 文档或代码重新引入 `VBT = ground truth`。**
→ 报告为**已验证 OK**，不登记为问题。

### 13.2 ⚠️ 但该权威链**不在协议里**

`quant-protocol.md` 中 `metrics.py` **零命中**；协议从未指定任何指标实现文件为权威。
协议只规定了 VectorBT（研究/验证层）与 Freqtrade（执行/工程验证层）的分工（`quant-protocol.md:1229-1252`）。
⇒ **"metrics.py 唯一权威"是一条项目级治理规则，协议未覆盖。**
→ 登记（P1）：协议缺该条款，导致「协议—实现」治理缺口；任何新 Agent 只读协议时无法得知该约束。

### 13.3 成本与数据字段语义统一性

| 字段 | 协议 | 代码/配置 | 是否统一 | 标记 |
|---|---|---|---|---|
| **fees** | §6.1 币安默认 Taker `0.0005`；"回测至少使用 Taker 费率"（`quant-protocol.md:1493`） | `wf_config.yaml` `fees: 0.001`（= 0.1%） | **偏高但保守**（非违规） | 观察项 |
| **slippage** | §6.1 建议 BTC/USDT `0.01%–0.05%`（`quant-protocol.md:1494`） | `wf_config.yaml` `slippage: 0.0005`（= 0.05%，上限） | **一致（取上限）** | ✅ |
| **funding** | §37 永续合约**必须**考虑 Funding Rate / Frequency / Cost / Stress（`quant-protocol.md:2655-2661`） | **无任何 funding 字段**；而交易标的是 `BTC/USDT:USDT`（永续） | **❌ 不统一（缺失）** | **contract gap（P1）** |
| **mark price** | **零命中**（协议无此概念） | 无 | 一致（双方皆无） | ✅ |
| **starting_capital** | **零命中** | 代码要求（失败码 `MISSING_STARTING_CAPITAL`）；配置用 **`init_cash`**（`wf_config.yaml`） | **❌ 异名并存** | **contract gap（P1）** |
| **trade basis** | **零命中** | `trade_basis` 为指标输出字段；生产 `trade_count`/`win_rate` 用 **positions**，`profit_factor` 恒为 **closed** | **❌ 双口径并存且无统一语义** | **contract gap（P0 关联）** |
| **positions** | 仅以 `Position sizing` / `Maximum position size` / `Position concentration`（`quant-protocol.md:1443-1458`）出现，**无"position 计数"语义** | 生产口径之一 | **❌ 语义无协议依据** | 同上一行 |
| **closed trades** | **零命中** | `profit_factor` 口径 | **❌ 无协议依据** | 同上 |
| **open trades** | **零命中** | 无 | — | — |

**§6 的强制分离**：协议要求分别报告 Gross / Net Return，且"当真实交易成本可以建模时，不得把毛收益作为主要现实表现估计"（`quant-protocol.md:1480-1485`）；
"如果 Net Return 比 Gross Return 下降超过 30%，必须触发成本敏感性分析"（`:1499`）。
→ 项目已实现 `transaction_costs` 指标（`metrics.py:101`），但**未见 Gross/Net 双报告的产物字段** → 登记（P2）。

### 13.4 配置生效值冲突（历史可复现性）

| 键 | `configs/wf_config.yaml`（生效） | `data/splits/wf_config.yaml`（回退） |
|---|---|---|
| start | `2024-01-01` | `2024-07-01` |
| n_windows | `8` | `6` |
| is_length_days | `150` | `180` |
| oos_length_days | `30` | `60` |
| step_days | `30` | `60` |

生效规则：`resolve_config_path` 优先 `configs/`（`utils.py:117-118`）⇒ **生效值 = 左列**。

⇒ **历史产物（6 窗）是用旧配置生成的**，而当前配置会产出 8 窗。
这不是违规（属已文档化的迁移，`reports/config-migration-20260922.md`），
但意味着 **"重跑当前配置 ≠ 重现历史产物"** ⇒ 任何以"复现历史"为前提的验证必须显式声明配置版本。
→ 登记为**观察项（P2）**，并建议在任何 Phase 2 组件的验收中强制携带 `wf_config` 哈希。

同理：`configs/split_config.yaml`（三段式 `is_train`/`is_validate`/`oos`）与
`data/splits/default_split.yaml`（单块 `is` 至 2025-06-30）不一致，生效值为三段式
（`utils.py:164-168` 的 `is_train <- is_train | is` 兼容逻辑）。→ 观察项（P2）。

### 13.5 `search_space.yaml` 死配置的完整证据

- 声明内容（全文）：
  ```yaml
  config_version: "CONFIG-20260922-V01"
  max_trials_total: 16
  max_candidates: 3
  families:
    - name: "double_ma_cross"
      enabled: true
      parameters:
        fast_period: [8, 12, 16, 20]
        slow_period: [24, 32, 40, 50]
  ```
- `grep search_space` 在 `scripts/`：**零命中**（唯二命中的是把它当"冻结文件"校验 sha256 的两个测试：
  `tests/acceptance/test_acceptance_criteria.py:297`、`tests/regression/test_wfo_regression.py:486`）。
- 项目自己的报告亦已确认：`reports/config-migration-20260922.md:240`「**L4 `configs/search_space.yaml` 仍未接入任何脚本**」；
  `reports/evaluation-engine-phase1-final-audit.md:609`「`search_space.yaml` **仍无任何脚本消费**」。
- 与生效网格矛盾：16 组（4×4）vs 36 组（6×6，有效 35）。
⇒ **确认 dead configuration + 与生效网格冲突**（H-5 / §8）。

### 13.6 数据侧事实

| 项 | 值 | 依据 |
|---|---|---|
| `data_version` | `c20c4abc4836f705f6cc0a1fb9e9c4ca0cbaf687a4098218cbcf26bd289ee16b` | `data/manifests/manifest.json` |
| RAW 文件数 / 总行 / 总字节 | 8 / 252838 / 10161867 | 同上 |
| 段索引模式 | `LOGICAL_ONLY_NO_DATA_COPY`（**无数据副本**） | `data/processed/*/segment_manifest.json` |
| 协议 §15.1 要求 | "**OOS 数据文件必须单独存放**"、"命名建议 `*_OOS_*`"（`quant-protocol.md:1793-1794`） | — |
| 实现 | 单一 RAW + 逻辑分段 + manifest 锁声明 | — |

⇒ **`CONFLICT`（CF-10, P1）**：协议要求的"文件级隔离 + 命名约定"在实现中**不存在**，
取而代之的是"逻辑分段 + manifest 声明 + 内核相位门"。两者**防护强度不同**：
协议方案对"任何工具/人直接打开文件"有效；实现方案只对"经 `slice_range` 的路径"有效。
→ `USER_DECISION_REQUIRED`：是否承认"逻辑分段 + 相位门"为等效实现（若是，应写入协议以免后续 Agent 判定为违规）。
| `svgresults.tsv` | **不存在**（`ls` 报 No such file；`phase1_baseline.json` 记 `missing: true`；有专门测试断言不得创建） | 实测 |
| `data/processed/IS/` | **空目录**（仅目录名，无文件；三段式命名的历史残留） | 实测 |
| `data/duckdb/` | 空目录 | 实测 |

---

## 14. 统计学依赖分类

> **纪律**：本节**不制定任何新的 acceptance 阈值**。凡阈值一律逐字引用协议原文。
> 协议明确反对单一评分（`quant-protocol.md:2025`「不得生成单一任意"策略评分"」）。

### 14.1 指标分类

| 类别 | 指标 | 依据 |
|---|---|---|
| **Descriptive（描述性）** | `total_return`、`cagr`、`annualized_return`、`volatility`、`max_drawdown`、`max_drawdown_duration`、`recovery_time`、`calmar`、`profit_factor`、`win_rate`、`average_win`、`average_loss`、`trade_count`、`turnover`、`transaction_costs`、`downside_deviation`、`average_drawdown`、`longest_underwater_period`、`worst_period_return`、`best_period_return`、`skewness`、`kurtosis_*` | `metrics.py:87-117`；代码内**无** `descriptive`/`inferential` 标签（全仓 grep 零命中）→ 本分类为**审查者的语义归类**，非项目声明 |
| **Ratio（比率，描述性但被推断复用）** | `sharpe`、`sortino` | 同 P1 引擎；被 DSR 作为 `observed_sharpe` 输入（`dsr-design.md:319`） |
| **Inferential（推断性）** | **DSR**（唯一：输出 probability ∈ [0,1] + p_value 语义） | `dsr.py:746-760`；`quant-protocol.md:1687` |
| **Resampling-inferential** | **Monte Carlo**（输出 probability 陈述） | `strategy-evaluation.md:543-545` |
| **Selection-adjusted** | **Multiple Testing 上下文**、**PBO（§33）** | `strategy-evaluation.md:716-740`；`quant-protocol.md:2400` |
| **Robustness descriptive** | **WFE**、Parameter Stability、Regime、Stress、Concentration、Equity Curve | 各自章节 |

### 14.2 多重检验暴露面

**凡是用于"选择"的统计量都受多重检验影响**。当前生产链路的选择统计量：

| 选择统计量 | 用在哪里 | 依据 |
|---|---|---|
| `sharpe`（primary） | WFO 逐窗 IS 寻优排序 | `configs/wf_config.yaml` `ranking.primary: "sharpe"` |
| `total_return`（secondary） | 同上 | `ranking.secondary` |
| `max_drawdown`（tertiary） | 同上 | `ranking.tertiary` |

⇒ 这 3 个量在同一窗口内被对 35 个组合反复计算 ⇒ **选择压力 = 35（或 210，取决于 `N` 口径）**。
**DSR 是协议指定的校正手段**（`quant-protocol.md:1664-1687`），另有 **PBO（§33）** 与
**Purged CV & Embargo（§34）** 两个协议手段，但均**不在任何 P 编号清单里** → 与 H-6 同类（orphan）。

### 14.3 可用于 acceptance 的证据（协议口径，逐字）

证据层级（`strategy-evaluation.md:1050-1068`）：

```text
Data Integrity → OOS Integrity → OOS Performance → Robustness
→ Statistical Validity → Economic Rationale → Historical Performance
```

> "A severe failure at a higher level cannot be compensated for merely by strong evidence at a lower level."（`:1070`）

进入 Dry-run 前的 §39 Extended Evidence Gate 17 项（`quant-protocol.md:2774-2790`），
且有明确放行规则：

> "如果其中任一关键项目存在：`FAIL` 则不得直接进入 Dry-run。"（`:2792-2796`）
> "`INSUFFICIENT EVIDENCE` 则最终状态不得写成 `PASS`，而必须保持 `INSUFFICIENT EVIDENCE`。"（`:2804-2814`）

### 14.4 只能作为 supporting evidence 的

`skewness` / `kurtosis_*`（DSR 的输入而非独立证据）、`average_drawdown`、`longest_underwater_period`、
`worst_period_return` / `best_period_return`（单期极值，§13 要求考虑但非判定量）。

### 14.5 协议中存在的全部数值门限（逐字，供参照）

| 门限 | 出处 | 性质 |
|---|---|---|
| IS_Train ≥ 12 个月 / IS_Validate ≥ 3 个月 / OOS ≥ 6 个月 / 搜索组合数 **> 100** 触发校验 | `quant-protocol.md:3313-3316` | **配置校验**（非绩效验收） |
| Net Return 比 Gross Return 下降 **> 30%** → 触发成本敏感性分析 | `quant-protocol.md:1499` | 触发条件 |
| Sharpe 相比昨日下降 **> 20%** → 告警 | `quant-protocol.md:2905` | 运维告警 |
| 参数稳定邻域 **±20%**（default heuristic） | `strategy-evaluation.md:585-591` | 启发式 |
| Sharpe degradation **≤ 30%**（default heuristic） | `strategy-evaluation.md:623-625` | 启发式 |
| **绩效层硬性 acceptance 阈值** | **不存在** | `UNKNOWN` |

---

## 15. 研究污染风险矩阵

### 15.1 四分类

| 组件 | 分类 | 是否改 search space | 是否影响参数选择 | 是否读 OOS | 是否产生新 trial | 是否产生新 candidate | 是否 feedback into research |
|---|---|---|---|---|---|---|---|
| **P1 Performance** | **research-safe** | 否 | 否（但被复用于排序 ⇒ 间接） | CONDITIONAL | 否 | 否 | 否（除非复用为排序器） |
| **P2 Risk** | **research-safe** | 否 | 否 | CONDITIONAL | 否 | 否 | 否（若用于风险筛选则升级为 candidate-generating） |
| **P3 OOS 单次评估** | **acceptance-gate** + **OOS-reading** | 否 | **若在冻结前执行 ⇒ 是（致命）** | **是（唯一）** | UNKNOWN | 否 | **若结论回流改参 ⇒ 污染** |
| **P4 Walk-Forward** | **candidate-generating** + **acceptance-gate** | 否 | **是（逐窗选参——本项目唯一的选择器）** | 否（真 OOS 未触及） | **是（写账本）** | 是（逐窗产出选中候选） | 是（选择即研究） |
| **P5 Monte Carlo** | **evaluation-only** | 否 | 否 | UNKNOWN | **UNKNOWN** | 否 | 否（除非用分位挑选参数） |
| **P6 Multiple Testing / DSR** | **evaluation-only** | 否 | 否 | UNKNOWN | 否 | 否 | 否（其作用是**揭示**选择效应） |
| **P7 Parameter Stability** | **evaluation-only**（操作上可触发新发现） | 否（**禁**） | **风险点**：若以"最稳定"为准则改选参数 ⇒ 变成选择器 | UNKNOWN | **UNKNOWN** | 可能（`autonomous-discovery.md:73-82` 允许在完成阶段后提新假设） | **是（若回流）** |
| **P8 Regime** | **evaluation-only** | 否 | 否 | UNKNOWN | UNKNOWN | 否 | ✅ **最高泄漏风险**（regime 标签含未来信息） |
| **P9 Stress** | **evaluation-only** | 否 | 否 | UNKNOWN | **UNKNOWN** | 否 | 否 |
| **P10 Concentration / RoR** | **evaluation-only** | 否 | 否 | UNKNOWN | UNKNOWN | 否 | 否 |
| **Autonomous Discovery** | **candidate-generating** | **禁改**（`autonomous-discovery.md:82`） | **是（其本职）** | **禁读**（§13 `autonomous-discovery.md:315-330`） | **是** | **是** | 是（受阶段边界约束） |

### 15.2 本次审查识别的污染风险（按严重度）

| # | 风险 | 严重度 | 证据 | 现状 |
|---|---|---|---|---|
| **R-1** | **OOS 门残余旁路**：`load_close()` 取整条 RAW 后自行布尔掩码过滤 → 门看不到 | **最高** | `access.py:32-39` 自述；`test_no_bypass_paths.py` **不存在** | 生产路径只传 `TimeRange` 故**当前未被利用**，但**唯一声称的约束机制缺失** |
| **R-2** | **`access._range_of()` 对 plain dict 静默放行**（fail-open） | 高 | P4 审计 §4 已登记；`access.py:563-571` | 生产只传 `TimeRange`；已冻结为测试事实，未修 |
| **R-3** | **P8 Regime 标签可能含未来信息**（全样本分位数/聚类），协议未明文禁止 | 高 | `strategy-evaluation.md:827-832` 无禁止条款 | **未定义 → 待裁定** |
| **R-4** | **`IS_Validate` 未被锁定**：可用研究相自由读取；若用于调参即成污染 | 高 | 段 manifest `read_allowed_research_phase=True`；§16 只保护 OOS | 未定义 IS_Validate 的使用规则 |
| **R-5** | **Trial Count 语义分叉** ⇒ 选择压力被系统性低估或高估 | 高 | §10.3 | 未定义 |
| **R-6** | **tier 可事后下调** ⇒ 合法省略必需项 | 中 | §11 政策缺口 | 未定义 |
| **R-7** | 历史 `WF_04/05/06` 越界窗口若被误用作 OOS 证据 | 中 | 已由 sidecar 隔离 + 测试钉死（`oos_evidence_eligible=False`） | **已缓解**（保持即可） |
| **R-8** | 重跑当前配置 ≠ 重现历史产物（配置已迁移） | 低 | §13.4 | 已文档化（迁移报告） |

---

## 16. 实施顺序候选方案

> **纪律**：以下仅提供候选与建议，**不选择、不执行**。

### Plan A —— 按最小依赖逐阶段实施

顺序：`(裁定) → P2 Risk → P5 MC → P9 Stress → P10 Concentration → P8 Regime → P7 Param Stability → P6 MT+DSR`

- **依赖理由**：每一步只依赖"已经完成或本步可完成"的前置；把需要新权限（读 OOS、重跑引擎）的放在后面。
- **优点**：每步可独立验收；不触碰 OOS。
- **缺点**：`P6/DSR` 放最后意味着**统计层长期缺席**，而 §4.2 把 DSR 列为 MAJOR_CANDIDATE 必需 ⇒ 期间无法宣称任何候选达到 MAJOR_CANDIDATE。
- **dependency risk**：中（`P7` 依赖未定的 search space；`P10 RoR` 依赖未定义的统计输入）。
- **contamination risk**：低（全程不读 OOS）。
- **implementation cost**：低（P2 大部分可复用 P1 引擎）。
- **testing complexity**：低-中。

### Plan B —— 从底向上构建 Evaluation Stack

顺序：`(裁定) → Trial Ledger 语义 + N 治理 → tier 声明机制 → OOS 门加固(bypass test) → 统计层(MT→DSR) → 重采样层(MC→RoR) → 条件层(Regime/Stress) → 聚合层(Concentration) → Acceptance 装配`

- **依赖理由**：先建立"所有上层都要消费"的底座（`N`、tier、门），再向上构建。
- **优点**：一次性消除 4 项 P0 中的 3 项（`N`、tier、旁路）；后续实现不会固化错误语义。
- **缺点**：前置工作**不产出任何可展示的策略评估结论**，验收形态偏"基础设施"；`N` 治理需要账本**先产生数据**（账本只为 P4 的 IS 搜索写入，历史 `N=UNKNOWN`）⇒ 需先跑一次启用账本的生产 WFO，而本轮**未授权**。
- **dependency risk**：低（顺序本身即依赖图）。
- **contamination risk**：最低（门加固先行）。
- **implementation cost**：中（底座工作量不小）。
- **testing complexity**：中-高（需为语义裁定写正向 + 反向测试）。

### Plan C —— 按 Acceptance Tier 的必需集推进（推荐作为**框架**）

顺序（按 `strategy-evaluation.md:154-240` 的 tier 定义，而非依赖猜测）：

```text
tier 声明机制
   ↓
EXPLORATORY 必需集  ← 已由 P1 满足（Basic Perf/Risk、IS/Val/OOS 分离、Trade Count、Costs、Basic Failure Analysis）
   ↓
MAJOR_CANDIDATE 必需集（§4.2:190-202）
   ├── Monte Carlo            （P5β）
   ├── Parameter Stability    （P7β）
   ├── Walk-Forward + WFE     （P4 ✅ 已完成）
   ├── Trial Count            （账本语义裁定）
   ├── Multiple Testing       （P6β）
   ├── DSR                    （P6 DSR，算法 READY）
   ├── Cost / Execution Sensitivity（§28，**orphan**）
   ├── Failure Mode Analysis  （§32，**orphan**）
   └── Reproducibility Check  （§33/§34，部分由 code_version/data_version 覆盖）
   ↓
FINAL_CANDIDATE 追加（§4.3:212-228）
   ├── Regime Analysis        （P8β）
   ├── Stress Testing         （P9β）
   ├── Concentration Analysis （P10）
   ├── Equity Curve / Rolling Metrics（§30，**orphan**）
   └── Complete Evidence Assessment（§36）
```

- **依赖理由**：**用协议自己的 tier 必需集当排序权威**，而不是由审查者猜依赖。每个 tier 的必需集是协议明文。
- **优点**：① 顺序**可追溯到协议条款**；② 天然把"P3 真 OOS 评估"定位为**跨 tier 的关键闸门**（§35 把 OOS Integrity/OOS Performance 置于第 2/3 级）；③ 暴露 H-6 的 orphan 要求，避免遗漏。
- **缺点**：不回答"P3 何时做"——需要单独裁定；且 `MAJOR_CANDIDATE` 的前置 `Trial Count` 依赖账本积累（需先跑生产 WFO）。
- **dependency risk**：低。
- **contamination risk**：低（OOS 只在 FINAL 阶段按冻结单次读取）。
- **implementation cost**：中。
- **testing complexity**：中。

### RECOMMENDED ORDER（**仅作为建议，不执行**）

**以 Plan C 为框架，Plan B 为底座，Plan A 为层内顺序**：

```text
阶段 0（裁定 + 底座，无新模块）
 0.1  裁定 P 编号映射（CF-1）
 0.2  裁定 Trial Count 语义矩阵（CF-7：MC/扰动/场景/OOS 评估/定稿重跑是否算 trial）
 0.3  裁定 DSR 的 N 口径（CF-4：35 vs 210 vs 其他）
 0.4  裁定 tier 声明者与"不得事后下调"条款（CF-9）
 0.5  裁定 search space 权威源（CF-6 / H-5）
 0.6  补齐 OOS 门残余旁路的结构性守卫（R-1；当前被引用但不存在）
 0.7  裁定 IS_Validate 的使用规则（R-4）
阶段 1  P2 Risk —— 先划定与 P1 引擎的增量边界（避免重复实现 7/11 项）
阶段 2  P5 Monte Carlo（先定重采样单元与 trade basis，见 §7.3）
阶段 3  P9 Stress（成本/执行扰动；补 funding）
阶段 4  P10 Concentration → Risk of Ruin（RoR 需先定统计输入）
阶段 5  P8 Regime（先定 regime 定义与"禁用未来信息"规则）
阶段 6  P7 Parameter Stability（先定 search space 权威源）
阶段 7  P6 Multiple Testing → DSR（最后，因为 N 依赖前 6 步的 trial 语义）
阶段 8  P3 OOS 单次评估（真 OOS，一次性消费；需先完成 IS_Validate 评估 + 参数冻结）
阶段 9  Acceptance 装配（§39 17 项 + §36 证据评估 + §43 报告）
```

**关键排序理由（非显然项）**：
1. **统计层（MT/DSR）必须最后** —— 其 `N` 是"前面每一步如何记 trial"的函数；先做会固化错误语义（任务书 §八 第 10 条要求）。
2. **P3 必须排在所有 IS 侧组件之后** —— OOS 只读一次（manifest `unlock_condition`），且需先有"通过 IS_Validate 的冻结参数"，而该前置当前**从未执行**。
3. **P8 Regime 排在 P9/P10 之后** —— 只因它是唯一需要**新增标注方法论**的组件，风险最高、依赖最不明确，宜在其他组件暴露语义问题后再定义。
4. **P7 排在 P6 之前** —— 因为 P7 的"扰动是否算 trial"必须先裁定，否则 P6 的 `N` 无法闭合。

---

## 17. 最终状态表

| Phase | Status | Dependencies | OOS | Trial Ledger | DSR | Can Start? |
|---|---|---|---|---|---|---|
| **P1** Performance | `P1_READY` | Metrics Authority（hard）；无上游阶段 | 引擎段无关；产物 `NOT_ACCESSED_IN_RESEARCH_PHASE` | 不需要 | 不需要 | ✅ 已完成 |
| **P2** Risk（β）／Monte Carlo（α） | `NOT_PERFORMED` | **依赖存在但边界未定义**（§14 的 7/11 项已由 P1 产出） | `UNKNOWN`（段无关聚合） | 不需要 | 不需要 | ⚠️ **需先裁定交付边界**（CF-6） |
| **P3** OOS 单次评估（β）／Parameter Stability（α） | `NOT_PERFORMED` | OOS Gate（hard）+ 参数冻结（**未被强制**）+ **IS_Validate 通过（从未执行）** | **READ_ONLY_FROZEN**（唯一合法读者） | `UNKNOWN`（OOS 评估是否算 trial 未定义） | `UNKNOWN` | ❌ **前置链未满足**（真实 OOS 从未评估；IS_Validate 从未评估） |
| **P4** Walk-Forward | **`P4_READY`**（三项收尾裁定已落地，阶段关闭） | Data+Split+Gate、Metrics Authority、Projection、Trial Ledger | **不读真 OOS**（窗口全落 IS_Train 内）；`oos_integrity_status=OK`×8 | **唯一写入者**（`--no-trial-ledger` 可关） | 未接线 | ✅ 已完成 |
| **P5** Monte Carlo（β）／Multiple Testing（α） | `NOT_PERFORMED`（占位名仅 1 处：`engine.py:57`） | 回溯引擎 + 交易/收益序列（hard）；成本处理（hard）；seed（hard） | `UNKNOWN` | **`UNKNOWN`**（模拟算不算 trial 未定义） | 不需要（但受 `N` 语义影响） | ⚠️ **需先裁定重采样单元与 trial 语义**（§7.3、CF-7） |
| **P6** Multiple Testing / DSR（β）／DSR（α） | `NOT_PERFORMED`（DSR 算法 `DSR_READY`，**未接线**） | **Trial Count（hard）**；Metrics Authority（hard）；`AF`（hard） | `UNKNOWN` | **`N` 唯一权威来源**（账本**不存在**） | **即本项** | ❌ **`N` 口径未裁定**（CF-4）＋ 账本不存在 |
| **P7** Parameter Stability（β）／Regime（α） | `NOT_PERFORMED` | **search space 权威源（hard，未定）**；回溯重跑（hard） | `UNKNOWN` | **`UNKNOWN`**（扰动是否算 trial） | 间接（改变 `N`） | ❌ **search space 权威缺失**（CF-6 / H-5） |
| **P8** Regime | `NOT_PERFORMED` | Metrics Authority（hard）；**regime 定义与标注法（未定义）** | `UNKNOWN`（**最高泄漏风险**） | `UNKNOWN` | 否 | ❌ **定义权威缺失**（§9.1） |
| **P9** Stress | `NOT_PERFORMED` | 回溯引擎重跑（hard）；成本模型（hard，**缺 funding**） | `UNKNOWN` | `UNKNOWN` | 否 | ⚠️ 可开工（补 funding 后更完整） |
| **P10** Concentration / Risk of Ruin | `NOT_PERFORMED`（`engine.py:63-64` 占位名） | Metrics Authority（hard）；**trade basis（未定）**；RoR **统计输入未定义** | `UNKNOWN` | `UNKNOWN` | 否 | ⚠️ Concentration 可开工；**Risk of Ruin ❌ 无算法** |
| **DSR（作为独立前置）** | 算法 `DSR_READY`；**生产接线 `NOT_PERFORMED`** | Multiple Testing 语境（hard）；`N`（hard） | `UNKNOWN` | 读账本（未接线） | — | ❌ 同 P6 |
| **Trial Ledger** | 机制 `TRIAL-LEDGER-1.0.0` 已实现；**文件不存在**；`trial_kind` 仅 `IS_SEARCH` | 无 | 不涉 OOS | — | — | ⚠️ 机制可用，**语义待裁定** |
| **OOS Gate** | `INFRASTRUCTURE_CLOSED` | Split Config + segment manifest | **即本机制** | 不涉 | 不涉 | ✅ 已闭环（含 R-1/R-2 两个已知缺口） |
| **Metrics Authority** | `P1_READY`（25 项） | 无 | 段无关 | 不涉 | 不涉 | ✅ 已完成 |
| **WFA / WFE** | `P4_READY`（`WFA-1.0.0`） | P4 | 窗内留出 | 写账本 | 不涉 | ✅ 已完成 |
| **Evaluation Tier** | **机制缺失**（无声明者；无"不得下调"条款） | — | — | — | — | ❌ **需裁定**（CF-9） |

---

## 18. Blocking Issues

### P0 —— 必须先解决（否则后续实施无意义或会固化错误）

| # | 问题 | 为什么是 P0 | 引证 |
|---|---|---|---|
| **B-1** | **P 编号映射冲突** | "实现 P5" 这一指令在 α/β 下指向不同组件；无法确定交付边界与依赖顺序。**本次审查的全部结论都建立在编号解释之上** | `phase2-entry-gate.md:80-82,118,128-129` ↔ `phase2-p1-performance-audit.md:28`、`phase2-p4-walk-forward-audit.md:279` |
| **B-2** | **Trial Count 语义矩阵未裁定** | P3/P5/P7/P9 各自"是否算 trial"未定义 ⇒ P6/DSR 的 `N` 无法闭合；且必然导致跨阶段语义分叉（任务书 §八 第 10 条明令禁止） | §10.3；`trials.py:65-78`（5 态）vs 只有 `IS_SEARCH`（`walk_forward.py:805`） |
| **B-3** | **DSR 的 `N` 口径冲突（35 vs 210，差 6 倍）** | DSR 对 `N` 单调；`N` 错则 DSR 结论错。协议与设计文档各支持一种口径 | §5.4；`quant-protocol.md:1718` ↔ `dsr-design.md:230-234`；实测 210/35 |
| **B-4** | **真 OOS 从未被评估；且其前置（IS_Validate 通过 + 参数冻结）从未执行** | §35 把 OOS Integrity / OOS Performance 置于证据层级第 2/3 级；在无 OOS 评估的前提下，**任何 Phase 2 组件都无法支撑"泛化能力"类结论**；P4 的 WFE 亦不可读作 OOS | §6.1；`configs/split_config.yaml`；`data/processed/OOS/segment_manifest.json:unlock_condition` |
| **B-5** | **P2 与 P3 在任何规范中都没有定义** | 无法判定"完成"标准；`P[0-9]+` 在 `knowledge/` 零命中 | §6.3 末尾；`grep -n "P[0-9]+" knowledge/` → No matches |
| **B-6** | **search space 权威源未定（死配置 vs 生效网格，且数值不同）** | P7 无法开工；且若误用死配置会静默改变研究范围（16 组 vs 36 组） | H-5；§13.5；`reports/config-migration-20260922.md:240` |

### P1 —— 建议解决（不解决会在实现期或审计期暴露）

| # | 问题 | 引证 |
|---|---|---|
| **B-7** | **`tests/integration/test_no_bypass_paths.py` 被生产代码引用但不存在** ⇒ OOS 门残余旁路的唯一结构约束缺失 | `access.py:37`, `:306`（实测文件不存在） |
| **B-8** | **`evaluation_tier` 无声明者、无"不得事后下调"条款** ⇒ 可合法省略必需项；且"哪些组件必需"在制度上空白 | §11；`strategy-evaluation.md:154-240` vs `:631-636` |
| **B-9** | **`quant-protocol.md` 双拷贝**（§0–§29 + 附录 A–F 逐字重复两次）⇒ 条款行号引证天然歧义，削弱项目"引用前必须 grep 行号"的纪律 | §19.1（实测 `# 0. Role`@9/@1211、`# 13. DSR`@462/@1664、`# 附录 A`@1027/@2891） |
| **B-10** | **`IS_Validate` 未被锁定**，且其使用规则未定义 ⇒ 存在"用准 OOS 调参"的合规空隙 | `data/processed/IS_Validate/segment_manifest.json`；§12.3 |
| **B-11** | **成本模型缺 funding**（协议 §37 对永续合约强制），而标的是 `BTC/USDT:USDT` 永续 | `quant-protocol.md:2655-2661` vs `wf_config.yaml`（无该字段） |
| **B-12** | **`trade_basis` 双口径并存**（positions vs closed）且无统一语义 ⇒ 直接污染 MC 的重采样单元、P10 的集中度分母、DSR 的收益口径 | §13.3；`projection.py:65-75` |
| **B-13** | **`starting_capital` 与 `init_cash` 异名并存**；协议零命中该概念 | §13.3；`ReasonCode.MISSING_STARTING_CAPITAL` vs `wf_config.yaml:init_cash` |
| **B-14** | **三条协议强制要求无归属阶段**（§28 Cost Sensitivity、§30 Equity Curve、§31 Complexity、§15 三段对比、§32 Failure Modes） | H-6 |
| **B-15** | **协议 §15.1 的 OOS 文件级隔离未实现**（改为逻辑分段 + 相位门），防护强度不同，且协议未承认该等价 | §13.6；`quant-protocol.md:1793-1794` |
| **B-16** | **"metrics.py 唯一权威"不在协议中** ⇒ 只读协议者无法得知该约束 | §13.2；`quant-protocol.md` 中 `metrics.py` 零命中 |

### P2 —— 可延期

| # | 问题 | 引证 |
|---|---|---|
| **B-17** | `WFE_DEFINITION` 在两处重复定义（`wfe.py:40` 与 `wfa.py:170`，字面同值），且 `phase2-p4-precheck-conflict-report.md:27` 声称"唯一…不存在多定义歧义"并引用 `walk_forward.py:687`，而**实际计算点是 `:714`**、生产取值来自 `wfa.py:170` ⇒ 该报告该条**已过期** | §19.2 |
| **B-18** | `trials.py:236-238` 的 `configured_trials` 引用不存在的列 `expected_configured` ⇒ 恒 `None`（§24 要求的分项计数永久缺失） | §10.4 |
| **B-19** | `search_space.yaml` 死配置（已含于 B-6，此处仅记其"文档优化"侧面） | §13.5 |
| **B-20** | `results.tsv` 表述不一致：`evaluation-implementation-gap-audit.md:33` 称"18 列，6 行（含 smoke）"，实测**数据行 5 条**（含表头共 6 行）；`EXP-20260922-05` 编号缺失 | §19.3 |
| **B-21** | `C` 标签在 P4 相关文档中被复用（预检 C1–C7 vs 收尾裁定 C1–C3） | §2 末 |
| **B-22** | `data/processed/IS/` 空目录（废弃命名残留）；`data/duckdb/` 空目录 | §13.6 |
| **B-23** | §6 的 Gross/Net 双报告未见产物字段（协议 §6 强制分别报告） | §13.3 末 |

> **未登记为 P0/P1 的事项**（按任务书纪律）：
> - `git` 缺失（项目非 git 仓库）—— 已由内容寻址 `code_version` 妥善替代，非缺陷。
> - 命名偏好类（如 `is_train` vs `train_start`）—— 属 P4 已裁定 C7，非阻塞。
> - 非生产路径 edge case（如 `engine.py`、`legacy.py`、`governance.py`、`wfo_adapter.py` 生产零调用）—— 见 §19.4，属"未接线"而非"缺陷"。

---

## 19. 登记册（CONFLICT / UNKNOWN / USER_DECISION_REQUIRED）

### 19.1 `CONFLICT`（共 10 项）

| ID | 冲突 | 双方 | 级别 |
|---|---|---|---|
| **CF-1** | P 编号映射 | `phase2-entry-gate.md` ↔ `phase2-p1-performance-audit.md` / `phase2-p4-walk-forward-audit.md` | **P0**（= B-1） |
| **CF-2** | `C` 标签复用（C1–C7 vs C1–C3） | 两套 P4 文档 | P2（= B-21） |
| **CF-3** | DSR 的 "P6" 所指不明 | `dsr-design.md:516,554` ↔ 两套编号 | **P0**（= B-1 的实例） |
| **CF-4** | DSR 的 `N` 口径 | `quant-protocol.md:1718` ↔ `dsr-design.md:230-234`；实测 35 vs 210 | **P0**（= B-3） |
| **CF-5** | P2/P3 无定义 | 全部 knowledge ↔ `reports/` 的编号清单 | **P0**（= B-5） |
| **CF-6** | search space 权威源 | `configs/search_space.yaml` ↔ `configs/wf_config.yaml:parameter_grid` | **P0**（= B-6） |
| **CF-7** | "什么算 trial"跨阶段语义 | `trials.py`（仅 `IS_SEARCH`）↔ 任务书 §八 第 10 条 | **P0**（= B-2） |
| **CF-8** | Trial Count 权威源 | `quant-protocol.md:1653`（写进 `results.tsv`）↔ `strategy-evaluation.md:766-768`（报告不得为权威源） | P1（= B-2 关联） |
| **CF-9** | tier 可事后下调 | `strategy-evaluation.md:154-240`（无禁止）↔ `:631-636`（对阈值有禁止） | P1（= B-8） |
| **CF-10** | OOS 文件级隔离 vs 逻辑分段 | `quant-protocol.md:1793-1794` ↔ `data/processed/*/segment_manifest.json` | P1（= B-15） |

### 19.2 已过期的历史论断（本次审查发现）

| 文档 | 论断 | 现状 |
|---|---|---|
| `phase2-p4-precheck-conflict-report.md:27` | "**WFE 定义唯一且已文档化**：`evaluation/wfe.py:40` … 与 `walk_forward.py:687` … 三者一致 … **不存在多定义歧义**" | **已过期**：`wfa.py:170` 存在第二处同值定义；实际计算点为 `walk_forward.py:714`；生产 payload 取 `wfa.py:170`（`walk_forward.py:1479`） |
| `phase2-entry-gate.md:9` | 门禁判定 `PHASE2_BLOCKED`（唯一硬阻断 B-1 = `deflated-sharpe` 包实现不符） | **已缓解**：后续裁定批准自研 DSR，`reports/dsr-implementation-audit.md:6` 判 `DSR_READY`（该报告的 α 口径编号仍在使用） |
| `reports/evaluation-implementation-gap-audit.md:33` | `results.tsv` "18 列，6 行（含 `EXP-20260922-06-smoke`）" | **不准确**：数据行 **5** 条（含表头共 6 行）；另 `EXP-...-05` 缺失 |

### 19.3 `UNKNOWN`（协议/文档无依据者，共 15 项）

1. `P1…P10` 的组件定义（`knowledge/` 零命中）
2. `evaluation_tier` 的声明者
3. DSR 是 candidate-level 还是 experiment-level
4. DSR 是否使用 OOS
5. DSR 是否影响 strategy acceptance
6. DSR 与 WFA aggregate 的关系
7. Monte Carlo 的输入来自 P1 还是 P2（仅 `INFERRED`）
8. Monte Carlo / Stress / OOS 评估 是否计入 Trial Count
9. Parameter Stability 在哪个段度量；是否可用 OOS
10. Parameter Stability 的 "selected parameter" 在 WFO 多窗情形下的语义
11. Regime 的定义方法、发现方法、标注方法
12. Stress 的场景来源与扰动幅度参数
13. Concentration 的 contribution 分母
14. Risk of Ruin 的统计输入与算法
15. `starting_capital`、`trade basis`、`closed trades`、`open trades`、`mark price` 的协议语义（协议零命中）

### 19.4 生产零调用模块登记（不是缺陷，但需知悉）

| 模块 | 状态 | 说明 |
|---|---|---|
| `evaluation/engine.py` | 导入但生产零调用 | 其声明的 `statistical.dsr_status = NOT_PERFORMED` **从不产出**（这正是"DSR 未接线"的机制性原因） |
| `evaluation/governance.py` | 生产零调用 | 其门职责已下沉到 `access.py`（`access.py:5-8` 自述） |
| `evaluation/legacy.py` | 生产零调用 | 历史兼容只读视图 |
| `evaluation/wfo_adapter.py` | 生产零调用 | WFO 只读桥接 |
| `evaluation/wfa.py` 的 `window_wfe()` / `wfa_summary()` | 定义但未被调用 | `window_contract`/`aggregate_wfa`/`wfa_contract_documentation`/`evaluation_tier_block` 已被调用 |

---

## 20. 停机声明

**本次审查到此完成，立即停止。**

本次**未**：修复任何发现的问题、修改代码、修改协议、修改配置、修改实验、创建 Trial Ledger、运行正式研究、
进入任何 Phase、接入 DSR、运行新的生产 WFO、安装新包。

**唯一写入**：本文件 `reports/phase2-overall-gate-review.md`。

**最终状态：**

> ## **`PHASE2_GATE_REVIEWED`**

含义：Phase 2 的统计依赖、数据流、OOS 边界、Trial Count 语义、DSR 接线位置与研究污染风险
已完成**一次性只读审查**，登记 **10 项 `CONFLICT`**、**15 项 `UNKNOWN`**、
**16 项 `USER_DECISION_REQUIRED`**（其中 **6 项 P0**）。

Phase 2 各组件状态**未因本次审查发生任何变化**：P1 `P1_READY`、P4 `P4_READY`（阶段关闭）、
P2/P3/P5/P6/P7/P8/P9/P10 全部保持 `NOT_PERFORMED`、DSR 保持 `NOT_PERFORMED`（算法 `DSR_READY`）。

**等待下一次明确授权**（含对 §18 中 P0 项的裁定）。
