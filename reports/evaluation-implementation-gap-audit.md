# Evaluation Implementation Gap Audit

- **审计类型**：只读审计（AUDIT ONLY）。未修改任何源码、配置、研究日期、IS/Validation/OOS 边界、
  OOS 锁、策略代码；未创建策略；未运行研究实验；未运行 OOS 选参；未改动 Trial Count；未伪造输出。
- **审计对象**：`D:\Project\quant`
- **审计基准契约**：`knowledge/strategy-evaluation.md`（Evaluation Contract, Status: Mandatory）
  + 父协议 `knowledge/quant-protocol.md`
- **审计时间（UTC）**：2026-09-22
- **报告文件**：`reports/evaluation-implementation-gap-audit.md`

---

## 1. Audit Scope

本审计回答一个问题：

> **对照 Evaluation Contract，当前仓库「今天实际实现了什么」？**

审计方法为**证据优先**：以可执行代码、真实产物（JSON/CSV/TSV）、可复现命令为准。
**不因文档提及即判定为已实现**；**不因协议要求即假定存在**。

审计对象范围：

| 目录 | 是否存在 | 说明 |
|---|---|---|
| `knowledge/` | ✅ | 4 份协议文档（6,883 行）+ `prompt/` 3 份 prompt 模板 |
| `scripts/` | ✅ | 15 个 Python 文件，4,108 行 |
| `configs/` | ✅ | 3 个 YAML |
| `experiments/` | ✅ | 6 个 WFO 产物 |
| `reports/` | ✅ | 审计/迁移/smoke 报告 + 验收材料 |
| `tests/` | ❌ **不存在** | 无任何项目级测试 |
| `data/` | ✅ | RAW + splits + manifests + processed 逻辑清单 |
| `results.tsv` | ✅ | 18 列，6 行（含 EXP-20260922-06-smoke） |
| `README.md` | ✅ | 6,722 字节 |

**未发现** `PROJECT_STATUS` / `CHANGELOG` / `ARCHITECTURE` 文件。

---

## 2. Repository Snapshot

### 2.1 代码资产（LOC）

```
  4108  total
  1218  scripts/walk_forward.py       <- 唯一的回测+WFA引擎
   595  scripts/quantlab/utils.py     <- 公共底座
   563  scripts/download_data.py
   450  scripts/audit_data.py         <- 22 项数据审计
   345  scripts/split_engine.py
   185  scripts/build_manifest.py
   140  scripts/smoke_vbt_backtest.py
   132  scripts/verify_isolation.py   <- 独立 OOS 隔离复核
   124  scripts/log_result.py
    92  scripts/run_freqtrade_smoke.py
    79  scripts/fetch_freqtrade.py
    70  scripts/diskbench.py
    60  scripts/flatten.py
    47  scripts/smoke_vectorbt.py
     8  scripts/quantlab/__init__.py
```

### 2.2 关键结构性事实

**`scripts/` 中不存在任何 evaluation / metrics / robustness / statistical 模块。**
实测：`ls scripts/ | grep -iE "evaluat|metric|monte|robust|dsr|trial"` → **无匹配**。

**唯一的指标计算实现**是 `walk_forward.py:151-199` 的 `run_backtest()`，
返回**仅 5 个字段**：`total_return` / `sharpe` / `max_drawdown` / `trades` / `win_rate`。

**协议要求 15 个绩效指标，代码实现 5 个（其中 4 个可从 VectorBT 直接取）。**

### 2.3 依赖可用性（影响可实施性）

| 库 | 状态 |
|---|---|
| scipy | ✅ 1.18.1 |
| numpy / pandas | ✅ 2.4.6 / 3.0.6 |
| statsmodels | ❌ **MISSING** |
| deflated_sharpe | ❌ **MISSING**（协议 §13.1 明确建议安装） |

---

## 3. Implementation Matrix

