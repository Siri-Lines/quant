# DSR 实现审计报告（DSR Prerequisite）

- **报告**：DSR-AUDIT-1.0.0 · 2026-09-23
- **授权**：《Phase 2 DSR Prerequisite Authorization》（2026-09-23）
- **设计依据**：`reports/dsr-design.md`（DSR-DESIGN-1.0.0，含 §6.2 修订）
- **最终判定**：✅ **`DSR_READY`**

---

## §1 执行摘要

自研 Deflated Sharpe Ratio（Bailey & López de Prado 2014）作为 Phase 2 前置
已交付：设计文档先于代码、公式逐组件登记文献出处与已知近似、单位声明制
（先归一逐 bar）、Trial Count 只认台账（无可信 N ⇒ `NOT_PERFORMED`，绝不猜）、
独立参考实现（Gauss–Legendre + 尾域二分，与生产零共享数值件）对账最差偏差
**1.7e-14**（容差 1e-9）、第三方包负向对照固化。全量测试 **486 passed / 0
failed**（基线 352 + 新增 134），A/B 回归 **PASS**，历史资产零触碰，
`code_version` 变化已登记。**满足停止条件，立即停止，等待下一步授权。**

## §2 授权逐条符合性

| 授权条款 | 状态 | 证据 |
|---|---|---|
| §1 自研 DSR，deflated-sharpe 降级 UNTRUSTED_REFERENCE | ✅ | §11/§12；AST 断言不 import |
| §2 文献基础 B&LdP（JPM） | ✅ | 设计 §2.1–2.2（6 篇文献） |
| §3 设计文档先于代码 | ✅ | §3 |
| §4 文献定义/选定实现/理由/已知近似 逐组件登记 | ✅ | 设计 §2.2 组件 A–F |
| §5 单位一致性 | ✅ | §6 |
| §6 Trial Count 只来自台账 | ✅ | §7 |
| §7 输入契约 value/status/reason/source | ✅ | §8 |
| §8 E[max] 依赖 N/分布/估计误差 | ✅ | §10（E2 反例测试） |
| §9 输出契约 + 概率语义 + z≠DSR | ✅ | §8 |
| §10 边界测试 | ✅ | §9（E1–E20 全表） |
| §11 独立参考 + 两路径 + 容差 | ✅ | §10（1.7e-14 ≪ 1e-9） |
| §12 第三方负向对照 + SR=1.5/N=1000/T=2000 | ✅ | §12 |
| §13 不实现其余 Phase 2 组件 | ✅ | §13（验收门更新已登记） |
| §14 不改历史 | ✅ | §13（sha256 复核） |
| §15 不追加伪研究 trial | ✅ | 台账未产生任何新行（本任务无研究运行） |
| §16 测试 + junitxml 权威计数 | ✅ | §14（486/0） |
| §17 审计报告 14 节 | ✅ | 本文件 |
| §18 判定仅 DSR_READY / DSR_BLOCKED | ✅ | `DSR_READY` |
| §19 完成即停 | ✅ | §14 停止声明 |
| §20 问题语义 | ✅ | 设计 §1 |

## §3 设计文档先于代码（§3）

时间线（文件 mtime + 会话记录）：
1. `reports/dsr-design.md` 创建（11:47 前）——数学定义、6 篇文献、5 个公式组件
   的登记表、单位规则、输入/输出契约、E1–E20 边界表、对账方案、验收判据；
2. `status.py` +2 理由码、`dsr.py` 实现（其后）；
3. 参考实现与测试（最后）。
**无任何「先代码后倒推公式」。** 设计文档在实现后有两处**声明式修订**
（见 §13.3），均由实现期实测发现并回写，属「文档与实现同步」而非倒推。

## §4 实现清单

| 文件 | 性质 | 内容 |
|---|---|---|
| `scripts/quantlab/evaluation/dsr.py` | **新增**（~640 行） | Φ/Φ⁻¹（erfc + Acklam+Halley，尾域残差）、`expected_max_z`（B&LdP 闭式，N=1 特判 0）、`sharpe_standard_error`（Mertens）、`population_moments`（文献口径总体矩）、`DSRField`/`DSRInput`（§7 契约）、`trial_count_from_ledger`（唯一 IO）、`deflated_sharpe_ratio`（纯函数主计算） |
| `scripts/quantlab/evaluation/status.py` | additive | `TRIAL_COUNT_NOT_CREDIBLE`、`DSR_SMALL_SAMPLE`（受控词汇 36→38） |
| `scripts/quantlab/evaluation/__init__.py` | additive | `dsr` 子模块 + 17 个公开名导出 |
| `tests/reference/dsr_reference.py` | **新增** | 独立数值件：GL-Φ（尾直接积分）、尾域二分 Φ⁻¹、精确阶统计量 E[max]、路径 B/C |
| 测试 6+1 文件 | **新增** | 见 §9/§14 |
| 既有测试修改 2 处 | 声明式 | `test_reason_code_coverage.py`（36→38）、`test_acceptance_criteria.py::test_no_phase2_features_were_implemented`（见 §13.2） |

