# Phase 2 · P15 交付报告：TRUE_OOS 结果标注 `UNTRUSTED_REFERENCE`

| 项 | 值 |
| --- | --- |
| 轮次 | P15（追加：证据解读状态标注） |
| 授权 | 「将 P15 TRUE_OOS 结果标注为 UNTRUSTED_REFERENCE」（用户授权 2026-09-26） |
| 性质 | **纯记录**：只读审计的自然延续。**不重跑 TRUE_OOS、不重建 universe、不改策略** |
| 协议版本 | `1.0.9` → `1.0.10` → **`1.0.11`**（PATCH；`.10` 新增 §21quinquies，`.11` 细化 §21quinquies.4 + 新增 `.6`） |
| TRIAL-LEDGER schema | `1.2.0`（47 列） → `1.3.0`（48 列，additive） |
| 测试 | **1099 passed / 0 failed / 3 skipped**（total 1102；基线 1091 + 净增 8） |

> 一句话结论：给一条**已经真实发生**的 TRUE_OOS 记录加了一个「如何解读」的**元数据**标注。
> 记录本身没有被撤销、没有被重跑、既有字段逐字节未变；`dsr_n` 仍为 **272**；台账 append-only 性质不变。

> ⚠️ **本轮交付复核修正（2026-09-27，P15-D3）**：初次交付后发现两处缺陷并已修正，
> 详见 **§7 复核修正**。核心：(a) 账本写盘用 `Path.write_text()`，在 Windows 上把
> `\n` 翻译为 `\r\n`，使「只加 1 列/键」的标注在**字节层面**改写每一行行尾
> （CRLF 实测 3 → 273）并使表头末列名带尾随 `\r`；(b) 先前误把
> `UNTRUSTED_REFERENCE` 写入 trial 台账某 **IS_Train 网格试验行**（该行与
> look-ahead 发现无关；P15 的 trial 台账 272 行全为 `IS_Train`/`T-01`，
> **不含任何 TRUE_OOS 行**）。修正后：账本一律 LF 落盘、trial 台账
> `evidence_status` 列**全空**、标注只保留在 OOS 台账。

---

## 1. 具体加了什么字段

### 1.1 字段定义

新增字段名统一为 **`evidence_status`**，语义：**回答「这条已发生的评估记录应如何被解读」**，
而**不**回答「这条记录是否发生过 / 是否合法」。后者是 `status` 的职责。

两者是**不同命名空间**，不得混同：

| 字段 | 回答的问题 | 本次取值 | 取值域 |
| --- | --- | --- | --- |
| `status`（既有） | 记录**是否合法发生** | `COMPLETED`（未变） | 既有状态枚举 |
| `evidence_status`（新增） | 记录**应如何被解读** | `UNTRUSTED_REFERENCE` | `{TRUSTED, UNTRUSTED_REFERENCE}` |

**受控取值域**（穷尽冻结，非开放集合）：

- `TRUSTED` —— 默认语义。**未标注**即等价于 `TRUSTED`（读回 `None`/空串），保证零破坏的 additive 兼容。
- `UNTRUSTED_REFERENCE` —— 评估在系统层面**合法执行**（one-shot 已消费、记录真实不可篡改），
  但其结果**不应被当作策略真实表现的证据使用**，原因**独立于评估机制本身**（本例：输入前提缺陷）。

### 1.2 代码落点

**`scripts/quantlab/evaluation/governance.py`**（additive，登记进 P15 `changed`）：

- 模块级常量：`EVIDENCE_STATUS_TRUSTED`、`EVIDENCE_STATUS_UNTRUSTED_REFERENCE`、`EVIDENCE_STATUS_VALUES`；类 `EvidenceStatus`。
- `OOSLedger.evidence_status_of(experiment_id) -> dict | None` —— **只读**查询。
- `OOSLedger.annotate_evidence_status(*, experiment_id, status, reason, references=None, annotated_at=None) -> dict` —— **唯一写入口**，fail-closed：
  - 非法 `status` → `ValueError`（取值域外一律拒绝）；
  - 空/空白 `reason` → `ValueError`（**禁沉默默认值**，沿用 UD-8 同族纪律）；
  - 目标不存在 → `KeyError("EVIDENCE_STATUS_TARGET_NOT_FOUND: ...")`。
