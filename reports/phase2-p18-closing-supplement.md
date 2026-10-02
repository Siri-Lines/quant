# P18 收尾补充（不新增实验）—— evidence_status 修订 / OOS PSR(0) / 守卫 diff / MEMORY 下沉候选 / 待办

- **报告 ID**：`P18-CLOSING-SUPPLEMENT-1.0.0`
- **生成日**：2026-10-02
- **性质**：**收尾补充，不新增实验**。不改研究配置、不改台账既有事实（仅 additive 元数据）。
- **相关文件**：`experiments/oos_evaluation_ledger.json`、`reports/phase2-p18-changed-files.json`、
  `reports/phase2-ud17-step2-psr-dsr-input-audit.md`、`.workbuddy/memory/{MEMORY,REGISTERS,2026-10-02}.md`

---

## 一、`evidence_status` 说明修订（措辞 + 不掩盖原时间戳）

### 1.1 措辞替换

对象：`EXP-20261001-02-cs-final-pit` 的 `evidence_status.reason` 第 ② 项。

```diff
- ②调仓频率720h ⇒ IS_Train 仅15次调仓、TRUE_OOS 仅14次 ⇒ 统计功效很低：
-   过了是弱证据、没过也是弱证据。
+ ②统计功效：OOS 仅约 1.2 年，年化 Sharpe 标准误约 1，无法区分于 0
+   （IS_Train 年内、TRUE_OOS 年内调仓次数分别为 15/14）。
```

**数值核对**（来自 `true_oos_evaluation.json`）：

| 量 | 值 | 说明 |
| --- | --- | --- |
| OOS 年化 Sharpe | `0.5348874009502355` | `sharpe.value`（AF=8760） |
| OOS 年化 Sharpe **SE** | **`0.9246 ≈ 1`** | Mertens：`SE_ann = √AF·√((1−γ3·SR_bar+(γ4−1)/4·SR_bar²)/(T−1))` |
| OOS 时长 | **`1.1697 年 ≈ 1.2`** | `cagr.duration_years` |

⇒ **用户给定措辞与实测一致**（SE≈0.925→「约 1」，时长 1.17→「约 1.2」）。

### 1.2 修订可追溯（**原时间戳不被掩盖**）

`evidence_status` 现同时含两个时间键 + 一条修订记录：

```jsonc
{
  "status": "TRUSTED",
  "annotated_at": "2026-10-02T04:25:23+00:00",   // 原标注时点，保留不动
  "amended_at":   "2026-10-02T07:22:00+00:00",   // 补写时点（新增）
  "revisions": [                                  // 新增：修订台账（不删原文）
    { "amended_at": "…07:22:00Z", "field": "reason",
      "from": "②调仓频率720h … 弱证据。", "to": "②统计功效：OOS 仅约 1.2 年 …",
      "rationale": "原表述把调仓次数当作有效下注数，口径不严谨；改为按年化 Sharpe SE 陈述。" }
  ],
  "reason": "…②统计功效：OOS 仅约 1.2 年，年化 Sharpe 标准误约 1，无法区分于 0…"
}
```

- **原 `annotated_at` 未被覆盖** ⇒ 未来读回时「何时首次标注」与「何时补写」**可区分**。
- 修订是 **additive**：未删任何原文（`from` 保留了被替换的句子）。
- 台账仍 LF-only（CRLF=0），sha256 = `8c8a5090e589fca6a4ff36779b6a64d59815df848f6e5c0499656009b491f276`，
  已在 P18 清单同步。

---

## 二、补报 OOS 的 PSR(0)

**定义**：PSR 以 **benchmark `SR* = 0`** 为参照、**不做 DSR 多重检验折扣**（即 `N=1` 的反事实，`E[max Z_1]=0`）。

| 输入项 | 值 | 来源 |
| --- | --- | --- |
| 收益序列 | **OOS 逐 bar**策略收益 | `cs.bar_returns`（选定版，OOS 段，fees=0.001/slip=0.0005） |
| 观测数 T | **10248** | OOS bar 数 |
| 年化因子 AF | **8760.0** | 1h |
| per-bar Sharpe | `0.0057149221` | `sr_ann/√AF` |
| 偏度 γ3 | `0.025522180253184524` | OOS `skewness`（population） |
| 峰度 γ4（raw） | `11.569798407374138` | OOS `kurtosis_raw` |
| σ(SR_bar) | `0.0098784476` | Mertens |
| z = SR_bar/σ | **`0.5785243`** | `SR* = 0` |

### **OOS PSR(0) = `0.7185449`**

- **独立手算**：`0.7185449064`；**生产 DSR 路径**（`deflated_sharpe_ratio`，N=1）：`0.7185449082`
  ⇒ 二者一致到 8 位小数（差异仅来自 γ4 的样本 vs 存储估计）。
- **对照**：
  - **IS_Train PSR(N=1) = `0.9596`**（远高，因为 IS 有 10920 bar 且 Sharpe 更高）；
  - **OOS PSR(0) = `0.7185`**（低得多）；
  - **OOS DSR 未做**（本项按要求**不做 DSR 折扣**；DSR 折扣量见另报告）。
