# Phase 2 · P13 — 横截面基础设施轮 交付报告

> **轮次性质**：**纯基础设施轮**。不含任何策略逻辑、无 IS_Train 迭代、无 `record_trial`、
> 不开新协议裁定、不处理资金费率成本模型。
> **授权原文**：*「授权:横截面基础设施——数据下载 + 三处架构改造 + 台账 schema 补丁 …… 只解决
> 『能不能装下横截面』这个纯基础设施问题」*。
> **生成时间**：2026-09-26 · **协议版本**：`1.0.6` → **`1.0.7`**（PATCH）

---

## 0. 结论先行

| 交付项 | 状态 | 关键结果 |
|---|---|---|
| ① 下载数据（40 标的 × 1h） | ✅ 完成 | 40/40 标的，958,566 行，全覆盖三段，审计 **876 PASS / 4 WARN / 0 FAIL** |
| ② `split_config.yaml` pairs 列表化 | ✅ 完成 | 硬编码单标的 → `list`，并新增 `universe_ref` 指向 `configs/universe.yaml` |
| ③ `segment_manifest.json` 多标的化 | ✅ 完成 | schema **2.0**，段级字段逐字节保留，**兼容读旧版**（`legacy/` 快照） |
| ④ `oos.py` / `is_validate.py` 篮子签名 | ✅ 完成 | `symbol: str` → `str \| list[str]`；组合权益在**调用方**坍缩 |
| ⑤ `trial_ledger.tsv` schema 补丁 | ✅ 完成 | `TRIAL-LEDGER-1.1.0`(38) → **`1.2.0`(47)**，additive，旧 2 条记录仍可读 |
| 测试 | ✅ 全绿 | **1004 例 / 1002 passed / 0 failed / 0 errors / 2 skipped** |
| 新发现缺陷 | 2 项 | **P13-D1**（已修）/ **P13-D2**（已修） |

**一句话**：横截面**现在装得下了**。取数/编排层全部支持一篮子标的，数学层（`metrics.py`/`contracts.py`）
未动一行 —— 因为多空组合权益本就可坍缩成**一条 `pd.Series`**，指标引擎与标的数**无关**。

---

## 1. 下载了多少标的 & 实际覆盖情况

### 1.1 Universe 规则（写进配置，非脚本硬编码）

规则落在 **`configs/universe.yaml`**（由 `scripts/resolve_universe.py --write` 确定性生成），
**不是脚本里的临时逻辑**：

```yaml
rule:
  quoteAsset: "USDT"          # 统一计价
  contractType: "PERPETUAL"   # 永续，与现有一致
  status: "TRADING"
  underlyingType: "COIN"      # ← 排除 XAU(黄金)/SOXL(杠杆ETF)/CL(原油) 等 TradFi，否则机制假设失效
  onboardDate_max: "2024-01-01"   # <= 该日（含）⇒ 保证 IS_Train 全段覆盖
  ranking_metric: "quoteVolume24h"
  ranking_order: "desc"
  top_n: 40
```

### 1.2 解析漏斗（可复现，全部来自 Binance public API 元数据）

| 过滤阶段 | 合约数 |
|---|---|
| `exchangeInfo` 全部合约 | 907 |
| ∧ `PERPETUAL` ∧ `USDT` ∧ `TRADING` | 527 |
| ∧ `underlyingType == "COIN"` | 525 |
| ∧ `onboardDate <= 2024-01-01` | 170 |
| ∧ 有 24h quoteVolume → 按成交额**降序取前 40** | **40** |

> **`underlyingType == "COIN"` 是硬条件**：实测 24h 成交额 Top10 中混入 `XAUUSDT`（黄金）、
> `SOXLUSDT`（3 倍杠杆 ETF）、`CLUSDT`（原油）。漏掉这一步会把商品/股票混进「币种相对强弱」。
> ⇒ 漏斗第 3 层剔除了 2 个非币标的（527 → 525）。

