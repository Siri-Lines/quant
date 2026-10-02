# Phase 2 · P13 — 授权 A 第零步：数据层多标的能力审计（只读）

> **结论先行**：**目前没有一篮子币的数据。** 数据层现有 **2 个标的（BTC / ETH）** × 4 周期 = 8 个 parquet。
> 横截面（Cross-Sectional）授权 **在第零步即被阻塞** —— 不是「能不能做」的问题，是**数据不存在**。
> 好消息：**数据源完全可用且零新依赖**（Binance 公共 REST 已连通，下载器本就是多标的循环），
> 因此这不是「无法完成」，而是「需要一次显式的数据下载授权 + 一处结构性改造」。

---

## 1. 数据层现状（实测，非推断）

### 1.1 现有资产

```
data/raw/binance/futures/
  BTC_USDT_USDT-{15m,1h,4h,1d}-futures.parquet
  ETH_USDT_USDT-{15m,1h,4h,1d}-futures.parquet
```

| 指标 | 实测值 |
|---|---|
| 标的数 | **2**（BTC/USDT:USDT、ETH/USDT:USDT） |
| 周期数 | 4（15m / 1h / 4h / 1d） |
| 文件数 | **8** |
| 索引范围 | **2024-01-01 00:00 → 2026-09-22 09:00**（两标的完全一致） |
| 1h bar 数 | 23890 / 标的 |
| 列 | `[date, open, high, low, close, volume]`（freqtrade 布局） |

`data/manifests/manifest.json`：`summary.file_count=8`、`data_version=c20c4abc…`、
每文件记 `data_hash / start / end / row_count / freq_inferred`。

**⇒ 一篮子币的历史 OHLCV：不存在。** 按授权第零步要求，「不许编造或模拟数据来凑」——
本审计**不下载、不生成任何数据**，只报告缺口。

### 1.2 缺什么（精确清单）

| 缺口 | 现状 | 横截面所需 |
|---|---|---|
| 标的广度 | 2 个 | 建议 **20–50 个**（太少则横截面排序无统计意义） |
| 统一时间轴 | 2 标的日期一致（巧合） | 需 N 标的**共同的 bar 网格**（缺失 bar 要显式处理） |
| 标的元数据 | 无 | 需要 universe 选币所需的 `onboardDate` / `underlyingType` / 成交额排序 |
| 段清单 | 单标的（见 §3） | 需多标的（universe 级） |

### 1.3 需要接什么数据源（已实测可用）

**无需新数据源、无需新依赖。** 现有 `scripts/download_data.py` 直连 Binance USDT-M 永续公共 REST：

| 端点 | 用途 | 本审计实测 |
|---|---|---|
| `GET /fapi/v1/exchangeInfo` | 标的清单 + 元数据 | ✅ 200，返回 **527** 个 PERPETUAL+USDT+TRADING 合约 |
| `GET /fapi/v1/klines` | 历史 OHLCV | ✅ 200，`ADA/DOGE/LINK/SOL` 首 bar 均为 `2024-01-01 00:00:00+00:00` |
| `GET /fapi/v1/ticker/24hr` | 成交额排序 | ✅ 200，可作 universe 排序依据 |

> 网络连通性照 `download_data.py` 的做法复现：**只删** `http(s)_proxy`/`all_proxy`，设 `no_proxy=""`（**不设** `NO_PROXY=*`）。
> 实测 `fapi.binance.com` **直连 200**。

---

## 2. 关键发现：现有链路的多标的能力盘点

这是本次审计最有价值的部分 —— 决定「改造工作量」的**不是下载**，而是**下游是否假设单标的**。

| 模块 | 多标的能力 | 证据 | 结论 |
|---|---|---|---|
| `download_data.py` | ✅ **已支持** | `--symbols nargs="*"`；`for symbol in symbols` 循环；`expected_files = len(symbols)*len(timeframes)` | **零改造**，只需加符号 |
| `data/config.yaml` | ✅ 配置驱动 | `symbols:` 为列表，`include_inactive_pairs: true` | **零改造**，只需加条目 |
| `build_manifest.py` | ✅ 已支持 | manifest `files[]` 按 `symbol × timeframe` 逐条 | **零改造** |
| `split_engine.py` | ⚠️ **半支持** | 主循环 `iter_symbol_timeframe` 遍历多标的，但段产出为**单标的台账** | **需改造**（见 §3） |
| `configs/split_config.yaml` | ❌ **硬编码单标的** | `pairs: ["BTC/USDT:USDT"]` —— 只有一行 | **需改造** |
| `data/processed/*/segment_manifest.json` | ❌ **单标的** | `raw_file` 指向单个 parquet、`bars`/`row_start`/`row_end` 为标量 | **需改造** |
| `evaluation/oos.py` | ❌ **单标的签名** | `evaluate_true_oos(symbol: str, timeframe: str, ...)` | **需改造** |
| `evaluation/is_validate.py` | ❌ **单标的签名** | `run_is_validate(symbol: str, ...)` | **需改造** |
| `evaluation/contracts.py` | ✅ **标量无关** | `equity`/`returns` 均为 `pd.Series`，与标的数无关 | **零改造**（权益即组合权益） |
| `evaluation/metrics.py` | ✅ **标量无关** | 只吃 `Series`，永不 import vectorbt | **零改造** |
| `experiments/trial_ledger.tsv` | ❌ **参数槽不适配** | 只有 `fast_window`/`slow_window` 两槽（38 列） | **需改造**（见 §4） |

