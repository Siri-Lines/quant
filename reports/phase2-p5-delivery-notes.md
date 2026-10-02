# Phase 2 P5 交付说明（IR-12 修复 + P2/P3 最小实现）

日期：2026-09-24 ｜ 范围：用户任务书（未开新一轮协议裁定，未做 UD-2，未出治理报告）

---

## 一、改了什么

### 1. IR-12：退化区间 fail-open（`scripts/quantlab/access.py`）

**原缺陷链**：`_range_of()` 不做 `start < end` 校验 → `_overlaps(a,b) = a[0]<b[1] and b[0]<a[1]`
对零宽/倒置区间恒为 `False`（半开区间语义下数学正确）→ `_decide()` 落兜底分支
`NO_DECLARED_SEGMENT_INTERSECTION` 并**放行**。

**修复**：
- `_range_of()` 对 `not start < end` 抛 `ValueError`（**不是**返回 `None` —— 返回 `None` 仍会落兜底放行）；
- 新增 `_classify_range()` 返回 `(区间, 非法原因)`；
- `guard_range()` 捕获后以 `reason="ILLEGAL_REQUEST_RANGE"` 抛 `SegmentAccessDenied`（fail-closed）；
- `segments_intersecting()` 保持**纯查询**语义：对退化区间返回 `()`，不抛（不改变既有调用方契约）。

### 2. `ungoverned_scope` 全局 fail-open（同一文件）

**原缺陷**：豁免一旦注册，`guard_range()` 在判定相位**之前**先查 `current_exemption()`，
与**具体区间无关**地放行后续所有调用。

**修复**：
- 新增 `@dataclass(frozen=True) Exemption{reason, ranges, at}` + `covers(rng)`；
- `ungoverned_scope(reason, ranges=None)`：`ranges=None` ⇒ 豁免**实质无效**（fail-closed 默认值）；
- `_coerce_exempt_ranges()` 拒绝退化豁免区间（否则豁免成为 IR-12 的绕过口）；
- `guard_segment()` 改用**段的声明区间**判定覆盖；
- 新增 `current_exemption_record()`（返回完整记录）；`current_exemption()` 保持返回 `reason`（向后兼容）。

### 3. `slice_range` 补门前校验（`scripts/quantlab/utils.py`）

`slice_range()`（:363）在过门**之前**先调 `rng.validate()`。此前调用方未做此项校验，
而 `TimeRange.validate()` 里正写着 `start >= end` 即非法 —— 这是 IR-12 的**第二条可达路径**。

### 4. 协议同步（`knowledge/phase2-canonical-protocol.md` v1.0.1 → v1.0.2）

patch 级（§16.2：仅文字/文档）。§5.5 表新增两行（退化区间⇒拒绝；豁免作用域⇒仅声明区间）；
§19.1 IR-12 行由「未修」改为「已修复（2026-09-24）」。

### 5. P2 = Risk Aggregation Layer（**新增** `scripts/quantlab/evaluation/risk.py`，`P2-RISK-0.1.0`）

| 指标 | 内容 | 状态语义 |
|---|---|---|
| `exposure` | 非零收益 bar 占比（近似持仓时间） | WARNING（近似口径）/ 全零 ⇒ NOT_APPLICABLE |
| `leverage` | `max|r| / mean|r|`（**收益幅度代理，非真实杠杆**） | WARNING / 分母 0 ⇒ NOT_APPLICABLE |
| `tail_risk` | 历史分位法 VaR + CVaR + worst bar | COMPLETED / 零方差 ⇒ NOT_APPLICABLE |
| `risk_concentration` | 最大正收益 bar 占比 + Herfindahl | COMPLETED / 无正收益 ⇒ NOT_APPLICABLE |
| `risk_adjusted_aggregation` | 消费 P1 指标做派生比（**聚合层，不新增度量**） | 缺依赖 ⇒ INSUFFICIENT_DATA |

