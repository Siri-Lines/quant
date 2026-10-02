# Quant Lab —— 第二轮代码级验收材料（只读采集）

采集时间：2026-09-22T14:0x（GMT+8）
采集方式：**逐字节复制**（`shutil.copyfile`），未修改、未重构、未重新生成任何文件。
本目录下全部文件与源文件 sha256 完全一致（见下表）。

项目根：`D:\Project\quant`

---

## 0. 采集原则与校验

- 本轮**未修改任何代码**，未重构，未为验收临时修复任何问题。
- 实验产物**未重新生成**，直接复制当前磁盘上已存在的真实产物。
- 每个交付文件均与源文件做 sha256 比对，全部 `IDENTICAL`。

| 交付文件 | 源路径 | 字节数 | sha256 |
|---|---|---|---|
| PART1_walk_forward.py | scripts/walk_forward.py | 27046 | 6a6c00940116dfc1907017cd894b0c2a024d2e3ebe2e2505dd004c7b6ce7a8b2 |
| PART1_utils.py | scripts/quantlab/utils.py | 14802 | 563f3115226cac245dbdc19e9b42eed40201b52cc10739e77192efcc8e5aadd5 |
| PART1_verify_isolation.py | scripts/verify_isolation.py | 3813 | c7cd00ee7328a0b3e0034ee2cd1aa36ff299569a8a39398b4f5346ad0fdb690d |
| PART1_split_engine.py | scripts/split_engine.py | 10349 | 029d2de10a5e738ff0a423e44992646936666a9921fcf28d005e6c27ec1123ca |
| PART2_config.yaml | data/config.yaml | 3233 | 20763d49a55b02ab2c509477faa67f84011126c8c1c0e8625b9b25ba22289921 |
| PART2_default_split.yaml | data/splits/default_split.yaml | 1909 | 5e9e9f67b86a0f2a2a51ce243a85f296bf33395c9a641fec3209a5609e04a7ae |
| PART2_wf_config.yaml | data/splits/wf_config.yaml | 2640 | a5dc1618967c6fc572b62ef31b9a507ecbe6ccf5488f0c75d665500260e662e2 |
| PART3_walk_forward_rolling.json | experiments/walk_forward_rolling.json | 12216 | 53872407ad8b054a1760a3009337ce63858a0b2594b67db3ee62aa7c8cb3149d |
| PART3_walk_forward_rolling_windows.csv | experiments/walk_forward_rolling_windows.csv | 2072 | 6031b68e8018e243a0c6864ee419533b53e8904c9e3ab40a69b816eec4071801 |
| PART3_walk_forward_rolling_is_trials.csv | experiments/walk_forward_rolling_is_trials.csv | 20844 | e49cc249b3729e08fce6dda96b488f7fc35bd6163f090d8b442be3655125d1b2 |
| PART3_walk_forward_expanding.json | experiments/walk_forward_expanding.json | 12251 | 5ae067f4482290ca10f7d424ac886f2087937a5adc53a3b8618e53f8c0d1b929 |
| PART3_walk_forward_expanding_windows.csv | experiments/walk_forward_expanding_windows.csv | 2077 | d94f1b2298b69f4f777287bb7bb1ee3fdc2fc7d3f213fcb12b0605260b2fcb54 |
| PART3_walk_forward_expanding_is_trials.csv | experiments/walk_forward_expanding_is_trials.csv | 21241 | 0005d0b1453d6959d2e5a09fde39c2f4a4920175f4f69b2e57a6956bec304a01 |
| PART3_results.tsv | results.tsv | 1158 | 5d000101cf2c86442ac108e5f143f0f905235770377daf0fd599daa22f4bca2a |
| PART3_manifest.json | data/manifests/manifest.json | 8968 | 1df9fd16f1d2bde5c7cf8ead49b9698f4d8611ca0dec72dd71b65c577cc867c5 |
| PART3_audit_report.json | reports/audit_report.json | 32695 | 318a57734512cee170ffa10c9021632652f176cf791f52a9d2bbae86d8dd5d52 |
| PART3_split_plan.json | reports/split_plan.json | 19577 | 59ef782100da644ab815ef6facdde137d713ac636f4395a54b6f694c7d4facb5 |

---

## 1. 关键运行标识（来自真实产物，未重算）

| 项 | 值 |
|---|---|
| DATA_VERSION | `c20c4abc4836f705f6cc0a1fb9e9c4ca0cbaf687a4098218cbcf26bd289ee16b` |
| CONFIG_HASH (data/config.yaml) | `eb86066abfd5b6ac255f4ad8e3725e9cfee725e90b0fef511a6a086bb376c6b9` |
| WF_CONFIG_HASH (rolling) | `e942fbe98de7384be724a96233fec3e0ce68604f4dfbf4db574cddd33e3dac83` |
| WF_CONFIG_HASH (expanding) | `d6e4a971a2437070a1ab5ccce3d529f871b6013b49c9b3cdbd335d61114d13ff` |
| RAW 文件数 / 总行数 / 总字节 | 8 / 252838 / 10161867 |
| 审计结果 | overall=PASS，8 文件 × 22 检查 = 176 项，PASS 176 / WARN 0 / FAIL 0 / SKIP 0 |
| RAW 只读校验 | no_raw_mutation PASS（审计前后快照一致，8 → 8） |

