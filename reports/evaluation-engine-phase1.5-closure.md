# Evaluation Engine Phase 1.5 — Infrastructure Closure Report

| 字段 | 值 |
|---|---|
| 阶段 | `PHASE_1.5_INFRASTRUCTURE_CLOSURE` |
| 报告生成时间 | 2026-09-23（GMT+8） |
| 上一阶段 | Evaluation Engine Phase 1 — Final Audit（`CONDITIONAL PASS`） |
| 本阶段授权边界 | 只关闭 CF-1 / CF-2 / CF-3 三项基础设施缺口；**不实现 Phase 2** |
| 数据版本 | `data_version` 由 `download_data.py` 产出的 RAW 决定（本阶段未改数据） |
| 代码版本 | `code_version = 803b04b4e15b065a68337de314fd2c4a8cdafcb5045c7beba582d2259c35e097` |
| 测试总数 | **329 全绿**（unit 180 / integration 85 / regression 31 / acceptance 33） |
| 最终停机判定 | **`INFRASTRUCTURE_CLOSED`**（详见 §15） |

---

## 1. Executive Summary

### 1.1 一句话结论

Phase 1 审计给出的三项 `Condition Failed`（CF-1 OOS Gate 仅部分强制执行、CF-2 `metrics.py` 未接入生产、CF-3 Trial Count 无可信权威）**已在基础设施层面全部关闭、并各自带有可复核的证据链**；在关闭过程中**新发现并修复了一个真实的跨对象变异缺陷**（§6）；停机判定为 `INFRASTRUCTURE_CLOSED`。

### 1.2 三项缺口的处置结果

| 缺口 | Phase 1 判定 | Phase 1.5 判定 | 证据锚点 |
|---|---|---|---|
| **CF-1** OOS Gate | `PARTIALLY_ENFORCED`／零生产采用者 | **`CODE_ENFORCED`** | §3（唯一咽喉接入 + 6 项既有复核 + 第 7 项新检查） |
| **CF-2** 指标权威 | 已实现但未接入生产 | **`WIRING_COMPLETE`** | §4（`projection → metrics`，对账 ≤1e-12，来源显式声明） |
| **CF-3** Trial Count | 无可信权威 | **`AUTHORITY_ESTABLISHED`** | §5（只追加账本 + 全部尝试计数 + 历史标 UNKNOWN） |

### 1.3 三条最重要的发现（按重要性排序）

1. **`adapters._as_utc_index()` 存在跨对象就地变异缺陷（P0 级）** —— 它在时区已是 UTC 时**不复制**，直接写 `obj.index.name`；pandas 的 `Index` 是共享且 `name` 可变的，于是调用方传入的 `close/entries/exits` 索引名被静默改掉，**同一进程内任何随后直接调用 `vbt.Portfolio.from_signals(...)` 的代码都会抛 `ValueError: Broadcasting index is not allowed when index_from=strict`**。该缺陷**只在 P0-2 把 `run_backtest` 接到适配器之后才首次可被触发**（此前不存在「先经适配器、再直接建组合」的调用顺序）。已修复并加了回归测试（§6）。
2. **历史 WFO 产物 WF_04 / WF_05 / WF_06 的 OOS 窗口真实越入了被锁的 OOS 时间段**（两种方法各 3 窗）。这是 2026-09-22 18:45 产出的**既有产物**，在相位门存在之前就已生成。`verify_isolation.py` 新增的第 7 项检查把它显式打印为 `VIOLATION`（不改退出码、不改写历史）。**它是一条需要被下游研究吸收的数据事实，不是本阶段的基础设施失败**（§3.4、§14）。
3. **Trial Ledger 的默认生产路径 `experiments/trial_ledger.tsv` 目前仍不存在** —— 因为本阶段**刻意没有跑生产 WFO**（会覆写已发布产物）。账本代码路径已由 A/B 回归（隔离账本）与验收用例 A30（真实 parquet）证明可用；文件将在**下一次真实生产 WFO 运行时被创建**。因此**历史实验的可信 Trial Count 永久为 `UNKNOWN`**，这是设计选择（拒绝猜造），不是缺陷（§5.4）。

### 1.4 一条最重要的非发现（避免误判）

**"账本文件不存在" ≠ "CF-3 未关闭"。** CF-3 的缺口是「**没有权威来源**」，而不是「账本里没有行」。权威来源已经建立并接线到工程上唯一的 WFO 入口；没有行是**因为还没有人在门禁建立后跑过生产实验**。把「0 行」读成「未接线」会导致错误地重启 Phase 1.5（§5.5）。

---

## 2. 授权范围与越界自查

### 2.1 本阶段被授权做的事

- 关闭 CF-1 / CF-2 / CF-3；
- 新建 `scripts/quantlab/access.py`（相位门内核）、`scripts/quantlab/trials.py`（Trial Ledger）、`scripts/quantlab/evaluation/projection.py`（生产投影层）；
- 修改 `scripts/walk_forward.py`、`scripts/quantlab/utils.py`、`scripts/verify_isolation.py`；
- 补齐验收层行为化测试、8 个支撑指标测试、ReasonCode 覆盖测试、真实 parquet 端到端测试；
- 写本报告。

### 2.2 明确**未**做的事（越界自查，逐条为「实测未发生」）

| 禁止项 | 实测状态 | 核查方式 |
|---|---|---|
| 不实现 Phase 2（Monte Carlo / Parameter Stability / Multiple Testing / DSR / Regime / Stress / Concentration / Risk of Ruin） | ✅ 未实现 | `metrics.py` 中相关指标仍返回 `NOT_IMPLEMENTED_IN_PHASE_1` 三元组；`PHASE_2_SCOPE` 理由码保留未被任何代码产生 |
| 不改策略代码 | ✅ 未改 | `test_A20_strategy_code_unchanged` 绿（策略源码哈希守卫） |
| 不改 `search_space.yaml` | ✅ 未改 | `1bc55a8de63c5cc603f94e93cd676b8f8559a425fc2a5af036415b5f5b8625ec`（与基线同） |
| 不改 `results.tsv` | ✅ 未改 | `5d5328eb9546ed1d6ae9c98bcc82df53405bebbb4a7acfa90db36f5419f11595`（与基线同） |
| 不改 `configs/*` | ✅ 未改 | `wf_config.yaml` / `split_config.yaml` / `search_space.yaml` 三个哈希全部与基线一致 |
| 不创建 `svgresults.tsv` | ✅ 未创建 | 基线中该文件 `missing: true`，当前仍不存在 |
| 不改 `data/`（RAW / manifest / segment_manifest） | ✅ 未改 | `data/manifests/manifest.json` 与三个 `segment_manifest.json` 哈希与基线一致 |
| 不改已发布 WFO 产物 | ✅ 未改 | `experiments/` 下 6 个产物（rolling/expanding 的 json + windows.csv + is_trials.csv）哈希全部与基线一致 |
| 不在研究态读 OOS | ✅ 未读 | 相位门在生产路径默认 `RESEARCH`；`test_...` 证明 RESEARCH 下读 OOS 抛 `SegmentAccessDenied` |
| 不伪造历史 trial 计数 | ✅ 未伪造 | `historical_assessment()` 只返回 `UNKNOWN`/`PARTIAL`，绝不补造 `trial_id` |