### 1.3 实际覆盖情况（实测，非推断）

| 指标 | 实测值 |
|---|---|
| 标的数 | **40**（含 BTC/ETH/SOL/ZEC/XRP/NEAR/DOGE/… /1000BONK） |
| 周期 | 1h |
| 索引范围 | 全部标的 `2024-01-01 00:00` 起，至 `2026-09-25 11:00~12:00` |
| 每标的 bar 数 | **23,964 ~ 23,965** |
| 总行数 | **958,566** |
| 总字节 | 33,349,704（≈ 32 MB） |
| 索引唯一 / 单调递增 | **全部 True** |
| `data_version` | `047ebd1dd2bcf28c81df07b55babcfe83d33de4f593ae0c89e91cc78f3df0db8` |
| `config_hash` | `eb86066abfd5b6ac255f4ad8e3725e9cfee725e90b0fef511a6a086bb376c6b9` |

### 1.4 三段覆盖（segment_manifest 2.0 断言）

| 段 | 范围 | 每标的 bars | `bars_total`(40 标的) | `all_complete` |
|---|---|---|---|---|
| `IS_Train` | `[2024-01-01, 2025-03-31)` | 10,920 | 436,800 | ✅ True |
| `IS_Validate` | `[2025-04-01, 2025-06-30)` | 2,160 | 86,400 | ✅ True |
| `OOS`(TRUE_OOS) | `[2025-07-01, 2026-09-01)` | 10,248 | 409,920 | ✅ True |

- `symbols_present = 40`、`symbols_missing = 0`，三段一致。
- 段内 `bars_min == bars_max`（无标的掉队），`first_bar_earliest`/`last_bar_latest` 与声明区间吻合。
- **审计**：`reports/audit_report_universe.json` — 每文件 22 项检查 × 40 = 880 → **876 PASS / 4 WARN / 0 FAIL / 0 SKIP**。
  4 个 WARN 为「数据段末端未对齐当前时刻」（下载快照时间差，非数据缺陷）。

### 1.5 RAW 唯一事实来源未被破坏

- 下载只走 **`scripts/download_data.py`**（增量写 `data/raw/binance/futures/`）。
- `manifest_universe.json` 断言 `file_count=40`、`missing_count=0`、每文件 `data_hash` 唯一 ⇒ **无静默覆盖**。
- **数据资产分区清晰**：旧的 `data/manifests/manifest.json` 仍只登记 **8 个 BTC/ETH parquet**，
  `data_version` 仍为 `c20c4abc…`（未被 40 标的污染）；**40 标的清单落在独立的 `manifest_universe.json`**（`data_version=047ebd1d…`）。
  两者**互不覆盖**。
- ⚠️ **但 `manifest.json` 已发生一次不可逆的字节变更**（诚实登记，见 §6.1）：
  首次实现时旧逻辑曾用 `--universe` **直接覆盖**该文件；其后改为写独立路径。
  原始字节**不可恢复**（全仓无字节级一致副本），P13 清单 `sha256_before` 来自 Phase-1 基线、
  `sha256_after` 为「恢复为归档副本后」的字节哈希。该文件是**可再生状态**（由 8 个 parquet 内容哈希决定），
  `data_version` 语义未失效 —— 已登记为 `regenerated_evidence`，并将在守卫中改为**语义断言**（`data_version` 必须等于归档值）。

---

## 2. 三处架构改动分别怎么做的

### 2.1 `configs/split_config.yaml`：pairs 从硬编码单标的 → 支持列表

| 项 | 变更前 | 变更后 |
|---|---|---|
| `data_source.pairs` | `["BTC/USDT:USDT"]`（硬编码，仅一行） | **`list`**（YAML 列表，可含 N 个标的） |
| universe 引用 | 无 | 新增 `universe_ref: "configs/universe.yaml"` |