**零改动**：`metrics.py` / `engine.py` / `adapters.py` / `schema.py` /
`contracts.py` / `governance.py` / `walk_forward.py` / `wfe.py` / `legacy.py` /
`projection.py` / `wfo_adapter.py`。

## §5 单位一致性验证（授权 §5）

- **声明制**：`observed_sharpe` / `expected_max_sharpe` 的 `meta.frequency`
  ∈ {per_bar, annualized} 必填；annualized 必须带有限正 AF，缺失/非正/非有限
  → `FAILED + INVALID_INPUT + annualization_mismatch=true`（fail-closed）；
- **统一逐 bar**：`SR_bar = SR_ann/√AF`，σ、SR*、z 全部逐 bar；
- **频率不变性（精确相等）**：`DSR(1.5, annualized, AF=8760) ≡ DSR(0.01603, per_bar)`
  —— 5 个量级 × 2 口径全过 `==`（非 approx）；
- **陷阱演示固化为回归测试**：年化 SR 直代 Mertens 公式所得 σ_ann ≠ √AF·σ_bar
  （公式含一次项 −γ3·SR，非齐次；实测本例相差 >10 倍）——结构性规避已钉住。

## §6 Trial Count 契约（授权 §6）

- 定义 = **已尝试总数**（COMPLETED+FAILED+REJECTED+INVALID+ABORTED），
  测试构造 500 行混合状态账本 ⇒ N=500（非选中数）；
- 唯一来源 `TrialLedger.counts()["executed_trials"]`；缺失/空/无该实验行/
  N=0/读取异常 → `NOT_PERFORMED + TRIAL_COUNT_NOT_CREDIBLE`，source 记实况；
- **当前实况**：`experiments/trial_ledger.tsv` 不存在 ⇒ 生产路径当下必然
  `NOT_PERFORMED`——**诚实未算，不是缺陷**；账本积累后 N 自动流入；
- 历史计数永久 UNKNOWN（`historical_assessment` 立场未动，测试钉住）。

## §7 输入/输出契约验证（授权 §7/§9）

- 输入 8 字段全部 `DSRField{value,status,reason,source,meta}`；任一非
  COMPLETED → 按固定顺序**首个失败者胜出**，传播 reason，`intermediate=null`；
- 输出 = 契约 §5.3 超集（value/status/reason/unit=probability/method_version/
  n_observations/ratification）+ 授权 §9 专有键（inputs/intermediate/method/
  formula/source/known_approximations）；
- **I1–I8 全过**（`schema.validate_metric_result`，含 COMPLETED/WARNING/
  FAILED/NOT_PERFORMED 四种状态）；
- **z_score 只进 intermediate**（测试断言 `value == Φ(z)` 且 `value ≠ z`）；
- `dumps_strict`（allow_nan=False）round-trip 全状态零逃逸；
- WARNING（T<20）保留数值 + `DSR_SMALL_SAMPLE`（不入 ADVISORY_REASONS：
  数据质量警示应升级段级状态，与「约定未批准」不同类——设计 §6.2）。

## §8 边界测试结果（授权 §10）

E1–E20 **全表通过**（`test_dsr_edge_cases.py`，21 个用例 + math 套件）：

