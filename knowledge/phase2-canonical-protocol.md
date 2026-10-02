# Phase 2 Canonical Protocol —— 唯一权威协议

```text
protocol_id      : QUANT-PHASE2-PROTOCOL
protocol_version : 1.0.14
status           : RATIFIED
ratified_at      : 2026-09-24
ratified_by      : USER (explicit grant, see §0)
supersedes       : nothing (pure addition; no historical text rewritten)
authority_rank   : 1 (highest for Phase 2 component semantics)
```

> **本文件是 Phase 2 组件语义的唯一定义来源。**
> 它不是 Phase 2 实施，也不授权任何实施。它只把已批准的裁定固定为可审计的契约。
>
> **SPECIFIED ≠ IMPLEMENTED ≠ WIRED ≠ EXECUTED**（§18）。
> 本文件中绝大多数条目是 `SPECIFIED` + `RATIFIED`，其实现状态另见 §19 与
> `reports/phase2-protocol-ratification.md`。

> **迁移注记（v1.0.14 / 2026-10-01，PATCH）**：**§3 扩展两小节** ——
> 新增 **§3.1a**（`dsr_n` 与「策略族数」是不同命名空间：后者人类可读、绝不进入任何计算）
> 与 **§3.1b**（`dsr_n` 分母完整性：**不得**以「数据有偏」为由剔除已登记的 trial，
> 理由是 DSR 惩罚「尝试过多少次」而非「尝试质量」）。**均不改任何既有裁定/定义/公式**
> （`DSR_N` 定义本身逐字未变），只**澄清**两个易混点。依据：用户显式裁定
> （2026-10-01，UD-17 Step 2 前置问题 Q3）「两句都写入协议」。
>
> **迁移注记（v1.0.13 / 2026-10-01，PATCH + 新增一节）**：**新增 §21octies
> （记忆文件分工）**。它固定「`MEMORY.md` 只放规则/约定/指针、`REGISTERS.md` 放登记册
> 与数值、`<date>.md` 放当天流水」的分工，以及「`MEMORY.md` 按**字节**守 75% 余量、
> 由 `scripts/quantlab/trim_memory.py` 维护」的纪律。**纯文案约定，不改变任何既有裁定**
> （不改判定逻辑/阈值/公式/门槛、不删不改历史文本），故依 §16.2 为 patch
> （`1.0.12` → `1.0.13`）。依据：用户授权（2026-10-01）「修复 MEMORY.md 维护效率问题」。

> **迁移注记（v1.0.12 / 2026-09-27，PATCH + 新增两节）**：**新增 §21sexies
> （工作节奏约定）与 §21septies（策略开发两条硬性要求）**。二者**均不改变任何
> 既有裁定**（不改判定逻辑/阈值/公式/门槛、不删不改历史文本），故依 §16.2 为 patch
> （`1.0.11` → `1.0.12`）。具体：
> (a) §21sexies —— 把「日常小改动攒到 2–3 个一起提交为一轮」固定为标准工作方式，
> 并列出**不受攒批约束**、发现即开轮的五类严重问题（look-ahead 等）；
> (b) §21septies —— 把「可优化参数只能出现在信号生成函数、禁止出现在指标计算
> 函数」与「必须运行 `lookahead-analysis`/`recursive-analysis` 并贴原始输出」
> 固定为策略开发的硬性要求（含交付报告逐个核对参数位置的义务）。
> 依据：用户授权（2026-09-27）「把『攒够几个小改动再一起提交』定为标准工作方式」
> 与「加入策略开发提示词的两条硬性要求」。

> **迁移注记（v1.0.11 / 2026-09-27，PATCH + 细化一节）**：**新增
> §21quinquies.6 落盘换行实现不变式（P15-D3）**，并在 §21quinquies.4 明确
> 「trial 台账 ``evidence_status`` 列本轮**必须全空**」。背景：本轮交付后
> 复核发现两处缺陷——(a) 账本写盘用 `Path.write_text()`，在 Windows 上把 `\n`
> 翻译为 `\r\n`，使「只加 1 列 / 1 键」的标注在**字节层面**改写每一行行尾
> （实测 CRLF 3 → 273），并使表头末列名带尾随 `\r`；(b) 先前误把
> `UNTRUSTED_REFERENCE` 写入 trial 台账某**IS_Train 网格试验行**，而该行与
> look-ahead 发现毫无关系（P15 的 trial 台账 272 行全为 `IS_Train`/`T-01`，
> 不含任何 TRUE_OOS 行）。二者均已修正：账本写盘改显式 `newline="\n"`，
> trial 台账 ``evidence_status`` 列**全部还原为空串**，标注只保留在 OOS 台账。
> 依 §16.2，本轮为**不改任何裁定的实现契约细化** ⇒ patch（`1.0.10` → `1.0.11`）。
> 依据：用户授权「将 P15 TRUE_OOS 结果标注为 UNTRUSTED_REFERENCE」（2026-09-26）
> 及其后续复核（2026-09-27）。

> **迁移注记（v1.0.10 / 2026-09-26，PATCH + 新增一节）**：**「如何看待一条记录」的
> 元数据机制正式登记**。本轮**不开新裁定**（不改任何判定逻辑/阈值/公式/门槛、不改
> 任何评估结果），而是新增 **§21quinquies**（独立成节）：定义 ``evidence_status``
> 这一**证据解读状态**受控取值域，并把 `UNTRUSTED_REFERENCE` 固定为「评估在系统层
> **合法执行**（one-shot 已消费、记录真实不可篡改），但其结果**不得**被当作策略真实
> 表现的证据使用，原因**独立于评估机制本身**」的正式语义。
> 依 §16.2，本轮为**一节说明 + additive 字段**、不改任何裁定内容 ⇒ patch
> （`1.0.9` → `1.0.10`）。
> 依据：用户任务书「授权：将 P15 TRUE_OOS 结果标注为 UNTRUSTED_REFERENCE」（2026-09-26）。

> **迁移注记（v1.0.9 / 2026-09-26，PATCH + 新增一节）**：**横截面策略 IS_Train
> 迭代的正式登记**。本轮**不开新裁定**（不改任何判定逻辑/阈值/公式/门槛），而是
> 新增 **§21quater**（独立成节，**不并入**常规版本升级说明）：登记「在 40 标的
> 宇宙上实现并迭代一个市场中性横截面多空策略」这一**执行动作**已经发生，并固定
> 其 trial 登记口径（每一次参数候选评估 = 一条 `T-01`，`counts_toward_dsr_n` 由
> §2.4 矩阵派生，**不得由 agent 自报『这次不算数』**）。
> 依 §16.2，本轮为**执行动作登记 + 一节说明**、不改任何裁定内容 ⇒ patch
> （`1.0.8` → `1.0.9`）。
> 依据：用户任务书「授权：横截面策略——正式开始 IS_Train 迭代」（2026-09-26）。

> **迁移注记（v1.0.8 / 2026-09-26，PATCH + 新增两节）**：**P13-D1 资产损失的正式登记
> + 通用写入前防护**。本轮**不开新裁定**（不改任何判定逻辑/阈值/公式），而是：
> ① 新增 **§21bis**（独立成节，**不并入**常规版本升级说明）：登记 `data/manifests/
> manifest.json` 的 Phase-1 原始字节因 `build_manifest.py --universe` 原地覆盖而
> **永久丢失**；对该文件的冻结校验**自此由字节级正式降级为语义级**（`data_version`
> == 归档值）。这是**一次真实的历史资产损失**，不是常规变更。
> ② 新增 **§21ter**（写入前防护契约）：任何写入类脚本在**写盘之前**必须检查目标路径
> 是否命中已登记冻结/受保护路径（含所有 phase 清单的 `sha256_before`/`sha256_after`
> 路径 + locked OOS 相关路径），命中即 `FrozenPathWriteError`（fail-closed）。
> **「先写完再让哈希守卫在测试阶段发现」被明确定义为不足够。**
> 依 §16.2，本轮为**追加义务 + 单文件校验方式降级**、不改任何裁定内容 ⇒ patch
> （`1.0.7` → `1.0.8`）。
> 依据：用户任务书「P13-D1 断裂的正式登记 + 通用写入前防护」（2026-09-26）。

> **迁移注记（v1.0.7 / 2026-09-25，PATCH，横截面基础设施轮）**：
> 本轮把流水线从「单标的」升级为「装得下横截面」，**不引入新裁定、不改任何判定
> 逻辑/阈值/公式**，仅就三处**语义边界**作一句话说明，并同步 §20.2 的字段表：
> 1. **多标的段读取**：`evaluation/governance.py` 的 `load_segment_series` 之外新增
>    `load_segment_basket`（**同一道门**，逐标的过 `load_segment_series`，强制观测段
>    索引逐位一致，不一致即拒——**不取交集**）。单标的调用路径**逐位不变**。
> 2. **组合权益坍缩在调用方**：`oos.py` / `is_validate.py` 的 `symbol: str` 扩展为
>    `str | list[str] | tuple[str,...]`。多标的时，`equity=None` 的**代理**权益为
>    等权归一化组合（`basket_reference_close`）；**真实**横截面策略必须由调用方注入
>    由多空组合坍缩出的组合权益。**指标/契约层（`metrics.py` / `contracts.py`）与
>    标的数无关，未改动**。`IS_VALIDATE_PASSED` 判定逻辑**未改动**（仍是纯流程完整性、
>    无任何指标阈值）。
> 3. **segment_manifest schema 2.0**：`data/processed/*/segment_manifest.json` 由单标的
>    标量升级为多标的结构（`symbols[]` + `symbols_summary`），旧标量键保留为「首个
>    标的的镜像」（`legacy_scalar_mirror_of` 显式标注）。**段级字段（`range` /
>    `read_allowed_research_phase` / `lock`）的语义逐字不变** ⇒ `access.py` /
>    `governance.py` 无需改动即继续可读；老的单标的格式（schema 1.0）**仍可读**。
> 4. **§20.2 字段表补齐**：把 `parameter_hash` 放宽为「`param_hash` 或通用
>    `params_json`（+ 一致性锚 `params_json_hash`）」，并登记横截面参数列
>    （`ranking_window` / `n_quantiles` / `rebalance_frequency` / `universe_ref` /
>    `universe_hash` / `universe_size` / `weighting`）。schema 1.1.0 → 1.2.0，
>    仍严格 **additive / versioned / backward compatible**（§20.6）。
> 依据：用户任务书「授权：横截面基础设施——数据下载 + 三处架构改造 + 台账 schema
> 补丁」（2026-09-25）。**本轮不写任何策略逻辑、不做 IS_Train、不 record_trial、
> 不增 dsr_n。**

> **迁移注记（v1.0.1 / 2026-09-24）**：§1.4 原先写作「`changed: true` 的 **7** 项」，
> 与 `mappings` 实际内容不符（实际为 8 项：P2/P3/P5/P6/P7/P8/P9/P10；P1、P4 为
> `changed: false`）。该数字是**文字错误**，已更正为 8。
> 本次更正**不改变任何裁定内容**——`mappings` 表本身从未被改动。
> 依据 §16.2，纯文字更正 → patch 版本（`1.0.0` → `1.0.1`）。

> **迁移注记（v1.0.2 / 2026-09-24）**：`IR-12`（退化区间穿过相位门 fail-open）
> 与其同类缺陷「`ungoverned_scope` 全局 fail-open」**已实施修复**。
> 修复是**收紧既有内核行为**（`access._range_of` 拒绝退化区间；
> 豁免必须携带其声明区间），未新增协议裁定、未改变任何 §1–§18 的语义。
> §5.5 与 §19.1 的对应行已从「已登记 backlog」更新为「已修复」。
> 依 §16.2，行为收紧且不改变裁定内容 ⇒ patch（`1.0.1` → `1.0.2`）。