- 配置仍以**列表**形态读取，`utils.load_yaml()` 解析后 `pairs` 为 `list` 类型（测试断言类型，不硬断言长度）。
- 全 40 标的同步到 `pairs` 为**可选的 `--sync-split`** 操作（`build_segment_manifests.py` 提供），
  本轮**未强制写入 40 行** —— 保持「配置即规则、产物可复现」的边界。
- **兼容性**：`pairs` 单元素列表与历史单标的行为**逐位一致**（见 §4 单标的回归断言）。

### 2.2 `segment_manifest.json`：单标的 → 多标的（本轮唯一真正的数据结构变更）

**问题**：旧结构里 `raw_file` / `bars` / `row_start` / `row_end` **都是标量**。
`split_engine.py` 主循环虽遍历多标的，但落盘时**后一个标的会覆盖前一个**（或只写第一个）——
这是**静默覆盖风险**。

**改造**（`scripts/build_segment_manifests.py`）：

```jsonc
{
  "schema_version": "2.0",
  "segment": "is_train",
  // …段级字段（range / duration_days / boundary_rule / timeframe / lock …）逐字节保留…
  "symbol_count": 40,
  "symbols_present": 40,
  "symbols_missing": 0,
  "symbols": [                    // ← 多标的列表（与 manifest.json 形态对齐）
    {"symbol": "BTC/USDT:USDT", "timeframe": "1h", "raw_file": "…",
     "exists": true, "raw_total_rows": 23964,
     "bars": 10920, "row_start": 0, "row_end": 10919,
     "first_bar": "2024-01-01T00:00:00+00:00", "last_bar": "2025-03-30T…"}
    // …× 40
  ],
  "symbols_summary": {"bars_min": 10920, "bars_max": 10920, "bars_total": 436800,
                      "first_bar_earliest": "…", "last_bar_latest": "…", "all_complete": true},
  "legacy_scalar_mirror_of": "BTC/USDT:USDT",   // ← 明确标注标量字段镜像的是哪个标的
  // 向下兼容：保留旧标量字段（镜像 BTC），旧读取器仍能跑
  "raw_file": "…BTC_USDT_USDT-1h-futures.parquet",
  "raw_total_rows": 23964, "bars": 10920, "row_start": 0, "row_end": 10919,
  "data_version": "…", "read_allowed_research_phase": true, "lock": null
}
```

**新旧兼容设计**（授权明确要求想清楚）：

1. **段级字段逐字节保留** —— 所有非标的相关的声明字段（`range`/`boundary_rule`/`lock`/`data_version` …）
   与旧版**完全一致**，不因 schema 升级而漂移。
2. **旧标量字段保留并加显式镜像标注** —— `raw_file`/`bars`/`row_start`/`row_end` 仍在，
   但新增 `legacy_scalar_mirror_of: "BTC/USDT:USDT"` **声明它们镜像的是哪个标的**，
   **杜绝「以为是全体、其实是单标的」的误读**。
3. **旧版读取能力保留 + 原始字节存档** —— `governance.read_segment_manifest()` 对**无 `symbols` 键的旧版**
   仍可读取（走单标的路径）；`data/processed/*/segment_manifest.json` 的**旧版原始字节存档在
   `reports/phase2-p13-segment-manifest/legacy/{IS_Train,IS_Validate,OOS}.segment_manifest.json`**
   （22 键、无 `schema_version`、含标量 `raw_file`），供回归对照。
   ⚠️ 这三个文件的 P13 变更属**首次纳入守卫**（Phase-1 存在但从未被任何守卫清单覆盖），
   `sha256_before` **留空**（旧端点已由本轮覆盖，原字节见 `legacy/`）。
4. **半开区间语义不变**：`row_end` 仍是 **INCLUSIVE**，`row_end - row_start + 1 == bars`（10919-0+1=10920 ✅）。

### 2.3 `oos.py` / `is_validate.py`：`symbol: str` → 一篮子标的

