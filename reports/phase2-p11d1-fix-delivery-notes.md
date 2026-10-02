# P11-D1 修复交付报告 —— 收益率序列与权益曲线断链

- **日期**：2026-09-25
- **授权**：用户任务书「授权：修复 P11-D1（收益率序列与权益曲线断链），重算已有证据」
- **变更清单**：`reports/phase2-p12-changed-files.json`（`phase: PHASE_2_P12`）
- **注解（台账留痕）**：`reports/phase2-p11d1-fix-annotation.json`
- **重算产物**：`reports/phase2-p11d1-recompute/p11d1_recompute.json`
- **性质**：**patch 级缺陷修复**（非新裁定）⇒ 协议 `1.0.5` → `1.0.6`

---

## 1. 改了什么

### 1.1 根因

`evaluate_true_oos`（`oos.py`）与 `run_is_validate`（`is_validate.py`）都接受 `equity=`
注入真实策略权益，但 `returns` **始终**来自标的：

```python
# 修复前（oos.py:355 / is_validate.py:468）
returns = close.pct_change().fillna(0.0)     # <- 永远 = 买入并持有
equity  = _resolve_equity(equity, close, cap, segment=...)  # <- 调用方注入的权益
```

而 P1 指标**分工消费**这两个字段：

| 字段 | 消费它的指标 |
|---|---|
| `equity` | `total_return`、`cagr`、`max_drawdown`、`calmar`、回撤族、`exposure` |
| `returns` | `sharpe`、`sortino`、`volatility`、`downside_deviation`、`skewness`、`kurtosis_*` |

⇒ 同一份产出里，「收益类」指标描述策略，「风险调整类」指标描述标的买入并持有。
读者会把后者当成该策略的风险调整收益 —— **那是错的**。

### 1.2 修复

新增唯一共享助手 `quantlab.evaluation.contracts.derive_returns_from_equity(equity, close)`：

```python
src = equity if equity is not None else close
return pd.Series(src, dtype="float64").pct_change().fillna(0.0)
```

- `equity is None` → `close.pct_change().fillna(0.0)` —— **逐位保持原行为**（向后兼容）；
- `equity` 给出 → `equity.pct_change().fillna(0.0)` —— 与注入权益同源。

两个端点均改为调用它，并把 `returns` 的赋值**移到 `_resolve_equity` 之后**
（顺序是语义的一部分：必须先知道最终生效的 equity 才能推 returns）。

| 文件 | 改动 | 版本 |
|---|---|---|
| `scripts/quantlab/evaluation/contracts.py` | 新增 `derive_returns_from_equity`（+ 导出） | — |
| `scripts/quantlab/evaluation/oos.py` | 改用它；赋值移至 `_resolve_equity` 后 | `P3-OOS-0.1.0` → `0.1.1` |
| `scripts/quantlab/evaluation/is_validate.py` | 同构修复 | `ISV-0.3.0` → `0.3.1` |
| `scripts/quantlab/evaluation/__init__.py` | 导出新助手 | — |

**未改动**：判定逻辑（`IS_VALIDATE_PASSED` 仍是纯流程完整性，入参无任何指标数值）、
指标数学、协议裁定、四份生产台账。

### 1.3 缺陷的最强指纹

修复前，**两个完全不同的策略**在同一段上得到**逐位相同**的收益类指标：

| | MA 交叉（趋势跟随） | 均值回归 | 相同？ |
|---|---|---|---|
| IS_Train `sharpe`（修复前） | `1.2625326439065951` | `1.2625326439065951` | **完全相同** |
| OOS `sharpe`（修复前） | `-0.4264445684348114` | `-0.4264445684348114` | **完全相同** |

—— 因为它们描述的都是 BTC 买入并持有，与策略无关。

---

## 2. MA 与均值回归：修复前后 Sharpe / Sortino / DSR 对比

> `before` = 修复前口径 `returns=close.pct_change()`；`after` = 修复后口径 `returns=equity.pct_change()`。
> 权益曲线**同一份**（未变），故 `total_return`/`max_drawdown`/`cagr`/`calmar` 两口径**完全相同**（已在重算中作为对照硬断言）。