> **迁移注记（v1.0.3 / 2026-09-24）**：`IR-10`（`IS_Validate` 未锁定）**已按用户
> 授权的范围实施** —— 授权范围是「把 `is_validate_completed` 从调用方自报的布尔值
> 改成系统写入的状态；状态不可逆；TRUE_OOS 入口校验该状态确为系统写入」，
> 而非 §19.1 原先措辞里的「锁定 manifest 的 `read_allowed_research_phase`」。
> 实施方式：新增 `quantlab.evaluation.is_validate`（系统执行 + append-only 完成记录），
> `IS_Validate completed` 现由该记录判定；`IS_Validate` 的**物理可读性**保持
> `read_allowed_research_phase: true`（协议 §14.3 明确 RESEARCH 相可读
> `IS_Train` / `IS_Validate` —— 给它加磁盘锁会与该条冲突）。
> 因此本次**同时修订 §5.5 与 §19.1 中 `IR-10` 行的措辞**，使其与已实施语义一致；
> 该措辞修订不改变任何裁定内容，依 §16.2 ⇒ patch（`1.0.2` → `1.0.3`）。

> **迁移注记（v1.0.4 / 2026-09-24）**：`IR-7`（无代码强制 `PARAMETER_FROZEN`）**已按
> 用户授权的范围实施**，并同时**定义**了 `IS_VALIDATE_PASSED` 的判据。
> 三处措辞变更，**均不改变任何裁定内容**：
> ① **`PARAMETER_FROZEN` 改由系统写入记录判定**（新增
> `quantlab.evaluation.param_freeze`）：`FreezeDeclaration.parameters_frozen` 字段
> 保留（§2.2 字段兼容），但**不再是 TRUE_OOS 的判据**；判定依据是 append-only
> 台账里 `written_by = SYSTEM` 的冻结记录，记录**绑定参数指纹**且**不可逆**
> （同一 Experiment 冻结后不得改参数；改参数须新建 Experiment，§14.2）；
> ② **`IS_VALIDATE_PASSED` 的判据被明确定义为纯流程完整性**（§5.4）：执行未中途
> 报错 + 未跳过应覆盖的数据段 + 未跳数据；**不含任何性能/指标阈值**，
> 是 sanity check 而非 selection filter。**未通过 ≠ 策略差**；若未来要加性能门槛，
> **必须新的裁定**，不得并入本条判定；
> ③ §5.5 与 §19.1 的 `IR-7` 行由「已登记 backlog」更新为「已修复」。
> 依 §16.2，以上均为措辞/判定口径的显式化（未新增裁定、未改变 §1–§18 语义）
> ⇒ patch（`1.0.3` → `1.0.4`）。

> **迁移注记（v1.0.5 / 2026-09-24）**：UD-8 / UD-9 两项**小修**（用户显式裁定的
> 两项 review 遗留项，不开新协议裁定）：
> ① **UD-8 —— 写入口不得有「沉默的默认值」**：
> `IsValidateLedger.append_completion` 的 `passed` 形参由「默认 `False`」改为
> **必填、无默认值**。原默认值看似 fail-closed，实际把**程序疏漏**伪装成
> **判定结论**（漏传与明确判为「不通过」在台账里不可区分）。漏传现直接
> `TypeError`（fail-fast，且在写盘之前抛出 ⇒ 不留半条记录）。
> 生产调用点 `run_is_validate` 本就显式传值，无行为变更。
> ② **UD-9 —— 台账必须能回答「冻结的是哪组参数」**：
> `param_freeze` 冻结记录新增 `parameters` 字段（参数原文的 canonical JSON），
> 与既有 `parameters_hash` **并存且同源**；新增 `param_text` 与
> `verify_freeze_record`（重算指纹自证一致）。指纹用途**不变**（快速比对），
> 原文仅用于**事后审计**。属 **additive schema 变更**：既有字段一个不少，
> 旧「指纹-only」记录仍然有效。模块版本 `PFZ-0.1.0` → `PFZ-0.2.0`，
> `ISV-0.2.0` → `ISV-0.3.0`。
> 依 §16.2，两项均为**收紧/追加**且**不改变任何裁定内容**（判据、门槛、
> 允许/禁止均未变）⇒ patch（`1.0.4` → `1.0.5`）。

> **迁移注记（v1.0.6 / 2026-09-25）**：**P11-D1 缺陷修复**（收益率序列与权益曲线
> 断链）。`evaluate_true_oos` / `run_is_validate` 接受 `equity=` 注入真实策略权益，
> 但 `returns` **始终**取 `close.pct_change()`（标的买入并持有）⇒ 同一份产出里
> 消耗 `equity` 的指标（`total_return`/`cagr`/`max_drawdown`/`calmar`）描述策略，
> 消耗 `returns` 的指标（`sharpe`/`sortino`/`volatility`/矩族）却描述标的。
> 修复：新增 `contracts.derive_returns_from_equity(equity, close)`（`equity=None`
> 时**逐位保持原行为**，给出时与注入权益同源），两个端点改用它。
> **这是一次修正，不是一条新规则** —— 未新增/修改任何裁定，未改动任何判据、
> 门槛、公式或台账 schema（`dsr_n` 不变、不注册新 trial、不重跑一次性步骤，
> 详见 `reports/phase2-p11d1-fix-annotation.json`）。本次修复**同时确认**
> DSR 数值**未被该缺陷污染**（其输入本就来自策略 `bar_returns`）。
> 模块版本 `P3-OOS-0.1.0` → `P3-OOS-0.1.1`、`ISV-0.3.0` → `ISV-0.3.1`。
> 依 §16.2，纯修正且不改变裁定内容 ⇒ patch（`1.0.5` → `1.0.6`）。

---

## 0. 授权与效力来源

本文件所述条款的效力来源是**用户在 2026-09-24 给出的显式批准**，
批准原文的形式为：

> 「我现在明确批准 D1–D15。以下内容即为本项目当前的正式用户裁定（USER RATIFICATION）。
> 不得再次要求我确认这些 D 项。但是：**批准 Protocol ≠ 授权实施 Phase 2。**」

同时该授权明确声明：

```text
Implementation = NOT_STARTED
Research = NOT_STARTED
Production Data = UNCHANGED
Historical Assets = UNCHANGED
Locked OOS = UNTOUCHED
```

**效力边界**：

| 本文件**能**做的 | 本文件**不能**做的 |
|---|---|
| 定义术语、编号、契约、schema 规范 | 授权实施任何 Phase 2 组件 |
| 声明哪些行为被禁止 | 修改历史资产或历史报告 |
| 列出未来实施必须满足的前置 | 替未来实施做技术选型 |

**优先级顺序**（用户授权 §35 逐字采纳）：

```text
1. 用户明确批准的 D1–D15
2. 历史不可变原则
3. 当前 canonical protocol（本文件）
4. 既有 implementation
5. 历史报告 wording
```

> 高优先级规则**不得通过修改历史资产来实现**。

---

## 1. Canonical Phase Map（D1）

### 1.1 唯一 active 编号

本项目 Phase 2 **只允许存在一套 active canonical numbering**：

| ID | 能力 | 中文 | 当前状态 |
|---|---|---|---|
| **P1** | Performance | 绩效度量 | `P1_READY` |
| **P2** | Risk | 风险聚合 | `NOT_PERFORMED` |
| **P3** | TRUE OOS Single Evaluation | 真 OOS 一次性评估 | `NOT_PERFORMED` |
| **P4** | Walk-Forward Analysis | 步进分析 | `P4_READY` |
| **P5** | Monte Carlo | 蒙特卡洛 | `NOT_PERFORMED` |
| **P6** | Multiple Testing / Statistical Correction | 多重检验与统计校正 | `NOT_PERFORMED` |
| **P7** | Parameter Stability | 参数稳定性 | `NOT_PERFORMED` |
| **P8** | Regime Analysis | 市场状态分析 | `NOT_PERFORMED` |
| **P9** | Stress Testing | 压力测试 | `NOT_PERFORMED` |
| **P10** | Concentration / Risk of Ruin | 集中度 / 破产风险 | `NOT_PERFORMED` |

**DSR 的归属**：

```text
DSR = statistical correction component
      属于 P6 / Multiple Testing 层
```

DSR **不是**独立 P 编号，也不占用 P 编号；它是 P6 层内的一个统计校正组件。

### 1.2 机器可读定义

```yaml
canonical_phase_map:
  P1:  {capability: PERFORMANCE,                tier_scope: [EXPLORATORY, MAJOR_CANDIDATE, FINAL_CANDIDATE]}
  P2:  {capability: RISK_AGGREGATION,           tier_scope: [EXPLORATORY, MAJOR_CANDIDATE, FINAL_CANDIDATE]}
  P3:  {capability: TRUE_OOS_SINGLE_EVALUATION, tier_scope: [FINAL_CANDIDATE]}
  P4:  {capability: WALK_FORWARD_ANALYSIS,      tier_scope: [MAJOR_CANDIDATE, FINAL_CANDIDATE]}
  P5:  {capability: MONTE_CARLO,                tier_scope: [MAJOR_CANDIDATE, FINAL_CANDIDATE]}
  P6:  {capability: MULTIPLE_TESTING_STATISTICAL_CORRECTION, tier_scope: [MAJOR_CANDIDATE, FINAL_CANDIDATE]}
  P7:  {capability: PARAMETER_STABILITY,        tier_scope: [MAJOR_CANDIDATE, FINAL_CANDIDATE]}
  P8:  {capability: REGIME_ANALYSIS,            tier_scope: [FINAL_CANDIDATE]}
  P9:  {capability: STRESS_TESTING,             tier_scope: [FINAL_CANDIDATE]}
  P10: {capability: CONCENTRATION_RISK_OF_RUIN, tier_scope: [FINAL_CANDIDATE]}
dsr_component:
  belongs_to: P6
  component_kind: STATISTICAL_CORRECTION
  is_phase: false
```

**不变式**：`len(canonical_phase_map) == 10` 且键集合恰为 `{P1..P10}`。

### 1.3 历史编号的处理（**不得机械替换**）

仓库中存在的历史编号口径（登记，**不重写**）：

| 口径 | 来源文件 | 性质 |
|---|---|---|
| **α** | `reports/phase2-entry-gate.md` | 历史组件编号（与 canonical 在 P2/P3/P5/P6/P7/P8/P9 上**不同**） |
| **β** | `reports/phase2-p1-performance-audit.md`、`reports/phase2-p4-walk-forward-audit.md` | 历史组件编号（**与本 canonical 一致**） |
| **γ** | `reports/evaluation-engine-phase1-final-audit.md`、`reports/evaluation-implementation-gap-audit.md` | **优先级分层**（P0/P1/P2/P3 = 严重度），**独立命名空间** |

**规则**：

1. 历史报告**保留原文**，不得机械字符串替换。
2. 历史报告中的编号一律视为 **historical numbering**，需经 §1.4 的 migration map 解释。
3. **γ 命名空间与组件编号永久隔离**：`P0/P1/P2/P3` 在 γ 语境下表示严重度等级，
   **不得**与 `P1/P2/P3` 组件编号混读。引证 γ 时必须显式写 `γ-P0` / `γ-P2` 形式。

### 1.4 Historical Numbering Migration Map

`MIGRATION_MAP` 用于把历史编号翻译为 canonical。**它不是替换表，是解释表。**

```yaml
historical_numbering_migration:
  source_alpha: reports/phase2-entry-gate.md
  status: HISTORICAL_SUPERSEDED
  mappings:
    P1:  {alpha: P1,  canonical: P1,  changed: false}
    P2:  {alpha: P2,  canonical: P2,  changed: true, note: "α 记为 Monte Carlo；canonical 为 Risk"}
    P3:  {alpha: P3,  canonical: P3,  changed: true, note: "α 记为 Parameter Stability；canonical 为 TRUE OOS Single Evaluation"}
    P4:  {alpha: P4,  canonical: P4,  changed: false}
    P5:  {alpha: P5,  canonical: P5,  changed: true, note: "α 记为 Multiple Testing；canonical 为 Monte Carlo"}
    P6:  {alpha: P6,  canonical: P6,  changed: true, note: "α 记为 DSR；canonical 为 Multiple Testing/Statistical Correction"}
    P7:  {alpha: P7,  canonical: P7,  changed: true, note: "α 记为 Regime；canonical 为 Parameter Stability"}
    P8:  {alpha: P8,  canonical: P8,  changed: true, note: "α 记为 Stress；canonical 为 Regime Analysis"}
    P9:  {alpha: P9,  canonical: P9,  changed: true, note: "α 记为 Concentration；canonical 为 Stress Testing"}
    P10: {alpha: P10, canonical: P10, changed: true, note: "α 记为 Risk of Ruin；canonical 为 Concentration/Risk of Ruin"}
  source_beta: [reports/phase2-p1-performance-audit.md, reports/phase2-p4-walk-forward-audit.md]
  status_beta: COMPATIBLE
  note_beta: "β 与 canonical 逐项一致，无需翻译。"
  source_gamma: [reports/evaluation-engine-phase1-final-audit.md, reports/evaluation-implementation-gap-audit.md]
  status_gamma: SEPARATE_NAMESPACE
  note_gamma: "γ 是优先级分层，与组件编号永久隔离；不得翻译为 canonical 组件。"
```

