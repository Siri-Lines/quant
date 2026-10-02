# Phase 2 Protocol Reconciliation —— 协议统一与研究规则收口

> **任务类型**：协议统一（Protocol Reconciliation），**不是 Phase 2 实施**
> **角色**：Quant Research Protocol Architect + Read/Design-Only Auditor
> **日期**：2026-09-24（UTC）
> **状态**：`PROTOCOL_RECONCILIATION_COMPLETE`
> **生产代码**：`NOT_MODIFIED` / **配置**：`NOT_MODIFIED` / **实验数据**：`NOT_MODIFIED` / **locked OOS**：`NOT_ACCESSED`

---

## 0. 只读纪律声明与授权边界

### 0.1 本轮做过的动作

| 动作类别 | 是否发生 | 说明 |
|---|---|---|
| 读取源码 / knowledge / reports / tests / 配置 / 历史实验元数据 | ✅ | 全部为只读 |
| 静态依赖分析、跨文件一致性比对 | ✅ | 无副作用 |
| 新建本报告（纯设计性 reconciliation report） | ✅ | 唯一新增交付物 |
| 修改「协议设计文档」（不改变生产行为） | ✅ | 见 §14.4：**未修改** `knowledge/quant-protocol.md` 与 `knowledge/strategy-evaluation.md`；仅在本报告中提出统一建议（`PROPOSED`，待用户批准） |
| 修改生产代码 / 配置 / `search_space.yaml` / 实验数据 | ❌ | **未发生** |
| 创建 Trial Ledger 文件 / 新研究实验 / 新 WFO 生产跑批 | ❌ | **未发生** |
| 接线 DSR / Monte Carlo / ParamStab / Regime / Stress / Concentration / RoR | ❌ | **未发生** |
| 访问或重写 locked OOS 数据 | ❌ | **未发生**；`configs/split_config.yaml` 的 `[2025-07-01, 2026-09-01)` 段全程未读取 |
| 为历史实验补造 `trial_id` / 猜测 trial count | ❌ | **未发生**；一律标 `UNKNOWN` |
| 因「方便实现」而改变已关闭阶段语义（Phase 1 / 1.5 / P1 / P4 / DSR） | ❌ | **未发生** |

### 0.2 权威输入（13 项）

| # | 输入 | 实际路径 | 本轮用途 |
|---|---|---|---|
| 1 | Gate Review | `reports/phase2-overall-gate-review.md`（1147 行） | 冲突清单 CF-1…CF-10、UNKNOWN 15 项、Blocking B-1…B-23 的上游来源 |
| 2 | P4 审计 | `reports/phase2-p4-walk-forward-audit.md` | 已关闭阶段事实 |
| 3 | P1 审计 | `reports/phase2-p1-performance-audit.md` | 编号口径 β 来源 |
| 4 | Phase 1 完结审计 | `reports/evaluation-engine-phase1-final-audit.md` | 编号口径 γ（优先级分层）来源 |
| 5 | Phase 1 设计 | `reports/evaluation-engine-phase1-design.md` | 指标层级分类来源 |
| 6 | DSR 设计 | `reports/dsr-design.md` | `N` 口径 ② 来源 |
| 7 | DSR 实施审计 | `reports/dsr-implementation-audit.md` | `DSR_READY` 事实 |
| 8 | `quant-protocol.md` | `knowledge/quant-protocol.md`（3807 行） | DSR/Trial/OOS 条款 |
| 9 | `strategy-evaluation.md` | `knowledge/strategy-evaluation.md`（1949 行） | tier / §24 / §25 / §42.3 |
| 10 | knowledge 目录 | `knowledge/*.md` + `knowledge/prompt/*.md` | Trial 定义、数据治理 |
| 11 | configs | `configs/*.yaml`（3 份） | 生效值 vs 死配置 |
| 12 | quantlab 源码 | `scripts/quantlab/**/*.py` + `scripts/*.py` | 契约与实现的唯一事实来源 |
| 13 | 测试 | `tests/**/test_*.py`（23 个） | 冻结的行为事实 |

> **文件映射说明**：任务书列举的文件名与仓库实际文件名**完全一致**（无映射差异）。任务书提到的 `configuration-protocol.md` **不存在**，其实际所指为 `knowledge/quant-protocol.md` 的**附录 H**（`# 附录 H：配置文件规范（Configuration Protocol）`，`:3068`）。

### 0.3 本轮的「不裁定」纪律

- 所有需要**选择**的地方，一律写成 `Option A / B / C` + `USER_DECISION_REQUIRED`，**不替用户选**。
- 所有**未知**一律写 `UNKNOWN`，**不得**用一个「看起来合理」的值填进协议。
- 所有需要**改生产代码才能解决**的事项，一律写 `IMPLEMENTATION_REQUIRED`，**不修**。
- 已关闭阶段（Phase 1 `P1_READY`、Phase 1.5 `INFRASTRUCTURE_CLOSED`、DSR `DSR_READY`、P1 `P1_READY`、P4 `P4_READY`）的结论**不重新质疑**。

---

## 1. Executive Summary

### 1.1 一句话结论

> **项目当前并不缺实现，缺的是「谁是谁、谁算几次、谁读哪段数据」这三条单一权威定义。**
> 本报告把这三条拆成可裁定的选项，并证明：**在裁定完成前，P2/P3/P5/P6/P7/P8/P9/P10 中的任何一项开工都会固化互相矛盾的语义。**

### 1.2 六项 P0（必须先裁定）

| # | 问题 | 一句话 | 状态 |
|---|---|---|---|
| **P0-1** | **P 编号三义** | `P1…P10` 在仓库里有**三套互不相同**的含义（α 门禁 / β P1·P4 审计 / γ 优先级分层），任何「实现 P5」都无法确定交付物 | `CONFLICT` CF-1 / CF-2；待 D1 裁定 |
| **P0-2** | **Trial 语义矩阵未定** | 只有 `IS_SEARCH` 一种 `trial_kind`；MC 模拟 / 参数扰动 / 压力场景 / OOS 评估 / 定稿重跑**是否算 trial 全部未定义** | `CONFLICT` CF-7；待 D2 裁定 |
| **P0-3** | **DSR 的 `N` 差 6 倍** | 同一份历史研究：`N=35`（去重组合）vs `N=210`（逐窗累计）；DSR 对 `N` 单调 ⇒ 结论直接翻转 | `CRITICAL SEMANTIC CONFLICT` CF-4；待 D3 裁定 |
| **P0-4** | **真 OOS 从未评估，IS_Validate 从未评估** | P4 的「oos_*」是 `IS_Train` **内部**滚动留出；locked OOS（427 天）与 `IS_Validate`（90 天）**全部零读取** | 事实（非冲突）；待 D4/D5 术语与流程裁定 |
| **P0-5** | **P2 / P3 在任何规范中都没有定义** | `P[0-9]+` 在 `knowledge/` 全目录**零命中**；P2 Risk 与 P1 引擎重叠 7/11 项且无边界依据 | `CONFLICT` CF-5 / CF-6；待 D6/D7 裁定 |
| **P0-6** | **Search Space 权威源未定** | `configs/search_space.yaml` 是**死配置**（无脚本消费），其 16 组与生效 `wf_config.parameter_grid` 的 36 组**数值矛盾** | `CONFLICT` CF-6 / H-5；待 D8 裁定 |

### 1.3 本轮新增发现（Gate Review 未登记）

| # | 发现 | 依据 | 级别 |
|---|---|---|---|
| **N-1** | 三份 `configs/*.yaml` 的 `config_version` **全部是同一个字符串** `CONFIG-20260922-V01` ⇒ 无法跨文件区分版本 | `sha256` 不同但版本号相同（`search_space.yaml`=`1bc55a8d…`、`split_config.yaml`=`972d5280…`、`wf_config.yaml`=`1a7c6f16…`） | `IMPLEMENTATION_REQUIRED`（IR-1） |
| **N-2** | `scripts/walk_forward.py` **不在** `code_version` 覆盖范围内 | `versioning.py:56-58` `CODE_VERSION_SCOPE_INCLUDE = ("scripts/quantlab/**/*.py",)` | `IMPLEMENTATION_REQUIRED`（IR-2） |
| **N-3** | `quant-protocol.md` 的双拷贝**经全量逐节比对确认无语义差**（37 对重复一级标题，36 对逐字相同，唯一差异为 frontmatter 粘连符） | 按一级标题切节 + body sha256 比对；差异行 `:1203` = `'并视为潜在研究诚信问题。---'` | 降级为 `P2`（可延期，仅行号引证不便） |
| **N-4** | `WFE_DEFINITION` 在两处重复定义且**字面同值**（`wfe.py:40` 与 `wfa.py:170`）⇒ 不是歧义而是冗余；但 `walk_forward.py` 的实际计算点 `:714` 与预检报告声称的 `:687` 不符 | 实测 | 已过期论断（§14.3） |
| **N-5** | 11 个与登记册相关的 `ReasonCode` **全部已存在**于 39 个码中 ⇒ 本轮**不需要新增任何 ReasonCode** | 实测 `len(ReasonCode)==39` | 事实（降低实施成本） |

### 1.4 结论：本轮**不产生**任何可执行结论

本报告的全部输出都是**选项与建议**。**没有用户裁定，不得进入 Phase 2 实施。**

---

## 2. Current Phase State

> 本节只陈述**已关闭**的事实，不重新论证、不重新质疑。

| 阶段 / 组件 | 状态 | 关闭依据 | 本轮是否改动 |
|---|---|---|---|
| Phase 1 Evaluation Engine | `P1_READY` | `reports/evaluation-engine-phase1-final-audit.md` | ❌ 未改 |
| Phase 1.5 Infrastructure | `INFRASTRUCTURE_CLOSED` | `reports/evaluation-engine-phase1.5-closure.md` | ❌ 未改 |
| DSR 算法 | `DSR_READY`（算法就绪，**生产接线 `NOT_PERFORMED`**） | `reports/dsr-implementation-audit.md` | ❌ 未改 |
| P1 Performance | `P1_READY`（25 项指标 = 17 契约 + 8 支撑） | `reports/phase2-p1-performance-audit.md` | ❌ 未改 |
| P4 Walk-Forward | `P4_READY`（三项收尾裁定已落地） | `reports/phase2-p4-walk-forward-audit.md` | ❌ 未改 |
| P2 Risk | `NOT_PERFORMED` | — | ❌ 未改 |
| P3 OOS 单次评估 | `NOT_PERFORMED` | — | ❌ 未改 |
| P5 Monte Carlo | `NOT_PERFORMED` | — | ❌ 未改 |
| P6 Multiple Testing | `NOT_PERFORMED` | — | ❌ 未改 |
| P7 Parameter Stability | `NOT_PERFORMED` | — | ❌ 未改 |
| P8 Regime | `NOT_PERFORMED` | — | ❌ 未改 |
| P9 Stress | `NOT_PERFORMED` | — | ❌ 未改 |
| P10 Concentration / Risk of Ruin | `NOT_PERFORMED` | — | ❌ 未改 |
| DSR production wiring | `NOT_PERFORMED` | — | ❌ 未改 |
| Autonomous Discovery | `NOT_PERFORMED` | — | ❌ 未改 |

### 2.1 冻结的运行时事实（本轮实测复核）

