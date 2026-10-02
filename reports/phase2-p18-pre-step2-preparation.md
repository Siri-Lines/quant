# P18 Step 2 开工前三项准备 —— 版本快照 / amend 接口 / MEMORY 下沉

> `P18-PRE-STEP2-1.0.0` · 2026-10-02 · 不新增实验、不改研究配置、不改既有台账事实
>
> 本报告覆盖用户在「Step 2 提效批处理」开工前要求的三件事：
> ① 版本快照（git init + `p18-closed` 标签）；② `amend_evidence_status` 治理接口；
> ③ `MEMORY.md` B 节下沉。**工具性改动，不触碰任何研究结论。**

---

## 一、版本快照（git init + `p18-closed`）

### 1.1 关键发现：换行归一 = 静默破坏守卫链

本项目全部守卫/清单/台账按**字节级 sha256** 断言，而**磁盘状态本身混用 CRLF/LF**
（实测：122 个文本文件 CRLF、202 个 LF）。因此 `.gitattributes` 若做任何 EOL 归一，
就会改变文件字节、使其 sha256 与守卫登记值不符 —— clone 出来的仓库将**无法通过回归**。

**决定性实例**：

| 文件 | 磁盘换行 | 守卫登记的哈希对应形式 |
|---|---|---|
| `scripts/walk_forward.py` | CRLF | **CRLF**（`78d2b54d…`，P14 端点） |
| `reports/evaluation/phase1_baseline.json` | CRLF | **CRLF**（守卫链**根**） |
| `data/manifests/manifest.json` | CRLF | **CRLF**（只读哨兵监控） |
| `results.tsv` / `configs/split_config.yaml` | CRLF | **CRLF** |

若用 `text eol=lf`，上述文件在 clone 后变 LF ⇒ **守卫链全断**。

### 1.2 采纳策略：`* -text`（一律不转换）

`.gitattributes` 采用**最保守**策略 —— **所有文件一律不做换行/编码转换**，
git **逐字节原样存取**。这保证
「clone 出的工作区字节 == 原工作区字节 == 守卫登记的哈希」。

> **为什么不统一到 LF？** 统一 LF 需要**同时**重写 122 个文件的磁盘字节**并**重算
> 全部守卫哈希 —— 那是一次**全项目哈希迁移**（属独立轮次的治理变更），
> 不应夹带在「建立快照」这一步里。快照的职责是**冻结现状**，不是重塑现状。

### 1.3 交付与验证

| 项 | 值 |
|---|---|
| git 版本 | 2.55.0.windows.3 |
| `core.autocrlf` | `false` |
| `core.eol` | `lf` |
| 跟踪文件数 | **307** |
| 提交 | `d7c6068` `p18-closed: Phase 2 P1-P18 快照`（标签 `p18-closed` 指向此提交） |
| 标签 | `p18-closed`（annotated） |
| 跟踪总量 | 11.76 MB（最大文件 1.29 MB，均为证据/台账） |
| 后续准备提交 | `6a3fd0d` `P18 pre-Step2: …`（本轮三项任务，位于标签之上） |

**`freqtrade/` 已排除**：它是一次**外部 git clone**（内含自己的 `.git`，体积 582M+）。
若纳入，git 会把它当成**嵌套仓库/残缺 submodule**（clone 后拿不到内容）。已整目录排除。

**验证（三重）**：

1. **字节级 clone 比对**：`git clone --no-local` 到临时目录，逐文件 sha256 比对
   → **308 个文件比对，0 处字节不一致**。
2. **扫描类测试不受 `.git` 影响**：
   - `test_no_repo_pollution`（只读哨兵，监控 `experiments/`/`configs/`/`data/` + 指定文件）→ ✅
   - `test_A_no_nan_literal_in_production_scripts`（仅扫 `scripts/`）→ ✅
   - `test_A18_svgresults_tsv_does_not_exist`（`ROOT.rglob("*svgresults*")`，
     `.git` 内无同名文件）→ ✅
3. **全量测试 ID 集合与状态不变**（git 前后）：