> **`changed: true` 的 8 项即为必须依赖本 migration map 才能正确阅读历史报告的项**
> （P2 / P3 / P5 / P6 / P7 / P8 / P9 / P10；P1 与 P4 与 canonical 一致，`changed: false`）。
> 本文件**不修改**任何历史报告；migration 通过本 map 生效。
>
> **γ 命名空间不参与本计数**：它是优先级分层，不是组件编号（§1.3）。

---

## 2. Trial Definition（D2）

### 2.1 四层区分

正式采用**分层 Trial Definition**。四个概念**必须独立计算**：

```text
Execution
    实际执行的一次计算 / 回测 / 模拟

Trial
    对策略、参数、模型或决策进行一次可比较的研究尝试

Selection Opportunity
    研究者能够根据结果决定继续、修改、淘汰或选择的机会

Statistical Trial / DSR Trial
    计入 Multiple Testing / DSR 的 N 的 Trial
```

### 2.2 Trial Contract（必需字段）

一个对象成为 **Trial**，必须同时具备：

```text
trial_id
experiment_id
trial_kind
execution_id
parameter_hash
trial_status
counts_toward_dsr_n
```

缺少任一字段者，**不得**被计为 Trial。

### 2.3 核心原则

```text
Execution Count
    ≠
Trial Count
    ≠
DSR N
```

三者**必须能够独立计算**。任何实现把三者合并为一个数字，即为违反本协议。

### 2.4 Trial Definition Matrix

对每一类操作必须显式登记五项：

```text
operation
is_execution
is_trial
is_selection_opportunity
counts_toward_dsr_n
reason
```

**已登记的 13 类操作**（对应 reconciliation §4.2 的 T-01…T-13）：

| operation | is_execution | is_trial | is_selection_opportunity | counts_toward_dsr_n | reason |
|---|---|---|---|---|---|
| `T-01` 单次 IS 网格回测（固定窗、固定组合） | `true` | `true` | `true` | **`true`** | 单次参数候选评估，直接影响选择 |
| `T-02` WFO 逐窗参数搜索（一窗内全部组合） | `true` | `true`（展开为 T-01 集合） | `true` | **`true`** | 每组合都是独立选择机会 |
| `T-03` WFO 窗口本身（window） | `false` | **`false`** | `false` | **`false`** | 窗口是 Trial 的**属性**（`window_id`），不是主体 |
| `T-04` Multiple Testing 的假设检验 | `true` | `false` | `false` | **`false`** | 它**消费** `N`，**不产生** `N` |
| `T-05` DSR 的一次计算 | `true` | `false` | `false` | **`false`** | 统计校正，不产生新的选择机会 |
| `T-06` Monte Carlo 单次重采样 | `true` | `false` | `false` | **`false`** | 重采样是对**同一**策略的分布刻画，不产生新假设；若计入会把 `N` 抬到失真（10⁴ 量级） |
| `T-07` Parameter Stability 单次邻域扰动 | `true` | **`true`** | `true` | **`true`** | 每个扰动点是**独立参数候选**，构成真实的参数选择空间 |
| `T-08` Regime 分层分析 | `true` | `false` | `false` | **`false`** | 是对既有结果的重切分，不产生新候选 |
| `T-09` Stress 单次场景回测 | `true` | `false` | `false` | **`false`** | 场景是**合成扰动**，不参与参数选择 |
| `T-10` Concentration 分析 | `true` | `false` | `false` | **`false`** | 分析而非实验 |
| `T-11` OOS 单次终局评估（P3） | `true` | `false` | `false` | **`false`** | 终局**消费**，不产生候选；且只读一次 |
| `T-12` 定稿重跑 / 复现跑 | `true` | `false` | `false` | **`false`** | 复现不产生新假设 |
| `T-13` 历史不可恢复项（账本建立前） | `UNKNOWN` | `UNKNOWN` | `UNKNOWN` | **`UNKNOWN`** | **禁止补造**（§3.3） |

### 2.5 强制禁令

**不得**把以下任一自动等同于 Trial：

```text
Monte Carlo simulation
bootstrap sample
stress scenario
walk-forward window
OOS evaluation
```

每一类操作的归类必须以 §2.4 矩阵为准，**不得**由实现者自行推断。

---

## 3. DSR N（D3）

### 3.1 定义

```text
DSR_N = COUNT(unique trial_id
              WHERE counts_toward_dsr_n == true)
```

**计数单位是唯一 `trial_id`**，不是 dataframe 行数。

### 3.1a `dsr_n` 与「策略族数」是**不同命名空间**（不得混用）

报告中允许同时出现**两个数字**，但**只有前者是协议指标**：

| 数字 | 口径 | 用途 | 是否进入任何计算 |
|---|---|---|---|
| `dsr_n` | `COUNT(unique trial_id WHERE counts_toward_dsr_n == true)` | 唯一权威 | ✅ 是（DSR 折扣项 `E[max Z_N]`） |
| **策略族数** | 人类可读的「研究脉络」计数（如 MA / MR / 横截面 = 3） | 仅供人理解研究过程 | ❌ **绝不** |

> **「策略族数仅用于人类理解研究脉络，不是协议定义的 `dsr_n`，不得在任何代码、
> ledger 字段或多重检验计算中使用。」**

例：某轮新增一个横截面策略、其 IS 网格登记 270 条 `T-01`，则 `dsr_n` 由 2 → **272**
（而非「2 → 3」）；「3」只是策略族数。二者**不是矛盾**，是**不同粒度**。

### 3.1b 分母完整性：**不得**以「数据有偏」为由剔除已登记的 trial

`dsr_n` 的分母**包含**所有 `counts_toward_dsr_n == true` 的 `trial_id`，
**不因其底层数据/输入存在缺陷而被排除**。

> 若某批 trial 是在**已证实有偏的 universe / 数据**上跑出的搜索（例如后续发现
> look-ahead），这些 trial **依然计入** `dsr_n`。

理由：DSR / 多重检验惩罚的本质是「你**尝试过多少次**」——即消耗了多少「从 N 次尝试中
选取最大值」的**研究自由度**——而**不是**「你的尝试质量如何」。无论那 270 次用的数据
是否有偏，它们都是**真实发生过**、**已消耗选择机会**的尝试，不得因底层数据有问题就从
分母里剔除；剔除会**低估**真实的过拟合风险。

（对应地，此类结果的「可信度折扣」由 `evidence_status` 承载，与 `dsr_n` 是**两条独立的轴**，
见 §21quinquies。）

### 3.2 五计数分离

必须能够独立计算并分别报告：

```text
execution_count
trial_count
unique_parameter_count
selection_opportunity_count
dsr_n
```

### 3.3 绝对禁止的 N 来源

不得直接使用以下任一作为 DSR `N`：

```text
len(df)
number of windows
number of executions
number of rows
number of simulations
```

**除非**该数字恰好等于 `COUNT(unique trial_id WHERE counts_toward_dsr_n == true)`。
即便数值偶然相等，也**必须**通过 §3.1 的定义路径取得，不得走捷径。

### 3.4 历史数据

```text
历史 DSR N = UNKNOWN
```

如果历史 ledger 无法可靠重建 `N`：

```text
dsr_status = NOT_PERFORMED
```

**永远不得补造。** 具体地，不得从以下任一数值推断历史 `N`：

```text
210 executions
35 parameter hashes
6 WFA windows
```

`reports/evidence-eligibility/historical_oos_boundary_violations.json` 的
`attributable = 0` 事实（`walk_forward_<method>_is_trials.csv` 无 `experiment_id` 列、
文件名只取决于 method ⇒ 多次运行互相覆盖）就是「历史 `N` 永久不可恢复」的证据。

### 3.5 未来生产必须记录

```text
dsr_n
dsr_n_status
dsr_n_source
dsr_n_definition_version
```

`dsr_n_status ∈ {COMPUTED, NOT_PERFORMED, UNKNOWN}`。

### 3.6 已知的历史量级差异（登记，不解决）

同一份历史研究下：

```text
executed_trials        = 210     （逐窗累计）
n_param_hashes         =  35     （去重参数组合）
ratio                  =   6.0   = n_windows
```

这一差异是 §2.3「三计数必须独立」的**存在理由**，不是待修 bug。
历史 `N` 仍为 `UNKNOWN`。

---

## 4. WFA_HOLDOUT vs TRUE_OOS（D4）

### 4.1 术语裁定

P4 中 rolling / expanding 的留出**正式定名为**：

```text
WFA_HOLDOUT
```

其语义类型为：

```text
evaluation_type = IN_SAMPLE_HOLDOUT
```

**不得**称为：

```text
TRUE_OOS
LOCKED_OOS
FINAL_OOS
```

### 4.2 字段兼容

既有产物字段 `oos_*`、`is_*` 等**保留为历史 schema 字段**（不改名，避免破坏历史可比性）。
但其语义**必须**通过显式字段声明：

```text
evaluation_type = IN_SAMPLE_HOLDOUT
```

未来对 P4 产物的任何解读，**必须先读 `evaluation_type`**，不得凭字段名 `oos_*` 推断数据域。

### 4.3 正式区分

```text
IS_TRAIN
IS_VALIDATE
WFA_HOLDOUT          ← IN_SAMPLE_HOLDOUT
TRUE_OOS             ← locked / final unseen
LOCKED_OOS           ← TRUE_OOS 的物理存储形态
```

**判定不变式**：

```text
若 WFA_HOLDOUT 区间 ⊂ IS_TRAIN 区间
则 WFA_HOLDOUT ≠ TRUE_OOS
```

### 4.4 WFE 语义

```text
WFE = WFA Holdout Efficiency
```

**不得**被解释为项目级 TRUE OOS 泛化能力。

**实测事实**（当前 `configs/wf_config.yaml`：`start=2024-01-01`、`n_windows=8`、
`is_length_days=150`、`oos_length_days=30`、`step_days=30`）：全部 8 窗的 train 与
test 区间**都落在 `IS_Train`（`[2024-01-01, 2025-03-31)`）之内**（最晚 test 结束
`2025-01-25`）⇒ 当前 P4 的全部 `oos_*` 均为 `WFA_HOLDOUT`。

### 4.5 TRUE_OOS 的保留语义

`TRUE_OOS` 一词**只**指：

```text
locked OOS / final unseen evaluation
```

物理区间（`configs/split_config.yaml`）：

```text
[2025-07-01, 2026-09-01)
```

---

## 5. IS_Validate Lifecycle（D5）

### 5.1 定义

```text
IS_Validate = frozen validation segment
```

物理区间：

```text
[2025-04-01, 2025-06-30)
```

### 5.2 五条强制规则

1. **与 `IS_Train` 明确分离**（不得混用区间）。
2. **在策略最终冻结前用于 validation**。
3. **只允许按本协议规定执行**。
4. **不能被用于继续搜索参数**。
5. **不能被反复读取形成隐性 selection loop**。

### 5.3 标准生命周期

```text
IS_Train
    ↓
Research / Search
    ↓
IS_Validate
    ↓
Freeze Strategy
    ↓
TRUE_OOS
```

### 5.4 FREEZE gate

参数冻结后：

```text
TRUE_OOS = one-shot
```

进入 `TRUE_OOS` 前必须同时证明：