| 事实 | 值 | 命令 / 位置 |
|---|---|---|
| 测试基线 | `637 passed / 0 failed / 0 error / 0 skipped` | 上一轮裁定落地后；测试 ID 集合相对 634 基线 **+3 且 0 缺失** |
| `code_version` | `7b533472…` | `quantlab.versioning.code_version_hash()`（裁定落地后） |
| `data_version` | `c20c4abc4836f705f6cc0a1fb9e9c4ca0cbaf687a4098218cbcf26bd289ee16b` | `data/manifests/manifest.json` |
| `results.tsv` | sha256 `5d5328eb9546ed1d6ae9c98bcc82df53405bebbb4a7acfa90db36f5419f11595`，**18 列 / 5 数据行** | 实测 |
| `svgresults.tsv` | **不存在** | `ls` → No such file |
| `experiments/trial_ledger.tsv` | **不存在** | `ls experiments/` → 恰 6 文件 |
| `experiments/` | 恰 **6** 个文件（`walk_forward_{rolling,expanding}{.json,_windows.csv,_is_trials.csv}`），全部 `2026-09-22 18:45` | 实测 |
| `_is_trials.csv` | 每个 **210 数据行 / 6 窗 / 每窗 35 组合 / 去重 35 组合** | 实测 `211` 行含表头 |
| locked OOS 段 | `[2025-07-01, 2026-09-01)`，427 天 / 10248 bars，`read_allowed_research_phase=False` | `configs/split_config.yaml`；`data/processed/OOS/segment_manifest.json` |
| `IS_Validate` 段 | `[2025-04-01, 2025-06-30)`，90 天 / 2160 bars，`read_allowed_research_phase=**True**` | 同上 |
| `IS_Train` 段 | `[2024-01-01, 2025-03-31)` | 同上 |
| `ReasonCode` | **39** 个成员 | 实测 |
| `FAILED_REASON_CODES` | **6** 个；`OOS_BOUNDARY_VIOLATION` ∉ 该集合 | `schema.py:218-227` |
| `oos_integrity_status` 枚举 | `OK` / `VIOLATION` / `NOT_ASSESSED` —— **已 ratified** | `wfa.py`；`strategy-evaluation.md` §42.3.1 |

---

## 3. P Numbering Conflict Matrix

### 3.1 三套口径

| 口径 | 来源 | 性质 |
|---|---|---|
| **α** | `reports/phase2-entry-gate.md` | 组件编号（门禁报告） |
| **β** | `reports/phase2-p1-performance-audit.md:28`、`reports/phase2-p4-walk-forward-audit.md:279` | 组件编号（P1/P4 审计） |
| **γ** | `reports/evaluation-engine-phase1-final-audit.md:895`、`reports/evaluation-implementation-gap-audit.md:1201-1225` | **优先级分层**（P0/P1/P2/P3 = 严重度，非组件） |

> **γ 的证据（本轮新采）**
> - `reports/evaluation-engine-phase1-final-audit.md:895`：`## 16. P0 / P1 / P2 / P3 Classification` —— 分类维度是**严重度**。
> - `reports/evaluation-implementation-gap-audit.md:1201-1204`：`P1-1 Monte Carlo` / `P1-2 Parameter Stability` / `P1-3 Multiple Testing + Trial Count 权威源` / `P1-4 DSR`；`:1213 P2-1 Regime Analysis`；`:1225 P3-1 OOS 锁的执行层强制`。
> - ⇒ γ 的 `P1/P2/P3` 是**实施优先级**，与组件 ID 完全正交。**这是一个独立的命名空间，不得与 α/β 混用。**

### 3.2 α vs β 差异矩阵

| 组件 ID | 口径 α（门禁） | 口径 β（P1/P4 审计） | 用户本轮任务书 | 冲突 |
|---|---|---|---|---|
| P1 | Performance | Performance | Performance | 一致 |
| **P2** | **Monte Carlo** | **Risk** | Risk / Single Evaluation | **冲突** |
| **P3** | **Parameter Stability** | **OOS 单次评估** | OOS Single Evaluation | **冲突** |
| P4 | Walk-Forward | Walk-Forward | Walk-Forward | 一致 |
| **P5** | **Multiple Testing** | **Monte Carlo** | Monte Carlo | **冲突** |
| **P6** | **DSR** | **Multiple Testing** | Multiple Testing / DSR | **冲突** |
| **P7** | **Regime** | **Parameter Stability** | Parameter Stability | **冲突** |
| **P8** | **Stress** | **Regime** | Regime | **冲突** |
| **P9** | **Concentration** | **Stress** | Stress | **冲突** |
| **P10** | **Risk of Ruin** | **Concentration / Risk of Ruin** | Concentration / Risk of Ruin | **冲突** |

**引证（逐字）**
- α：`phase2-entry-gate.md:80`「Monte Carlo … 属 Phase 2 的 **P2 交付物**」；`:82`「parameter stability … 属 Phase 2 的 **P3 交付物**」；`:118`「P5 Multiple Testing、P6 DSR」；`:81`「DSR … 属 Phase 2 的 **P6 前置**」；`:128-129`「P7（Regime）… P8 … P9 … P10」。
- β：`phase2-p1-performance-audit.md:28`「`P2 Risk`、`P3 OOS/Generalization`、`P4 Walk-Forward 增强`、`P5 Monte Carlo`、`P6 Multiple Testing`、`P7 Parameter Stability`、`P8 Regime`、`P9 Stress`、`P10 Concentration/Risk of Ruin`、`Autonomous Discovery` — **全部零实现**。」

### 3.3 全仓搜索证据

`P1…P10` 作为「组件 ID」的字符串仅出现在 **reports/ 与 scripts/quantlab/ 的文档串/常量名**中；在 `knowledge/` 全目录**零命中**：

| 搜索 | 结果 |
|---|---|
| `grep -n 'P[0-9]+' knowledge/` | **No matches** |
| `grep -rn 'Phase' knowledge/` | **No matches**（协议不含「Phase」概念） |
| `grep -rn 'Trial Ledger' knowledge/` | **No matches** |
| `grep -rn 'metrics.py' knowledge/` | **No matches** |
| `grep -rn 'trials_count' knowledge/` | 命中 `quant-protocol.md:1653`（仅此一处，§12.1 表头字段） |

> **关键推论**：协议层**从未定义**任何 `P<n>` 组件，也从未使用「Phase 2」这一概念。⇒ 组件编号是**项目自建的管理层概念**，其权威源**只能是用户裁定**，不可能「从协议推导出来」。

### 3.4 附带冲突：`C` 标签复用（CF-2）

| 文档 | C 标签含义 |
|---|---|
| `phase2-p4-precheck-conflict-report.md` | C1=`evaluation_tier` 词汇表、C2=ReasonCode 缺口、C3=两谓词、C4=CAGR、C5=wfe 字段、C6=`engine.py`、C7=命名 |
| `phase2-p4-walk-forward-audit.md:263-265` | C1=`window_boundary_reason`、C2=`oos_integrity_status` 枚举、C3=两谓词 |

⇒ 同一字母指向不同事项；仅影响可读性，不影响正确性。级别 `P2`。

---

## 4. Trial Semantics

### 4.1 唯一权威定义（协议层）

`knowledge/autonomous-discovery.md:184`（**协议中唯一的 Trial 定义来源**）：

> `A Trial（试验） is any distinct strategy configuration that produces a measurable research result.`

配套强制条款：
- `autonomous-discovery.md:186-209`：trial 含 6 要素（strategy logic / parameter configuration / data version / execution assumptions / cost assumptions / evaluation period）；Minimum fields 12 项（`Experiment_ID / Trial_ID / Strategy_Family / Strategy_Name / Parameter_Set / Data_Version / IS_Performance / Validation_Performance / OOS_Performance / Status / Timestamp`）。
- `autonomous-discovery.md:210-233`（§9 Trial Count Integrity）：必须维护 **cumulative Trial Count**；须含 successful / unsuccessful / rejected trials、parameter variants、discarded strategies、failed hypotheses that generated valid backtest results；**「especially important for Multiple Testing and DSR」**。
- `autonomous-discovery.md:235-243`（§10）：全部实验写入 `results.tsv`，**append 不 overwrite**。
- `strategy-evaluation.md:742-768`（§24）：6 分项 `configured_trials / executed_trials / valid_trials / selected_trials / failed_trials / rejected_trials`；`:766-768`「The final report is a presentation layer. It must never become the source of truth for Trial Count.」
- `strategy-evaluation.md:716-738`（§23）：`:736-738` 不得静默移除失败试验。
- `quant-protocol.md:1718`（§13 DSR 段）：「25 个参数组合就是 25 次 trials，不是 1 次」。
- `quant-protocol.md:1653`（§12.1）：`results.tsv` 表头含 `trials_count`。

### 4.2 **Trial Semantics Matrix**（11 + 2 类操作 × 5 列）

> **纪律**：下表中「Trial?」「Counts toward DSR N?」「Has trial_id?」三列若**在协议/代码中找不到依据**，一律写 `UNDEFINED` 并标 `USER_DECISION_REQUIRED`，**不填猜测值**。

| # | 操作 | 是否算 Trial？ | `trial_kind`（现值 / 建议候选） | 计入 DSR `N`？ | 是否有 `trial_id`？ | 依据 / 缺口 |
|---|---|---|---|---|---|---|
| T-01 | **IS 网格内一次回测**（固定窗、固定组合） | **是** | `IS_SEARCH`（**现实现值**） | ✅（当前 `executed_trials` 口径） | ✅ `f"{run_id}/{window_id}/{fast}x{slow}"` | `walk_forward.py:924-925`；`trials.py:132` |
| T-02 | **WFO 逐窗参数搜索**（一窗内的全部组合） | **是**（展开为 T-01 的集合） | `IS_SEARCH` | ✅ 同 T-01 | ✅ | `walk_forward.py:882-959` |
| T-03 | **WFO 窗口本身** | **否** | — | ❌ | ❌（`window_id` 是行属性） | `walk_forward.py:924`；Gate Review §10.2 第 4 问 |
| T-04 | **Multiple Testing 的假设检验** | `UNDEFINED` | 建议候选 `MULTIPLE_TESTING`（**未注册**） | ⚠️ 它**消费** `N`，**不产生** `N` | n/a | §23 未规定记录义务；`CONFLICT` CF-7 |
| T-05 | **DSR 的一次计算** | `UNDEFINED` | 建议候选 `STATISTICAL`（**未注册**） | ⚠️ 它**消费** `N` | n/a | §25 未规定记录义务 |
| T-06 | **Monte Carlo 单次重采样（simulation）** | `UNDEFINED` | 建议候选 `MONTE_CARLO`（**未注册**） | ⚠️ `UNDEFINED` —— **这是 CF-7 的核心争点** | `UNDEFINED` | §17/§18 未提 trial 记录 |
| T-07 | **Parameter Stability 单次邻域扰动回测** | `UNDEFINED` | 建议候选 `PARAMETER_PERTURBATION`（**未注册**） | ⚠️ `UNDEFINED` | `UNDEFINED` | §19/§20 未提 trial 记录 |
| T-08 | **Regime 分层分析** | `UNDEFINED` | 建议候选 `REGIME_SLICE`（**未注册**） | ⚠️ `UNDEFINED` | `UNDEFINED` | §26 未提 |
| T-09 | **Stress 单次场景回测**（成本/执行扰动重跑） | `UNDEFINED` | 建议候选 `STRESS_SCENARIO`（**未注册**） | ⚠️ `UNDEFINED` | `UNDEFINED` | §27 未提 |
| T-10 | **Concentration 分析** | `UNDEFINED` | 建议候选 `CONCENTRATION`（**未注册**） | ⚠️ 分析而非实验；倾向 ❌ | `UNDEFINED` | §29 未提 |
| T-11 | **OOS 单次终局评估** | `UNDEFINED` | 建议候选 `OOS_EVALUATION`（**未注册**） | ⚠️ `UNDEFINED`；**倾向 ❌**（它是**终局消费**，不是搜索假设） | `UNDEFINED` | §15/§16 未提 trial 记录；`data/processed/OOS/segment_manifest.json:unlock_condition` 明言「只读一次」 |
| T-12 | **定稿重跑 / 复现跑（reproduction run）** | `UNDEFINED` | 建议候选 `REPRODUCTION`（**未注册**） | ⚠️ **倾向 ❌**（复现不产生新假设） | `UNDEFINED` | §33/§34 未提 |
| T-13 | **历史不可恢复项**（账本建立前的 WFO 运行） | **不得补造** | n/a | **永久 `UNKNOWN`** | ❌ `trial_id = UNKNOWN` | `trials.py:253-298`（`attributable = 0` 硬编码、`per_experiment_trial_count = UNKNOWN`、`:297` 禁止补造）；`phase2-entry-gate.md:118` |