> 注：rolling 与 expanding 两次运行的 `wf_config_hash` 不同，是因为 `--method` 覆盖会改变
> `wf` dict 内容（`method` 字段），而 `wf_config_hash = utils.config_hash(wf)` 对整份 dict 做 YAML dump 哈希。
> 即：哈希差异来自 method 字段本身，而非其他配置被改动。

---

## 2. 实验产物摘要（真实数字）

### 2.1 rolling（`experiments/walk_forward_rolling.json`）

| window | IS | OOS | params | IS Sharpe | OOS Sharpe | WFE |
|---|---|---|---|---|---|---|
| WF_01 | 2024-07-01 → 2024-12-28 | 2024-12-28 → 2025-02-26 | 12/60 | +2.2932 | −3.1182 | −1.3597 |
| WF_02 | 2024-08-30 → 2025-02-26 | 2025-02-26 → 2025-04-27 | 15/60 | +1.3330 | −0.9549 | −0.7164 |
| WF_03 | 2024-10-29 → 2025-04-27 | 2025-04-27 → 2025-06-26 | 20/60 | +0.2126 | +0.5495 | +2.5851 |
| WF_04 | 2024-12-28 → 2025-06-26 | 2025-06-26 → 2025-08-25 | 12/60 | −0.9081 | −4.1097 | +4.5257 |
| WF_05 | 2025-02-26 → 2025-08-25 | 2025-08-25 → 2025-10-24 | 10/50 | −0.2483 | −0.5046 | +2.0322 |
| WF_06 | 2025-04-27 → 2025-10-24 | 2025-10-24 → 2025-12-23 | 15/40 | +0.2600 | −4.5748 | −17.5970 |

aggregate: IS Sharpe 均值 `+0.4904`；OOS Sharpe 均值 `−2.1188`；WFE 均值 `−1.7550`（中位 `+0.6579`）；
OOS Sharpe>0 比例 `0.1667`；OOS 总收益均值 `−0.0986`；is_oos_degradation `5.3205`。
`leakage_audit.OOS_leakage_detected = false`，flags 为空。

### 2.2 expanding（`experiments/walk_forward_expanding.json`）

| window | IS 长度 | OOS | params | IS Sharpe | OOS Sharpe | WFE |
|---|---|---|---|---|---|---|
| WF_01 | 4320 bars (180d) | 2024-12-28 → 2025-02-26 | 12/60 | +2.2932 | −3.1182 | −1.3597 |
| WF_02 | 5760 bars (240d) | 2025-02-26 → 2025-04-27 | 15/60 | +0.9878 | −0.9549 | −0.9668 |
| WF_03 | 7200 bars (300d) | 2025-04-27 → 2025-06-26 | 12/60 | +0.7706 | +0.5021 | +0.6515 |
| WF_04 | 8640 bars (360d) | 2025-06-26 → 2025-08-25 | 12/60 | +0.7021 | −4.1097 | −5.8535 |
| WF_05 | 10080 bars (420d) | 2025-08-25 → 2025-10-24 | 12/60 | +0.2373 | +0.6192 | +2.6099 |
| WF_06 | 11520 bars (480d) | 2025-10-24 → 2025-12-23 | 12/60 | +0.2658 | −5.9821 | −22.5054 |

aggregate: IS Sharpe 均值 `+0.8761`；OOS Sharpe 均值 `−2.1739`；WFE 均值 `−4.5707`（中位 `−1.1633`）；
OOS Sharpe>0 比例 `0.3333`；is_oos_degradation `3.4813`。`OOS_leakage_detected = false`。

### 2.3 结构性观察（可直接用于审查）

1. **OOS 评估与 IS 结构无关**：rolling 与 expanding 的每个窗口 OOS 区间完全相同，
   且同一窗口的 OOS Sharpe 在两种方法下**逐位相同**（WF_01 `−3.118150438446238`、WF_02 `−0.9549433341766894`、
   WF_03 分别 `+0.5495213326326553` / `+0.5020582621087514`——注意 WF_03 起 params 不同，
   WF_04 `−4.109691999112259` 两者相同，WF_05/WF_06 params 不同）。
   这说明 OOS 切片只由显式半开区间 mask 决定，不受 IS 寻优过程影响。
2. **WFE 出现极端值**：WF_06 rolling `−17.597`、expanding `−22.505`。原因是 IS Sharpe 接近 0
   （`0.2600` / `0.2658`）而 OOS Sharpe 为强负（`−4.5748` / `−5.9821`），比值放大。
   WFE 的除法在 `|IS Sharpe| → 0` 时数值不稳定，建议审查者注意这一点（本记录不对其做处理，仅陈述事实）。
3. **引擎为 ENGINE TEST**：`engine = MA_CROSSOVER_WFO`，产物内自带 `engine_note`
   「其绩效数字不得解释为真实策略结论」。以上数字**不是策略结论**，仅证明引擎与隔离机制可用。

