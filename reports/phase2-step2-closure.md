# Phase 2 · Step 2 收口补充（第二轮）

> 生成时间（UTC）：2026-10-03T05:15Z
> 范围：**不新增功能**。仅做①登记表派生核验 ②负向对照 ③`run_tests.py` 三态退出码
> ④`session_timeline.py` 删除 ⑤原始 diff 留档。
> 约束沿用：不新增实验、不改研究配置与台账内容、**禁止改写历史**（无 amend/rebase/reset/tag -f）。

---

## 0. 结论速览

| 项 | 结论 |
|---|---|
| `current_round_manifest` 是否通配 | **否**。由 `_PHASE_REGISTRY` 末项派生；`_discover_latest_round_manifest()`（glob/regex）**已删除** |
| env 覆盖是否 fail-closed | **是**。env → 登记表末项 → 默认 P15（更旧更窄）；登记表空/异常一律**收缩** |
| 单一来源测试 | **已加** `test_phase_registry_is_single_source`（断言两处 `_PHASE_REGISTRY` 恒等） |
| 负向对照 C（伪造更新期清单） | **PASS** —— 写入**仍被拦截** |
| `PYTEST_DEBUG_TEMPROOT` 能否消除 `\\?\` | **能**（实测：改根后整条 garbage 清理消失） |
| `run_tests.py` 三态退出码 | **已实施**：0 / 10 / 非零；四态 E2E 实测通过 |
| `session_timeline.py` | **已删除**（新提交，未改写历史） |
| **`append_log.py` 自我追加缺陷** | **实测发现并修复**（新加 `--target`；附回归测试） |
| 终局全量 | **1130 passed / 3 skipped / EXIT=0** |
| 守卫回归 | **140 tests / 0 failed / 0 errors / 3 skipped** |

---

## 1. `current_round_manifest` 完整代码

`scripts/quantlab/frozen_preflight.py`（当前 sha256 = `9b637a81c970cdfab44d4e9943710fb32c7d7e00b1d230492933475ec433fc6e`）：

```python
#: ``(期名, 清单文件名, 是否 Phase 2)``，**从旧到新**排列。
#: ⚠️ **加一期只改这里**（加一行）。下列全部由它派生：
#:   * latest_phase_manifest（「当前轮」清单 = **本表最后一项**）；
#:   * 守卫测试的 _PHASE_ORDER_NEWEST_LAST / _authorized_change /
#:     _prev_endpoint_hash / 覆盖集扫描。
#: **不含 Phase 1.5** —— 它与 P4–P18 不是同一条链。
_PHASE_REGISTRY: tuple[tuple[str, str, bool], ...] = (
    ("PHASE_2_P4",  "phase2-p4-changed-files.json",  True),
    ("PHASE_2_P5",  "phase2-p5-changed-files.json",  True),
    # ... P6 … P17 ...
    ("PHASE_2_P18", "phase2-p18-changed-files.json", True),
)

#: Phase 1.5 的清单文件名（**不在** _PHASE_REGISTRY 内）。
_PHASE_1_5_MANIFEST = "phase15_changed_files.json"


def latest_phase_manifest() -> str | None:
    """最新一期的 phase 清单文件名 = _PHASE_REGISTRY 的**最后一项**。

    **不扫描目录、不做通配匹配**：期次只能由显式登记表决定。
    若用 ``glob``，任何被意外放入 reports/ 的 phase2-p99-*.json
    都会立刻成为「当前轮」，从而获得对受保护文件的写入授权（伪造攻击面）。
    """
    if not _PHASE_REGISTRY:
        return None
    return _PHASE_REGISTRY[-1][1]      # ← 登记表末项，不扫目录


def current_round_manifest() -> str:
    """返回「当前轮」清单文件名。优先级（**fail-closed**）：
      1. 环境变量 QUANT_CURRENT_ROUND_MANIFEST —— 显式注入（测试/CI）；
      2. latest_phase_manifest()：_PHASE_REGISTRY 最后一项；
      3. 兜底：_DEFAULT_CURRENT_ROUND_MANIFEST（严格的安全姿态）。
    """
    env = os.environ.get("QUANT_CURRENT_ROUND_MANIFEST")
    if env:
        return env
    try:
        latest = latest_phase_manifest()
    except Exception:
        latest = None
    return latest or _DEFAULT_CURRENT_ROUND_MANIFEST
