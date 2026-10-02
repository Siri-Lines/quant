# P17 —— `MEMORY.md` 职责重定位 + 按字节裁剪脚本 + 协议 §21octies

- **轮次**：Phase 2 / P17
- **授权**：用户（2026-10-01）「修复 MEMORY.md 维护效率问题」
- **性质**：文档/工具维护轮。**不改任何评估裁定、不重跑实验、不重开 TRUE_OOS**
- **协议版本**：`1.0.12` → **`1.0.13`**（PATCH，wording）

---

## 0. 一眼结论

| 项 | 结果 |
|---|---|
| 第一部分：职责重定位 | ✅ `MEMORY.md` = 规则/约定/指针；细节/数值迁至 `REGISTERS.md` |
| 第二部分：按字节裁剪脚本 | ✅ `scripts/quantlab/trim_memory.py`（`--check`/`--plan`/`--apply`） |
| 第三部分：宽裕余量 | ✅ 目标 **75%**（= 7500 B）；实测 **6868 B = 68.7%** |
| 零丢失对比 | ✅ **52/52 规则可追溯，零丢失 = True** |
| 协议 patch | ✅ §21octies（记忆文件分工），`1.0.13` |
| 新发现缺陷 | **1 项**（P17-D1，见 §7） |

---

## 1. 第一部分：`MEMORY.md` 现在的职责定义

### 1.1 定位（写入文件头部「职责定义」节）

> `MEMORY.md` 只放三类：① 长期不变的**规则/约定/口径**；② 指向其他文件的**指针**；
> ③ 当前**权威入口**。**不放**：某轮发生了什么、某缺陷经过、某次运行数值。

| 内容 | 存放位置 |
|---|---|
| 规则 / 约定 / 口径 / 纪律 | `MEMORY.md` |
| 架构常量、环境、D1–D15、`IR-*`/`MR-*`/`P*-D*`/`LA-*`/`UD-*`、缺陷详情、轮次数值 | `REGISTERS.md` |
| 某天做了什么、命令、原始输出 | `.workbuddy/memory/<date>.md` |
| 一轮交付的完整论述 | `reports/` |

### 1.2 迁移动作

**迁出 `MEMORY.md`（→ `REGISTERS.md`）**：

| 原节 | 迁出原因 | 去向 |
|---|---|---|
| Phase 2 进度（P1/P4/P6–P15/P16 状态枚举） | 轮次状态 = 记录 | `REGISTERS.md` §轮次进度 |
| P15 数值（网格 270 / 台账 272 / `dsr_n` 2→272 / `cost_rate` / `+93.4%` / `2.133`） | 数值 = 记录 | `REGISTERS.md` §P15 运行数值 |
| 策略实验数值（MA `12/26`、MR `window20`、OOS Sharpe/ret） | 数值 = 记录 | `REGISTERS.md` §策略实验数值 |
| 测试基线（1099p/0f/3s + 历史序列） | 数值 = 记录 | `REGISTERS.md` §测试基线 |
| P16 等价性数值（129 cases / 79 文件 / 1102） | 数值 = 记录 | `REGISTERS.md` §P16 等价性数值 |
| 架构常量细节（链路、段、bar 数） | 细节 = 登记 | `REGISTERS.md` §架构常量（原有） |
| D1–D15 / `IR-*` / `MR-*` / `UD-*` | 登记 | `REGISTERS.md`（原有） |

**下沉 `MEMORY.md` → `REGISTERS.md`「从 `MEMORY.md` 下沉的规则」**（仍是**规则**，
仅因体量余量而换位置存放；`MEMORY.md` 保留一行指针）：

- 架构铁律全文（RAW 唯一来源 / UTC 半开 / `walk_forward.py` 两谓词 / `code_version` scope /
  `metrics.py` 边界）