| Requirement | Protocol Section | Status | Implementation File | Function / Module | Input | Output | Test Evidence | Evidence File | Missing Elements | Notes |
|---|---|---|---|---|---|---|---|---|---|---|
| Total Return | EVAL §6 | **IMPLEMENTED** | `scripts/walk_forward.py` | `run_backtest` | close/entries/exits/fees/slippage | `total_return` float | 无 | `experiments/walk_forward_rolling.json` → `windows[].is_metrics.total_return` | — | 由 VBT `pf.total_return()` |
| Sharpe | EVAL §8 | **PARTIAL** | `scripts/walk_forward.py` | `run_backtest` | 同上 | `sharpe` float | 无 | 同上 | 无 risk-free rate；无 annualization factor 文档；`annualization_factor` 字段存在但未标注含义 | VBT 内置，年化方式未显式声明 |
| Max Drawdown | EVAL §10 | **PARTIAL** | `scripts/walk_forward.py` | `run_backtest` | 同上 | `max_drawdown` float | 无 | 同上 | 无 drawdown start/trough/end/duration/recovery/worst-period；无分布 | |
| Trade Count | EVAL §6 | **IMPLEMENTED** | `scripts/walk_forward.py` | `run_backtest` | 同上 | `trades` int | 无 | 同上 | — | `pf.trades.count()` |
| Win Rate | EVAL §6 | **IMPLEMENTED** | `scripts/walk_forward.py` | `run_backtest` | 同上 | `win_rate` float | 无 | `..._is_trials.csv` | — | `trades.win_rate()` |
| CAGR | EVAL §7 | **NOT_IMPLEMENTED** | — | — | — | — | 无 | `grep -rn "cagr" scripts/` → 0 | 全部 | 协议 §7 给了公式，无实现 |
| Annualized Return | EVAL §6 | **NOT_IMPLEMENTED** | — | — | — | — | 无 | 同上 | 全部 | |
| Volatility | EVAL §6 | **NOT_IMPLEMENTED** | — | — | — | — | 无 | `grep volatility` → 0 | 全部 | |
| Sortino | EVAL §9 | **NOT_IMPLEMENTED** | — | — | — | — | 无 | `grep sortino` → 0 | 全部 | 无目标/MAR 定义 |
| Calmar | EVAL §11 | **NOT_IMPLEMENTED** | — | — | — | — | 无 | `grep calmar` → 0 | 全部 | |
| Profit Factor | EVAL §12 | **NOT_IMPLEMENTED** | — | — | — | — | 无 | `grep profit_factor` → 0 | 全部 | |
| Average Win | EVAL §6 | **NOT_IMPLEMENTED** | — | — | — | — | 无 | — | 全部 | |
| Average Loss | EVAL §6 | **NOT_IMPLEMENTED** | — | — | — | — | 无 | — | 全部 | |
| Turnover | EVAL §6 | **NOT_IMPLEMENTED** | — | — | — | — | 无 | `grep turnover` → 0 | 全部 | |
| Transaction Costs | EVAL §6 | **PARTIAL** | `configs/wf_config.yaml` + `walk_forward.py` | `run_backtest(fees, slippage)` | fees/slippage | 影响 results | 无 | `walk_forward_rolling.json` → `costs` | 未作为**输出指标**上报（只作输入参数）；无独立成本核算 | 成本已生效但未量化输出 |
| IS_Train 切分 | EVAL §15 | **IMPLEMENTED** | `configs/split_config.yaml` + `split_engine.py` | `validate_split` | YAML 日期 | 行号区间 + manifest | 无 | `data/processed/IS_Train/segment_manifest.json` | — | 455 天 |
| IS_Validate 切分 | EVAL §15 | **PARTIAL** | 同上 | `validate_split` | 同上 | manifest | 无 | `data/processed/IS_Validate/segment_manifest.json` | **无任何评估逻辑读取该段**；无独立指标 | 90 天，仅声明 |
| OOS 切分 | EVAL §15 | **PARTIAL** | 同上 | `validate_split` | 同上 | manifest + lock | 无 | `data/processed/OOS/segment_manifest.json` | **无 OOS 终局评估代码**；无 IS/Val/OOS 三段对比 | 427 天，已锁 |
| 边界强制（半开区间） | EVAL §15 | **IMPLEMENTED** | `scripts/quantlab/utils.py` | `slice_range` / `TimeRange` | 时间区间 | 切片 | **`--self-test`**（脚本内自测） | `utils.py` | 无外部测试 | 显式 `>=start & <end` |
| Leakage 预防（防前视） | EVAL §51 | **IMPLEMENTED** | `scripts/walk_forward.py` | `build_signals` | raw signals | shifted signals | `verify_isolation.py` 检查 1 | `walk_forward.py:141-142` | — | `.shift(1).fillna(False).astype(bool)` |
| OOS 锁 | EVAL §16/§51 | **PARTIAL** | `split_engine.py` + manifest | manifest `lock` 块 | — | JSON 声明 | `verify_isolation.py` 检查 3/5 | `data/processed/OOS/segment_manifest.json` | **锁是「声明式」而非「强制式」**：无代码守卫阻止读取 OOS | 见 §6 详解 |
| OOS 隔离独立复核 | EVAL §16 | **IMPLEMENTED** | `scripts/verify_isolation.py` | 6 项检查 | WFO 产物 | PASS/FAIL | **自身即验证器** | `verify_isolation.py` | — | 不信任引擎自报标志 |
| WFA（时序、IS/OOS 窗） | EVAL §21 | **IMPLEMENTED** | `scripts/walk_forward.py` | `generate_windows` / `run_window` | wf_config | windows | `verify_isolation.py` | `experiments/walk_forward_rolling_windows.csv` | — | rolling/expanding 双模式 |
| WFA 所需窗口指标 | EVAL §21 | **PARTIAL** | 同上 | `run_window` | — | is/oos metrics | 无 | 同上（25 列） | 无 train CAGR / test CAGR；仅 return+sharpe+mdd+trades | |
| WFE 公式 | EVAL §22 | **IMPLEMENTED** | `scripts/walk_forward.py` | `run_window` | is/oos sharpe | `wfe` | `verify_isolation.py` 检查 6 | 同上 `wfe` 列 | — | `oos_sharpe/is_sharpe` |
| WFE 分母保护 | EVAL §22 | **IMPLEMENTED** | `walk_forward.py` + `configs/wf_config.yaml` | `wfe.denominator_min_abs_sharpe` | is_sharpe | `wfe_status` | 检查 6 + 实测触发 | `wf_config.yaml`；`walk_forward_rolling.json` | — | `UNSTABLE_DENOMINATOR` 已真实触发 |
| WFE 聚合（mean/median/min/max） | EVAL §22 | **IMPLEMENTED** | `scripts/walk_forward.py` | `aggregate` | 窗口 wfe | 5 字段 | 无 | `walk_forward_rolling.json` → `aggregate` | — | 实测：mean -1.755 / median 0.658 / min -17.597 / max 4.526 |
| WFE Status Counts | EVAL §22 | **PARTIAL** | 同上 | `aggregate` | — | `wfe_valid_count` / `wfe_unstable_count` | 无 | 同上 | **无 `wfe_status_counts` 字典**；无 `wfe_distribution` | 有两个标量计数，但非"status counts"结构 |
| Monte Carlo | EVAL §17/§18 | **NOT_IMPLEMENTED** | — | — | — | — | 无 | `grep -ri "monte\|bootstrap\|resampl"` → 0（`resampl` 命中为无关变量名） | 全部（方法/模拟数/seed/重采样单位/百分位约定/输出） | |
| Parameter Stability | EVAL §19/§20 | **NOT_IMPLEMENTED** | — | — | — | — | 无 | `grep param_stability\|PARAMETER_INSTABILITY` → 0 | 全部 | 注意：WFO 的 `parameter_grid` **不是**参数稳定性测试 |
| 参数扰动 ±20% | EVAL §19 | **NOT_IMPLEMENTED** | — | — | — | — | 无 | 同上 | 全部 | |
| Robustness Threshold ≤30% | EVAL §20 | **NOT_IMPLEMENTED** | — | — | — | — | 无 | 同上 | 全部 | |
| `PARAMETER_INSTABILITY` | EVAL §20 | **NOT_IMPLEMENTED** | — | — | — | — | 无 | 同上 | 全部 | |
| Multiple Testing 跟踪 | EVAL §23 | **NOT_IMPLEMENTED** | — | — | — | — | 无 | `grep trial_count` → 0 | 全部 | |
| Trial Count 分项 | EVAL §24 | **PARTIAL** | `walk_forward.py` `n_param_combos` | — | — | `n_param_combos` | 无 | `walk_forward_rolling.json` | **6 个分项全部缺失**：configured/executed/valid/selected/failed/rejected_trials | 有 1 个总数，但语义不等价 |
| 失败 trial 保留 | EVAL §23/§24 | **IMPLEMENTED** | `walk_forward.py` | `is_trials` 落盘 | 全网格 | CSV 全行含 `eligible=False` | 无 | `experiments/walk_forward_rolling_is_trials.csv` | — | **这是本项目的强项**：420 行全保留 |
| DSR | EVAL §25 | **NOT_IMPLEMENTED** | — | — | — | — | 无 | `grep -ri "dsr\|deflated"` → 0；库未安装 | 全部 | 协议 §13.1 给了调用示例，未实现 |
| Regime Analysis | EVAL §26 | **NOT_IMPLEMENTED** | — | — | — | — | 无 | `grep regime` → 0 | 全部 | |
| Stress Testing | EVAL §27 | **NOT_IMPLEMENTED** | — | — | — | — | 无 | `grep stress` → 0 | 全部 | |
| Cost Sensitivity | EVAL §28 | **NOT_IMPLEMENTED** | — | — | — | — | 无 | `grep cost_sensitivity` → 0 | 全部 | 成本可配置但无敏感性扫描 |
| Concentration Analysis | EVAL §29 | **NOT_IMPLEMENTED** | — | — | — | — | 无 | `grep concentration` → 0 | 全部 | |
| Equity Curve / Rolling Metrics | EVAL §30 | **PARTIAL** | VectorBT 内部 | `pf.value()` | — | 内存对象 | 无 | 无落盘 | **无 equity curve 落盘**；无 rolling sharpe/return/vol；无 inactivity；无 deterioration | VBT 可算但项目未导出 |
| Risk of Ruin | EVAL §14 | **NOT_IMPLEMENTED** | — | — | — | — | 无 | `grep ruin` → 0 | 全部 | 协议为"when appropriate"，见 §17 本文 |
| Strategy Complexity | EVAL §31 | **NOT_IMPLEMENTED** | — | — | — | — | 无 | — | 全部（规则数/参数数/指标数/分支数/优化组件数） | |
| Return Distribution（skew/kurt） | EVAL §13 | **NOT_IMPLEMENTED** | — | — | — | — | 无 | `grep skew\|kurtosis` → 0 | 全部 | 同时阻塞 DSR（需 skew/kurt） |
| Reproducibility: data_version | EVAL §33/§55 | **IMPLEMENTED** | `build_manifest.py` + `walk_forward.py` | `aggregate` | RAW 全量 | `data_version` | 无 | `walk_forward_rolling.json` → `data_version` | — | `c20c4abc…` |
| Reproducibility: config_version | EVAL §50 | **PARTIAL** | `configs/*.yaml` | `config_version` 字段 | — | `CONFIG-20260922-V01` | 无 | `configs/split_config.yaml` | **未写入 WFO 输出**；`config_hash` 存在但非语义版本 | |
| Reproducibility: code_version | EVAL §33 | **NOT_IMPLEMENTED** | — | — | — | — | 无 | `grep code_version` → 0 | 全部 | 无 git commit 记录进产物 |
| Reproducibility: random_seed | EVAL §33/§47 | **NOT_IMPLEMENTED** | — | — | — | — | 无 | `grep random_seed` → 0 | 全部 | 当前无随机组件（故逻辑上暂不需要，但需显式声明） |
| Reproducibility: rerun 对比 | EVAL §34 | **PARTIAL** | `verify_isolation.py` | 检查 4 | 锁定参数 | `np.isclose` | **即验证器** | `verify_isolation.py:98` | 仅覆盖 OOS `total_return` 单指标；未覆盖 CAGR/Sharpe/Sortino/MDD/turnover；未定义 tolerance 字段 | |
| `env` fingerprint | EVAL §47 | **PARTIAL** | `walk_forward.py` | `env` | — | python/platform/pandas/numpy/vectorbt/freqtrade | 无 | `walk_forward_rolling.json` → `env` | 非 `code_version`；无 git SHA | |
| Failure: DATA_LEAKAGE | EVAL §32 | **PARTIAL** | `walk_forward.py` | `leakage_audit` | — | `OOS_leakage_detected: false` | `verify_isolation.py` | 同上 | **仅覆盖 OOS 泄漏 1 类**；无 lookahead 独立检测、无 survivorship、无 timestamp；无 `failure_conditions` 数组 | |
| Failure: LOOKAHEAD_BIAS | EVAL §32 | **PARTIAL** | `walk_forward.py` | `build_signals` | — | shift(1) | 检查 1（间接） | `walk_forward.py:141` | 无独立 lookahead 检测器（Freqtrade 有 `lookahead-analysis` 命令但未接入）；无输出字段 | |
| Failure: INVALID_OOS | EVAL §32 | **NOT_IMPLEMENTED** | — | — | — | — | 无 | `grep INVALIDATED` → 0 | 全部 | |
| Failure: UNREALISTIC_EXECUTION | EVAL §32 | **NOT_IMPLEMENTED** | — | — | — | — | 无 | — | 全部 | 已知 FT 无滑点（见 smoke 报告），无自动检测 |
| Failure: UNRECORDED_TRIALS | EVAL §32 | **NOT_IMPLEMENTED** | — | — | — | — | 无 | — | 全部 | |
| Failure: EXTREME_REGIME_DEPENDENCE | EVAL §32 | **NOT_IMPLEMENTED** | — | — | — | — | 无 | — | 全部 | |
| Failure: EXCESSIVE_COST_SENSITIVITY | EVAL §32 | **NOT_IMPLEMENTED** | — | — | — | — | 无 | — | 全部 | |
| Failure: NON_REPRODUCIBLE_RESULT | EVAL §32 | **NOT_IMPLEMENTED** | — | — | — | — | 无 | — | 全部 | |
| Evaluation Status 枚举 | EVAL §5 | **NOT_IMPLEMENTED** | — | — | — | — | 无 | `grep NOT_PERFORMED` → 0 | COMPLETED/WARNING/NOT_PERFORMED/NOT_APPLICABLE/INSUFFICIENT_DATA/INVALIDATED 全部 | |
| Evaluation Tier | EVAL §4 | **NOT_IMPLEMENTED** | — | — | — | — | 无 | `grep evaluation_tier` → 0 | 全部 | 无 EXPLORATORY/MAJOR_CANDIDATE/FINAL_CANDIDATE |
| Evidence Assessment | EVAL §36 | **NOT_IMPLEMENTED** | — | — | — | — | 无 | — | 全部（7 维度 + 4 强度标签） | |
| Output Contract §42 | EVAL §42 | **NOT_IMPLEMENTED** | — | — | — | — | 无 | 见 §20 本文 | ~70 字段中仅约 6 个存在 | 无任何脚本产出符合契约的结构化评估输出 |
| Failure Condition 数组 | EVAL §32 | **NOT_IMPLEMENTED** | — | — | — | — | 无 | `grep failure_condition` → 0 | 全部 | |
| Report Integration | EVAL §43 | **NOT_IMPLEMENTED** | — | — | — | — | 无 | 无 report 生成器代码（仅 prompt 模板） | 全部 | `knowledge/prompt/generate-report.md` 是**提示词**，非实现 |
| Tests: UNIT | EVAL §(隐含) | **NOT_IMPLEMENTED** | — | — | — | — | 无 `tests/` 目录 | `ls -d tests` → 不存在 | 全部 | 仅 `walk_forward.py --self-test` 内部自测 |
| Tests: INTEGRATION | — | **NOT_IMPLEMENTED** | — | — | — | — | 无 | 同上 | 全部 | |
| Tests: ACCEPTANCE | — | **PARTIAL** | `reports/acceptance_round2/` | 人工验收材料 | — | 报告 | 一次性人工执行 | `REPAIR_ROUND2_REPORT.md` | 非自动化、非可重跑测试 | 属证据快照，非测试套件 |
| Tests: REPRODUCIBILITY | — | **PARTIAL** | `verify_isolation.py` | 检查 4 | — | PASS/FAIL | 自证 | `verify_isolation.py` | 仅单指标 | |

---

## 4. Performance Metrics Audit

**唯一指标实现位置**：`scripts/walk_forward.py:151-199` `run_backtest()`。

```python
return {
    "total_return": total_return,   # pf.total_return()
    "sharpe": sharpe,               # pf.sharpe_ratio()
    "max_drawdown": max_dd,         # pf.max_drawdown()
    "trades": n_trades,             # pf.trades.count()
    "win_rate": win_rate,           # pf.trades.win_rate()
}
```

### 4.1 逐指标核查（协议 §6 全部 15 项）