| 组 | 结果 | 关键数值 |
|---|---|---|
| E1 N=1→PSR(0) | ✅ | DSR = Φ(SR/σ) 精确 |
| E2 N∈{1,2,10,100,1000} 严格递增 | ✅ | 0 / 0.5198 / 1.5746 / 2.5306 / 3.2551 |
| E3 SR=0 ⇒ DSR<0.5 | ✅ | N=1000: Φ(−3.255)=5.7e-4 |
| E4/E5 T<2 / T<20 | ✅ | INSUFFICIENT_DATA / WARNING 保留值 |
| E6 T↑ ⇒ DSR→1 | ✅ | 单调非降（尾部饱和合法） |
| E7 偏度方向 | ✅ | γ3=+2 > 0 > −2（sr=0.05） |
| E8 峰度方向 | ✅ | γ4: 3→30 单调降 |
| E9 SR_ann 0…50（AF=8760） | ✅ | 全部有限概率 |
| E10/E11 非有限/类型错 | ✅ | NON_FINITE_INPUT / INVALID_INPUT |
| E12/E13 被开方数 ≤0 | ✅ | 精确映射 INVALID_INPUT（+detail） |
| E14 年化缺/坏 AF | ✅ | FAILED + annualization_mismatch 标记 |
| E15 超额峰度声明 | ✅ | 拒绝（不猜 +3） |
| E16 N=0/负/非整/越界 | ✅ | INVALID_INPUT |
| E17 无可信 N | ✅ | NOT_PERFORMED 传播 |
| E18 外部 EMR | ✅ | 换算/非有限拒绝/派生标记切换 |
| E19 N=1e9 | ✅ | E[maxZ]=6.0904，数值稳定 |
| E20 z 极端饱和 | ✅ | 1.0 / <1e-12（有限、非 NaN） |

## §9 独立对账结果（授权 §11）

| 比较 | 容差 | 实测 | 结论 |
|---|---|---|---|
| Φ：erfc vs GL-尾积分（10 锚点） | 1e-12 | ≤ 6.2e-15 | PASS |
| Φ⁻¹：Acklam+Halley vs 尾域二分（14 点含 1−1e-9） | 1e-9 | ≤ **2.2e-14** | PASS |
| E[maxZ] 精确(2) vs 1/√π | 1e-6 | ~1e-16 级 | PASS |
| **A vs B**：生产 vs 参考闭式，**630 组合**（N∈{1,2,10,100,1000,1e6,1e9} × T∈{30,200,2000} × 5 分布 × 6 SR） | 1e-9 | ≤ **1.7e-14** | PASS |
| B vs C（闭式 vs 精确 E[max]） | 组件 D 表 | N=2: 7.88% / 10: 2.33% / 100: 0.92% / 1000: 0.42%，N≥10 单调收窄 | PASS（≤8%/3%/1%/1%） |
| A vs C 传播上界 | 0.03/0.02/0.01/0.01 | 全过 | PASS |

**对账的价值实证**：它抓住了两个真实缺陷并促成修正——
① 生产 Φ⁻¹ 的 Halley 残差在 p→1 时灾难性相消（实测 ppf 偏差 6.3e-7 →
尾域残差公式后 2.2e-14）；② 修正过程引入过一次符号错误（中心区 3.2e-9），
被同一对账立即捕获。**没有独立路径，这两处都会静默存活。**

## §10 数学性质（授权 §8）

- SR* 对 N **严格递增**（E2 反例测试：递增失败 = bug）；
- SR* 依赖分布（γ4: 3→30 ⇒ SR*↑）与估计误差（T: 2000→50 ⇒ SR*↑）；
- N↑ ⇒ 同一 SR 的 DSR 单调降（多重检验侵蚀证据）；
- DSR(N→1e9, SR=0.05) → 5.7e-5；正态特例 σ²=(1+SR²/2)/(T−1) 精确；
- 概率语义：DSR>0.95 读作「95% 把握真实 SR 超过多重检验基准」，N 放大后
  证据相应衰减（0.956→0.153）。

## §11 第三方负向对照（授权 §12）

`deflated-sharpe` 0.1.0 = **UNTRUSTED_REFERENCE**。固化案例
**SR=1.5 / N=1000 / T=2000 / γ3=0 / γ4=3，AF=365（1D）**：

| 实现 | 年化输入 1.5 | 逐 bar 输入 0.07851 | 语义 |
|---|---|---|---|
| **本实现** | **0.5986**（概率） | **0.5986**（精确不变） | DSR = Φ(z)，z=0.2498 |
| deflated-sharpe | (43.8685, p=0.0) | (0.3933, p=0.347) | z 阈值语义（>0 即 alpha） |

三条实证全部复现并钉进测试：① 其输出 43.87 **远超 [0,1]**，非概率；
② **单位盲**——同一策略两种表述结论翻转（43.87 vs 0.393；其签名无频率
声明，年化直代非齐次公式），本实现精确不变；③ 不使用 V[SR_n]
（其无跨试验方差输入）。AST 级断言 `dsr.py` 的 import 根白名单 =
{__future__, math, dataclasses, typing, numpy, pandas, status, trials}。

## §12 范围纪律（授权 §13）