```text
IS_VALIDATE_COMPLETED
IS_VALIDATE_PASSED
PARAMETER_FROZEN
```

其中 `IS_VALIDATE_COMPLETED` 的自证形式是**系统写入记录**
（`evaluation/is_validate.py`；`written_by = SYSTEM`），**不是**调用方传入的布尔值。

`IS_VALIDATE_PASSED` 的判据是**纯流程完整性**（自 v1.0.4 起明确定义）：

```text
未中途报错
+ 未跳过应覆盖的数据段
+ 未跳数据
-> IS_VALIDATE_PASSED
```

**不含任何性能 / 指标阈值。** 它是 sanity check，**不是** selection filter：

```text
策略表现差 + 流程完整   -> PASSED
策略表现好 + 流程没走完 -> NOT_PASSED
```

因此 `PASSED` **只**代表「IS_Validate 被完整执行过」，**不代表策略质量**。
`INSUFFICIENT_DATA` / `NOT_APPLICABLE`（如占位策略下的 `NO_TRADES`、零波动）
**不**视为流程失败 —— 那是数据/策略属性，不是「流程没走完」。
未来若需引入**性能门槛**，**必须经新的裁定**并作为**独立**判据加入，
**不得**并入本条判定（并入等于在无裁定的情况下抬高进入 `TRUE_OOS` 的门槛）。

`PARAMETER_FROZEN` 的自证形式同样是**系统写入记录**
（`evaluation/param_freeze.py`；`written_by = SYSTEM`），**不是**
`FreezeDeclaration.parameters_frozen` 这个布尔字段。该记录**绑定参数指纹**：

```text
parameters_hash = sha256(canonical_json(parameters))
```

冻结之后，**同一 Experiment 的策略参数不得再变**；如需调整参数，
**必须新建 Experiment ID**（§14.2）。

否则：

```text
TRUE_OOS_ELIGIBLE = false
```

### 5.5 现状登记

| 事实 | 值 | 依据 |
|---|---|---|
| `IS_Validate.read_allowed_research_phase` | `true`（**段本身未加磁盘锁**，与 §14.3 一致） | `data/processed/IS_Validate/segment_manifest.json` |
| `IS_Validate` 是否被评估过 | **从未**（无生产调用点） | `experiments/` 下无该台账文件 |
| `IS_Validate.completed` 的来源 | **系统写入记录**（`written_by = SYSTEM`），非调用方自报 | `evaluation/is_validate.py`；**`IR-10` 已于 2026-09-24 修复** |
| 该状态是否可逆 | **不可逆**：撤销为**追加**事实，且**不重开**验证窗口 | 同上（`is_closed` / `IS_VALIDATE_ALREADY_CLOSED`） |
| `IS_VALIDATE_PASSED` 的判据 | **纯流程完整性**（未报错 + 未跳段 + 未跳数据）；**无性能阈值** | `is_validate._judge_is_validate_passed`（自 v1.0.4） |
| `PARAMETER_FROZEN` 的来源 | **系统写入记录**（`written_by = SYSTEM`），绑定参数指纹；非 `FreezeDeclaration.parameters_frozen` | `evaluation/param_freeze.py`；**`IR-7` 已于 2026-09-24 修复** |
| 冻结后能否改参数 | **不能**：同一 Experiment 冻结后指纹不可变；改参数须新建 Experiment | 同上（`is_closed` / `PARAMETERS_ALREADY_FROZEN`） |
| 相位门对**退化区间**（宽度 ≤ 0）的行为 | **拒绝**（`ILLEGAL_REQUEST_RANGE`） | `IR-12` **已于 2026-09-24 修复** |
| 豁免（`ungoverned_scope`）的作用域 | **仅其声明区间** | 全局 fail-open **已修复**（同一轮） |

> `IR-10` 的修复**没有**给 `IS_Validate` 段加磁盘锁 —— 这一点需要说明，
> 因为 §19.1 原先把它描述为「锁定 `read_allowed_research_phase`」。
> 「未锁定」这一缺口的实质是：**没有服务端可验证的「验证已完成」状态**，
> 于是 TRUE_OOS 只能接受调用方自报的布尔值。修复该缺口只需引入可信状态来源；
> 而「该段可否在研究相被读」是另一件事，已由 §14.3 明确规定为**可读**。
>
> 现已固定的契约：
> - `IS_Validate completed` **只能**由系统执行产生（`run_is_validate`）；
> - 写入后**不可**被覆写回未完成；撤销以追加记录表达，且**不重开**验证窗口；
> - TRUE_OOS 入口**不接**布尔形参，只按记录判定（`written_by == SYSTEM`）。
> 回归测试：`tests/unit/test_p3_true_oos.py`。
>
> `IR-7` 的修复与 `IR-10` **同源**（「可声明的状态不是状态」）：
> - 参数冻结**只能**由系统产生（`param_freeze.freeze_parameters`）；
> - 冻结记录**绑定参数指纹**（`parameters_hash`），因此「冻结后参数被改过」可判定；
> - 同一 Experiment 冻结后**不得**再冻结/换参数（`PARAMETERS_ALREADY_FROZEN`）；
>   撤销以追加记录表达，且**不重开**冻结窗口（否则「撤销 + 换参数重冻结」
>   会成为改动参数的旁路）；
> - TRUE_OOS 入口对该项**不接**布尔形参，只按记录判定；
>   `FreezeDeclaration.parameters_frozen` 字段保留但不再是判据。
> 回归测试：`tests/unit/test_p3_true_oos.py`（含用户点名的两条场景：
> 「调用方声明已冻结但系统未记录」与「冻结后尝试修改参数」）。
>
> **台账必须能回答「冻结的是哪组参数」**（UD-9，自 v1.0.5）：
> 冻结记录同时写入**参数原文**（`param_text` 的 canonical JSON）与
> **参数指纹**（`parameters_hash = sha256(原文)`）。指纹供**快速比对**
> （`assert_parameters_match`，一次字符串相等）；原文供**事后审计**
> （从台账直接读出冻结时的参数集，不必依赖外部文档）。
> 二者**同源** ⇒ 构造上不可能互相矛盾；读回后用 `verify_freeze_record`
> 可重算指纹自证一致（抓「原文被改但指纹未改」的手工篡改）。
> 这是 **additive** 变更：既有字段一个不少，旧的「指纹-only」记录仍然有效
> （只是无法反查原文）。
>
> **写入口不得有「沉默的默认值」**（UD-8，自 v1.0.5）：
> `IsValidateLedger.append_completion(passed=...)` 的 `passed` **必填、无默认值**。
> 默认 `False` 看似 fail-closed，实际后果是**把一次程序疏漏伪装成一次判定结论**
> —— 漏传与明确判为「不通过」在台账里将不可区分。漏传现在直接 `TypeError`
> （fail-fast，且**不写记录**）。凡「判定结果」类字段一律不得有默认值。
>
> `IS_VALIDATE_PASSED` 的**局限**（必须与判据一同呈现）：
> `PASSED` **只**代表 IS_Validate 流程被完整执行过，**不代表策略质量**。
> 它不评估收益 / Sharpe / 回撤或任何阈值；表现再差的策略在流程完整时同样 `PASSED`。
> **加性能门槛需要新的裁定**，不得悄悄并入本条判定。
>
> `IR-12` 与「豁免全局 fail-open」的语义现已固定为**契约**：
> 退化/倒置区间**不得**穿过相位门；豁免**必须**声明其覆盖区间，
> 未声明区间的豁免**不覆盖任何请求**（fail-closed 默认值）。
> 回归测试：`tests/unit/test_ir12_range_and_exemption.py` +
> `tests/unit/test_phase2_canonical_protocol.py::test_d5_phase_gate_semantics_frozen`。

---

## 6. P2 Definition（D6）

### 6.1 正式定义

> **P2 = Risk Aggregation Layer**

P2 **不重复实现** P1 已有的基础 performance metrics。

### 6.2 职责边界

| 组件 | 职责 |
|---|---|
| **P1** | performance measurement（绩效度量） |
| **P2** | risk measurement / risk diagnostics / risk aggregation / risk interpretation |

### 6.3 P2 聚焦范围

```text
volatility / downside volatility
exposure
leverage
drawdown characteristics
tail risk
recovery characteristics
risk concentration
risk-adjusted aggregation
```

### 6.4 与 P1 的重叠量化（登记）

`strategy-evaluation.md` §14 列出 11 项风险，其中 **7 项已由 P1 引擎产出**：

| §14 项 | P1 是否已实现 |
|---|---|
| Maximum Drawdown | ✅ |
| Drawdown Duration | ✅ |
| Recovery Time | ✅ |
| Volatility | ✅ |
| Downside Volatility | ✅（支撑指标） |
| Worst Period | ✅（支撑指标） |
| Tail Losses | ⚠️ 部分 |
| Concentration Risk | ❌ → 归 P10 |
| Liquidity Risk | ❌ → P2 |
| Leverage Risk | ❌ → P2 |
| Risk of Ruin | ❌ → P10 |

**P2 的增量边界**：P2 作为**聚合层**消费 P1 的 25 项指标并产出 §14 的风险结论，
**不新增**已被 P1 覆盖的指标。

### 6.5 未来指标必须建立的元数据

P2 的每一个具体指标，实现时必须登记：

```text
metric
definition
input
formula
status_semantics
reason_code
```

---

## 7. P3 Definition（D7）

### 7.1 正式定义

> **P3 = TRUE_OOS Single Evaluation**

P3 是最终冻结策略的：

```text
one-shot
locked
unseen
out-of-sample
evaluation
```

### 7.2 P3 **不用于**

```text
参数搜索
策略修改
strategy selection
hyperparameter tuning
```

### 7.3 失败处置

如果 P3 后发现策略失败：

```text
不能回到同一个 TRUE_OOS 继续调参
```

必须创建**新的 research lineage / experiment cycle**（见 §12）。

### 7.4 污染规则

如果发生：

```text
OOS_CONTAMINATION
```

原 `TRUE_OOS` 证据**必须失去资格**：

```text
oos_evidence_eligible = false
```

---

## 8. Search Space Authority（D8）

### 8.1 必需属性

Search Space 必须拥有：

```text
canonical source
version
hash
effective timestamp
```

### 8.2 一致性不变式

未来实际使用的 search space **必须**与实验记录中的
`search_space_version` / hash 一致。

**禁止**：

```text
配置文件存在
但实际运行使用另一套 parameter_grid
```

若不一致：

```text
DECLARATION_MISMATCH
```

**禁止静默接受。**

### 8.3 版本化三件套

| 字段 | 语义 |
|---|---|
| `search_space_version` | 人工声明的版本标识 |
| `search_space_hash` | 对**生效网格**（笛卡尔积 + 过滤后）规范化后的 sha256 |
| `parameter_grid_hash` | 对**原始定义**（过滤前）规范化后的 sha256 |

规范化规则：参数元组排序 → JSON `sort_keys=True, separators=(",", ":")` → sha256。

三段之间的区别：`param_hash()` 是**单组合**指纹；上述三者是**整空间**指纹。**不可互换。**

### 8.4 现状冲突（登记为 backlog，本轮不解决）

| 事实 | 值 |
|---|---|
| `configs/search_space.yaml` 是否被消费 | **否**（全仓 `grep -rn 'search_space' scripts/` 零命中） |
| `configs/search_space.yaml` 声明网格 | `fast_period[8,12,16,20] × slow_period[24,32,40,50]` = **16 组** |
| 生效 `wf_config.parameter_grid` | `fast_window[5,8,10,12,15,20] × slow_window[20,26,30,40,50,60]` = **36 组**（`require_fast_lt_slow` 后 **35** 组） |

> **本轮不修改 `search_space.yaml`。** 该 authority 冲突必须在未来实施时解决，
> 登记为 backlog `IR-9`。

---

## 9. Evaluation Tier Contract（D9）

### 9.1 正式词汇表

```text
EXPLORATORY
MAJOR_CANDIDATE
FINAL_CANDIDATE
```

### 9.2 禁止冒充

**禁止**把以下作为 protocol evaluation tier：