| # | 指标 | 是否计算 | 位置 | 输入 | 方法 | 年化显式 | RF 显式 | MAR 显式 | MDD 时长 | 恢复时间 | 输出持久化 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | Total Return | ✅ 是 | `run_backtest` | close/signals | VBT 内置 | N/A | N/A | N/A | — | — | ✅ JSON |
| 2 | CAGR | ❌ 否 | — | — | — | ❌ | — | — | — | — | ❌ |
| 3 | Annualized Return | ❌ 否 | — | — | — | ❌ | — | — | — | — | ❌ |
| 4 | Volatility | ❌ 否 | — | — | — | ❌ | — | — | — | — | ❌ |
| 5 | Sharpe | ⚠️ 部分 | `run_backtest` | 日频收益 | VBT 内置 | ❌ **未声明** | ❌ **未声明** | — | — | — | ✅ JSON |
| 6 | Sortino | ❌ 否 | — | — | — | ❌ | — | ❌ | — | — | ❌ |
| 7 | MDD | ⚠️ 部分 | `run_backtest` | equity | VBT 内置 | N/A | N/A | N/A | ❌ **无** | ❌ **无** | ✅ JSON |
| 8 | Calmar | ❌ 否 | — | — | — | — | — | — | — | — | ❌ |
| 9 | Profit Factor | ❌ 否 | — | — | — | — | — | — | — | — | ❌ |
| 10 | Win Rate | ✅ 是 | `run_backtest` | trades | `trades.win_rate()` | N/A | N/A | N/A | — | — | ✅ JSON+CSV |
| 11 | Average Win | ❌ 否 | — | — | — | — | — | — | — | — | ❌ |
| 12 | Average Loss | ❌ 否 | — | — | — | — | — | — | — | — | ❌ |
| 13 | Trade Count | ✅ 是 | `run_backtest` | trades | `.count()` | N/A | N/A | N/A | — | — | ✅ JSON+CSV |
| 14 | Turnover | ❌ 否 | — | — | — | — | — | — | — | — | ❌ |
| 15 | Transaction Costs | ⚠️ 部分 | `run_backtest(fees,slippage)` | YAML | 作为 VBT 入参 | — | — | — | — | — | ⚠️ **仅作为输入参数回显**，未作为结果指标 |

**结论**：15 项中 **4 项 IMPLEMENTED**（Total Return / Win Rate / Trade Count），
**2 项 PARTIAL**（Sharpe / MDD），**9 项 NOT_IMPLEMENTED**。

### 4.2 关键缺陷

1. **Sharpe 方法论未文档化**。协议 §8 强制要求声明：
   return frequency、annualization factor、risk-free rate、volatility 计算方式、
   arithmetic vs transformed、缺失值处理。**六项全无**。
   产物中存在 `annualization_factor` 字段，但**无证据表明它参与 Sharpe 计算**
   （VBT 自行年化，该字段未被传入）。
2. **MDD 只有标量**。协议 §10 要求 Drawdown Start/Trough/End/Recovery/Duration/Worst Period
   + 分布。全部缺失。
3. **无法计算 Calmar**：Calmar 需 CAGR（缺失）。
4. **无法计算 Profit Factor 上下文**：PF 依赖 avg win / avg loss / turnover（均缺失）。

---

## 5. Risk Metrics Audit

协义 §14 要求 11 项风险维度。

| 风险维度 | 状态 | 证据 |
|---|---|---|
| Maximum Drawdown | ⚠️ PARTIAL | 标量存在；无时长/恢复 |
| Drawdown Duration | ❌ MISSING | `grep recover` → 0 |
| Recovery Time | ❌ MISSING | 同上 |
| Volatility | ❌ MISSING | |
| Downside Volatility | ❌ MISSING | |
| Tail Losses | ❌ MISSING | 无 tail_loss_metrics |
| Worst Period | ❌ MISSING | |
| Concentration Risk | ❌ MISSING | |
| Liquidity Risk | ❌ MISSING | 协议 §21 Capacity/Liquidity 无实现 |
| Leverage Risk | ❌ MISSING | `margin_mode: isolated` 仅在 FT config 声明 |
| Risk of Ruin | ❌ MISSING | |

**风险层实际只有 1 个半指标（MDD 标量）。这是整个评估链最薄的一环。**

---

## 6. IS / Validation / OOS Audit

### 6.1 切分生成

| 项 | 状态 | 证据 |
|---|---|---|
| 切分配置 | ✅ IMPLEMENTED | `configs/split_config.yaml`（`CONFIG-20260922-V01`）三段齐全 |
| 三段日期 | ✅ | IS_Train 2024-01-01→2025-03-31 (455d) / IS_Validate 2025-04-01→2025-06-30 (90d) / OOS 2025-07-01→2026-09-01 (427d) |
| 解析与校验 | ✅ IMPLEMENTED | `split_engine.validate_split()`；键名兼容 `is`→`is_train` |
| 段间连续性/重叠校验 | ✅ IMPLEMENTED | `validate_split` 检查链式顺序与重叠 |
| 产物 | ✅ | `data/processed/{IS_Train,IS_Validate,OOS}/segment_manifest.json`（`LOGICAL_ONLY_NO_DATA_COPY`） |

### 6.2 边界强制

`utils.slice_range` 使用显式 `index >= start AND index < end`（半开区间）。
`TimeRange` 类提供 `overlaps()`。**IMPLEMENTED**，且有 `--self-test` 覆盖。

### 6.3 泄漏预防

`build_signals` 强制 `.shift(1)`：**IMPLEMENTED**。
`verify_isolation.py` 检查 1 独立复核 `is_trials.csv` 不含任何 `oos` 列：**IMPLEMENTED**。

### 6.4 OOS 锁 —— ⚠️ 关键发现：**声明式，非强制式**

`data/processed/OOS/segment_manifest.json` 含完整 lock 块：

```json
"read_allowed_research_phase": false,
"lock": {
  "locked": true,
  "policy": "OOS_LOCKED_DURING_RESEARCH",
  "unlock_condition": "仅在参数冻结并通过 IS_Validate 后，方可读取一次做终局评估。"
}
```

**但这只是 JSON 里的一个字符串。** 实测核查：

- `utils.slice_range()` / `utils.load_close()` / `TimeRange` 中**没有任何代码读取
  `read_allowed_research_phase` 或 `lock`**（`grep -n "locked\|lock" scripts/quantlab/utils.py`
  的唯一命中是局部变量 `block`，与锁无关）。
- 即：**任何脚本都可以直接读取 OOS 数据，锁不会阻止它，也不会报警。**

**OOS 锁当前属于「文档 + 产物声明」层，不具备执行层强制力。**

### 6.5 **OOS 数据能否影响策略选择？—— 代码级证据**

**当前状态：不能，但原因是「没有选择逻辑」，而不是「有锁阻止」。**

证据链：

| 证据 | 文件:行 | 结论 |
|---|---|---|
| 排序只用 IS trial 指标 | `walk_forward.py` `rank_key` 读 `is_trials` | IS-only 排序 |
| `is_trials.csv` 无任何 oos 列 | `verify_isolation.py:41-42` 实测 PASS | 无 OOS 指标混入 |
| 参数在 OOS 评估前锁定 | `walk_forward.py` `parameters_locked` / `locked_before_oos_evaluation` 字段 | 锁定发生在 OOS 之前 |
| 窗口只评估 OOS 一次 | `run_window` 单次 `run_backtest(oos_series)` | 无 OOS 迭代 |
| 自报泄漏标志 | `leakage_audit.OOS_leakage_detected = false`（3 组产物均 false） | — |

**但存在 2 个结构性隐患**（不影响"当前不能"，但影响"未来不能"）：

1. **OOS 终止于 2026-09-01，且 `read_allowed_research_phase: false` 无强制力** ——
   一个粗心的新脚本可无告警读取 OOS。
2. **`IS_Validate` 段完全没有消费者**。协议 §15 要求三段对比，但 `grep -rn "is_validate"`
   在 `scripts/` 中除 `split_engine`/`utils` 的解析外无任何评估调用。
   → 意味着"参数冻结前先过 IS_Validate"这一**解锁前提条件本身没有实现**。

---

## 7. Monte Carlo Audit

### 7.1 判定：**NOT_IMPLEMENTED**

`grep -ri "monte\|bootstrap\|resampl" scripts/` → 唯一命中 `resampl` 是**无关变量名**。

### 7.2 逐项核查

| 检查项（审计 §7） | 状态 |
|---|---|
| methodology | ❌ 无 |
| Trade Resampling | ❌ 无 |
| Return Resampling | ❌ 无 |
| Block Bootstrap | ❌ 无 |
| Residual Resampling | ❌ 无 |
| Position-Level Resampling | ❌ 无 |
| number of simulations | ❌ 无 |
| random seed | ❌ 无 |
| resampling unit | ❌ 无 |
| percentile convention | ❌ 无 |
| CAGR distribution | ❌ 无 |
| MDD distribution | ❌ 无 |
| probability of loss | ❌ 无 |
| probability of negative final return | ❌ 无 |
| probability of exceeding historical MDD | ❌ 无 |
| output persistence | ❌ 无 |

**协议 §14 + EVAL §17/§18 共 16 项，实现 0 项。**

**明确声明：`knowledge/prompt/evaluate-strategy.md` §5 中的 Monte Carlo 要求是
提示词文本，不构成实现。**

---

## 8. Parameter Stability Audit

### 8.1 判定：**NOT_IMPLEMENTED**

`grep -rn "param_stability\|parameter_stability\|PARAMETER_INSTABILITY" scripts/` → **0 命中**。

### 8.2 逐项核查

| 检查项 | 状态 |
|---|---|
| parameter perturbation | ❌ 无 |
| default ±20% neighborhood | ❌ 无 |
| alternative neighborhoods | ❌ 无 |
| discrete parameter handling | ❌ 无（参数确实是离散整数，但无扰动逻辑） |
| parameter grid generation | ✅ **存在但用途不同** —— `build_param_grid()` 是 **WFO 的 IS 寻优网格**，不是稳定性扰动 |
| performance surface | ❌ 无 |
| Sharpe degradation | ❌ 无 |
| robustness threshold (≤30%) | ❌ 无 |
| `PARAMETER_INSTABILITY` | ❌ 无 |
| output persistence | ❌ 无 |

### 8.3 重要区分（避免混淆）

`configs/wf_config.yaml` 的 `parameter_grid`（`fast_window: [5,8,10,12,15,20]`,
`slow_window: [20,26,30,40,50,60]`）是 **WFO 在每个 IS 窗口内寻找最优参数的搜索网格**。

这**不等于**参数稳定性测试。稳定性测试应是：
> 取**已选定**的参数 → 在其邻域扰动 → 观察性能是否保持。

本项目**没有**这一步。审计分类：**not implemented**（非 documentation only，因为从未在代码层设计）。

---

## 9. Walk-Forward Audit

### 9.1 判定：**IMPLEMENTED（本项目最完整、最成熟的组件）**

### 9.2 逐项核查