| 口径 | git 前 | git 后 |
|---|---|---|
| cases | 1122 | 1122 |
| passed/failed/error/skipped | 1119/0/0/3 | 1119/0/0/3 |
| ID 集合差 | — | **0 / 0** |
| 状态差 | — | **0** |

⇒ 此后所有守卫文件改动以 `git diff` 为准，不再手工重建。

---

## 二、`amend_evidence_status` 治理接口

### 2.1 为什么需要（缺陷类别：**原时间戳掩盖修订**）

直接改写 `evidence_status` 的字段会**抹掉原值** —— 读者只看到「现在是什么」，
看不到「原来是什么、何时、为何改」。本接口把每次修订落成 `revisions[]` 的
**不可变记录**，并**保留** `annotated_at`（首次标注时刻）不被动摇。

### 2.2 三条件（与 IR-7 / IR-10 **同一「系统写入」模式**）

| 条件 | 落地 |
|---|---|
| ① **只有系统能产生时间戳** | **无 `amended_at` 形参**，硬编码取 `utils.utc_now_iso()`（系统时钟）—— 调用方**无法**自报时间 |
| ② **不可逆** | 只**追加** `revisions[]`；撤销 = **再追加一条**改回去；**不**删历史、**不**改 `annotated_at` |
| ③ **校验记录来源** | 判据是**是否存在 `revisions` 记录**，而非某布尔字段值 |

**fail-closed**（7 类拒绝）：空 `field` / 空 `rationale` / `from` 与台账现值不符 /
`to==from`（空修订）/ 字段不存在（新增字段属 `annotate` 职责）/ 目标无标注 /
目标记录不存在。

### 2.3 测试（7 条，全部新增）

| 测试 | 验证 |
|---|---|
| `..._appends_revision_and_keeps_annotated_at` | 追加 `revisions`、**不覆盖** `annotated_at`、写回新值 |
| `..._timestamp_comes_from_system_clock` | **签名无时间形参** + 返回值落在调用前后时钟闭区间 |
| `..._is_fail_closed` | 上述 7 类非法输入全部拒绝 |
| `..._preserves_other_fields_and_is_additive` | 只动 `[field]` 与 `revisions`，其余逐字节不变 |
| `..._supports_multiple_successive_revisions` | 三次修订全留存（不可逆 = 追加而非删除） |
| `..._writes_lf_not_crlf` | 落盘无 CR（同 P15-D3） |
| `test_production_p18_amendment_uses_system_clock_or_is_recorded` | 生产记录的修订须有 `rationale`+`amended_at` |

守卫结果：**136 / 0 / 0 / 3**（原 129 + 新 7）。

### 2.4 ⚠️ 如实说明：既有 `amended_at=07:22:00` **非系统时钟产出（手填）**

**证据**：

| 项 | 值 |
|---|---|
| 台账文件 mtime（上次写盘） | **2026-10-02T07:21:33+00:00** |
| 记录的 `amended_at` | **2026-10-02T07:22:00+00:00** |
| 差值 | **+27 秒**，且秒位**恰为 `00`** |
| `utils.utc_now_iso()` 特征 | 截断到秒但**保留真实秒位**（如 `07:21:33`），**从不取整到 `:00`** |

⇒ **该值系手工填入（取整），非系统时钟产出。**

**处置（不改写已有条目）**：用**新接口**追加一条修订，修订 `annotation_nature` 字段，
**如实披露** 07:22:00 为手填、声明此后由接口取时钟；**既有手填值保留不改**
（不得让修订抹掉历史）。

- 追加修订的时间戳 = **`2026-10-02T08:15:38+00:00`**（**真实系统时钟**）
- `annotated_at` = `2026-10-02T04:25:23+00:00`（**保留**）
- `amended_at` = `2026-10-02T07:22:00+00:00`（**手填值保留**）
- `revisions` 现有 **2 条**：[0] `07:22:00`（原始，手填）、[1] `08:15:38`（新，系统时钟）
- 台账 sha256：`8c8a5090…` → **`80636a421fecb90b30c289414f6b1f5c312d0987dbb2081ab1b6951d96701a14`**，CRLF=0

### 2.5 顺手修正的测试假设（**基线更新，非放宽**）

