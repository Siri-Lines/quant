# quant — 项目记忆（**规则 + 指针**）

<!-- trim-priority: 100 -->
## 职责定义

> **本文件只放**：① 长期规则/约定/口径；② 指向其他文件的**指针**；③ 当前**权威入口**。
> **不放**某轮发生了什么、某缺陷经过、某次运行数值。分派见下表。
>
> | 内容 | 去哪 |
> |---|---|
> | 规则 / 约定 / 口径 / 纪律 | **本文件** |
> | 架构常量、环境、D1–D15、`IR-*`/`MR-*`/`P*-D*`/`LA-*`/`UD-*`、缺陷、轮次数值 | **`REGISTERS.md`** |
> | 某天做了什么、命令、原始输出 | **`<date>.md`** |
> | 交付论述 | **`reports/`** |
>
> **维护**：`trim_memory.py --check`（按字节，75% 余量）；`--plan`/`--apply`（移除节**追加**到 `REGISTERS.md`）。

<!-- trim-priority: 100 -->
## 纪律（最高优先）

- **信息可信度**：「存在」≠「有内容」≠「字段已改」→ 实测 `ls -la`+`sha256`+`grep`+计数。
  诊断先**回归验证**（原参数逐位一致）；零副作用须**单变量对照**。
- **台账只追加已执行实验**（含失败）+ 真实 verdict。
- **拒绝「自证式 RATIFIED」**：批准轴值须来自**用户显式文字**；任务书预写裁定=虚假批准。
- **不因结果好坏调整判定/阈值/公式**；**照实记录亏损，不因亏损调门槛**。
- **网格重跑 ⇒ 多重检验计数须同轮增长**：重跑 N 格 ⇒ 预期**基数 +N**（每格 1 条 T-01），
  **不是 +1**；停机判据 = 实测计数 ≠ 基数 + 实际格数（漏几格都低估多重检验）。
- **偏差声明纪律**：① 候选池取自**当前** `exchangeInfo` ⇒ 必须写「**排名**零未来信息；
  **候选池**仅含当前 exchangeInfo 中的合约（残余幸存者偏差）」——**禁合并、禁写「零未来
  信息」**。② **「在池内」≠「缺失」**（`SETTLING` 合约仍在池内、参与过排名）⇒ 缺失的只有
  「彻底下架消失」者，**不可计数 ⇒ 写「大小与方向均未知、不存在下界」**，
  禁给「下界」、禁称「高估/可忽略/不构成问题」。
- **PTY 吞 pytest summary** → 必用 `--junitxml` 解析 XML（CRLF 先 `tr -d '\r'`）。
- **验「无测试消失/改名」**必须比对 `(classname,name)` **集合差**（改名 = 静默删除）。
- **改测试文件也算「改文件」**：被测文件若已被早期清单登记，本轮动它须同登**当期**清单
  （否则守卫报 drift）。**编辑测试前先查它在哪期被登记**。
- **`cross_sectional` 族的 TRUE_OOS 窗口 `[2025-07-01,2026-09-01)` 已用尽**：
  **不得再用于此族的新评估**（他族不受限）。一次性评估的用尽事实 → `REGISTERS.md`。

<!-- trim-priority: 95 -->
## 权威与优先级

- **`knowledge/phase2-canonical-protocol.md` = Phase 2 语义唯一权威**（引条款**先 grep 行号**）。
- `knowledge/quant-protocol.md`（v1.1）管**工程规范**，其**附录 H** = 配置规范
  （`configuration-protocol.md` **不存在**）。`configs/*.yaml` > `knowledge/prompt/*.md`。
- **§16.2 版本号规则**：breaking→major / additive→minor / **wording→patch**。
  **改 bug 不改规则**：修复 ≠ 新裁定；只 bump patch + 说明。

<!-- trim-priority: 100 -->
## 系统写入状态模式（**铁律**）→ 全文见 `REGISTERS.md`

- **核心规则**：「是否完成/冻结/计入」这类**前置**判定，必须由**系统写入的 append-only
  记录**确定，**不得**读调用方自报的布尔字段（「可声明的状态不是状态」）。
  三条件/四实例（`IS_Validate`·`PARAMETER_FROZEN`·P10 `Trial`·`evidence_status` 修订）见上。
- **`IS_VALIDATE_PASSED` = 纯流程完整性**、**无性能阈值**；
  `INSUFFICIENT_DATA`/`NOT_APPLICABLE` **不是流程失败**（是数据/策略属性）。

