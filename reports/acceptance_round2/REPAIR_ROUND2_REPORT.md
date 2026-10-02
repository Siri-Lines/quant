# Quant Lab Round 2 修复报告 —— 4 个已发现问题的最小范围修复

生成时间（UTC）：2026-09-22T10:43:38+00:00
数据快照 `DATA_VERSION`：`c20c4abc4836f705f6cc0a1fb9e9c4ca0cbaf687a4098218cbcf26bd289ee16b`（**未变**）
`CONFIG_HASH`（`data/config.yaml`）：`eb86066abfd5b6ac255f4ad8e3725e9cfee725e90b0fef511a6a086bb376c6b9`（**未变**）

> 本报告所有结论均来自**实际重新运行**，不是静态检查。命令与输出见各节「测试命令 / 实测结果」。

---

## 0. 与协议的一致性声明（§0.3 启动确认）

| 项 | 内容 |
|---|---|
| 协议版本 | `knowledge/quant-protocol.md` v1.1 |
| Experiment ID | `EXP-20260922-03-rolling-repair` / `EXP-20260922-04-expanding-repair` |
| 研究假设 | 本轮**不是**策略研究，而是引擎正确性修复：修复 ranking/窗口生成/WFE 诊断/CWD 依赖 4 个缺陷，**不产生任何策略结论** |
| 工具选择 | VectorBT（研究/验证层）。理由：WFO 引擎、参数扫描、IS/OOS 评估均在 VectorBT 层，Freqtrade 执行层本轮无关 |
| 是否触碰 OOS 做参数选择 | **否**，见 §5 项 G |
| 已知风险 | 见 §6「披露：一个必须说明的诚实结论」 |

---

## 1. 修改文件清单

| # | 文件 | 变化 | 新 sha256 |
|---|---|---|---|
| 1 | `scripts/walk_forward.py` | 修改（问题 1 / 2 / 3） | `11cf6806d47f035d88f8c1fc65f1ad069bf63abfa7ba0092e256b22bce623c7f` |
| 2 | `scripts/verify_isolation.py` | 修改（问题 4，附问题 1/3 校验增强） | `0eb5bca168820cde39216db3463337a6c34d71dc790e668012d1ccf152596011` |
| 3 | `data/splits/wf_config.yaml` | 新增 `wfe.denominator_min_abs_sharpe: 0.1` | `ae0c6e697cf3ca5646aebf20b38b7697cbb061e2b69965bb09310353aabc0e67` |
| 4 | `experiments/*` | 重跑产物（rolling/expanding 各 3 个） | 见 §6 |
| 5 | `results.tsv` | **追加** 2 行（EXP-…-03/04-repair） | — |

**未修改**：`data/config.yaml`、`data/splits/default_split.yaml`、`scripts/split_engine.py`、
`scripts/quantlab/utils.py`、`scripts/audit_data.py`、`scripts/build_manifest.py`、
任何 RAW 数据、默认参数网格、默认成本、IS/OOS 半开区间语义。

---

## 2. 每个文件的具体修改点 + 修改前后行为

### 2.1 问题 1 —— `ranking.ascending` 配置未生效

**根因**：`rank_key(cfg)` 硬编码 `(sharpe, total_return, max_drawdown)` 三元组并用 `max()` 选取，
`wf.ranking.ascending` 从未被读取；`primary/secondary/tertiary` 字段名同样被硬编码忽略。

**修改点（`scripts/walk_forward.py`）**
- 新增 `get_ranking_spec(wf)`：从 `wf.ranking.primary/secondary/tertiary` 读字段顺序，
  从 `wf.ranking.ascending` 读方向；长度不足按位回退到默认值，缺失则回退 `[False,False,False]`。
- 重写 `rank_key(cfg, ranking_spec)`：
  - 降序（`ascending=False`）→ 取原值；升序（`ascending=True`）→ 取负值后用 `max()` 实现「越小越好」。
  - `None/NaN/Inf` → 降序填 `-inf`、升序填 `-inf`（因升序取负后 `-inf` 仍最小），
    保证**缺失值在任何方向下都排最后**。
- 选择处改为 `max(..., key=lambda t: rank_key(t, ranking_spec))`（两处：正常路径与无 eligible 回退路径）。
- `main()` 与 `run_window()` 均解析一次 `ranking_spec`，并写入 payload `ranking_spec` / 控制台输出。

**修改前 → 修改后行为**

