# Phase 2 P14 交付报告 —— P13-D1 断裂的正式登记 + 通用写入前防护

> **轮次**：Phase 2 P14（2026-09-26）
> **授权**：用户任务书「授权：P13-D1 断裂的正式登记 + 通用写入前防护」
> **性质**：纯基础设施轮。不涉策略逻辑、不做横截面 IS_Train、不重议 funding 成本模型、
> **不试图恢复已丢失的原始字节**（该事件已不可逆，本轮只处理「如何诚实记录 + 以后如何防止」）。
> **协议版本**：`1.0.7` → **`1.0.8`**（PATCH，新增 §21bis + §21ter，不开新裁定）。
> **清单**：`reports/phase2-p14-changed-files.json` —— **24 changed + 2 added**。

---

## 1. 协议文档里具体加了什么记录

改动文件：`knowledge/phase2-canonical-protocol.md`（`protocol_version: 1.0.8`）。

### 1.1 迁移注记（文件头，第 20–32 行）

按任务书要求，**明确写出这是「独立登记」而不是并入常规版本升级说明**：

> ① 新增 **§21bis**（独立成节，**不并入**常规版本升级说明）：……
> ② 新增 **§21ter**（写入前防护契约）：……
> **「先写完再让哈希守卫在测试阶段发现」被明确定义为不足够。**

依 §16.2，本轮为「追加义务 + 单文件校验方式降级」、不改任何裁定内容 ⇒ PATCH。

### 1.2 §21bis —— 【重要 · 资产损失登记】P13-D1（独立成节）

> ⚠️ **这不是一次常规变更。这是一次真实的历史资产损失。**
> 本节独立于 §16（版本升级说明）与 §17（迁移规则）单独成节，因为它记录的不是
> 「协议条款怎么改」，而是「**一个受冻结保护的文件，其 Phase-1 原始字节已不可恢复**」。

| 子节 | 内容 |
|---|---|
| **21bis.1 事实** | 表格式登记：受损文件 `data/manifests/manifest.json`；轮次 P13（2026-09-25）；直接原因 `build_manifest.py --universe` 原地覆盖；损失性质**原始字节永久丢失**（全仓无字节级一致副本）；**可恢复性 = 不可恢复**；后续处置（改独立路径 `manifest_universe.json` + `manifest.json` 已恢复为归档副本字节）。 |
| **21bis.2 冻结校验的降级（正式、永久）** | 旧判据（不再适用）`sha256(manifest.json) == Phase-1 基线端点`；新判据（自 P13 起）`data_version == c20c4abc…`。写明降级理由（字节级端点已不存在，继续要求只会得到永远无法满足的断言 ⇒ 把「诚实记录损失」伪装成「文件没坏」）。**强调「降级 ≠ 放行」**：语义断言失效即视为数据污染。 |
| **21bis.3 由此确立的通用防护义务** | 立起通用前置义务（指向 §21ter）：任何写入类脚本写盘**之前**必须检查目标路径是否命中冻结清单；不允许静默覆盖，不允许「先写完再事后发现」。 |

### 1.3 §21ter —— 写入前防护契约（Frozen-Path Preflight）

| 子节 | 内容 |
|---|---|
| **21ter.1 义务** | 任何脚本（`scripts/**`）写盘前必须先对目标路径执行冻结路径前置检查；命中即拒。 |
| **21ter.2 范围** | ① 所有 phase 清单中以 `sha256_before`/`sha256_after` 登记过的路径；② locked TRUE_OOS 相关任何路径；③ 运行时可注入的额外冻结路径。 |
| **21ter.3 例外** | 两类例外**是两个不同谓词**：(a) `AUTHORIZED_CURRENT_ROUND`（本轮授权，**一次性**）；(b) `REGENERABLE`（可再生状态，**长期属性**）。**必须来自系统可读登记，不得来自调用方自报布尔值。** |
| **21ter.3.1 两个谓词不得合并（P14-D1 登记）** | **本轮实测发现的实现层缺陷**：初版把两谓词合并（都只认当前轮）⇒ 已在 P13 登记为 `regenerated_evidence` 的产物在后续轮**永远无法再被重新生成**。已修正并登记。 |
| **21ter.4 失败语义** | 命中冻结路径且无显式授权 ⇒ `FrozenPathWriteError`（fail-closed）；检查**必须在 `open(...)`/`to_parquet`/`json.dump` 之前**发生，使拒绝不留半条记录、不改动任何字节。 |

§24 的「最新版本」同步更新为 `1.0.8`。

---

## 2. 台账 / 寄存器里具体加了什么记录（同样醒目）