```

### 「自动发现」的实现说明

**它已经不再是「自动发现」** —— 这是本轮的关键改动。

* **改前**：存在 `_discover_latest_round_manifest()`，用 `reports/` 目录 **glob + 正则** 取
  「最大期号」。后果：`reports/` 里凭空出现 `phase2-p99-changed-files.json` ⇒ 立刻被当成
  「当前轮」⇒ **获得对受保护文件的写入授权**（伪造攻击面）。
* **改后**：**删除**该函数，改为从 `_PHASE_REGISTRY` **取末项**。期次只能**显式登记**，
  `reports/` 目录内容**无法**影响「当前轮」。
* **fail-closed 三态实测**（`latest or default`）：

  | 场景 | `current_round_manifest()` |
  |---|---|
  | 登记表正常 | `phase2-p18-changed-files.json`（= 末项） |
  | env 覆盖 | `phase2-p99-changed-files.json`（照用，**唯一**旁路） |
  | 登记表清空 | `phase2-p15-changed-files.json`（**更旧更窄**，收缩而非扩张） |
  | 委托抛异常 | 同上（`except → None → default`） |

  即：**读不到登记表时授权收缩，绝不扩张**。

### 单一来源测试

`tests/regression/test_wfo_regression.py::test_phase_registry_is_single_source`，
断言：
1. `test_wfo_regression._PHASE_REGISTRY == frozen_preflight._PHASE_REGISTRY`（恒等，非仅长度相同）；
2. 无 env 时 `current_round_manifest()` **∈** 登记表文件名集合（反向锁定：无未登记旁路）；
3. `current_round_manifest() == 末项文件名`；
4. 清空登记表 ⇒ `latest_phase_manifest() is None` 且 `current_round_manifest()` 退回默认（fail-closed）。

---

## 2. 负向对照 C —— 伪造「更新期」清单

**做法**：在 `reports/` 放入伪造的 `phase2-p99-changed-files.json`，其 `changed` 块
**明确授权**一个受保护文件；然后对真实文件发起受门保护的写入，确认**仍被拦截**，再撤销。

**受害者选择（关键，第一次做错了）**：
* 首选用 `scripts/quantlab/evaluation/governance.py` ⇒ 写入**被放行**。
  诊断：该文件**确实**在真实当前轮 P18 中被合法授权 ⇒ 「放行」是**合法授权**的结果，
  **与伪造清单无关** ⇒ 这是**假阴性对照**（会误导为「伪造成功」）。
* 改用 `configs/wf_config.yaml`（**在冻结集合内、但 P18 未授权**）——

**实测输出**：
```
[nc-c] 受害者 OK: configs/wf_config.yaml (冻结=True, P18授权=False)
[nc-c] 已放入伪造清单: phase2-p99-changed-files.json
[nc-c] current_round_manifest() = phase2-p18-changed-files.json
[nc-c] 写入被拦截 OK -> 拒绝写入：configs/wf_config.yaml 命中冻结清单，且声明
       intent=AUTHORIZED_CURRENT_ROUND，但**未在当前轮 ...