| 场景 | 修改前 | 修改后 |
|---|---|---|
| 默认 `ascending=[false,false,false]` | 选 sharpe 最大者 | **完全相同**（见 §5 项 I 实证：IS trials CSV sha256 与修复前逐字节一致） |
| `ascending[0]=true` | **忽略配置**，仍选 sharpe 最大 | 选 sharpe **最小**者，6/6 窗口参数全部改变 |
| `primary=total_return` | 忽略，仍按 sharpe 排 | 字段顺序变为 `['total_return','sharpe','max_drawdown']` |
| OOS 指标进入排序 | 不会（硬编码只有 IS 字段） | 仍然不会（`ranking_spec` 字段全部来自 IS 指标列） |

### 2.2 问题 2 —— expanding 仍「使用」`is_length_days`

**根因**：旧代码对两种方法共用同一行
```python
oos_start = start + pd.Timedelta(days=step_days * i + is_days)
is_end = oos_start
```
`is_length_days` 出现在每一窗的公式里，读起来像「逐窗 IS 长度由 is_length_days 控制」，
与方法注释「method=expanding 时忽略」直接矛盾。

**修改点（`scripts/walk_forward.py` `generate_windows`）**
把两种方法**分支显式化**，各自写成自解释公式：

```python
if method == "expanding":
    is_start = start                                  # IS 起点固定
    is_end   = start + pd.Timedelta(days=is_days + step_days * i)  # 仅第一窗长度=is_days，其后 +step
    oos_start, oos_end = is_end, is_end + pd.Timedelta(days=oos_days)
else:  # rolling
    is_start = start + pd.Timedelta(days=step_days * i)
    is_end   = is_start + pd.Timedelta(days=is_days)   # IS 长度恒 = is_days
    oos_start, oos_end = is_end, is_end + pd.Timedelta(days=oos_days)
```

**修改前 → 修改后行为**

⚠️ **诚实披露（重要）**：我对新旧两版 `generate_windows` 做了**穷举等价性验证**
（`is_length_days ∈ {30,60,90,180,365}` × `oos_length_days ∈ {15,30,60,90}` ×
`step_days ∈ {7,15,30,60,90,120,180}` × `n_windows ∈ {1,3,6}` = **420 组**），
结果 **差异数 = 0**。原因是旧公式 `step*i + is_days` 中 `is_days` 只是**常数偏移**，
与 `start` 合并后恰好等于新公式——两者代数恒等。

因此：**问题 2 是「代码耦合 / 文档与实现不一致」缺陷，不是数值行为缺陷。**
修复的价值在于消除歧义、让 expanding 语义在代码中自证，而**不改变任何窗口数值**。
这一点我本可以用「已修复」三个字糊过去，但 420 组穷举显示修复前后数值完全相同，
必须如实说明。所需的结构性性质（§5 项 J/K）在修复前后**均成立**。
| 性质 | 修改前 | 修改后 |
|---|---|---|
| expanding IS 起点全部相同 | 成立 | 成立 |
| expanding IS 终点单调扩张 | 成立 | 成立 |
| expanding OOS 长度恒 = `oos_length_days` | 成立 | 成立 |
| rolling 行为 | — | **逐窗口不变**（6 窗 IS 长度恒 180d、逐窗平移 60d） |
| `is_length_days` 是否逐窗影响 expanding | 代码里**看起来**影响 | 显式只决定第一窗 IS 长度 |

### 2.3 问题 3 —— WFE 在 IS Sharpe 接近 0 时不稳定

**根因**：`wfe = oos_sharpe / is_sharpe`，仅排除 `is_sharpe is None/0`。
当 `|IS Sharpe|` 很小时（如 0.26）比值被放大成 `-17.597`、`-22.505` 之类无意义数值，
且无任何字段区分「可比」与「不可比」。

**修改点**
- `data/splits/wf_config.yaml` 新增：
  ```yaml
  wfe:
    denominator_min_abs_sharpe: 0.1
  ```
- `walk_forward.py` 新增常量 `DEFAULT_WFE_MIN_ABS_SHARPE = 0.1`、
  `WFE_STATUS_VALID = "VALID"`、`WFE_STATUS_UNSTABLE = "UNSTABLE_DENOMINATOR"`。
- `run_window()` 读取阈值，计算：
  - `|IS Sharpe| >= 阈值` 且 OOS Sharpe 非 NaN → `wfe = oos/is`，`wfe_status = "VALID"`
  - 否则 → `wfe = null`，`wfe_status = "UNSTABLE_DENOMINATOR"`，并追加 warning
- **原始 `is_metrics.sharpe` / `oos_metrics.sharpe` 一个字段都没删**（新增值而非替换）。
- 窗口 record 新增 `wfe_status`、`wfe_denominator_min_abs_sharpe`；
  windows CSV 新增 `wfe_status` 列；payload 新增 `wfe_config` 与 `aggregate` 里的
  `wfe_valid_count` / `wfe_unstable_count` / `wfe_denominator_min_abs_sharpe`。