- 环境与口径全文（venv 入口 / bash PATH / `total_return` 语义 / Windows 写盘换行 / 版本号比较）
- 契约与约定全文（`equity`/`returns` 二分 / 禁互相 import / `evidence_status` / `frozen_preflight` 三意图）
- 哈希守卫链规则全文（清单形态 / 三点必须记住 / 同期重复 PATCH / 新文件流程 / 统一查询语义 / 归档）

### 1.3 `MEMORY.md` 迁移后结构（8 节）

```
职责定义 → 纪律 → 权威与优先级 → 系统写入状态模式（铁律）
→ 哈希守卫链（指针） → 架构/环境/契约（指针） → 方法论（禁删） → 工作节奏与交付要求
```

每节带 `<!-- trim-priority: N -->`（100 = 永不自动移除；低值 = 可自动下沉）。

---

## 2. 第二部分：裁剪脚本怎么实现的

**文件**：`scripts/quantlab/trim_memory.py`

### 2.1 核心设计

| 设计点 | 实现 |
|---|---|
| **按字节**（非字符） | `len(text.encode("utf-8"))`；中文 1 字 = 3 字节，人眼必低估 |
| **一次运行出结果** | 解析 → 排序可移除节 → 一次算到底；**无**「删一点测一次」循环 |
| **优先级驱动** | 每节 `<!-- trim-priority: N -->`；脚本**只**动 `priority < PROTECTED_PRIORITY`（默认 60）的节 |
| **不下沉即停机** | 若移除全部可移除节仍超目标 ⇒ **停止并报告**，**绝不**截断句子/删高优先级内容 |
| **不删除信息** | 被移除节**原文**追加到 `REGISTERS.md`（`render_migration_block`） |
| **先备份** | `apply` 前 `cp` 两文件到 `.workbuddy/memory/.backup-<ts>/` |
| **强制 LF** | 写盘经 `guarded_write_text`，文本先 `\r\n`→`\n`（P15-D2a 教训） |
| **写盘接线** | 经 `frozen_preflight.guarded_write_text`（§21ter），与其余 20 个脚本同姿态 |

### 2.2 三种模式与退出码

```text
--check   只报告。退出码 0=在目标内 / 3=超目标 / 4=超硬上限
--plan    打印将下沉的节（按优先级从低到高、同级越靠后越先）+ 各释放字节 + 裁剪后大小
--apply   执行：备份 → 重写 MEMORY.md → 追加迁移块到 REGISTERS.md
```

### 2.3 关键常量

```python
INJECTION_LIMIT_BYTES = 10_000   # 注入上限（字节）
TARGET_RATIO          = 0.75     # 目标余量：内容 ≤ 上限的 75%
PROTECTED_PRIORITY    = 60       # 优先级低于此值才允许自动下沉
DEFAULT_PRIORITY      = 100      # 未标注时视为「普通」（不自动移除）
```

### 2.4 实测

```text
$ python scripts/quantlab/trim_memory.py --check
MEMORY.md = 6868 B
  硬上限 = 10000 B
  目标   = 7500 B（75% 余量）
  余量   = 632 B
VERDICT: OK（占上限 68.7%）
exit=0
```

---

## 3. 第三部分：迁移前后内容对比（零丢失确认）

**方法**（与 P16 重构同样的严谨度）：把迁移前 `MEMORY.md` 的**全部规则性内容**
逐条编号（**52 条**，`R-01`…`R-52`），对每条给出「关键词组」（须逐字出现在目标里），
再在**迁移后 `MEMORY.md` + `REGISTERS.md` 合并集**里查找。

| 项 | 值 |
|---|---|
| 迁移前规则条数 | **52** |
| 迁移后可追溯 | **52** |
| 未追溯（丢失） | **0** |
| **零丢失** | **True** |

**分布**（52 条落在哪）：