- **解读**：单看 OOS，Sharpe 只比 0 高出约 `0.58` 个标准误 ⇒ **无法与 0 区分**
  （与 §1 的「SE≈1，不可区分于 0」陈述一致）。

---

## 三、守卫测试文件 P18 接线改动的完整前后 diff

对象：`tests/regression/test_wfo_regression.py`（**自指文件**，`sha256_after` 留空）。
本轮 P18 对该文件共 **5 处**改动，逐条标注性质。

> 说明：因该文件为守卫链自指文件且非 git 仓库，diff 以「改动前（P17 态）→ 改动后（P18 态）」
> 的函数级语义形式给出；每处均可在当前文件中定位。

### 改动 1 —— 新增 `_phase2_p18_changed_files()`

```diff
+def _phase2_p18_changed_files() -> dict:
+    """Phase 2 P18（UD-17 Step 2 / LA-1 —— PIT universe 重跑，2026-10-01~02）
+    **声明过**的改动清单。它接续 P17 端点。
+    …… （含协议 1.0.14 补登记说明、用户逐字裁定、不倒填日期约束）
+    """
+    p = ROOT / "reports" / "phase2-p18-changed-files.json"
+    if not p.is_file():
+        return {}
+    return json.loads(p.read_text(encoding="utf-8")).get("changed", {})
```

- **性质**：**新增功能**（注册新期次读取器）。**非**断言改动。
- **必要性**：无此函数则「最近声明端点」无法解析到 P18 ⇒ 6 个回归测试持续失败。

### 改动 2 —— `_authorized_change` 优先级头部插入 P18

```diff
 def _authorized_change(rel: str) -> tuple[str, dict] | None:
-    """…（最近一期优先：P17 > P16 > … > P4）。"""
+    """…（最近一期优先：P18 > P17 > P16 > … > P4）。"""
+    p18 = _phase2_p18_changed_files().get(rel)
+    if p18 is not None:
+        return "PHASE_2_P18", p18
     p17 = _phase2_p17_changed_files().get(rel)
     if p17 is not None:
         return "PHASE_2_P17", p17
     …（其余不变）
```

- **性质**：**新增功能**（优先级链扩展）。既有分支**逐字不变**，只在**头部**加 1 个更高优先分支。

### 改动 3 —— `_prev_endpoint_hash` 的 `order` 头部插入 P18

```diff
     order = [
+        ("PHASE_2_P18", _phase2_p18_changed_files, lambda: _phase_block("phase2-p18-changed-files.json")),
         ("PHASE_2_P17", _phase2_p17_changed_files, lambda: _phase_block("phase2-p17-changed-files.json")),
         …（其余不变）
         ("PHASE_1_5", _phase15_changed_files, None),
     ]
```

- **性质**：**新增功能**（端点搜寻链扩展）。`order` 是「新→旧」排列，头部插入符合语义。

### 改动 4 —— `_PHASE_ORDER_NEWEST_LAST` 末尾追加 P18

```diff
 _PHASE_ORDER_NEWEST_LAST: list[tuple[str, str]] = [
     ("PHASE_2_P4",  "phase2-p4-changed-files.json"),
     …（不变）
     ("PHASE_2_P17", "phase2-p17-changed-files.json"),
+    ("PHASE_2_P18", "phase2-p18-changed-files.json"),
 ]
```

- **性质**：**新增功能**。该表是「旧→新」单一来源；追加尾项后，
  `_latest_declared_record` / `_latest_protocol_version_after` / `_SCAN_PHASES`（由它派生）**自动**覆盖 P18。

### 改动 5 —— `test_untouched_files_match_frozen_baseline` 新增 P18 特化分支

```diff
     elif latest_phase == "PHASE_2_P16":
         …
+    elif latest_phase == "PHASE_2_P18":
+        # P18 是「PIT universe 重跑 + 协议 1.0.14 补登记」轮。changed 里有两条：
+        # 协议文档（补登记，起点 = P17 真实终点 f7487234…）与守卫文件自身（自指，上方 return）。
+        # 本轮**不倒填日期**：sha256_before 严格取 P17 端点，sha256_after 取当前磁盘哈希。
+        before = str(declared.get("sha256_before", "") or "").strip()
+        prev = _prev_endpoint_hash(rel, skip="PHASE_2_P18")
+        …（与 P16 分支同构的三态判定：changed=false / 留空 / 填写）
     elif latest_phase == "PHASE_2_P17":
         …
```

- **性质**：**新增功能**（为新期次增加与既有分支**同构**的校验分支）。**未改动任何既有分支**。

### 汇总判定