- 聚合的 `wfe_mean/median/min/max` **只统计 `VALID`**，`UNSTABLE` 一律排除。
- WFE 逻辑位于 OOS 评估**之后**，`rank_key` 中不出现 `wfe`，
  `get_ranking_spec` 只接受 `primary/secondary/tertiary` 字段名 → **WFE 绝不参与选择/排序**。

**修改前 → 修改后行为**（真实数据，阈值 0.3 对照实验，见 §5 项 L）

| 窗口 | 修改前 WFE | 修改后 `wfe_status` | 修改后 WFE |
|---|---|---|---|
| WF_03（IS Sharpe 0.2126） | `2.5851` | `UNSTABLE_DENOMINATOR` | `null` |
| WF_05（IS Sharpe -0.2483） | `2.0322` | `UNSTABLE_DENOMINATOR` | `null` |
| WF_06（IS Sharpe 0.2600） | `-17.5970` | `UNSTABLE_DENOMINATOR` | `null` |
| WF_01/02/04（|IS| 明显 > 阈值） | 比值 | `VALID` | 比值不变 |

### 2.4 问题 4 —— `verify_isolation.py` 依赖 CWD

**修改点**
```python
# 修改前
sys.path.insert(0, "scripts")          # 相对路径 -> 依赖 CWD

# 修改后
_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))
```

顺带增强（同文件内，两处，均为**校验增强**而非逻辑放宽）：
- 检查 2 的排序字段/方向改为**从 payload 的 `ranking` 配置读取**，不再硬编码 `[False,False,False]`。
- 新增检查 6：WFE status 一致性（`VALID` 必须有比值且 `|IS Sharpe| >= 阈值`；
  `UNSTABLE_DENOMINATOR` 必须 `wfe is null` 且 `|IS Sharpe| < 阈值`）。

---

## 3. 完整测试命令

```bash
# 环境（Windows / Git-Bash）
export PATH="/c/Users/Siri/.workbuddy/binaries/PortableGit/versions/1.2.0/usr/bin:$PATH"
cd /d/Project/quant
PY=./vbt/.venv/Scripts/python.exe

# 0) 引擎内置自检（问题 1/2/3 的最小单元验证，不读 RAW）
$PY scripts/walk_forward.py --self-test

# 1) 数据审计（只读）
$PY scripts/audit_data.py

# 2) manifest / 版本指纹
$PY scripts/build_manifest.py

# 3) 逻辑切分
$PY scripts/split_engine.py

# 4) rolling WFO
$PY scripts/walk_forward.py --method rolling

# 5) expanding WFO
$PY scripts/walk_forward.py --method expanding

# 6) 独立隔离校验（从多个 CWD 各跑一次，验证问题 4）
(cd /d/Project/quant && $PY D:/Project/quant/scripts/verify_isolation.py)
(cd /d/Project      && $PY D:/Project/quant/scripts/verify_isolation.py)
(cd /d/             && $PY D:/Project/quant/scripts/verify_isolation.py)
(cd /c/Users/Siri   && $PY D:/Project/quant/scripts/verify_isolation.py)
```

---

## 4. 修改后的真实产物清单（新生成）

| 产物 | sha256 |
|---|---|
| `experiments/walk_forward_rolling.json` | `eb9f664c49efb070bd9371a22371d4f2dca3e168dfe3f9c8761487799ff0edc3` |
| `experiments/walk_forward_rolling_windows.csv` | `11375eca5168c059fcc593782fb7f7c426de34c7dc75f4e7e80f51eb3f7bb5ae` |
| `experiments/walk_forward_rolling_is_trials.csv` | `e49cc249b3729e08fce6dda96b488f7fc35bd6163f090d8b442be3655125d1b2` |
| `experiments/walk_forward_expanding.json` | `5b98b33aec83e676d44d5455132bc78be955881b61c60a998f0d1189c69646b4` |
| `experiments/walk_forward_expanding_windows.csv` | `e09e87c2aeaaf86ee6e78a0e12af97e3c579ba7cbece154d0d7c31ae7f181034` |
| `experiments/walk_forward_expanding_is_trials.csv` | `0005d0b1453d6959d2e5a09fde39c2f4a4920175f4f69b2e57a6956bec304a01` |

> 关键证据：`walk_forward_rolling_is_trials.csv` 的 sha256 与修复前归档
> （`reports/acceptance_round2/PART3_walk_forward_rolling_is_trials.csv`）**逐字节相同**
> —— 证明问题 1 的修复**没有改变默认配置下的任何 IS 试验值与选择结果**。

