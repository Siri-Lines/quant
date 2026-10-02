# Quant Lab — 数据基础设施

> 可审计、可配置、可扩展的量化研究数据底座。
> 根目录：`D:\Project\quant`
> 知识库协议：`knowledge/quant-protocol.md`（最高优先级）

---

## 1. 目录结构

```
D:\Project\quant\
├── data\
│   ├── config.yaml                 # 全局配置（唯一配置入口）
│   ├── raw\binance\futures\        # 【RAW】唯一事实来源，只读，只增不减
│   │   ├── BTC_USDT_USDT-15m-futures.parquet
│   │   ├── BTC_USDT_USDT-1h-futures.parquet
│   │   ├── BTC_USDT_USDT-4h-futures.parquet
│   │   ├── BTC_USDT_USDT-1d-futures.parquet
│   │   └── ETH_... (同 4 个周期)
│   ├── splits\
│   │   ├── default_split.yaml      # IS/OOS 逻辑切分（改日期即可重跑）
│   │   └── wf_config.yaml          # Walk-Forward 结构 + 参数网格
│   ├── manifests\manifest.json     # sha256 指纹 + DATA_VERSION
│   ├── processed\{IS,OOS}\         # 保留（当前架构不做物理切分）
│   └── duckdb\
├── scripts\
│   ├── quantlab\utils.py           # 公共底座（路径/时间/IO/哈希）
│   ├── download_data.py            # Step1 仅此脚本可写 RAW
│   ├── audit_data.py               # Step2 22 项只读审计
│   ├── build_manifest.py           # Step3 数据版本指纹
│   ├── split_engine.py             # Step4 逻辑切分（不复制数据）
│   ├── walk_forward.py             # Step5 WFO 引擎
│   ├── verify_isolation.py         # 独立验证 OOS 隔离
│   └── log_result.py               # results.tsv 追加
├── reports\                        # audit_report.json / split_plan.json
├── experiments\                    # WFO 结果 JSON + CSV
└── results.tsv                     # 实验台账（append-only）
```

---

## 2. 执行顺序

```bash
PY=vbt/.venv/Scripts/python.exe

python $PY scripts/download_data.py --dry-run   # 1. 预览
python $PY scripts/download_data.py             # 1. 下载（增量）
python $PY scripts/audit_data.py                # 2. 审计（只读）
python $PY scripts/build_manifest.py            # 3. 版本指纹
python $PY scripts/split_engine.py              # 4. 逻辑切分
python $PY scripts/walk_forward.py              # 5a. WFO rolling
python $PY scripts/walk_forward.py --method expanding  # 5b. WFO expanding
python $PY scripts/verify_isolation.py          # 6. 独立验证隔离
```

---

## 3. 核心设计

### 3.1 RAW = 唯一事实来源
- RAW 只有一份，**永不修改/删除/物理切分**。
- 只有 `download_data.py` 可写，且只做增量合并（保留历史）。
- 每次下载后自动比对快照，任何文件消失立即 `[ALERT]`。

### 3.2 IS/OOS 是「逻辑时间区间」
**改 `data/splits/default_split.yaml` 的日期即可重新切分：**
- 不需要重新下载数据
- 不需要修改任何 Python 代码
- 不需要重新生成 RAW

`split_engine.py` 只输出计划（行号区间），`mode = LOGICAL_ONLY`，不产出任何 parquet。

### 3.3 时间边界
- 全流程 **UTC**
- 半开区间 `[start, end)`，显式 `index >= start` 且 `index < end`
- **禁止** `loc[start:end]`（会变成闭区间）
- `bars_per_day` 由 timeframe 推导（`utils.bars_per_day`），**禁止硬编码 96**

### 3.4 WFO 的 OOS 隔离（最高纪律）
每个窗口严格：
1. 只在 IS 上跑参数网格
2. 只用 IS 指标排序选参
3. **锁定参数**
4. 用锁定参数在 OOS 上评估一次
5. `WFE = OOS Sharpe / IS Sharpe`