```text
CORE
ROBUSTNESS
STATISTICAL
FULL
```

这四者是**内部实现概念**，其正式名称是 `INTERNAL_METRIC_TIER`（当前值 `CORE`），
与 protocol tier **不是同一套词汇**。代码侧已由 `ProtocolTierError` fail-closed 强制
（`scripts/quantlab/evaluation/contracts.py:153`）。

### 9.3 声明时点

Tier 必须由 `wf_config` / experiment configuration **在研究开始前声明**。

### 9.4 不可变更性

```text
tier = immutable for that experiment
```

**禁止**：实验结束后为了降低验收要求而修改 tier。

具体地：

```text
MAJOR_CANDIDATE → EXPLORATORY
```

这种为了减少 required evidence 而进行的事后下调**被禁止**。

### 9.5 未来义务

各 Tier 的 **required evaluation set** 必须明确登记（见 §10）。

---

## 10. Tier × Requirement Matrix（D9 / D13）

### 10.1 三个 Tier 的 required evaluation set

依据 `knowledge/strategy-evaluation.md` §4.1–§4.3：

| Requirement | EXPLORATORY | MAJOR_CANDIDATE | FINAL_CANDIDATE |
|---|---|---|---|
| Basic Performance Metrics | **Required** | Required | Required |
| IS / Validation 分离 | **Required** | Required | Required |
| Trade Count | **Required** | Required | Required |
| Cost Model | **Required** | Required | Required |
| Basic Failure Analysis | **Required** | Required | Required |
| Walk-Forward Analysis（P4） | Optional | **Required** | Required |
| Walk-Forward Efficiency（P4） | Optional | **Required** | Required |
| Trial Count Governance | Optional | **Required** | Required |
| Monte Carlo（P5） | Optional | **Required** | Required |
| Parameter Stability（P7） | Optional | **Required** | Required |
| Multiple Testing（P6） | Optional | **Required** | Required |
| DSR（P6 层） | Optional | **Required** | Required |
| Transaction Cost Sensitivity（§28） | Optional | **Required** | Required |
| Failure Mode Analysis（§32） | Optional | **Required** | Required |
| Reproducibility Check（§33/§34） | Optional | **Required** | Required |
| **TRUE OOS Evaluation（P3）** | Optional | Optional（`NOT_APPLICABLE`） | **Required** |
| Regime Analysis（P8） | Optional | Optional | **Required** |
| Stress Testing（P9） | Optional | Optional | **Required** |
| Concentration Analysis（P10） | Optional | Optional | **Required** |
| Risk of Ruin（P10） | Optional | Optional | **Required**（`where applicable`） |
| Equity Curve Analysis（§30） | Optional | Optional | **Required** |
| Complete Evidence Assessment（§36） | Optional | Optional | **Required** |

> `EXPLORATORY` 的 Optional 项**可以省略**，但省略必须显式记录理由，不得静默跳过。

---

## 11. Versioning Contract（D11 / D12）

### 11.1 三个独立版本轴

正式拆分为：

```text
strategy_config_version
data_config_version
evaluation_config_version
```

另可存在：

```text
protocol_version
```

**禁止**用单一 `CONFIG-YYYYMMDD-V01` 冒充三个不同配置实体。

### 11.2 每个版本的必需属性

```text
version_id
content_hash
effective_at
```

### 11.3 现状违规（登记为 backlog）

| 事实 | 值 |
|---|---|
| `configs/search_space.yaml` 的 `config_version` | `"CONFIG-20260922-V01"` |
| `configs/split_config.yaml` 的 `config_version` | `"CONFIG-20260922-V01"` |
| `configs/wf_config.yaml` 的 `config_version` | `"CONFIG-20260922-V01"` |

三份文件**版本号相同但内容不同** ⇒ 违反 §11.1。
登记为 backlog `IR-1`。**本轮不修改任何 config。**

### 11.4 code_version 覆盖义务（D12）

**正式规定**：

> `code_version` 必须覆盖**所有会改变实验行为的生产代码**。

尤其包括：

```text
walk_forward.py
```

并且至少覆盖实际生产依赖：

```text
metrics.py
wfa.py
walk_forward.py
engine.py
projection.py
contracts.py
status.py
```

具体范围以 **dependency closure** 为准。

**要求**：

```text
WFO 逻辑发生变化时，code_version 必须发生变化
```

### 11.5 现状违规（登记为 backlog）

| 事实 | 依据 |
|---|---|
| `CODE_VERSION_SCOPE_INCLUDE = ("scripts/quantlab/**/*.py",)` | `scripts/quantlab/versioning.py:56-58` |
| `scripts/walk_forward.py` **不在**该范围内 | 同上（它是 WFO 生产主程序，83KB） |

⇒ 当前 `walk_forward.py` 变更**不改变** `code_version`，违反 §11.4。

**状态**：

```text
VERSIONING CONTRACT = RATIFIED
IMPLEMENTATION = REQUIRED_LATER
```

登记为 backlog `IR-2`。**本轮不修改 `versioning.py`。**

### 11.6 未来实施顺序（强制）

修复 `code_version` scope 时必须按序：

```text
1. 更新 versioning scope
2. 更新 regression baseline
3. 重新计算 code_version
4. 更新合法变更链
5. 重新跑完整回归
```

**禁止**通过修改旧 baseline 来掩盖变化。

---

## 12. Strategy / Experiment Lineage Contract（D15）

### 12.1 三个身份对象

| 对象 | 回答的问题 | 必需字段 |
|---|---|---|
| **Strategy** | 研究的策略逻辑是什么？ | `strategy_id` / `strategy_name` / `strategy_version` |
| **Experiment** | 对这个策略进行了什么研究？ | 见 §12.3 |
| **Trial** | 这个 experiment 实际测试了什么？ | `trial_id` / `experiment_id` / `parameter_hash` / `trial_kind` / `trial_status` / `counts_toward_dsr_n` |

### 12.2 Strategy Identity

```text
strategy_id      = 稳定 lineage 标识（不是版本号）
strategy_name    = 人类可读，描述策略逻辑
strategy_version = 策略逻辑版本
```

示例：

```text
strategy_id      = STR-EMA-001
strategy_name    = Dual EMA Trend Following
strategy_version = 1.2.0
```

### 12.3 Experiment Node（推荐结构）

```yaml
Experiment:
  experiment_id
  parent_experiment_id
  strategy_id
  code_version
  strategy_version
  parameter_version
  search_space_version
  dataset_version
  protocol_version
  evaluation_tier
  test_result
  status
  modification_reason
  timestamp
```

### 12.4 Lineage 图结构

```text
                EXP-A
                  │
          ┌───────┴───────┐
          ↓               ↓
       EXP-A2           EXP-A3
          │
       ┌──┴──┐
       ↓     ↓
    EXP-A4  EXP-A5
```

Lineage **只通过 `parent_experiment_id` 形成**。

### 12.5 身份不可互换（强制）

```text
strategy_id  ≠ trial_id
strategy_id  ≠ experiment_id
```

因此：

```text
one strategy
    ↓
many experiments
    ↓
many trials
```

### 12.6 轻量化原则（**强制约束**）

**不得**建立：

```text
graph database
Strategy Tree service
lineage database
复杂 ORM
复杂 genealogy engine
人工 Strategy_A_v17 / v18 / v19 命名体系
```

**只需**：

```text
strategy_id
strategy_name
strategy_version

experiment_id
parent_experiment_id
modification_reason

trial_id
```

加上已有的：

```text
parameter_hash
code_version
dataset_version
search_space_version
evaluation_tier
```

即可形成完整 lineage。

> **Lineage 是图结构，不是人工命名负担。**

### 12.7 Strategy Version ≠ Parameter Trial（关键约束）

例如：

```text
EMA fast=10 slow=30
EMA fast=12 slow=30
EMA fast=14 slow=30
```

**不应该**产生：

```text
Strategy v1
Strategy v2
Strategy v3
```

如果策略逻辑没有变化，`strategy_version` **不应**因为参数搜索而递增。

正确模型：

```text
same Strategy
    ↓
same Experiment / experiment lineage
    ↓
multiple Trials
    ↓
different parameter_hash
```

**只有策略逻辑发生实质变化时，才产生新的 `strategy_version`。**

### 12.8 Strategy Naming Rules（强制）

Strategy name **必须**：

```text
人类可读
描述策略逻辑
稳定
不包含结果
不包含 Sharpe
不包含收益率
不包含「最好/最优」等评价
```

**禁止命名**：

```text
Best_BTC_Strategy
Highest_Sharpe
Final_Winner
Optimal_Strategy
Profitable_Breakout
```

**推荐命名**：

```text
Dual EMA Trend Following
Volatility Adjusted Momentum
RSI Mean Reversion
Breakout with Volatility Filter
```

> **结果必须进入 evaluation，而不是 strategy name。**

### 12.9 Modification Reason

每一个 child experiment **必须尽可能**记录 `modification_reason`。

**受控词表**：

```text
PARAMETER_CHANGE
BUG_FIX
RISK_CONTROL
FEATURE_ADDITION
MODEL_CHANGE
DATA_CHANGE
COST_MODEL_CHANGE
VALIDATION_RESPONSE
STRESS_TEST
OTHER
```

如需自由文本，必须拆分：

```text
modification_reason_code     ← 用于机器统计
modification_reason_detail   ← 用于人类解释
```

**禁止**把不可审计的纯自由文本作为唯一 reason，例如：

```text
"看起来更好"
"Sharpe 太低"
```

**历史没有记录就保持 `UNKNOWN`，不得推测。**

---

## 13. 四层分离（D15 / D2 / D3）

```text
Strategy Lineage
        ↓
Experiment Lineage
        ↓
Trial Ledger
        ↓
DSR N
```

**这四层不得合并。**

逻辑结构：

```text
Strategy
   │
   └── Experiment
          │
          ├── Trial
          ├── Trial
          ├── Trial
          └── Trial
```

### 13.1 DSR 与 Lineage 的分工

| 问题 | 由谁回答 |
|---|---|
| 「这些 Trial 是如何产生的？」 | **Lineage** |
| 「我们进行了多少次可计入多重检验的机会选择？」 | **DSR** |

必须明确：

```text
DSR 统计的不是 strategy_id count
DSR 统计的不是 experiment_id count
DSR 统计的是 eligible trial count
```

即：

```text
DSR_N = COUNT(unique trial_id WHERE counts_toward_dsr_n == true)
```

因此：

```text
Experiment Count ≠ DSR N
Strategy Count   ≠ DSR N
```

**不得**根据 strategy 数量或 experiment 数量推断 `N`。

---

## 14. TRUE_OOS Governance（D5 / D7 / §25）

### 14.1 进入 TRUE_OOS 的九项前置

```text
IS_Train completed
+
IS_Validate completed
+
strategy frozen
+
parameters frozen
+
evaluation tier declared
+
dataset locked
+
code version recorded
+
experiment lineage recorded
```

全部满足后：

```text
TRUE_OOS = one-shot evaluation
```

### 14.2 污染规则

任何 `TRUE_OOS` 后修改策略：

```text
创建新的 Experiment Node
```

**不能**继续使用原 `TRUE_OOS` 作为新策略的验证结果。

### 14.3 相位模型

```text
RESEARCH            → 只能读 IS_Train / IS_Validate
FROZEN_EVALUATION   → 可读 locked OOS（一次）
```

Locked OOS 消费后**禁止**：

```text
NO TUNING
NO PARAMETER CHANGE
NO SEARCH SPACE CHANGE
NO STRATEGY CHANGE
NO BACKWARD SELECTION
```

---

## 15. Evidence Qualification（P4 C3 的延续）

### 15.1 双谓词模型（**不得合并**）

```text
window_boundary_valid          ← 维度 A
locked_oos_intersection        ← 维度 B
```

派生：

```text
oos_evidence_eligible
```

**禁止**：

```text
A → B
B → A
```

覆盖。

### 15.2 四象限必须全部可表达

| A `window_boundary_valid` | B `locked_oos_intersection` | `oos_evidence_eligible` |
|---|---|---|
| `true` | `false` | `true` |
| `false` | `false` | **`true`** |
| `true` | `true` | `false` |
| `false` | `true` | `false` |