三个新增/改造的原语（落在 **`evaluation/governance.py`**，两个入口共用，避免语义漂移）：

| 原语 | 作用 |
|---|---|
| `normalize_symbols(symbol)` | `str→[str]`、`list/tuple→逐项 str 化`；**空结果 / 非法类型抛 `EvaluationInputError`**（不猜标的、不静默退化成空篮子）；**保留顺序**（横截面分组/排序依赖稳定顺序）。**不做去重**。 |
| `load_segment_basket(symbols, tf, cfg, segment, …)` | 逐标的过**同一道门** `load_segment_series`（不引入第二条旁路）；`require_aligned=True` 时强制**所有标的索引逐位相同**，否则抛 `BasketAlignmentError`。`ledger` 只对**第一个**标的透传一次（G7「一次评估留一条痕」，避免多标的循环重复登记）。 |
| `basket_reference_close(basket)` | 由一篮子 close 计算参照序列（用于权益归一化的基准）。 |

**签名扩展**：
- `oos.evaluate_true_oos` / `_normalize_symbols`（`oos.py:507`）接受 `"str \| list[str] \| tuple[str, ...]"`。
- `is_validate.run_is_validate` 同理（复用 `governance.normalize_symbols`）。

**权益曲线如何坍缩（关键设计抉择）**：
- **组合权益在调用方计算**（`equity=` 形参注入），**不在 `governance` 里做组合**。
  `load_segment_basket` 只负责「安全取出一篮子 close 并强制栅格一致」。
- 因为 **`metrics.py` / `contracts.py` 与标的数无关** —— 它们只吃一条 `pd.Series`
  （组合权益 / 组合收益）。多空组合正好坍缩成**一条曲线** ⇒ **数学层零改动**。
- **`oos.py`/`is_validate.py` 两个入口的 `_resolve_equity` 逻辑与单标的一致**（`derive_returns_from_equity`
  仍在 `_resolve_equity` 之后调用，P11-D1 修复的语义顺序未变）。
- **`IS_VALIDATE_PASSED` 判定不变**：仍是纯流程三条件（未报错 / 未跳过应覆盖段 / `n_observations == 声明 bar 数`），
  **与标的数无关**，也未因横截面而引入任何阈值。

**异常层级**：`BasketAlignmentError ⊂ EvaluationInputError ⊂ ValueError`；`normalize_symbols` 抛父类 `EvaluationInputError`。

---

## 3. 台账 schema 补丁：具体字段（解 P11-D2 / P11-D3）

### 3.1 版本与规模

| 项 | 变更前 | 变更后 |
|---|---|---|
| schema 版本 | `TRIAL-LEDGER-1.1.0` | **`TRIAL-LEDGER-1.2.0`** |
| 列数 | 38 | **47**（+9） |
| 变更性质 | — | **additive / 版本化 / 向后兼容**（旧 38 列为新列的前缀） |

### 3.2 新增 9 列

| # | 列名 | 类型 | 用途 |
|---|---|---|---|
| 38 | `params_json` | str | **通用参数原文槽**（任意 JSON）—— 解 **P11-D3**（不再被迫把参数塞进 `fast_window`/`slow_window`） |
| 39 | `params_json_hash` | str | `sha256(canonical_json(params_json))` —— 与 `param_hash` 一致（见下 fail-closed 锚） |
| 40 | `ranking_window` | int | 横截面**排序窗口** |
| 41 | `n_quantiles` | int | 横截面**分组数**（多空组数） |
| 42 | `rebalance_frequency` | str/int | **调仓频率** |
| 43 | `universe_ref` | str | universe **定义引用**（如 `configs/universe.yaml`） |
| 44 | `universe_hash` | str | universe 定义**哈希**（可复现锚点） |
| 45 | `universe_size` | int | universe 标的数 |
| 46 | `weighting` | str | 权重方案（如 `equal` / `vol_scaled`） |