### 4.3 三个计数的**必须分离**（任务书要求）

| 计数 | 定义（建议 canonical） | 当前实现 | 可否从现有产物重建 |
|---|---|---|---|
| **Execution Count**（执行次数） | **底层引擎被调用的次数**（含同一组合在不同窗的重复调用） | 无独立实现；`executed_trials = len(df)` 近似 | 历史：`_is_trials.csv` 行数 = 210（rolling）——**但无法归属 experiment_id** |
| **Trial Count**（试验数） | **distinct strategy configuration × 产生可测研究结果的次数**（协议 §8 定义） | `trials.py:233 total_trials = len(df)` | 同上 |
| **DSR `N`** | DSR 的**选择压力**输入 = 独立假设个数 | `dsr.trial_count_from_ledger` → `executed_trials` | **`UNDEFINED`（CF-4 核心）** |

> **三者当前的实际关系**：`Execution Count == Trial Count == 210`（`executed_trials = len(df)`），而 `DSR N` 在 `dsr-design.md` 下**被指定取 `executed_trials` = 210**，与协议 §13 的「25 组合 = 25 trials」组合语义（= 35）**直接冲突**。
> ⇒ **`CONFLICT`（CF-4 / CF-7）**：三者在**定义上必须分离**，在**实现上目前被合并**。

### 4.4 跨阶段语义分叉风险（P0）

当前状态：账本只有 `IS_SEARCH` 一种 `trial_kind`；P3/P5/P7/P9 **各自是否需要写账本、以何种 `trial_kind` 写入，全部 `UNDEFINED`**。
⇒ 在裁定「什么算一个 trial」之前，**P6/DSR 无法接线**，且 P5/P7/P9 的实现会各自固化互不兼容的语义。
⇒ **建议：裁定前不得实现 P5/P6/P7/P9 中任何一项。**

---

## 5. DSR N Definition

### 5.1 问题陈述

DSR 的 `N`（Trial Count）是**唯一**的选择压力输入。DSR 对 `N` 单调（`N` ↑ ⇒ `E[max z]` ↑ ⇒ DSR ↓）。
同一份历史研究（`experiments/walk_forward_rolling_is_trials.csv`）实测：**去重 35 组，逐窗累计 210 行，窗口 6**。

### 5.2 三种候选定义

| 口径 | 定义 | 历史实测值 | 支持文本 | 反对文本 |
|---|---|---|---|---|
| **Option A —— `N` = 逐窗累计执行数** | 每次 (窗口 × 组合) 回测都算一次独立假设 | **210** | `dsr-design.md:230-234`「N = 已尝试的 trial 总数（含全部状态）… 搜索 001..500 选中 500 ⇒ N = 500」；`dsr-implementation-audit.md:83-84`；`trials.py:239 executed_trials` | 协议 §13.1 的组合语义；§24 要求区分 `configured/executed/valid/selected` |
| **Option B —— `N` = 去重参数组合数** | 同一组合在不同窗只算一次 | **35** | `quant-protocol.md:1718`「25 个参数组合就是 25 次 trials，不是 1 次」；`trials.py:118` `param_hash()` docstring「用于去重与**有效独立试验数**估计」；`trials.py:243 n_param_hashes` | `dsr-design.md` 未采用此口径 |
| **Option C —— `N` 分层** | 按 `trial_kind` 分层：`N = N_is_search + N_perturbation + …`，DSR 只取「搜索类」子计数 | 需**先裁定 T-06/T-07/T-09 是否算 trial** | §24 的 6 分项精神；§23 不得静默移除 | 无现成实现；`dsr.trial_count_from_ledger` 只读 `executed_trials` |

### 5.3 量化差异

```text
executed_trials (A)  = 210
n_param_hashes  (B)  = 35
A / B = 6.0 = 窗口数（n_windows = 6）
```

### 5.4 **`N` 必须可审计重建**（任务书 §5 强制）

| 要求 | 当前满足度 | 缺口 |
|---|---|---|
| 可**审计**地从 Trial Ledger 重建 | ⚠️ **机制上可**（`trials.counts(experiment_id)` 可算 A 与 B） | **文件不存在**（`experiments/trial_ledger.tsv`） |
| **不得**手工输入 | ✅ 无手工输入路径 | — |
| **不得**猜测 | ✅ `dsr.trial_count_from_ledger` 缺失即 `TRIAL_COUNT_NOT_CREDIBLE` | — |
| **不得**等于「已选策略数」 | ✅ 现有实现不取 1 | — |
| 历史 `N` | ❌ **永久 `UNKNOWN`** | `trials.historical_assessment()`：`attributable = 0`（`_is_trials.csv` 无 `experiment_id` 列、文件名只含 method ⇒ 多次运行互相覆盖） |

> ⇒ **任何对既有 WFO 产物的 DSR 都是不可计算的**，除非用户另行裁定（例如「以 210/35 之一作为历史近似」或「历史 DSR 永久 `NOT_PERFORMED`」）。

### 5.5 `CRITICAL SEMANTIC CONFLICT` 声明

> **`CRITICAL SEMANTIC CONFLICT`（CF-4，P0）**
> DSR 的 `N` 在 Option A（210）与 Option B（35）下**相差 6 倍**，且二者在项目内**各有文本支持、互相矛盾、无第三方权威裁决**。
> **在 `N` 口径裁定前，DSR 不得接线，Multiple Testing 不得实现，任何引用 DSR 的报告不得出具。**

---

## 6. Search Space Authority

### 6.1 七问七答

| # | 问题 | 答案 | 依据 |
|---|---|---|---|
| 1 | **谁是 search space 的权威？** | **`configs/wf_config.yaml` 的 `walk_forward.parameter_grid`**（生效值） | `walk_forward.py:363` `grid = wf.get("parameter_grid") or {}`；`:365` 缺失即 `ValueError` |
| 2 | **`configs/search_space.yaml` 是否被消费？** | **❌ 否** —— 全仓 `grep` 零消费点；**死配置** | `grep -rn 'search_space' scripts/` → 无命中 |
| 3 | **二者数值是否一致？** | **❌ 不一致**：`search_space.yaml` 声明 `fast_period [8,12,16,20] × slow_period [24,32,40,50]` = **16 组**，`max_trials_total: 16`；生效 `parameter_grid` = `fast_window [5,8,10,12,15,20] × slow_window [20,26,30,40,50,60]` = **36 组**（`require_fast_lt_slow: true` 后实际启用 **35** 组） | 实测两文件 |
| 4 | **`max_candidates` / `max_trials_total` 是否被强制？** | **❌ 否** —— 无脚本读取；`autonomous-discovery.md:138-146` 的「每 discovery stage 默认最多 3 候选」为**提示性 heuristic**，非硬门 | `grep` 零消费 |
| 5 | **参数网格是如何生成的？** | 直接从 `wf_config.yaml` 读入后做**笛卡尔积** + `require_fast_lt_slow` 过滤；**不经过** `search_space.yaml` | `walk_forward.py:363-365`、`:1093`（smoke 覆盖）、`:1516`（产物回显 `parameter_grid`） |
| 6 | **是否可以事后扩大 search space？** | **协议禁止**：`autonomous-discovery.md:59-82` 禁止 `increase search space solely because the initial search failed` | 逐字 |
| 7 | **search space 变更是否影响 `N`？** | **必然影响**（`N` = 网格大小 × 窗口数），但**当前无版本标识能证明「哪次运行用了哪个网格」** | 见 6.2 |

### 6.2 **新增设计（仅设计，未实施）**：search space 版本化三件套

> **纪律**：以下为**设计提案**，不写入任何生产代码；是否采纳由 D8 裁定。

| 字段 | 类型 | 语义 | 计算规则（建议） |
|---|---|---|---|
| `search_space_version` | `str` | 人工声明的网格版本号，如 `"SS-20260924-V01"` | 与 `config_version` 解耦；**每次网格变更必须递增** |
| `search_space_hash` | `str` (sha256) | 对**生效网格**（笛卡尔积后、过滤后的参数元组集合，排序后序列化）取哈希 | 规范化：`sorted` 参数元组 → 稳定 JSON（`sort_keys=True, separators=(",",":")`）→ sha256 |
| `parameter_grid_hash` | `str` (sha256) | 对**原始网格定义**（过滤前，即 `parameter_grid` 原文）取哈希 | 同上，但保留未过滤定义 |

**与 `param_hash()` 的区别**（`trials.py:118`）：`param_hash` 是**单个组合**的指纹；上述三者是**整个搜索空间**的指纹。二者不可互相替代。

**当前缺口**：`walk_forward.py:1516` 只回显 `parameter_grid` **原文**，**无哈希、无版本号** ⇒ 无法从产物证明「这次运行用的是哪一套网格」（除人工比对 sha256）。

### 6.3 `CRITICAL` 声明

> `CONFLICT`（CF-6 / H-5，P0）：**死配置 vs 生效网格并存且数值矛盾**。
> 若实现 P7（Parameter Stability）时误用 `search_space.yaml` 的 **16 组**邻域，会**静默改变研究范围**（相对于历史的 35 组），且**无任何产物能暴露这一变更**。

---

## 7. Evaluation Tier Taxonomy

### 7.1 四个**必须解耦**的概念

| 概念 | 权威来源 | 取值域 | 语义 | 现状 |
|---|---|---|---|---|
| **Protocol Evaluation Tier** | `strategy-evaluation.md` §4（`:154-240`） | `EXPLORATORY` / `MAJOR_CANDIDATE` / `FINAL_CANDIDATE` | **声明「哪些组件为必需」的选择器**；须在评估**开始前**声明（`:156`） | **无声明者**；`PROTOCOL_EVALUATION_TIER = None`（`contracts.py:135`） |
| **Internal Metric Tier** | `contracts.py:117` | `CORE`（当前）/ `ROBUSTNESS` / `STATISTICAL` / `FULL`（`DEFERRED_TIERS`） | **指标集合的内部分层**，用于渐进式实现 | `INTERNAL_METRIC_TIER = "CORE"` |
| **Research Phase** | `status.py:262/265` | `RESEARCH` / `FROZEN_EVALUATION` | **数据访问相位**（决定能否读 locked OOS） | 由 `access.declare_process_phase()` 声明 |
| **Completion Status** | `status.py` | `P1_READY` / `P4_READY` / `NOT_PERFORMED` / `INFRASTRUCTURE_CLOSED` … | **阶段的完成度** | 见 §2 |

### 7.2 禁止混用（已 fail-closed 的部分）

> **已实施铁律**：`INTERNAL_METRIC_TIER` **不得冒充** Protocol Evaluation Tier；违反即 `ProtocolTierError`（fail-closed）。
> 依据：`contracts.py:153 validate_protocol_evaluation_tier()`；`tests/unit/test_p4_wfa_contract.py:64 test_c1_internal_tier_is_not_a_protocol_tier`、`:120 test_c1_engine_payload_never_emits_internal_tier_as_evaluation_tier`。

### 7.3 未解决的政策缺口

| 缺口 | 依据 | 级别 |
|---|---|---|
| **谁声明 tier？在哪个流程节点？** | 无文本指定；无 setter | `USER_DECISION_REQUIRED`（D9） |
| **tier 是否依赖 P1/P2/P3/P4？** | **否，且不得**（方向是 `tier → 组件必需性`，反向即泄漏） | 已明确（`strategy-evaluation.md:164-240`） |
| **是否禁止「事后下调 tier」？** | **协议无此禁止**。对照：§20 对 robustness threshold 明文禁止 `selected after seeing the final result`（`:636`），§4 无同类条款 | `CONFLICT` CF-9 |
| **是否要求所有 Phase 2 产物携带 tier（或显式 `NOT_PERFORMED` 理由）？** | 未规定 | `USER_DECISION_REQUIRED`（D9） |