**禁止** `if not in_is_train: eligible=False`；
**禁止** `if not intersects_locked: boundary_valid=True`。

### 15.3 口径说明

P4 的 `IN_SAMPLE_HOLDOUT` **不得**因为字段名 `oos_*` 而被误读成 `TRUE_OOS`。

---

## 16. Protocol Version（§23）

### 16.1 记录义务

所有未来 Experiment **必须**记录：

```text
protocol_version
```

### 16.2 递增规则

```text
breaking change            → major version
additive compatible change → minor version
wording / documentation    → patch version
```

### 16.3 历史不改写

历史 Experiment **不 retroactively rewrite**。

---

## 17. Historical Compatibility & Migration Rules（§21 / §29）

### 17.1 Historical truth is immutable

**不得**：

```text
给历史实验补造 trial_id
给历史实验补造 strategy_id
给历史实验补造 parent_experiment_id
给历史实验补造 modification_reason
把 UNKNOWN 改成推测值
根据文件名猜测历史 lineage
根据参数相似性猜测 parent
根据实验结果倒推历史决策
根据日期推测
```

历史数据缺失：`UNKNOWN` 就是**合法且最终**状态。

### 17.2 历史 Lineage 的现状

```text
strategy_id           = UNKNOWN
parent_experiment_id  = UNKNOWN
modification_reason   = UNKNOWN
```

**除非有直接证据**，否则永久保持 `UNKNOWN`。

### 17.3 Migration Rules

```text
historical data                = immutable
historical reports             = immutable
historical experiment semantics = immutable
```

新 Protocol 通过 **migration map**（§1.4）解释旧语义。

**不得** `rewrite history`。

### 17.4 文档迁移规则（D10）

Canonical Protocol **最终只能保留一份**。

但本轮**不得**直接删除历史文件中的旧内容导致既有 line reference 失效。

因此采用：

```text
canonical section
+
migration note
+
legacy reference map
```

未来 migration 时：

```text
不机械修改历史报告
不破坏历史引用
新文档使用 canonical section ID，而不是依赖脆弱的行号
```

**如果需要物理删除 duplicate copy**：

> 必须作为**独立 migration implementation 任务**，不属于本轮 Protocol Ratification。

### 17.5 现状登记

| 项 | 事实 |
|---|---|
| `knowledge/quant-protocol.md` | **双拷贝**：`# 0. Role` @ `:9` 与 `:1211`；第一拷贝：`9–1210`；第二拷贝：`1211–3807` |
| 逐节比对结论 | 37 对重复一级标题中 **36 对逐字相同**；唯一差异 = `lines[1203]` 的 frontmatter 粘连符 `'并视为潜在研究诚信问题。---'` ⇒ **纯拼接产物，无语义差** |
| 本轮动作 | **不删除、不修改** |
| 登记 | backlog `MIGRATION_REQUIRED`（见 §19.2） |

---

## 18. Status Taxonomy（§27 / §28）

### 18.1 核心区分

```text
SPECIFIED
    ≠
IMPLEMENTED
    ≠
WIRED
    ≠
EXECUTED
```

### 18.2 状态枚举

所有 Phase / Capability 至少区分：

```text
NOT_SPECIFIED
SPECIFIED
RATIFIED
IMPLEMENTED
WIRED
READY
EXECUTED
```

**禁止**用一个 `PASS` 覆盖全部语义。

### 18.3 允许的状态共存

例如：

```text
DSR_N contract        = RATIFIED
DSR production wiring = NOT_STARTED
```

这种状态**必须允许共存**，不得被压缩为单一状态。

### 18.4 本文件的声明状态

本文件全部条款的状态是：

```text
SPECIFIED + RATIFIED
```

其 `IMPLEMENTED` / `WIRED` / `EXECUTED` 状态见 §19。

---

## 19. Implementation Backlog（本轮全部为 `REQUIRED_LATER`）

> **本节全部内容本轮不实施。** 它们是未来实施的前置条件。

### 19.1 生产代码类（`IMPLEMENTATION_REQUIRED`）

| ID | 事项 | 需修改 | 来源 |
|---|---|---|---|
| **IR-1** | 三份 `configs/*.yaml` 共用同一 `config_version` | 拆分为 `strategy/data/evaluation_config_version` | D11 / §11.3 |
| **IR-2** | `walk_forward.py` 不在 `code_version` 范围 | 扩展 `CODE_VERSION_SCOPE_INCLUDE` 至 dependency closure | D12 / §11.5 |
| **IR-3** | `trials.py` 的 `configured_trials` 读不存在的列 `expected_configured` | 修分支或补列 | reconciliation CF-3 |
| **IR-4** | OOS 门残余旁路的守卫测试被引用但不存在 | 补 `tests/integration/test_no_bypass_paths.py` | reconciliation B-7 |
| **IR-5** | `access._range_of()` 对 plain dict fail-open | 收紧类型校验 | reconciliation IR-5 |
| **IR-6** | Trial Ledger 缺 `counts_toward_dsr_n` / `search_space_hash` / `parameter_grid_hash` / `evaluation_type` 等列 | 扩展 `LEDGER_COLUMNS`（additive + versioned） | D14 / §20 |
| **IR-7** | ~~无代码强制 `PARAMETER_FROZEN`~~ **已修复（2026-09-24）** | ~~接线 `FREEZE_DECLARATION_REQUIRED` 到 OOS 门~~ **已实施**：新增 `evaluation/param_freeze.py`（`PFZ-0.1.0`）—— `FreezeDeclaration.parameters_frozen` **不再**是判据；改为系统写入的 append-only 冻结记录（`written_by = SYSTEM`），**绑定参数指纹**（`parameters_hash = sha256(canonical_json(params))`）。同一 Experiment 冻结后**不得**换参数（`PARAMETERS_ALREADY_FROZEN`）；撤销为追加事实且**不重开**冻结窗口；TRUE_OOS 入口对该项**不接**布尔形参。**同时定义** `IS_VALIDATE_PASSED` = 纯流程完整性（无性能阈值）。 | §5.5 / §5.4（2026-09-24 发现并修复） |
| **IR-8** | 版本指纹未含 search space | 在产物中回显 `search_space_hash` | §8.3 |
| **IR-9** | `search_space.yaml`（16 组）vs 生效 grid（35 组）authority 冲突 | 裁决单一 authority 并加测试 | D8 / §8.4 |
| **IR-10** | ~~`IS_Validate` 未锁定~~ **已修复（2026-09-24）** | ~~锁定 `read_allowed_research_phase`~~ **已实施**：`IS_Validate completed` 改为**系统写入记录**（`evaluation/is_validate.py`：`run_is_validate` 执行 + append-only 完成记录；`require_is_validate_completed` 三步校验）。状态**不可逆**（撤销为追加事实且不重开窗口）；TRUE_OOS 入口**删除**了 `is_validate_completed: bool` 形参。**措辞修订**：段本身**不加**磁盘锁 —— §14.3 规定 RESEARCH 相可读 `IS_Validate`；缺口实质是「无可信状态来源」而非「段可读」。 | D5 / §5.5（2026-09-24 发现并修复） |
| **IR-11** | Ledger 缺 `experiment_id` → 历史 `_is_trials.csv` 不可归属 | 未来运行写入 `experiment_id` | §3.4 |
| **IR-12** | ~~**退化区间（宽度 ≤ 0）穿过 OOS 门被静默放行**（fail-open）~~ **已修复（2026-09-24）** | ~~在 `_range_of()` 内做 `start < end` 校验；`slice_range()` 补调用 `.validate()`~~ **已实施**：`access._range_of()` 抛 `ValueError` → `guard_range` 以 `ILLEGAL_REQUEST_RANGE` 拒绝；`utils.slice_range()` 补 `rng.validate()`。**同轮一并修复**「`ungoverned_scope` 全局 fail-open」：豁免现携带其声明区间，仅对相交请求放行（`ranges=None` ⇒ 实质无效）。 | D5 / §14.3（2026-09-24 发现并修复） |

### 19.2 文档迁移类（`MIGRATION_REQUIRED`）

| ID | 事项 | 说明 |
|---|---|---|
| **MR-1** | `quant-protocol.md` 双拷贝物理收敛 | 见 §17.4；必须作为**独立** migration 任务 |
| **MR-2** | 历史报告中 α 编号的 migration note 注入 | 见 §1.4；**不得**机械替换 |
| **MR-3** | `phase2-entry-gate.md` 标注为 `HISTORICAL_SUPERSEDED` | 只加注，不删内容 |

---

## 20. Trial Ledger Schema Contract（D14）

### 20.1 形态

```text
Append-only TSV Trial Ledger
```

**不创建 JSON Trial Ledger。**

### 20.2 至少支持字段

```text
trial_id
experiment_id
parent_experiment_id
strategy_id
trial_kind
parameter_hash
code_version
protocol_version
search_space_version
dataset_version
evaluation_type
counts_toward_dsr_n
selection_opportunity
status
timestamp
modification_reason
```

> **v1.0.7 说明**：`parameter_hash` 自 v1.0.7 起**放宽**为「`param_hash` **或**
> 通用 `params_json`（+ 一致性锚 `params_json_hash`）」。理由见下「参数不得适配列」。

**v1.0.7 追加（横截面参数，additive）**：

```text
params_json
params_json_hash
ranking_window
n_quantiles
rebalance_frequency
universe_ref
universe_hash
universe_size
weighting
```

> **「参数不得适配列」原则**：`fast_window` / `slow_window` 是**双窗口类策略的
> 语义专属列**。非双窗口策略**不得**把参数硬塞进这两列（P11-D2 的实际后果）；
> 必须写入 `params_json`，并让 `params_json_hash` 与 `param_hash` 一致
> （实现为 fail-closed 校验）。

### 20.3 现状差异（登记）

> **v1.0.7 状态**：`IR-6` 与横截面 schema 补丁均已落地 ⇒
> `LEDGER_SCHEMA_VERSION = "TRIAL-LEDGER-1.2.0"`，`LEDGER_COLUMNS` 为 **47 列**。
> 以下历史段落保留，仅作变更留痕（不移除）。

本轮（v1.0.0 时点）`scripts/quantlab/trials.py` 的 `LEDGER_COLUMNS` 为 **30 列**
（`LEDGER_SCHEMA_VERSION = "TRIAL-LEDGER-1.0.0"`），**已含**：

```text
trial_id, experiment_id, trial_kind, parameter_hash, code_version,
status, logged_at_utc, configuration_version, data_version
```

**缺失**（→ backlog `IR-6`）：

```text
counts_toward_dsr_n        ← DSR 可审计性的关键
selection_opportunity
parent_experiment_id
strategy_id
protocol_version
search_space_version
evaluation_type
modification_reason
```

### 20.4 字段冲突处理

如果现有字段名称冲突：

> **优先保证 canonical semantics。**

### 20.5 独立计算义务

Ledger **必须**支持独立计算：

```text
execution_count
trial_count
dsr_n
```

### 20.6 演进规则

未来 schema 必须：

```text
additive
versioned
backward compatible
```

**本轮不要求创建生产 ledger。** 不得因为 D14 就运行历史实验。不得补造历史 ledger。

---

## 21. Agent Autonomous Research Contract（§31）

未来 Agent 可以：

```text
generate strategy
modify strategy
run trial
create child experiment
```

但**每一次策略逻辑修改必须**：

```text
create new experiment
record parent_experiment_id
record modification_reason
record strategy_version
```

而**参数搜索**则：

```text
same strategy lineage
different parameter_hash
new trial
```

**不得**把参数搜索伪装成 strategy evolution。

---

## 21bis. 【重要 · 资产损失登记】P13-D1：`manifest.json` 原始字节永久丢失

> ⚠️ **这不是一次常规变更。这是一次真实的历史资产损失。**
> 本节**独立于** §16 的版本升级说明与 §17 的迁移规则，单独成节，因为它记录的
> 不是「协议条款怎么改」，而是「**一个受冻结保护的文件，其 Phase-1 原始字节已不可恢复**」。