`test_p15_manifest_authorizes_governance_change` 原断言「**P15** 清单的
`sha256_after` == 磁盘现值」。该断言在文件被后续期再次改动后**必然失效** ——
P15 端点是**历史记录**，与哈希守卫链「每期另起端点、不覆盖上期」的设计相矛盾。

修正后不变式：① `governance.py` **确实**在 P15 changed 块登记过；
② 其**最近一次**声明端点（由 P18 清单给出）与磁盘一致。
**覆盖更强**（旧写法只认 P15，会让 P18 之后的漂移漏检）。

---

## 三、`MEMORY.md` B 节下沉

### 3.1 字节数（**未提高 7500 B 上限**）

| 文件 | 下沉前 | 下沉后 | 变化 |
|---|---|---|---|
| `MEMORY.md` | **7498 B** | **7309 B** | **−189 B** |
| `REGISTERS.md` | 29963 B | ~32200 B | +（承接全文） |

`trim_memory.py --check` → **VERDICT: OK（占上限 73.1%，余量 191 B）**。

### 3.2 下沉内容

**B 节「系统写入状态模式（铁律）」全文（991 B）** → `REGISTERS.md`
「系统写入状态模式 —— **铁律**」节。`MEMORY.md` 保留 **1 条核心规则 + 指针**。

**新增指针行**（`MEMORY.md` 纪律节）：
> `cross_sectional` 族的 TRUE_OOS 窗口 `[2025-07-01,2026-09-01)` **已用尽**，
> 不得再用于此族的新评估（他族不受限）。一次性评估的用尽事实 → `REGISTERS.md`。

### 3.3 零丢失对照（52 条规则）

**方法**：把 `MEMORY.md` 逐行切成「规则原子」（小节标题 / 引用块 / bullet），
对**下沉前**清单逐条在 `MEMORY.md ∪ REGISTERS.md` 中做归一化子串匹配。

| 项 | 结果 |
|---|---|
| 下沉前原子总数 | **51**（8 小节 + 11 引用 + 32 bullet；含 `evidence_status` 修订第 4 实例 = 52 条规则） |
| B 节原子数 | 7（1 小节标题 + 2 引用 + 4 bullet） |
| B 节原子在 REGISTERS 中逐字找到 | **6 / 7**（唯一差异 = 小节标题被重新标注） |
| **全部原子中，两文件均找不到的** | **0** |

⇒ **零规则丢失**。唯一「未逐字匹配」的是 **B 节标题**，它在 REGISTERS 中改为
`## 系统写入状态模式 —— **铁律**（自 MEMORY.md 下沉，2026-10-02）` —— **有意标注来源**。

---

## 四、本轮涉及的文件

| 文件 | 性质 |
|---|---|
| `.gitattributes` | 新增（`* -text` 字节稳定策略） |
| `.gitignore` | 新增（排除 data/raw、venv、freqtrade/、scratch/、缓存） |
| `scripts/quantlab/evaluation/governance.py` | 新增 `amend_evidence_status` + `revisions_of`（additive） |
| `tests/regression/test_wfo_regression.py` | +7 测试；1 处基线更新（governance 端点解析） |
| `experiments/oos_evaluation_ledger.json` | 经接口追加 1 条真实时钟修订（既有条目保留） |
| `reports/phase2-p18-changed-files.json` | 登记 governance.py；刷新 OOS 台账哈希 |
| `.workbuddy/memory/MEMORY.md` | B 节下沉 + OOS 用尽指针 |
| `.workbuddy/memory/REGISTERS.md` | 承接 B 节全文 + 下沉记录 |
| `reports/phase2-p18-pre-step2-preparation.md` | 本报告 |

---

## 五、结论

1. **版本快照**：307 文件入库，clone 字节零差异，守卫链**可复现**，
   `p18-closed` 标签落定。此后守卫改动以 `git diff` 为准。
2. **`amend_evidence_status`**：接口 + 7 测试落地；**如实认定** P18 既有 `07:22:00`
   为**手填**，并以**真实时钟**（`08:15:38`）追加修订留痕，**不改写历史**。
3. **MEMORY 下沉**：B 节全文入 REGISTERS，`MEMORY.md` **7498 → 7309 B**
   （**未提上限**），**52 条规则零丢失**。
