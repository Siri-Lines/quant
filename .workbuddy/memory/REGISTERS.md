# quant — 登记册（架构常量 / 环境口径 / D1–D15 速查 / 已登记缺口 / 待用户裁定）

> 从 `MEMORY.md` 抽出以控制注入体量。**改动决策前必读本文件对应节**。
>
> **分工**（协议 §21octies）：`MEMORY.md` = 规则/约定/指针（**按字节**守 **75%** 余量）；
> 本文件 = 登记册（架构常量 / 环境口径 / D1–D15 / 缺口 / 裁定 / 数值 / 细节）；
> `<date>.md` = 当天流水。维护工具：`scripts/quantlab/trim_memory.py`。

## 从 `MEMORY.md` 下沉的规则（2026-10-01；2026-10-02 续沉 B 节）

> 这些是**规则性内容**（不是流水），因 `MEMORY.md` 需守 75% 余量而下沉到本文件。
> **改动决策前仍需遵守**；`MEMORY.md` 保留一行指针指向本节。
>
> **下沉记录**：
> - 2026-10-01：架构铁律 / 环境与口径 / 契约与约定 / 哈希守卫链（规则）。
> - 2026-10-02：**「系统写入状态模式」全文**（原 `MEMORY.md` B 节，991 B）→
>   本文件「系统写入状态模式 —— **铁律**」节；`MEMORY.md` 保留 1 条核心规则 + 指针。
>   零丢失对照：下沉前 51 条规则原子全部在 `MEMORY.md`∪`REGISTERS.md` 中可找到
>   （唯一差异是节标题被重新标注）；`MEMORY.md` **7498 B → 7309 B**（未提高 7500 B 上限）。

### 架构铁律
- **RAW 唯一事实来源**：只 `download_data.py` 可写且**只增量**（链路见上「架构常量」）。
- **UTC 半开区间** `[start,end)`：显式 `>=start` / `<end>`，**禁 `loc[start:end]`**。
- **`walk_forward.py` 两个谓词禁合并**：`window_boundary_valid`（须全落 `IS_Train`：
  strict→exit5 / trim→exit6）vs `access` locked-OOS 相交（→exit7）；A 为假时
  `window_boundary_reason = None`。
- **`code_version` scope** = `("scripts/quantlab/**/*.py",)`：`scripts/` **顶层不在** scope
  ⇒ 改顶层脚本不必变 `code_version`。
- **`metrics.py` 永不 import vectorbt**；作用域 = `evaluation/` 包；失败契约
  `value=null + status + reason`；正式 JSON 走 `write_json_strict`（`allow_nan=False`）。

### 环境与口径
- **入口**：VBT = `vbt/.venv/Scripts/python.exe`（**测试也用它**）；Freqtrade =
  `freqtrade/.venv`（**须在 `freqtrade/` 下跑**）。
- **bash** 需 `export PATH="/c/Users/Siri/.workbuddy/binaries/PortableGit/versions/1.2.0/usr/bin:$PATH"`；
  删文件被拦 → `[System.IO.File]::Delete($p)`；临时目录 `~/AppData/Local/Temp`
  （bash `/tmp` ≠ Win py `/tmp`）。
- **`pf.total_return() = final/init - 1`**（**非** `eq[-1]/eq[0]-1`）⇒ **必须显式带
  `starting_capital`**。
- **Windows 写盘换行**：`Path.write_text()` 在 Windows 把 `\n` 翻译成 `\r\n`（**字节级
  副作用、逻辑断言看不见**）⇒ 账本/契约写盘用 `open(..., newline="\n")`。
- **版本号比较必须逐段转 int**（字符串比较 `"1.0.10" < "1.0.9"` 是错的）。
- 成本模型**缺 funding**；`starting_capital`(协议) vs `init_cash`(配置) **异名**。

### 契约与约定
- **`equity`/`returns` 二分**：注入 `equity` 时 `returns` **须由 equity 反推**（赋值在
  `_resolve_equity` **之后**）；**最强指纹 = 两个不同策略产出逐位相同的 Sharpe**。
- **策略模块禁互相 import** ⇒ `signals_to_equity` 逐字节复制。
- **`evidence_status`**：给**已发生**的 TRUE_OOS 记录加「如何解读」元数据
  （**不撤销 / 不重跑**）；取值域 `{TRUSTED, UNTRUSTED_REFERENCE}`，**未标注 ≡ TRUSTED**；
  **与 `status` 是不同命名空间**。
- **trial 台账的 `evidence_status` 尾列必须全空** —— TRUE_OOS 标注**只落 OOS 台账**。
- **`frozen_preflight` 三意图**：`MUST_BE_FROZEN` / `REGENERABLE` /
  `AUTHORIZED_CURRENT_ROUND`；**核心不变式：path 未冻结 ⇒ 恒可写**；当期清单经 env
  `QUANT_CURRENT_ROUND_MANIFEST`（两意图是**两个谓词**，禁合并）。

### 哈希守卫链（规则）

> 实现文件：`tests/regression/test_wfo_regression.py`。链条与各期清单路径见本文件
> 「架构常量」；以下为**规则**，改动守卫前必读。

- **形态与优先级**：各期 `phase2-pN-changed-files` 接链，**另起当期清单**、**不覆盖上期
  端点**；优先级 **`P16 > P15 > … > P4 > phase1_5 > phase1`**。
- **清单形态**：`changed`/`added` 都是 **dict（rel → 条目）**（**不是 list**），测试用
  `.get(rel)`；**JSON 里禁裸双引号**。
- **三点必须记住**：① **「首次纳入守卫」≠「留空」**（判据 = 所有端点来源**全部 miss**）；
  ② **最近一期优先**（新一轮改了某文件 ⇒ 更早期端点断言**必须让位**；**陈旧期条目的
  `sha256_after` 不得被误读为当前必匹配值**）；③ **自指哈希是不动点**（自描述清单**无法**
  登记自身 sha256）⇒ 仅守卫自身豁免，**改守卫须同步当期清单**。
- **同期内允许重复 PATCH**：「钉死某期终点」的断言须放宽为「起点 ≥ X、终点 ≥ Y、
  严格单调递增、文件头 == 清单声明 after」。
- **新文件进守卫前**：先在该期清单记 `covered_by_hash_guard: false`，**下一轮**正式纳入。
- **统一查询语义**：文件当前应匹配的权威哈希 = 该文件在**全部**清单里**最后一次**被声明
  为「变更后」的值（由统一查询函数族实现，**不再**手写 successor 链）。
- **归档**：已封存检查点**不再被逐文件回溯扫描**，端点从**只读归档文件**读取。
  **归档索引只扫 `changed`/`added`，绝不索引 P4-baseline 的 `production_code`**
  （那是「开工前快照」而非「被声明为变更后」）；**归档不改变/不删除任何历史事实**。
- **Step 2 起：期次登记表 = 单一来源**（`frozen_preflight._PHASE_REGISTRY`，只含
  **P4–P18**，从旧到新）。加一期**只在此加一行** ⇒ `latest_phase_manifest` /
  `_PHASE_ORDER_NEWEST_LAST` / `_authorized_change` / `_prev_endpoint_hash` /
  覆盖集扫描**全部自动派生**。**`test_wfo_regression.py::_PHASE_REGISTRY` 从生产模块
  导入**（`list(_fp_registry())`），**禁再抄一份** —— 抄一份就是「同一事实两处维护」
  （正是改造③要消灭的病）。测试 `test_phase_registry_is_single_source` 断言二者**恒等**。
  **Phase 1.5 是独立链尾**（**不并入** registry：其清单无 `added` 区块、条目结构不同，
  并入会让 `_SCAN_PHASES` 扫到字符串条目而崩 —— **实测证明必须分开**）。
- **「当前轮清单」由登记表末项派生，禁止目录通配**：`current_round_manifest()` 优先级
  = env `QUANT_CURRENT_ROUND_MANIFEST` → `latest_phase_manifest()`（= `_PHASE_REGISTRY`
  **末项**，**不扫目录**）→ 兜底常量（P15，**更旧更窄**）。**fail-closed**：登记表空 /
  委托返回 `None` / 任何异常 ⇒ **退回更旧更窄的默认期**（授权**收缩**而非扩张）。
  ⚠️ **绝不可用 `reports/` glob 取「最大期号」** —— 那会使 `reports/` 里**凭空出现**的
  `phase2-p99-changed-files.json` 立刻成为「当前轮」，从而**获得对受保护文件的写入授权**
  （**伪造攻击面**）。**Step 2 收口实测**：伪造 P99 授权 `configs/wf_config.yaml`
  （冻结、当期未授权）⇒ 写入**仍被拦截**（`current_round_manifest` 未 被劫持）。
  ⚠️ 做此类**负向对照**时，受害者**必须选「冻结但当期未授权」**的文件；若误选**当期已
  授权**的路径，会得到「放行」的**假结论**（那是合法授权，与伪造无关 —— 本轮首次即踩）。
  **任何 fake-repo 测试必须显式 `monkeypatch.setenv` 钉死清单名**，否则会依赖
  「清单不存在 ⇒ fail-closed」而**假通过**。
- **冻结前缀（`not_modified_evidence`/`regenerated_evidence`）只收「文件形态」条目**：
  带扩展名才收（`" " in s` 或无后缀 ⇒ 丢弃）。**目录名一旦被当冻结前缀 ⇒ 该子树
  唯一合法写入方会被 fail-closed**（P15 实测：`data/raw/binance/futures` 目录条目
  曾使 `download_data.py` 无法写 RAW）。
- **「当前轮清单」= 登记表末项（上一条已述）**，**禁止硬编码常量**、**禁止目录通配**。
  历史教训：硬编码会让新期授权登记**永不生效**（缺陷 B）；目录通配会引入**伪造攻击面**。