### 21bis.1 事实

| 项 | 内容 |
|---|---|
| **受损文件** | `data/manifests/manifest.json` |
| **发生轮次** | Phase 2 P13（横截面基础设施轮，2026-09-25） |
| **直接原因** | `scripts/build_manifest.py` 在首次以 `--universe` 运行时，**按 `config.yaml#symbols` 迭代并原地覆盖**了该文件（本意是写多标的清单，却写到了单标的时代的同一路径）。 |
| **损失性质** | Phase-1 端点 `manifest.json` 的**原始字节永久丢失**。全仓搜索确认**无字节级一致副本**能够回填（`reports/acceptance_round2/PART3_manifest.json` 是**同内容但重新序列化**的副本，非字节一致）。 |
| **可恢复性** | **不可恢复。** 本协议**不处理也不鼓励**任何「找回原始字节」的尝试；该事件已不可逆。 |
| **后续处置** | ① `build_manifest.py` 改为把多标的清单写**独立路径** `manifest_universe.json`，不再覆盖 `manifest.json`；② `manifest.json` 已恢复为归档副本的字节。 |

### 21bis.2 冻结校验的降级（**正式、永久**）

对 `data/manifests/manifest.json`，冻结校验**自此由「字节级」降级为「语义级」**：

```text
旧判据（改为不再适用）：sha256(manifest.json) == Phase-1 基线端点
新判据（自 P13 起生效）：manifest.json 的 data_version == 归档值 c20c4abc…
```

**降级理由（必须连同本登记一起引用）**：字节级端点**已不存在**，继续要求字节一致
只会得到一个永远无法满足的断言 —— 那会把「诚实记录损失」伪装成「文件没坏」。
降级后的语义断言仍然**有效**：`data_version` 是 8 个 BTC/ETH parquet 的**内容指纹**，
它必须等于归档值，任何数据内容漂移仍会被抓住。

> **降级 ≠ 放行。** 该文件**不是**「免疫冻结」：它只是从「不可满足的字节断言」
> 换成「可满足的语义断言」。语义断言失效（`data_version` 改变）即视为数据污染。

### 21bis.3 由此事件确立的通用防护义务

本事件**不得**只被记录为一次事故。它确立一条**通用前置义务**（详见 §21ter）：

```text
任何写入类脚本，在实际写盘之前，必须检查目标路径是否命中
「已登记冻结/受保护文件清单」；命中即拒绝执行并报明确错误。
不允许静默覆盖，不允许「先写完、再让哈希守卫在测试阶段事后发现」。
```

**「事后发现」在本项目被明确定义为不足够** —— 它意味着损坏已经发生、字节已经改变。
防护必须发生在**写入之前**（fail-closed，preflight）。

---

## 21ter. 写入前防护契约（Frozen-Path Preflight）

> 由 §21bis 的资产损失事件（P13-D1）确立。**这是强制义务，不是建议。**

### 21ter.1 义务

```text
任何脚本（scripts/**）在写入任何文件之前，必须先对目标路径执行
「冻结路径前置检查」。命中已登记冻结/受保护路径 ⇒ 拒绝写入并报明确错误。
```

### 21ter.2 「已登记冻结/受保护路径」的范围

至少包含：

```text
1. 所有 phase 清单（reports/*-changed-files.json、phase15_changed_files.json、
   phase1_baseline.json、phase2-p4-baseline.json）中出现过的、作为
   sha256_before / sha256_after 登记过的**路径**；
2. locked TRUE_OOS 相关的任何路径（data/processed/OOS/**、
   segment_manifest 中 lock 非空者、以及协议 §14 列出的 OOS 段产物）；
3. 运行时可注入的额外冻结路径（供测试与未来扩展）。
```

### 21ter.3 允许的例外（必须**显式声明**，不得静默）

两类例外是**两个不同的谓词**，**不得合并**（P14 实现层曾误合并，见 21ter.3.1）：

```text
(a) AUTHORIZED_CURRENT_ROUND —— 「**本轮**授权改动该路径」。
    判据：该路径出现在**当前轮**清单的 changed/added 中。
    授权是**一次性**的（改完即失效）—— **历史轮次的 changed 不授权本轮写入**。
    若某路径能被历史登记永久放行，则它一旦被改过一次就**永远**失去冻结保护 ——
    这正是 P13-D1 的教训。

(b) REGENERABLE —— 「该路径是**可再生状态**」。
    判据：该路径在**任一**期清单的 regenerated_evidence 中被登记（**长期属性**，
    登记一次长期有效）。仍须走语义断言（如 §21bis.2 的 data_version），
    不得静默覆盖。
```

**例外必须来自「系统可读的登记」，不得来自调用方的自报布尔值**
（与 §5.4 / IR-10 / IR-7 同一判据：**可声明的状态不是状态**）。

#### 21ter.3.1 两个谓词不得合并（P14 实现层缺陷登记）

若把 (a) 与 (b) 都实现为「只认当前轮清单」，会得到一个**荒谬结果**：一个在
P13 被登记为「可重新生成」的产物（如 `data/processed/*/segment_manifest.json`），
在 P14 之后**永远无法再被重新生成** —— 因为它不在当前轮的 changed/added 里。
这不是「更严格」，而是**误读**：(b) 问的是文件的**长期属性**（它是否可再生），
(a) 问的是**本轮是否授权**（一次性）。二者语义不同，寄存器也不同：
(a) 读 `changed`/`added`（当前轮），(b) 读 `regenerated_evidence`（跨全部轮）。

> 该缺陷由 P14 实测发现并修正（`frozen_preflight.py`：`_authorized_by_current_round`
> 只看当前轮 `changed`/`added`；`_registered_as_regenerable` 跨轮扫
> `regenerated_evidence`）。测试 `test_p14_regenerable_is_a_distinct_predicate_from_current_round_authorization`
> 用**模拟仓库**钉住二者分离。

### 21ter.4 失败语义

```text
命中冻结路径且无显式授权 ⇒ FrozenPathWriteError（fail-closed，写盘之前抛出）
```

该检查**必须在 `open(...)` / `to_parquet` / `json.dump` 之前**发生，
使得「拒绝」不留半条记录、不改动任何字节。

---

## 21quater. 【执行动作登记】P15：横截面策略 IS_Train 迭代

> 本节**不引入新裁定**。它登记一个**已经发生的执行动作**，并固定其与既有
> §2.4 / §3.1 / D2 / D3 的**登记口径**。所有权判据仍以既有条款为准。

### 21quater.1 事实

自 2026-09-26 起，项目在 `configs/universe.yaml`（`UV-1.0.0`，40 标的）上
实现并迭代了一个**市场中性横截面多空策略**：

```text
strategy_id       : cross_sectional
strategy_version  : cross_sectional-0.1.0
机制              : 每个调仓时点按横截面 score 排序，做多最强一端、做空最弱一端，
                    多空各占一半总敞口 ⇒ 净敞口恒为 0（市场中性）
可迭代维度        : signal_family / ranking_window / n_quantiles /
                    rebalance_frequency / weighting
```

「机制假设」（用户授权原文）为：*40 个标的的一篮子里，用某种排序方式区分相对
强弱，做多强的、做空弱的，构成市场中性组合*。

### 21quater.2 trial 登记口径（**本节的强制点**）

在 IS_Train 阶段，**每一次参数候选评估**（= 一个完整的五维参数组合）都构成
一次**独立的选择机会**，必须按 §2.4 登记为 **`T-01`**（单次 IS 网格回测）：

```text
每一次参数候选评估  ⇒  一条 T-01 trial
counts_toward_dsr_n ⇒  由 §2.4 矩阵派生（T-01 = true），不得由调用方自报
```

**硬性禁止**：实现者**不得**以「这一版没被选中」/「这一版结果不好」/
「这一版只是探路」为由**跳过登记**。`record_trial` **不提供**
`counts_toward_dsr_n` 形参（传入即 `TypeError`）—— 「这次算不算数」在实现层
**没有**表决入口。这直接对应 §2.5（不得由实现者自行推断归类）与 §3.4
（不得补造 / 不得省略历史 N）。

> 依据用户任务书原文：「agent 在 IS_Train 阶段每尝试一版参数或一种排序方式，
> 不管最后有没有被选中，都必须调用 `record_trial` 写入台账，
> `counts_toward_dsr_n` 由协议矩阵派生，不允许 agent 自己判断『这次不算数』而
> 跳过登记。」

### 21quater.3 台账增长是 append，不是重写

P15 对 `experiments/trial_ledger.tsv` 的改动**只能是追加**（§20.1 append-only）：

```text
既有历史行（P10 的 MA 交叉、P11 的均值回归）⇒ 逐字节不变
新增行（P15 的横截面参数候选评估）           ⇒ 追加到文件尾部
```

因此 `dsr_n`（§3.1 定义）由横截面轮**真实上调**（不再是基础设施轮的「不变」）。
这是「历史不可被销毁」（§1）在账本上的可检验形式。

### 21quater.4 冻结与真实性

横截面策略的终局仍走既定链条（§15 / D5）：

```text
IS_Train 迭代 → Research → IS_Validate → Freeze(PARAMETER_FROZEN) → TRUE_OOS(one-shot)
```

**明确不做**（延续用户授权）：

```text
- 不因 IS_Train 某版结果好看而跳过 IS_Validate 直接进 TRUE_OOS
- 不引入 funding 成本（沿用既有 fees + slippage）
- 不新增任何性能门槛 / 阈值（IS_VALIDATE_PASSED 仍为纯流程完整性，§14）
```

---

## 21quinquies. 【元数据机制】证据解读状态 ``evidence_status``

> 本节**不引入新裁定**、**不改任何判定逻辑**。它定义一种**元数据**：
> 「一条**已经发生的**记录应当如何被解读」。它**不**回答「这条记录是否合法 /
> 是否发生过」—— 那是评估机制本身的事，本节**不触碰**。

### 21quinquies.1 受控取值域

``evidence_status`` 是**受控词表**（fail-closed：未知值拒绝写入）：

```text
TRUSTED              —— 默认。无附加保留，结果可作为证据引用。
                        记录未标注时的**读回值**为 `None`/空串，语义等价于 TRUSTED。
UNTRUSTED_REFERENCE  —— 见 §21quinquies.2。
```

### 21quinquies.2 ``UNTRUSTED_REFERENCE`` 的正式语义

```text
UNTRUSTED_REFERENCE 表示：

  (A) 该次评估在**系统层面合法执行** ——
      前置检查通过、one-shot 已被消费、台账记录**真实且不可篡改**；
      这条记录是「真实发生过的一次性评估」这一**事实**不因本标注而改变。

  (B) 但其**结果不应被当作策略真实表现的证据使用**。

  (C) 保留的**原因独立于评估机制本身** ——
      即：不是评估环节、前置门、指标引擎或 one-shot 强制出了问题；
      而是**上游输入**（如数据构造、universe 构建）存在缺陷，
      使「评估过程正确」无法推出「结果可信」。

  (D) 本标注**不撤销、不重跑、不改动**该记录的任何已有字段；
      它是**追加的解读说明**，不是对历史的修改。
```

**关键区分（本节的强制点）**：

| 命题 | 由谁回答 | 本标注是否影响 |
|---|---|---|
| 该评估是否合法执行 | 评估机制（§14 / one-shot 台账） | **否** |
| 该评估是否发生过 | 台账（append-only，不可篡改） | **否** |
| 该评估的 N 计数 | §3.1 / §2.4 矩阵 | **否** |
| **该评估结果应当如何被解读** | **本节（`evidence_status`）** | **是（这就是它的唯一作用）** |

因此 ``UNTRUSTED_REFERENCE`` **不是** `INVALID` / `FAILED` / `ABORTED`：

```text
INVALID / FAILED / ABORTED  —— 评估**本身**出了问题（属 ``status``，§2.2）
UNTRUSTED_REFERENCE         —— 评估本身**没问题**，但输入前提有缺陷 ⇒ 结果不可引用
```

### 21quinquies.3 与既有不变式的关系（**必须同时满足**）