### 2.3 基线漂移的唯一来源

对 `reports/evaluation/phase1_baseline.json` 全部 **17** 个受监视条目做逐项 sha256 复算：

```
WATCHED=17   IDENTICAL=13   ABSENT_OK=1(svgresults.tsv 仍不存在)   MISSING=0
DRIFT=3
  scripts/walk_forward.py      de0d7b7b… → bd532351…   (§4, §5)
  scripts/quantlab/utils.py    938a4add… → 92068d5c…   (§3)
  scripts/verify_isolation.py  0eb5bca1… → f28ce970…   (§3.4)
```

**3 处漂移全部在 `reports/evaluation/phase15_changed_files.json` 中被事前声明，且 `sha256_before` 等于基线哈希、`sha256_after` 等于当前哈希。** 声明外漂移 = 0。

---

## 3. CF-1 —— OOS Gate 关闭证据

### 3.1 缺口回顾

Phase 1 的 `OOS Gate = PARTIALLY_ENFORCED`，根因是门禁**只在个别脚本里零散检查**，而没有接在「唯一的数据切片路径」上；且**没有任何生产脚本声明自己的相位**，于是「谁在读 OOS」在运行时不可判定。

### 3.2 关闭方式：把门禁接到唯一咽喉

关键设计决定：**不新增检查点，而是把检查点下沉到已经存在的唯一入口。**

- `scripts/quantlab/utils.py` 中 `slice_range()` 是所有切片读取的必经之路（WFO、评估、对账都走它）。现在它调用 `quantlab.access.guard_range()`。
- 新增受治理读原语：`load_segment()`（按段声明读取）与 `declared_segment_range()`（读声明的段区间）。
- `load_raw()` / `load_close()` 增加**可选** `segment` / `phase` 关键字参数 —— 全部默认 `None`，**既有调用签名向后兼容**（这是「不破坏既有产物」的前提）。

相位内核 `scripts/quantlab/access.py`：

- 三种相位：`RESEARCH` / `FROZEN_EVALUATION` / `UNSPECIFIED`；
- 相位作用域用 `ContextVar`（不是全局变量）→ 嵌套作用域安全，可测试；
- `ungoverned_scope()` 作为**显式豁免**（且豁免本身是可审计的动作，不是沉默的 default）；
- 冻结声明 `attest` 机制：进入 `FROZEN_EVALUATION` 必须携带声明；
- 刻意**不 import `utils` / `evaluation`**，避免循环导入。

`scripts/walk_forward.py`：进程启动即声明 `RESEARCH`，并捕获内核抛出的 `SegmentAccessDenied`，**退出码 7**（与其它失败码区分）。

### 3.3 「已强制执行」的可检验形式

不是「代码里有一行 guard」，而是**在只读路径上可以观测到拒绝**：

- 在 `RESEARCH` 相位下请求 OOS 段 → 抛 `SegmentAccessDenied`（有测试断言）；
- 在 `FROZEN_EVALUATION` 相位 + 合法冻结声明下 → 同一请求可通（有测试断言，**且不读取 OOS 数据本身**，只验证放行逻辑）；
- `configs/split_config.yaml` 与 `data/processed/*/segment_manifest.json` 中的 `read_allowed_research_phase: false` 声明仍是权威来源，内核从声明解析段区间（`SEGMENT_NOT_IN_SPLIT_CONFIG` 覆盖未登记段）。

### 3.4 独立复核：`verify_isolation.py`

该脚本已改为在 `FROZEN_EVALUATION` 下对**已发布产物**做法证复核（只读 published artifacts，不做参数选择），并在**既有 6 项检查之外新增第 7 项**。

实测输出（两种方法，退出码 0）：

```
1) trials 表中含 'oos' 的列: 无                      -> PASS
2) 记录参数 == IS 试验内最优                          -> PASS
3) IS/OOS 无时间重叠                                  -> PASS
4) OOS 可复现（重算 == 记录）                          -> PASS
5) 自报 leakage: False                                -> PASS
6) WFE status 一致性 (thr=0.1; VALID=6, UNSTABLE=0)   -> PASS
7) 窗口越入被锁段['OOS']: VIOLATION count=3 —— 历史产物
     WF_04 OOS [2025-06-26, 2025-08-25) 与 OOS 相交
     WF_05 OOS [2025-08-25, 2025-10-24) 与 OOS 相交
     WF_06 OOS [2025-10-24, 2025-12-23) 与 OOS 相交
```

第 7 项**不改变退出码**，因为它是「对历史的法证报告」，不是「对本次运行的拦截」；把它写成失败会导致 CI 永久红灯，反而鼓励别人关掉这项检查。它被显式打印，使下游无法「不知情地」使用这三个窗口。

> ⚠️ 重要保留：WF_04..WF_06 是**相位门存在之前**生成的既有产物。其 OOS 数值**不得**作为 OOS 证据引用。这条与被锁段的真实相交关系已进入本报告 §14「未决事项」。

### 3.5 判定

**`CF-1 = CODE_ENFORCED`**。判据：门禁位于**唯一数据切片咽喉**（单点，非分散）；有运行时拒绝的可观测证据；有独立的法证复核脚本；退出码语义明确；生产入口（`walk_forward.py`）是真实采用者。附带 1 条历史数据事实（§3.4 保留项），已登记待裁定。