### 2.1 MA 交叉（`EXP-20260925-01-ma-first-pass`）

| 段 | 指标 | 修复前 | 修复后 | 变化 |
|---|---|---|---|---|
| IS_Train | `sharpe` | `1.2625326439` | `-0.8904189066` | **符号翻转** |
| IS_Train | `sortino` | `1.7799246621` | `-1.2688877336` | **符号翻转** |
| IS_Train | `volatility` | `0.5327351057` | `0.3630407037` | −31.9% |
| IS_Validate | `sharpe` | `2.8491965454` | `-0.2043485110` | **符号翻转** |
| IS_Validate | `sortino` | `4.1699695388` | `-0.3052110373` | **符号翻转** |
| IS_Validate | `volatility` | `0.4161153084` | `0.3058688248` | −26.5% |
| **OOS** | **`sharpe`** | **`-0.4264445684`** | **`-1.8576715116`** | −335.6% |
| **OOS** | **`sortino`** | **`-0.5973750463`** | **`-2.6418129766`** | −342.2% |
| **OOS** | `volatility` | `0.4194045073` | `0.2813150522` | −32.9% |

**OOS 的 equity 类指标（未受本缺陷影响，两口径相同）**：
`total_return=-0.4819393245`、`max_drawdown=-0.5921795730`、`cagr=-0.4300608812`、`calmar=-0.7262339007`。

### 2.2 均值回归（`EXP-20260925-02-mr-second-pass`）

| 段 | 指标 | 修复前 | 修复后 | 变化 |
|---|---|---|---|---|
| IS_Train | `sharpe` | `1.2625326439` | `-7.9540326094` | **符号翻转** |
| IS_Train | `sortino` | `1.7799246621` | `-9.9951721532` | **符号翻转** |
| IS_Train | `volatility` | `0.5327351057` | `0.3232207398` | −39.3% |
| IS_Validate | `sharpe` | `2.8491965454` | `-8.4994117313` | **符号翻转** |
| IS_Validate | `sortino` | `4.1699695388` | `-10.7470244918` | **符号翻转** |
| IS_Validate | `volatility` | `0.4161153084` | `0.2614426435` | −37.2% |
| **OOS** | **`sharpe`** | **`-0.4264445684`** | **`-10.7174686376`** | **−25.1 倍** |
| **OOS** | **`sortino`** | **`-0.5973750463`** | **`-12.9012721486`** | **−21.6 倍** |
| **OOS** | `volatility` | `0.4194045073` | `0.2561868222` | −38.9% |

**OOS 的 equity 类指标（未受本缺陷影响）**：
`total_return=-0.9612699882`、`max_drawdown=-0.9614083505`、`cagr=-0.9379211010`、`calmar=-0.9755699548`
—— 与 `true_oos_evaluation.json` **逐位一致**（见 §4 完整性核对）。

### 2.3 DSR —— **未被本缺陷污染，数值不变**

| 实验 | `dsr_n` | `dsr.value` | `sr_per_bar` | 是否需重算 |
|---|---|---|---|---|
| MA | 2 | `0.06508684163245033` | `-0.009513543753470632` | **否** |
| MR | 2 | `2.284624110567831e-22` | `-0.08498363712469136` | **否** |

**任务书原假设「DSR 数值不可信」需要修正** —— 经查证与交叉验证，DSR **本就正确**：

1. DSR 输入来自 `strategies.bar_returns(close, tgt, fees, slippage)`（策略逐 bar 收益，
   `pos_t = target_{t-1}`），**从不经过**被污染的端点；
2. `run_dsr_wiring.py` 是由 `rets` **正向构造** equity（`(1+rets).cumprod()*capital`），
   方向与缺陷相反；