- `OOSLedger.summary()` 新增 `evidence_status` 回显（**只见有标注者**，未标注记录不出现该键）。

**`scripts/quantlab/trials.py`**（additive）：

- `LEDGER_SCHEMA_VERSION` → `"TRIAL-LEDGER-1.3.0"`；`LEDGER_COLUMNS` 尾部追加 `"evidence_status"`（第 48 列）。
- `TrialRecord` 新增字段 `evidence_status: str | None = None`。
- `TrialLedger.evidence_status_of(trial_id) -> str | None` —— 读表头定位列，缺列返 `None`。
- `TrialLedger.annotate_evidence_status(*, trial_id, status, reason=None, references=None) -> dict` —— **唯一写入口**，
  走 `_migrate_header_if_needed()`（旧表头须是当前 `LEDGER_COLUMNS` 的**有序前缀**，否则 fail-closed），
  并带**写前逐单元格不变式**：表头不变、行数不变、每行差异集合 `== {evidence_status 列}`、`changed_cells == 1`，
  任一不满足即 `RuntimeError` 拒绝落盘。

### 1.3 存储形态（additive）

| 台账 | 形态 | 本次增量 |
| --- | --- | --- |
| `experiments/oos_evaluation_ledger.json` | 目标记录内嵌 `evidence_status` 子对象 | +1 键（`EXP-20260926-02-cs-final`） |
| `experiments/trial_ledger.tsv` | 尾列 `evidence_status`（第 48 列，**为未来预留**） | 表头 +1 列；272 数据行该列**全部为空串**（本轮**不**写任何判定，见表下说明） |

> **trial 台账本列本轮必须全空（复核修正）**：该列为「未来可能用得上」而预留。
> trial 台账只记录 IS_Train / RESEARCH 网格试验（P15 全部 272 行均为
> `segment=IS_Train`、`trial_kind=T-01`），**不含任何 TRUE_OOS 行**；而
> P15 标注对象 `EXP-20260926-02-cs-final` 是 **OOS 台账**的 `experiment_id`，
> 在 trial 台账中**不存在对应行**。因此向 trial 台账任何一行写
> `UNTRUSTED_REFERENCE` 都是**语义错误**（会把判定挂到一条与 look-ahead
> 发现无关的网格试验上）。此点已写入协议 §21quinquies.4，并由守卫
> `test_p15_trial_ledger_gains_column_but_stays_unannotated` 固定。

标注子对象结构：

```json
{
  "status": "UNTRUSTED_REFERENCE",
  "reason": "universe 构建存在时点不一致的 look-ahead，非策略逻辑或执行环节缺陷，详见 look-ahead 审计报告",
  "references": ["reports/phase2-p15-lookahead-audit.md"],
  "annotated_at": "2026-09-26T09:40:43+00:00",
  "annotation_nature": "metadatum_only: 不撤销、不重跑、不改既有字段；记录本身仍是真实发生过的一次性评估（协议 §21quinquies）"
}
```

---

## 2. 协议文档怎么写

`knowledge/phase2-canonical-protocol.md`：文件头 `protocol_version : 1.0.11`。
先由 v1.0.10 引入「迁移注记 v1.0.10」段与 **§21quinquies「证据解读状态 `evidence_status`」**，
再由 v1.0.11 复核准入「迁移注记 v1.0.11」段并细化 §21quinquies.4、新增 **§21quinquies.6**。
§21quinquies 共 6 个子节：