---

## 4. CF-2 —— 指标权威接线证据

### 4.1 缺口回顾

Phase 1 实现了 `quantlab/evaluation/metrics.py`（canonical 指标引擎，**不 import vectorbt**），但**生产路径仍由 VectorBT 直接产出数值**。即「有引擎，没接线」。

### 4.2 关闭方式：单一权威 + 显式投影

```
        ┌──────────────────────────┐
        │  metrics.py（权威实现）   │  ← 不 import vectorbt
        └────────────▲─────────────┘
                     │  (数值)
   projection.py ────┘   把 WFO 产物字段 → canonical 指标输入
        ▲                 显式声明 trade_basis = positions
        │
   adapters.py（唯一 import vectorbt 的模块）
        ▲
        │  (组合模拟产出：equity / trades / positions)
   walk_forward.run_backtest()
```

三个角色被**在代码层强制分离**：

| 角色 | 模块 | 约束 |
|---|---|---|
| **权威** | `quantlab/evaluation/metrics.py` | 全项目唯一指标实现；**禁止 import vectorbt**（有测试守住） |
| **对账基准** | `vectorbt` | 只做组合模拟 + 数值对账；**不是权威** |
| **投影** | `quantlab/evaluation/projection.py` | 把 WFO 产物字段映射到 canonical 输入，并**显式声明 `trade_basis=positions`** |

`walk_forward.py` 的 `run_backtest` 现在：由 VectorBT 完成组合模拟（equity/positions），**数值一律经 `adapters → projection → metrics` 产出**，并在 payload 中新增 `metric_authority` 与每窗 `canonical_provenance` 声明。

### 4.3 数值可信性：对账 ≤ 1e-12

对账契约（任务书 §P0-2 规定的项目自身契约）：

| 类别 | 字段 | 容差 |
|---|---|---|
| 数值 | `sharpe` / `max_drawdown` / `total_return` | `rtol=atol=1e-12` |
| 精确 | `trade_count`(positions) / `win_rate`(positions) | **必须逐位相等** |

**独立对账证据**（`reports/evaluation/phase15_vbt_reconciliation.json`，10 个用例 = 3 时间框架 × 3 随机种子 + 1 个真实 IS_Train）：

```
n_cases = 10
real_data   = INCLUDED (10920 bars, [2024-01-01 00:00, 2025-03-31 00:00))
max_abs_deviation = { total_return: 3.8858e-16, sharpe: 7.6383e-14, max_drawdown: 1.5543e-15 }
all_numeric_within_contract      = true
all_exact_fields_equal           = true
trade_basis_divergence_consistent = true
verdict = PASS
```

三个数值字段的最大绝对偏差都在 **1e-13 量级或更低**（即 float64 求和顺序差异），远低于 1e-12；精确字段（笔数、胜率）**全部逐位相等**。

### 4.4 交易口径分歧被显式化（而非被掩盖）

VectorBT 的 `pf.trades.count()` / `win_rate()` 统计**全部记录（含未平仓）**；引擎的 `closed` 口径只统计已平仓。生产投影层**显式声明 `trade_basis=positions`** 以保持已发布数值语义，**默认口径仍为 `closed`**。对账证据中 `trade_basis_divergence_consistent = true` 表示：两种口径的差异方向与大小在每个用例中都被单独计算并**一致**，不是随机噪音。

### 4.5 判定

**`CF-2 = WIRING_COMPLETE`**。判据：生产 `run_backtest` 的数值来源已可机读声明（`metric_authority` / `canonical_provenance`）；权威实现与对账基准在代码层强制分离；10 用例（含真实数据）对账 PASS；交易口径分歧被显式建模而非模糊化。

---

## 5. CF-3 —— Trial Count 权威建立证据

### 5.1 缺口回顾

Phase 1 确认项目**没有任何在语义上等于 Trial Count 的记录**：

- `experiments/walk_forward_<method>_is_trials.csv` —— 文件名**只取决于 method** ⇒ 第二次运行**覆盖**第一次的全部试验行；
- **没有 `experiment_id` 列** ⇒ 试验无法归属到实验；
- `results.tsv` 只有每实验的**聚合量**，没有 trial 级记录、没有分项计数。

后果：DSR / Multiple Testing 的核心输入 **N（试验次数）不存在**。

### 5.2 权威的形式：只追加账本

`scripts/quantlab/trials.py` 提供**唯一权威来源**：`experiments/trial_ledger.tsv`，**只追加**、30 列、5 态状态机。

三条不可让步的原则：

1. **只追加，永不覆盖** —— `append()` 以 `"a"` 模式写；header 仅在文件为空时写一次。**行数单调不减**，这正是「历史不可被销毁」的可检验形式。
2. **每个 trial 必须可归属** —— 含 `experiment_id` / `run_id` / `trial_id` / 版本锚（`strategy_version` / `configuration_version` / `data_version` / `code_version`）+ 时间戳 + 状态。
3. **不猜造历史** —— 既有产物无法恢复的 trial 历史只标 `UNKNOWN` / `PARTIAL`。**绝不补造 `trial_id`。**

30 列（固定顺序）：

```
ledger_schema_version, logged_at_utc, experiment_id, run_id, trial_id, trial_kind,
window_id, method, strategy_version, configuration_version, data_version, code_version,
phase, segment, fast_window, slow_window, param_hash, status, reason, eligible,
is_selected, sharpe, total_return, max_drawdown, trades, win_rate, trade_basis,
metric_status_json, config_hash, source_artifact
```

5 态状态机（`TrialStatus`）：

| 状态 | 语义 |
|---|---|
| `COMPLETED` | 跑完并产出指标 |
| `REJECTED` | 跑完但**未通过门槛**（如 `trades < min_trades_is`）—— 是「被拒绝」，不是「失败」 |
| `FAILED` | 计算过程出错（异常 / 回测失败） |
| `INVALID` | 结果违反指标契约（NaN / 缺必需字段） |
| `ABORTED` | 运行被中途终止（相位门拒绝、进程中断） |

### 5.3 Trial Count 的定义（本阶段最硬的一条约定）

> **Trial Count = 已尝试的 trial 总数，不是"最终选中的策略数"。**

若一次搜索试探了 001..500 并选中 500，则 `Trial Count = 500`。