**结构性后果**：由于**没有任何产物声明 tier**，当前**无法判定任何已完成评估的「必需集」是什么**。
对 P2–P10 而言，「哪些组件必须做」在制度上是**空白**。

---

## 8. IS / Validate / OOS Model

### 8.1 三段定义（现状，实测）

| 段 | 区间（半开 `[start, end)`，UTC） | 天数 / bars | `read_allowed_research_phase` | 锁定 |
|---|---|---|---|---|
| `IS_Train` | `[2024-01-01, 2025-03-31)` | — | **`True`** | ❌ 未锁 |
| `IS_Validate` | `[2025-04-01, 2025-06-30)` | 90 天 / 2160 bars | **`True`** | ❌ **未锁** |
| `OOS`（locked） | `[2025-07-01, 2026-09-01)` | 427 天 / 10248 bars | **`False`** | ✅ 锁（`lock.policy = OOS_LOCKED_DURING_RESEARCH`） |

**锁定判据**：`is_locked_in_research ⟺ read_allowed_research_phase is False`（`access.py:354-355`）。**缺省 / `None` 不锁定。**
**`unlock_condition`（逐字）**：`仅在参数冻结并通过 IS_Validate 后，方可读取一次做终局评估`。

### 8.2 ⚠️ 关键裁定点：P4 的「OOS」属于哪一类？

**事实**：`configs/wf_config.yaml`（`start=2024-01-01`、`is_length_days=150`、`oos_length_days=30`、`step_days=30`、`n_windows=8`）推算出的 8 个窗口，**train 与 test 全部落在 `IS_Train` 之内**（最晚 test 结束 `2025-01-25` < `IS_Train` 端点 `2025-03-31`）。

⇒ P4 产物的 `oos_sharpe` / `oos_*` **不是**项目的 locked OOS 段绩效，而是 **`IS_Train` 内部滚动留出（rolling holdout）**。

| P4 的「OOS」应归为何类？ | 含义 | 支持 | 反对 |
|---|---|---|---|
| **`IN_SAMPLE_HOLDOUT`** | 段内留出，仍属样本内；**不得**作为泛化证据 | ✅ 与 §8.2 推算一致；§35 证据层级把 OOS 置于第 2/3 级，段内留出够不上 | — |
| **`TRUE_OOS`** | 项目 locked OOS 段 | ❌ **无任何依据** | ❌ 数据域不相交 |

> ⇒ **P4 的「OOS」= `IN_SAMPLE_HOLDOUT`**（本报告判定），**禁止**把它自动称为 `TRUE_OOS`。

### 8.3 术语候选（**最终由用户裁定**，D4）

| 候选名 | 语义 | 优点 | 风险 |
|---|---|---|---|
| `WFA_HOLDOUT` | 明确是「WFA 的窗内留出」 | 与 WFA 术语链一致 | 仍含「holdout」字面，可能被误读为真留出 |
| `ROLLING_VALIDATION` | 强调「滚动验证」 | 贴合 `method: rolling` | 与 `IS_Validate` 段名冲突 |
| `IN_SAMPLE_ROLLING_HOLDOUT` | 最精确、最冗长 | 语义无歧义 | 冗长；需全局改名 |

> **本报告不选择**；仅在 §19 的 canonical 提案中标注 `PROPOSED_NAME = WFA_HOLDOUT`（待批准）。

### 8.4 真正 OOS 的**必须流程**（任务书 §9 要求，**设计**）

```text
IS_Train
   │
   ▼
Research                       （相位 = RESEARCH；只能读 IS_Train / IS_Validate）
   ├── 策略搜索 / 参数搜索
   └── WFA / MC / Parameter Stability / Regime / Stress   （全部在 IS 侧）
   │
   ▼
Parameter Selection            （从 IS 侧结果中选出一组参数）
   │
   ▼
IS_Validate 评估               （在 [2025-04-01, 2025-06-30) 上**评估一次**）
   │  ← ⚠️ 当前从未执行（H-1）
   ▼
Freeze                         （声明参数冻结；写入 FREEZE_DECLARATION_REQUIRED 的门）
   │
   ▼
LOCKED_OOS                     （相位 = FROZEN_EVALUATION；**只读一次**）
   └── 唯一合法读者 = P3 OOS 单次评估
```

**当前缺口**：
1. `IS_Validate` 从未被评估 ⇒ **Freeze 的前置从未满足**；
2. **无任何代码强制「参数冻结」**（`FREEZE_DECLARATION_REQUIRED` 是 ReasonCode，但无生产调用） ⇒ 存在「未冻结就读 OOS」的合规空隙；
3. locked OOS 从未被读取（427 天全部未用）。

### 8.5 `IS_Validate` 的 +8 问（任务书 §10，**设计**）

| # | 问题 | 建议答案（`PROPOSED`，待 D5 批准） | 依据 |
|---|---|---|---|
| 1 | 用途？ | **参数选择后的确认性评估**与**冻结决策依据**（不是搜索场） | `unlock_condition` 逐字 |
| 2 | 可否用于调参？ | **不得**用于选择参数；只能在参数已选后评估 | §16 精神（虽只明文保护 OOS） |
| 3 | 评估几次？ | **一次** | 对齐 OOS 的「一次」精神 |
| 4 | 是否写入 Trial Ledger？ | **`UNDEFINED`**（若 T-11 判为「不算 trial」则否） | §4.2 T-11 |
| 5 | 失败怎么办？ | `UNKNOWN` —— 协议未定义「IS_Validate 未通过」的处置（回退到搜索？冻结失败？） | 无条款 |
| 6 | 是否锁定（`read_allowed_research_phase=False`）？ | **建议锁定**，否则「准 OOS」可被自由读取用于调参 | 现状 = `True`（未锁）⇒ `CONFLICT` CF-10 / B-10 |
| 7 | 是否参与 §15 的三段对比？ | **是**（§15 `:472` 要求 IS/Val/OOS 三段对比 7 项指标） | 逐字 |
| 8 | 变更后是否需重跑？ | `UNKNOWN` | 无条款 |

---

## 9. OOS Predicate Model

### 9.1 两谓词（**P4 已裁定保持并列，本轮不重新裁定**）

| 谓词 | 语义 | 判定函数 | 位置 |
|---|---|---|---|
| **A —— `window_boundary_valid`** | 窗口是否**全部**落在合法范围（`IS_Train`）内 | `_contains` | `wfa.py:212-214` |
| **B —— `locked_oos_intersection`** | 窗口是否与 **locked OOS 段相交** | `_overlaps` | `wfa.py:217-219` |
| 派生 —— `oos_evidence_eligible` | 该窗能否作为 OOS 证据 | `classify_window` | `wfa.py:222-327` |

**已实施铁律**：两谓词**必须独立**，**禁止**互相覆盖（`wfa.py:252-257` 明文禁止）。

### 9.2 四象限组合表（**实测值**，必须可表达）

| A `window_boundary_valid` | B `locked_oos_intersection` | `oos_evidence_eligible` | 语义（逐字） |
|---|---|---|---|
| `true` | `false` | **`true`** | 正常合规窗口 |
| `false` | `false` | **`true`** | 「WFA 窗口本身不合规，但没有 OOS 污染」 |
| `true` | `true` | **`false`** | 触及 locked OOS |
| `false` | `true` | **`false`** | 双重违规 |

> **四象限必须全部可表达**（`dimensions_are_independent = True`）。
> **禁止** `if not in_is_train: eligible=False`；**禁止** `if not intersects_locked: boundary_valid=True`。

### 9.3 历史实证（`WF_02/WF_03`）

历史侧车 `reports/evidence-eligibility/historical_oos_boundary_violations.json` 实测：

| 窗口 | A | B | `eligible` | 结论 |
|---|---|---|---|---|
| `WF_01` | `true` | `false` | `true` | 合规 |
| `WF_02` | **`false`** | **`false`** | **`true`** | **`A=false` 但 `eligible=true`** ⇒ 证明 A 不蕴含 ¬eligible |
| `WF_03` | **`false`** | **`false`** | **`true`** | 同上（test 落 `IS_Validate`） |
| `WF_04` | `false` | **`true`** | `false` | `VIOLATION` |
| `WF_05` | `false` | **`true`** | `false` | `VIOLATION` |
| `WF_06` | `false` | **`true`** | `false` | `VIOLATION` |

⇒ **`WF_02/WF_03` 正是「A 与 B 结论相反」的活证据**。若把 A/B 压成一个布尔，这两窗会被错误地判为「OOS 污染」。**这正是 P4 C3 裁定「保持两谓词并列」的直接理由。**

### 9.4 四字段关系（canonical，建议）

| 字段 | 域 | 与谓词的关系 |
|---|---|---|
| `window_boundary_valid` | `bool` | = A |
| `locked_oos_intersection` | `bool` | = B |
| `oos_evidence_eligible` | `bool` | = f(A, B)（见 §9.2） |
| `oos_integrity_status` | `OK` / `VIOLATION` / `NOT_ASSESSED` | `VIOLATION` ⟺ B；未评估 ⇒ `NOT_ASSESSED` |

### 9.5 OOS Vocabulary（**已 ratified，不得重新修改**）

> **铁律（P4 C2 已裁定）**：`oos_integrity_status` ∈ {`OK`, `VIOLATION`, `NOT_ASSESSED`}，**已批准并写入协议 §42.3.1**（`strategy-evaluation.md:1308`）。
> `OOS_INTEGRITY_VOCABULARY_RATIFICATION = RATIFIED`（`wfa.py`）。
> **本轮不得重新修改该枚举。**

保留码（**不是** collapsible）：`OOS_BOUNDARY_VIOLATION`（≠ `OOS_BLOCKED_IN_RESEARCH_PHASE`，≠ `OOS_ALREADY_EVALUATED`）。

---

## 10. Requirement Ownership

### 10.1 方法

用 `strategy-evaluation.md` 的 58 个一级标题（§1–§58）与 `quant-protocol.md` 的 §0–§40 + 附录 A–L 逐条对照 P1–P10。
**归属判据**：只有当**规范条款明文要求某个产出的量**、且该量**只能由某一个组件产出**时，才判归属；否则 `UNASSIGNED`。

> **重大前提**：`knowledge/` 全目录 **不含** `Phase` / `P[0-9]+` 字样 ⇒ **协议本身不承认组件编号**。因此本节的归属是**从「协议要求的产出物」反推组件**，**不是**从规范推导。凡反推不唯一者，一律 `UNASSIGNED`。

### 10.2 Requirement Ownership Matrix