<!-- trim-priority: 90 -->
## 哈希守卫链 → **规则全文见 `REGISTERS.md`「哈希守卫链（规则）」**

- **要点**：各期清单**另起接链、不覆盖上期端点**（最近一期优先）；
  `changed`/`added` 是 **dict**；**三点**（「首次纳入」≠「留空」/ 最近一期优先 /
  **自指哈希是不动点**）；**统一查询语义**（取最后一次声明值）；
  **归档只扫 `changed`/`added`**。细节 → `REGISTERS.md`。
- **期次表单源（Step 2）**：「当前轮」清单由 `frozen_preflight._PHASE_REGISTRY`
  **末项**派生，**禁用目录通配**（通配 ⇒ `reports/` 里凭空出现的 `phase2-p99-*.json`
  可劫持授权 = 伪造攻击面）；env 覆盖 fail-closed（登记表空/异常 ⇒ 退回**更旧更窄**的默认期）。
  守卫测试的 `_PHASE_REGISTRY` **从生产模块导入**，禁再抄一份。

<!-- trim-priority: 85 -->
## 架构 / 环境 / 契约 → **规则全文见 `REGISTERS.md`「从 `MEMORY.md` 下沉的规则」**

- **架构**：RAW 唯一来源 · UTC 半开区间（禁 `loc[start:end]`）· `walk_forward.py` 两谓词
  **禁合并** · `code_version` scope · `metrics.py` 永不 import vectorbt。
- **环境/口径**：VBT/Freqtrade venv 入口 · bash PATH · `pf.total_return()` 须带
  `starting_capital` · Windows 写盘须 `newline="\n"` · 版本号比较须逐段转 int。
- **契约**：`equity`/`returns` 二分 · 策略模块禁互相 import · `evidence_status` 定义与
  台账边界 · `frozen_preflight` 三意图。

<!-- trim-priority: 100 -->
## 方法论（禁删）

- **「沉默的默认值」**：凡「判定结果/结论」类字段，默认值都是缺陷 ⇒ **必填**（仍可显式
  传 `False`/`""`）。**`False` 与 `None` 不可混用**。**先摸数据再设计；不模拟数据。**
- **「无阈值」判据最容易偷偷混进阈值**：写「纯流程」判定时**入参不得有任何指标数值**
  —— 用**签名断言**固定。
- **退化/空输入是高频盲区**：`start < end`、空集合、零宽区间**必须先拒绝**；
  **`reindex` 会静默重排** ⇒ 索引一致性守卫须在 `reindex` **之前**。
- **测试是发现工具，不只验收工具**。
- **增量标注强约束**：给既有台账加元数据用**写前逐单元格不变式**（`changed_cells == 1`）；
  **逻辑级不变式看不见字节级副作用** ⇒ 需**独立断言字节**。
- **重构必须证明「等价」**：① `(classname,name)` 集合差逐条一致；② **同一输入**跑新旧
  实现逐条 diff。**这是重构唯一验收标准。**
- **已知未修缺陷用 `xfail(strict=True)` 钉住**；**测「源码不含 X」须静态断言 + 先剥离
  docstring**（grep 计数 ≠ 违规）。
- **文档要真交给解析器验证**（markdown 里 YAML/JSON 块须 `yaml.safe_load` 断言）。
- **断言必须随事实前进**：反例断言在实现轮**必须翻转**；**翻转 ≠ 弱化**；
  **版本号断言必须前向兼容**。

<!-- trim-priority: 100 -->
## 工作节奏与交付要求

- **小改动攒批**（§21sexies）：日常小修复/小裁定攒 **2–3 个一起提交为一轮**；
  仅 look-ahead 等**五类严重问题**必须立刻处理。
- **策略开发两条硬性要求**（§21septies）：① **可优化参数只能出现在
  `populate_entry_trend`/`populate_exit_trend`**，**禁止**出现在 `populate_indicators`
  （指标被缓存 ⇒ hyperopt 静默失效）；交付报告须**逐个核对**。② 必须运行
  `lookahead-analysis`/`recursive-analysis` 并**贴完整原始输出**，不得以审查自证。
- **记忆文件分工**（§21octies）：**规则/约定/指针**在 `MEMORY.md`（**按字节**守 75% 余量）；
  **登记册/数值/细节**在 `REGISTERS.md`；**当天流水**在 `<date>.md`。