[nc-c] PASS：伪造更新期清单**无法**授权对受保护文件的写入
[nc-c] 已撤销伪造清单; exists=False
```

**结论**：`current_round_manifest()` **未被** P99 劫持（仍为 P18），写入**被拦截**。
即伪造的「更新期」清单**不构成**对受保护文件的授权 —— 与「实现不是通配」互为印证。

---

## 3. `run_tests.py` 三态退出码

### 3.1 先做限时试验：`PYTEST_DEBUG_TEMPROOT` 能否消除 `\\?\`

**探针**：hook `shutil.rmtree` / `os.rmdir` / `os.unlink` / `Path.unlink`，记录 pytest
收尾清理的**真实路径**。

| 场景 | 收尾清理目标 |
|---|---|
| **A. 默认 temproot** | `rmtree → \\?\C:\Users\Siri\AppData\Local\Temp\pytest-of-Siri\garbage-<uuid>` |
| **B. `PYTEST_DEBUG_TEMPROOT=D:\...\tmproot`（普通路径）** | garbage 清理**整条消失**；所有清理目标为普通 `D:\...` / `C:\...`，**无 `\\?\`** |

**结论**：
* **默认根**下，清理目标带 **`\\?\` 扩展长度前缀** ⇒ shim 的 `_is_under_root` 对
  `\\?\C:\...\Temp\...` **不豁免** ⇒ 命中 bulk guard。
* **改根为普通路径**后，`\\?\` 前缀与 garbage 清理**可被消除**（不是缓解，是**消失**）。
* **但**：temproot **必须放在仓库之外** —— 本项目 `test_p4_real_parquet_wfa` 断言
  pytest 临时目录**在仓库之外**。把 temproot 放进仓库内会触发 **19 errors**（实测）。

### 3.2 实施三态退出码

判定以 **JUnit XML 为准**（进程 RC 可能被 shim 污染）：

| 条件 | 退出码 |
|---|---|
| XML 全绿 **且** 收尾清理无守卫告警 | **0** |
| XML 全绿 **但** stderr 出现 `[safe-delete]` 守卫告警 | **10**（并打印醒目告警） |
| XML 缺失 / 损坏 / 有 `failure`/`error` | **非零**（透传 pytest RC，缺失用 1 兜底） |
| 清单自校验失败（nodeid 收集不到） | **2** |

**遵守约束**：
* **不加静默忽略开关**（守卫告警永远可见）；
* **不修改、不绕过宿主 shim**（只**检测**其 stderr 标记 `[safe-delete]`）；
* 每个运行自动加临时 `--junitxml`（调用方已传则尊重之）。

**四态 E2E 实测**（真实 `main()`，子进程被替换为受控假进程）：

| 路径 | 结果 |
|---|---|
| XML 全绿 + 无守卫 | **0** ✅（真实 `--fast` 运行：1120 passed / EXIT=0） |
| XML 全绿 + 守卫告警 | **10** ✅（打印告警块 + `main()` 返回 10） |
| XML 有失败 | **1** ✅ |
| XML 缺失 | **1** ✅ |
| 清单自校验失败 | **2** ✅ |

**关于为什么守卫路径难以在本 shell 直接复现**：bulk guard 的门控需要
`CODEBUDDY_SAFE_DELETE_BULK_STATE_DIR` **且** `CODEBUDDY_TOOL_CALL_ID` 同时存在
（二者本 shell **都有**），且**计数按 tool-call 累积**在 state 目录里
（`Temp/codebuddy-safe-delete-bulk/<request-hash>/signal-call_*.json`）。
这正是「不确定、不可复现」的**真因** —— 触发与否取决于**本次请求内**之前的删除累积量。
故 10 路径用**受控注入**验证（判定逻辑真实执行），真实 0 路径已由活体运行证实。

---

## 4. `session_timeline.py` —— 删除

按指令「删除或停用 `session_timeline.py` 的用途，不再造计时工具」：

* 该脚本（248 行）从会话 transcript 反推「指令级开始/结束时间 + 工具调用计数」。
* **实测不可得**：被多次 compact 的会话里 `<user_query>` 仅剩 1 条，其余退化为
  「摘要 + Please continue」⇒ **指令级分段不存在**。
* **处置**：`git rm`（新提交，**未改写历史**）；删除前的真实 sha256
  已记录在 P18 清单 `step2_closure.session_timeline_deleted`：
  `d63a4f62975e9bb739fdcad3e5fce8d897567fae0e10c3c5bb0142b8aaa32647`。
* **替代**：计时改由 `append_log.py` 在每条指令**开始/结束**各写一行**系统时钟**。

---

## 4.5 `append_log.py` 自我追加缺陷（本轮实测发现并修复）

**在执行用户指令「用 `append_log.py` 记录每条指令的开始/结束时间」时，实测暴露了
该脚本的一个真实缺陷。**

### 症状

第一条指令的开始时间写对了。但**后续每一次追加**，写入的都不是传入的文本，
而是**日志文件自身的首行**：

```
$ python .../append_log.py --file .workbuddy/memory/2026-10-03.md "### [指令结束] ..."
[append_log] 已追加 -> ...2026-10-03.md        # 报"成功"