3. **独立交叉验证**（`p11d1_recompute.json#dsr_cross_check`）：

   | 实验 | DSR `per_bar_sharpe` | ×√8760 期望 | 端点（修复后）`sharpe` | 相对误差 |
   |---|---|---|---|---|
   | MA | `-0.009513543753470632` | `-0.8904189065844194` | `-0.8904189065843889` | `3.4e-14` |
   | MR | `-0.08498363712469136` | `-7.954032609407952` | `-7.954032609407795` | `2.0e-14` |

   修复后的端点口径与独立 DSR 口径**在浮点精度内完全一致** ⇒ 同时证明
   「修复正确」与「DSR 从未被污染」。

> 这是一个**互相印证的闭环**：修复后的端点（由 equity 反推 returns）与 DSR 的
> 独立路径（由 target 推 bar returns）算出同一个 Sharpe。若修复方向错了，
> 这两条独立路径不可能对上。

---

## 3. 性质裁定（**不注册 trial / 不增 dsr_n**）

本次重算是**后处理修正**，逐条裁定如下（亦写入 `phase2-p11d1-fix-annotation.json`）：

| 问题 | 裁定 | 理由 |
|---|---|---|
| 算不算新查看 OOS 数据？ | **不算** | 权益曲线未变；只是对已有数据的收益序列做同源修正 |
| 算不算新选择机会？ | **不算** | 未评估任何新参数候选 |
| 注册新 trial？ | **不注册** | 协议 §2.4：计入 N 的是「参数候选评估」（T-01/T-02/T-07）。把「修正一处算错的除法」算作「又试了一个策略」会**虚增 N** 并污染多重检验校正 |
| `dsr_n` 是否增加？ | **不增加**（保持 2） | 同上 |
| 重跑 IS_Validate / PARAMETER_FROZEN？ | **不重跑** | one-shot 已合法消费；撤销不重开窗口 |
| 新建 `experiment_id`？ | **不新建** | 无新实验 |
| 旧数值是否覆写？ | **不覆写** | 旧数值本身是事实的一部分——「这个系统曾经算错过」值得留痕；静默覆写会抹掉缺陷的存在证据 |

**台账处理**：`experiments/trial_ledger.tsv` 是 **38 列固定 schema 的 append-only** 文件，
本修复不产生新 trial ⇒ **不追加行**（保持 2 行 / 38 列，`dsr_n=2`）。
留痕改由**独立注解文件** `reports/phase2-p11d1-fix-annotation.json` 承担 ——
既记录了 before/after 与修复原因（`P11-D1 fix`），又不必为一次修正改动固定 schema。
四份生产台账（`trial_ledger.tsv` / `is_validate_ledger.json` /
`param_freeze_ledger.json` / `oos_evaluation_ledger.json`）**哈希均未变**。

---

## 4. 重算的完整性核对（证明是「后处理」而非「重新模拟」）

重算时的权益曲线由策略模块 `build_equity_for_segment`（**同一函数、同一参数、同一成本**）
确定性重建，并与生产记录逐位比对：

| 路径 | 重算值 | 生产记录 | 来源 | 一致 |
|---|---|---|---|---|
| MA IS_Train `total_return` | `-0.3843792635373804` | `-0.3843792635373804` | `phase2-dsr-01/…json#row_performance` | ✅ |
| MA IS_Train `max_drawdown` | `-0.5059805126181058` | `-0.5059805126181058` | 同上 | ✅ |
| MR IS_Train `total_return` | `-0.9620185563712342` | `-0.9620185563712342` | `phase2-dsr-02/…json#row_performance` | ✅ |
| MR OOS `total_return` | `-0.9612699882434413` | `-0.9612699882434413` | `phase2-real-strategy-02/true_oos_evaluation.json` | ✅ |
| MR OOS `max_drawdown` | `-0.9614083504593264` | `-0.9614083504593264` | 同上 | ✅ |
| MR OOS `cagr` | `-0.9379211009989867` | `-0.9379211009989867` | 同上 | ✅ |
| MR OOS `calmar` | `-0.9755699547969203` | `-0.9755699547969203` | 同上 | ✅ |

⇒ 重建的权益曲线与生产**逐位一致** ⇒ before/after 对照有效。

重算脚本内另有两条**硬不变量**（不满足即抛 `AssertionError`）：