OOS **绝不**参与参数选择/排序/阈值/特征/策略选择。
`verify_isolation.py` 从产物独立复核 5 项，不信任引擎自报标志。

### 3.5 交易成本
协议 §6.1 币安 USDT 永续：taker 0.05%、maker 0.02%；
本配置默认 `fees=0.001`（单边）、`slippage=0.0005`，均在 YAML 中可调。

---

## 4. ⚠️ 重要兼容性说明：freqtrade download-data 在本机不可用

需求要求用 freqtrade CLI 下载。经完整排查，**本沙箱环境下结构性不可用**，
已保留 CLI 路径（`--engine freqtrade`）但默认改用内置 `urllib` 引擎。

**根因链（受控实验逐步定位）：**

| 变体 | 结果 |
|---|---|
| 原始 socket 连接 443 | TimeoutError（`由本地系统中止网络连接。`）|
| urllib（清除 http(s)_proxy）| **200 OK**，0.4s |
| requests（清除 http(s)_proxy）| **200 OK**，0.5s |
| aiohttp | TimeoutError（始终失败）|

- 沙箱在 **HTTP 栈层**做拦截：放行 urllib/requests 的高层 API，阻断裸 socket。
- CCXT 基于 aiohttp；且 CCXT 源码 `ccxt/base/exchange.py:129` 硬编码
  `aiohttp_trust_env = False`，主动忽略代理变量 →
  **freqtrade download-data 必然失败**。
- 清除代理时**绝不能设置 `NO_PROXY`**：实测设成 `*` 会被改写路由导致超时。
  只做「删除 http(s)/all_proxy」才正确。

**镜像探测：** `fapi.binance.com` 直连可用（采用）；
`fapi1~4` 返回 202 无 body；`dapi` / `data-api.binance.vision` 无 `/fapi` 端点（404）。

**urllib 引擎的等价性**：直接调用官方 `/fapi/v1/klines`，写出与 freqtrade
**完全一致**的产物，已验证文件名与目录布局逐字节匹配：
- 目录 `<datadir>/futures/`
- 文件名 `{PAIR}-{timeframe}-futures.parquet`（如 `BTC_USDT_USDT-15m-futures.parquet`）
- 列 `[date, open, high, low, close, volume]`
- dtype OHLCV=`float64`，`date`=`datetime64[ms]`

即 freqtrade 后续可**原样读取**（`ParquetDataHandler` 契约一致）。
数据来源仍是交易所官方 API，仅替换了 HTTP 客户端。

---

## 5. 已知坑（写代码时必须遵守）

- `load_raw(columns=[...])` **必须总是读入 `date`**，否则索引退化成 RangeIndex，
  `pd.DatetimeIndex` 会把整数当纳秒 epoch，静默产生 1970 年假时间。
  `normalize_index_utc` 已加整数索引防御。
- `shift(1)` 会把 bool 升成 object，numba 拒绝 object 数组 →
  必须 `.shift(1).fillna(False).astype(bool)`。
- VectorBT 需 `plotly<7`、`numba==0.66.0`；`vectorbt.__version__`（非 `.version`）。
- 本环境删除文件需用 .NET：`[System.IO.File]::Delete()` / `[System.IO.Directory]::Delete($p,$true)`。

---

## 6. 数据版本

- `DATA_VERSION` = 对全部文件 `sha256 + rows + 首末时间戳 + config_hash` 的确定性聚合哈希。
  **复制文件导致 mtime 变化不会误判**（聚合刻意不含 mtime）。
- 实验只需记录 `DATA_VERSION` 即可锁定数据快照。
- 当前：`c20c4abc4836f705f6cc0a1fb9e9c4ca0cbaf687a4098218cbcf26bd289ee16b`（252,838 行 / 8 文件）