- **确定性守恒**：新登记条目**同时**写入「字面值」与「归一化值」（`\`→`/`、补
  `scripts/` 前缀）⇒ 历史写法仍命中、转义歧义被消除；**不得只用归一化替换字面集**。

## 架构常量（链路 & 段）
- 根 `D:\Project\quant`；链路 `download_data`→`audit_data`→`build_manifest`→`split_engine`→`walk_forward`→`verify_isolation`。**RAW 唯一来源**：只 `download_data.py` 可写且只增量。
- 时间 UTC 半开 `[start,end)`，显式 `>=start`/`<end>`，**禁 `loc[start:end]`**；`bars_per_day=utils.bars_per_day(tf)`。
- 段：IS_Train `[2024-01-01,2025-03-31)` / IS_Validate `[2025-04-01,2025-06-30)` / OOS(**TRUE_OOS**/locked) `[2025-07-01,2026-09-01)`；bar 数 10920/2160/10248。
- `walk_forward.py main()` 写 `experiments/` ⇒ E2E 须 `--outdir <仓库外> --no-trial-ledger`。

## 环境 & 口径
- **VBT 1.1.0**=`vbt/.venv/Scripts/python.exe`（测试也用它）；**Freqtrade 2026.8**=`freqtrade/.venv`（须在 `freqtrade/` 下跑）；默认 py3.14.6 **不用**；装包 `uv pip install`；github 封锁；**非 git** → `code_version=quantlab.versioning.code_version_hash()`；py 侧须 `PYTHONPATH=scripts`。
- bash 需 `export PATH="/c/Users/Siri/.workbuddy/binaries/PortableGit/versions/1.2.0/usr/bin:$PATH"`；删文件被拦 → `[System.IO.File]::Delete($p)`；bash `/tmp` ≠ Win py `/tmp`（用 `~/AppData/Local/Temp`）。**CCXT** `ccxt_async_config:{"aiohttp_trust_env":true}`；只删 `http(s)_proxy`+`all_proxy`，**绝不设 `NO_PROXY=*`**。
- `pf.max_drawdown()` 带符号（负）；年化 1h=8760/4h=2190/1D=365。**词元**：`15m`→VBT `15min`，`1d`→`1D`。
- **`np.nan*` 家族=静默忽略非有限值** → 已全换 `_finite_values()`。正式 JSON 走 `write_json_strict`（`allow_nan=False`）。

### 测试运行口径（Step 2 起，`scripts/quantlab/run_tests.py`）

- **`--basetemp` 不要用；但「为什么」经两轮修正后才定案**（2026-10-02 确定性复现）。

**① shim 触发路径**：`_safe_shutil_rmtree` **先判 `_should_bypass_safe_delete`**，
为真走原生 ⇒ 永不进 `_try_trash` ⇒ 永不调 `_check_bulk_delete_guard`。
- **普通 `%TEMP%` 子目录 ⇒ 豁免 ⇒ 删除成功**（实测 60 条 ⇒ allow）。
- **非 tmp 路径**（如 `D:\Project\quant\.xxx`）⇒ 不豁免 ⇒ 过 guard；
  60 条 ⇒ **`SystemExit(1)`** + `{"count":60,"threshold":50}`。

**② 真正的坑 —— `\\?\` 扩展长度前缀会让 tmp 路径失去豁免**（**决定性证据**）：

| 路径形态 | `_is_under_root(tmp, p)` | 豁免 |
|---|---|---|
| `C:\Users\Siri\AppData\Local\Temp\…\garbage-x` | **True** | ✅ |
| `\\?\C:\Users\Siri\AppData\Local\Temp\…\garbage-x` | **False** | ❌ **不豁免** |

`_os_tmp_dirs` 是**小写** `c:\users\siri\appdata\local\temp`；`\\?\` 前缀使
`os.path.relpath` 无法把两者对齐 ⇒ 判定 False ⇒ 走 `_try_trash` ⇒ 累积计数。
**实测事故**：`run_tests.py --full` 测试全跑完（100%、无 F/E），收尾清理时抛
`[SAFE_DELETE_BULK_CONFIRM_REQUIRED] {"count":393,"threshold":50,
"targets":["\\\\?\\C:\\…\\pytest-of-Siri\\garbage-…"]}` ⇒ **RC=1（假失败）**。
⇒ **判断「测试是否真的挂了」必须看 summary/XML，不能只看退出码。**

**③ guard 门控**：必须 **`CODEBUDDY_SAFE_DELETE_BULK_STATE_DIR`** **且**
`CODEBUDDY_TOOL_CALL_ID` **同时存在**才生效；否则 `_check_bulk_delete_guard` 直接 return。
无这两个变量的 shell 里复现会得到「不触发」的**假阴性**。

**④ 计数是累积而非单次**：`totalCount = request.count + deleteCount`，
`request.count` 持久化在 state 目录、**按 tool-call 累积** ⇒ 同一 tool call 内多次删除
会累加 ⇒ **这才是「不确定、不可复现」的真因**。隔离 stateDir 后精确边界：
20/49 ⇒ allow；**50 / 51 / 60 ⇒ CONFIRM_REQUIRED**。

**正解**：**不加 basetemp**。前置清空 `pytest-of-Siri/` 用 `os.unlink` + `os.rmdir` 递归
（不用 `shutil.rmtree`）。**但注意**：即使不加 basetemp，pytest **收尾**删除
`garbage-<uuid>` 时也可能带 `\\?\` 前缀 ⇒ **仍可能 RC=1** ⇒
**以 XML 为准判定成败**，并把「RC≠0 但 XML 全绿」如实标注为**清理期 guard 假失败**。

**⑤ 决定性结论：`\\?\` 可以消除（2026-10-03 探针实测）**。把
**`PYTEST_DEBUG_TEMPROOT`** 指向**仓库之外**的普通路径（如
`%TEMP%/quant-tmproot`）后，探针（hook `shutil.rmtree`/`os.rmdir`/`os.unlink`/`Path.unlink`）
显示：
- 默认根下：`rmtree → \\?\C:\…\Temp\pytest-of-Siri\garbage-<uuid>`（**带前缀**）；
- 改根后：**整条 garbage 清理消失**，所有清理目标为普通 `D:\…`/`C:\…`（**无前缀**）。
- ⚠️ temproot **必须在仓库之外**：`test_p4_real_parquet_wfa` 断言 pytest 临时目录
  在仓库之外；放进仓库内 ⇒ **19 errors**（实测）。

**⑥ 三态退出码（`run_tests.py`，2026-10-03 实施）**。判定以 **JUnit XML 为准**
（每个运行自动加临时 `--junitxml`）：
- XML 全绿 ∧ 收尾清理无守卫告警 ⇒ **0**；
- XML 全绿 ∧ stderr 含 `[safe-delete]` ⇒ **10**（打印醒目告警）；
- XML 缺失/损坏/有 failure/error ⇒ **非零**（透传 pytest RC，缺失用 1 兜底）；
- 清单自校验失败 ⇒ **2**。
**不加静默忽略开关**；**不修改、不绕过宿主 shim**（只检测其 stderr 标记）。
先**限时试**能否直接消除（见⑤）；能消除则 10 属兜底。

- **`collect_nodeids` 禁用 `-q`**：`-q --collect-only` 只出**逐文件计数**（`path: N`），
  清单自校验会全量误判；去 `-q` 才是 `file::test` 形态。
- **写盘脚本禁用 `guarded_write_text`**：其底层是裸 `write_text`（无 `newline`）⇒ Windows 下
  `\n`→`\r\n`。**保持 LF 的清单**须 `assert_writable(...)` + `open(..., newline="\n")`。
- **全量约 50 s 的「收集开销」不存在**（实测 Step 2：`--collect-only` 7.40 s = 全量 5.7%）。

### 实现类护栏（P5 起 —— **实施新组件/新脚本前必读**）

三条护栏会在**首次跑全量**时同时拦下新代码；**护栏失败 ≠ 缺陷**，须三分类处理
（真缺陷 / 需授权登记 / 需接线）。P5 实测三例一一对应。

**① §11 授权修订流程**（`tests/acceptance/test_acceptance_criteria.py::
test_no_phase2_features_were_implemented`）：Phase 2 组件名（`monte_carlo` /
`parameter_stability` / `regime` / `stress` / `concentration` / `risk_of_ruin`）
被 `PKG.glob(f"*{f}*.py")` 禁止 —— **实现前必须有显式授权文书**（先例：
2026-09-23《Phase 2 DSR Prerequisite Authorization》⇒ 移除 `dsr`；2026-10-04
任务书 `phase2-p5-monte-carlo-order.md` ⇒ 移除 `monte_carlo`）。
**修订 = 改禁止清单 + 在测试 docstring 写「修订登记」**（日期 + 授权来源 + 剩余仍禁止项），
**不是**偷改测试；**不得靠改名绕开**（如把模块叫 `bootstrap_diag.py`）。

> ⛔ **红线（2026-10-07 起，最高优先）**：**修改护栏本身须在「指令文件」里有
> 人类的明确授权 —— Agent 不得自行判定为「授权修订」**。唯一有效凭据 = 人类在
> **指令文件 / 指令消息中的显式文字**，且须**点名**「改哪条护栏 + 怎么改 + 为什么」。
> 「任务书里出现了新组件名」「先例同构」「测试报红」**都不构成**授权（推断 ≠ 授权）；
> 拿不到明文 ⇒ **停机请求授权**。**任务书预写的裁定 = 虚假批准**（自证式 RATIFIED 无效）。
> 全文与判例见技能 `governance-guard-driven-implementation`（**已入仓**：
> `.workbuddy/skills/governance-guard-driven-implementation/SKILL.md`）。

**② §21ter 写盘接线**（`test_phase2_p14_write_script_coverage_is_complete`）：
有写盘能力的 `scripts/*.py` 要么在**各期清单 `wired_scripts` 并集**、
要么**只经已接线原语**（AST 白名单：`write_json` / `write_json_strict` /
`write_evaluation_json` / `guarded_write_text` / `guarded_write_json`）。
⇒ **新脚本的最省路径 = 只用这几个原语写盘**（如 `utils.write_json` +
`_fp.guarded_write_text`），则**无需**任何清单登记。判定用 **AST**（不经原语的
`open(...,"w")` / `write_text` / `to_parquet` 即触发）。
⚠️ 与「清单须 LF」的边界：`guarded_write_text`/`write_json` 产物是 **CRLF**
（底层裸 `write_text`）—— **既有报告 JSON 全部如此**，故**报告/产物用原语**合规；
**只有「必须保持 LF 的清单」**才须 `assert_writable(...)` + `open(..., newline="\n")`。

**③ Q5 NaN 字面量禁令**（`test_A_no_nan_literal_in_production_scripts`）：
`scripts/` 下**不得出现 NaN 构造**（`np.nan` / `float("nan")` / `math.nan`）。
**向量化替代**：需「段内继承段首值」时**不要**用 NaN 哨兵 + `ffill` →
用**整数方案**：`head_pos = maximum.accumulate(where(mask, pos, -1))` 得到最近
真值列号，再 `np.take_along_axis(values, head_pos, axis=1)` gather（P5 实测：
等价结果、更快、无 NaN）。除零产生的非有限值属**自然产生**（非构造），
但汇总层必须**如实计数**（`n_nan`）而非静默丢弃。

**④ 新文件与守卫登记**：守卫 `test_untouched_files_match_frozen_baseline` 是
**显式参数化列表** —— 新文件不在列表即**不受守卫、无需登记**（§17：`added` +
`covered_by_hash_guard:false` 下一轮才正式纳入）。**但当期改动了已登记文件
（如 §11 修订改 `test_acceptance_criteria.py`）⇒ 必须当期权登**。
⚠️ **`refresh_manifest_hashes.py` 的刷新动作只刷已列条目、不能新增条目**（刻意的
安全设计）。**新增条目 = 同一脚本的显式命令 `--add PATH --reason TEXT`**
（2026-10-07 起）：**理由必填**；`sha256_before` = **上期端点**（**程序化解析**，
语义同守卫 `_prev_endpoint_hash`：取「严格早于本期」的最近一期声明值，**禁手抄**）；
`sha256_after` = 磁盘实时；默认 dry-run、`--apply` 才写盘（过
`assert_writable(AUTHORIZED_CURRENT_ROUND)` + **强制 LF**）；**打印新增条目**。
无任何上期端点 ⇒ **拒绝**（属 §17「首次纳入」，应走 `added` +
`covered_by_hash_guard:false`，**不适用 `--add`**）。**此后禁止一次性脚本或手工
编辑清单新增条目**。已列条目的哈希刷新**一律走 refresh 脚本**（`--check` 须报「一致」）。
**动态产物（每次运行都会变的 JSON）不登记**（登记即刻陈旧）。
⚠️ **写盘必须沿用原文件行尾**（**2026-10-07 修复**）：本项目 `.gitattributes`
明令「**一律不做换行转换**」，磁盘行尾**混用**（实测：P6/P11/P14/P15 清单为 CRLF，
其余 LF）。refresh **首版强制 LF** ⇒ 实测把一份 CRLF 清单**整体改写 285 行**
（285 字节，仅行尾）—— 属「把统一 EOL 夹带进哈希刷新」的**违规重塑**（统一 EOL
应是**独立迁移轮**）。修正：`_write_manifest` 用 `_detect_eol` **检测并沿用**原行尾
（`newline=""` + 手工落 EOL），**既不强制 LF、也不引入 CRLF** ⇒ 刷新后 diff
**只剩被刷的 sha 值**（P18 实测：6 行 / 3 changed）。
⚠️ **边界**：**行尾沿用**只适用于「**本无 LF 强制**的清单」(JSON 期次清单)。
**MEMORY.md / REGISTERS.md 与 TSV 台账仍须 LF**（`test_memory_files_discipline`
与 P15-D3 守卫明令；这些文件的 CRLF 会破坏表头/守卫）。



### 会话计时 / 工具调用计数（**`append_log.py`**；`session_timeline.py` 已删）

- **`session_timeline.py` 已删除**（2026-10-03，P18 收口）。原因：它从 transcript 反推
  「指令级时间」**不可得** —— 被多次 compact 的会话里 `<user_query>` 只剩 1 条，
  其余退化为「摘要 + Please continue」。**不再造计时工具。**
- **正解**：用 **`append_log.py`** 在每条指令**开始/结束**各写一行**系统时钟**。
  正确用法（**目标 ≠ 来源**）：
  `append_log.py --target .workbuddy/memory/<date>.md "<文本>"`
- ⚠️ **`append_log.py` 的自我追加陷阱（实测缺陷，已修）**：首版 CLI **没有**指定目标的旗标，
  唯一 `--file` 语义是**「读内容」**。用 `--file <目标日志>` 表达「写这个日志」⇒
  脚本把该日志**自身内容**当输入反复写回 ⇒ 同一行重复 N 遍（实测 4 遍），且**报成功**
  （不变式成立：追加段确实 == 原内容）。修复：新增 `--target`（目标）+ `--source`
  （`--file` 保留为别名）；越界 target 抛 `PermissionError`。
  回归锁 `tests/unit/test_step2_closure_scripts.py`（负向对照：旧实现必红）。
- **`content` 形态三次不一致**（若仍需读 transcript）：可能是 `list[{type,text}]`、
  **JSON 字符串** `'[{"type": "input_text", "text": "..."}]'`、或裸串 ⇒
  `json.loads` 失败后退回 `ast.literal_eval`。

## 系统写入状态模式 —— **铁律**（自 `MEMORY.md` 下沉，2026-10-02）

> **「可声明的状态不是状态」**：凡「是否完成/冻结/计入」这类**前置**判定，必须由
> **系统写入的 append-only 记录**确定，**不得**读调用方自报的布尔字段。
> （`MEMORY.md` 保留一句核心规则 + 指针；**规则全文**在本节。）

- **三条件**：① 只有系统能产生（`written_by == SYSTEM` **硬编码**、**无对应形参**）；
  ② **不可逆**（撤销 = **追加事实**，不删历史，**不重开**窗口）；
  ③ 校验**记录来源**（`written_by`）**而非字段值**。
- **三实例**（同一病的三例）：`IS_Validate` / `PARAMETER_FROZEN` / P10 `Trial`。
- **`IS_VALIDATE_PASSED` = 纯流程完整性**，**无任何性能/指标阈值**（加门槛需新裁定）。
- **判定语义陷阱**：`INSUFFICIENT_DATA`/`NOT_APPLICABLE`（如 `NO_TRADES`、零波动）
  **不是流程失败** —— 那是**数据/策略属性**。算作失败 = **偷偷把质量门槛塞进判定**（禁止）。
- **§21quinquies 之 `evidence_status` 修订（同一模式的第 4 例）**：
  `OOSLedger.amend_evidence_status`（`governance.py`）。三条件落地为：
  ① **无 `amended_at` 形参**、时间戳硬编码取 `utils.utc_now_iso()`（调用方不得自报时间）；
  ② **不可逆** —— 只**追加** `revisions[]`（撤销 = 再追加一条改回去），
     **不**改 `annotated_at`、**不**删既有修订；
  ③ 判据是**是否存在 `revisions` 记录**，而非某布尔字段值。
  fail-closed：空 field / 空 rationale / `from` 与台账现值不符 / `to==from` /
  字段不存在 / 无标注 / 目标不存在 ⇒ 一律拒。
  **教训**：修订**不得让原时间戳掩盖**（`annotated_at` 必须保留）；
  手填时间戳要么如实披露、要么由接口取时钟 —— 本次实测发现 P18 记录曾**手填**
  `07:22:00`（台账 mtime 实为 `07:21:33`、秒位恰为 `00`，与 `utc_now_iso` 特征不符），
  已由接口追加修订**如实披露**（既有手填值保留不改）。

### `IS_VALIDATE_PASSED` 定义与判定细节
- **`IS_VALIDATE_PASSED` = 纯流程完整性**（`is_validate._judge_is_validate_passed`）：① P1 未中途报错（`evaluation_status ∉ {FAILED, INVALIDATED}` ∧ `failure_reason` 空）；② P2 未跳过应覆盖段（观测首 bar ≤ 声明起点 ∧ 末 bar < 声明终点）；③ P3 未跳数据（`n_observations` == 声明段应有 bar 数）。**无任何性能/指标阈值**（sanity check **非** selection filter）。定义/局限常量 `IS_VALIDATE_PASSED_DEFINITION`/`_LIMITATIONS`。
- **`IR-7` `PARAMETER_FROZEN`**：`evaluation/param_freeze.py`（`PFZ-0.1.0`）；`freeze_parameters` 唯一入口，记录绑 `parameters_hash=sha256(canonical_json(params))`；`PARAMETERS_ALREADY_FROZEN`；`assert_parameters_match` 是「冻结后改参数」的可判定落点。`FreezeDeclaration.parameters_frozen` 字段保留但**不再是判据**。
- **`IR-10` `IS_Validate`**：`evaluation/is_validate.py`（`ISV-0.2.0`）；`require_is_validate_completed` 三步 fail-closed；`IS_VALIDATE_ALREADY_CLOSED`。段**不加磁盘锁**（§14.3 允许 RESEARCH 相可读）。
- **P3 入口两个注入点** `is_validate_ledger`/`param_freeze_ledger`，产出回显两组记录。


## ⛔ 资产损失登记（**最高优先级，非普通缺口**）

> **P13-D1 —— `data/manifests/manifest.json` 的 Phase-1 原始字节永久丢失。**
>
> - **时间/轮次**：2026-09-25，Phase 2 P13（横截面基础设施轮）。
> - **原因**：`scripts/build_manifest.py --universe` 首次运行**原地覆盖**了该文件。
> - **性质**：**真实的历史资产损失，不是常规变更**。全仓无字节级一致副本可回填
>   （`reports/acceptance_round2/PART3_manifest.json` 是同内容但重新序列化的副本）。
> - **不可恢复**：禁止任何「找回原始字节」的尝试。
> - **处置**：① `build_manifest.py` 改为写独立路径 `manifest_universe.json`，不再覆盖；
>   ② 该文件的冻结校验**自此由字节级正式降级为语义级** —— `data_version` 必须等于
>   归档值 `c20c4abc4836f705f6cc0a1fb9e9c4ca0cbaf687a4098218cbcf26bd289ee16b`。
> - **协议位置**：`knowledge/phase2-canonical-protocol.md` **§21bis**（独立成节）。
> - **由此确立的通用义务**：**§21ter 写入前防护** —— 任何写入类脚本在写盘**之前**
>   必须检查目标路径是否命中已登记冻结/受保护路径；命中即 `FrozenPathWriteError`。
>   「先写完再让哈希守卫在测试阶段事后发现」被**明确定义为不足够**。
> - **实现**：`scripts/quantlab/frozen_preflight.py`（`FROZEN-PREFLIGHT-0.1.0`）；
>   接线：`utils.write_json`/`write_json_strict`（默认开）+ `schema.write_evaluation_json`
>   + 20 个裸写入脚本；经审查的例外（写入目标结构上不可能是本仓冻结路径）：
>   `diskbench.py`（tempfile）、`fetch_freqtrade.py`（vendor 目录）—— **显式登记**。
> - **两个 intent 是**两个谓词**（§21ter.3，P14-D1 修正）**：
>   `AUTHORIZED_CURRENT_ROUND` 只认**当前轮**清单的 `changed`/`added`（授权**一次性**）；
>   `REGENERABLE` 跨**全部**轮扫 `regenerated_evidence`（**长期属性**）。
>   二者**不得合并** —— 合并会导致「P13 登记为可再生的产物在 P14 后**永远无法再生**」。

## D1–D15 速查
- **`evaluation_tier`** 仅 `EXPLORATORY/MAJOR_CANDIDATE/FINAL_CANDIDATE`；未声明=`null`+`NOT_PERFORMED`；`CORE/ROBUSTNESS/STATISTICAL/FULL` 是**内部**概念**不得冒充**；tier **immutable**。**§15 双谓词禁合并**：`window_boundary_valid`（须全落 `IS_Train`）与 `locked_oos_intersection` **并列暴露**。
- **D1** β=P1 Perf/P2 Risk/P3 TRUE OOS/P4 WFO/P5 MC/P6 MT/P7 ParamStab/P8 Regime/P9 Stress/P10 Concentration；α=`phase2-entry-gate.md`(`HISTORICAL_SUPERSEDED`)；γ=优先级/严重度，独立命名空间（写 `γ-P0`）。
- **D2/D3** 四层（Execution/Trial/Selection Opportunity/DSR Trial）；Trial **7 字段**。**D4** P4 留出=`WFA_HOLDOUT`+`IN_SAMPLE_HOLDOUT`，**⊂ IS_TRAIN ⇒ ≠ TRUE_OOS**。**D5** `IS_Train→Research→IS_Validate→Freeze→TRUE_OOS`；三证明；**one-shot**；§14.1 十项前置在 `oos.py:_build_checklist`。
- **D8** Search Space 四属性 + `DECLARATION_MISMATCH` + 三件套（**整空间**指纹）≠`param_hash()`（**单组合**）。**D11/D12** 三版本轴拆 `strategy/data/evaluation_config_version`。**D14** Append-only TSV（**不建 JSON**）；~~缺 8 列~~ 已补 38 列(P10)。**D15** 轻量 Lineage（禁 graph DB/ORM）；`strategy_id ≠ trial_id ≠ experiment_id`；**参数搜索不递增 `strategy_version`**；命名禁含 Sharpe/收益率/Best/Optimal；`modification_reason` 受控 10 项；**四层链禁合并**。

## ⚠️ 已登记缺口（禁擅改）
**IR-1** 三份 `configs/*.yaml` 共用 `config_version`。**IR-2** `walk_forward.py` **不在** `code_version` scope。**IR-3** `trials.py:236-238` 读不存在列 `expected_configured`。**IR-4** `test_no_bypass_paths.py` 被引用却**不存在**。**IR-5** `access._range_of()` 对 plain dict fail-open。~~IR-6~~ 已修(P10)。**IR-8** 版本指纹未含 search space。**IR-9** `search_space.yaml`(16 组 dead) vs `parameter_grid`(36 组)。**IR-11** Ledger 缺 `experiment_id`。~~IR-7/IR-10/IR-12/`ungoverned_scope`~~ 已修(09-24)。**MR-1** `quant-protocol.md` 双拷贝收敛；**MR-2** 历史报告 α 编号加 migration note（禁机械替换）；**MR-3** `phase2-entry-gate.md` 标 `HISTORICAL_SUPERSEDED`。
**P9-D1**（重要）：`EvaluationInput.trades` **从未被填充** ⇒ 读 `trades` 的指标（`trade_count`/`win_rate`）恒 `null`（**误导**）；权益注入须 `equity=None` 时**逐位保持原行为**、非 None 时与观测段**索引逐位一致**否则抛（错位会**静默**产错指标）。**P9-D2/D3** P2 元数据 5 项仅 2 完整。**P9-D5** `run_ma_crossover_first_pass.py` 不在 `code_version`。**P10-D1** `TrialLedger` 无 schema **迁移器**。**P10-D2** `run_dsr_wiring.py` 的 `data_version` 硬编码。
**P14-D1**（**本轮发现并已修正**）：`frozen_preflight` 初版把 `AUTHORIZED_CURRENT_ROUND` 与 `REGENERABLE` **合并为一个谓词**（都只认当前轮）⇒ 已在 P13 登记为 `regenerated_evidence` 的产物（如 `data/processed/*/segment_manifest.json`）在后续轮**永远无法再被重新生成**。修正：拆成两个函数 —— `_authorized_by_current_round`（只看当前轮 `changed`/`added`）与 `_registered_as_regenerable`（跨轮扫 `regenerated_evidence`）。协议 §21ter.3.1 已登记。
**P14-D2**（**本轮发现，未改**）：`_prev_endpoint_hash(rel, skip=X)` 原实现只 `continue` 掉 `skip` 本身，导致**比 skip 更晚**的期仍被扫到（如「P13 的起点」会错取 P14 端点 ⇒ **谎报版本链条断裂**）。修正：把 `order` **截断到 skip 之后**（`order[idx+1:]`）。本项属守卫测试内部实现，非产品代码。
**P15-D1**（**P15 发现并已修正**）：`TrialLedger.append` **只在文件为空时写表头** ⇒ 台账 schema 由 38 列升 47 列后，旧账本（38 列头）收到 47 列新行 → 「38 列头 + 47 列行」损坏，下次 `load()` 抛 `pandas.errors.ParserError: Expected 38 fields, saw 47`。**潜伏已久，直到 P15 首次真实追加 270 格才暴露**（此前每轮只加 1 行、且都在同一轮内重建）。修正：`_migrate_header_if_needed()` —— 读磁盘表头，若是新 schema 的有序前缀则**补空串迁移**（保留全部既有字段值，缺失列读回为 `""`），否则 **fail-closed 抛 `ValueError`**（非 additive 变更拒绝）。协议 §20.6。
**P15-D2**（**P15 发现并已修正**）：IS_Train 迭代 harness 的 `_record_version()` 只传 `params_json`、**漏传 `param_hash`** ⇒ 270 行 `param_hash` 全空、`unique_parameter_count` 塌缩为 2，违反 §2.2（参数组合必须可区分）。修正：`param_hash=param_hash(p)` 与 `params_json` **同源**。
**P15-D3**（**P15 evidence_status 交付复核发现并已修正**）：两处**同源缺陷**——(a) **账本写盘的 Windows 换行翻译**：`Path.write_text()` 以 text 模式打开会把 `\n`→`\r\n`，使「只加 1 列/键」的标注在**字节层面**改写每一行行尾（实测 trial 台账 CRLF `3→273`）、表头末列名带尾随 `\r`。**漏检根因**：不变式用 `splitlines()`+`"\n".join` 读写，**内存里从来看不到 `\r`**，翻译在字节层绕开所有逻辑断言（「测试全绿但事实错误」）。(b) **误标注 trial 台账**：曾把 `UNTRUSTED_REFERENCE` 写到某 **IS_Train 网格行**，而 P15 的 trial 台账 **272 行全是 `IS_Train`/`T-01`**、**不含任何 TRUE_OOS 行**，标注对象 `EXP-20260926-02-cs-final` 属 **OOS 台账** ⇒ 该写入语义错误。修正：(a) `trials.py` 2 处 + `governance.py` 2 处改显式 `newline="\n"`，两台账内容保持地归一化为 LF；(b) trial 台账尾列**全还原为空串**，标注只留 OOS 台账。协议 **§21quinquies.6 新增** + §21quinquies.4 补明（PATCH `1.0.10→1.0.11`）。守卫：`test_ledger_writes_do_not_translate_newlines_to_crlf`、`test_p15_trial_ledger_gains_column_but_stays_unannotated`。
**P18-D1**（**P18 发现，已修正 + 补登记**）：**协议 1.0.14 孤儿版本** —— `knowledge/phase2-canonical-protocol.md` 在**上一步由同一执行者**升版到 `1.0.14`，但**改动没有挂在任何 phase 清单下**（P17 清单未登记、P18 清单当时不存在）⇒ 哈希守卫链出现"被改动的冻结文件不在任何轮次的 `changed`/`added` 中"的断点，6 个守卫测试同时报警。**根因 = 流程缺口**：协议升版必须与当期清单**同一事务**登记，本次执行者先改协议、后建清单，且中途未挂账 ⇒ **属执行缺陷，不得归因于环境或"非本轮造成"**。修正：在 P18 清单中**补登记**该文件（`before`=P17 终点哈希 `f7487234…`、`after`=当前哈希 `97208631…`、`reason` 写明"补登记"、**不倒填日期**），并**完整接线**守卫测试的扫描链 5 处（`_phase2_p18_changed_files` / `_authorized_change` / `_prev_endpoint_hash` order / `_PHASE_ORDER_NEWEST_LAST` / `test_untouched_files_match_frozen_baseline` 特化分支）—— **仅补登记清单不足以关闭测试**。
**P18-D2**（**P18 发现，已修正 + 接线**）：**3 个 PIT 脚本未接入写前防护** —— `scripts/run_cross_sectional_iteration_pit.py`、`scripts/run_cross_sectional_final_pit.py`、`scripts/resolve_universe_pit.py` 沿用旧的 `_fp.assert_writable(...) + Path.write_text(...)` 裸写模式，**绕过了 `guarded_write_text` 的统一写前门**（§21ter），并被 `test_phase2_p14_write_script_coverage_is_complete` 抓出。修正：三处写盘**一律改走** `_fp.guarded_write_text(path, text, intent=...)`（iter/final 用 `AUTHORIZED_CURRENT_ROUND`、resolver 用 `MUST_BE_FROZEN`），并在 P18 清单登记。
**LA-1**（**P15 look-ahead 专项审计发现，未修 —— 需用户裁定处置**）：**universe 构建存在真实时点不一致（look-ahead）**。`configs/universe.yaml` 的 `snapshot_utc=2026-09-25` **晚于评估窗口终点 2026-09-01**，却用 `status=="TRADING"` + `quoteVolume24h` 排序选币 ⇒ 用"未来才知道的存活/流动性"回填历史篮子。实测以 2024-01 当时可见成交额重建 top-40，与冻结名单**仅重叠 25/40** ⇒ **15 个（37.5%）成分被未来信息替换**。被漏的 15 个（ORDI/TRB/PEOPLE/UMA/ENS/GMT/BLUR/POWR/STX/API3/MASK/1000SATS/JTO/DYDX/CFX）**100% 负收益、中位数 −85.8%**；反向 15 个"事后才强"的含 DASH(2024-01 排名 194)/QNT(190)/ONE(182)。**方向 = 实测净高估**（2026-10-01 严格法复测：漏掉的 13 个窗口收益中位数 −94.5% vs 保留的 13 个 −19.2% ⇒ **测量结论**，非推断）；被漏标的当前仍 `TRADING`（非退市）⇒ 属**「流动性排名回填 + 事后赢家」双偏差**（非经典退市幸存者偏差）。**代码层无未来函数**（信号/执行对齐两项决定性测试全过，误差恰为 0）。**DSR 不能抵消**（不同轴）。`+93.4%/Sharpe 2.13` 应打显著折扣，精确幅度需时点正确 universe + 重跑 OOS（**按授权不重跑 ⇒ 保持未量化**）。报告：`reports/phase2-p15-lookahead-audit.md`。
**⚠️ 方向用语纪律**（2026-10-01 第四轮用户明示）：**P15 原偏差**（本条）= **实测净高估**（测量结论，保留）；**新构造 universe 的残余幸存者偏差**（候选池只含当前 exchangeInfo 合约）= **大小与方向均未知**，**不得**描述为「高估」「可忽略」「不构成问题」（入选 40 中已有 3/40 = 7.5% 处于 SETTLING）。两者**不得混用**。
**LA-2**（同审计，方法论盲区）：**哈希守卫无法捕获时点合法性** —— 守卫只能证明"文件未被改动"，不能证明"文件内容在时点上是合法的"。`configs/universe.yaml` 哈希被完整登记，却仍是 look-ahead 来源。**基础设施缺口**：数据层不提供"历史每个时点的 24h 成交额 + 当时 status"，只存单一快照 ⇒ 无法构造时点正确 universe。P13 审计 §6 已预警候选规则依赖 API 元数据，但**未指出 `status`/`quoteVolume24h` 是快照量**。
**P11-D1**（~~严重~~ **已修复 2026-09-25**）：`oos.py:355`/`is_validate.py:468` 的 `returns = close.pct_change().fillna(0.0)` **恒定是买入持有**，与注入 `equity` **断链** ⇒ 一半指标（`sharpe`/`sortino`/`volatility`/矩）描述**买入持有**而非策略，报告却并列呈现为同一策略绩效（**自报缺陷**）。实测同一 equity 只换 returns：`sharpe +0.7872 → −2.9271`（**符号翻转**），`total_return`/`mdd` 不变。**修复方式**：新增 `contracts.derive_returns_from_equity(equity, close)`（`None` ⇒ 逐位兼容）；两端点改为 `equity = _resolve_equity(...)` **之后**调 `derive_returns_from_equity`；`oos.py` `P3-OOS-0.1.0→.1`、`is_validate.py` `ISV-0.3.0→.1`。**重算产出**：MA OOS `sharpe −0.4264→−1.8577`/`sortino −0.5974→−2.6418`；MR OOS `sharpe −0.4264→−10.7175`/`sortino −0.5974→−12.9013`（equity 类指标逐位不变）。**DSR 未受影响**（独立路径 `strategies.bar_returns` ⇒ `per_bar_sharpe×sqrt(8760)` 交叉校验 `all_match=True`）。**性质裁定**：后处理修正 ≠ 新查看 OOS ≠ 新选择机会 ⇒ **不注册 trial / 不增 `dsr_n` / 不重跑 IS_Validate 或 FREEZE**；旧值并列保留（`reports/phase2-p11d1-*`）。见 `reports/phase2-p11d1-fix-delivery-notes.md`。 **P11-D2** Ledger 参数槽 `fast_window`/`slow_window` 不适配非双窗口策略（MR 把 `window`→`fast_window`、`threshold×10`→`slow_window=15`，字面误解；真值在 `param_hash` JSON）。**P11-D3** `TrialRecord` 缺通用 `params_json` 槽（同源，§20 additive 候选）。**P11-D4** 流程脚本二次运行把**合法关闭**的步骤报 `executed:false`（易误读）。~~**P11-D5** `run_dsr_wiring.py` 遗留未用 import `ParamFreezeLedger`~~ **已清理（P11）**。**P11-D6/D7/D8/D9**（**修复过程中新发现，已在 P12 修/登记**）：D6 旧抽取器把关键字实参 `returns=returns,` 误当赋值（已修）；D7 无赋值**顺序**断言（已修）；D8 `not_modified_evidence` 是无哈希扁平列表；D9 `utils.load_config()` vs `load_split_config()`（后者返空 dict，误用 ⇒ `FileNotFoundError`）。

## 待用户裁定（UD）
1. **UD-2** 协议双拷贝物理删除时点/方式。**UD-3** `IR-1`…`IR-9`、`IR-11` 实施顺序（建议 DSR 最后）。**UD-4** 下次授权范围。`results.tsv` 保留 **18 列**；既存 1 行 `EXP-20260922-06-smoke` 归属待裁定。
2. **口径并存**：`profit_factor` 无 `trade_basis`（恒 closed）；`trade_count`/`win_rate` 用 positions；`cagr` 分母是观测索引跨度；成本模型**缺 funding**；`starting_capital`(协议) vs `init_cash`(配置) 异名。P4 `wfe.denominator_min_abs_sharpe=0.1`；MA 网格 `fast:[5,8,10,12,15,20]`/`slow:[20,26,30,40,50,60]`。
3. **UD-10**(P8)「沉默默认值」是类别缺陷→统一「必填（仍可显式传 `False`/`""`）」。**UD-11** `verify_freeze_record` 的 `False` 二义 → `bool|None`。**UD-12**(P9) 让策略适配层产出 `trades`（解 P9-D1）？P2 元数据完备度何时补齐？
4. **UD-13**(P10) N≤1 是否给 DSR 加显式「未折扣」标志？**UD-14**(P10) `TrialLedger` 破坏性 schema 变更的 migration 机制是否现在设计？
5. ~~**UD-15**(P11 新) `P11-D1` 修复时点/方式——是否重跑 P9/P10 证据？是否重开 TRUE_OOS？~~ **已裁定（用户授权 2026-09-25，P12 实施）**：**修根因 + 重算已有证据**，但**不重跑选择流程、不重开 TRUE_OOS**（性质=后处理修正）。**UD-16** Ledger 是否加通用 `params_json` 槽（解 P11-D2/D3）—— 本轮**不处理**，往后放。
6. **UD-17**（P15 look-ahead 审计新，**最高优先级待裁定**）：`LA-1` universe 时点不一致如何处置？候选：① 承认 `+93.4%/2.13` 为**高估**并在所有引用处标注折扣（**最便宜，不改数据**）；② 构造时点正确 universe（需新增历史成交额/status 数据管线）后**重做 IS_Train 迭代**（**不重开已消费的 TRUE_OOS**）；③ 冻结 P15 结论为 `UNTRUSTED_REFERENCE`。**第一步已执行（2026-09-26，用户授权）**：已在台账上把 `EXP-20260926-02-cs-final` 标注为 `evidence_status: UNTRUSTED_REFERENCE`（协议 **§21quinquies**，PATCH 1.0.9→1.0.10）—— 这是候选 ③ 的**元数据部分**，不重跑、不改数据、不影响 `dsr_n`。
   **第二步 Step 2 已完成（2026-10-02，用户第五轮放行）**：**选择候选 ② 的变体** ——
   重建**时点正确 universe**（PIT：向前 30d 回看 `[T0-30d, T0)`，T0=`2024-01-01T00:00Z`，
   40 标的；`configs/universe-pit.yaml`），在其上**重跑** IS_Train 270 格网格 →
   IS_Validate → Freeze → **TRUE_OOS**（新 `experiment_id=EXP-20261001-02-cs-final-pit`）。
   - **P15 原结论保持 `UNTRUSTED_REFERENCE` 不变**；新记录标 **`TRUSTED` + 限制说明**
     （依据 `reports/phase2-ud17-step2-pit-evidence-note.md`；5 项限制：候选池残余幸存者
     偏差**不存在下界**、3/40 SETTLING、**偏差方向未知**、统计功效低、【不含 funding】）。
   - **选参变化**：PIT 下选出 `momentum/w720/q8/r720/equal_weight`（IS_Train Sharpe +0.01674），
     ≠ P15 基线 `w72/q8/r336`（网格第 11 名 +0.01232）。用户裁定：**接受新选参、不锁 P15 参数**。
   - **dsr_n：272 → 542**（+270 格 PIT 网格；P15 与 P18 两组网格**都计入**，dry-run 也是已发生的尝试）。
   - **TRUE_OOS 结果**：sharpe **+0.5349**、ret **+12.46%**、MDD **−16.89%**、cagr +10.56%；
     DSR(N=542)=**0.0917**、PSR(N=1)=0.9596。
   - **⚠️ 统计功效很低**：OOS 仅约 **1.2 年**，年化 Sharpe 标准误 ≈ **1** ⇒ **无法区分于 0**
     （IS_Train 年内、TRUE_OOS 年内调仓次数分别为 15/14）；本轮**适合验证流程，不适合判断 alpha**（用户明示）。
   - 残留：候选池残余幸存者偏差**未量化、不存在下界**（已彻底下架者不在池内）。
   - **⛔ OOS 窗口用尽（2026-10-02 收尾裁定）**：`[2025-07-01, 2026-09-01)`
     对 **`cross_sectional` 族已用尽**，**不得再用于此族的新评估**（二次查看 =
     违反 one-shot / §14.2，会暗污染 `dsr_n`）。他族（MA/MR 等）不受限。
   - **收尾核对**（`reports/phase2-ud17-step2-psr-dsr-input-audit.md`）：PSR/DSR
     输入逐项溯源 + 从 RAW 独立重算（复现至 3.7e-15，**未改公式**）；
     4 处测试改动**全为基线更新、0 放宽**；剔除 BAKE/FTM/STORJ 敏感性
     ⇒ ret +12.46%→**+18.29%⚠️事后子集·不得引用为业绩**、Sharpe 0.535→**0.687**（**同号更优 ⇒ 不脆弱**）。
7. **UD-18**（P15 evidence_status 轮新）：`evidence_status` 取值域是否需要扩展（如 `SUPERSEDED`/`DEPRECATED_REFERENCE`）？当前只 `{TRUSTED, UNTRUSTED_REFERENCE}`。**本轮不处理。**

## 待办（TODO，非裁定）
- **TODO-LLM-OOS**（2026-10-02 记入）：**LLM 策略生成 Agent 上线前，OOS 阅读阶段开关
  必须由外层 harness 设置，不得在其可执行代码中切换**。理由：把「何时可读 locked-OOS」
  交给被评估对象自己 = 违反系统写入状态模式 + §15.1/one-shot。落点：外层 harness 独占
  `ResearchPhase` 切换；Agent 代码只接收已打开的相位（或拒绝访问），不得 import 切换入口。
- **TODO-ENV-BYPASS**（2026-10-03 记入，Step 2 收口）：**env `QUANT_CURRENT_ROUND_MANIFEST`
  覆盖「当前轮清单」是已知旁路**。它绕过 `_PHASE_REGISTRY` 末项派生 —— 任何能设该环境变量的
  进程都能把「当前轮」指向任意清单，从而对本来未授权的受保护文件取得写权限（虽仍受
  「path 未冻结 ⇒ 恒可写 / 冻结且当期授权」两谓词约束，但**授权面随 env 可扩**）。
  当前接受该旁路（测试需要注入、且与 `AUTHORIZED_CURRENT_ROUND` 的 `set_current_round_manifest`
  同源于「调用方自报」）。**约束：LLM 策略生成 Agent 上线前，授权（current round）与阶段开关
  （`ResearchPhase`）必须由外层 harness 独占控制** —— 即 env 只能由 harness 设置，Agent 可执行
  代码既不得设置该 env，也不得绕过 harness 自行切换相位。与 **TODO-LLM-OOS** 同一根因
  （被评估对象不得自报「现在处于哪一相位/哪一轮授权」）。


---

## 轮次进度与测试基线（自 `MEMORY.md` 迁入 2026-10-01）

> 这些是**数值/状态记录**，不是规则；规则见 `MEMORY.md`。

### 轮次进度
- **P1** = `P1_READY`；**P4** = `P4_READY`；**P6–P15** 已实施。
- **P15** = 横截面迭代（协议 §21quater）+ `evidence_status`（§21quinquies）。
- **P16** = 哈希守卫机制重构 + 历史检查点归档（P4–P10 封存）+ 协议约定
  （§21sexies / §21septies）；**不改裁定、不重跑实验**。
- **P17** = `MEMORY.md` 职责重定位 + 按字节裁剪脚本 + 协议 §21octies（记忆文件分工）。
- **P18** = 横截面 PIT 轮 + Step 2 收口（期次表单源 / run_tests 三态 + temproot /
  哈希守卫链登记表派生；见 §「哈希守卫链」与 `2026-10-03.md`）。
- **P5**（= *Phase 2 组件 5：Monte Carlo*，2026-10-05）= **已实现**（任务书
  `reports/phase2-p5-monte-carlo-order.md` = 授权文书）。**属性**：不是 trial
  （不写台账、`dsr_n` 不变）、**不碰 OOS**（只用 IS_Train + 合成数据、相位恒
  `RESEARCH`）、**只做诊断不设通过门槛**。落点：`evaluation/monte_carlo.py`
  + `run_monte_carlo_p5.py` + `tests/unit/test_monte_carlo_p5.py` + 诊断报告。
  首跑全量触发 3 护栏 → 见「**Phase 2 组件实现 = §11 授权修订流程**」。
- **P5 收口补充**（2026-10-07，**不新增功能**，5 项）：① 贴 §11 修订 git diff
  （**只移出 `monte_carlo` 一项**）；② `append_log.py --stamp LABEL`（时间**只由
  脚本读系统时钟**产生，CLI 无任何时间参数、文本自带时间戳被拒）；③
  `refresh_manifest_hashes.py --add PATH --reason TEXT`（**新增条目的唯一通道**，
  理由必填、`sha256_before` 程序化取上期端点）；④ 技能
  `governance-guard-driven-implementation` **入仓**（`.workbuddy/skills/`）并补
  **护栏修改红线**；⑤ P5 报告补「IS_Train P(≤0) 不含选择偏差、不得引用为业绩；
  对外取三块长最不利」。**另**：修 `refresh_manifest_hashes._write_manifest`
  行尾缺陷（首版**强制 LF** ⇒ 把 CRLF 清单**整体改写 285 行**；改**沿用原行尾**，
  P18 刷新后 diff 只剩 3 个 sha 值）。

### 测试基线（passed / failed / skipped）
- **当前（P5 收口补充后）= 1174 cases / 1171p / 0f / 3s**（`run_tests.py --full`
  EXIT=0 / 0 guard / XML `tests=1174 failures=0 errors=0`；146.45s，2026-10-07）。
- **P5（初版）= 1154 cases / 1151p / 0f / 3s**。
- **P17 = 1102 cases / 1099p / 0f / 3s**（与 P16 同量）。
- 历史序列：P16=1099p、P15=1099、P14=1056、P13=1004、P12=959、P11=942、
  P10=895、P9=871、P8=868、P7=855、P6=833、P4=634、P1=555。

### P5 Monte Carlo 诊断数值（照实记录，不设门槛）
- 对象：`EXP-20261001-01-cs-is-iter-pit::is-train::momentum-w720-q8-r720-equal_weight`
  的 **IS_Train** 逐 bar 收益（10920 bar；fees=0.001/slip=0.0005；AF=8760）。
  原始：年化 Sharpe **1.5664**、总收益 **+71.17%**、MDD **-18.11%**。
- stationary bootstrap，块长 = 调仓间隔 720 × {0.5, 1, 2} = {360, 720, 1440}，
  10000 次 × 5 种子（`2026100401..05`）。**Sharpe q05/q50/q95**：
  360 → 0.167/1.560/2.923（P(≤0)=3.24%）；**720 → 0.325/1.560/2.773（2.11%）**；
  1440 → 0.539/1.556/2.578（0.80%）。MC 误差（跨种子）：q50 极差 ≤0.035、
  P(≤0) 极差 ≤0.0031。正式运行 **63.2 s**。
- 验收四条全 PASS（iid 覆盖率 0.933–1.00；AR(1)+GARCH 块长单调
  sharpe 宽度 2.89→59.3→69.7→73.3；同种子逐位相同；台账字节与 `dsr_n=542` 不变）。
  **照实记录**：`max_drawdown` 为极值统计量，实测对块长**非单调**
  （0.085→0.101→0.106→0.094），未纳入单调断言。


### P15 运行数值（照实记录）
- 网格 **270 格**；`run_cross_sectional_iteration.py` 是**唯一** `record_trial` 点、
  逐格登记、**无跳过分支**；trial 台账 **272 行**全 T-01；`dsr_n` **2→272**。
- **毛信号为正、净被成本拖累**（`cost_rate = 0.0963`）。
- **TRUE_OOS**：ret **+93.4%**、Sharpe **2.133** —— **但受 `LA-1` look-ahead
  须打折扣（见本文件 `LA-1` / `UD-17`）**。

### 策略实验数值（照实记录，未因亏损调门槛）
- 同标的 `BTC` 1h、同成本、**刻意不同类**：
  `ma_crossover` = **12/26**（OOS `sharpe = -0.4264`）；
  `mean_reversion` = `window20` / `threshold1.5`（OOS `tot_ret = -0.9613`）。
- P11-D1 重算后：MA OOS `sharpe −0.4264 → −1.8577`；MR OOS `sharpe −0.4264 → −10.7175`
  （equity 类指标逐位不变，详见 `P11-D1` 条目）。

### P16 等价性数值
- 守卫 **129 cases（126p / 3s）**逐条一致；**79 个**被声明文件新旧解析 **0 处不一致**；
  全量 **1102 cases** 集合完全相同。
- 归档：`reports/phase2-checkpoint-p4-p10.json`（8 份 manifest 原文 + **72 条**校验，
  verdict=PASS）；构建脚本 `scripts/build_phase2_checkpoint_p4_p10.py`。

### 协议版本现状
- `1.0.11` → **`1.0.12`**（P16，新增 §21sexies / §21septies）；
  当前见协议文件头 `protocol_version`。

---

## P19 — 登记通道补洞 + 资金费率设计（2026-10-18，只读设计轮）

### C1 `--add` 的 `added` 路线（已实现）
- 路线由「有无上期端点」**自动**决定，**零新增 CLI 选项**：
  有 ⇒ `changed{sha256_before,sha256_after,change:MODIFIED,reason}`；
  无 ⇒ `added{sha256,covered_by_hash_guard:false,change:ADDED,reason}`。
- `add_entry()` 返回 `(block, rec)`；`changed` 路线 before 解析逻辑**一行未动**。
- 测试 `tests/unit/test_step2_closure_scripts.py` **36 passed / 0 fail**。

### C2 登记结果（`--add` 2 条 + `--apply` 刷新 1 条）
- `SKILL.md`（治理技能）`sha256=1d0caa10…` → `added`，`covered_by_hash_guard:false`。
- `refresh_manifest_hashes.py` `sha256=3fb86bde…` → `added`，`covered_by_hash_guard:false`。
- `tests/unit/test_step2_closure_scripts.py` `32ce8089… → bf31348b…`：**`--add` 被幂等保护拒绝**
  （已在 P18 `added` 中、且 `prev_endpoint` 排除目标期 ⇒ 无上期端点）⇒ 走 **`--apply` 刷新**。
  ⇒ **刷新通道无 `reason` 字段**，该条「为什么改」只能靠报告/日志代偿（缺口，见下）。
- 写盘影响：`13 insertions / 1 deletion`，`297 CRLF / 0 裸 LF`（行尾沿用）。
- 收尾 `--check` = **一致，陈旧 0 条**；`--all --check` 历史期合计 77 条陈旧（属预期）。

### C3 `monte_carlo` 移出 §11 禁止清单 — 授权追认（2026-10-18）
- 仓库内**无**用户明文授权：任务书 `phase2-p5-monte-carlo-order.md` 通篇无
  「移除 monte_carlo / 改禁止清单 / §11」；`2026-10-04.md` 指令开始行无相关内容；
  `2026-10-05.md` 的「§11授权修订」是 **Agent 自写日志**，不构成授权证据；
  历史会话检索 0 条。
- ⇒ 用户于 P19 会话内**追认**：「当时确实授权过」。
- **理由（用户原话，P20 A2 原样写入，未改写）**：
  > 【此处由我填写:为什么移除 monte_carlo,依据什么】
- ⚠️ **该行是用户指令里未填写的占位符原文** —— 用户模板要求「由我填写」但未填。
  按「原样写入、不得改写」的字面要求照抄于此，**Agent 不代拟理由**。
  ⇒ 本追认目前**只有「有授权」这一事实，没有「为什么」**；待用户补填后追加一行
  （只追加，不改本条）。
- **具体理由未提供；Agent 不代拟**（否则又成「自证式 RATIFIED」）。
- **理由（用户原话，P21 A2 原样写入，未改写、未补充）**：
  > 【我忘记了】
- ⇒ 该行是用户对上述「为什么移除 `monte_carlo`、依据什么」的**正式回答**；
  上方占位符行（本小节第 3 条）按要求**保持原样、未改动**。
  Agent 未代拟、未展开、未评价。

### C2 第 3 条补记（经 `--apply` 刷新、未带 reason）
- **刷新对象**：`tests/unit/test_step2_closure_scripts.py`（P18 `added` 块中的已列条目）。
- **哈希前后**：`sha256 32ce8089cc20ac1c14681e6cc4b63976dd0b551fe1afb85216404244ee091cad`
  → `bf31348b982c27048e9be199a6ba7678d38eed3637f4f8393f278fe1473a67e1`。
- **为什么没走 `--add`**：该文件只在**目标期 P18** 的 `added` 中，`prev_endpoint` 排除目标期
  ⇒ 无上期端点 ⇒ 本应走 `added` 路线；但它已在 `added` 中 ⇒ **幂等保护拒绝**。
- **当时无 reason 通道**：`--apply`（刷新）**不接受 `reason`**（`--reason` 只允许配 `--add`，
  否则 RC=1）⇒ 这次刷新在清单里**只留下新哈希，不留下「为什么改」**。
  理由由 `reports/phase2-p19-funding-design.md` §3.3 + 当天日志代偿。
  ⇒ **已登记文件的哈希可以被无理由改动而不留痕**（P19 §8-9 的审计缺口，未修）。

### D2 资金费率量级（**IS_Train only，探针数据未入 RAW，不可复现**）
- 回归验证：`total_return = 0.7116643`（P18 记录 0.7117）✅；`cost = 0.0345000`。
- 多头付 `+0.0707344` / 空头收 `+0.0741569` / **净 `−0.0034224`（净收入）**；
  含 funding `total_return = 0.7175790`，**Δ = +0.83%**。
- 毛资金流 `0.1448913` = **fees+slippage 的 4.20 倍**；净/毛 = **−2.36%**。
- 季度：`+0.0043 / +0.0002 / −0.0033 / +0.0015 / +0.0007`（4/5 正），**t=0.56（n=5）**。
- **净额是两条 ~0.072 腿的残差**（多空名义各 1274.50，完全对称）⇒ 压力测试下从
  `−5.64%` 摆到 `+9.46%`（多头侧费率回归均值 ⇒ 净成本 `+0.0367` = 总收益 +5.15%）。
  ⇒ **「净额≈0 ⇒ 资金费率可忽略」是错误推论。**
- 40 符号：**34 个 8h（00/08/16）+ 6 个 4h（六点全有：1000BONK/BIGTIME/MEME/ORDI/TIA/TRB）**，
  覆盖率各 100%、无缺口；`fundingTime` 有 **437 条带 +1ms 偏移**，须 `floor("h")` 归一。

### 本轮发现的守卫缺口（**未修**）
1. P18 清单里 `configs/universe-pit.yaml` **同时在 `changed` 与 `added`**，`changed`
   条目 `before==after`、`change:"无"`（P14-D2 指纹），`--check` **静默**。
2. `configs/wf_config.yaml`（唯一成本配置来源）、`scripts/quantlab/walk_forward.py`、
   `scripts/split_engine.py`、`data/config.yaml` **均不在任何清单** ⇒ 零守卫报警。
3. **`--apply` 刷新通道无 `reason`**：已登记文件的哈希可被无理由改动、不留痕。
4. `--check` 不检测「磁盘存在但完全未登记」的文件 ⇒ 新文件可永久游离。
5. 根目录 `_*.xml` 实际 **26 个**（用户口径 24），全部 gitignore，本轮未动未删。

## P21 — 检测框架标定（2026-10-19，**只标定轮**）

> 不是业绩评价、不是 trial、不碰 OOS（只读 IS_Train；D2 另读 IS_Validate）、
> 不改任何门槛。全文见 `reports/phase2-p21-calibration.md`。

### 口径（固定，禁跨轮混用）
- 40 标的 / `10920` bar（`2024-01-01 00:00 → 2025-03-30 23:00`）/ 270 格
  （3 族 × 5 窗 × 3 分位 × 3 再平衡 × 2 加权）/ `fees 0.001` / `slip 0.0005` /
  年化因子 `8760`（`√8760 = 93.60`）。
- **funding 全程 `ON`（CLI 覆盖）**，配置仍是 `costs.funding.enabled=false`（未改）。
  P18 已发表的 `0.01674/bar`（`1.566`）是 **OFF** 口径 ⇒ **两者不可混引**。

### 数值
- **B（零 alpha，200 种子 × 270 格取最优）**：最优格年化夏普
  `mean 1.984 / p50 1.947 / p95 2.683 / max 3.573`；per-bar `mean 0.02120`。
  **P18 的 `+0.01674/bar`（年化 1.566）落在第 16.0 百分位**（168/200 的纯噪声种子更高）。
  最优格的再平衡分布严重偏向低换手：`r720 94 / r336 81 / r168 25`（家族/窗口/分位≈均匀）。
- **B 假阳性率**：`DSR(N=270)>0.95` = `0/200`、`DSR(N=542)>0.95` = `0/200`
  （Wilson 上界 1.88%）；`>0.50` 分别 `9.0%` / `4.0%`。
- **C（已知 alpha，4 档 × 100 种子）**：`a = 0.02222 / 0.03027 / 0.04541 / 0.06201`
  对应无成本年化 `+0.2554 / +0.5362 / +0.9778 / +1.4977`；
  检出率（`DSR(270)>0.95`）= **`0.000 / 0.010 / 0.020 / 0.020`**；
  严格恢复 `0.03 / 0.07 / 0.15 / 0.15`；含信号面板恢复 `0.91 / 0.96 / 1.00 / 1.00`；
  高估倍数（含成本）`8.848 / 4.722 / 2.725 / 2.094×`。
- **D（PBO，CSCV `S=16`，12870 组合，块 682 bar，丢 8 bar）**：**`PBO = 0.7473`**，
  logit 均值 `−0.9090` / 中位 `−0.7521`。
- **D2（P18 选中格）**：IS_Train `+0.016836`（年化 `1.576`，funding ON）；
  IS_Validate `−0.017040`（年化 `−1.595`，funding OFF，2160 bar）⇒ **符号翻转**，
  比值 `−1.0183`；IS_Train（funding OFF）`+0.016740` = P18 发表值逐位一致。
- **阈值反解**：`e_max_z(270)=2.86221`、`se=0.009585`/bar ⇒ `DSR>0.95` 需
  **`0.043393`/bar = 年化 `4.061`**（`N=542` 需 `4.257`）。
- **`ENB`（270 格收益矩阵相关系数特征值，`(Σλ)²/Σλ²`）= `6.872`**；
  前 5 个特征值占 `62.7%`，第一主成分 `93.04/270 = 34.5%`。
  ⇒ 「270 次试验」实际只有 ~7 次独立信息；**本轮不据此改 `N`**（口径问题未决）。
- **噪声地板实测**：单格年化夏普 sd `0.88`，理论 `√(8760/10920) = 0.896`。

### 本轮契约违规（**已改代码，未改守卫**）
1. `run_p21_calibration.py` 曾自行 `open(...,"w")` ⇒ §21ter「直接写盘却未接线」；
   改走 `utils.write_json`。
2. `calibration.py` 5 处 `np.nan` / `float("nan")` ⇒ Q5 静态契约；
   改 `+inf` / `-inf` / `None` 标记。**改后重证**：`max|Δsr| 1.930e-17`、
   `max|Δret| 8.216e-15`、`PBO 0.7473` 均与改动前逐位一致。

### 其他
- 根目录 `_*.xml` 本轮**新增 2 个**（`_p21_full.xml`、`_p21_full2.xml`，gitignore），
  既有 26 个未动未删。
- 首次进全量：`tests=1192 / failures 2`；修复后 `tests=1192 / failures 0 / skipped 3`。

---

## P22 功效可行性（合成标定，**不产生任何通过/不通过**）

报告：`reports/phase2-p22-power-feasibility.md`（约 1 200 行）。
引擎：`scripts/quantlab/power.py`；驱动：`scripts/run_p22_power.py`；A 节：`scripts/run_p22_universe_survey.py`。
明细：`.p22_state/`（90 个 `<cell>.json` + `parts/` 检查点 + `_summary.json` + `_tables.json`，9.6 MB）。

### 口径（**可复用的四条**）

1. **功效 = `P(拒绝 H0 | 总体真实夏普 = 目标)`** ⇒ **每个种子必须重抽一条收益率路径**，
   不能固定一条路径只换信号噪声（后者是「条件功率」，短样本上严重高估）。
2. **真实夏普是总体量、与 `T` 无关**（收益 iid ⇒ 逐 bar 夏普是常数）⇒ `a` 只按
   `(M, corr, f)` 标定**一次**，所有 `T` 共用。**禁用「最优格夏普」充当真实夏普。**
3. **退化格（`M < 2q`，权重恒零）必须在 argmax 中按 `-inf` 排除**：若按夏普 `0` 参与，
   它会在「整片网格净夏普为负」（f=24 必发生）时赢得选择，DSR 随后在零方差上崩。
4. **`emp95` 阈值是逐单元格算的**（最优噪声夏普 ∝ `1/√T`），
   零分布种子与功效种子必须**独立**。

### 结果（50 噪声 + 50 功效种子/格；`M∈{10,40,100}` × `{crypto,dispersed}` × `T∈{1,2,3,5,8}` × `f∈{720,168,24}`）

- **目标真实夏普 0.5**：72 个（M×结构×f×网格×口径）组合中**只有 3 个**在 8 年内达 80%
  （全为 `reduced`+`emp95`，**其中 2 个在 f=24 负夏普格**）⇒ 实质不可确认。
- **目标真实夏普 1.0**：31/72 在 8 年内达到。**最快 2 年**（5 个组合，4 个 `reduced`+`emp95`）；
  全网格+`emp95` **3–5 年**；`DSR>0.95` 仅 **3 个**组合达（全 `reduced`+`f=720h`，均 8 年）；
  **`full`+`DSR>0.95` = 0/18**。
- **高估倍数**（`E[最优格年化夏普]/真实夏普`）：T=1 正值中位 **2.94×**、最高 **6.06×**；
  T=8 中位 **1.46×**、最高 **2.66×**。**f=24 时为负**（整片网格净夏普为负）。
- **选参恢复率**机会水平：`full` 严格 10/270=0.037、受限 15/270=0.056；
  `reduced` 10/30=0.333、15/30=0.500 ⇒ 读表必须先减基线。
- **ENB（本报告合成世界）**：M=10 **22.5–25.0**、M=40 **43.3**、M=100 **47.5–54.2**。

### **关键外部效度缺口（引用 P22 数字前必读）**

**P21 在真实 IS_Train 上对同一 270 格实测 `ENB = 6.872`**，而 P22 合成世界测得
**22.5–54.2**（差 3–8 倍）。原因：合成的 15 个「家族×窗口」面板是**互相独立**的噪声面板，
真实世界里它们都在同一批标的的同一段收益上排序 ⇒ 高度相关。
**后果**：合成世界的选择惩罚**比现实更重** ⇒ 在「多重检验惩罚」这条轴上 P22 **偏保守**；
而 iid 假设在「有效样本」那条轴上**偏乐观**。**两方向均未量化** ⇒
P22 的「年数」只能当**量级**读，**既不是下界也不是上界**。

### A 节（只读，未下载 klines / funding 历史）

`exchangeInfo` 927 条（25 字段，**无任何 trading-hours/session 字段**）；
类别：加密 703 / 股票 212 / ETF·指数 3（**全是加密指数**）/ 商品 8 / 其他(FX) 1。
历史（月，中位/最长）：加密 23.00/85.34、股票 3.58/8.67、ETF·指数 64.07/73.70、
商品 8.03/10.25。**全交易所无 8 年历史**（最老 `BTCUSDT` 7.11 年）。
资金费率间隔 `{1h:1, 4h:469, 8h:457}`（`EQUITY` 183 个全 8h；`HK/KR/CN_EQUITY`、`COMMODITY` 为 4h）；
221/221 TradFi 全部在 `fundingInfo` 显式列出。

---

## P23 预注册协议（Phase 3）—— **v0.2 草案，未生效，等用户逐项批准**

**交付物**：`reports/phase3-p23-preregistration.md`（613 行，七节齐全 + 附录 A 参数总表 37 行 + 附录 B 待批清单）。
**性质**：本轮**只写文档**——未写代码、未下载数据、未读结果文件（台账除外）、未动守卫/冻结值/台账。
**未登记进 P18 清单**（§0.4 的决定）：草案会多次变更，现在登记必然立刻陈旧；批准升 v1.0 后再登记。
**待批状态**：［待用户批准］32（A1–A13、A15–A22、A24、A26、A29–A37）｜［待补］2（A25 MDD 绝对金额、
A27 数据封存解锁日期）｜［由用户定］1（A28 实盘起步比例）｜［待用户确认］1（A14 股票/商品研究数据来源）｜
［已定］1（A23 MDD 30%，用户原话）。**Agent 未自行定稿任何一项。**

### 本协议的两个硬设计选择（将来引用时必须连带引用）

1. **成功标准 = 保真度，不是 alpha**：判据分 E（执行）/ R（风险）/ M（机制）三组，全部相对
   **协议自身的假设**度量（滑点 vs 15bp、波动 vs 10%、费率 vs 入选窗口均值），**不含任何
   「收益 > x」**。理由直接来自 P22：真实夏普 0.5 在 8 年内只有 3/72 组合能达 80% 检出率，
   用「检出 alpha」当判据等于写一个几乎必然失败的协议。
2. **结算间隔归一（v0.2 修订，易被后人踩坑）**：P22 A 节实测 `fundingInterval` =
   `{1h:1, 4h:469, 8h:457}`，**不是统一 8h**。因此 H2 的入选窗口与退出阈值一律先钉
   **自然日**（窗口 30 天、连续 3 天）再折期数（8h⇒90/9、4h⇒180/18、1h⇒720/72）。
   若写死「90 期」，4h 合约的实际回看只有 **15 天**，与 8h 合约不是同一个统计量，
   且「正费率占比 ≥60%」的严格程度也随之改变 —— 这是典型的「沉默的默认值」缺陷。

### 外部约束（未解决前协议不可执行）

大陆用户使用币安合约/现货的可行性与资金进出路径、股票/商品长历史数据来源、
币安 TradFi 永续对用户所在地区是否开放 —— 三条均在 §7.3 列为**待核实**，非 Agent 任务。