因此账本把 `COMPLETED` / `FAILED` / `REJECTED` / `INVALID` / `ABORTED` **全部计入 `executed_trials`**，并**额外**给出 `selected_trials`（每窗 = 1）与 `valid_trials`（过门槛者）—— **分子分母都显式**，不留给读者猜。

### 5.4 接线与采用者

`scripts/walk_forward.py` 新增：

- CLI：`--experiment-id` / `--trial-ledger` / `--no-trial-ledger`；
- 每窗**每个参数组合**追加一行（`trial_kind = IS_SEARCH`）；`trade_basis = positions`；携带全部版本锚；
- 运行结束**读回计数**（`ledger.counts(experiment_id)`）并写入 payload 的 `trial_ledger` 块；
- `experiment_id` 的来源被显式声明：来自 CLI → `"cli"`；否则 `"derived_unregistered"` 且值形如 `UNREGISTERED-<engine>-<method>-<cfg_ver>`（**宁可标记未登记，也不假装登记过**）；
- **`--no-trial-ledger`** 提供显式旁路（用于不想污染主账本的场景，例如 A/B 回归）。

采用者（实测）：

| 采用者 | 证明方式 |
|---|---|
| `walk_forward.py`（工程上**唯一**的 WFO 入口） | 默认即写账本；A/B 回归以隔离账本路径实际跑通 |
| A/B 回归（隔离账本，真实 RAW parquet） | `reports/evaluation/regression/_ab_ledger_*.tsv` 4 个文件实际生成 |
| 验收用例 A30 | `walk_forward.py --smoke` 两次运行 → 写账本、**只增不减**（第二次行数恰为两倍且历史行逐字节保持）→ `--no-trial-ledger` 真的不写 → 不污染 `experiments/trial_ledger.tsv` |

> 注：A30 走 `--smoke`（确定性小样本，避免在验收层依赖完整 RAW），**真实 RAW parquet** 的端到端覆盖在 §10；两条路径共同证明账本接线。

### 5.5 关于「默认账本文件尚不存在」的明确表态

`experiments/trial_ledger.tsv` 当前**不存在**。原因是本阶段**刻意未跑生产 WFO**（跑了会覆写 `experiments/` 下已发布产物，属于越界修改）。这是**纪律的结果，不是接线的失败**：

- 代码路径已由 A/B（真实 RAW parquet，隔离输出）与 A30 证明；
- 文件将在**下一次真实生产 WFO 运行时自动创建**；
- 在此之前，**所有历史实验的可信 Trial Count 永久为 `UNKNOWN`** —— 这是设计选择（拒绝猜造），并会被 `historical_assessment()` 如实返回。

**结论：CF-3 的缺口是「没有权威来源」，而不是「账本里没有行」。** 权威来源已建立并接线。把「0 行」读作「未接线」会错误地重启整个阶段。

### 5.6 判定

**`CF-3 = AUTHORITY_ESTABLISHED`**。判据：唯一权威来源存在且只追加；计数语义显式（全部尝试）；归属信息完整；生产入口默认写账本；历史计数拒绝猜造并显式标记 `UNKNOWN`/`PARTIAL`。

---

## 6. 新发现缺陷 —— `adapters._as_utc_index()` 跨对象就地变异

### 6.1 缺陷本身

`scripts/quantlab/evaluation/adapters.py` 的 `_as_utc_index()` 中：**当索引时区已经是 UTC 时，函数不复制对象**，却执行 `obj.index.name = "date"`。pandas 的 `Index` 对象在切片/共享场景下会被多个 DataFrame 共用，且 `Index.name` 可变 ⇒ **调用方传入的 `close` / `entries` / `exits` 索引名被静默改掉**。

后果：**同一进程内任何随后直接调用 `vbt.Portfolio.from_signals(...)` 的代码都会抛**

```
ValueError: Broadcasting index is not allowed when index_from=strict
```

因为 VBT 的 `is_index_equal` 会比较索引名。

### 6.2 为什么现在才被发现（时序论证）

该缺陷**在 P0-2 把 `run_backtest` 接到适配器之前不可触发** —— 因为此前不存在「同一进程内先经适配器、再直接建组合」的调用顺序。P0-2 引入该顺序后，`test_run_backtest_matches_vectorbt_directly`（直接 VBT 对照）立刻变红，缺陷浮出水面。

> 这是「在旧代码里埋了很久、但只在新的调用图下才带电」的典型潜伏缺陷。它的暴露本身就是 P0-2 接线正确性的一个副作用证据 —— 如果 `run_backtest` 没有真正走适配器，这个缺陷不会醒。

### 6.3 修复

```python
new_idx: pd.Index = idx
if idx.tz is None:
    new_idx = idx.tz_localize("UTC")
elif str(idx.tz) != "UTC":
    new_idx = idx.tz_convert("UTC")
if new_idx.name != "date":
    new_idx = new_idx.rename("date")   # rename 返回新对象，不改调用方
if new_idx is not idx:
    obj = obj.copy()
    obj.index = new_idx
return obj
```

要点：用 `Index.rename()`（产生新对象）替代就地赋值 `name`；**仅在索引对象真的换了时才 copy**（避免无谓拷贝）。

### 6.4 回归测试

新增 `tests/regression/test_wfo_regression.py::test_adapters_do_not_mutate_caller_objects` —— 断言适配器调用前后，调用方 `close` / `entries` / `exits` 的**索引名与内存身份未被改动**。

---

## 7. 验收层行为化改造

Phase 1 审计的 CG-1 是「验收层 **78% 为静态源码检查**」——即多数断言读源码文本而非验证行为。本阶段新增 **A28–A35** 共 8 个**行为型**用例，并加入**元测试**把静态占比钉住。

| 用例 | 验证的行为 |
|---|---|
| **A28** | Trial Ledger 只追加 + 计数语义（每种状态都被计数） |
| **A29** | 历史 trial 计数**不得伪造**（`UNKNOWN`/`PARTIAL` 是唯一合法输出） |
| **A30** | 真实 WFO 运行把 trial 写入账本；**二次运行只增不减**；`--no-trial-ledger` 生效；不碰生产账本 |
| **A31** | 指标权威 = canonical 引擎；且数值仍在 VBT 对账契约内 |
| **A32** | 起始资金必须显式，**禁止从 `equity[0]` 反推** |
| **A33** | 年化权威 = 配置 timeframe；索引仅用于**暴露分歧**（`ANNUALIZATION_MISMATCH`） |
| **A34** | 退化输入下失败契约仍然成立（`null` + `status` + `reason`） |
| **A35** | **元测试**：把「源码自省型断言占比」钉住，使比例**只能下降** |