| 检查项（审计 §9） | 状态 | 证据 |
|---|---|---|
| temporal ordering | ✅ | `generate_windows` 严格按时间推进；`verify_isolation` 检查 3 复核 IS/OOS 无重叠 |
| IS windows | ✅ | `is_start`/`is_end`/`is_bars`，rolling 150d / expanding 150→360d |
| OOS windows | ✅ | `oos_start`/`oos_end`/`oos_bars`，全 30d |
| train metrics | ⚠️ PARTIAL | `is_sharpe`/`is_total_return`/`is_max_drawdown`/`is_trades`；**无 train CAGR** |
| test metrics | ⚠️ PARTIAL | `oos_sharpe`/`oos_total_return`/`oos_max_drawdown`/`oos_trades`；**无 test CAGR** |
| window count | ✅ | `n_windows_total`/`n_windows_evaluated`（实测 6） |
| failure windows | ✅ | `status` 字段（如 `SKIPPED_EMPTY_IS`）；`n_eligible_is` |
| degradation | ✅ | `is_oos_degradation` 聚合字段（实测 5.3205） |
| trade counts | ✅ | `min_trades_is` / `min_trades_oos` + 逐窗 trades + WARN |
| MDD | ✅ | `is_max_drawdown` / `oos_max_drawdown` |
| output CSVs | ✅ | `walk_forward_{method}.json` + `_windows.csv`(25列) + `_is_trials.csv`(9列) |
| tests | ⚠️ PARTIAL | `verify_isolation.py` 6 项独立复核；但无 `tests/` 目录下的单元/集成测试 |

### 9.3 近期实现的 WFO 行为（审计要求显式验证，未修改）

| 行为 | 状态 | 证据 |
|---|---|---|
| rolling：IS 起点平移、IS 长度固定、`step_days` 控制步进 | ✅ | 独立日期算术验证：IS 全 150d，步进 30d |
| expanding：IS 起点固定、IS 末端单调扩张 | ✅ | 实测 IS 150→360d 递增 |
| `is_length_days` 不控制 expanding 每窗 IS 长度 | ✅ | expanding 分支显式实现 |
| `ranking.ascending` **真正生效**（不硬编码方向） | ✅ | `rank_key(cfg, ranking_spec)` 读 YAML；`verify_isolation.py:46-56` 同样读 payload 的 ranking（不硬编码） |
| WFE 分母保护阈值可配 | ✅ | `wfe.denominator_min_abs_sharpe: 0.1` |
| `UNSTABLE_DENOMINATOR` 触发 | ✅ | WF_05 实测 `|IS Sharpe|=0.083966 < 0.1` → 正确标记 |
| IS_Train 边界约束 + `--boundary-policy` | ✅ | `strict`/`trim`/`off`；实测 strict 越界条目 0，退出码 0 |
| 配置来源优先级（`configs/` → `data/splits/` 回退） | ✅ | `resolve_config_path()`；`is_usable_config_file()` 判据含 `size > 0` |

**结论：WFO 是当前唯一达到"可执行 + 有独立验证器"成熟度的评估组件。**

---

## 10. WFE Audit

### 10.1 判定：**IMPLEMENTED（在 `walk_forward.py` 内）+ PARTIAL（跨层集成）**

### 10.2 逐项核查

| 检查项（审计 §10） | 状态 | 证据 |
|---|---|---|
| WFE formula | ✅ | `wfe = oos_sharpe / is_sharpe` |
| denominator | ✅ | `is_sharpe` |
| valid denominator threshold | ✅ | `wfe.denominator_min_abs_sharpe: 0.1`（YAML 可配） |
| `UNSTABLE_DENOMINATOR` | ✅ | `wfe_status` 字段；实测真实触发 |
| WFE mean | ✅ | `aggregate.wfe_mean` = -1.7550 |
| WFE median | ✅ | `aggregate.wfe_median` = 0.6579 |
| WFE min | ✅ | `aggregate.wfe_min` = -17.597 |
| WFE max | ✅ | `aggregate.wfe_max` = 4.5257 |
| WFE distribution | ❌ **MISSING** | 无分位数/直方图字段 |
| WFE status counts | ⚠️ PARTIAL | 有 `wfe_valid_count` / `wfe_unstable_count` 两个标量；**无 `wfe_status_counts` 字典结构** |
| handling of invalid windows | ✅ | `UNSTABLE_DENOMINATOR` 时 `wfe=null` + 状态字段；`verify_isolation` 检查 6 强制一致性 |
| report integration | ❌ **MISSING** | 无 report 生成器代码 |

### 10.3 关键问题（审计明确要求回答）

> **WFE 是否只存在于 `walk_forward.py`？是否真正集成进更广的评估/报告层？**

**回答：只存在于 `walk_forward.py`，未集成进任何更广的层。**

代码级证据：

1. `grep -rn "wfe" scripts/` 命中仅 `walk_forward.py` 与 `verify_isolation.py`（后者是**验证器**，不是报告层）。
2. `wfe_mean` 被 `log_result.py:71` 写入 `results.tsv` —— 这是**唯一**的跨层流动，
   且只是"搬运单值到台账"，**不构成评估集成**。
3. **不存在**任何脚本读取 `aggregate.wfe_median`/`wfe_min`/`wfe_max`/`wfe_status_counts`
   去生成结论、报告或失败判定。
4. **不存在** `evaluation/` 目录或任何 evaluation module。

**结论：不能因为 `wfe_status` 存在就判定"WFE 已集成"。实际上，
WFE 的全部智能（聚合、状态判定）都封在 `walk_forward.py` 的内部控制流内，
对外只暴露一个 JSON 块与一列 TSV。它没有消费者。**

---

## 11. Multiple Testing Audit

### 11.1 判定：**NOT_IMPLEMENTED**

| 检查项 | 状态 | 证据 |
|---|---|---|
| `configured_trials` | ❌ | `grep` 0 命中 |
| `executed_trials` | ❌ | 同上 |
| `valid_trials` | ❌ | 同上 |
| `selected_trials` | ❌ | 同上 |
| `failed_trials` | ❌ | 同上 |
| `rejected_trials` | ❌ | 同上 |
| unsuccessful trials preserved | ✅ **IMPLEMENTED** | `is_trials.csv` 420 行全保留，含 `eligible=False` |
| Trial Count 可否独立重建 | ⚠️ PARTIAL | 可从 `is_trials.csv` 行数与 `configs/search_space.yaml` 的 `max_trials_total` **间接重建**，但无正式机制 |
| 权威来源 | ⚠️ **UNKNOWN / 未定义** | 协议 §24 要求权威源来自 Experiment Registry / Records / Discovery Log。本项目**无任何这些组件** |

### 11.2 权威来源分析

- `results.tsv` 是**台账**（append-only），但它记录的是**实验**（4 个 WFO 实验），
  **不是 trial**。其 18 列中无 trial 计数列。
- `walk_forward_rolling.json` → `n_param_combos` 记录单次实验的组合数。
- **无任何组件维护跨实验的累计 Trial Count。**

**结论：Trial Count 在治理层不存在权威来源。这是 §12 DSR 无法实现的前置阻塞。**

---

## 12. Trial Count Audit

| 维度 | 状态 |
|---|---|
| 单实验网格大小 | ✅ `n_param_combos`（JSON）+ `is_trials.csv` 行数 |
| 分项语义（6 项） | ❌ 全部缺失 |
| 跨实验累计 | ❌ 无 |
| 成功/失败区分 | ⚠️ 仅有 `eligible` 布尔（阈值语义），非 failed/rejected 语义 |
| 可否从最终报告重建 | ⚠️ 无报告生成器；若人工从 `results.tsv` 读，只能读到实验数，**无法读到 trial 数** |
| 权威来源 | ❌ **未定义** |

**协议 §24 红线检查**：
> "Trial Count must not be inferred from the final report."

当前**不存在报告**，故未违反。但**也没有任何替代权威源**，
一旦开始生成报告，将立即面临"从报告推 trial 数"的违规风险。

---

## 13. DSR Audit

### 13.1 判定：**NOT_IMPLEMENTED**

| 检查项（审计 §12） | 状态 |
|---|---|
| observed Sharpe | ⚠️ 可算（有 sharpe） |
| trial count | ❌ **无权威来源**（见 §12） |
| sample size | ⚠️ 可算（有 bars/trades） |
| skewness | ❌ **无实现**（`grep skew` → 0） |
| kurtosis | ❌ **无实现**（`grep kurtosis` → 0） |
| expected maximum Sharpe / benchmark assumption | ❌ 无 |
| exact DSR implementation | ❌ 无 |
| numerical method | ❌ 无 |
| output persistence | ❌ 无 |
| tests | ❌ 无 |

### 13.2 依赖库

协议 §13.1 明确给出：

```bash
pip install deflated-sharpe
from deflated_sharpe import deflated_sharpe_ratio
```

实测：`import deflated_sharpe` → **`ModuleNotFoundError`**。**库未安装，代码未调用。**

### 13.3 审计明确要求回答的关键问题

> **DSR 能否独立于最终报告获取相关累计 Trial Count？**

**回答：不能。判定 PARTIAL 的前提条件也不满足，实为 NOT_IMPLEMENTED。**

理由：
1. **没有任何累计 Trial Count 的存储**（无 Experiment Registry）。
2. **没有任何 `trial_count` 字段**（JSON、CSV、TSV 全无）。
3. `results.tsv` 只有实验级记录，其 `notes` 中偶有 `trials_count=1` 字样
   （见 `EXP-20260922-06-smoke`），但这是**自由文本，不是结构化字段**。
4. `configs/search_space.yaml` 有 `max_trials_total: 16`，
   但它是**上限声明，非实际执行计数**，且当前**无任何脚本读取它**。

**结论：Trial Count 既无结构化存储，也无权威来源，更无法独立于报告获取。
DSR 在两层前置依赖（skew/kurt 计算、Trial Count 治理）上都空缺。**

---

## 14. Regime Analysis Audit

### 14.1 判定：**NOT_IMPLEMENTED**

`grep -rn "regime" scripts/` → **0 命中**。

| 检查项 | 状态 |
|---|---|
| bull/bear regime | ❌ |
| high/low volatility | ❌ |
| trend regime | ❌ |
| risk-on/risk-off | ❌ |
| objective regime definitions | ❌ |
| regime-specific performance | ❌ |
| regime-specific risk | ❌ |
| regime-specific trade count | ❌ |

### 14.2 制度定义分类（审计 §13 要求）

**回答：`missing`。**

不是 predefined（无定义）、不是 configurable（无配置项）、不是 post-hoc（从未执行）。
**完全没有 regime 概念进入代码层。**

---

## 15. Stress Testing Audit