### 3.3 一致性强约束（`TrialRecord.__post_init__`，fail-closed）

```python
if self.params_json:
    canonical = param_hash(json.loads(self.params_json))
    if self.params_json_hash is None:
        object.__setattr__(self, "params_json_hash", canonical)   # 自动回填
    elif self.params_json_hash != canonical:
        raise ValueError(...)                                     # 指纹不符 → 拒绝
    if self.param_hash is not None and self.param_hash != canonical:
        raise ValueError(...)                                     # 与旧 param_hash 不符 → 拒绝
```

⇒ **`params_json` / `params_json_hash` / `param_hash` 三者不得互相矛盾**：任一不一致直接抛错，
不写半真半假的记录。这从结构上**杜绝 P11-D2 类「字面误解参数」（MR 曾把 `window` 塞进 `fast_window`）**。

### 3.4 向后兼容验证

- 既有 `experiments/trial_ledger.tsv` 的 **2 条历史记录仍可正常加载**（缺列按空串/UNKNOWN 处理）。
- 旧 38 列为新 47 列的**前缀**，列序不变 ⇒ 依赖列位置的旧代码不受影响。
- **`dsr_n` 仍为 2**（P13 未 `record_trial`、未增 `N`）—— 本补丁只**扩容量**，不改计数语义。

---

## 4. 测试结果

### 4.1 全量套件

```
1004 tests  /  1002 passed  /  0 failed  /  0 errors  /  2 skipped
```

（`--junitxml` 解析；PTY 摘要被吞，按 XML 为准）

### 4.2 相对基线（P12 = 959 例）

| 模块 | P12 | P13 | 增量 |
|---|---|---|---|
| `tests/unit/test_p13_cross_sectional_infrastructure.py` | 0 | **34** | +34（P13 模块） |
| `tests/regression/test_wfo_regression.py`（守卫） | 78 | **89** | +11（含 4 项 P13 守卫） |
| 其余 | 881 | 881 | 0 |
| **合计** | **959** | **1004** | **+45** |

**「无测试消失」核验**：按 `(classname, name)` **集合差**核对 —— 无任何历史测试消失或改名（P13 均为**新增**）。

### 4.3 P13 模块测试覆盖（34 例，全绿）

覆盖 5 项基础设施改动 + 反向断言：
- universe 规则字段（`ranking_metric == "quoteVolume24h"`）、漏斗计数、40 标的、`raw_file` 唯一性。
- `split_config.pairs` 为 `list` 类型 + `universe_ref` 指向存在文件。
- `segment_manifest` schema 2.0：`row_end - row_start + 1 == bars`（**INCLUSIVE**）、`symbols_summary.bars_total`、
  `legacy_scalar_mirror_of`、旧版可读。
- `oos`/`is_validate` 篮子签名：`normalize_symbols` 不猜标的 / 不去重 / 空篮子抛 `EvaluationInputError`；
  `BasketAlignmentError` 继承链。
- 台账 1.2.0：47 列、旧 38 列前缀、`params_json` 一致性锚、横截面 7 列。
- **反向断言**：**未新增策略模块**、**未 `record_trial`**、`dsr_n` 未变。

### 4.4 P13 守卫测试（4 例，全绿）

- `test_phase2_p13_manifest_is_wellformed` —— 清单结构合法。
- `test_phase2_p13_does_not_modify_previous_ledgers` —— 不改前序台账。
- `test_phase2_p13_registers_no_new_trial_and_keeps_dsr_n` —— 无新 trial / `dsr_n` 保持 2。
- `test_phase2_p13_records_protocol_patch_bump` —— 协议 PATCH 版本递增至 `1.0.7`。

### 4.5 单标的回归（关键：改造不改变单标的行为）