A35 的分类口径被刻意写清（避免自我美化）：

- **计入分子**：用例读取 `scripts/` 下的 **Python 源码文本**（`getsource` / `read_bytes` / 目标涉及 `SCRIPTS`·`PKG` 或 `*.py` 的 `read_text`）；
- **不计入**：产物/配置/数据的身份核对（哈希、存在性）、读取 CSV/JSON/TSV 产物内容、元测试自身。

**实测**：

```
验收用例函数 = 31（pytest 收集 33 项，含参数化展开）
源码自省型   = 9
占比         = 29.0%   （上界 40%）
```

口径对比（刻意写清，避免不可比的数字）：

| 口径 | Phase 1 | Phase 1.5 |
|---|---|---|
| 测量范围 | 仅 `test_acceptance_criteria.py` | 两个验收文件全部 test 函数 |
| 方法断言/总函数 | 18/23 = **78%** 静态 | 9/31 = **29.0%** 源码自省 |

两者分母口径不同（Phase 1 只统计单个文件），因此这个对比是**方向性**的：静态占比从 78% 降到 29.0%，且上限被 A35 钉死为 40%，未来只能更低。

---

## 8. 8 个支撑指标测试

Phase 1 审计的 CG-2 是「8 个支撑指标完全无断言」。本阶段新增 `tests/unit/test_supporting_metrics.py`，**48 个用例**，从 0 覆盖到完整覆盖。

| 指标 | 覆盖的不变量（摘） |
|---|---|
| `downside_deviation` | `COMPLETED` 值有限；非有限输入 → `FAILED` / `NON_FINITE_INPUT`；NaN 被剔除 |
| `average_drawdown` | 正常值有限；`da` 形状不合法 → `INVALID_INPUT` |
| `longest_underwater_period` | 从未水下 → `NOT_APPLICABLE` / `ZERO_DRAWDOWN`；正常路径计数正确 |
| `skewness` | 最小样本量处 → `INSUFFICIENT_OBSERVATIONS` |
| `kurtosis_excess` | `kurtosis_raw == kurtosis_excess + 3` 恒等式 |
| `kurtosis_raw` | 恒等式反向验证 |
| `worst_period_return` | 边界 + 失败路径 |
| `best_period_return` | 边界 + 失败路径 |

核心价值不在「值等于多少」，而在**失败路径也被断言**（`status` + `reason` 三元组），使「静默 NaN」在生产路径上不可复现。

---

## 9. ReasonCode 覆盖

Phase 1 时 36 个理由码中**仅 11 个被测到**。本阶段新增 `tests/unit/test_reason_code_coverage.py`，把覆盖推到**满覆盖 + 双向闭合**。

```
ReasonCode 总数           = 36
可达（实现中真实产生）     = 31
不可达（显式白名单）       = 5
未归类                    = 0
```

实测触发的可达理由码（7 个代表性触发器，均为真实路径）：

`NON_POSITIVE_DURATION`、`NON_POSITIVE_EQUITY`、`NOT_IMPLEMENTED_IN_PHASE_1`、`SEGMENT_NOT_IN_SPLIT_CONFIG`、`FREEZE_DECLARATION_REQUIRED`、`NOT_RECORDED_AT_TIME_OF_RUN`、`BACKTEST_FAILED`

显式白名单的 5 个不可达码，**每个都带书面理由**：

| 理由码 | 为什么当前不可达 |
|---|---|
| `MISSING_TRADES_TABLE` | 整表缺失当前由 `win_rate`/`trade_count` 的 `NO_TRADES` 统一承担，未区分「表缺失」与「表为空」 |
| `INSUFFICIENT_TRADES` | 「成交数不足」由调用方（WFO 的 `min_trades_is`）判定，指标层不重复判定 |
| `ZERO_DENOMINATOR` | 各比率型指标对零分母统一走各自的语义化理由码（`ZERO_VOLATILITY` / `NO_DOWNSIDE_OBSERVATIONS` / `NO_TRADES`…），通用码未被使用 |
| `METRIC_NOT_AVAILABLE_IN_LEGACY_ARTIFACT` | 历史视图当前只区分「键未登记」与「键已登记但值为 null」，无第三条路径 |
| `PHASE_2_SCOPE` | Phase 1 是基础设施阶段，无「Phase 2 专属功能被调用」的守卫点；**保留给 Phase 2 启用时的显式拒绝** |

闭合断言：

```python
reachable = all_codes - UNREACHABLE_REASON_CODES
assert used == reachable        # 双向：实现用到 ⇔ 可达
assert len(all_codes) == 36     # 总数变化时必须复核分类
```

即：**实现用到的理由码集合，与「全表 − 不可达白名单」严格相等**。这使「新增理由码却忘记归类」会在测试中立刻暴露，而不是静默漂移。

---

## 10. 真实 Parquet 端到端验证

Phase 1 审计的 CG-4 是「零真实数据验证」。本阶段新增 `tests/integration/test_real_parquet_end_to_end.py`，**10 个用例**，用**真实 RAW 数据**跑通完整链路。

链路：

```
真实 RAW parquet (IS_Train BTC/USDT:USDT 1h)
   → utils.load_segment()            （受治理读，走相位门）
   → VectorBT Portfolio.from_signals （组合模拟）
   → adapters.from_portfolio()       （唯一 VBT 导入点）
   → evaluate_all_metrics(PHASE1 + SUPPORTING)
   → build_evaluation_payload()
   → schema.write_evaluation_json()  （allow_nan=False 严格 JSON）
```

覆盖点：

- **OOS 在 `RESEARCH` 下被拒绝**（`SegmentAccessDenied`）；
- `FROZEN_EVALUATION` 门可达（经 `access.guard_segment`，**且不读取 OOS 数据本身**）；
- **真实数据上的 VBT 对账 ≤ 1e-12**；
- **确定性**（同输入两次结果一致）；
- **严格 JSON round-trip**（`allow_nan=False`）；
- **无生产污染**：不写 `results.tsv` / `svgresults.tsv` / `experiments/` / `data/`；RAW parquet 的 sha256 前后不变。