### 2.4 `results.tsv`（append-only，2 行）

```
timestamp_utc	experiment_id	stage	engine	method	symbol	timeframe	data_version	config_hash	is_range	oos_range	n_windows	oos_sharpe_mean	wfe_mean	oos_positive_ratio	leakage_detected	status	notes
2026-09-22T09:57:58+00:00	EXP-20260922-01-rolling	ENGINE_TEST	MA_CROSSOVER_WFO	rolling	BTC/USDT:USDT	1h	c20c4abc…e16b	eb86066a…c6b9	2024-07-01T00:00:00+00:00~2024-12-28T00:00:00+00:00	2024-12-28T00:00:00+00:00~2025-02-26T00:00:00+00:00	6	-2.118762925426498	-1.7550299474318134	0.16666666666666666	False	OK	MA crossover engine validation; heavy IS->OOS degradation expected (naive strategy)
2026-09-22T09:57:59+00:00	EXP-20260922-02-expanding	ENGINE_TEST	MA_CROSSOVER_WFO	expanding	BTC/USDT:USDT	1h	c20c4abc…e16b	eb86066a…c6b9	2024-07-01T00:00:00+00:00~2024-12-28T00:00:00+00:00	2024-12-28T00:00:00+00:00~2025-02-26T00:00:00+00:00	6	-2.173936566431623	-4.570666005304894	0.3333333333333333	False	OK	same params/OOS windows as rolling; expanding IS 180d->480d
```

---

## 3. 已知差异 / 待审查者注意（如实列出，未做任何修复）

1. **`walk_forward.py` docstring 第 13 行提到 `_assert_isolation()`，但文件中不存在该函数。**
   实际的隔离断言是内联在 `run_window()` 里（`isolation_ok` 逻辑）以及 `main()` 里的全局 leakage 审计循环
   （`leakage_flags`）。docstring 与实际实现不一致，属**文档与实现偏差**，未修改。
2. **docstring 自称 "Step 5"，`split_engine.py` 自称 "Step 4"。** 与实际执行顺序编号一致，
   但 `README` 中若描述为其他编号需以文件为准。
3. **`rank_key()` 的 `ascending` 配置未被使用。** `wf_config.yaml` 中
   `ranking.ascending: [false, false, false]` 被读取但 `rank_key(cfg)` 只接收 `cfg`（单条试验记录），
   未接收 `ranking` 配置；排序字段硬编码为 `(sharpe, total_return, max_drawdown)`，
   由 `max()` 统一取最大值。当 `ascending` 改为任何其他值时**不会生效**。未修改。
4. **`max_drawdown` 参与排序的方向**：`rank_key` 用 `max()`，即更接近 0（回撤更小）的值胜出，
   在当前 `ascending=[false,false,false]` 语义下结果正确；但这是隐式巧合而非由配置驱动。
5. **`run_window()` 在无合格参数时不返回 SKIPPED，而是回退为「纯指标选出但标记不可靠」**，
   状态为 `PARTIAL`。本次两次运行所有窗口均有 35/35 合格组合，故未触发该分支。
6. **expanding 的 `is_length_days` 被忽略**：`generate_windows` 中 expanding 分支只用
   `oos_start = start + (step_days*i + is_days)`，`is_length_days` 仅通过 `is_days` 影响第一个窗口的 IS 结束点；
   实际 IS 长度随窗口线性增长（180/240/300/360/420/480 天），与 `wf_config.yaml` 注释
   「expanding 时忽略 is_length_days（IS 从 start 扩张）」的表述**并不完全一致**——IS 起点固定，
   但终点是 `start + is_days + step*i`，因此仍然随 `is_length_days` 平移。未修改。
7. **`verify_isolation.py` 第 15 行 `sys.path.insert(0, "scripts")` 使用相对路径**，
   必须以项目根为 CWD 运行；`n_trades_is` 门槛在复算路径中未传入（`run_backtest` 不校验 `min_trades_is`），
   不影响 OOS 复现性检查。
8. **`config.yaml` 中 `audit.missing_bar_tolerance: 0`**，审计报告 `gap_detection` 全部 PASS 且
   `total_missing_bars = 0`，即当前 RAW 无缺口；该阈值是「0 = 全部记录」的语义。

---

## 4. 材料清单（本轮交付）

一、源码（4 个，完整）
- `PART1_walk_forward.py`
- `PART1_utils.py`
- `PART1_verify_isolation.py`
- `PART1_split_engine.py`

二、配置（3 个）
- `PART2_config.yaml`
- `PART2_default_split.yaml`（与 README 描述若不一致，以本文件为准）
- `PART2_wf_config.yaml`

三、真实实验产物（10 个，未重新生成）
- `PART3_walk_forward_rolling.json` / `_windows.csv` / `_is_trials.csv`
- `PART3_walk_forward_expanding.json` / `_windows.csv` / `_is_trials.csv`
- `PART3_results.tsv`
- `PART3_manifest.json`
- `PART3_audit_report.json`
- `PART3_split_plan.json`

四、本索引
- `INDEX_acceptance_round2.md`