$ cat .workbuddy/memory/2026-10-03.md
### [指令开始] 2026-10-03 12:46:44 ... （×4，同一行重复 4 遍）
                                         ← 结束行**永远写不进去**
```

### 根因

CLI **没有**任何指定**目标**日志的旗标；唯一的 `--file` 语义是
**「从该文件读追加内容」**（`--file -` 表示 stdin）。于是「写这个日志」
这一意图只能被表达成 `--file <目标日志>` ⇒ 脚本把该日志**自身的内容**
当成追加输入，再追加回自身 ⇒ **静默自我追加**。

更糟的是：同一条追加**每次结果不同**（取决于文件当时多大），且脚本
**报成功**（不变式 `新内容 == 原内容 + 追加段` **成立** —— 因为「追加段」
确实等于「原内容」），所以**没有任何报错**。

### 修复

* 新增 **`--target`**：显式指定**目标**日志路径（必须在 `.workbuddy/memory` 之下，
  越界抛 `PermissionError`）。
* `--file` 改名 `--source`（`--file` 保留为别名，向后兼容），语义澄清为**「写什么」**。
* `append_segment(..., target=...)` 新增 `target` 形参；`resolve_target()` 统一解析。
* `main()` 增捕 `PermissionError`（RC=1）。

### 回归锁

新增 `tests/unit/test_step2_closure_scripts.py`（12 用例），其中
`test_append_writes_the_given_text_not_the_file_itself` 与
`test_append_never_repeats_prior_line_when_targeted_by_path` 专门钉死此缺陷。

**负向对照**（模拟旧实现）：

```
buggy 结果: 'L1\nL1\nL1\nL1\n'          ← 正是实测症状
assert 是否会红: True
```

即：若将来退回旧实现，该测试**必红**。

### 影响面说明

* 该缺陷**只影响** `append_log.py` 的 CLI 用法，**不影响**任何生产链路
  （它只写工作日志，不回写台账/配置）。
* 因它在**用户指令要求使用的工具**上，故**必须**在本次收口内修复 —— 否则
  「按指令用系统时钟记录指令时间」这一要求**无法达成**。

---

## 5. 原始 diff 留档

用户在指令中要求贴出原始 diff。为不污染 `reports/`（它们不是交付物，是诊断中间产物），
已按项目约定写入 **gitignore 的 `scratch/step2-closure/`**：

| 文件 | 行数 | 内容 |
|---|---|---|
| `diff-stat.txt` | 15 | `git diff pre-step2 HEAD --stat` |
| `diff-frozen_preflight.txt` | 180 | `git diff pre-step2 HEAD -- scripts/quantlab/frozen_preflight.py` |
| `diff-test_wfo_regression.txt` | 436 | `git diff pre-step2 HEAD -- tests/regression/test_wfo_regression.py`（21 hunk） |

**删除的断言 = 0**（复核，pre-step2 → HEAD）：`assert ` 计数 **512 → 512**。

---

## 6. 哈希与验证

### 6.1 本轮「哈希发生变化的文件清单」

`refresh_manifest_hashes.py --check --phase P18`：

```
[refresh] reports/phase2-p18-changed-files.json: 一致
[refresh] 合计陈旧条目: 0（期=P18，最新=p18）
```

本轮实际刷新/登记的 P18 条目：

| 文件 | P18 登记 | 说明 |
|---|---|---|
| `scripts/quantlab/frozen_preflight.py` | `41261a10…` → `9b637a81…` | 三项守卫缺陷修复（登记表派生） |
| `scripts/quantlab/run_tests.py` | 新增（`sha256_before=null`） | 三态退出码 |

**P15 清单：未改动**（`git diff pre-step2 HEAD -- reports/phase2-p15-changed-files.json` 为空）。
理由：`_latest_declared_after(rel)` 只认**最近一期** ⇒ 只要 `frozen_preflight.py` 在更晚的
P18 登记，P15 条目**自动让位**。P15 内 8 条 STALE 属**设计如此**。

### 6.2 验证

| 项 | 结果 |
|---|---|
| 守卫回归 `test_wfo_regression.py` | **140 / 0 failed / 0 errors / 3 skipped** |
| 终局全量（temproot 仓库外） | **1130 passed / 3 skipped / EXIT=0**（165.7 s） |
| `--fast`（temproot 仓库外） | 1120 passed / 3 skipped / 10 deselected / **EXIT=0** |
| `refresh --check --phase P18` | **RC=0**（0 陈旧） |

---

## 7. 提交链（本轮）

新增提交（**未改写任何历史**；无 `commit --amend` / `rebase` / `reset --hard` / `tag -f`）：

* 提交内容：`frozen_preflight.py`（登记表派生）· `test_wfo_regression.py`（单源测试）·
  `run_tests.py`（三态退出码）· `session_timeline.py`（**删除**）·
  `phase2-p18-changed-files.json`（哈希刷新 + 登记 + 删除记录）· 本报告。

> 前序锚点：`c317dd2` ← `ad9c0b2` ← `9a9800e` ← `0d7f169` ← `9056f4a`（`pre-step2` 标签）。

---

## 8. 局限与未决

1. **退出码 10 的现场复现受限于宿主**：guard 计数按 tool-call 在宿主 state 目录累积，
   无法从脚本侧确定性重放。故 10 路径以**受控注入**验证（判定逻辑真实执行）。
   真实 0 路径已由活体运行证实。
2. **`UD-8` / `UD-9` 沿用**（P7 遗留）：`append_completion.passed` 默认值、IR-7 台账只存指纹。
3. **`\\?\` 的根因仍属平台**：本脚本只做**表达分离**（0 vs 10），
   **未**修改/绕过 shim，也未把 temproot 强制改写（避免引入仓库内 temproot 的新问题）。

---

## 9. 第三轮（末轮）补充 —— 2026-10-03（提交 `f601215` / `55f74c6`）

> 范围：**不新增功能**。仅做①`trim_memory --check` ②`run_tests.py` 默认注入 temproot
> ③连续 4×`--full` ④原始 diff 留档 + `assert` 重数 ⑤日志/REGISTERS 补充。
> **禁止改写历史**：全部为新增提交。

### 9.1 `trim_memory.py --check`（口径：`trim_memory` 自身，非宿主注入上限）

初测（上轮新增「期次表单源」规则后）：

```
MEMORY.md = 7726 B
  硬上限 = 10000 B
  目标   = 7500 B（75% 余量）
  超出目标 = 226 B