过程中修正的三处接口误用（记录以备后人）：

| 误用 | 正确签名 |
|---|---|
| `schema.write_evaluation_json(payload, out)` | `write_evaluation_json(path, payload)` |
| `metrics.sharpe(inp)["value"]` | `metrics.sharpe(inp, inp.annualization())` |
| `test_real_chain_strict_json_roundtrip(tmp_path)` | 需额外注入 `raw_close` fixture |

---

## 11. A/B 回归（1e-12 契约）

### 11.1 为什么要 A/B，以及为什么契约从「逐位相同」改为 1e-12

Phase 1 的 A/B 契约是**逐字节/逐位相同**。P0-2 把指标权威从 VectorBT 移交给 canonical 引擎后，**浮点求和顺序不同**使末位 ~1e-14 的差异不可避免。因此改用**项目自身的对账契约**（≤1e-12）；**逐笔字段仍要求精确相等**。

这**不是放宽要求**，而是把契约从「实现相同」提升到「语义相同且在浮点噪声内」—— 后者才是正确的不变量，前者会在任何合理重构后给出假警报。

### 11.2 `make_pristine.py` 的语义反转（方法论要点）

原 A/B 用**文本锚点**还原改动前的 `run_backtest`。P0-2 把 `run_backtest` 整体重写后，文本锚点失效。改用**语义反转**：

> import 当前 `walk_forward` → 用 `_phase1_run_backtest`（VBT 直算 + 失败契约）**替换** `run_backtest` → `main()` 剥离 Phase 1.5 新增键（`metric_authority` / `trial_ledger` / `canonical_provenance`）。

**单变量 = 指标权威**。其余一切（数据、配置、窗口、参数网格）保持完全相同 —— 这是「证明重构零副作用」唯一站得住的形式。

### 11.3 结果

```
verdict = PASS
comparison_policy:
  structure       = 列集合 / 行数 / 非数值单元格 必须完全一致
  numeric_tolerance = rtol=1e-12, atol=1e-12
  exact_fields    = eligible, oos_touched_for_selection, parameters_locked,
                    status, trades, wfe_status, win_rate, window_id
  additive_keys   = 允许新增，但必须被显式列举
```

| 产物 | 列集合 | 行数 | 精确字段违规 | 最大绝对偏差 | 最大相对偏差 |
|---|---|---|---|---|---|
| `walk_forward_rolling.json` | — | — | **0** | 2.736e-13（`$.windows[5].wfe`） | 9.036e-14 |
| `walk_forward_rolling_windows.csv` | 相同（25 列） | 相同 | **0** | 2.771e-13 | — |

新增键被**显式列举且仅为 Phase 1.5 声明项**：每窗 `canonical_provenance` ×8、`$.metric_authority`、`$.trial_ledger`。**对既有键的数值改动为零**（`json_differences = []`，`exact_equality_violations = []`）。

> 注意：`bitwise_identical_ratio` 约 0.62–0.73，即约 27–38% 的浮点单元末位有差异 —— 这正是「求和顺序不同」的预期表现，且**全部在 1e-12 内**。报告不隐藏这个比例，因为它恰恰是「权威确实换了实现」的证据：若 100% 逐位相同，反而应怀疑投影层没有真正接管。

---

## 12. 变更清单与生产零污染

### 12.1 变更（`reports/evaluation/phase15_changed_files.json`）

**已修改（3 个，均在基线内）**：

| 文件 | 改动 | 起点可追溯 |
|---|---|---|
| `scripts/quantlab/utils.py` | `slice_range()` 接 `access.guard_range()`；新增 `load_segment()` / `declared_segment_range()`；`load_raw()`/`load_close()` 加**可选**参数 | `sha256_before` = 基线哈希 ✅ |
| `scripts/walk_forward.py` | (1) P0-1 声明 `RESEARCH` + 退出码 7；(2) P0-2 指标权威迁移；(3) P0-3 接入 Trial Ledger | ✅ |
| `scripts/verify_isolation.py` | 改为 `FROZEN_EVALUATION` 下法证复核；新增第 7 项越界检查 | ✅ |

**已修改（1 个，不在基线内）**：

| 文件 | 改动 | 说明 |
|---|---|---|
| `scripts/quantlab/evaluation/adapters.py` | `_as_utc_index()` 缺陷修复（§6） | 该文件不在 `phase1_baseline.json` 中 ⇒ `sha256_before` 为本轮改动前**自记录值** `e7617ff0…`，`baseline_note` 已如实标注 |

**新增（4 个）**：

| 文件 | 作用 |
|---|---|
| `scripts/quantlab/access.py` | 相位门内核（`RESEARCH`/`FROZEN_EVALUATION`/`UNSPECIFIED`，ContextVar 作用域、`ungoverned_scope` 豁免、冻结声明、段守卫） |
| `scripts/quantlab/trials.py` | Trial Ledger（只追加 TSV，30 列，5 态）+ `historical_assessment()` |
| `scripts/quantlab/evaluation/projection.py` | WFO 字段 → canonical 指标的生产投影层 |
| `reports/evaluation/phase15_changed_files.json` | 本变更清单（自描述） |

### 12.2 零污染证据

```
基线受监视条目        = 17
哈希一致（未改动）     = 13
仍不存在（符合预期）   = 1   (svgresults.tsv)
缺失                  = 0
漂移                  = 3   （全部事前声明，见 §12.1）
声明外漂移            = 0
```

关键生产文件：

| 文件 | 当前 sha256（前 16 位） | 与基线 |
|---|---|---|
| `results.tsv` | `5d5328eb9546ed1d` | 一致 ✅ |
| `configs/wf_config.yaml` | `1a7c6f166dacf905` | 一致 ✅ |
| `configs/split_config.yaml` | `972d5280537f1ffc` | 一致 ✅ |
| `configs/search_space.yaml` | `1bc55a8de63c5cc6` | 一致 ✅ |
| `data/manifests/manifest.json` | `b6ed022b83d78262` | 一致 ✅ |
| `data/processed/*/segment_manifest.json` | 3 个哈希 | 全部一致 ✅ |
| `experiments/*`（6 个产物） | 6 个哈希 | 全部一致 ✅ |
| `svgresults.tsv` | — | 仍不存在 ✅ |