### 2.1 `reports/phase2-p14-changed-files.json`（专门的醒目键）

新增两个**独立顶层键**，让「资产损失」与「防护实现」不被淹没在 `changed` 的散文里：

```json
"frozen_check_downgrade": {
  "path": "data/manifests/manifest.json",
  "from": "BYTE_IDENTICAL",
  "to": "SEMANTIC_DATA_VERSION",
  "authority": "knowledge/phase2-canonical-protocol.md §21bis",
  "data_version_archived": "c20c4abc4836f705f6cc0a1fb9e9c4ca0cbaf687a4098218cbcf26bd289ee16b",
  "reason": "Phase-1 原始字节在 P13 轮因 build_manifest.py --universe 的原地覆盖而永久丢失…这是真实的历史资产损失，不是常规变更；字节级断言已不可能满足。",
  "irreversible": true
}
"write_before_protection": {
  "module": "scripts/quantlab/frozen_preflight.py",
  "module_version": "FROZEN-PREFLIGHT-0.1.0",
  "authority": "knowledge/phase2-canonical-protocol.md §21ter",
  "wired_scripts": [ …20 个 scripts/** … ],
  "reviewed_exclusions": { "scripts/diskbench.py": …, "scripts/fetch_freqtrade.py": … }
}
```

`irreversible: true` 是**硬断言**：不允许把损失说成可恢复。守卫测试直接断言此键存在且与文件实况一致。

### 2.2 `.workbuddy/memory/REGISTERS.md`（最高优先级区，置顶）

「⛔ 资产损失登记（**最高优先级，非普通缺口**）」区新增：实现接线清单、经审查的例外、
以及**两个 intent 是两个谓词**的警示（含 P14-D1）。

### 2.3 `.workbuddy/memory/2026-09-26.md`（当日工作日志）

新增 P14 小节，含协议新增内容、防护实现、接线清单、关键事实（守卫链截断缺陷）、测试基线。

---

## 3. 写入前防护怎么实现的

### 3.1 内核：`scripts/quantlab/frozen_preflight.py`（`FROZEN-PREFLIGHT-0.1.0`，本轮新增）

| 构件 | 说明 |
|---|---|
| `FrozenPathWriteError(PermissionError)` | fail-closed 异常类型。 |
| `WriteIntent` | `MUST_BE_FROZEN`（默认，最严）\| `AUTHORIZED_CURRENT_ROUND` \| `REGENERABLE`。 |
| `collect_frozen_paths(root, extra=)` | 汇总冻结路径。来源 = 11 份 phase 清单的 `changed`/`added`/`regenerated_evidence`/`not_modified_evidence` + `phase1_baseline`（非 missing）+ `phase2-p4-baseline#production_code` + locked OOS 路径。**实测 127 条**。 |
| `locked_oos_paths(root)` | `data/processed/OOS`（**目录前缀**保护）、`data/processed/OOS/segment_manifest.json`、`experiments/true_oos_evaluation.json`、`experiments/oos_ledger.json`。 |
| `is_frozen(path)` | 精确匹配 **或** 目录前缀匹配。 |
| `assert_writable(path, intent=, root=, extra_frozen=)` | **写入前门**；返回解析后 Path，**无副作用**。 |
| `guarded_write_text` / `guarded_write_json` | 受门保护的写入原语。 |
| `_authorized_by_current_round(path)` | 只看**当前轮**清单的 `changed`/`added`。 |
| `_registered_as_regenerable(path)` | 跨**全部**轮扫 `regenerated_evidence`。 |
| `current_round_manifest()` | 默认 `phase2-p14-changed-files.json`；`QUANT_CURRENT_ROUND_MANIFEST` 环境变量可覆盖。 |

### 3.2 核心不变式（关键设计）

```
① 路径未命中冻结清单 ⇒ 无论 intent 一律放行
   （保护「写新文件 / 写仓库外输出目录」的常规行为 —— 这是 WFO --outdir 外部目录
    能正常工作的原因）
② 路径命中冻结清单 ⇒ intent 承担授权举证责任
   - MUST_BE_FROZEN         → 直接拒绝
   - AUTHORIZED_CURRENT_ROUND → 当前轮 changed/added 未登记 ⇒ 拒绝
   - REGENERABLE             → 任一轮 regenerated_evidence 未登记 ⇒ 拒绝
```

**「当前轮」的含义**：`AUTHORIZED_CURRENT_ROUND` 的授权是**一次性**的。历史轮次的
`changed` 登记**不构成**对本轮写入的授权 —— 否则任何曾被改过的路径都会**永久**失去
保护，这正是 P13-D1 的教训。