| 位置 | 条数 | 举例 |
|---|---|---|
| 迁移后 `MEMORY.md`（规则 + 指针） | 多数高频规则 | 纪律 7 条、铁律 5 条、方法论 11 条、工作节奏 3 条 |
| `REGISTERS.md`「下沉的规则」 | 架构 5 / 环境 5 / 契约 5 / 守卫 7 | `R-11`…`R-13`、`R-14`…`R-18`、`R-19`…`R-28`、`R-34`…`R-38` |

**关键点**：`MEMORY.md` 对下沉内容**保留一行指针**（`→ 规则全文见 REGISTERS.md …`），
所以「规则在哪里」本身也是可追溯的 —— 不是「移走了就不记得曾经有过」。

**非规则内容（8 类）迁移确认**：轮次进度 / P15 数值 / 策略数值 / 测试基线 / P16 数值 /
架构常量 / D1–D15 / `IR-*`·`MR-*`·`UD-*` —— 全部在 `REGISTERS.md` 可查。

---

## 4. 新的大小余量设置

| 项 | 旧 | 新 |
|---|---|---|
| 目标比例 | 无（贴 10000 B 上限边缘） | **75%**（= 7500 B） |
| 实测占用 | 9966 B = 99.7% | **6868 B = 68.7%** |
| 余量 | 34 B | **632 B** |

**效果**：未来几轮正常增长（每轮约 +200–500 B 规则）可在**不触发裁剪**的情况下容纳
1–3 轮，显著降低「一有新内容就要立刻裁剪」的频率。

---

## 5. 协议文档加了什么

`knowledge/phase2-canonical-protocol.md`：`1.0.12` → **`1.0.13`**（PATCH）

新增 **§21octies【记忆文件分工】**：

```text
MEMORY.md     只放三类：规则/约定/口径、指针、权威入口
REGISTERS.md  登记册：架构常量/环境/D1–D15/缺口/裁定/数值/下沉规则
<date>.md     当天流水（append-only）
reports/      交付论述
```

并固定两条纪律：

```text
① 大小纪律：MEMORY.md 按**字节**常年 ≤ 上限 × 0.75；维护工具 trim_memory.py
② 两条铁律：重新组织存放位置 ≠ 删除信息（必须逐条对比证明零丢失）；
            文案调整只 bump PATCH，不新增裁定
```

---

## 6. 测试结果

| 套件 | 结果 |
|---|---|
| 守卫 `test_wfo_regression.py` | **129 cases / 0 failed / 3 skipped** |
| 新增 `test_memory_files_discipline.py` | **20 cases / 0 failed** |
| 两者合计 | **149 cases / 0 failed / 3 skipped** |
| 全量 | **1122 cases / 1119 passed / 0 failed / 3 skipped** |

**新增守卫套件内容**（`tests/unit/test_memory_files_discipline.py`）：

- 体量：`MEMORY.md` ≤ 上限 × 75%（**字节**）；≤ 硬上限（分开断言，失败信息更清楚）
- 换行：`MEMORY.md` / `REGISTERS.md` 必须 **LF only**
- 分工：`MEMORY.md` 必须显式声明职责并指向 `REGISTERS.md` + `<date>.md`
- **反向谓词**：`MEMORY.md` **不得**含轮次数值（`1099p`/`dsr_n`/`0.0963`/`93.4%`/`2.133`…）
- **反向谓词**：`REGISTERS.md` **必须****真的**承接这些数值（防「下沉」变成「删除」）
- 工具：脚本存在、按字节计算、保留 `need_human` 停机分支、`TARGET_RATIO` 与测试常量一致
- 协议：§21octies 存在且提到 `trim_memory.py`

> 设计要点：第 4、5 条是**一对反向断言** —— 既禁止数值留在 `MEMORY.md`，
> 又要求它们出现在 `REGISTERS.md`。单条断言挡不住「两边都没有」，成对才挡得住。

### 6.1 全量回归

见 `reports/phase2-p17-changed-files.json` 与交付说明；与 P16 基线（1102 cases / 1099p / 0f / 3s）
**逐条比对**结果见下方「§6.2」。