### 15.1 判定：**NOT_IMPLEMENTED**（部分为 configuration-only）

| 检查项 | 状态 | 分类 |
|---|---|---|
| higher slippage | ❌ | 可手工改 YAML 重跑，但**无自动化扫描** → configuration-only |
| higher transaction costs | ❌ | 同上 → configuration-only |
| delayed execution | ❌ | missing |
| wider spreads | ❌ | missing |
| reduced liquidity | ❌ | missing |
| higher volatility | ❌ | missing |
| missing trades | ❌ | missing |
| execution errors | ❌ | missing |
| cost sensitivity | ❌ | missing |

### 15.2 分层结论

- **无 executable tests。**
- **有 configuration-only 能力**：`wf_config.yaml` 的 `costs.fees` / `costs.slippage`
  可手改，但需人工重跑、人工比对，**无 Base/Higher/Severe 三档结构**（协议 §28 要求）。
- **有 documentation-only 内容**：协议 §22/§28 与 3 份 prompt。
- **missing**：其余 7 项。

### 15.3 已知的真实执行缺陷（来自本项目 smoke 实测）

`reports/PIPELINE_SMOKE_TEST_REPORT_v2.md` 已实证：
**Freqtrade 2026.8 回测无法施加滑点**（`exchange.py` 全文件无 `slippage` 键）。
即：**执行真实性（协议 §52）目前在两引擎间不一致，且系统无任何机制检测或标记此事。**
这既是 stress testing 的缺失，也是 `UNREALISTIC_EXECUTION` 失败条件未实现的直接后果。

---

## 16. Concentration Audit

### 16.1 判定：**NOT_IMPLEMENTED**

| 检查项 | 状态 |
|---|---|
| top 1 trade contribution | ❌ |
| top 5 contribution | ❌ |
| asset concentration | ❌ |
| yearly concentration | ❌ |
| monthly concentration | ❌ |
| regime concentration | ❌（依赖 Regime，见 §14） |
| event concentration | ❌ |
| parameter concentration | ❌ |

`grep -rn "concentration" scripts/` → **0 命中**。

**注意**：`summary` 层有 `trades` 明细（VectorBT `pf.trades` 对象），
理论上可支持 Top-N 集中度计算，但**项目从未导出 trade-level 明细**，
也无任何集中度计算代码。

---

## 17. Equity Curve / Rolling Metrics Audit

| 检查项 | 状态 | 说明 |
|---|---|---|
| equity curve | ⚠️ **可算但未持久化** | VBT `pf.value()` 可产出；`smoke_vbt_backtest.py` 取 `.iloc[-1]` 单点，未落盘序列 |
| drawdown curve | ❌ | 无 |
| rolling Sharpe | ❌ | `grep rolling` 命中仅为变量名/文档，无滚动计算 |
| rolling return | ❌ | 无 |
| rolling volatility | ❌ | 无 |
| inactivity periods | ❌ | 无 |
| deterioration detection | ❌ | 无 |

**协议 §30 要求 7 项 + 5 种形态判定（stable/episodic/concentrated/deteriorating/period-dependent），实现 0 项。**

---

## 18. Risk of Ruin Audit

### 18.1 判定：**NOT_IMPLEMENTED**

`grep -rn "ruin" scripts/` → **0 命中**。

### 18.2 协议"where appropriate"条件的满足性分析（审计 §17 要求）

协议 §14 规定 Risk of Ruin 应在以下因素使其**materially relevant** 时评估：
position sizing / leverage / drawdown profile / liquidity / tail risk。

当前项目状态：

| 因素 | 现状 | 是否触发风险 |
|---|---|---|
| position sizing | VectorBT `longonly`，`init_cash` 全仓；FT `stake_amount: unlimited` | ⚠️ **满仓 → 相关** |
| leverage | `trading_mode: futures` + `margin_mode: isolated`，但**无显式杠杆倍数配置**，实际杠杆=1 | ⚠️ 需澄清 |
| drawdown profile | 已观测到 -32.90%（VBT，slip=0）与 -25.06%（FT） | ⚠️ **显著回撤 → 相关** |
| liquidity | BTC/USDT 永续，深度充足 | ✅ 不相关 |
| tail risk | **未测量**（无 Return Distribution、无 skew/kurt、无 Tail Losses） | ❌ **未知** |

**结论：按协议条件，Risk of Ruin 在 position sizing 与 drawdown profile 两个维度上
已经"materially relevant"，且 tail risk 因缺乏分布分析而无法排除。**

因此审计判定为：
**`NOT_PERFORMED_WITH_REASON_REQUIRED`** —— 即应为 `NOT_PERFORMED` 状态并写明理由
（而非 `NOT_APPLICABLE`，因为条件实际已满足）。

**不发明任何 risk-of-ruin 结果。** 审计不生成数值。

---

## 19. Strategy Complexity Audit

### 19.1 判定：**NOT_IMPLEMENTED**

| 复杂度维度 | 状态 |
|---|---|
| number of rules | ❌ 无 |
| number of parameters | ⚠️ 间接：`n_param_combos`、`parameter_grid` 有 2 参数 |
| number of indicators | ❌ 无 |
| number of conditional branches | ❌ 无 |
| number of optimized components | ❌ 无 |
| feature count | ❌ 无 |
| model complexity | ❌ N/A（非 ML 策略） |

### 19.2 缺失字段明细（审计 §18 明确要求）

```
strategy_complexity_status
strategy_rule_count
strategy_parameter_count
strategy_indicator_count
strategy_branch_count
strategy_optimized_component_count
strategy_feature_count
strategy_model_complexity
```

**全部 8 个字段缺失。**

---

## 20. Reproducibility Audit

### 20.1 复现要素核查

| 要素（审计 §19 / 协议 §55） | 状态 | 证据 |
|---|---|---|
| Experiment ID | ⚠️ PARTIAL | 存在于 `results.tsv`（如 `EXP-20260922-06-smoke`），但**不在 WFO JSON 内** |
| Strategy Version | ❌ MISSING | 无字段 |
| Data Version | ✅ **IMPLEMENTED** | `data_version` = `c20c4abc4836f7…` |
| Configuration Version | ⚠️ PARTIAL | `configs/*.yaml` 有 `config_version: CONFIG-20260922-V01`，但**未写入 WFO 输出**；JSON 有 `config_hash` 但非语义版本 |
| Code Version | ❌ MISSING | `grep code_version` → 0；`env` 块无 git SHA |
| Random Seed | ❌ MISSING | 无字段（当前无随机组件，但**未显式声明"确定性"**） |
| Evaluation Method Version | ❌ MISSING | 无 |

### 20.2 复现性能力核查

| 能力 | 状态 | 证据 |
|---|---|---|
| frozen experiment | ⚠️ PARTIAL | 有 `data_version` + `config_hash`，但缺 code/strategy/eval 版本 |
| deterministic execution | ✅ 实测 | WFO 连跑结果 `is_trials.csv` sha256 逐字节一致（`e49cc249…`）；FT 连跑 3 次 `178/0.15/821.397/8.21` 一致 |
| random seed | ❌ | 无声明 |
| output hashes | ⚠️ PARTIAL | 有 `data_version` 聚合哈希；**无输出产物自身哈希** |
| rerun comparison | ⚠️ PARTIAL | `verify_isolation.py:98` 仅比 OOS `total_return` 单指标 |
| numerical tolerance | ⚠️ PARTIAL | 硬编码 `rtol=1e-9, atol=1e-12` 在 `verify_isolation.py:98`；**非配置项、非契约字段、未文档化** |
| reproducibility status | ❌ MISSING | 无 `reproducibility_status` 字段 |

**结论：PARTIAL。有数据版本与确定性执行（实测证明），
但缺 code_version / strategy_version / eval_method_version 三个关键锚点，
无法满足协议 §55"从 7 要素复现"的要求。**

---

## 21. Failure Condition Audit

协议 §32 列出 9 个必须显式检查的失败条件。逐项核查：

| 失败条件 | 检测存在？ | 强制存在？ | 输出字段存在？ | 报告集成？ | 测试存在？ |
|---|---|---|---|---|---|
| `DATA_LEAKAGE` | ⚠️ 部分（仅 OOS 泄漏 1 类） | ❌（只是标志） | ⚠️ `leakage_audit.OOS_leakage_detected` | ❌ | ⚠️ `verify_isolation` 检查 5 |
| `LOOKAHEAD_BIAS` | ⚠️ 间接（`shift(1)` 是预防，非检测） | ❌ | ❌ | ❌ | ⚠️ 检查 1 间接 |
| `INVALID_OOS` | ❌ | ❌ | ❌ | ❌ | ❌ |
| `UNREALISTIC_EXECUTION` | ❌ | ❌ | ❌ | ❌ | ❌ |
| `UNRECORDED_TRIALS` | ❌ | ❌ | ❌ | ❌ | ❌ |
| `PARAMETER_INSTABILITY` | ❌ | ❌ | ❌ | ❌ | ❌ |
| `EXTREME_REGIME_DEPENDENCE` | ❌ | ❌ | ❌ | ❌ | ❌ |
| `EXCESSIVE_COST_SENSITIVITY` | ❌ | ❌ | ❌ | ❌ | ❌ |
| `NON_REPRODUCIBLE_RESULT` | ❌ | ❌ | ❌ | ❌ | ❌ |

**9 项中：0 项完整实现；1 项部分（DATA_LEAKAGE，仅覆盖 OOS 子集）；8 项完全缺失。**

**无 `failure_conditions` 数组字段（`grep failure_condition` → 0）。**

---

## 22. Evaluation Status Audit

| 状态枚举 | 实现？ |
|---|---|
| `COMPLETED` | ❌ |
| `WARNING` | ❌ |
| `NOT_PERFORMED` | ❌ |
| `NOT_APPLICABLE` | ❌ |
| `INSUFFICIENT_DATA` | ❌ |
| `INVALIDATED` | ❌ |

`grep -rn "NOT_PERFORMED\|evaluation_status"` → **0 命中**。

### 22.1 审计要求的关键问题

> **缺失值是否可能在没有显式状态的情况下以 `0` / `null` / 空白 / `NaN` 出现？**

**回答：是，且这是当前最危险的静默风险。**

代码级证据（`walk_forward.py:173-199`）：

```python
try:
    sharpe = float(pf.sharpe_ratio())
except Exception:
    sharpe = float("nan")        # <- NaN 静默
try:
    max_dd = float(pf.max_drawdown())
except Exception:
    max_dd = float("nan")        # <- NaN 静默
try:
    win_rate = float(trades.win_rate()) if n_trades else float("nan")
except Exception:
    win_rate = float("nan")      # <- 且 n_trades==0 时也静默 NaN
```