另含 `aggregate_risk()`（编排）与 `risk_verdict()`（启发式解读，显式 `UNRATIFIED`）。
**不重复实现 P1 指标**（测试断言名字集合不相交）；`P2_OUT_OF_SCOPE` 显式登记
risk_of_ruin / position concentration / liquidity / funding 四项不做。

### 6. P3 = TRUE_OOS Single Evaluation（**新增** `scripts/quantlab/evaluation/oos.py`，`P3-OOS-0.1.0`）

`evaluate_true_oos()`：
- **§14.1 九项前置可执行化** —— 缺失即抛 `FreezeViolation`，**在取数之前**；
- **one-shot 强制** —— 复用 `governance.OOSLedger`（append-only），重复抛 `EvaluationAlreadyPerformed`；
- **不新造取数路径** —— 复用 `governance.load_segment_series`（G1–G7），与既有 OOS 门是同一道门；
- **`dry_run=True` 预检** —— 只验前置，不取数、不评估、不写台账、不写盘；
- 序列化复用 `schema.dumps_strict`（P1 指标结果含 `Timestamp`，原生 `json.dumps` 会炸）。

`evaluation/__init__.py` 导出面已同步（`risk` / `oos` + 两模块公开名）。

### 7. 哈希守卫接续（**新增** `reports/phase2-p5-changed-files.json`）

本轮真实改动了 `access.py` / `utils.py` / `evaluation/__init__.py` / `test_vbt_reconciliation.py`
等既有文件，触发既有 drift 守卫。**未覆盖 P4 端点**（那会抹掉历史证据），
而是另起 P5 清单并把链条续为 `P1 → P15 → P4 快照 → P4 端点 → P5 端点`。
`tests/regression/test_wfo_regression.py` 新增 `_prev_endpoint_hash()`（含回退到 P4 开工前快照）、
`_authorized_change()` 优先级改为 P5 > P4 > P15、`test_all_phase2_p5_declared_changes_are_verified`、
`test_phase2_p5_does_not_modify_previous_ledgers`。

---

## 二、测试结果

| 套件 | 结果 |
|---|---|
| `tests/unit/test_ir12_range_and_exemption.py`（新增 14 项） | ✅ 全绿 |
| `tests/unit/test_p2_risk_aggregation.py`（新增 28 项） | ✅ 全绿 |
| `tests/unit/test_p3_true_oos.py`（新增 13 项，含真实 OOS E2E） | ✅ 全绿 |
| `tests/regression/test_wfo_regression.py`（新增 2 项守卫） | ✅ 全绿 |
| `tests/unit/test_phase2_canonical_protocol.py`（2 条冻结断言**已翻转**） | ✅ 全绿 |
| **全量 `tests/`** | ✅ **821 passed / 0 failed / 0 skipped** |

以 `(classname, name)` 集合差验证「**无测试消失**」：与本轮开工前基线（777 项）比对，
消失 = **0**，新增 = **44**（P2 28 项 + P3 13 项 + regression 守卫 3 项）。

真实 OOS 端到端实测（`BTC/USDT:USDT` / `1h`）：10,248 bar，观测区间
`[2025-07-01, 2026-08-31T23:00)` 正确落在 locked OOS 声明区间内；第二次同 `experiment_id`
消费被 `EvaluationAlreadyPerformed` 拒绝；台账只记 1 条。

> 说明：E2E 中 `evaluation_status = INSUFFICIENT_DATA` 是**正确行为** —— P3 第一版用
> 「买入并持有 close」作占位权益路径，无逐笔成交，故 trade-based 指标如实报
> `INSUFFICIENT_DATA`（**不是**伪造 0）。接入真实回测权益后即消失。

---

## 三、已知限制（第一版，如实登记）

1. **IR-12 修复是行为变更**：此前被放行的退化区间现在被拒绝。已登记在 P5 清单的 reason 中。
2. **`is_validate_completed` 由调用方自报** —— IR-10 缺口（`IS_Validate` 未锁定）**未修**，
   P3 如实暴露该参数，不假装已解决。