1. **equity 类指标在两种 `returns` 口径下必须完全相同**（证明差异只来自 `returns`）；
2. `dsr_cross_check.all_match` —— 端点（修复后）Sharpe == DSR `per_bar_sharpe × √af`。

---

## 5. 测试结果

### 5.1 新增/翻转的测试（`tests/regression/test_p11_equity_returns_consistency.py`）

修复前该文件是 **4 项 `xfail(strict=True)`**（缺陷在 ⇒ 绿；修好 ⇒ strict XPASS 变 FAIL，
强制翻转）。本轮**已翻转**为 **13 项正断言**（11 项功能断言 + 2 项**元测试**）：

| # | 测试 | 断言什么 |
|---|---|---|
| 1 | `test_derive_returns_none_equity_preserves_legacy_buy_and_hold_bit_for_bit` | `equity=None` 时**逐位**等于旧公式（向后兼容契约） |
| 2 | `test_derive_returns_from_injected_equity_tracks_equity_not_close` | 注入 equity 时由 equity 决定，且**不等于**买入并持有 |
| 3 | `test_derive_returns_first_bar_is_zero_from_lack_of_prior_value` | 首 bar 记 0（无前值语义） |
| 4 | `test_endpoint_binds_returns_to_injected_equity[oos.py]` | **静态断言**：端点内 `returns` 赋值必须引用 `equity` |
| 5 | `test_endpoint_binds_returns_to_injected_equity[is_validate.py]` | 同上 |
| 6 | `test_endpoint_resolves_equity_before_deriving_returns[oos.py]` | **顺序断言**：`returns` 赋值必须在 `_resolve_equity` 之后 |
| 7 | `test_endpoint_resolves_equity_before_deriving_returns[is_validate.py]` | 同上 |
| 8 | **`test_sharpe_from_derived_returns_matches_equity_rolling_returns`** | **user 要求的不变量**：相同持仓下，由 equity 反推的收益算出的 Sharpe == 用权益曲线直接算的滚动收益 |
| 9 | `test_sharpe_from_equity_returns_is_not_the_buy_and_hold_sharpe` | 负向复现：两个口径必须不同 |
| 10 | `test_two_equities_with_same_index_produce_different_sharpe_when_returns_track_equity` | 两策略必须不同；同时反证「都塞 close 则相同」 |
| 11 | `test_is_validate_real_endpoint_sharpe_follows_injected_equity` | **端到端**：跑真实 `run_is_validate`（合成段），Sharpe 随注入权益变化 |
| 12 | `test_renamed_tests_are_documented_and_not_silently_deleted` | **元测试**：`_RENAMED_TESTS` 登记改名（防「改名 = 静默删除」） |
| 13 | `test_no_xfail_strict_pins_remain_after_p11d1_fix` | **元测试**：剥离 docstring 后源码不得残留 `xfail`（防「修好后留死钉子」） |

第 8 项逐字对应授权范围第 5 条：

> 「至少覆盖『相同持仓下，用修复后的收益率计算 Sharpe，结果应该和用权益曲线直接算的滚动收益率一致』这个不变量」

**关于第 4/5 项的抽取逻辑修正（修复过程中发现的测试缺陷 P11-D6）**：
旧抽取器用 `startswith("returns=")` 一并吞掉 `build_input_from_arrays(returns=returns, …)`
这类**关键字实参**（形如 `returns=returns,`，不是赋值），导致「修复后仍误报违规」。
已改为只认赋值语句（显式排除 `returns=` 关键字实参），并新增第 6/7 项把**赋值顺序**也钉住。

**第 13 项的自指缺陷（P11-D10）**：该断言扫描本文件源码是否残留 `xfail`，但其**函数名本身**
含 `xfail` 子串 ⇒ 断言把自己扫中，**首跑即 FAIL**。已改为「搜寻词拼接构造 + 排除本测试自身 `def` 行」。

### 5.2 全量测试结果

> 以下为 **P12 终态实测**（`--junitxml` 解析，非 PTY 摘要）。