并且 `is_trials.csv` 的记录行（`walk_forward.py` 异常分支）写入：

```python
{"error": str(exc), "eligible": False,
 "sharpe": float("nan"), "total_return": float("nan"), ...}
```

**这直接违反协议 §5 与 Rule 11：**
> "A missing result must never be interpreted as a successful zero result."
> "The following must never be represented as blank, zero, null, or omitted fields."

**当前实现的失败模式**：
1. 计算异常 → `NaN`，**无状态字段**说明"未计算"。
2. 无交易（`n_trades == 0`）→ `win_rate = NaN`，**与"计算失败"无法区分**。
3. JSON 序列化时 `NaN` 写入（非标准 JSON），下游解析可能得到 `null` 或报错。
4. `wfe` 在 `UNSTABLE_DENOMINATOR` 时为 `null` —— **这是唯一有状态伴随的空值**
   （有 `wfe_status`），可作为正面范例。

**结论：NOT_IMPLEMENTED，且存在已识别的静默 NaN 风险。**

---

## 23. Evaluation Output Contract Audit

### 23.1 实际结构化输出清单

| 输出文件 | 结构 | 字段数 |
|---|---|---|
| `experiments/walk_forward_{method}.json` | 顶层 26 键 + `windows[]` 30 键 + `aggregate` 12 键 | ~68 |
| `experiments/walk_forward_{method}_windows.csv` | 25 列 | 25 |
| `experiments/walk_forward_{method}_is_trials.csv` | 9 列 | 9 |
| `results.tsv` | 18 列 | 18 |
| `data/processed/*/segment_manifest.json` | ~20 键 | ~20 |

### 23.2 契约逐字段核查（审计 §22 指定字段）

#### 42.1 Performance
| 字段 | 存在？ |
|---|---|
| `total_return` | ✅ |
| `cagr` | ❌ |
| `annualized_return` | ❌ |
| `volatility` | ❌ |
| `sharpe` | ✅ |
| `sortino` | ❌ |
| `calmar` | ❌ |
| `profit_factor` | ❌ |
| `win_rate` | ✅ |
| `average_win` | ❌ |
| `average_loss` | ❌ |
| `trade_count` | ⚠️ 名为 `trades`（语义等价，字段名不符） |
| `turnover` | ❌ |
| `transaction_costs` | ⚠️ 名为 `costs`（输入回显，非结果指标） |

**14 项中 3 项严格匹配，3 项近似，8 项缺失。**

#### 42.2 Risk
| 字段 | 存在？ |
|---|---|
| `max_drawdown` | ✅ |
| `max_drawdown_duration` | ❌ |
| `recovery_period` | ❌ |
| `worst_period` | ❌ |
| `tail_loss_metrics` | ❌ |

**5 项中 1 项。**

#### 42.3 Data / Split Integrity
| 字段 | 存在？ |
|---|---|
| `data_version` | ✅ |
| `configuration_version` | ❌（有 `config_hash`，非版本） |
| `strategy_version` | ❌ |
| `experiment_id` | ❌（在 `results.tsv`，不在 WFO JSON） |
| `evaluation_tier` | ❌ |
| `is_train_period` | ⚠️ 逐窗 `is.start/end`，无全局段 |
| `is_validate_period` | ❌ |
| `oos_period` | ⚠️ 逐窗 `oos.start/end` |
| `oos_integrity_status` | ⚠️ 有 `leakage_audit`（近似） |

**9 项中 1 项严格匹配。**

#### 42.4 Statistical Evaluation
| 字段 | 存在？ |
|---|---|
| `trial_count` 及 6 个分项 | ❌ 全部 |
| `dsr` / `dsr_method` / `dsr_trial_count_source` | ❌ 全部 |
| `monte_carlo_status` / `_method` / `_simulations` / `_seed` / `_resampling_unit` / `_percentile_convention` | ❌ 全部 |

**15 项全部缺失。**

#### 42.5 Robustness
| 字段 | 存在？ |
|---|---|
| `parameter_stability_status` / `_results` | ❌ |
| `walk_forward_status` | ⚠️ 有 `method`/`aggregate`（近似） |
| `walk_forward_windows` | ✅ |
| `wfe_status` | ⚠️ 逐窗存在，聚合层无 |
| `wfe_mean` / `_median` / `_min` / `_max` | ✅ |
| `wfe_distribution` | ❌ |
| `wfe_status_counts` | ⚠️ 有 2 个标量计数字段 |
| `regime_analysis_status` | ❌ |
| `stress_test_status` | ❌ |
| `cost_sensitivity_status` | ❌ |
| `concentration_analysis_status` | ❌ |

**13 项中 4 项完整，3 项近似，6 项缺失。**

#### 42.6 Reproducibility
| 字段 | 存在？ |
|---|---|
| `code_version` | ❌ |
| `data_version` | ✅ |
| `configuration_version` | ❌ |
| `strategy_version` | ❌ |
| `random_seed` | ❌ |
| `reproducibility_status` | ❌ |

**6 项中 1 项。**

#### 42.7 Failure / Evidence
| 字段 | 存在？ |
|---|---|
| `failure_conditions` | ❌ |
| `invalidation_flags` | ❌ |
| `evidence_assessment` | ❌ |
| `evaluation_status` | ❌ |

**4 项全部缺失。**

### 23.3 契约覆盖率汇总

| 分组 | 要求字段数 | 完整实现 | 近似 | 缺失 | 覆盖率 |
|---|---|---|---|---|---|
| 42.1 Performance | 14 | 3 | 3 | 8 | 21% |
| 42.2 Risk | 5 | 1 | 0 | 4 | 20% |
| 42.3 Data/Split | 9 | 1 | 3 | 5 | 11% |
| 42.4 Statistical | 15 | 0 | 0 | 15 | 0% |
| 42.5 Robustness | 13 | 4 | 3 | 6 | 31% |
| 42.6 Reproducibility | 6 | 1 | 0 | 5 | 17% |
| 42.7 Failure/Evidence | 4 | 0 | 0 | 4 | 0% |
| **合计** | **66** | **10** | **9** | **47** | **≈15%** |

---

## 24. Report Integration Audit

### 24.1 关键前提澄清

`knowledge/prompt/generate-report.md` 定义了 25 节报告结构。
**但它是提示词模板，不是可执行实现。**

实测：`grep -rln "Executive Summary"` 在 `scripts/` → **0 命中**。
**不存在任何报告生成器代码。**

### 24.2 报告所需证据 vs 实际可用输出

| Report Section | Required Evidence | Available Output | Missing Output | Source File | Status |
|---|---|---|---|---|---|
| 10. Performance Metrics | 15 指标 | total_return/sharpe/mdd/win_rate/trades | CAGR, AnnRet, Vol, Sortino, Calmar, PF, AvgWin, AvgLoss, Turnover | `walk_forward.py:193` | ❌ **BLOCKED** |
| 11. Risk Metrics | 11 项 | max_drawdown | duration, recovery, tail, worst_period, ruin | — | ❌ **BLOCKED** |
| 12. IS vs OOS | 三段 × 7 指标 | 逐窗 IS/OOS 的 4 指标 | IS_Validate 段完全无数据；三段表无法填 | `windows.csv` | ❌ **BLOCKED** |
| 13. Monte Carlo | 方法+分布+概率 | 无 | 全部 | — | ❌ **BLOCKED** |
| 14. Parameter Stability | 曲面+阈值 | 无 | 全部 | — | ❌ **BLOCKED** |
| 15. Walk-Forward | 逐窗 train/test | ✅ 完整 | train CAGR | `windows.csv` | ⚠️ **PARTIAL** |
| 16. Regime Analysis | 制度分档 | 无 | 全部 | — | ❌ **BLOCKED** |
| 17. Stress Testing | 成本/滑点扫描 | 无 | 全部 | — | ❌ **BLOCKED** |
| 18. Multiple Testing | Trial Count | 无 | 全部 | — | ❌ **BLOCKED** |
| 19. DSR | DSR+方法 | 无 | 全部 | — | ❌ **BLOCKED** |
| 20. Concentration | Top-N + 分档 | 无 | 全部 | — | ❌ **BLOCKED** |
| 21. Failure Modes | 9 条件 | 仅 OOS 泄漏标志 | 8 项 | — | ❌ **BLOCKED** |
| 23. Reproducibility | 7 要素 | data_version | code/strategy/eval 版本 | — | ⚠️ **PARTIAL** |
| 24. Evidence Assessment | 7 维度 4 强度 | 无 | 全部 | — | ❌ **BLOCKED** |

### 24.3 结论

**在 `knowledge/strategy-evaluation.md` §43 要求的 25 节报告结构中：
1 节 PARTIAL（WFA）、1 节 PARTIAL（Reproducibility）、13 节完全 BLOCKED。**

**报告层当前无法生成协议要求的报告** —— 且**不是因为缺报告生成器，而是因为缺评估输出。**
报告生成器的缺失反而是**次要**问题：先有评估输出了，报告生成才是纯格式工作。

---

## 25. Tests Audit

### 25.1 测试资产

| 类型 | 状态 | 证据 |
|---|---|---|
| UNIT | ❌ **不存在** | 无 `tests/` 目录 |
| INTEGRATION | ❌ **不存在** | 同上 |
| ACCEPTANCE | ⚠️ PARTIAL | `reports/acceptance_round2/`：一次性人工材料 + `REPAIR_ROUND2_REPORT.md`；**非自动化、不可重跑** |
| REPRODUCIBILITY | ⚠️ PARTIAL | `verify_isolation.py` 检查 4（单指标） |

### 25.2 项目级测试基础设施

- **无 `tests/` 目录**（实测 `ls -d tests` → 不存在）。
- **无 pytest / unittest 配置**（无 `pytest.ini` / `pyproject.toml` / `conftest.py`）。
- **唯一的内置自测**：`walk_forward.py --self-test` → `run_self_tests()`（覆盖边界/排序/WFE 阈值）。
- `freqtrade/tests` 存在但属**上游 vendored 代码**，与项目实现无关。

### 25.3 逐组件验证缺口

| 组件 | 验证方式 | 缺口 |
|---|---|---|
| `utils.slice_range` | `--self-test` | 无独立单元测试 |
| `split_engine.validate_split` | `--self-test`？ | 无独立测试；无负例（重叠区间）测试 |
| `walk_forward.generate_windows` | `--self-test` | 无独立测试 |
| `walk_forward.rank_key` | `--self-test` | 无独立测试 |
| WFE 阈值/状态 | `verify_isolation` 检查 6 | 无独立单元测试（阈值边界） |
| `run_backtest` | 无 | **无任何测试**（核心指标计算裸奔） |
| `log_result.append_row` | 无 | **无测试**（表头契约无守卫） |
| 输出 schema | 无 | **无 schema 测试**（契约 §42 无守卫） |
| 数值正确性 | 无 | **无 reference-value 测试** |
| 确定性 | `verify_isolation` 检查 4 | 仅 OOS total_return；无全程确定性测试 |
| 负例 | 无 | **无任何负例测试** |