3. **P3 的权益是代理**：不跑回测，用 `close/close[0] * capital` 占位。接真实策略时需传入真实 `equity`。
4. **P2 多项为近似/代理**：`exposure`（非零收益占比）、`leverage`（幅度代理）均带 `caveat`；
   `P2_METRIC_METADATA` 显式标记 `metadata_complete=False`，未达协议 §6.5 完备度。
5. **`risk_verdict` 阈值（0.05 / 0.5）未经项目批准**，标记 `UNRATIFIED`，仅作提示。
6. **DSR 仍未接线**，`statistical.dsr_status = NOT_PERFORMED`（`N` 口径待裁定）。
7. **UD-2（`quant-protocol.md` 双拷贝删除）按任务书搁置**，未处理、不阻塞。
8. **P2 的 `exposure` 未接 `trades`**：当前契约无「持仓时间」列，故退化为收益近似
   （已在 caveat 与 metadata 中写明）。

---

## 四、涉及文件

**改动（既有）**
- `scripts/quantlab/access.py` — IR-12 修复 + 豁免收紧
- `scripts/quantlab/utils.py` — `slice_range` 补门前 `validate()`
- `scripts/quantlab/evaluation/__init__.py` — 导出 `risk` / `oos`
- `tests/unit/test_phase2_canonical_protocol.py` — 2 条冻结断言翻转
- `tests/integration/test_vbt_reconciliation.py` — 导出面清单追加
- `tests/regression/test_wfo_regression.py` — P5 守卫链
- `knowledge/phase2-canonical-protocol.md` — v1.0.1 → v1.0.2

**新增**
- `scripts/quantlab/evaluation/risk.py`（P2）
- `scripts/quantlab/evaluation/oos.py`（P3）
- `tests/unit/test_ir12_range_and_exemption.py`（14 项）
- `tests/unit/test_p2_risk_aggregation.py`（28 项）
- `tests/unit/test_p3_true_oos.py`（13 项）
- `reports/phase2-p5-changed-files.json`（P5 变更清单）
- `reports/phase2-p5-delivery-notes.md`（本文件）

---

## 五、下一步（未授权，未动手）

按协议收口顺序，**DSR 必须最后**（`N` 语义未裁定）。当前阻塞项：

- **UD-3 / D2 Trial definition** 未裁定 → `counts_toward_dsr_n` 无法落地 → DSR 不可接线；
- **IR-10**（`IS_Validate` 未锁定）→ P3 的 `is_validate_completed` 仍靠自报；
- **P2 元数据完备度**（§6.5）→ 第一版显式自认未达；
- **P3 需接真实回测权益**（当前为 close 占位）。

以上均**需用户裁定/授权**后才动。

1. **IR-12 修复是行为变更**：此前被放行的退化区间现在被拒绝。已登记在 P5 清单的 reason 中。
2. **`is_validate_completed` 由调用方自报** —— 即 IR-10 缺口（`IS_Validate` 未锁定）**未修**，
   P3 如实暴露该参数，不假装已解决。
3. **P3 的权益是代理**：不跑回测，用 `close/close[0] * capital` 占位。接真实策略时需传入真实 `equity`。
4. **P2 多项为近似/代理**：`exposure`（非零收益占比）、`leverage`（幅度代理）均带 `caveat`；
   `P2_METRIC_METADATA` 显式标记 `metadata_complete=False`，未达协议 §6.5 完备度。
5. **`risk_verdict` 阈值（0.05 / 0.5）未经项目批准**，标记 `UNRATIFIED`，仅作提示。
6. **DSR 仍未接线**，`statistical.dsr_status = NOT_PERFORMED`（`N` 口径待裁定）。
7. **UD-2（`quant-protocol.md` 双拷贝删除）按任务书搁置**，未处理、不阻塞。
8. **P2 的 `exposure` 未接 `trades`**：当前契约无「持仓时间」列，故退化为收益近似
   （已在 caveat 与 metadata 中写明）。