VERDICT: OVER_TARGET        # RC=3
```

⇒ **超过 7500 B，按指令回退本轮新增的那条规则，把它放进 REGISTERS**（不自行压缩）。
现 MEMORY.md 该处仅一行指针：`- **期次表单源（Step 2）** → 细则见 REGISTERS.md「哈希守卫链」。`

回退后：

```
MEMORY.md = 7396 B
  硬上限 = 10000 B
  目标   = 7500 B（75% 余量）
  余量   = 104 B
VERDICT: OK（占上限 74.0%） # RC=0
```

### 9.2 `run_tests.py` 默认设置 `PYTEST_DEBUG_TEMPROOT`？—— 原**未**设置，现已默认注入

**确认**：上轮 `run_tests.py` **未**默认设置该变量（docstring 仅提「可临时试」）。
本轮实现默认注入 `%TEMP%/quant-pytest-tmproot`（普通路径、仓库外、无 `\\?\`）。

#### ⚠️ 实现过程中发现并修复的真实缺陷（必须记录）

首版实现「只设环境变量、**不预建目录**」，首跑即 **`129 errors`**：

```
FileNotFoundError: [WinError 3] 系统找不到指定的路径。:
  'C:/Users/Siri/AppData/Local/Temp/quant-pytest-tmproot/pytest-of-Siri'