### 25.4 审计原则应用

> "A code path without a test should not automatically be classified as broken,
> but its verification gap must be reported."

**`run_backtest()` 是**整个项目**唯一的指标计算入口，**零测试覆盖**。
这不是"broken"，但**任何指标口径错误都不会被发现**。
结合 §4 已发现"Sharpe 方法论未文档化"，此缺口风险等级高。

---

## 26. Implementation Dependency Map

```
Strategy                                    ✅ 存在（DoubleMAStrategy.py）
   ↓
Backtest                                    ✅ 存在（VectorBT run_backtest）
   ↓
Raw Trades / Returns                        ⚠️ 计算但未持久化（仅聚合标量）
   ↓
Performance Metrics                         ⚠️ 5/15（缺口：CAGR/Sortino/Calmar/PF/Vol/Turnover/AvgWin/AvgLoss）
   ↓
Risk Metrics                                ❌ 1/11（仅 MDD 标量）
   ↓
Split Metrics                               ⚠️ IS_Train+OOS 有；IS_Validate 完全无消费者
   ↓
Robustness
   ├── Monte Carlo                          ❌ 断链
   ├── Parameter Stability                  ❌ 断链
   ├── WFA                                  ✅ 完整
   ├── WFE                                  ✅ 计算完整 / ❌ 无消费者
   ├── Regime                               ❌ 断链
   └── Stress                               ❌ 断链
   ↓
Statistical Validation
   ├── Multiple Testing                     ❌ 断链
   ├── Trial Count                          ❌ 断链（无权威源）
   └── DSR                                  ❌ 断链（依赖上两项 + skew/kurt）
   ↓
Reproducibility                             ⚠️ 部分（有 data_version；缺 code/strategy/eval 版本）
   ↓
Evaluation Output                           ❌ 不存在（契约 §42 覆盖 ≈15%）
   ↓
Final Report                                ❌ 不存在（无生成器，且无输入）
```

### 断裂链格（Broken Links）

1. **Raw Trades → Performance Metrics**：trade-level 明细未落盘。
2. **Risk Metrics 整层**：几乎为空，阻断后续所有风险相关要求。
3. **IS_Validate → 任何评估**：声明存在但无消费者，使"参数冻结前先过 Validation"这一解锁前提无法成立。
4. **Robustness 6 子项中 5 项断链**（Monte Carlo / Param Stability / Regime / Stress / Cost Sensitivity）。
5. **Statistical Validation 整层**（3 子项全断）。
6. **Evaluation Output 层不存在** —— 这是**最关键的断点**：它使所有上游成果无法被机器消费。
7. **Reproducibility → Evaluation Output**：版本锚点不全。

### 关键洞察

**本项目当前是一个"数据基础设施 + WFO 引擎"，不是"评估系统"。**

- 已建成的强项：数据层（RAW 不可变、DATA_VERSION、22 项审计）、
  切分层（三段 + 半开区间）、WFO 引擎（含 WFE 与分母保护）、OOS 隔离的独立验证器。
- 完全空白的层：**风险层、稳健性层、统计层、输出契约层、报告层**。
- **`scripts/` 中没有任何文件名包含 `evaluat` / `metric` / `robust` / `stat` / `report`。**

---

## 27. Critical Findings

## A. Already Implemented

**（仅列有代码/产物证据支撑者）**

| 组件 | 证据 |
|---|---|
| RAW 不可变数据层 | `download_data.py`（唯一写者，增量合并，快照比对 ALERT） |
| DATA_VERSION 聚合指纹 | `build_manifest.py`；`c20c4abc4836f7…`；252,838 行 / 8 文件 |
| 22 项数据审计 | `audit_data.py`（`reports/audit_report.json`） |
| 三段切分 + 半开区间语义 | `split_config.yaml` + `split_engine.validate_split` + `utils.slice_range` |
| 段清单产物 | `data/processed/{IS_Train,IS_Validate,OOS}/segment_manifest.json` |
| 防前视信号 | `walk_forward.build_signals` 强制 `.shift(1).fillna(False).astype(bool)` |
| **WFO 引擎（rolling + expanding）** | `walk_forward.py` 1,218 行；`experiments/*_windows.csv` 25 列 |
| **WFE 计算 + 分母保护** | `wfe = oos/is`；`UNSTABLE_DENOMINATOR` 实测触发（WF_05，|IS|=0.084<0.1） |
| **WFE 聚合（mean/median/min/max）** | `aggregate`：-1.7550 / 0.6579 / -17.597 / 4.5257 |
| **OOS 隔离独立验证器** | `verify_isolation.py` 6 项检查，不信任自报标志 |
| **失败 trial 全量保留** | `is_trials.csv` 420 行含 `eligible=False` |
| 配置来源解析 + 回退 | `utils.resolve_config_path` / `is_usable_config_file`（0 字节视为未填） |
| 边界策略 `strict/trim/off` | `--boundary-policy`；实测 strict 越界 0 |
| 台账 append-only | `results.tsv` 6 行 + `log_result.py`（18 列契约） |
| 确定性执行（实测） | WFO `is_trials.csv` sha256 逐字节一致；FT 3 次结果一致 |
| 5 个绩效指标 | `run_backtest`：total_return / sharpe / max_drawdown / trades / win_rate |

## B. Partially Implemented

| 组件 | 已存在 | 缺失 |
|---|---|---|
| Sharpe | 标量计算 | 方法论文档（RF rate / 年化 / 频率 / 缺失值处理） |
| Max Drawdown | 标量 | duration / recovery / worst period / 分布 |
| IS / Validation / OOS 三段 | 三段均已切分并落 manifest | **IS_Validate 无任何评估消费者**；无三段对比 |
| OOS 锁 | manifest JSON 声明 | **执行层强制（无代码守卫）**；IS_Validate 解锁前提未实现 |
| Transaction Costs | 作为 VBT 入参生效 | 作为**输出指标**上报；无独立成本核算 |
| WFE 集成 | 逐窗 + 聚合 5 字段 + 2 个状态计数 | `wfe_status_counts` 结构、`wfe_distribution`、**任何下游消费者** |
| Reproducibility | `data_version` + `env` + 确定性实测 | `code_version` / `strategy_version` / `evaluation_method_version` / `random_seed` / `reproducibility_status` |
| Rerun 对比 | OOS `total_return` 单指标 `np.isclose` | 全指标 + tolerance 契约化 |
| DATA_LEAKAGE 检测 | 仅 OOS 泄漏标志 | lookahead 独立检测、survivorship、timestamp errors |
| Evaluation Output | WFO JSON 有 ~10/66 契约字段 | 47 个契约字段 |
| Tests | `--self-test` + `verify_isolation` + 一次性验收材料 | **`tests/` 目录、pytest 配置、单元/集成/负例测试** |
| Equity Curve | VBT 可算 | **落盘**、rolling metrics、inactivity、deterioration |
| Trial Count | `n_param_combos` + `is_trials.csv` 可间接重建 | 6 个分项、跨实验累计、**权威来源** |

## C. Documentation Only

**（协议/提示词要求，但无任何可执行实现）**

| 要求 | 文档出处 | 代码证据 |
|---|---|---|
| Monte Carlo 全套（16 子项） | 协议 §14；EVAL §17-18；`prompt/evaluate-strategy.md` §5 | `grep -ri monte` → 0 |
| Parameter Stability（±20%、阈值、`PARAMETER_INSTABILITY`） | 协议 §17；EVAL §19-20；prompt §6 | `grep param_stability` → 0 |
| DSR（含 `deflated-sharpe` 调用示例） | 协议 §13.1；EVAL §25；prompt §9 | 库未安装；`grep dsr` → 0 |
| Regime Analysis（bull/bear/vol/trend/risk-on） | 协议 §18；EVAL §26；prompt §11 | `grep regime` → 0 |
| Stress Testing（9 项）+ Cost Sensitivity（3 档） | 协议 §22/§23；EVAL §27-28；prompt §10 | `grep stress` → 0 |
| Concentration Analysis（8 项） | 协议 §29；EVAL §29；prompt §12 | `grep concentration` → 0 |
| Multiple Testing 跟踪 | 协议 §12；EVAL §23 | `grep trial_count` → 0 |
| Trial Count 治理（6 分项 + 权威源） | 协议 §12.1/§24；EVAL §24 | 无 Experiment Registry |
| Failure Conditions（9 项） | 协议 §32；EVAL §32 | `grep failure_condition` → 0 |
| Evaluation Status（6 枚举） | EVAL §5 | `grep NOT_PERFORMED` → 0 |
| Evaluation Tier（3 档） | EVAL §4 | `grep evaluation_tier` → 0 |
| Evidence Assessment（7 维度 4 强度） | EVAL §36 | 无 |
| Output Contract §42（66 字段） | EVAL §42 | ≈15% |
| 最终报告 25 节结构 | EVAL §43；`prompt/generate-report.md` | 无生成器代码 |
| Return Distribution（skew/kurt/tails） | 协议 §11；EVAL §13 | `grep skew\|kurtosis` → 0 |
| Strategy Complexity（8 字段） | EVAL §31 | 全部缺失 |
| Risk of Ruin | 协议 §14；EVAL §14 | `grep ruin` → 0 |
| Factor Exposure / Correlation / Capacity | 协议 §19/§20/§21 | 无实现 |

## D. Completely Missing

**（无任何实现痕迹 —— 无代码、无配置、无产物）**

1. `scripts/` 中**无 evaluation / metrics / robustness / statistical 模块**。
2. **无 `tests/` 目录**，无 pytest/unittest 基础设施。
3. 无 CAGR / Sortino / Calmar / Profit Factor / Volatility / Turnover / AvgWin / AvgLoss。
4. 无 Risk Metrics 层（11 项中 10 项全缺）。
5. 无 trade-level 明细落盘。
6. 无 equity curve 落盘。
7. 无任何 Evaluation Output 契约产物（§42 缺 47/66 字段）。
8. 无报告生成器代码。
9. 无 Experiment Registry / Discovery Log（协议 §24 指定的 Trial Count 权威源）。
10. 无 `scipy.stats` 使用（scipy 已装但未用于 skew/kurt/统计检验）。
11. `statsmodels` 未安装；`deflated_sharpe` 未安装。
12. 无 `code_version`（git SHA）注入机制。

## E. Unknown

**（仓库证据不足以判定）**