| 协议要求 | 条款 | 归属（β 口径） | 判据强度 |
|---|---|---|---|
| Basic Performance Metrics | §6–§13 | **P1**（`P1_READY`） | 强（已实现） |
| Risk Analysis（11 项） | §14 | **P2**（其中 7/11 已由 P1 产出） | **弱**（边界未定义，CF-6） |
| IS / Validation / OOS Evaluation（三段对比） | §15 | **P3**（OOS 侧）+ **`UNASSIGNED`**（IS/Val 侧无组件） | **弱** |
| OOS Integrity | §16 | **P3** / **OOS Gate** | 中 |
| Monte Carlo Analysis | §17 | **P5** | 强 |
| Monte Carlo Reproducibility | §18 | **P5** | 强 |
| Parameter Stability | §19 | **P7** | 强 |
| Parameter Robustness Threshold | §20 | **P7** | 强 |
| Walk-Forward Analysis | §21 | **P4**（`P4_READY`） | 强 |
| Walk-Forward Efficiency | §22 | **P4** | 强 |
| Multiple Testing | §23 | **P6** | 强 |
| Trial Count Governance（6 分项） | §24 | **P6** + **Trial Ledger** | 强 |
| Deflated Sharpe Ratio | §25 | **DSR**（算法 `DSR_READY`，接线 `NOT_PERFORMED`） | 强 |
| Regime Analysis（6 维度） | §26 | **P8** | 强 |
| Stress Testing（9 类场景） | §27 | **P9** | 强 |
| **Transaction Cost Sensitivity** | **§28** | **`UNASSIGNED`** | **P0 孤儿（H-6）** |
| Concentration Analysis（8 维度） | §29 | **P10** | 强 |
| **Equity Curve Analysis** | **§30** | **`UNASSIGNED`** | **P0 孤儿（H-6）** |
| **Strategy Complexity** | **§31** | **`UNASSIGNED`** | **P0 孤儿（H-6）** |
| **Failure Conditions（9 类）** | **§32** | **`UNASSIGNED`** | **P0 孤儿（H-6）** |
| Reproducibility / Check | §33 / §34 | **`UNASSIGNED`**（部分由 `code_version`/`data_version` 覆盖） | 中 |
| Evidence Hierarchy | §35 | **Cross-phase**（报告层） | 强 |
| Evidence Assessment | §36 | **Cross-phase**（报告层） | 强 |
| Evidence vs Prediction | §37 | **Cross-phase** | 强 |
| Minimum Evaluation Set | §38 | **Cross-phase**（含 MC） | 强 |
| Metric Interpretation Rules | §39 | **Cross-phase** | 强 |
| Negative Evidence | §40 | **Cross-phase** | 强 |
| Evaluation Output Contract | §42 | **Cross-phase**（`schema.py` 已实现） | 强 |
| Final Report Structure | §43 | **Cross-phase**（报告层） | 强 |
| Audit Trail | §47 | **Cross-phase** | 强 |
| Data Leakage and Lookahead | §51 | **OOS Gate** / **Cross-phase** | 强 |
| Execution Realism | §52 | **P9** / **`UNASSIGNED`** | 中 |
| Research History Integrity | §53 | **Trial Ledger** | 强 |
| Core Non-Negotiable Rules | §56 | **Cross-phase** | 强 |
| Configuration Governance | §50 | **`UNASSIGNED`**（`search_space.yaml` 死配置） | **弱** |

### 10.3 归属统计

| 类别 | 数量 | 备注 |
|---|---|---|
| **Infrastructure**（OOS Gate / Metrics Authority / Trial Ledger / Versioning） | 4 | 3 个已闭环 |
| **P1–P10 有唯一归属** | 21 条要求 | — |
| **`UNASSIGNED`（孤儿）** | **6 条** | §28 Cost Sensitivity / §30 Equity Curve / §31 Complexity / §32 Failure Modes / §33·§34 Reproducibility / §50 Configuration Governance |
| **Cross-phase** | 9 条 | 报告层 / 契约层 |
| **归属存疑（弱）** | 5 条 | §14 / §15 / §50 / §52 / §16 |

> **P0 孤儿（H-6，3 条强制要求无归属阶段）**：§28（MAJOR_CANDIDATE 必需）、§30、§31、§32。
> ⇒ 在裁决归属前，**没有任何阶段对这些要求负责** ⇒ 「MAJOR_CANDIDATE 必需集」**永远无法闭合**。

---

## 11. Dependency DAG

### 11.1 按能力的依赖图（节点与边）

```text
[外部输入]
├── Data Pool（RAW parquet，唯一事实来源）
├── Split Config（段边界，半开 [start,end)）
└── WF Config（窗口/成本/parameter_grid）

[Infrastructure 层]
├── OOS Gate (access.py) ──── INFRASTRUCTURE_CLOSED
│     └── 唯一时间过滤入口 slice_range
├── Metrics Authority (evaluation/metrics.py) ──── P1_READY
│     └── 段无关纯函数库；不 import vectorbt
├── Trial Ledger (trials.py) ──── 机制就绪，文件不存在
└── Versioning (versioning.py) ──── code_version / data_version

[组件层]
   Metrics Authority ──作为库──┬──► P1 Performance  [P1_READY]
                              ├──► P2 Risk         [NOT_PERFORMED]（7/11 已由 P1 产出）
                              ├──► P3 OOS 单次评估  [NOT_PERFORMED]（唯一触 locked OOS 者）
                              └──► P4 Walk-Forward [P4_READY]

   P1 ──► P5 Monte Carlo        （需 returns/trades 序列；hard）
   P1 ──► P7 Parameter Stability（需 search space；hard ← 权威未定）
   P1 ──► P8 Regime             （需 regime 定义；hard ← 定义缺失）
   P1 ──► P9 Stress             （需重跑引擎；hard）
   P1 ──► P10 Concentration      （需 trade 表；hard ← basis 未定）

   P4 ──► Trial Ledger           （唯一写入者）
   Trial Ledger ──► P6 Multiple Testing ──► DSR   （N 依赖；hard）
   P5 ──► P10 Risk of Ruin       （INFERRED）

[终局层]
   全部 ──► P3 OOS 单次评估（FROZEN_EVALUATION，只读一次）
        ──► Extended Evidence Gate (§39) ──► §36 证据评估 ──► §43 报告
```

### 11.2 依赖类型（判据）

| 类型 | 判据 |
|---|---|
| **hard** | 缺该前置，本节点**无法产出**其定义输出 |
| **soft** | 缺该前置，可产出但需标注降级 |
| **optional** | 仅「适用时」需要（协议用词 where applicable） |
| **reporting-only** | 只消费他人输出，无反向数据流 |

### 11.3 **「DSR 是否应该最后？」——论证**

> 任务书 §21 特别要求检查这一点。

**结论：是。DSR 必须在所有产生 trial 的组件之后。**

| 论据 | 内容 |
|---|---|
| 1 | DSR 的 `N` 是**选择压力**的度量 ⇒ `N` 必须**涵盖全部产生假设的操作**（§23 §24 精神） |
| 2 | 若 DSR 先做，`N` 只能取「当时已知的 trial 数」⇒ 后续 P5/P7/P9 产生的 trial **不计入** ⇒ `N` **系统性低估** ⇒ DSR **系统性高估** |
| 3 | 协议 §13（`quant-protocol.md:1664-1718`）把 DSR 描述为**流程终点的统计校正**，不是流程中段的输入 |
| 4 | §4.2 把 DSR 列为 `MAJOR_CANDIDATE` 必需 ⇒ 它**约束的是「能否宣称 MAJOR_CANDIDATE」**，即一个**终态判定** |
| 5 | 反向依赖检查：DSR 的产出（一个概率值）**不被任何其它组件消费** ⇒ 无「DSR 前置」的必要性 |

**唯一反论**（登记，不采纳）：若把 `N` 定义为**固定的搜索空间规模**（Option B：35），则 `N` 在搜索开始前即已知 ⇒ DSR 可提前。**但这仍需先裁定 `N` 口径。**

---

## 12. Trial Ledger Schema

### 12.1 现状（`TRIAL-LEDGER-1.0.0`，`trials.py:84-115`）

`LEDGER_COLUMNS` 共 **30 列**（逐字）：

```text
ledger_schema_version, logged_at_utc, experiment_id, run_id, trial_id, trial_kind,
window_id, method, strategy_version, configuration_version, data_version, code_version,
phase, segment, fast_window, slow_window, param_hash, status, reason, eligible,
is_selected, sharpe, total_return, max_drawdown, trades, win_rate, trade_basis,
metric_status_json, config_hash, source_artifact
```

### 12.2 **设计**：canonical 字段集（13 必需 + 补充）

> **纪律：不得创建文件。** 本节只列设计。

| # | 字段 | 必需性 | 现状 | 说明 |
|---|---|---|---|---|
| 1 | `trial_id` | **必需** | ✅ 有 | 唯一标识 |
| 2 | `experiment_id` | **必需** | ✅ 有 | 归属 |
| 3 | `run_id` | **必需** | ✅ 有 | 运行批次 |
| 4 | `trial_kind` | **必需** | ✅ 有（仅 `IS_SEARCH`） | **需扩展词表（D2）** |
| 5 | `status` | **必需** | ✅ 有（5 态） | `TrialStatus` |
| 6 | `param_hash` | **必需** | ✅ 有 | 组合指纹 |
| 7 | `segment` | **必需** | ✅ 有 | 数据段 |
| 8 | `phase` | **必需** | ✅ 有 | 相位 |
| 9 | `data_version` | **必需** | ✅ 有 | 版本轴 |
| 10 | `code_version` | **必需** | ✅ 有 | 版本轴 |
| 11 | `configuration_version` | **必需** | ✅ 有 | 版本轴 |
| 12 | `param_hash` 集合的**网格指纹** | **必备（DSR 可审计性）** | ❌ **缺失** | 需新增 `parameter_grid_hash`（§6.2） |
| 13 | `search_space_hash` | **必备（DSR 可审计性）** | ❌ **缺失** | 需新增（§6.2） |
| 14 | `search_space_version` | **建议** | ❌ **缺失** | 人工版本号（§6.2） |
| 15 | `counts_toward_dsr_n` | **建议（关键）** | ❌ **缺失** | 布尔；把「算不算 N」**逐行显式化**，避免跨阶段语义分叉 |
| 16 | `evaluation_tier` | **建议** | ❌ **缺失** | 与 §42.3 回显对齐 |
| 17 | `started_at_utc` / `completed_at_utc` | 可选 | ❌ 缺 | 仅 `logged_at_utc` |
| 18 | `cost_model_version` | 可选 | ❌ 缺 | 成本模型版本（§52） |
| 19 | `random_seed` | 可选 | ❌ 缺 | MC / 重采样必需（§18） |
| 20 | `parent_trial_id` | 可选 | ❌ 缺 | 派生关系（扰动←基准） |

### 12.3 **哪些字段是 DSR 必需的？**（任务书 §16 要求）

| DSR 输入 | 来源字段 | 现状 |
|---|---|---|
| `observed_sharpe` | 外部（P1/P4 产物） | ✅ |
| **`trial_count` = `N`** | **`counts_toward_dsr_n` + `trial_kind` 的聚合** | ❌ **完全缺失** ⇒ DSR **不可审计** |
| `sample_size` / `T` | 外部 | ✅ |
| `skewness` / `kurtosis` | 外部 | ✅ |
| `return_frequency` | 外部 / `timeframe` | ✅ |
| `annualization_factor` | 外部 | ✅ |

⇒ **结论**：当前账本**无法**为 DSR 提供可审计的 `N`，因为**没有任何字段能表达「这一行是否计入 `N`」**。
`dsr.trial_count_from_ledger`（`dsr.py:420`）当前只能取 `executed_trials = len(df)` —— 即**隐含 A 口径**，**无显式声明**。

### 12.4 附带登记：`configured_trials` 死分支

`trials.py:236-238` 读取列 `expected_configured`，该列**不在** `LEDGER_COLUMNS` 中 ⇒ **恒 `None`**。
而协议 §24（`:750`）要求区分 `configured_trials` ⇒ **§24 的一项分项计数永久无法产出**。
→ `IMPLEMENTATION_REQUIRED`（IR-3），**本轮不修**。

---

## 13. Versioning Model

### 13.1 现状

| 版本轴 | 实现 | 覆盖范围 | 现状值 |
|---|---|---|---|
| `code_version` | `versioning.code_version_hash()`（`versioning.py:201`） | `CODE_VERSION_SCOPE_INCLUDE = ("scripts/quantlab/**/*.py",)` | `7b533472…` |
| `data_version` | `data/manifests/manifest.json` | `data/raw/**` | `c20c4abc…` |
| `configuration_version` | `config_version`（各 config） | 单文件 | **三份 config 全为 `CONFIG-20260922-V01`** ⚠️ |
| `strategy_version` | `walk_forward.py:808 _strategy_version()` | 策略代码 | — |
| `search_space_version` | **不存在** | — | — |
| `parameter_grid_hash` | **不存在** | — | — |

`code_version` 排除根（`versioning.py:70-83`）：`reports/`、`logs/`、`cache/`、`experiments/`、`data/`、`freqtrade/`、`vbt/`、`results.tsv`、`svgresults.tsv`。

### 13.2 ⚠️ 两个缺口