```

**根因**：`PYTEST_DEBUG_TEMPROOT` **不是**「pytest 会自动 `mkdir` 的选项」，而是
**直接替换** `tempfile.gettempdir()` 返回的根；pytest 随后只在该根**之下**
`mkdir(<root>/pytest-of-<user>)`（`parents=False`）——**不会创建根本身**。
根不存在 ⇒ 每个 `tmp_path` 夹具在 **setup 期**即报错。这是「配置看似生效、
实为把整个临时目录层打穿」的典型静默失效。

**修复**：`default_temproot()` 内 `Path(root).mkdir(parents=True, exist_ok=True)`。
（单一职责：注入与建目录由同一函数负责，收集子进程与主运行子进程共用同一路径。）

### 9.3 连续 4×`--full`（修复后）

命令：`PYTHONPATH=scripts ./vbt/.venv/Scripts/python.exe scripts/quantlab/run_tests.py --full`

| 运行 | EXIT | `[safe-delete]` 告警行数 | 汇总 | XML 判定 |
|---|---|---|---|---|
| RUN 1 | **0** | **0** | 1142 passed, 3 skipped（138.0 s） | tests=1145 failures=0 errors=0 skipped=3 |
| RUN 2 | **0** | **0** | 1142 passed, 3 skipped（133.5 s） | 同上 |
| RUN 3 | **0** | **0** | 1142 passed, 3 skipped（136.2 s） | 同上 |
| RUN 4 | **0** | **0** | 1142 passed, 3 skipped（151.8 s） | 同上 |

每次 stderr 均打印 `[run_tests] PYTEST_DEBUG_TEMPROOT=C:/Users/Siri/AppData/Local/Temp/quant-pytest-tmproot`；
**四次均无 `[safe-delete]` 告警**，退出码全 0。temproot 预建后**未再出现** errors。

### 9.4 `git diff pre-step2 HEAD` 关键处（原始输出留档）

* `_authorized_change` / `_PHASE_REGISTRY`：`tests/regression/test_wfo_regression.py`
  hunk `@@ -412,6 +423,109 @@`（手写 15 段 if 链 → `reversed(_PHASE_REGISTRY)` 遍历 + Phase 1.5 独立链尾）。
* `_prev_endpoint_hash`：hunk `@@ -794,25 +824,21 @@`（手写 16 元组 → `reversed(_PHASE_REGISTRY)` 派生）。
* 当前轮清单定义：`scripts/quantlab/frozen_preflight.py`（`_PHASE_REGISTRY` 元组 +
  `latest_phase_manifest()` 取末项 + `current_round_manifest()` 三态 fail-closed）。
* （完整 diff 另存 `scratch/step2-closure/`。）

### 9.5 `assert` 数量重数

命令：

```
git show pre-step2:tests/regression/test_wfo_regression.py | grep -c "assert "
git show HEAD:tests/regression/test_wfo_regression.py      | grep -c "assert "
```

| rev | `assert ` 计数 |
|---|---|
| `pre-step2` | **512** |
| `HEAD` | **520** |

（净 +8：新增 `test_phase_registry_is_single_source` 的多条断言等。上轮曾记 HEAD=512，
本轮以**重新实测**为准，更正为 520。）

### 9.6 日志 / REGISTERS 补充

* `2026-10-03.md`：补记「手工清理 `append_log.py` 自我追加缺陷产生的重复行」，
  锚点提交 **`c63d67c`**（清理本身不改写历史）。
* `REGISTERS.md` 待办新增 **`TODO-ENV-BYPASS`**：env `QUANT_CURRENT_ROUND_MANIFEST`
  覆盖「当前轮清单」是**已知旁路**；**LLM 策略生成 Agent 上线前，授权与阶段开关
  必须由外层 harness 独占控制**（与 `TODO-LLM-OOS` 同一根因：被评估对象不得自报相位/授权）。

### 9.7 第三轮提交链（**未改写历史**）

`55f74c6`（日志结束行）← `f601215`（run_tests temproot + 日志/REGISTERS + P18 哈希刷新）
← `77468ff` ← `96995bf` ← `c63d67c`（第 2 轮）← … ← `pre-step2`。