1. **Trial Count 的"应有"权威来源**：协议指向 Experiment Registry / Records / Discovery Log，
   但项目**没有设计过**这些组件中的任何一个。是"尚未实现"还是"架构上不需要"，
   需人工裁定。
2. **`annualization_factor` 字段的语义**：`walk_forward_rolling.json` 中存在该字段，
   但**无证据表明它参与 Sharpe 计算**（VBT 自行年化）。
   是"预留字段"还是"失效字段"，无法从代码判定。
3. **`boundary_semantics` 字段内容**：存在但未被任何消费者读取，用途不明。
4. **`refit_frequency: "per_window"`**：配置中存在，**代码不读取**（此前裁定为"保留不实现"）。
   是否有意为之，需确认。
5. **评估的 `evaluation_tier` 应有取值**：当前 4 个历史实验（`EXP-20260922-01..04`）
   与 smoke（`-06`）均未声明 tier，无法判定它们是 EXPLORATORY 还是其他。
6. **`configs/search_space.yaml` 的 `max_trials_total: 16` / `max_candidates: 3`**：
   无脚本读取（与此前记录一致），是否为失效声明无法判定。

---

## 28. Minimum Missing Set

**优先级 = 实现风险，不是策略质量。不给出任何主观策略评分。**

### P0 — blocks credible evaluation（阻断可信评估）

| # | 缺项 | 为何 P0 |
|---|---|---|
| P0-1 | **Risk Metrics 层**（duration/recovery/vol/tail/worst_period） | 协议 §14 要求 11 项，仅 1 项。风险层是证据层级中"Robustness"的必要输入 |
| P0-2 | **核心绩效指标补齐**（CAGR / Sortino / Calmar / Volatility / Profit Factor / AvgWin / AvgLoss / Turnover） | EVAL §38「Minimum Evaluation Set」明确列为候选级最低要求 |
| P0-3 | **Sharpe/Sortino 方法论文档化**（RF rate / 年化 / MAR / 频率 / 缺失值） | 协议 §8/§9 强制。没有它，Sharpe 值不可解释、不可跨实验比较 |
| P0-4 | **Evaluation Output 契约**（§42 结构化输出） | 当前 15% 覆盖。**这是所有下游层的前置依赖** |
| P0-5 | **Evaluation Status 枚举 + 消除静默 NaN** | 协议 §5 / Rule 11。当前 `run_backtest` 用 `NaN` 静默表示失败，违反红线 |
| P0-6 | **IS_Validate 段评估消费者** | 三段中一段完全无消费者；协议 §15 要求三段对比；且它是 OOS 解锁前提 |

### P1 — required for candidate-level evaluation（候选级评估必需）

| # | 缺项 | 依据 |
|---|---|---|
| P1-1 | Monte Carlo（含方法/seed/模拟数/百分位约定） | 协议 §14；EVAL §17-18；Rule 3 |
| P1-2 | Parameter Stability（扰动 + ≤30% 阈值 + `PARAMETER_INSTABILITY`） | 协议 §17；EVAL §19-20；Rule 4 |
| P1-3 | Multiple Testing + **Trial Count 权威源 + 6 分项** | 协议 §12/§24；EVAL §23-24；Rule 6 |
| P1-4 | DSR（依赖 P1-3 + skew/kurt） | 协议 §13；EVAL §25；Rule 7 |
| P1-5 | Cost / Execution Sensitivity（Base/Higher/Severe 三档） | 协议 §28；EVAL §28 |
| P1-6 | Failure Conditions 检测（9 项中至少 DATA_LEAKAGE 全集 / LOOKAHEAD / NON_REPRODUCIBLE） | 协议 §32；Rule 9 |
| P1-7 | `code_version` / `strategy_version` / `evaluation_method_version` 注入 | 协议 §33/§55 |

### P2 — required for final research quality（最终研究质量必需）

| # | 缺项 |
|---|---|
| P2-1 | Regime Analysis（客观定义 + 分档绩效/风险/笔数） |
| P2-2 | Stress Testing（9 项）+ `UNREALISTIC_EXECUTION` 标记 |
| P2-3 | Concentration Analysis（Top1/Top5 + year/month/asset/regime/event/param） |
| P2-4 | Equity Curve + Rolling Metrics（rolling sharpe/return/vol + inactivity + deterioration） |
| P2-5 | Return Distribution（skew / kurtosis / tail losses） |
| P2-6 | Evidence Assessment（7 维度 × 4 强度）+ 报告生成器 |
| P2-7 | `failure_conditions` / `invalidation_flags` / `evidence_assessment` / `evaluation_status` 输出字段 |

### P3 — optional improvement（可选改进）

| # | 缺项 |
|---|---|
| P3-1 | OOS 锁的执行层强制（代码守卫 + 读取告警） |
| P3-2 | Strategy Complexity（8 字段） |
| P3-3 | Risk of Ruin（条件已部分满足，见 §18） |
| P3-4 | Factor Exposure / Correlation / Capacity & Liquidity |
| P3-5 | trade-level 明细落盘（支撑集中度与分布分析） |
| P3-6 | `tests/` 目录 + pytest + 数值正确性/边界/负例测试 |
| P3-7 | 清理 `Unknown` 项（预留字段、失效配置） |

---

## 29. Recommended Implementation Order

### 29.1 推荐顺序

协议审计建议的默认顺序为：
> schema → 核心指标 → 分段评估 → Monte Carlo → 参数稳定性 → WFA/WFE 集成 →
> Trial Count → DSR → regime/stress/concentration → 复现性 → 报告集成

**仓库证据支持该顺序，但需要 3 处调整，理由如下：**

| 调整 | 原位置 | 新位置 | 理由（仓库证据） |
|---|---|---|---|
| **A. 前置「消除静默 NaN」** | — | **插在最前（第 0 步）** | `walk_forward.py:173-199` 当前用 `NaN` 表示失败。若不先解决，后续所有指标实现都会继承同一缺陷，返工成本高。这是"改一处"的窗口期。 |
| **B. 评分段评估提前** | 第 3 位 | **第 2 位（紧随 schema）** | `IS_Validate` 当前**无任何消费者**（§24 证据）。它是 OOS 解锁的前提条件，也是三段对比表的必需输入。若后置，则 Monte Carlo / Stability 都只能在 IS_Train 上跑，口径错误需重做。 |
| **C. 复现性版本锚点提前** | 第 10 位 | **第 4 位（在稳健性之前）** | `code_version` / `strategy_version` / `eval_method_version` 是**每个**后续组件的日志必需字段。后置会导致所有稳健性产物都缺版本锚点，不得不重跑。 |

### 29.2 调整后的安全实施顺序

```
0. 消除静默 NaN + 引入 Evaluation Status 枚举      （P0-5，前置，避免返工）
   ↓
1. Evaluation Output Schema（§42 契约骨架）        （P0-4，定义好"写什么"）
   ↓
2. 核心绩效指标补齐（15 项）+ 方法论文档化          （P0-2, P0-3）
   ↓
3. 分段评估：补 IS_Validate 消费者 + 三段对比       （P0-6）
   ↓
4. Risk Metrics 层（MDD 全套 + Vol + Tail + Worst） （P0-1）
   ↓
5. Reproducibility 版本锚点（code/strategy/eval）   （P1-7，调整 C）
   ↓
6. Monte Carlo                                       （P1-1）
   ↓
7. Parameter Stability                               （P1-2）
   ↓
8. WFA / WFE 集成（把已有 JSON 接入 schema 与消费者）（P1，已有底子，成本低）
   ↓
9. Trial Count 治理（权威源 + 6 分项）                （P1-3）
   ↓
10. DSR（依赖 9 + skew/kurt）                        （P1-4）
   ↓
11. Cost / Execution Sensitivity                     （P1-5）
   ↓
12. Failure Conditions 检测 + 输出字段               （P1-6）
   ↓
13. Regime / Stress / Concentration                  （P2-1~3）
   ↓
14. Equity Curve / Rolling / Return Distribution     （P2-4, P2-5）
   ↓
15. Evidence Assessment + 报告集成                    （P2-6, P2-7）
   ↓
16. tests/ 目录 + 数值/边界/负例测试                  （P3-6）
   ↓
17. OOS 锁执行层强制 + 复杂度 + Ruin（可选）          （P3-1~3）
```

### 29.3 成本最低的快速收益（已有底子，改动量小）

| 项 | 现状 | 需做的工作 |
|---|---|---|
| WFA/WFE 集成 | JSON 已有 5 个 WFE 聚合字段 + 状态计数 | 接入 schema + 加 `wfe_status_counts` 结构 + `wfe_distribution` |
| 复现性 | 已有 `data_version` + `env` + 确定性实测 | 加 3 个版本字段注入 |
| 确定性测试 | `verify_isolation` 检查 4 已存在 | 从单指标扩到全指标 + tolerance 契约化 |

**这三项是"已有 80%，只差接线"的状态，应优先收割，而非从零开始。**

---

## 30. 最终结论

### 30.1 一句话总结

> **本项目当前实现了"数据基础设施 + WFO 引擎 + OOS 隔离验证"三块，
> 但 Evaluation Contract 要求的"评估系统"——风险层、稳健性层、统计层、
> 输出契约层、报告层——基本尚未开始。**

### 30.2 Evaluation Contract 覆盖度量（按 7 大层）

| 层 | 成熟度 | 说明 |
|---|---|---|
| 数据完整性 | 🟢 **~90%** | RAW 不可变 + DATA_VERSION + 22 项审计 |
| OOS 完整性 | 🟡 **~65%** | 隔离逻辑正确且有独立验证器；但锁是声明式、IS_Validate 无消费者 |
| 绩效指标 | 🔴 **~25%** | 5/15，且 Sharpe 方法论未文档化 |
| 风险指标 | 🔴 **~10%** | 仅 MDD 标量 |
| 稳健性 | 🔴 **~20%** | WFA/WFE 完整；Monte Carlo/Stability/Regime/Stress 全缺 |
| 统计有效性 | 🔴 **0%** | Multiple Testing / Trial Count / DSR 全缺 |
| 输出与报告 | 🔴 **~5%** | 契约 ~15%，无生成器 |

### 30.3 审计纪律声明

- ✅ 未修改任何源码 / 配置 / 研究日期 / IS·Validation·OOS 边界 / OOS 锁 / 策略代码
- ✅ 未创建策略；未启动研究实验；未运行 OOS 选参
- ✅ 未改动 Trial Count；未伪造任何输出
- ✅ 未重新解释缺失实现为"已成功实现"
- ✅ 全部结论均附代码位置或产物路径证据

**本报告是事实基线，不是改进方案。实施须另行授权。**

---

*Report generated by Evaluation Implementation Auditor — read-only audit.*