| # | 缺口 | 影响 | 级别 |
|---|---|---|---|
| **IR-1** | 三份 `configs/*.yaml` 的 `config_version` **完全相同** ⇒ **`configuration_version` 无法区分 `split` / `wf` / `search_space`**，也无法区分版本演进 | 「哪次运行用了哪套配置」不可证 | `IMPLEMENTATION_REQUIRED` |
| **IR-2** | `scripts/walk_forward.py` **不在** `code_version` 范围内（该文件是 WFO 生产主程序，83KB） | **WFO 主程序变更不改变 `code_version`** ⇒ 版本轴不能证明 WFO 逻辑未变 | `IMPLEMENTATION_REQUIRED` |

### 13.3 四轴 canonical 提案（**设计**，待批准）

```text
code_version          = sha256(scripts/quantlab/**/*.py)         ← 建议扩展至 scripts/*.py
data_version          = sha256(data/raw/**)                       ← 现状 OK
configuration_version = 三个独立版本号，不得共用：
                          split_config_version
                          wf_config_version
                          search_space_version
search_space_hash     = sha256(生效网格的规范化参数元组集合)
parameter_grid_hash   = sha256(原始 parameter_grid 定义)
```

**组合键（建议）**：任何实验产物的「可复现指纹」=

```text
(code_version, data_version, split_config_version, wf_config_version,
 search_space_version, search_space_hash, parameter_grid_hash, strategy_version)
```

---

## 14. Protocol Duplication Audit

### 14.1 `quant-protocol.md` 双拷贝（项目内已知）

| 事实 | 实测 |
|---|---|
| 文件总行数 | 3807 |
| `# 0. Role` 出现位置 | **`:9`** 与 **`:1211`** |
| 第一拷贝范围 | `:9` – `:1210`（1202 行） |
| 第二拷贝范围 | `:1211` – `:3807`（2597 行） |
| `# 13. Deflated Sharpe Ratio (DSR)` | `:462` 与 `:1664` |
| `# 附录 A` | `:1027` 与 `:2891` |
| `# 最终强制原则` | `:1193` 与 `:3797` |
| 一级标题总数 | **92** |
| 重复的一级标题 | **37**（第一拷贝直到附录 F） |
| 逐字完全相同 | **36 / 37** |
| 唯一差异 | `# 最终强制原则` |

### 14.2 该唯一差异的**性质**（本轮精确测定）

差异行（`lines[1203]`）原文：

```text
并视为潜在研究诚信问题。---
```

- 第一拷贝的最后一行（`:1203`）把**正文结尾**与**第二拷贝 frontmatter 的起始定界符 `---`** **粘在同一行**；
- `:1211` = `'# 0. Role'`（第二拷贝正文起点）；
- frontmatter（`:1204-1209`）= `title / version: 1.1 / scope / status / priority`。

⇒ **去掉粘连符后两段逐字相同** ⇒ **纯文件拼接产物，无语义差**。

### 14.3 影响与建议

| 影响 | 说明 |
|---|---|
| **行号引证歧义** | 项目纪律要求「引用条款前必须 grep 行号」；双拷贝使同一条款有两个合法行号 ⇒ 引证强度被削弱 |
| **无内容冲突** | 两拷贝无任何语义差异 ⇒ **不影响正确性** |

**建议（`PROPOSED`，待 D10 批准）**：

| 选项 | 内容 |
|---|---|
| **Option A** | 保留双拷贝，但在文件头**显式声明**「本文件含两份逐字副本；引证时须标注 `copy=1|2`」 |
| **Option B** | 删除第一拷贝，保留 2597 行的完整版（含附录 G–L），并把差异行修正 |
| **Option C** | 保留第一拷贝（1202 行），第二拷贝作为「含附录 G–L 的扩展版」独立成文件 |

> **本轮不删除、不修改任何一行。**

### 14.4 其它重复与冲突

| # | 事项 | 状态 |
|---|---|---|
| 1 | `WFE_DEFINITION` 在 `wfe.py:40` 与 `wfa.py:170` 重复定义，**字面同值** ⇒ 冗余非歧义 | 登记（`P2`） |
| 2 | `data/splits/{default_split,wf_config}.yaml` 与 `configs/{split_config,wf_config}.yaml` **同名不同值**，且前者**无 `config_version`** | `CONFLICT`（历史可复现性） |
| 3 | `data/splits/` 为**非生效路径**（`utils.py:117-118` 优先 `configs/`） | 登记 |
| 4 | `knowledge/` 中 `metrics.py` / `Phase` / `Trial Ledger` **零命中** ⇒ 生产铁律不在协议内 | `CONFLICT`（B-16） |
| 5 | `knowledge/prompt/{discover,evaluate,generate-report}.md` 均无 `Phase` / `tier` 字样 | 登记（提示词层与协议层未对齐） |

---

## 15. Conflict Register

> **纪律**：`CONFLICT` = 两处以上权威文本**互相矛盾**。**不得**把 `CONFLICT` 写成 `PASS`。

| ID | 冲突 | 双方 | 级别 | 关联裁定 |
|---|---|---|---|---|
| **CF-1** | **P 编号映射**（α vs β） | `phase2-entry-gate.md:80-82,118,128-129` ↔ `phase2-p1-performance-audit.md:28`、`phase2-p4-walk-forward-audit.md:279` | **P0** | D1 |
| **CF-2** | `C` 标签复用（预检 C1–C7 vs 收尾裁定 C1–C3） | 两份 P4 文档 | P2 | — |
| **CF-3** | `configured_trials` 读不存在的列 `expected_configured` | `trials.py:236-238` ↔ `strategy-evaluation.md:750` | P1 | IR-3 |
| **CF-4** | **DSR 的 `N`：210 vs 35（6 倍）** | `dsr-design.md:230-234` ↔ `quant-protocol.md:1718` | **P0 CRITICAL** | D3 |
| **CF-5** | **P2 / P3 在任何规范中都无定义** | `knowledge/` 全目录 `P[0-9]+` 零命中 | **P0** | D6 / D7 |
| **CF-6** | **P2 Risk 的交付边界**（与 P1 重叠 7/11；与 P10 双向重叠） | `strategy-evaluation.md:428-452` ↔ `metrics.py:87-117` | **P0** | D6 |
| **CF-7** | **Trial 语义矩阵未定**（MC/扰动/场景/OOS 评估/定稿重跑） | `autonomous-discovery.md:184` 应涵盖 ↔ 实现只有 `IS_SEARCH` | **P0** | D2 |
| **CF-8** | Trial Count 权威源：`results.tsv` 表头含 `trials_count` ↔ 报告不得成为 source of truth | `quant-protocol.md:1653` ↔ `strategy-evaluation.md:766-768` | P1 | D2/D3 |
| **CF-9** | `evaluation_tier` 可**事后下调**（无禁止条款） | `strategy-evaluation.md:156` ↔ 无条款；对照 `:636` 有禁止 | P1 | D9 |
| **CF-10** | `IS_Validate` **未被锁定**（`read_allowed_research_phase=True`） | `data/processed/IS_Validate/segment_manifest.json` ↔ §15「准 OOS」精神 | P1 | D5 |
| **CF-11** ⭐ | **`config_version` 三文件同值** ⇒ 版本轴失效 | 实测三份 `configs/*.yaml` | P0 | IR-1 |
| **CF-12** ⭐ | `search_space.yaml` 死配置 vs 生效网格（16 组 vs 36/35 组） | `configs/search_space.yaml` ↔ `configs/wf_config.yaml` | **P0** | D8 |
| **CF-13** ⭐ | `WFE_DEFINITION` 冗余定义 + 预检报告声称的「唯一且无歧义」已过期（`walk_forward.py:687` vs 实际 `:714`） | `wfe.py:40` / `wfa.py:170` / `phase2-p4-precheck-conflict-report.md:27` | P2 | — |

（⭐ = 本轮新增登记）

---

## 16. Unknown Register

> **纪律**：`UNKNOWN` = 协议/代码**无依据**。**不得**用一个「合理值」填空。

| ID | UNKNOWN | 为什么无法判定 | 级别 |
|---|---|---|---|
| **U-1** | P2 的**交付物清单** | 无规范定义（CF-5） | P0 |
| **U-2** | P3 的**交付物清单** | 无规范定义（CF-5） | P0 |
| **U-3** | DSR 的 `N` **最终定义** | 两口径矛盾（CF-4） | P0 |
| **U-4** | **谁**声明 `evaluation_tier`、在哪个节点 | 无文本指定，无 setter | P1 |
| **U-5** | `IS_Validate` **未通过**时的处置 | 无条款 | P1 |
| **U-6** | MC 模拟**是否算 trial**、`trial_kind` 词 | 无条款 | P0 |
| **U-7** | Parameter Stability 扰动**是否算 trial** | 无条款 | P0 |
| **U-8** | Stress 场景**是否算 trial** | 无条款 | P0 |
| **U-9** | OOS 单次评估**是否算 trial** | 无条款 | P0 |
| **U-10** | **Regime 的定义与标注法** | 无权威定义（§26 只列 6 维度名） | P1 |
| **U-11** | **Risk of Ruin 的统计输入与算法** | §14 只列 5 个适用条件 | P1 |
| **U-12** | MC 的**重采样单元**（returns / trades / equity / PnL） | §17 列 5 方法但未定单元；且与 `trade_basis` 双口径冲突 | P1 |
| **U-13** | 各组件**是否可读** `IS_Validate` | §15/§16 未规定 | P1 |
| **U-14** | `results.tsv` 是「研究记录系统」还是「展示层」 | CF-8 双方张力 | P1 |
| **U-15** | 历史 `N` | 永久不可恢复（`attributable = 0`） | P0（永久） |
| **U-16** ⭐ | `search_space_version` / `parameter_grid_hash` 的**计算规范** | 全新概念，无实现 | P1 |
| **U-17** ⭐ | §28 / §30 / §31 / §32 / §33·§34 / §50 的**归属阶段** | 协议要求存在但无组件承接（H-6） | P0 |
| **U-18** ⭐ | P4「OOS」的**官方术语** | 候选 3 个（§8.3），需用户裁定 | P0 |

---

## 17. User Decision Register

> 完整清单见文末 **`# USER DECISION REQUIRED`**（D1–D14）。
> 本节只登记 ID 与主题，避免重复。

| ID | 主题 | 阻塞 |
|---|---|---|
| **D1** | P2–P10 canonical numbering | P0-1 |
| **D2** | Trial definition（语义矩阵） | P0-2 |
| **D3** | DSR `N` = ? | P0-3 |
| **D4** | P4 OOS official terminology | P0-4 |
| **D5** | `IS_Validate` semantics | P0-4 |
| **D6** | P2 definition | P0-5 |
| **D7** | P3 definition | P0-5 |
| **D8** | Search Space authority | P0-6 |
| **D9** | Evaluation Tier taxonomy | P1 |
| **D10** | `quant-protocol.md` duplicate handling | P2 |
| **D11** ⭐ | `config_version` 拆分（IR-1） | 可复现性 |
| **D12** ⭐ | `walk_forward.py` 是否纳入 `code_version`（IR-2） | 可复现性 |
| **D13** ⭐ | 孤儿要求（§28/§30/§31/§32）归属（U-17） | MAJOR_CANDIDATE 闭合 |
| **D14** ⭐ | `Trial Ledger` 是否新增 `counts_toward_dsr_n` 等列（§12.2 #15） | DSR 可审计性 |

---

## 18. Implementation Required Register

> **纪律**：凡需**修改生产代码**才能解决者，一律登记于此，**本轮不修**。