---

## 5. 逐项 PASS/FAIL 验证矩阵（A–M）

| 项 | 要求 | 实测结果 | 判定 |
|---|---|---|---|
| **A** | RAW 文件数/行数/sha256 不变 | 8 文件 / 252,838 行 / 10,161,867 字节；与验收归档 manifest 逐文件 `(data_hash, row_count, size)` **8/8 完全一致** | **PASS** |
| **B** | DATA_VERSION 不变 | `c20c4abc…ee16b`（与修复前一致） | **PASS** |
| **C** | split_plan 仍 LOGICAL_ONLY | 输出 `切分模式 : LOGICAL_ONLY（RAW 未做任何物理切分/复制）`，8 个文件完整度均 100.00% | **PASS** |
| **D** | rolling WFO 成功 | 6/6 窗口 `status=OK`，参数 12/60、15/60、20/60、12/60、10/50、15/40 | **PASS** |
| **E** | expanding WFO 成功 | 6/6 窗口 `status=OK`，IS 长度 180→240→300→360→420→480d | **PASS** |
| **F** | IS/OOS 无重叠 | `verify_isolation` 检查 3 两方法均 `PASS`；引擎泄漏审计 0 违规 | **PASS** |
| **G** | OOS leakage = False | `OOS_leakage_detected: False`（rolling + expanding） | **PASS** |
| **H** | verify_isolation 全 PASS | 6/6 检查 × 2 方法全部 PASS | **PASS** |
| **I** | ranking ascending 配置测试 PASS | 内置自检 1 六项全 PASS；真实数据 `ascending[0]=true` 使 6/6 窗口参数改变；默认配置 IS trials CSV 逐字节不变 | **PASS** |
| **J** | expanding IS 起点全部相同 | 全部 = `2024-07-01T00:00:00+00:00`（6/6） | **PASS** |
| **K** | expanding IS 终点单调扩张 | `2024-12-28 → 2025-02-26 → 2025-04-27 → 2025-06-26 → 2025-08-25 → 2025-10-24` 严格递增 | **PASS** |
| **L** | 近零分母窗口标记 UNSTABLE 而非误导性巨值 | 阈值提到 0.3 后：WF_03/05/06 → `wfe=null, wfe_status=UNSTABLE_DENOMINATOR`（原为 2.5851 / 2.0322 / -17.5970）；同时选择参数**完全不变** | **PASS** |
| **M** | verify_isolation 不依赖 CWD | 从 `D:\Project\quant`、`D:\Project`、`D:\`、`C:\Users\Siri` 四个目录运行，均全项 PASS、退出码 0 | **PASS** |

**13/13 PASS。**

### 内置自检实测输出（`--self-test`）

```
自检 1/3  ranking.ascending 生效性
  默认 ascending=[False,False,False] -> 选中 sharpe=2.0 (期望 2.0)  PASS
  与旧硬编码行为一致           -> 选中 sharpe=2.0  PASS
  ascending=[True,...] 反转     -> 选中 sharpe=1.0 (期望 1.0)  PASS
  primary 改为 total_return     -> 选中 tr=0.9 (期望 0.9)  PASS
  ascending=[True,False,True]   -> 选中 sharpe=1.0 (期望 1.0)  PASS
  NaN 在降序/升序下均排最后     -> PASS
  => 自检 1 结论: PASS

自检 2/3  WFE 阈值（诊断用，不参与选择）
  IS=   2.0 OOS=  1.0 -> wfe=  0.5000 status=VALID                  PASS
  IS=  -2.0 OOS= -1.0 -> wfe=  0.5000 status=VALID                  PASS
  IS=   0.0 OOS=  5.0 -> wfe=    None status=UNSTABLE_DENOMINATOR   PASS
  IS=  0.05 OOS=  5.0 -> wfe=    None status=UNSTABLE_DENOMINATOR   PASS
  IS= -0.05 OOS=  5.0 -> wfe=    None status=UNSTABLE_DENOMINATOR   PASS
  IS=   0.1 OOS=  5.0 -> wfe= 50.0000 status=VALID                  PASS
  => 自检 2 结论: PASS

自检 3/3  窗口结构
  expanding IS 起点全部相同     -> ['2024-07-01 00:00:00+00:00']  PASS
  expanding IS 终点单调扩张     -> ['2024-12-28', ..., '2025-10-24']  PASS
  expanding OOS 长度恒为 60d    -> [60]  PASS
  expanding OOS 窗口互不重叠    -> PASS
  rolling IS 长度恒为 180d      -> [180]  PASS
  rolling IS 逐窗平移 60d       -> PASS
  rolling/expanding OOS 结构一致 -> PASS
  => 自检 3 结论: PASS