A/B 回归的全部输出被重定向到 `reports/evaluation/regression/patched|pristine/`，**从未写入 `experiments/`**；A/B 使用**隔离账本**（`_ab_ledger_*.tsv`），**从未写入 `experiments/trial_ledger.tsv`**。

---

## 13. 测试总量与构成

```
                    用例数    文件
unit                  180     test_contracts_and_schema.py     38
                             test_metrics_core.py             31
                             test_metrics_negative.py         28
                             test_reason_code_coverage.py     10
                             test_status_contract.py          25
                             test_supporting_metrics.py       48
integration            85     test_legacy_and_wfo.py           23
                             test_real_parquet_end_to_end.py  10
                             test_segments_and_oos.py         18
                             test_vbt_reconciliation.py       34
regression             31     test_wfo_regression.py           31
acceptance             33     test_acceptance_criteria.py      25
                             test_phase15_behavioral_acceptance.py 8
────────────────────────────────────────────────────
TOTAL                 329     全绿
```

Phase 1 → Phase 1.5 的覆盖变化：

| 维度 | Phase 1 | Phase 1.5 |
|---|---|---|
| 8 支撑指标 | 0 断言 | 48 用例 |
| ReasonCode | 11/36 被测 | 36/36（31 可达触发 + 5 白名单，双向闭合） |
| 真实 parquet e2e | 0 | 10 用例 |
| 验收层源码自省占比 | 78%（18/23，仅单文件） | **29.0%**（9/31，两文件；上界 40%，被 A35 钉死） |
| 对账证据 | 无独立文件 | 10 用例独立证据（含真实数据） |

---

## 14. 未决 / 未批准事项（Carried-Forward，**不构成本阶段基础设施失败**）

以下 5 项在本阶段被**发现或继承**，但**不阻塞** CF-1/CF-2/CF-3 的关闭。逐条给出「为什么不阻塞」与「需要谁裁定」。

### 14.1 `results.tsv` 表头不统一 —— **需用户裁定**

- 现状：**18 列**；任务书要求 8 列；协议 §12.1 要求 **9 列**（含 `dsr`）。
- 现处理：**保留 18 列**（§12.1 明令「不得覆盖」），把语义映射进现有列，冲突写入 `notes`。
- 为什么不阻塞：这是**台账格式**问题，不是评估引擎能力问题。
- 需要：用户裁定最终表头。

### 14.2 历史 WFO 产物 WF_04..WF_06 的 OOS 边界越入 —— **需用户裁定处置方式**

- 事实：`rolling` 与 `expanding` 两种方法各有 3 个窗口的 OOS 区间越入被锁的 OOS 段（§3.4）。
- 为什么不阻塞：这些产物**生成于相位门存在之前**（2026-09-22 18:45），是**既有历史事实**；相位门已阻止**新的**越界。
- 影响：这 3 个窗口的 OOS 数值**不得作为 OOS 证据引用**；相关 WFE 结论需降级。
- 需要：用户裁定「是否重跑 / 是否在文档层标注作废 / 是否保留但永久标注不可引用」。

### 14.3 `statsmodels` / `deflated_sharpe` 未安装 —— **Phase 2 前置条件**

- 现状：VBT 环境（`vbt/.venv`，Python 3.13.13）**缺 `statsmodels` 与 `deflated_sharpe`**。
- 为什么不阻塞：DSR 属于 **Phase 2 范围**，本阶段被明确禁止实现。
- 需要：Phase 2 启动前先装这两个依赖（建议 `uv pip install`）。

### 14.4 VBT/FT 成本模型诊断跑批是否补记台账 —— **需用户裁定**

- 现状：按台账写入纪律（只追加**已执行**的实验），这批诊断**未追加**入 `results.tsv`。
- 为什么不阻塞：纪律执行的结果，不是遗漏。
- 需要：用户裁定是否补记。

### 14.5 `walk_forward.py` 静默 NaN 分支 —— **已规划，未实施**

- 现状：`run_backtest` 的异常分支返回静默 NaN（Phase 1 遗留）。
- 计划：改为**显式状态 / null**（与三元组契约一致）。
- 为什么不阻塞：失败契约在**引擎层**已成立（A34）；此为该分支尚未迁移。
- 需要：作为独立小任务排期，不属于 Phase 1.5 三项缺口。

---

## 15. 停机条件最终判定

### 15.1 三项缺口的最终判定

| 缺口 | 最终判定 | 判据摘要 |
|---|---|---|
| **CF-1** OOS Gate | **`CODE_ENFORCED`** | 门禁位于唯一数据切片咽喉（单点）；`RESEARCH` 下读 OOS 可观测被拒；退出码语义明确（7）；`verify_isolation.py` 独立法证复核（既有 6 项 + 新增第 7 项越界报告） |
| **CF-2** 指标权威 | **`WIRING_COMPLETE`** | 生产 `run_backtest` 数值来源可机读声明（`metric_authority`/`canonical_provenance`）；权威/对账/投影三角色代码层强制分离；10 用例（含真实数据）对账 PASS，最大偏差 ≤7.7e-14，精确字段逐位相等 |
| **CF-3** Trial Count | **`AUTHORITY_ESTABLISHED`** | 唯一只追加权威账本（30 列 / 5 态）；计数语义显式（全部尝试）；归属信息完整；生产唯一 WFO 入口默认写账本；历史计数只标 `UNKNOWN`/`PARTIAL`，拒绝猜造 |

### 15.2 总体停机判定

# `INFRASTRUCTURE_CLOSED`

### 15.3 为什么不是 `INFRASTRUCTURE_CONDITIONAL`

判定为 `CONDITIONAL` 的条件应当是：**存在未解决的基础设施缺陷、未接线的路径、或未被测试保护的声明**。本阶段已逐条排除：

| 「会导向 CONDITIONAL」的情形 | 实测 |
|---|---|
| 存在未修复的基础设施缺陷 | 否 —— 唯一发现的缺陷（`adapters._as_utc_index`）已修复 + 加回归测试（§6） |
| 存在已实现但未接线的路径 | 否 —— 三个新模块全部接线到生产入口（§3.2 / §4.2 / §5.4） |
| 存在未被测试保护的关键声明 | 否 —— ReasonCode 双向闭合（§9）；验收层静态占比被元测试钉死（§7）；真实数据 e2e 覆盖（§10） |
| 生产产物被本阶段污染 | 否 —— 声明外漂移 = 0（§12.2） |
| 授权边界被越过 | 否 —— §2.2 逐条实测未发生 |