| 子节 | 内容 |
| --- | --- |
| §21quinquies.1 | **受控取值域**：`{TRUSTED, UNTRUSTED_REFERENCE}` 穷尽冻结；未标注 ≡ `TRUSTED` 语义 |
| §21quinquies.2 | **`UNTRUSTED_REFERENCE` 正式语义**：系统层面合法执行（one-shot 已消费、记录不可篡改），但结果不得作为策略真实表现的证据；原因独立于评估机制本身。明确它**不是** `FAILED`/`INVALIDATED`/`ABORTED`（那属 `status`） |
| §21quinquies.3 | **与既有不变式的关系**：① 不影响 `dsr_n`（`dsr_n` 只由 `counts_toward_dsr_n` 派生）；② 不破坏 append-only；③ 不触发任何重新评估 |
| §21quinquies.4 | **存储形态**：OOS ledger 内嵌子对象；trial ledger `TRIAL-LEDGER-1.2.0 → 1.3.0`（additive 尾列）。**v1.0.11 补明**：trial 台账该列本轮**必须全空**（不含 TRUE_OOS 行） |
| §21quinquies.5 | **本轮适用情形**：P15 `EXP-20260926-02-cs-final` 标注为 `UNTRUSTED_REFERENCE`，引用 `reports/phase2-p15-lookahead-audit.md` |
| §21quinquies.6 | **（v1.0.11 新增）落盘换行必须 LF**：账本禁用 `Path.write_text()`（Windows 会翻译 `\n`→`\r\n`），一律 `open(..., newline="\n")`；回归守卫 `test_ledger_writes_do_not_translate_newlines_to_crlf` |

> **不开新裁定**：本轮只是既有执行的元数据标注 + PATCH 级协议补记，
> 不改任何判定逻辑 / 阈值 / 公式。

---

## 3. 台账改动前后对比

### 3.1 `experiments/oos_evaluation_ledger.json`

| 项 | 改前 | 改后（最终） |
| --- | --- | --- |
| 字节数 | 2 926 | 3 385 |
| sha256 | `0f13f1dc…6362703` | `f541c46d…b3f9e2b` |
| 记录数 | 3 | 3（不变） |
| 行尾 | CRLF（历史遗留） | LF（规范化，`json.load` 结果逐键相同） |

逐记录比对：

| experiment_id | 改前 == 改后 | 说明 |
| --- | --- | --- |
| `EXP-20260925-01-ma-first-pass` | ✅ **解析结果逐键相同** | 未被触碰 |
| `EXP-20260925-02-mr-second-pass` | ✅ **解析结果逐键相同** | 未被触碰 |
| `EXP-20260926-02-cs-final` | ⚠️ 仅加 1 键 | `added keys: {evidence_status}`，`removed keys: ∅` |

### 3.2 `experiments/trial_ledger.tsv`

| 项 | 改前 | 改后（最终） |
| --- | --- | --- |
| 字节数 | 197 945 | 198 230 |
| sha256 | `f6c9d788…b6072df` | `3cf0b2da…63ac6a24` |
| 列数 | 47（LF 行尾；含 3 个历史 CRLF） | 48（尾列 `evidence_status`；**全 LF，0 个 CR**） |
| 行数 | 273（1 表头 + 272 数据） | 273（不变） |
| 尾列非空行 | — | **0** 行（本轮不写任何判定，见 §1.3 说明） |

> 字节增量核对：`197 945 → 198 230` = +285 = 16（表头新增 `\tevidence_status`）
> + 272（每数据行新增一个制表符）+ 0（尾列全空）− 3（3 个历史 CRLF 被规范化为 LF）。
> 逐项**精确闭合**，无未解释字节。

### 3.3 `dsr_n` 不变式

| 指标 | 值 |
| --- | --- |
| `dsr_n` 改前 | **272** |
| `dsr_n` 改后 | **272**（不变） |
| `unknown` | 0 |

依据：`dsr_n = COUNT(unique trial_id WHERE counts_toward_dsr_n == true)`（协议 §3.1），
**仅由 `counts_toward_dsr_n` 列派生，与 `evidence_status` 完全无关** ⇒ 标注零影响。

### 3.4 本轮清单更新（`reports/phase2-p15-changed-files.json`）

| 变更 | 内容 |
| --- | --- |
| 新增 `changed` 条目 | `scripts/quantlab/evaluation/governance.py`（`sha256_before=666a523b…`（P14 端点）、`sha256_after=7c5ae1c8…`） |
| 刷新 `sha256_after`（复核修正后） | `trials.py` → `d6b86035…`；`governance.py` → `7c5ae1c8…`；协议 → `a24f998a…`；OOS ledger → `f541c46d…`；trial ledger → `3cf0b2da…` |
| `protocol_version_bump` | `1.0.10 → 1.0.11`（PATCH）；`sha256_before=0aecdfda…`、`sha256_after=a24f998a…` |
| `latest_update_reason` | 「P15 证据解读状态标注复核修正（P15-D3），协议 1.0.10→1.0.11」 |
| `new_reports` | 加入 `reports/phase2-p15-lookahead-audit.md`、本报告 |