| # | 位置 | 性质 | 是否改断言 | 是否放宽 |
| --- | --- | --- | --- | --- |
| 1 | `_phase2_p18_changed_files()` | 新增功能 | 否（新增） | **否** |
| 2 | `_authorized_change` P18 头插 | 新增功能 | 否 | **否** |
| 3 | `_prev_endpoint_hash` order 头插 | 新增功能 | 否 | **否** |
| 4 | `_PHASE_ORDER_NEWEST_LAST` 尾追加 | 新增功能 | 否 | **否** |
| 5 | `test_untouched...` P18 分支 | 新增功能 | 否（新增同构分支） | **否** |

**5 处全部为「新增功能」，0 处改断言、0 处放宽。**
（另：本轮另有 4 处**断言随事实前进**的改动 —— 见 `phase2-ud17-step2-psr-dsr-input-audit.md` §3，
均为**基线更新**、0 处放宽。）

---

## 四、`MEMORY.md` 可下沉节候选（**不自行下沉，待你选**）

当前 `MEMORY.md` = **7498 B / 目标 7500 B**（已在余量边缘，任何新增都会触发 need_human）。

| 优先序 | 节名 | 字节 | trim-priority | 所含规则（要点） |
| --- | --- | --- | --- | --- |
| **候选 A** | `哈希守卫链 → 规则全文见 REGISTERS.md` | **479 B** | **85**（最低） | 已**几乎全是指针**；仅剩「列表要点」五行：另起接链不覆盖上期端点 / `changed`&`added` 是 dict / 三点 / 统一查询语义 / 归档只扫 changed&added |
| **候选 B** | `系统写入状态模式（铁律）` | **992 B** | 90 | 「可声明的状态不是状态」铁律本身；三条件（系统硬编码/不可逆/校验来源）；三实例；`IS_VALIDATE_PASSED` 纯流程；`INSUFFICIENT_DATA`≠失败 |
| **候选 C** | `职责定义` | **719 B** | 100 | 本文件职责边界 + 分派表（规则→本文件 / 数值细节→REGISTERS / 流水→date.md）+ 维护命令 |

- **注 1**：候选 A 已是「指针」，下沉收益最小（省 479 B）但**最能缓解字节压力**；
- **注 2**：候选 B 是**高频引用的铁律**，下沉后每次引用需跳 `REGISTERS.md`，**检索成本上升**；
- **注 3**：候选 C 属「元指引」，下沉后新读者可能困惑于文件分工。
- **建议（仅供参考，决定权在你）**：若只为腾字节，选 **A**；若腾更多字节且接受跳转成本，选 **A+B**。

---

## 五、待办（已记入计划）

> **待办 #140**：**LLM 策略生成 Agent 上线前，OOS 阅读阶段开关必须由外层 harness 设置，
> 不得在其可执行代码中切换。**

- **理由**：若允许策略生成 Agent 的**可执行代码**自行切换 OOS 阅读相位，
  等于把「何时允许读 locked-OOS」这一**治理前置**交给被评估对象自己 ⇒
  违反「系统写入状态模式」（可声明的状态不是状态）与 §15.1 / one-shot 纪律。
- **落点**：外层 harness 拥有唯一的 `ResearchPhase` 切换点；Agent 代码
  **只接收**已打开的相位（或拒绝访问），**不得** import/调用相位切换入口。

---

## 六、敏感性结果标注修正（全文档）

**要求**：`+18.29%` 在所有文档中标注「事后子集，不得引用为业绩」。

| 文件 | 位置 | 已改 |
| --- | --- | --- |
| `reports/phase2-ud17-step2-psr-dsr-input-audit.md` | §四表格 SENS 行 `+18.2931%→+18.2931%⚠️` | ✅ |
| 同上 | §四「事后子集，不得引用为业绩」显式段 | ✅ |
| 同上 | §七结论 4 `+18.29%⚠️` | ✅ |
| `.workbuddy/memory/REGISTERS.md` | UD-17 条 `+18.29%⚠️事后子集·不得引用为业绩` | ✅ |
| `.workbuddy/memory/2026-10-02.md` | §七 `+18.29%⚠️（事后子集，不得引用为业绩）` | ✅ |

**理由**：该子集是**在已看过 BASE 结果之后**构造的 ⇒ 属**事后（post-hoc）选择**，
**不得**被引用为策略业绩、预期收益或可交易结果；它**只**用于回答「主结论是否由这 3 个合约支撑」。

---

## 七、结论

1. **evidence_status**：措辞已按用户给定替换（数值核对一致）；**加了 `amended_at` + `revisions`，
   原 `annotated_at` 保留** ⇒ 修订不被原时间戳掩盖。
2. **OOS PSR(0) = 0.7185**（SR*=0、无折扣），独立手算与生产路径一致；与「SE≈1、不可区分于 0」呼应。
3. **守卫 diff**：5 处**全部为新增功能**，**0 处改断言、0 处放宽**。
4. **MEMORY 下沉候选**：A(479B)/B(992B)/C(719B) 三项已列，**未自行下沉**。
5. **待办**：LLM Agent 的 OOS 开关须外层 harness 设置（#140）。
6. **+18.29%** 已在全部 5 处标注「事后子集，不得引用为业绩」。