`test_single_symbol_refactor_is_bit_identical` 断言：
```
governance.load_segment_series(sym, "1h", cfg, "IS_Train", phase="RESEARCH")
   ==  governance.load_segment_basket([sym], "1h", cfg, "IS_Train", phase="RESEARCH")
```
⇒ **`[sym]` 与 `sym` 逐位一致** —— 篮子化改造对单标的历史行为**零影响**。

---

## 5. 哈希守卫链更新

| 项 | 处理 |
|---|---|
| 链条扩展 | `phase1_baseline` → `phase15` → `phase2-p4-baseline` → `…p12` → **`phase2-p13-changed-files.json`**（新端点） |
| 优先级 | **P13 > P12 > P11 > … > P4 > P15** |
| `successor13` 块 | 在更早各 declared-changes 测试（P4–P12）的 `changed` 与 `added` **两循环**插入，避免授权改动被误判漂移 |
| 自指文件 | `tests/regression/test_wfo_regression.py` 自身：`sha256_before/after = null` + `baseline_note` 含「自指」（不动点问题，8 轮不收敛） |
| 数据重新生成 | `manifest.json` / `data_version` 变更按 `regenerated_evidence` **显式声明**放行（非静默漂移） |
| 协议版本 bump | `policy_version_bump`: `1.0.6 → 1.0.7`，PATCH |

**P13 清单规模**：`changed` **17** 项 + `added` **6** 项。

<details><summary>changed (17)</summary>

`configs/split_config.yaml`、`scripts/quantlab/utils.py`、`scripts/download_data.py`、
`scripts/audit_data.py`、`scripts/build_manifest.py`、`scripts/quantlab/evaluation/governance.py`、
`scripts/quantlab/trials.py`、`scripts/quantlab/evaluation/oos.py`、
`scripts/quantlab/evaluation/is_validate.py`、`data/manifests/manifest.json`、
`data/processed/{IS_Train,IS_Validate,OOS}/segment_manifest.json`、
`tests/regression/test_wfo_regression.py`、`tests/unit/test_phase2_canonical_protocol.py`、
`tests/acceptance/test_acceptance_criteria.py`、`knowledge/phase2-canonical-protocol.md`
</details>

<details><summary>added (6)</summary>

`scripts/resolve_universe.py`、`scripts/build_segment_manifests.py`、`configs/universe.yaml`、
`data/manifests/manifest_universe.json`、`reports/audit_report_universe.json`、
`tests/unit/test_p13_cross_sectional_infrastructure.py`
</details>

---

## 6. 有没有新发现的缺陷

### 6.1 P13-D1 —— `build_manifest.py --universe` 曾静默覆盖 `manifest.json`（**已改逻辑，字节不可恢复**）

| 项 | 内容 |
|---|---|
| **现象** | 首次实现时 `build_manifest.py --universe` 按 `config.yaml#symbols` 迭代并**直接覆盖**了 `data/manifests/manifest.json`（原本只登记 8 个 BTC/ETH parquet）。 |
| **危害** | 「存在」≠「已登记」：40 标的下载后若不登记，下游按 manifest 取数会**漏掉 32 个标的**且无报错；同时旧的 8 文件清单被覆盖。 |
| **修复** | ① `build_manifest.py` 改为写**独立路径** `manifest_universe.json`（40 标的），**不再覆盖** `manifest.json`；② `manifest.json` **恢复为归档副本**的字节（`data_version` 仍 `c20c4abc…`）。 |
| **未闭环部分（诚实登记）** | Phase-1 端点 `manifest.json` 的**原始字节在本轮丢失**，全仓无字节级一致副本（`reports/acceptance_round2/PART3_manifest.json` 是同内容但重新序列化的副本，非字节一致）。`sha256_before` 取自 Phase-1 基线，`sha256_after` 取自恢复后的字节。 |
| **验证** | `manifest_universe.json`：`file_count=40`、`total_rows=958566`、`missing_count=0`；`manifest.json`：`file_count=8`、`data_version=c20c4abc…` 未变。 |