---

## 4. 测试结果

### 4.1 新增测试（11 项，`tests/regression/test_wfo_regression.py`）

| 测试 | 断言 |
| --- | --- |
| `test_evidence_status_field_is_declared_and_additive` | 取值域穷尽冻结、`EvidenceStatus` 存在 |
| `test_evidence_status_is_not_confused_with_status` | 取值域**不得**含 `FAILED`/`INVALIDATED`/`ABORTED` 等 status 层失败码 |
| `test_protocol_declares_evidence_status_section` | §21quinquies 存在且写明 dsr_n / append-only |
| `test_p15_manifest_authorizes_governance_change` | `governance.py` ∈ P15 `changed` 且哈希与磁盘一致 |
| `test_p15_oos_ledger_records_untrusted_reference_annotation` | 目标记录已标注、引用审计报告、性质 `metadatum_only` |
| `test_p15_untrusted_annotation_does_not_affect_other_oos_records` | 仅 1 条被标注，其余 2 条**无** `evidence_status` 键 |
| `test_evidence_status_annotation_does_not_change_dsr_n` | `dsr_n == 272` |
| `test_p15_trial_ledger_gains_column_but_stays_unannotated` | 48 列 / 272 行，尾列**全空**（不得写判定） |
| `test_annotate_evidence_status_is_fail_closed` | 非法 status → `ValueError`；空 reason → `ValueError`；不存在目标 → `KeyError` |
| `test_lookahead_audit_report_exists_for_annotation_reference` | 引用的报告真实存在 |
| `test_ledger_writes_do_not_translate_newlines_to_crlf` | **P15-D3**：台账落盘不得含 CR；源码两处写盘显式 `newline="\n"` |

### 4.2 守卫测试修改（**必要的放宽**，非放行）

| 测试 | 原断言 | 现断言 | 理由 |
| --- | --- | --- | --- |
| `test_phase2_p15_records_protocol_patch_bump` | 硬钉 `after == "1.0.9"`、文件头含 `1.0.9` | `before >= 1.0.8`、`after >= 1.0.9`、严格递增、文件头 == 清单声明 after、含 `§21quater` **且** `§21quinquies` | P15 允许在同一期内继续 PATCH（1.0.9→1.0.10），起点仍被钉为不早于 1.0.8 |
| `test_phase2_p14_records_protocol_patch_bump` | 硬钉 P15 `before == "1.0.8"` | P15 `after > 1.0.8` 且 `before >= 1.0.8`（**P14 的终点被真实越过**这一事实仍被钉死） | 同理，否则 P15 的第二次 PATCH 会误判为「跳号」 |

> **未放松任何实质性不变式**：`change_class == PATCH`、版本**严格单调递增**、
> 文件头 == 清单声明、`§21quater`/`§21quinquies` 两节必须独立存在 —— 全部保留。

### 4.3 全量回归

| 项 | 值 |
| --- | --- |
| 结果 | **1099 passed / 0 failed / 3 skipped** |
| 基线（P15 本轮前） | 1091 passed / 0 failed / 3 skipped |
| 净增 | +8（总用例 1091→1102；`1102 − 3 skipped = 1099`，**无测试消失**） |
| 子集复跑（守卫 + 协议 + P13 + DSR） | 308 passed / 0 failed / 3 skipped |

---

## 5. 影响面确认（逐条对照授权要求）

| 授权要求 | 结论 |
| --- | --- |
| 不影响 `dsr_n` | ✅ 272 → 272 |
| 不影响台账 append-only 性质 | ✅ 既有字段值逐格保留；OOS ledger 其余 2 条记录解析结果逐键相同；trial ledger 尾列全空 |
| 不触发任何重新评估 | ✅ 无任何评估调用；无 TRUE_OOS 重跑；无 universe 重建 |
| additive 方式加字段 | ✅ OOS ledger 加 1 个键；trial ledger 加 1 个尾列（1.2.0 → 1.3.0），旧记录读取不受影响 |
| 不破坏已有记录读取 | ✅ 未标注记录读回 `None`/空串 ≡ `TRUSTED` |
| 不重跑 TRUE_OOS / 不重建 universe / 不改策略 | ✅ 零执行 |
| 不处理 UD-17 第二步（是否重建时点正确的 universe） | ✅ 未处理，保留待用户裁定 |
| 不开新协议裁定 | ✅ 仅 PATCH `1.0.10 → 1.0.11`（均不改任何裁定内容） |