**核心洞察**：**指标引擎（`metrics.py`/`contracts.py`）本身与标的数无关** —— 它只关心「一条权益曲线 + 一条收益序列」。
横截面的多空组合正好可以坍缩成**一条组合权益曲线**。所以真正的改造集中在**取数与编排层**（`split_config` → `split_engine` → `oos`/`is_validate` 签名），而非数学层。

---

## 3. 段清单 / 切分层的单标的假设（实测）

`data/processed/IS_Train/segment_manifest.json` 实测内容：

```json
{
  "segment": "is_train",
  "raw_file": "…\\BTC_USDT_USDT-1h-futures.parquet",   // ← 单个文件
  "raw_total_rows": null,
  "row_start": 0, "row_end": 10919,                     // ← 标量区间
  "bars": 10920,
  "data_version": "c20c4abc…"
}
```

而 `split_engine.py` 主循环确实会遍历多标的、把每个标的的结果 `append` 进 `files_plan`（列表），
但**落盘的段清单是单标的形状**（`bars`、`raw_file` 都是标量）。⇒ 多标的时**后一个标的会覆盖前一个**（或只写第一个）。
这是**静默覆盖风险**，须在改造时显式处理（改为 `files[]` 列表，与 `manifest.json` 形态对齐）。

---

## 4. 台账 schema 缺口（直接命中 P11-D2/D3）

`experiments/trial_ledger.tsv` 38 列中的参数槽：

| 列 | 能否表达横截面参数？ |
|---|---|
| `fast_window` / `slow_window` | ❌ 只能表达「双窗口」类策略 |
| `param_hash` | ✅ 可存任意指纹（但**不可反查原文** —— P11-D9） |

横截面策略的参数是**多维**的：排序窗口、多空组数（quantile 数）、调仓频率、universe 定义、
多空权重、数据缺失处理……**现有两槽装不下**。

⇒ 这与用户授权第 3 条的**硬性要求**（「每一次尝试都必须 `record_trial` 留痕」）直接冲突：
**若不先扩 schema，agent 迭代的每一轮都无法如实入账** —— 这正是必须补的协议 patch。

---

## 5. 授权 A 的可执行性评估

| 前置条件 | 状态 |
|---|---|
| 数据源可达 | ✅ 可用（零新依赖） |
| 下载器支持多标的 | ✅ 已支持 |
| 指标/契约层与标的数解耦 | ✅ 已解耦 |
| 段清单多标的化 | ❌ 需改造 |
| `oos`/`is_validate` 多标的签名 | ❌ 需改造 |
| 台账参数槽适配横截面 | ❌ 需改造（协议 patch） |
| **一篮子币数据实体存在** | ❌ **不存在（本次硬阻塞）** |

**⇒ 授权 A 现在无法启动。** 必须先获得一次**下载授权**（见 §6 候选 universe），
再完成上述三处改造，才谈得上「在 IS_Train 上自由迭代」。

---

## 6. Universe 候选池（基于 API 元数据，完全可复现）

选币规则可以**只依赖 Binance API 元数据**，无需外部市值源 —— 这满足授权第 2 条「明确、可复现」的要求：

```
候选规则（候选，待用户裁定）：
  1. quoteAsset == "USDT"                    （统一计价）
  2. contractType == "PERPETUAL"             （永续，与现有一致）
  3. status == "TRADING"
  4. underlyingType == "COIN"                ← 排除 XAU(黄金)/SOXL(杠杆ETF)/CL(原油) 等 TradFi
  5. onboardDate <= 2024-01-01               ← 保证 IS_Train 全段覆盖
  6. 按 24h quoteVolume 取前 N（N 待定，建议 30–50）
```

**实测候选池规模：**

| 过滤条件 | 数量 |
|---|---|
| PERPETUAL + USDT + TRADING | 527 |
| 且 `onboardDate <= 2024-01-01` | **171** |
| 且 `underlyingType == "COIN"` | 需再窄化（含少量 INDEX/COMMODITY 需剔除） |

> ⚠️ **必须排除非加密标的**：实测 24h 成交额 Top10 中出现
> `XAUUSDT`(黄金)、`SOXLUSDT`(3倍杠杆 ETF)、`CLUSDT`(原油) ——
> 它们是 Binance 新上的 TradFi 合约（`underlyingType` ∈ {COMMODITY, EQUITY}）。
> 若 universe 规则漏掉这一步，会把商品/股票混进「币种相对强弱」，**机制假设直接失效**。

**171 个满足 onboarding 条件的候选**，从中按成交额取前 N ⇒ 足以支撑 20–50 标的的横截面。

---

## 7. 建议（待用户裁定，本审计不擅自动手）

1. **先裁定 universe 规则 + N**（§6 的 6 条），写进冻结记录（授权第 2 条明确要求「选币规则写进冻结记录」）。
2. **一次显式下载授权**：按裁定后的 universe 下载 1h（可选 4h/1d）历史 OHLCV。
   预估数据量（参照 BTC 1h ≈ 1 MB/标的）：**50 标的 ≈ 50 MB**，下载时间取决于限频，可接受。
3. **改造三处**（§3/§4）+ **一处协议 patch**（台账参数槽，按 patch 版本号）。
4. 之后再启动授权 A 的 `IS_Train` 迭代。

**本审计未做**：未下载任何新数据、未生成任何模拟数据、未改动任何代码或配置、未开新协议裁定。