### 6.2 P13-D2 —— `basket_reference_close()` 违反 Q5 no-silent-NaN（**已修**）

| 项 | 内容 |
|---|---|
| **现象** | 由 `tests/unit/test_phase2_canonical_protocol.py::test_no_silent_nan_contract` **静态扫描捕获**：新写的 `basket_reference_close()` 用 `float("nan")` 作默认值/兜底。 |
| **危害** | 违反项目铁律「**`np.nan*` 家族 = 静默忽略非有限值**」—— NaN 会静默传染进归一化基准，产出「看似正常实则有毒」的权益曲线。 |
| **修复** | 改为 **fail-closed**：空序列 → 抛 `BasketAlignmentError`；基准非有限（`not math.isfinite(base)`）或 `base == 0` → 抛 `BasketAlignmentError`。新增 `import math`。 |
| **性质** | 这是**写测试过程中才暴露的**缺陷（既非「已知问题加测试」，而是测试作为发现工具）。**修复 ≠ 新裁定**，仅随 P13 一并修正，不单独 bump 协议。 |

### 6.3 沿用登记（未在 P13 处理，非本轮范围）

- 资金费率成本模型**仍缺**（授权明确不做，仅确认 Binance 可拿历史 funding rate，回溯至 2019-09-10，8h 结算，`limit` 上限 1000）。
- Ledger 仍**无 schema 迁移器**（P10-D1）；本轮为 **additive** 变更，不触发破坏性迁移需求。
- `slippage` 在本版本 VBT **无效**（历史已知，沿用）。

---

## 7. 明确未做（授权边界）

| 项 | 状态 |
|---|---|
| 横截面策略逻辑 | ❌ 未写（授权明确禁止） |
| IS_Train 迭代 | ❌ 未做 |
| 任何 `record_trial` / 迭代轮 | ❌ 未做（`dsr_n` 仍 2） |
| 资金费率成本模型 | ❌ 未实现（仅审计可用性） |
| 新协议裁定 | ❌ 未开（仅 PATCH bump 至 `1.0.7` + 一句话说明） |

**协议 PATCH 内容（`1.0.7`）**：横截面基础设施引入「多标的段读取」与「segment_manifest schema 2.0」，
需一句话说明其语义边界 —— **组合权益坍缩在调用方、数学层不变、段级声明语义不变**，
并同步 §20.2 字段表（通用参数槽 + 横截面参数列）。**无新裁定**（不改判定逻辑/阈值/公式）。

---

## 8. 附录：本轮产出物清单

| 文件 | 类型 | 说明 |
|---|---|---|
| `configs/universe.yaml` | 新增 | Universe 规则（权威）+ 40 标的确定性产物 |
| `scripts/resolve_universe.py` | 新增 | Universe 解析器（`--write` 生成配置） |
| `scripts/build_segment_manifests.py` | 新增 | segment_manifest schema 2.0 生成器 |
| `data/manifests/manifest_universe.json` | 新增 | 40 标的清单 |
| `reports/audit_report_universe.json` | 新增 | 审计报告（876 PASS / 4 WARN / 0 FAIL） |
| `reports/phase2-p13-changed-files.json` | 新增 | 哈希守卫清单（17 changed + 6 added） |
| `reports/phase2-p13-universe-data-audit.md` | 新增 | 数据层多标的能力审计（第零步） |
| `reports/phase2-p13-funding-rate-recon.md` | 新增 | 资金费率可用性侦察（授权 B，仅侦察） |
| `reports/phase2-p13-segment-manifest/legacy/` | 新增 | 旧版 segment_manifest 快照存档 |
| `tests/unit/test_p13_cross_sectional_infrastructure.py` | 新增 | P13 模块测试（34 例） |
| `tests/regression/test_wfo_regression.py` | 修改 | 守卫链扩展至 P13（89 例） |