### 3.3 接线（20 个写入类脚本）

| 类别 | 文件 |
|---|---|
| 写盘原语（汇聚点） | `quantlab/utils.py`（`write_json`/`write_json_strict` 默认 `preflight=True`）、`quantlab/evaluation/schema.py`（`write_evaluation_json`）、`quantlab/__init__.py`（导出子模块） |
| **P13-D1 直接防护点** | `scripts/build_manifest.py`（默认目标 `manifest.json` 现被 fail-closed 拒绝） |
| 数据流水线 | `download_data.py`、`resolve_universe.py`、`build_segment_manifests.py`、`walk_forward.py`（JSON + 2 CSV） |
| 证据重算 / 接线 | `recompute_p11d1_metrics.py`、`run_dsr_wiring.py`、`run_ma_crossover_first_pass.py`、`run_mean_reversion_second_pass.py`、`smoke_vbt_backtest.py`、`run_freqtrade_smoke.py` |
| 台账 / 寄存器 | `log_result.py`、`evaluation/{governance,is_validate,param_freeze,oos,trials}.py` |

**经审查的例外（不是漏网）**：`diskbench.py`（只写 `tempfile` 临时目录）、
`fetch_freqtrade.py`（下载到第三方 vendor 目录）—— 写入目标**在结构上不可能**是本仓冻结路径，已**显式登记**在清单的 `reviewed_exclusions`。

**经由已接线原语写盘者无需重复接线**：`audit_data.py`、`split_engine.py` 走
`utils.write_json`，自动获得保护（重复接线反而会把 intent 语义搞乱）。

---

## 4. 有没有把其它写入脚本也纳入检查

**有，而且是本轮的重点之一。** 用 **AST 扫描**（不靠子串）枚举所有有写盘能力的脚本：

- 直接写盘：`write_text` / `write_bytes` / `to_parquet` / `open(..., mode ∈ {w,a,x,+})`（**写模式**，非 `rb`）；
- 间接写盘：调用已接线原语（`utils.write_json` 等）。

本轮**在任务书点名的脚本之外，额外发现并接线 2 个**：

| 新发现 | 为何重要 |
|---|---|
| `scripts/log_result.py` | 它 **append** 到 `results.tsv` —— 而 `results.tsv` **是受保护路径**（在 Phase-1 基线与守卫列表中）。append-only 是它的合法变更模式，但仍须显式授权（`AUTHORIZED_CURRENT_ROUND`），不得因为「它叫台账」就默认放行。 |
| `scripts/quantlab/evaluation/schema.py` | `write_evaluation_json` 是 **evaluation 包的中心写盘原语** —— 所有 Evaluation Output 都从这里出去。此前它不经任何门。 |

守卫测试 `test_phase2_p14_write_script_coverage_is_complete` 把「通用」变成**可审计的完整**：
每个有写盘能力的脚本要么已接线，要么被显式登记为经审查的例外 —— 「没提它」= 漏网，不允许。

---

## 5. 测试结果

### 5.1 全量

| 项 | 值 |
|---|---|
| **TOTAL** | **1056** |
| **PASSED** | **1054** |
| FAILED | **0** |
| ERRORS | **0** |
| SKIPPED | 2（与本轮无关的既有 skip） |

对比：P13 = 1004 / 1002 passed ⇒ 本轮 **+52**。

### 5.2 本轮新增测试

| 测试 | 条数 | 覆盖 |
|---|---|---|
| `tests/unit/test_p14_frozen_path_preflight.py` | 29 | 非冻结路径恒可写；冻结路径在写盘**之前**被拒（用 `root=tmp_path` + `extra_frozen` **模拟**冻结路径，**不碰真实 locked OOS**）；授权但未登记被拒；授权+已登记放行；当前轮可配；历史不授权；冻结集组成；locked OOS；RAW 不冻结；目录前缀；受门写盘原语；`utils` 接线；**12 个写脚本接线**（参数化，剥离 docstring 后断言）；`build_manifest` 在写之前拒绝冻结 manifest。 |
| 守卫链 P14 专项（`test_wfo_regression.py`） | 9 | 清单结构；不改前几期清单；不增 `dsr_n`；协议 PATCH bump `1.0.7→1.0.8` + §21bis/§21ter 独立成节；`frozen_check_downgrade` 登记与实况一致；防护内核 added-only；接线覆盖 P13-D1 直接责任脚本；**写入脚本覆盖完整性（AST）**；**两谓词分离（P14-D1）**。 |
| 守卫链 `successor14` 块 | 16 处 | P4–P13 九个 declared-changes 测试 + `changed_not_in_baseline`，各插 P14 继任端点检查块（`changed` 与 `added` 两个循环）。 |