---

## 6. 遗留 / 待裁定

- **UD-17 第二步**（是否重建时点一致的 universe 并重跑 TRUE_OOS）—— **未处理**，保留。
- 本标注**不改变**审计报告对结果的折扣判断；它只是把「不应作为证据使用」这一结论
  **制度化**地写进台账，使其对下游读取者可见、可审计、不可静默忽略。

---

## 7. 复核修正（2026-09-27，P15-D3）

初次交付后复核发现并修正了 **两处真实缺陷**。二者都属「**测试全绿但事实错误**」类型 ——
它们之所以通过，是因为**没有测试去检查对应的字节/语义**。修正后各配一条专门的守卫。

### 7.1 缺陷 A：账本写盘的 Windows 换行翻译（P15-D3）

| 项 | 内容 |
| --- | --- |
| 症状 | `Path.write_text()` 在 Windows 上以 text 模式（`newline=None`）打开，把每个 `\n` 翻译成 `\r\n`。 |
| 后果 | 即便逻辑上「只加 1 列 / 1 键」，磁盘上**每一行**行尾字节都被改写（实测 trial 台账 CRLF `3 → 273`）；且表头末列名带上尾随 `\r`，严格消费者读到 `evidence_status\r`。 |
| 为何漏检 | 原「只改一个单元格」不变式用 `splitlines()` 读、`"\n".join` 写，**在内存里从来看不到 `\r`**；翻译发生在**字节层**，绕过了所有逻辑断言。 |
| 修正 | `trials.py` 两处（`annotate_evidence_status`、`_migrate_header_if_needed`）与 `governance.py` 两处（`annotate_evidence_status`、`append`）改用 `open(..., "w", encoding="utf-8", newline="\n")`。 |
| 归一化 | OOS ledger（历史 CRLF）与 trial ledger（含 3 个历史 CRLF）**内容保持地**规范化为全 LF。 |
| 守卫 | `test_ledger_writes_do_not_translate_newlines_to_crlf`：台账落盘不得含 CR；源码两处写盘显式 `newline="\n"`，且不得再用 `self.path.write_text(`。 |

### 7.2 缺陷 B：trial 台账被误标注

| 项 | 内容 |
| --- | --- |
| 症状 | 初次交付向 trial 台账某一行的 `evidence_status` 写入了 `UNTRUSTED_REFERENCE`。 |
| 为何错误 | P15 的 trial 台账 **272 行全部是 IS_Train 网格试验**（`segment=IS_Train`、`trial_kind=T-01`），**不含任何 TRUE_OOS 行**；而标注对象 `EXP-20260926-02-cs-final` 是 **OOS 台账**的 `experiment_id`。被标注的那行与 look-ahead 发现**毫无关系**。 |
| 授权依据 | 用户授权原文限定标注落在「`experiments/oos_evaluation_ledger.json` 对应 P15 这条记录（`EXP-20260926-02-cs-final`）上」。协议 §21quinquies.4 也只把 trial 台账该列描述为「**空 = 无附加保留**」。 |
| 修正 | trial 台账 `evidence_status` 列**全部还原为空串**（列本身保留为未来预留）；标注**只**保留在 OOS 台账。 |
| 守卫 | `test_p15_trial_ledger_gains_column_but_stays_unannotated`：48 列 / 272 行，尾列**断言全空**。 |

> 两处修正**不改动任何评估结果、不改动 `dsr_n`（仍 272）、不重跑任何评估**。
> 协议侧以 PATCH `1.0.10 → 1.0.11` 记录：细化 §21quinquies.4（trial 台账列必须全空）
> 并新增 §21quinquies.6（落盘换行必须 LF）。**仍不开新裁定。**