| 项目 | 数值 |
|---|---|
| 全量（P12 终态） | **959 例 = 957 passed / 0 failed / 0 errors / 2 skipped** |
| P11 时代守卫模块 | 75 例（`_g.xml` 实测） |
| 本守卫模块（P12） | **78 例**（+4 新增 P12 专项 +1 去重合并 −2 重复参数化项 = **净 +3**） |
| 本测试文件（P11 → P12） | **4 → 13**（4 项 `xfail` 钉子翻转 + 9 项新增） |
| skip 变化 | P11 时代 7 → 现 2：4 项 `xfail(strict)` 钉子翻转为正断言（不再计 skip） |
| 协议套件 | 126 passed / 0 failed（未变） |
| 守卫套件 | 78 passed / 0 failed |

**净增量归因（按模块计数、逐项可核）**：`test_p11_equity_returns_consistency.py` **+9**；
`test_wfo_regression.py` **+3**；其余模块 **0 变化**。⇒ 总增 **+12**。
（按 `(classname, name)` 集合差核对为**唯一口径**；无重复项、无未登记改名。）

**无测试消失**：按 `(classname, name)` 集合差核对。唯一改名
`test_sharpe_reflects_strategy_returns_not_buy_and_hold`
→ `test_sharpe_from_equity_returns_is_not_the_buy_and_hold_sharpe` 已登记进 `_RENAMED_TESTS`（§4），
**非静默删除**；断言被替换为**严格更强**的版本（同时含正例与负例），未弱化。
另有 2 项 `test_untouched_files_match_frozen_baseline[oos.py0|oos.py1]`
→ 合并为单条 `[oos.py]`（**去重**，非删除：同一文件原先被重复参数化两次）。

---

## 6. 哈希守卫接续（P11 → P12）

新增 `reports/phase2-p12-changed-files.json`（`phase: PHASE_2_P12`），接续 P11 端点。

| 文件 | `sha256_before`（来源） | `sha256_after` |
|---|---|---|
| `scripts/quantlab/evaluation/contracts.py` | `fe47dd388c…`（P4 端点） | `d14c555370…` |
| `scripts/quantlab/evaluation/oos.py` | `8ab1d41ca1…`（P9 端点） | `d9af71951f…` |
| `scripts/quantlab/evaluation/is_validate.py` | `55e4397cba…`（P9 端点） | `9f43d8be9b…` |
| `scripts/quantlab/evaluation/__init__.py` | `95617f439a…`（P8 端点） | `359d756a59…` |
| `tests/regression/test_p11_equity_returns_consistency.py` | `d08120f0ea…`（P11 `added`） | `d39847c7c7…` |
| `tests/regression/test_wfo_regression.py` | 自指（豁免） | `PLACEHOLDER_SELF_REFERENTIAL` |

守卫更新内容：

1. 新增 `_phase2_p12_changed_files()`；`_authorized_change` 与 `_prev_endpoint_hash`
   的优先级头部插入 `PHASE_2_P12`（**P12 > P11 > P10 > …**）；
2. `test_untouched_files_match_frozen_baseline` 增加 `PHASE_2_P12` 分支；
3. 在 P4–P11 各 declared-changes 测试中插入 `successor12` 检查块
   （**含 `changed` 与 `added` 两个循环**），否则被授权的后续改动会被误判为漂移；
4. 新增 P12 专项测试（见下）。

**首次纳入守卫的文件**：
- `scripts/recompute_p11d1_metrics.py`（本轮新增，`covered_by_hash_guard: false`，**下轮**正式纳入）；
- `knowledge/phase2-canonical-protocol.md`（**首次纳入**，`sha256_before` 留空 + `baseline_note`）。

---

## 7. 修复过程中发现的新缺陷