### 5.3 端到端复核

| 复核 | 结果 |
|---|---|
| `walk_forward.py --self-test` | ALL PASS |
| WFO E2E → 仓库外 `--outdir` | **exit 0**，三份产物正常写出（证明「非冻结路径恒可写」不变式成立） |
| `build_manifest.py`（默认目标） | **exit 1**，`FrozenPathWriteError`，在**任何字节写出前**拒绝（P13-D1 路径已被堵住） |

---

## 6. 新发现的缺陷

### 6.1 **P14-D1（实现层缺陷，本轮发现并已修正）** —— 两个 intent 被错误合并

初版 `frozen_preflight` 把 `AUTHORIZED_CURRENT_ROUND` 与 `REGENERABLE` 实现为**同一个谓词**
（都只认当前轮清单）。后果：一个在 P13 被登记为 `regenerated_evidence` 的产物
（如 `data/processed/*/segment_manifest.json`），在 P14 之后**永远无法再被重新生成** ——
因为它不在当前轮的 `changed`/`added` 里。

**这不是「更严格」，而是误读**：(b) `REGENERABLE` 问的是文件的**长期属性**（它是否可再生），
(a) `AUTHORIZED_CURRENT_ROUND` 问的是**本轮是否授权**（一次性）。二者语义不同、寄存器也不同。

**修正**：拆成两个函数 ——
`_authorized_by_current_round`（只看当前轮 `changed`/`added`）与
`_registered_as_regenerable`（跨轮扫 `regenerated_evidence`）。
`_authorized_by_current_round` 同时**移除了**对 `regenerated_evidence` 的读取（那属另一谓词）。
协议 §21ter.3.1 已登记；测试 `test_p14_regenerable_is_a_distinct_predicate_from_current_round_authorization`
用**模拟仓库**钉住二者分离。

### 6.2 **P14-D2（守卫测试内部缺陷，本轮发现并已修正）** —— `_prev_endpoint_hash` 跨期污染

`_prev_endpoint_hash(rel, skip=X)` 原实现只 `continue` 掉 `skip` **本身**，导致**比 `skip` 更晚**
的期仍被扫到。当某文件在 P13 声明了改动、又在 P14 再被改动时，计算「P13 的起点」会**错误地
取到 P14 端点** ⇒ 谎报「版本链条断裂」（实测：`trials.py` 报 P13 起点 `d7b1c780…` != 链条上一环
`b1577000…`，而 `b1577000…` 实际是 P14 端点）。

**修正**：把 `order` 列表**截断到 `skip` 之后**（`order[idx+1:]`），只保留**时间上更早**的期。
本项属守卫测试内部实现，非产品代码。

### 6.3 既有覆盖缺口的补记

- `tests/acceptance/test_acceptance_criteria.py` 的 `test_A26b_other_data_hashes_still_strict`
  原先只排除 `manifest.json`/`svgresults.tsv`/`results.tsv`，会把**被任一期清单授权改动**的
  文件误判为「§21bis 降级泛化」。已修正为：排除「被任一期清单授权」的文件 —— 因为
  **降级（§21bis）与授权改动（§17）是两件不同的事**。
- `tests/unit/test_phase2_canonical_protocol.py` 中 `walk_forward.py` 的硬编码端点已更新为
  P14 端点（§21ter 接线导致该脚本被合法改动）。

---

## 7. 明确未做（依任务书）

- 不涉及任何策略逻辑，不做横截面的 IS_Train。
- 不重新讨论 funding rate 成本模型。
- 不试图恢复已丢失的原始字节（不可逆，本轮只处理「如何诚实记录 + 以后如何防止」）。

---

## 8. 遗留待裁定

1. **UD-17（P14 新）**：`REGENERABLE` 的跨轮登记范围是否应收紧？当前实现是「任一 phase 清单
   的 `regenerated_evidence` 登记一次即**长期**有效」。若未来要求「可再生授权也需定期复核」，
   需要新裁定（否则属 §20 类 schema/语义变更）。
2. **UD-18（P14 新）**：「当前轮」清单名目前硬编码默认为 `phase2-p14-changed-files.json`。
   下一轮开始时必须**手动更新**默认值（或用 `QUANT_CURRENT_ROUND_MANIFEST`）。是否需要
   一个「从最新 phase 清单自动推断当前轮」的机制？—— 属工程便利性，非语义裁定。
3. 沿用既有 UD-* （见 `REGISTERS.md`）。