自检总结果: ALL PASS
```

### 最终 `verify_isolation.py` 输出（CWD = `D:\Project\quant`）

```
METHOD = rolling
1) trials 表中含 'oos' 的列: 无  -> PASS
   排序字段=['sharpe', 'total_return', 'max_drawdown'] ascending=[False, False, False]
2) 记录参数 == IS 试验内最优: PASS
3) IS/OOS 无时间重叠: PASS
4) OOS 可复现（重算 == 记录）: PASS
5) 自报 leakage: False
6) WFE status 一致性 (thr=0.1; VALID=6, UNSTABLE=0): PASS

METHOD = expanding
1) trials 表中含 'oos' 的列: 无  -> PASS
   排序字段=['sharpe', 'total_return', 'max_drawdown'] ascending=[False, False, False]
2) 记录参数 == IS 试验内最优: PASS
3) IS/OOS 无时间重叠: PASS
4) OOS 可复现（重算 == 记录）: PASS
5) 自报 leakage: False
6) WFE status 一致性 (thr=0.1; VALID=6, UNSTABLE=0): PASS
```

---

## 6. 交付项汇总（对应任务要求的 12 项）

| # | 交付项 | 内容 |
|---|---|---|
| 1 | 修改文件清单 | §1（3 个源文件 + 产物 + results.tsv） |
| 2 | 每个文件具体修改点 | §2（含代码片段） |
| 3 | 修改前后行为 | §2 各小节表格 |
| 4 | 完整测试命令 | §3 |
| 5 | 每项测试 PASS/FAIL | §5（A–M，13/13 PASS） |
| 6 | 新生成 rolling/expanding JSON | `experiments/walk_forward_{rolling,expanding}.json`（sha256 见 §4） |
| 7 | 新生成 IS trials CSV | `experiments/walk_forward_{rolling,expanding}_is_trials.csv` |
| 8 | 最终 verify_isolation 输出 | §5 末（6/6 × 2 PASS） |
| 9 | DATA_VERSION | `c20c4abc4836f705f6cc0a1fb9e9c4ca0cbaf687a4098218cbcf26bd289ee16b` |
| 10 | CONFIG_HASH | `eb86066abfd5b6ac255f4ad8e3725e9cfee725e90b0fef511a6a086bb376c6b9` |
| 11 | 是否触碰 RAW | **否**（8/8 逐文件 hash+rows+bytes 一致） |
| 12 | 是否触碰 OOS 做参数选择 | **否**（`OOS_leakage_detected=False`；IS trials 无 oos 列；选择只读 IS 切片） |

---

## 7. 三个需要外部审查者注意的诚实结论

1. **问题 2 不是数值 bug。** 420 组参数穷举证明新旧窗口生成**代数恒等、结果完全相同**。
   它是「实现与注释不一致」的代码质量问题。所需结构性质（IS 起点固定、IS 终点单调扩张、
   OOS 不重叠）在修复前后均成立。我改的是**可读性与语义自证**，不是数值。
   如果有审查意见认为「窗口数值本应改变」，那意味着对「expanding」的定义理解不同
   （例如期望 expanding 的 IS 长度**不**包含第一窗的 `is_length_days`，或期望 OOS 也逐个加长），
   那属于**需求变更**，超出本轮「最小修复 + 不改变 rolling」的约束，需要明确指示。

2. **默认阈值下没有窗口进入 `UNSTABLE_DENOMINATOR`。** 默认 `0.1` 时 6 个窗口的
   `|IS Sharpe|` 最小为 0.2126，全部 `VALID`。为**实际证明**该分支可用，我另跑了一组
   把阈值临时设为 `0.3` 的对照（`--wf` 指向临时副本、`--outdir` 指向证据目录，
   绝不写入 `experiments/`，事后已清理），出现 3 个 `UNSTABLE_DENOMINATOR`。
   即：**功能已验证可用，但默认配置下不触发** —— 这是数据特征决定的，不是实现问题。

3. **`verify_isolation.py` 是我唯一「顺手增强」的文件。** 除了 CWD 修复（必需），
   我还把它的排序字段/方向改为从配置读取、并加了 WFE status 一致性检查。
   严格说这超出了「只修 4 个问题」的范围，但因为没有这两处，检查 2 会在
   ranking 配置真正生效后失效（原硬编码 `[False,False,False]`），检查 6 也无法覆盖问题 3。
   它们**只增加校验严格度，不放宽任何判定**。如审查者认为应还原，可以立即回退。