| # | 缺陷 | 严重度 | 状态 |
|---|---|---|---|
| **P11-D6** | `tests/regression/test_p11_equity_returns_consistency.py` 的静态抽取器把**关键字实参** `returns=returns,` 误当赋值 ⇒ 修复后仍报违规（**测试自身的缺陷**，会导致「修好了但测试说没修好」）。 | 中（仅测试，不致产品错误；但会误导未来实践者） | ✅ **本轮已修**（只认赋值语句 + 新增顺序断言） |
| **P11-D7** | 端点内 `returns` 的**赋值顺序**负载语义（必须在 `_resolve_equity` 之后），但**原先无任何断言覆盖顺序** —— 未来重构若把赋值挪回 `_resolve_equity` 之前，静态断言仍会通过（因为文本里仍含 `equity` 字样）。 | 中（静默回归风险） | ✅ **本轮已修**（新增 `test_endpoint_resolves_equity_before_deriving_returns` 参数化 2 项） |
| **P11-D8** | `reports/phase2-p11-changed-files.json` 的 `not_modified_evidence` 是**扁平字符串列表**，**不记哈希** ⇒ 无法从该清单直接证明「这些文件当时未变」。本轮改动了其中 4 个文件，只能靠守卫回退到 P4/P8/P9 端点取证。 | 低（守卫链条仍可追溯；但清单自证力弱） | ⚠️ **登记，未修**（改清单形态属 schema 变更，需新裁定） |
| **P11-D9** | 重算脚本首版用了 `utils.load_split_config()`，而 RAW 加载需 `utils.load_config()`（前者返回空 dict，导致 `FileNotFoundError`）。**两个加载器名字相近、职责不同，无任何文档或断言区分**。 | 低（一次性踩坑） | ⚠️ **登记，未修**（属 API 命名/文档问题） |
| **P11-D10** | **静态源码断言的「自指陷阱」**：新增的 `test_no_xfail_strict_pins_remain_after_p11d1_fix` 扫描本文件源码中是否残留 `xfail`，但其**函数名本身**含 `xfail` 子串 ⇒ 断言自己把自己扫中，**首跑即失败**。这与 P11-D6 同源：**断言「源码不含 X」时，若测试/文件名/注释含 X，会自证失败**。 | 中（测试自身的逻辑缺陷；任何「源码不含 X」类断言都可能复现） | ✅ **本轮已修**（搜寻词用拼接构造 + 排除本测试自身 `def` 行） |

**衍生方法论（写入 §9）**：凡断言「源码不含子串 X」，X 的**字面量**必须与**该断言所在的标识符/文件名/文档**解耦 —— 否则「描述缺陷的代码」会被当成「缺陷本身」。这是 P11-D6（关键字实参误判）之外的**第二类自指误报**，两者合起来说明：**元测试（测试自己的测试）比普通测试更容易自指**。

**重要修正 —— 任务书假设的更正**：
> 任务书称「目前两次实验的 Sharpe/Sortino/**DSR** 数值不可信」。
> 经查证：**Sharpe/Sortino 确实不可信**（已修复重算），但 **DSR 本就正确**
> （§2.3 的两条独立证据）。这不是反驳，而是把「影响面」界定清楚 ——
> 避免把一个只影响报告展示的缺陷，误记为「统计依据也错了」。

---

## 8. 明确不做的事（遵守授权边界）

- ❌ **不测第三个策略** —— 本轮全部精力用于修复与重算；
- ❌ **不处理 P11-D2 / P11-D3**（策略 / 台账 schema 扩展）；
- ❌ **不处理 UD-13 / UD-14 / UD-16**；
- ❌ **不开新一轮协议裁定** —— 这是修 bug，不是改规则：仅 patch 版本号
  （`1.0.5` → `1.0.6`）+ 一段迁移注记说明；
- ❌ **不改判定逻辑 / 指标数学 / 门槛**；
- ❌ **不覆写旧数值**；
- ❌ **不动任何生产台账**。

---

## 9. 一句话结论

`returns` 曾一律取自标的 close，导致同一份报告里「收益类指标是策略的、
风险调整类指标是标的的」——最刺眼的证据是**两个完全不同的策略得到逐位相同的
Sharpe**。已改为由注入的 equity 反推 returns（`equity=None` 时逐位保持原行为），
MA 与均值回归的 Sharpe/Sortino/波动率已按正确口径重算并**保留旧值**；
DSR 经独立交叉验证**确认未被污染**（`dsr_n` 仍为 2）。