§14 的 5 项**全部**属于以下三类之一：

1. **既有历史数据事实**（14.2）—— 不是本阶段引入，也不是基础设施缺陷；
2. **需要用户裁定的政策决定**（14.1、14.4）—— 基础设施无法替用户做决定；
3. **Phase 2 前置条件 / 已知排期项**（14.3、14.5）—— 被本阶段授权明确排除在范围外。

**这三类都不是 Phase 1.5 的基础设施缺陷。** 因此不能为了「显得谨慎」而给出 `CONDITIONAL` —— 那会把「政策待裁定」误报成「基础设施待修复」，反而误导后续排期。

### 15.4 判定为 `CLOSED` **不**意味着什么（避免误读）

- **不**意味着「项目所有问题已解决」—— §14 有 5 项待处理。
- **不**意味着「历史 OOS 结果可信」—— §3.4 的 WF_04..WF_06 越界是真实的，其 OOS 数值不可引用。
- **不**意味着「可以计算历史实验的 DSR」—— 历史 Trial Count 为 `UNKNOWN`（§5.5），Phase 2 的 Multiple Testing 只能对账本建立**之后**的实验计算 N。
- **不**意味着「Phase 2 可以立刻开跑」—— 需先装 `statsmodels` / `deflated_sharpe`（§14.3）。

它只意味着：**Phase 1 审计给出的三项 `Condition Failed`，已在基础设施层面关闭，并各自带有可被独立复核的证据链。**

---

## 16. Phase 2 边界与移交

### 16.1 严格停止

按任务书要求，本报告完成后**立即停止**，不进入 Phase 2。以下 Phase 2 项目**未实现、未部分实现**：

Monte Carlo、Parameter Stability、Multiple Testing、Deflated Sharpe Ratio、Regime Analysis、Stress Testing、Concentration、Risk of Ruin。

（可验证形式：这些指标在 `metrics.py` 中返回 `NOT_IMPLEMENTED_IN_PHASE_1` 三元组；`PHASE_2_SCOPE` 理由码在白名单中且**未被任何代码产生**。）

### 16.2 移交 Phase 2 的可用基础设施

| 能力 | 移交状态 | 备注 |
|---|---|---|
| OOS 相位门（单点咽喉） | ✅ 可用 | 任何 Phase 2 代码只要走 `utils.slice_range()` 即自动受治理 |
| 冻结声明机制 | ✅ 可用 | 进入 `FROZEN_EVALUATION` 必须携带声明 |
| canonical 指标引擎 | ✅ 可用 | 全项目唯一实现；禁止 import vectorbt |
| 失败三元组契约 | ✅ 可用 | `{value, status, reason}`，`allow_nan=False`，null 而非 NaN |
| ReasonCode 受控词表 | ✅ 可用 | 36 码，双向闭合，新增即被测试抓住 |
| Trial Ledger | ✅ 可用 | Phase 2 的 Multiple Testing / DSR 应**只从账本读 N** |
| 内容寻址代码版本 | ✅ 可用 | 项目非 git 仓库 ⇒ 用 `quantlab.versioning.code_version_hash()` |
| VBT 对账契约 | ✅ 可用 | 1e-12 数值 + 精确逐笔字段 |
| 真实 parquet e2e | ✅ 可用 | 作为回归基座 |

### 16.3 Phase 2 启动前必须先处理

1. **安装 `statsmodels` + `deflated_sharpe`**（DSR 前置依赖，§14.3）；
2. **裁定 WF_04..WF_06 的处置方式**（§14.2）—— 否则 Phase 2 可能在这些窗口上得出虚假的稳定性结论；
3. **裁定 `results.tsv` 表头**（§14.1）—— 否则台账语义在 Phase 2 会继续分叉；
4. **明确 Phase 2 的 N 只来自账本**，历史实验的 N 标 `UNKNOWN`、不参与统计。

### 16.4 建议的 Phase 2 前置动作（非本阶段范围）

- 跑一次**真实生产 WFO 并启用默认账本**，使 `experiments/trial_ledger.tsv` 首次落盘（这将同时完成 §5.5 的最后一环）；
- 在该次运行后复核 `verify_isolation.py` 的第 7 项检查应为 `VIOLATION count=0`（新产物不再越界）。

---

## 附录 A —— 本阶段产出物清单

| 类型 | 路径 |
|---|---|
| 变更清单 | `reports/evaluation/phase15_changed_files.json` |
| 对账证据 | `reports/evaluation/phase15_vbt_reconciliation.json` |
| 对账生成脚本 | `reports/evaluation/make_reconciliation_evidence.py` |
| A/B 回归结果 | `reports/evaluation/regression/ab_regression_result.json` |
| A/B 语义反转脚本 | `reports/evaluation/regression/make_pristine.py` |
| A/B 刷新脚本 | `reports/evaluation/regression/refresh_ab.py` |
| A/B 比较脚本 | `reports/evaluation/regression/compare_ab.py` |
| 本报告 | `reports/evaluation-engine-phase1.5-closure.md` |

## 附录 B —— 复查命令（任何人可独立复现）

```bash
# 全量测试（应为 329 passed）
./vbt/.venv/Scripts/python.exe -m pytest tests/ -q

# 相位门 + 越界法证复核（退出码应为 0；第 7 项应打印 VIOLATION count=3）
./vbt/.venv/Scripts/python.exe scripts/verify_isolation.py

# 重新生成对账证据（verdict 应为 PASS）
./vbt/.venv/Scripts/python.exe reports/evaluation/make_reconciliation_evidence.py

# 基线漂移复核（应仅 3 处漂移，且全部在 phase15_changed_files.json 声明内）
#   见 §12.2 的逐项 sha256 列表
```

---

*报告结束。停机判定：`INFRASTRUCTURE_CLOSED`。CF-1 = `CODE_ENFORCED`，CF-2 = `WIRING_COMPLETE`，CF-3 = `AUTHORITY_ESTABLISHED`。Phase 2 未启动。*