未实现（连占位都没有）：Monte Carlo / 参数稳定性 / Regime / Stress /
Concentration / Risk of Ruin / 自相关修正 σ / 跨试验方差真实估计 /
DSR 接入段级评估（P6 属 Phase 2，须另行授权）。验收门
`test_no_phase2_features_were_implemented` 持续生效（§13.2 修订后）。

## §13 偏差、修订与声明

### §13.1 实现期修订（设计 §6.2 同步）
- FAILED 的 reason 受 I4 受控码约束 ⇒ 年化口径错误映射
  `INVALID_INPUT + annualization_mismatch=true`（设计 §6.2/E14 已回写）；
- 非有限 AF 归年化口径错误（非一般 NON_FINITE_INPUT）。

### §13.2 既有测试的声明式修改（2 处，均为授权驱动的范围/契约变化）
1. `test_reason_code_coverage.py`：`len(all_codes) == 36 → 38`
   （受控词汇表登记流程的设计语义；UNREACHABLE 白名单不变，仍 5）；
2. `test_no_phase2_features_were_implemented`：`dsr` 移出禁止文件名清单
   （本授权显式解除）；import 检查改 **AST 扫描**——原子串扫描被 dsr.py
   docstring 的禁令陈述「不 import deflated_sharpe」误判（Phase 1.5
   「静态断言须剥离 docstring」教训的再次验证）。

### §13.3 过程发现（已修复，详见 §9）
- 生产 Φ⁻¹ 尾域残差相消（对账捕获）；
- tests/conftest.py 初版以模块名 `conftest` **遮蔽**项目根 conftest
  （`from conftest import make_index` 集合失败）→ 删除，改为对账测试文件
  **局部**登记 `tests/reference` 到 sys.path。

### §13.4 历史资产零触碰（授权 §14，sha256 复核）
```
2c6b09028fb326af  experiments/walk_forward_expanding.json
0005d0b1453d6959  experiments/walk_forward_expanding_is_trials.csv
e09e87c2aeaaf86e  experiments/walk_forward_expanding_windows.csv
b373b5e4835f9e75  experiments/walk_forward_rolling.json
e49cc249b3729e08  experiments/walk_forward_rolling_is_trials.csv
11375eca5168c059  experiments/walk_forward_rolling_windows.csv
1bc55a8de63c5cc6  configs/search_space.yaml
972d5280537f1ffc  configs/split_config.yaml
1a7c6f166dacf905  configs/wf_config.yaml
```
RAW 数据：验收门 A26/A27（manifest sha256 与 data_version）在全量套件中
PASS。`svgresults.tsv` 未创建（维持现状）。台账零新行（§15）。

## §14 测试与回归证据（授权 §16/§18/§19）

**权威计数（junitxml，PTY 不吞）**：

| 类别 | 数量 |
|---|---|
| unit（既有） | 189 |
| unit（DSR 新增） | 130 |
| integration（既有） | 96 |
| integration（DSR 新增） | 4 |
| regression | 34 |
| acceptance | 33 |
| **总计** | **486 passed / 0 failed / 0 errors / 0 skipped** |

（Phase 1.5 基线 352 + DSR 新增 134 = 486，**零回归**。）

- **A/B 回归**：`refresh_ab.py` → **PASS**（pristine vs patched 同配置对照；
  「发生偏移字段 max_drawdown/sharpe/total_return」为 pristine 侧已知
  NaN→None 语义差异的既报口径，判定逻辑含之，结论 PASS）；
- **`code_version`**：`532155fc…`（Phase 1.5）→
  **`ca2966b5b242279ece4b3d68c2f4e3e222e5d785d453e2e081a9136f478da3cb`**
  —— 设计内行为（内容寻址范围含新文件 `evaluation/dsr.py`，共 18 文件；
  先例：Phase 1.5 contracts.py）。无测试钉死具体哈希（仅格式/确定性/范围）；
- **验收判据（设计 §14）逐项**：①设计先于代码 ✅ ②E1–E20 ✅ ③对账 ✅
  ④负向对照 ✅ ⑤486/0 ✅ ⑥A/B PASS ✅ ⑦资产零触碰 ✅ ⑧code_version 登记 ✅
  ⑨本审计 ✅ ⇒ **`DSR_READY`**。

### 停止声明（授权 §19）
**DSR 前置任务到此完成，立即停止。** 不启动 Phase 2 任何后续组件
（P1–P10），等待用户下一步授权。DSR 现已具备接入 Phase 2 统计层的资格：
待 `experiments/trial_ledger.tsv` 产生可信 N 后，`deflated_sharpe_ratio()`
即可以概率语义回答「计入 N/T/分布/多重检验后，观察 Sharpe 有多少统计证据」。