| ID | 事项 | 需改什么 | 关联 | 本轮动作 |
|---|---|---|---|---|
| **IR-1** | 三份 `configs/*.yaml` 的 `config_version` 同值 | 拆分为 `split_config_version` / `wf_config_version` / `search_space_version` | CF-11 / D11 | **不改** |
| **IR-2** | `scripts/walk_forward.py` 不在 `code_version` 范围 | 扩展 `CODE_VERSION_SCOPE_INCLUDE` 至 `scripts/*.py` | N-2 / D12 | **不改** |
| **IR-3** | `configured_trials` 读不存在的列 | 修 `trials.py:236-238` 或补列 `expected_configured` | CF-3 | **不改** |
| **IR-4** | OOS 门残余旁路的守卫测试**被引用但不存在** | 补 `tests/integration/test_no_bypass_paths.py` | B-7 | **不改** |
| **IR-5** | `access._range_of()` 对 plain dict **fail-open** | 收紧为类型校验 | P4 已冻结为测试事实 | **不改**（P4 已上报） |
| **IR-6** ⭐ | `Trial Ledger` 缺 `counts_toward_dsr_n` / `search_space_hash` / `parameter_grid_hash` | 扩展 `LEDGER_COLUMNS`（**须 additive + versioned**） | D14 / §12.2 | **不改** |
| **IR-7** ⭐ | 无任何代码强制「参数冻结」 | 接线 `FREEZE_DECLARATION_REQUIRED` 到 OOS 门 | §8.4 | **不改** |
| **IR-8** ⭐ | 版本指纹未包含 search space | 在 `walk_forward.py` 产物中回显 `search_space_hash` | §6.2 / §13.3 | **不改** |

---

## 19. Proposed Canonical Protocol

> **性质**：本节是**提案**（`PROPOSED`），**不是**已生效的协议。**全部条目均须用户批准**（见文末 `USER DECISION REQUIRED`）。
> **本轮未修改任何协议文件。**

### 19.1 建议的 canonical 术语表

| 术语 | 建议定义 | 替代的含糊表达 |
|---|---|---|
| **`WFA_HOLDOUT`**（`PROPOSED_NAME`） | WFA 窗口内的**样本内滚动留出**段 | 「P4 的 OOS」 |
| **`TRUE_OOS`** | 项目 locked OOS 段 `[2025-07-01, 2026-09-01)` | 「OOS」（歧义） |
| **`IS_VALIDATE`** | `[2025-04-01, 2025-06-30)` 的确认性评估段 | — |
| **`Execution Count`** | 底层引擎调用次数 | — |
| **`Trial Count`** | distinct configuration 产生可测结果的次数（§8 定义） | — |
| **`DSR N`** | 选择压力输入（**待 D3**） | — |
| **`Protocol Evaluation Tier`** | `EXPLORATORY` / `MAJOR_CANDIDATE` / `FINAL_CANDIDATE` | — |
| **`Internal Metric Tier`** | `CORE` / `ROBUSTNESS` / `STATISTICAL` / `FULL`（**内部，不得冒充**） | — |

### 19.2 建议的 canonical 组件编号（**待 D1 批准**）

| ID | 能力 | 备注 |
|---|---|---|
| P1 | Performance | `P1_READY` |
| P2 | Risk | 边界待划（D6） |
| P3 | OOS 单次评估（`TRUE_OOS`） | 前置链未满足 |
| P4 | Walk-Forward（`WFA_HOLDOUT`） | `P4_READY` |
| P5 | Monte Carlo | — |
| P6 | Multiple Testing | — |
| P7 | Parameter Stability | search space 待定（D8） |
| P8 | Regime | 定义待定（U-10） |
| P9 | Stress | — |
| P10 | Concentration / Risk of Ruin | RoR 输入待定（U-11） |
| — | DSR | 独立组件（消费 P6） |

> ⇒ 即 **β 口径**。**但本报告不裁定**；α 是否废弃、`phase2-entry-gate.md` 是否标注为过期口径，由 D1 决定。

### 19.3 建议的「不得提前做」规则

**Locked OOS 被消费**之前（`RESEARCH` 相位内）：

| 允许 | 禁止 |
|---|---|
| Research / Search / Robustness / WFA / MC / Parameter Stability / Regime / Stress / Concentration | 读取 locked OOS；**任何**使用 locked OOS 的调参 |

**Locked OOS 被消费**之后（`FROZEN_EVALUATION` 相位）：

| 禁止 |
|---|
| `NO TUNING`（不得再调参） |
| `NO PARAMETER CHANGE`（不得改参数） |
| `NO SEARCH SPACE CHANGE`（不得改网格） |
| `NO STRATEGY CHANGE`（不得改策略逻辑） |
| `NO BACKWARD SELECTION`（不得用 OOS 结果回头改选择） |

> 这与 `reports/evidence-eligibility/historical_oos_boundary_violations.json` 的 `forbidden_actions`（5 条）一致。

### 19.4 建议的 Dependency DAG 排序（仅建议）

```text
阶段 0  裁定（D1–D14）+ 底座（IR-1/IR-2/IR-6）
阶段 1  P2 Risk（先划与 P1 的增量边界）
阶段 2  P5 Monte Carlo（先定重采样单元 U-12）
阶段 3  P9 Stress（补 funding）
阶段 4  P10 Concentration → Risk of Ruin（RoR 需先定输入 U-11）
阶段 5  P8 Regime（先定定义 U-10）
阶段 6  P7 Parameter Stability（先定 search space D8）
阶段 7  P6 Multiple Testing → DSR（最后；N 依赖前序语义）
阶段 8  P3 OOS 单次评估（TRUE_OOS，一次性；需先 IS_Validate + Freeze）
阶段 9  Acceptance 装配（§39 17 项 + §36 + §43）
```

### 19.5 建议的 register 文件（**本轮未创建**）

> 任务书允许「新增机器可读协议映射/冲突登记文件（**不得成为生产代码输入**）」。
> **本报告选择不创建**，以避免任何被误当作生产输入的路径。全部登记册**内嵌于本报告**。
> 若用户希望机器可读版本，建议路径 `reports/phase2-protocol-registers.json`，并在文件内**显式声明** `"production_input": false`。
> ⇒ **由 D14 裁定是否创建。**

---

## 20. Recommended Next-Step Plan

### 20.1 立即（无代码变更）

1. 用户裁定 **D1–D14**（特别是 **D1 / D2 / D3**，三者阻塞其余全部）。
2. 裁定后，把结果**回写协议**（由用户授权的下一轮执行）。

### 20.2 裁定之后（仍需单独授权）

| 顺序 | 动作 | 前置 |
|---|---|---|
| 1 | 落地 §19 的 canonical 术语与编号 | D1 |
| 2 | 落地 Trial Semantics Matrix（扩展 `trial_kind` 词表） | D2 |
| 3 | 落地 DSR `N` 定义 | D3 |
| 4 | 修 IR-1 / IR-2 / IR-6（版本轴 + 账本列） | D11 / D12 / D14 |
| 5 | 落地 search space 权威（废弃或对齐 `search_space.yaml`） | D8 |
| 6 | 补 IR-4（旁路守卫测试）、IR-7（冻结强制） | — |
| 7 | 才可进入 P2 → … → P3 的实施 | 全部上述 |

### 20.3 本轮**明确不做**

- ❌ 不实施 P2/P3/P5–P10
- ❌ 不接线 DSR
- ❌ 不创建 Trial Ledger
- ❌ 不跑新 WFO
- ❌ 不修改任何协议文件的语义
- ❌ 不访问 locked OOS

---

# USER DECISION REQUIRED

> 按优先级排序。每项含 `Decision ID / Question / Current Facts / Option A / Option B / Option C / Agent Recommendation / Why / Impact`。

## D1 — P2–P10 canonical numbering

- **Question**：以哪一套组件编号为准？α（`phase2-entry-gate.md`）还是 β（P1/P4 审计）？是否废弃另一套？`phase2-entry-gate.md` 是否标注为过期口径？
- **Current Facts**：α 与 β 在 P2/P3/P5/P6/P7/P8/P9 上**互相矛盾**（§3.2）。`knowledge/` 全目录 `P[0-9]+` **零命中**（§3.3）。另有第三义 γ（优先级分层）需独立命名空间。
- **Option A**：沿用 **β**（P2=Risk、P3=OOS 单次、P5=MC、P6=MT、P7=ParamStab、P8=Regime、P9=Stress、P10=Concentration/RoR）；废弃 α。
- **Option B**：沿用 **α**（P2=MC、P3=ParamStab、P5=MT、P6=DSR、P7=Regime、P8=Stress、P9=Concentration、P10=RoR）。
- **Option C**：重建 canonical mapping（可自定义），并在所有报告中标注旧口径映射。
- **Agent Recommendation**：**Option A**。
- **Why**：β 是**最近一次已关闭阶段（P4）实际使用**的口径，与用户本轮任务书的口径一致，且与「已实现的组件」对齐度最高；改口径会把 P4 全部产物重新贴标签。
- **Impact**：决定后续全部实施的交付边界与依赖顺序。**不裁定则 P2–P10 全部无法开工。**

## D2 — Trial definition（语义矩阵）

- **Question**：11 类操作中，哪些算 Trial？各自 `trial_kind` 是什么？哪些计入 DSR `N`？
- **Current Facts**：唯一协议定义在 `autonomous-discovery.md:184`（"any distinct strategy configuration that produces a measurable research result"）。实现只有 `IS_SEARCH`（`walk_forward.py:805`）。T-06/T-07/T-08/T-09/T-11/T-12 **全部 `UNDEFINED`**（§4.2）。
- **Option A**：**严格**——只有「参数搜索类」算 Trial（T-01/T-02）；MC/扰动/场景/OOS 评估/复现**均不算**。
- **Option B**：**宽泛**——任何产生可测数值结果的操作都算 Trial（含 MC 单次模拟、扰动、场景）。
- **Option C**：**分层**——全部登记但用 `counts_toward_dsr_n` 布尔逐行区分「是否计入 `N`」。
- **Agent Recommendation**：**Option C**。
- **Why**：§24 要求区分 6 分项、§23 禁止静默移除；分层既满足「全部登记」又避免把 MC 的 10,000 次重采样计成 10,000 个独立假设（那会把 `N` 抬到失真）。
- **Impact**：**阻塞 P5/P6/P7/P9**；决定 DSR 的 `N`（D3）。

## D3 — DSR `N` = ?

- **Question**：`N` 取 ① 逐窗累计（210）还是 ② 去重组合（35）还是 ③ 分层？
- **Current Facts**：同一份历史研究 `N` 相差 **6 倍**；DSR 对 `N` 单调 ⇒ 结论翻转。协议 §13 支持组合语义（35），`dsr-design.md:230-234` 支持累计语义（210）。历史 `N` **永久 `UNKNOWN`**（`attributable = 0`）。
- **Option A**：`N` = **`executed_trials`（210）**——每次 (窗, 组合) 算一次独立假设。
- **Option B**：`N` = **`n_param_hashes`（35）**——去重参数组合数。
- **Option C**：`N` = **分层**（`N = N_is_search + N_perturbation + …`，由 `counts_toward_dsr_n` 聚合）。
- **Agent Recommendation**：**Option C**（并在其框架下把历史 `N` 标 `UNKNOWN`，不出 DSR）。
- **Why**：A 把「同组参数在不同窗被反复搜索」当独立假设，**统计上高估选择压力**；B 忽略跨窗重复搜索对选择压力的真实贡献；C 保留二者并显式声明。
- **Impact**：**阻塞 DSR 接线**；决定 Multiple Testing 的实现。历史产物**无论如何都不可算 DSR**。

## D4 — P4 OOS official terminology

- **Question**：P4 的「`oos_*`」官方叫什么？可否称 `TRUE_OOS`？
- **Current Facts**：P4 全部 8 窗的 train 与 test **全落 `IS_Train` 内**（最晚 `2025-01-25` < `2025-03-31`）⇒ 是**段内滚动留出**，非 locked OOS。locked OOS（427 天）**从未被读**。
- **Option A**：`WFA_HOLDOUT`
- **Option B**：`ROLLING_VALIDATION`
- **Option C**：`IN_SAMPLE_ROLLING_HOLDOUT`
- **Agent Recommendation**：**Option A**。
- **Why**：与 WFA 术语链一致，明确「holdout」属窗内，不与 `IS_Validate` 段名冲突；C 虽最精确但冗长、需全局改名。
- **Impact**：影响所有引用 P4 产物 WFE 的报告措辞；**禁止**把 P4 WFE 读作泛化证据。