### 6.2 与 P16 基线逐条对比

```text
P16 基线 : 1102 cases / 1099 passed / 0 failed / 3 skipped
P17 全量 : 1122 cases / 1119 passed / 0 failed / 3 skipped

新增用例 = 20   （全部来自本轮新增的 test_memory_files_discipline.py）
消失用例 = 0    （**没有任何**旧测试被改名或删除）
共有用例状态变化 = 0  （零回归）
```

**结论**：本轮只**增加**了 20 条新守卫，**未触碰**任何既有测试的判定 ——
`(classname, name)` 集合差为空，共有部分状态逐条一致。

---

## 7. 新发现缺陷

### P17-D1 —— `_prev_endpoint_hash` 的期次表**未随 P16 更新**（已在 P17 修复）

- **症状**：P17 加期后，`test_untouched_files_match_frozen_baseline
  [knowledge/phase2-canonical-protocol.md]` 报「P17 `sha256_before` != 上一期端点」，
  且它取到的「上一期端点」是 **P15** 的 `194103a2…` 而非 **P16** 的 `786eb1e5…`。
- **根因**：`_prev_endpoint_hash`（守卫的**旧**predecessor helper）内部维护了一张
  **硬编码**的 `order` 列表，P16 轮新增 P16 时**只**更新了 `_PHASE_ORDER_NEWEST_LAST`，
  **漏了**这张旧表 —— 于是 `skip="PHASE_2_P17"` 找不到，截断失效，从 P15 起扫。
- **性质**：**守卫自身的过渡期遗留**。P16 已引入统一查询语义，但 `_prev_endpoint_hash`
  作为「起点校验」专用路径仍在用旧表 ⇒ 两套期次来源并存。这正是 P16 想消除的模式。
- **修复**：把 `PHASE_2_P17` / `PHASE_2_P16` 补进该表的**头部**（它按新→旧排列）。
- **是否为守卫缺陷**：**部分算**。它不是「守卫误报」——协议文件确实被改了、确实该登记；
  但它是「**索引未同步**」导致的**报因不准**（把 P16 端点说成 P15 端点）。已登记为
  `P17-D1`，建议下一轮把 `_prev_endpoint_hash` 也改为从 `_PHASE_ORDER_NEWEST_LAST`
  派生（**消除双表**），属结构性清理、非紧急。

### 其余为守卫**正常工作**（非缺陷）

- 首次加 P17 时 7 条守卫失败：`changed` 条目**缺 `reason` 字段** 2 条、
  `trim_memory.py` **直接写盘却未接线** 1 条、期次链未接 1 条、协议版本断言让位 3 条 ——
  逐项修正后全绿。**这是守卫在正常工作**，证明「加一期必须登记」的契约有效。

---

## 8. 本轮明确不做

- 不删除任何历史信息（只**重新组织存放位置**）。
- 不改变 `REGISTERS.md` / `<date>.md` 既有记录方式（只为承接迁移而**新增**节/块）。
- 不开新协议裁定（§21octies 为 PATCH，wording）。
- 不扩大归档范围（P4–P10 维持，见 P16）。
- 不把 `_prev_endpoint_hash` 改为派生（属 `P17-D1` 建议，非本轮范围）。

---

## 9. 相关文件 sha256

| 文件 | sha256 |
|---|---|
| `knowledge/phase2-canonical-protocol.md` | `f7487234752e5b30…` |
| `scripts/quantlab/trim_memory.py` | `04fab37cac03c04c…` |
| `tests/unit/test_memory_files_discipline.py` | `b5eb06fd05430040…` |
| `.workbuddy/memory/MEMORY.md` | `19b1d3f40311c0e0…`（6868 B） |
| `.workbuddy/memory/REGISTERS.md` | `ced065024f910bda…` |
| `reports/phase2-p17-memory-maintenance.md` | `ff9c92860adea84e…` |
| `reports/phase2-p17-changed-files.json` | 见文件自身 |