写入 ``UNTRUSTED_REFERENCE`` **不得**破坏以下任何一条：

```text
1. append-only：只新增标注，不删行、不改既有字段值（§20.1 / §21quater.3）。
2. dsr_n 不变：该字段**不参与**任何判定；`dsr_n` 仍 =
   COUNT(unique trial_id WHERE counts_toward_dsr_n === true)（§3.1）。
3. 历史不可销毁：被标注的记录仍然存在、仍可读、其 result_hash 不变（§1）。
4. 不触发重新评估：标注≠重跑；已消费的 TRUE_OOS **不得**因此重开（§7.1）。
```

### 21quinquies.4 存储形态（additive）

```text
- OOS 台账（experiments/oos_evaluation_ledger.json）：
  在对应评估记录内新增可选子对象 ``evidence_status``：
    { "status": "...", "reason": "...", "references": [...],
      "annotated_at": "...", "annotation_nature": "metadatum_only: ..." }
  既有未标注记录读回为缺失 ⇒ 语义 TRUSTED。**结构 additive**。

- Trial 台账（experiments/trial_ledger.tsv）：
  ``LEDGER_COLUMNS`` 尾部**追加**一列 ``evidence_status``（空 = 无附加保留）。
  既有行由 ``_migrate_header_if_needed`` 补空串迁移（§20.6）；列序为
  **有序前缀扩展** ⇒ 旧记录逐行可读。
  账本 schema 版本：``TRIAL-LEDGER-1.2.0`` → ``1.3.0``（additive）。

  **本列只为「未来可能用得上」而预留，本轮禁止向任何行写入判定。**
  trial 台账只记录 IS_Train / RESEARCH 的网格试验（P15 全部 272 行均为
  ``segment=IS_Train``、``trial_kind=T-01``），**不含任何 TRUE_OOS 行**。
  P15 的 look-ahead 标注对象 ``EXP-20260926-02-cs-final`` 是 **OOS 台账**的
  ``experiment_id``，在 trial 台账中**不存在对应行**。因此本轮 trial 台账的
  ``evidence_status`` 列在全部 272 行上**必须为空串**。
```

### 21quinquies.5 已知适用情形（登记，不预设未来）

本轮（P15）的适用情形为：**universe 构建存在时点不一致的 look-ahead**
（`configs/universe.yaml` 用晚于评估窗口终点的快照选币）。该缺陷**不在策略代码
或执行环节** —— 信号/建仓时点隔断与调仓价格对齐两项均通过决定性测试
（详见 `reports/phase2-p15-lookahead-audit.md`）。因此 P15 的 TRUE_OOS 记录
（`EXP-20260926-02-cs-final`）被标注为 ``UNTRUSTED_REFERENCE``：

```text
原因：universe 构建存在时点不一致的 look-ahead，
      非策略逻辑或执行环节缺陷，详见 look-ahead 审计报告
引用：reports/phase2-p15-lookahead-audit.md
```

**本标注不代表该评估被作废** —— 它仍是一次**真实发生、合法执行、不可重跑**的
一次性评估；只是其**数字不应被引用为策略表现证据**。

### 21quinquies.6 落盘换行必须是 LF（**实现不变式**，P15-D3）

```text
账本写盘**不得**依赖 `Path.write_text()`。

`Path.write_text()` 在 Windows 上以文本模式（newline=None）打开文件，会把
每个 `\n` 翻译成 `\r\n`。后果：即便逻辑上「只加了 1 列 / 1 个键」，
磁盘上**每一行**的行尾字节都被改写（P15 实测：CRLF 数 3 → 273），
并使表头末列名带上尾随 `\r`（严格消费者读到 `evidence_status\r`）。
这违反「最小扰动」原则，也让「只改一个单元格」的不变式在**字节层面**失效。

正确做法：所有账本写盘一律显式 `open(..., "w", encoding="utf-8", newline="\n")`，
保证 LF 原样落盘。适用：`governance.py`（OOS 台账）与 `trials.py`
（trial 台账，含 `annotate_evidence_status` 与 `_migrate_header_if_needed` 两处）。

回归守卫：`test_ledger_writes_do_not_translate_newlines_to_crlf`。
```

---

## 21sexies. 【工作节奏约定】小改动攒批提交（**约定，非实现**）

> 本节**不需要任何代码实现**，只是把「日常怎么开一轮」固定为团队约定。

**约定**：除非属于**必须立刻单独处理**的严重问题，日常的小修复、小裁定、
小文档补充**尽量攒到 2–3 个**，一起作为**一轮**提交。不要「发现一个就开一轮」。

**「必须立刻单独处理」的判定**（不受攒批约束，发现即刻开轮）：

```text
- look-ahead / 未来函数偏差（数据泄漏类）
- locked OOS 被读/被改/被重算
- 冻结路径被意外覆写（write-before 防护被绕过）
- 哈希守卫链条断裂且无法立即定位
- 任何会使「已批准裁定」失效的缺陷
```

**理由**：每一轮都要付出**固定成本** —— phase 清单、哈希守卫条目、
测试基线比对、报告、协议版本递增（§16.2）。把 2–3 个小改动并成一轮，
这些固定成本只付一次；逐个小开轮则每次都重复付。攒批**不降低**任何
单条改动的严格度：每条改动仍须逐条登记 `reason`、逐条通过守卫与回归。

**边界**：

```text
- 攒批只适用于「轮与轮之间」的划分，**绝不**放宽单条改动的登记义务；
- 攒批**不得**被用来把严重问题（上表五类）拖到下一轮 —— 那是本约定的红线；
- 攒批是**节奏约定**，不是「一次改多个不相干的东西」的许可证：
  一轮内的改动仍应共享同一 `purpose`，并在报告里逐条说明。
```

依据：用户授权（2026-09-27）「把『攒够几个小改动再一起提交』定为标准工作方式」。

---

## 21septies. 【策略开发硬性要求】参数位置与未来函数自检

> 本节适用于**任何策略实现**（Phase 2 及以后）。两条要求都是**硬性**的，
> 「代码审查觉得没问题」**不能**替代工具检测结果。

### 21septies.1 可优化参数只能出现在信号生成函数

```text
所有用 IntParameter / DecimalParameter / CategoricalParameter 声明的
**可优化参数**，只能被 populate_entry_trend / populate_exit_trend（信号生成）
引用；**禁止**出现在 populate_indicators（指标计算）里。
```

**原因（机制，不是风格）**：指标计算函数的结果**会被缓存**，不会在每个
hyperopt epoch 重算。若可优化参数出现在 `populate_indicators` 里：

```text
- hyperopt 跑几百个 epoch，指标却一直用**同一组初始值**计算；
- **不报错、表面正常**，但优化**完全没生效**；
- 结论（选出的"最优参数"）是**假的** —— 它只是初始值。
```

**交付义务**：策略写完（或参数优化完成后），必须**人工逐个核对每一个声明的
可优化参数**，确认它落在信号生成函数而非指标计算函数里，并在**交付报告里
逐个列出核对结果**（参数名 → 出现在哪个函数 → 结论）。

### 21septies.2 必须运行框架内置的未来函数检测工具（独立自检）

```text
策略写完、参数优化完成后，必须运行框架自带的偏差检测工具：
  - lookahead-analysis（未来函数/数据泄漏）
  - recursive-analysis（递归指标 / 逐 bar 重算一致性）
并把**原始输出完整贴出** —— 不能只口头总结「没问题」。
```

**失败处理**：若检测**报出偏差**，必须先**修复**、**重新检测确认通过**，
再继续后续参数优化或回测。**不允许**跳过，也**不允许**用「我觉得逻辑是对的」
代替工具检测结果。

**边界**：

```text
- 工具输出必须**原文**贴进报告（含版本号），不得只贴摘要或结论；
- 「未运行」不是「通过」：本轮若无法运行（环境/依赖缺失），必须**显式登记
  为未完成**，而不是默认「没问题」；
- 本要求与 §21ter（写入前防护）同属「**可声明的状态不是状态**」家族 ——
  「我审查过了」不是证据，**系统/工具写出的记录**才是。
```

依据：用户授权（2026-09-27）加入策略开发提示词的两条硬性要求。

---

## 21octies. 【记忆文件分工】`MEMORY.md` / `REGISTERS.md` / `<date>.md`

> 本节是**文案约定（wording）**，按 §16.2 走 **PATCH**。它不改变任何实验语义、
> 判定或数据；只固定「长期记忆放在哪个文件、以及如何维护」。

**分工（唯一权威表述）**：

```text
MEMORY.md     只放三类：① 长期不变的规则/约定/口径；② 指向其他文件的指针；
              ③ 当前权威入口。**不放**某轮发生了什么、某缺陷经过、某次运行数值。
REGISTERS.md  登记册：架构常量 / 环境口径 / D1–D15 / IR-*·MR-*·P*-D*·LA-*·UD-*
              / 缺陷详情 / 轮次进度与数值 / **从 MEMORY.md 下沉的规则**。
<date>.md     当天流水（append-only）：做了什么、命令、原始输出。
reports/      一轮交付的完整论述与审计报告。
```

**大小纪律（**字节**，不是字符）**：

```text
- MEMORY.md 有**注入上限**（默认 10000 字节）。
- 正常状态必须常年 ≤ 上限 × 目标比例（脚本默认 0.75），
  即**主动留出 ≥ 25% 余量**，避免「一有新增就立刻要裁剪」。
- 维护工具：`scripts/quantlab/trim_memory.py`
    --check  按字节报告（0=在目标内 / 3=超目标 / 4=超硬上限）
    --plan   列出将下沉的节与释放字节数
    --apply  执行：被移除节**原文追加**到 REGISTERS.md（**不删除**）+ 先备份
- 节优先级由 `<!-- trim-priority: N -->` 标注；脚本**只**自动移除优先级
  低于阈值的节，且**绝不**截断句子或删高优先级内容 —— 不足则**停下来要求人工决定**。
```

**两条铁律**：

```text
1. 重新组织存放位置 ≠ 删除信息。任何下沉都必须能在目标文件里**原文追溯**，
   并做一次「迁移前规则清单 vs 迁移后可追溯性」的逐条对比，证明零丢失。
2. 改 bug 不改规则：文案类调整只 bump PATCH，不新增裁定、不改判定。
```

依据：用户授权（2026-10-01）「修复 MEMORY.md 维护效率问题」。

---

## 22. 本轮明确不做的事

```text
P2  implementation
P3  implementation
P5  implementation
P6  implementation
P7  implementation
P8  implementation
P9  implementation
P10 implementation

DSR production wiring
Trial Ledger production execution
TRUE_OOS execution
production research
new parameter search
new Monte Carlo experiments
new stress experiments
new regime experiments
new OOS evaluation
```

**不得访问、读取、重新计算、重跑 locked OOS**：

```text
[2025-07-01, 2026-09-01)
```

---

## 23. 与既有文件的关系

| 文件 | 关系 |
|---|---|
| `knowledge/quant-protocol.md` | **不改**；其附录 H 的配置规范与本文件 §8/§11 互补 |
| `knowledge/strategy-evaluation.md` | **不改**；其 §4 tier / §24 trial count / §25 DSR 被本文件 §9/§10/§2/§3 引用并固定 |
| `knowledge/autonomous-discovery.md` | **不改**；其 §8 trial 定义被本文件 §2 细化为分层定义 |
| `knowledge/data-pool.md` | **不改** |
| `knowledge/prompt/*.md` | **不改** |
| `configs/*.yaml` | **不改** |
| `scripts/**` | **不改** |
| `reports/phase2-protocol-reconciliation.md` | **不改**（历史输入） |
| `reports/phase2-protocol-ratification.md` | **新增**（本轮报告） |

---

## 24. 变更控制

本文件的任何修改都必须：

```text
1. 递增 protocol_version（按 §16.2 规则）
2. 在 reports/ 留下对应报告
3. 不 retroactively rewrite 历史 Experiment
4. 不修改历史报告
```

**当前版本**：`1.0.0`（首次 ratified）。**最新版本**：`1.0.14`（`dsr_n` 口径澄清 §3.1a/§3.1b，2026-10-01）。