## D5 — IS_Validate semantics

- **Question**：`IS_Validate` 的用途 / 评估次数 / 是否锁定 / 是否算 trial / 未通过如何处置？
- **Current Facts**：`read_allowed_research_phase = **True**`（**未锁**）；从未被评估；§15 要求三段对比（`:472`）；`unlock_condition` 要求「参数冻结并通过 IS_Validate」。
- **Option A**：**锁定**并规定「评估一次、不得用于调参」；未通过 ⇒ 回到 IS_Train 搜索。
- **Option B**：**不锁定**，作为「准 OOS 参考段」自由读取。
- **Option C**：**锁定**但允许「评估有限次（如 ≤3）」用于稳健性参考。
- **Agent Recommendation**：**Option A**。
- **Why**：当前不锁 = 存在「用准 OOS 调参」的合规空隙（CF-10 / B-10）；A 与出处的 `unlock_condition` 语义严格对齐。
- **Impact**：决定 P3 的前置链能否闭合；决定 §15 三段对比能否执行。

## D6 — P2 definition

- **Question**：P2 的交付边界是什么？
- **Current Facts**：§14 的 11 项中 **7 项已由 P1 引擎产出**；剩 4 项中 Concentration / RoR 在 β 下归 P10 ⇒ P2 只剩 Liquidity / Leverage。协议 §21 另有独立的 Capacity and Liquidity。P2 在 `knowledge/` **无定义**。
- **Option A**：P2 = §14 **未由 P1 产出的 4 项**（Concentration / Liquidity / Leverage / RoR）。
- **Option B**：P2 = 段级风险**聚合层**（消费 P1 的 25 项，产出 §14 的风险结论），不新增指标。
- **Option C**：**取消 P2**（并入 P1 报告层），只保留 P10 的 Concentration/RoR。
- **Agent Recommendation**：**Option B**。
- **Why**：避免与 P1 引擎重复实现 7/11 项；「风险结论」本身是 §14 要求的产出；A 会与 P10 重叠。
- **Impact**：阻塞 P2 实施与「MAJOR_CANDIDATE 必需集」闭合。

## D7 — P3 definition

- **Question**：P3 的交付物、前置、执行次数？
- **Current Facts**：P3 是**唯一合法读取 locked OOS** 的组件（β 口径）；其前置（参数冻结 + IS_Validate 通过）**从未执行**；OOS 只读一次。
- **Option A**：P3 = **一次性 lock-OOS 终局评估**（`FROZEN_EVALUATION`；含 §15 三段对比 + §16 OOS Integrity）。
- **Option B**：P3 = 「OOS 泛化能力评估框架」（含多次评估）。
- **Option C**：**推迟 P3 到全部 IS 侧组件完成之后**，本轮不定义。
- **Agent Recommendation**：**Option A**。
- **Why**：与 `segment_manifest.unlock_condition`「只读一次」严格一致；多次评估会破坏 OOS 的一次性前提。
- **Impact**：决定 P3 能否开工（当前 ❌ 前置链未满足）。

## D8 — Search Space authority

- **Question**：谁是 search space 权威？`search_space.yaml` 废弃还是改为生效？
- **Current Facts**：`search_space.yaml` **死配置**（零消费），16 组；生效 `wf_config.parameter_grid` **35 组**；二者矛盾；无版本标识。
- **Option A**：**废弃** `search_space.yaml`（或标注 `DEPRECATED`），以 `wf_config.parameter_grid` 为唯一权威。
- **Option B**：**改为生效**，把 `wf_config.parameter_grid` 迁入 `search_space.yaml` 并让脚本消费。
- **Option C**：保留双轨，但要求二者**必须一致**并由测试断言相等。
- **Agent Recommendation**：**Option B**（长期）+ 立即加 §6.2 的 `search_space_version` / `search_space_hash`。
- **Why**：`search_space.yaml` 的语义（`max_trials_total` / `max_candidates` / families）正是 §H 附录与 `autonomous-discovery.md` 所需要的；迁入后可承载版本化，而 `wf_config` 更适合承载窗口/成本。
- **Impact**：**阻塞 P7**；且不修会**静默改变研究范围**。

## D9 — Evaluation Tier taxonomy

- **Question**：谁声明 `evaluation_tier`？何时声明？是否新增「不得事后下调」条款？是否要求所有产物携带 tier？
- **Current Facts**：`PROTOCOL_EVALUATION_TIER = None`，**无声明者**；§4 要求「开始前声明」（`:156`）但无禁止下调条款（对照 §20 `:636` 有）。
- **Option A**：在 `wf_config.yaml` 增加 `evaluation_tier` 字段，于**运行开始前**声明；补禁止下调条款；产物回显。
- **Option B**：在 `results.tsv` 追加 tier 列；由研究者在写结果时声明。
- **Option C**：维持现状（不声明），但要求**每个**产物显式写 `evaluation_tier = null` + `NOT_PERFORMED` 理由（P4 已如此）。
- **Agent Recommendation**：**Option A**。
- **Why**：tier 是**输入**（选择器），必须在评估开始前确定；放在 `wf_config` 可与运行绑定，无法事后改。
- **Impact**：决定「哪些组件必需」在制度上是否存在；不裁定则 MAJOR_CANDIDATE 必需集永远无法闭合。

## D10 — `quant-protocol.md` duplicate handling

- **Question**：双拷贝如何处理？（本轮已证明**无语义差**）
- **Current Facts**：`:9-1210` 与 `:1211-3807`；37 对重复一级标题，36 对逐字相同；唯一差异为 frontmatter 粘连符（`lines[1203]`）。
- **Option A**：保留双拷贝 + 文件头声明「引证须标注 copy=1|2」。
- **Option B**：删除第一拷贝，保留完整版（含附录 G–L）。
- **Option C**：拆成两个独立文件（协议正文 vs 扩展附录）。
- **Agent Recommendation**：**Option B**。
- **Why**：既然无任何语义差，保留双拷贝只带来**行号引证歧义**（削弱「引用前必须 grep 行号」的纪律）；第二拷贝内容更全（附录 A–L）。
- **Impact**：低（仅影响引证与检索）。**本轮不删除、不修改。**

## D11 — `config_version` 拆分（新增）

- **Question**：三份 config 共用 `CONFIG-20260922-V01` 是否拆分？
- **Current Facts**：`search_space.yaml` / `split_config.yaml` / `wf_config.yaml` 版本号**全同但内容不同** ⇒ 无法区分。`data/splits/*.yaml` **无版本号**。
- **Option A**：拆为 `split_config_version` / `wf_config_version` / `search_space_version` 三独立键。
- **Option B**：保留单一 `config_version`，改为**自动加入文件哈希**。
- **Option C**：不改，靠 sha256 人工比对。
- **Agent Recommendation**：**Option A**。
- **Why**：三份文件变更频率与所有者不同；共用版本号使「哪次运行用了哪套配置」不可证。
- **Impact**：影响历史可复现性与 §13.3 的组合指纹。

## D12 — `walk_forward.py` 是否纳入 `code_version`（新增）

- **Question**：83KB 的 WFO 主程序 `scripts/walk_forward.py` 不在 `code_version` 范围内，是否纳入？
- **Current Facts**：`CODE_VERSION_SCOPE_INCLUDE = ("scripts/quantlab/**/*.py",)`；`walk_forward.py` 是**生产主程序**却不在内 ⇒ 其变更**不改变 `code_version`**。
- **Option A**：扩展 include 至 `scripts/**/*.py`。
- **Option B**：把 `walk_forward.py` 移入 `scripts/quantlab/`。
- **Option C**：不改（依赖 `strategy_version` 覆盖）。
- **Agent Recommendation**：**Option A**。
- **Why**：`code_version` 的目的就是「证明 WFO 逻辑未变」；当前恰恰漏掉了 WFO 逻辑本身。
- **Impact**：影响 P4 及后续全部实验的可复现性声明。

## D13 — 孤儿要求归属（新增）

- **Question**：§28 Cost Sensitivity / §30 Equity Curve / §31 Complexity / §32 Failure Modes / §33·§34 Reproducibility / §50 Configuration Governance 归谁？
- **Current Facts**：协议明文要求，但**无组件承接**（H-6）。§28 且是 MAJOR_CANDIDATE 必需项。
- **Option A**：新增 P11–P16（或直接指派给现有 P）。
- **Option B**：全部归「报告层 / Cross-phase」。
- **Option C**：暂标 `UNASSIGNED`，待 D1 定后统一指派。
- **Agent Recommendation**：**Option C**（先 D1，再指派）。
- **Why**：归属依赖编号裁定；在 D1 之前指派会产生第二套不兼容编号。
- **Impact**：**阻塞 MAJOR_CANDIDATE 必需集闭合**。

## D14 — Trial Ledger 列扩展（新增）

- **Question**：是否扩展 `LEDGER_COLUMNS`（增 `counts_toward_dsr_n` / `search_space_hash` / `parameter_grid_hash` / `evaluation_tier`）？是否创建机器可读登记册文件？
- **Current Facts**：当前 30 列；**无任何字段能表达「该行是否计入 DSR N」** ⇒ DSR 不可审计（§12.3）。
- **Option A**：扩展列（additive + versioned，`TRIAL-LEDGER-2.0.0`），并创建 `reports/phase2-protocol-registers.json`（标注 `production_input: false`）。
- **Option B**：只扩展列，不创建 JSON。
- **Option C**：不改，靠外部映射表。
- **Agent Recommendation**：**Option B**（先扩展列；JSON 登记册非必需）。
- **Why**：账本自描述性优先；外部映射表会引入「账本 + 映射」双事实来源，反而加剧跨阶段语义分叉。JSON 登记册可在用户明确需要机器可读时再建。
- **Impact**：决定 DSR 能否**可审计**接线；影响 P5/P7/P9 的登记义务。

---

# 停机声明

```text
PROTOCOL_RECONCILIATION_COMPLETE
Report: reports/phase2-protocol-reconciliation.md
Implementation: NOT_STARTED
Research: NOT_STARTED
Production Data: UNCHANGED
Historical Assets: UNCHANGED
Waiting for: USER_DECISION_REQUIRED
```

**本次交付附件**

| # | 附件 | 内容 |
|---|---|---|
| 1 | 本轮实际修改文件清单 | 见文末「修改文件清单」 |
| 2 | 文件 sha256 | 见文末「文件 sha256」 |
| 3 | 是否修改生产代码 | **否**（`NOT_MODIFIED`） |
| 4 | 是否修改配置 | **否**（`NOT_MODIFIED`） |
| 5 | 是否修改实验数据 | **否**（`NOT_MODIFIED`） |
| 6 | 是否访问 locked OOS | **否**（`NOT_ACCESSED`） |
| 7 | USER DECISION REQUIRED 清单 | **D1–D14**（见 §17 与上文） |

**没有明确的下一轮授权，不得继续。**

---

## 修改文件清单（本轮）

| 文件 | 类型 | 说明 |
|---|---|---|
| `reports/phase2-protocol-reconciliation.md` | **新增** | 本报告（纯设计性 reconciliation report） |
| `.workbuddy/memory/2026-09-24.md` | 追加 | 工作日志（追加式） |
| `.workbuddy/memory/MEMORY.md` | 更新 | 项目长期记忆（协议收口结论 + 待裁定项） |

**未修改**：`scripts/**`、`configs/**`、`data/**`、`experiments/**`、`results.tsv`、`knowledge/**`、`tests/**`、`reports/phase2-p4-*`、`reports/phase2-overall-gate-review.md`。

## 文件 sha256

见 `reports/phase2-protocol-reconciliation.md.sha256` 或文末工具输出（写入后计算）。
