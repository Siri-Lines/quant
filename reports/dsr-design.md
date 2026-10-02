# DSR 设计文档（Deflated Sharpe Ratio —— 自研实现设计）

- **文档版本**：DSR-DESIGN-1.0.0
- **日期**：2026-09-23
- **授权依据**：《Phase 2 DSR Prerequisite Authorization》（2026-09-23），范围**仅限** `DSR_PREREQUISITE`：
  实现自研 DSR + 文献推导 + 独立数值对账。**不启动 Phase 2 其余任何组件。**
- **授权核心条款**（本文档逐节落实）：
  - §3 设计文档先于代码，不得先写代码再倒推公式；
  - §4 文献基础 = Bailey & López de Prado（JPM）；每个公式组件记录
    文献定义 / 选定实现 / 选择理由 / 已知近似；
  - §5 单位一致性（sharpe_frequency / return_frequency / sample_size /
    annualization_factor），禁止「观察值用年化 + 期望值用逐 bar」的混用；
  - §6 Trial Count 只能来自 `experiments/trial_ledger.tsv`（已尝试总数）；
    无可信 N → `DSR = NOT_PERFORMED`，**绝不猜测**；
  - §7 输入契约：每个输入携带 value/status/reason/source；
  - §8 期望最大 Sharpe 必须依赖 N、分布假设、Sharpe 估计误差；
  - §9 输出契约 `{value, status, reason, inputs, method, source}`，概率语义 0≤DSR≤1，
    **不得把 z 分数称为 DSR**；
  - §10 边界测试（N=1/2/10/100/1000、偏度符号、肥尾、Sharpe 量级）+
    非法输入 → `value=null+status+reason`；
  - §11 独立参考实现 + 两条独立计算路径 + 容差；
  - §12 第三方包仅作负向对照（`UNTRUSTED_REFERENCE`），记录 SR=1.5/N=1000/T=2000 案例；
  - §13–§15 不实现 Monte Carlo 等其余组件；不改历史；不追加伪研究 trial；
  - §18 审计报告 14 节；最终判定仅 `DSR_READY` / `DSR_BLOCKED`。

---

## §1 目的与问题定义

DSR 回答的问题（授权 §20 原文转述）：

> 在计入「尝试了多少策略（N）」「样本量（T）」「收益分布形态（偏度/峰度）」
> 「多重检验（N 次尝试后的选择偏差）」之后，观察到的 Sharpe Ratio
> 有多少统计证据支持？

朴素 Sharpe 的三重偏差：① 选择偏差（从 N 次尝试中挑最好的）；② 回测过拟合
（N 次尝试 ⇒ 最好那次大概率是运气）；③ 非正态收益（偏度/峰度使 SR 的
抽样分布偏离正态）。DSR 把三者显式建模为一个概率。

**数学定义（总定义）**：

```
DSR = Prob[ SR_true > SR* | SR_obs, T, γ3, γ4, N ]
    = Φ( (SR_obs − SR*) / σ(SR_obs) )
```

其中（全部量在**同一频率**下度量，见 §5）：

- `SR_obs` —— 观察到的（估计的）Sharpe Ratio；
- `SR*` —— N 次独立尝试下「期望最大 Sharpe」（多重检验基准，见 §8）；
- `σ(SR_obs)` —— SR 估计量的标准误（非正态修正，见 §4.3）；
- `Φ` —— 标准正态 CDF。

**概率语义**：DSR ∈ [0,1]。DSR ≥ 0.95 可读作「在给定 N/T/分布证据下，
有 ≥95% 的把握认为真实 SR 超过多重检验基准 SR*」。**z 分数
`(SR_obs−SR*)/σ` 不是 DSR**——它只是中间量（进入输出契约的
`intermediate`，绝不进入 `value`）。

---

## §2 文献基础（§4 要求的登记格式）

### §2.1 文献清单

| 编号 | 文献 | 贡献 |
|---|---|---|
| [BLP2014] | Bailey, D. & López de Prado, M. (2014). *The Deflated Sharpe Ratio: Correcting for Selection Bias, Backtest Overfitting and Non-Normality*. Journal of Portfolio Management, 40(5), 94–107. | DSR 总定义；E[max SR] 的 EVT 近似 |
| [BLP2012] | Bailey, D. & López de Prado, M. (2012). *The Sharpe Ratio Efficient Frontier*. Journal of Risk, 15(2), 3–44. | PSR（概率化 Sharpe）与 σ(SR) 的非正态修正（DSR 是 PSR 在 SR*=E[max] 处的特例） |
| [Mertens2002] | Mertens, E. (2002). *Comments on Variance of the IID Estimator in Lo (2002)*. Working paper, Univ. of Basel. | σ(SR) 的偏度/峰度修正闭式（一阶） |
| [Lo2002] | Lo, A. (2002). *The Statistics of Sharpe Ratios*. Financial Analysts Journal, 58(4). | SR 抽样分布框架（i.i.d. 基线） |
| [BBPZ2014] | Bailey, D., Borwein, J., López de Prado, M., Zhu, Q.J. (2014). *Pseudo-Mathematics and Financial Charlatanism*. Notices of the AMS, 61(5), 458–470. | E[max Z_N] 闭式的独立出处与多重检验警示 |
| [Wichura1980] | Wichura, A. (1980). *Algorithm AS 241: The Percentage Points of the Normal Distribution*. JRSS C, 29. | Φ⁻¹ 的高精度有理近似（实现参考） |

### §2.2 每个公式组件的登记（文献定义 / 选定实现 / 选择理由 / 已知近似）

#### 组件 A：DSR 总公式

- **文献定义**（[BLP2014]）：DSR = PSR(SR*)，即在「概率化 Sharpe」中把
  基准 SR* 设为 N 次尝试的期望最大 Sharpe。
- **选定实现**：`DSR = Φ((SR_obs_bar − SR*_bar) / σ_bar)`，全部逐 bar 单位（§5）。
- **选择理由**：直接采用文献总公式，无自创变体；与 PSR 的关系（N=1 时
  DSR 退化为 PSR(0)）成为可测的解析锚点（§10.3）。
- **已知近似**：见组件 C/D 的近似；总公式本身无额外近似。

#### 组件 B：PSR（概率化 Sharpe）

- **文献定义**（[BLP2012]）：
  `PSR(SR*) = Φ( (SR_obs − SR*)·√(T−1) / √(1 − γ3·SR_obs + (γ4−1)/4·SR_obs²) )`
- **选定实现**：按上式原样实现，其中 `σ(SR) = √((1 − γ3·SR + (γ4−1)/4·SR²)/(T−1))`
  单独成函数（可独立测试）；**σ 中的 SR 取 SR_obs（观察值），非 SR***（文献 plug-in 约定）。
- **选择理由**：σ(SR) 独立成函数后，PSR/DSR 共享同一条 SE 路径，防止两处实现漂移。
- **已知近似**：σ(SR) 为一阶（大样本）展开；小样本（T<20）下精度退化 →
  输出 `WARNING + DSR_SMALL_SAMPLE`（§9.2）。

#### 组件 C：σ(SR) 非正态修正（Mertens/Lo）

- **文献定义**（[Mertens2002] / [BLP2012] eq.）：
  `σ²(SR) = (1 − γ3·SR + (γ4−1)/4·SR²) / (T−1)`
  其中 γ3 = **总体三阶标准化矩**（偏度），γ4 = **总体四阶标准化矩**（原始峰度，正态=3），
  T = 收益观测数。正态收益特例：`σ² = (1 + SR²/2)/(T−1)`。
- **选定实现**：逐 bar SR 代入上式；γ3/γ4 作为**契约输入**（§6），
  默认期望来自**总体矩估计量**（`dsr.population_moments()` 提供
  g1 = m3/m2^{3/2}、γ4 = m4/m2²，ddof=0）；亦接受 pandas 有偏校正估计量
  （`metrics.skewness` / `metrics.kurtosis_raw`，G1/G2+3），但必须在输入中
  声明 `estimator="adjusted"`，输出记入 `known_approximations`。
- **选择理由**：文献推导基于总体矩；提供总体矩助手使生产路径**文献精确**；
  兼容已有支撑指标避免重复计算，但以声明换知情。
- **已知近似**：
  1. plug-in：γ3/γ4 由同一样本估计，其自身抽样误差**未**传播进 σ(SR)（一阶展开即如此）；
  2. `estimator="adjusted"` 时 G1/G2 与 γ3/γ4 的差为 O(1/T)。
- **退化与守卫**：被开方数 < 0 → `FAILED + INVALID_INPUT`（该量是方差估计，
  理论上非负；负值只可能来自不一致的输入组合）；= 0 → σ=0 → 分母为零 →
  `FAILED + INVALID_INPUT`（有限样本、非零方差收益下 σ 严格为正；
  零方差收益的 Sharpe 在上游已因 `ZERO_VOLATILITY` 失败，DSR 不应见到它）。

#### 组件 D：E[max Z_N]（N 次尝试的期望最大标准分）

- **文献定义**（[BLP2014] / [BBPZ2014]）：N 个 i.i.d. 标准正态的期望最大值
  `E[max Z_N] ≈ (1−γ)·Φ⁻¹(1 − 1/N) + γ·Φ⁻¹(1 − 1/(N·e))`
  其中 γ = Euler–Mascheroni 常数 ≈ 0.5772156649015329，e = 2.71828…。
- **选定实现**：上式闭式（N ≥ 2）；**N=1 特判 E[max Z] = 0**（单个标准正态
  的期望即 0；闭式在 N=1 处 Φ⁻¹(0) = −∞ 发散，必须特判）。
- **选择理由**：文献原式；与精确阶统计量积分的偏差可独立量化（下表），
  且随 N 收敛。
- **已知近似**（闭式 vs 精确值 `E[max] = ∫ x·N·φ(x)·Φ(x)^{N−1} dx`）：

  | N | 精确 E[max]（文献阶统计量值） | 闭式近似 | 相对偏差 |
  |---|---|---|---|
  | 1 | 0 | 0（特判） | 0 |
  | 2 | 1/√π ≈ 0.56419 | ≈ 0.5203 | ≈ −7.8% |
  | 10 | ≈ 1.5388 | ≈ 1.575 | ≈ +2.4% |
  | 100 | ≈ 2.5076 | ≈ 2.530 | ≈ +0.9% |
  | 1000 | ≈ 3.2414 | ≈ 3.255 | ≈ +0.4% |

  上表「闭式近似」列为推导预估值；**实现时以参考实现的数值积分实测为准**，
  验收容差：|相对偏差| ≤ 8%（N=2）、≤ 3%（N≥10）、≤ 1%（N≥100），
  且 N≥10 后偏差量级随 N 单调收窄。此偏差是**文献公式的性质**，
  不是实现缺陷；生产实现采用闭式（保持文献忠实），偏差进入输出的
  `known_approximations`。

#### 组件 E：SR*（期望最大 Sharpe）

- **文献定义**（[BLP2014]）：`SR* = E[max_n SR_n] ≈ √V[SR_n] · E[max Z_N]`，
  V[SR_n] = N 次尝试的 SR 估计的**跨试验方差**。
- **选定实现（派生路径，默认）**：当试验级 SR 分布不可得时，
  `V[SR_n] ≈ σ²(SR_obs_bar)`（把各试验 SR 视为围绕真值、以观测 SR 的
  估计误差方差波动的 i.i.d. 抽取）。即：
  `SR*_bar = E[max Z_N] · σ(SR_obs_bar)`。
  此时 SR* 同时依赖 **N**（经 E[max Z_N]）、**分布假设**（经 γ3/γ4）、
  **Sharpe 估计误差**（经 σ(SR)）——授权 §8 的三点依赖全部成立。
- **选择理由**：本仓 `experiments/` 中无试验级 SR 序列（账本尚未建立，
  见 §7.3）；SE 近似是文献认可的降级路径。
- **已知近似**：V[SR_n] ≈ σ²(SR_obs) 忽略了试验间真实离散度
  （真实搜索中试验 SR 的横截面方差可能大于纯估计噪声 → SR* 被低估 →
  DSR 偏乐观）。**声明的缓解**：输入契约允许调用方**直接提供**
  `expected_max_sharpe`（携自己的 source 与频率声明，见 §6.2），
  Phase 2 账本积累后可切换到跨试验方差口径。
- **备选（外部提供路径）**：`expected_max_sharpe` 由调用方提供时，
  按其声明频率换算到逐 bar 后直接使用（§5 换算规则）。

#### 组件 F：Φ 与 Φ⁻¹（数值件）

- **文献定义**：标准正态 CDF / 分位函数（数学定义，无实现争议）。
- **选定实现**：
  - `Φ(x) = 0.5·(1 + erf(x/√2))`（`math.erf`，C99，中心区相对精度 ~1e-16）；
  - `Φ⁻¹(p)`：Acklam 有理近似初值 + **一次 Halley 迭代**（以 erf 为残差），
    p ∈ [1e-12, 1−1e-12] 内绝对误差 < 1e-15（实现后以参考实现实测）。
- **选择理由**：零第三方依赖（dsr.py 只用 stdlib+numpy/pandas，与
  metrics.py 同一纪律）；Acklam+Halley 是达到机器精度的标准做法。
- **已知近似**：p 超出 [1e-12, 1−1/(N·e)] 的极端尾不承诺精度；
  配合 **N ∈ [1, 10⁹] 的硬边界**（1 − 1/N ≥ 1 − 1e-9，远离危险区）。
  N > 10⁹ → `INVALID_INPUT`（不存在 10⁹ 次尝试的真实实验）。

### §2.3 显式不混用声明（授权 §4）

本文档登记的 5 个公式组件（A–E）中，**没有**任何未声明的公式替换。
`deflated_sharpe` PyPI 包（0.1.0）的输出语义（z 值而非概率；年化/逐 bar
混用；不使用 V[SR_n]）与 [BLP2014] 不符，已于
`reports/phase2-entry/dependency-check.json` 判定 `DEPENDENCY_BLOCKED`，
本实现**不参考其代码、不 import 该包**；其唯一角色是 §12 的负向对照。

---

## §3 各构成量的定义（授权 §3 逐项）

### §3.1 Sharpe Ratio（SR_obs）

- **定义**：`SR = mean(r)/std(r, ddof=1)`，r 为**逐 bar 简单收益**序列，
  在**估计频率**（= bar 频率）下度量；与 `metrics.sharpe`（对账过 VBT，
  偏差 7.1e-14）同口径。DSR 内部**一律使用逐 bar SR**（记 `SR_bar`）。
- **年化换算（唯一合法通道）**：`SR_ann = SR_bar · √AF`，
  `AF = annualization_factor`（1h→8760、4h→2190、1D→365，来源
  `contracts.resolve_annualization` / `utils.annualization_factor`，
  YEAR_DAYS=365）。
- **样本量**：T = 参与估计的非空收益观测数（= `metrics.sharpe` 的
  `n_observations`）。

### §3.2 Sample Size（T）

- **定义**：T = 估计 SR 所用的逐 bar 收益观测数（非交易日数、非年数）。
- **下界**：T ≥ 2（σ(SR) 需 T−1 > 0）；T < 2 → `INSUFFICIENT_DATA +
  INSUFFICIENT_OBSERVATIONS`。
- **小样本警示**：T < 20 → `WARNING + DSR_SMALL_SAMPLE`（**保留数值**）。
  阈值 20 的理由：σ(SR) 为一阶展开，plug-in 矩在 T<20 的相对误差
  常超过 10%；20 是矩推断的常用经验下界。该阈值作为**已批准约定**
  常量 `DSR_SMALL_SAMPLE_THRESHOLD` 登记并回显在输出中。

### §3.3 Skewness（γ3）

- **文献定义**：总体三阶标准化矩 `γ3 = E[(r−μ)³]/E[(r−μ)²]^{3/2}`。
- **选定实现**：作为契约输入提供；规范来源 = `dsr.population_moments()`
  （ddof=0 样本矩 g1 = m3/m2^{3/2}）；备选 = `metrics.skewness`
  （pandas G1，有偏校正）须声明 `estimator="adjusted"`。
- **符号语义**（可测性质）：γ3 > 0 且 SR > 0 → σ 减小 → DSR 增大
  （右偏收益下 SR 更不易被高估）；γ3 < 0 反之。

### §3.4 Kurtosis（γ4，原始）

- **文献定义**：总体四阶标准化矩 `γ4 = E[(r−μ)⁴]/E[(r−μ)²]²`（正态=3）。
  σ(SR) 公式中的 `(γ4−1)/4` 用**原始**峰度（不是超额峰度！
  超额峰度=γ4−3，代入会系统性低估肥尾对 σ 的放大）。
- **选定实现**：输入必须为**原始口径**；规范来源
  `dsr.population_moments()` 或 `metrics.kurtosis_raw`（= pandas kurt()+3）。
  若调用方误传超额峰度（`estimator="excess"` 声明）→ `INVALID_INPUT`
  拒绝（fail-closed，不猜测换算）。
- **可测性质**：γ4 ↑ → σ ↑ → DSR ↓（肥尾侵蚀 Sharpe 证据）。

### §3.5 Number of Trials（N）—— 授权 §6（最重要原则）

- **定义**：`N = 已尝试的 trial 总数`（含 COMPLETED / FAILED / REJECTED /
  INVALID / ABORTED **全部状态**），**不是**「最终选中的策略数」。
  搜索 001..500 选中 500 ⇒ N = 500。
- **唯一权威来源**：`experiments/trial_ledger.tsv`，经
  `quantlab.trials.TrialLedger.counts(experiment_id)["executed_trials"]`。
- **三档判定**：
  1. 账本存在且该实验有行 → N = executed_trials（状态 `COMPLETED`）；
  2. 账本缺失 / 为空 / 实验无行 / N=0（与存在 SR_obs 矛盾）→
     `NOT_PERFORMED + TRIAL_COUNT_NOT_CREDIBLE`（**绝不猜测、绝不默认
     N=1**）；
  3. 历史计数（账本建立前）永久 `UNKNOWN` —— `trials.historical_assessment`
     的立场不变，禁补造。
- **当前实况**：`experiments/trial_ledger.tsv` **尚不存在**（基础设施
  `scripts/quantlab/trials.py` 已交付但未产生真实数据）⇒ 按第 2 档，
  生产路径当下必然 `NOT_PERFORMED`。**这是正确行为而非失败**：
  没有可信 N 就没有资格谈多重检验校正。
- **硬边界**：N ∈ [1, 10⁹]；越界 → `INVALID_INPUT`。

### §3.6 Expected Maximum Sharpe（SR*）

见 §2.2 组件 E。授权 §8 的依赖测试必须可证：
`SR* = E[max Z_N] · σ(SR)` 对 N 严格递增（N≥2；N=1→0）、对 σ 严格递增
（σ 又依赖 γ3/γ4/T）——「N 增大而 SR* 不动 = 实现 bug」。

### §3.7 Multiple-testing correction 的语义

DSR 的多重检验校正**不是** Bonferroni 式的阈值收紧，而是**基准抬升**：
把「SR 是否 > 0」的检验基准从 0 抬到 E[max SR]（N 次纯噪声尝试中
期望出现的最好成绩）。N 越大，噪声能制造的「最好 Sharpe」越高，
观察值必须越出色才算数。

### §3.8 CDF 与概率解释

- `Φ` 经 `math.erf`（§2.2 组件 F）；DSR 是 **CDF 在 z 分数处的取值**，
  即概率；**z 分数本身绝不作为 DSR 输出**（授权 §9）。
- 输出 `value` 强制 `0 ≤ value ≤ 1` 且有限；Φ 的浮点实现可能给
  `Φ(−40) = 0.0` / `Φ(40) = 1.0`——合法边界值（截断误差 < 1e-300），
  允许保留（不是 NaN，不违反严格序列化）。

---

## §4 单位一致性契约（授权 §5）

### §4.1 三条单位规则

1. **声明制**：每个携带 Sharpe 语义的输入（`observed_sharpe`、
   `expected_max_sharpe`）必须声明 `frequency ∈ {"per_bar", "annualized"}`；
   `annualized` 时**必须**同时提供有限正的 `annualization_factor`，
   否则 `FAILED + ANNUALIZATION_MISMATCH`（fail-closed，禁止默认）。
2. **统一到逐 bar**：一切计算前，`SR_bar = SR_ann / √AF`。
   σ(SR)、SR*、z 全部在逐 bar 口径下计算；**禁止**「观察值年化 +
   SE 逐 bar」或任何未声明混用（这正是 deflated_sharpe 包的翻车点，
   见 §12）。
3. **换算律显式化**：`SR_ann = SR_bar·√AF` 与
   `SE(SR_ann) = √AF·SE(SR_bar)`（估计量线性变换的精确缩放）。
   注意：把年化 SR **直接代入** Mertens 公式得到的并不是 √AF·σ_bar
   （公式含一次项 `−γ3·SR`，非齐次）——这是单位陷阱的数学根源，
   本实现通过「先归一到逐 bar」结构性规避。

### §4.2 `return_frequency` 与 `sample_size` 的角色

- `return_frequency`（如 `"1h"`）：**信息性**输入，进输出回显与审计，
  不参与计算（权威 AF 由 `annualization_factor` 显式携带，来源
  `resolve_annualization(timeframe)`）。
- `sample_size` T：恒为 **bar 数**，无频率歧义。

### §4.3 频率不变性（可测定理）

```
DSR(SR_ann, frequency="annualized", AF) ≡ DSR(SR_ann/√AF, frequency="per_bar")
```

**精确相等**（同一内部路径），测试断言 `==` 到 1e-15。反向演示
（负向测试）：把年化 SR 直接喂给 σ 公式（模拟单位混用）得到的
数值与正确值不同且差异显著——作为 §12 负向对照与单元测试的
「陷阱演示」案例固化。

---

## §5 输入契约（授权 §7）

### §5.1 字段结构

每个输入是一个 `DSRField`：`{value, status, reason, source, **meta}`。
`status ≠ COMPLETED` 的输入 → DSR 立即失败并**传播该 reason**
（不猜、不修、不降级继续）。

| 输入 | 类型/取值域 | 必填 meta | 规范 source 示例 |
|---|---|---|---|
| `observed_sharpe` | 有限 float | `frequency` | `metrics.sharpe(segment=IS_Train)` |
| `trial_count` | int ∈ [1, 1e9] | — | `trial_ledger:experiments/trial_ledger.tsv#EXP-xxx(executed_trials=512)` |
| `sample_size` | int ≥ 2 | — | `metrics.sharpe(n_observations=8760)` |
| `skewness` | 有限 float | `estimator ∈ {population, adjusted}` | `dsr.population_moments(returns).g1` |
| `kurtosis` | 有限 float，**原始口径** | `estimator ∈ {population, adjusted}` | `dsr.population_moments(returns).g4` |
| `annualization_factor` | 有限 float > 0 | — | `contracts.resolve_annualization("1h").factor` |
| `return_frequency` | 字符串 | — | `"1h"`（信息性） |
| `expected_max_sharpe` | 有限 float（**可选**） | `frequency` | `derived`（缺省派生）或外部来源 |

### §5.2 校验规则（全部 fail-closed）

- 非数值 / NaN / ±inf → `FAILED + INVALID_INPUT`（数值容器本身非有限）
  或 `NON_FINITE_INPUT`（值是 float 但非有限）——按「类型错误」vs
  「值非有限」区分；
- `frequency="annualized"` 而 AF 缺失/非正/非有限 → `ANNUALIZATION_MISMATCH`；
- `estimator` 不在受控集合 / 峰度声明 `excess` → `INVALID_INPUT`；
- `trial_count` 缺失或 `TRIAL_COUNT_NOT_CREDIBLE` → `NOT_PERFORMED`
  （value=null；这是**诚实未算**，不是程序失败）；
- 任何输入 `status` 非 COMPLETED → 传播其 reason，DSR 不计算。

### §5.3 trial_count 的读取函数（唯一 IO 点）

`dsr.trial_count_from_ledger(ledger_path, experiment_id) -> DSRField`：
读 `TrialLedger.counts()`；账本缺失/空/无该实验行/N=0 →
`NOT_PERFORMED + TRIAL_COUNT_NOT_CREDIBLE`，`source` 记录实况
（如 `trial_ledger:<path>(missing)`）。**核心计算函数
`deflated_sharpe_ratio()` 保持纯函数**（无 IO、无全局状态，与
metrics.py 同纪律）；该读取函数仅供编排层调用。

---

## §6 输出契约（授权 §9）

### §6.1 结构（契约 §5.3 指标超集 + §9 专有键）

```json
{
  "value": <float|null>,            // 概率 ∈ [0,1]；失败为 null
  "status": "COMPLETED|WARNING|NOT_PERFORMED|FAILED|...",
  "reason": <ReasonCode|null>,
  "unit": "probability",
  "method_version": "dsr@DSR-1.0.0",
  "n_observations": <T>,
  "ratification": "RATIFIED",
  "method": "BLP2014-DSR",          // §9 要求的 method
  "formula": "Φ((SR_obs − SR*)/σ(SR))",
  "source": "Bailey & López de Prado (2014), JPM 40(5); PSR: B&LP (2012), JOR 15(2); SE: Mertens (2002)",
  "inputs": { ...全部输入的回显（含换算后的逐 bar 值与换算记录）... },
  "intermediate": {
    "sr_per_bar": ..., "se_sharpe_per_bar": ...,
    "e_max_z": ..., "expected_max_sharpe_per_bar": ..., "z_score": ...,
    "se_sharpe_annualized": ...
  },
  "known_approximations": [ ...命中的近似条目（§2.2 各组件"已知近似"的机器可读标记）... ]
}
```

- `value` 携带数值 ⟺ `status ∈ {COMPLETED, WARNING}`（不变式与
  `schema.validate_metric_result` I1–I8 完全一致，DSR 结果**必须通过**
  该校验）；
- **z_score 只进 intermediate，绝不进 value**；
- `ratification = RATIFIED`：口径经《Phase 2 DSR Prerequisite Authorization》
  明示批准（source 字段同时引用授权）；
- 序列化一律 `schema.dumps_strict`（`allow_nan=False`）。

### §6.2 状态→reason 映射表（受控、可枚举）

| status | reason | 触发 |
|---|---|---|
| COMPLETED | null | 一切合法且 T ≥ 20 |
| WARNING | DSR_SMALL_SAMPLE | 合法但 2 ≤ T < 20（保留数值） |
| NOT_PERFORMED | TRIAL_COUNT_NOT_CREDIBLE | 无可信 N（§7.3） |
| NOT_PERFORMED | *（上游输入的 reason 传播）* | 任一输入 status ≠ COMPLETED |
| INSUFFICIENT_DATA | INSUFFICIENT_OBSERVATIONS | T < 2 |
| FAILED | INVALID_INPUT | 非法类型/口径/退化被开方数；**年化缺 AF / 单位混用亦归此码**，另在 extra 置 `annualization_mismatch=true` + detail（I4 限制 FAILED 的 reason ∈ 受控失败码集合，`ANNUALIZATION_MISMATCH` 在既有代码中配 WARNING 保留数值使用，语义不同，不得挪用） |
| FAILED | NON_FINITE_INPUT | 数值输入非有限 |
| FAILED | COMPUTATION_ERROR | 兜底（意外算术异常） |

新增理由码 2 个：`TRIAL_COUNT_NOT_CREDIBLE`、`DSR_SMALL_SAMPLE`
（登记进 `status.ReasonCode`，受控词汇表 36→38；
`tests/unit/test_reason_code_coverage.py` 的总数断言同步更新并在审计中声明
——该测试的语义正是「词汇表变动必须显式复核」）。
两者均为可达码（dsr.py 有产生点 + 测试有触发用例）。
`DSR_SMALL_SAMPLE` **不**加入 `ADVISORY_REASONS`：小样本警示应当
升级段级状态（这是数据质量警示，非「未批准的约定」）——与
MAR/TURNOVER 的咨询性不同类，显式区别记录在案。

---

## §7 假设（有限样本 / 独立性 / 分布）

1. **收益 i.i.d.（或短程相依）**：σ(SR) 推导基于 i.i.d.；序列相关会
   使真实 SE 更大 → DSR 偏乐观。当前不实现自相关修正
   （[BLP2012] 有扩展式；列为 Phase 2 可选增强，**本次不做**，§13）。
2. **SR 估计量渐近正态**（CLT）：小样本退化 → T<20 WARNING。
3. **试验间独立同分布**：E[max Z_N] 的 EVT 近似假设 N 次尝试的 SR
   标准分为 i.i.d. N(0,1)。真实搜索中试验相关（共享数据）会**降低**
   有效 N；本实现按名义 N 计算（文献默认），该偏差记入
   `known_approximations`。
4. **plug-in 矩**：γ3/γ4 的估计误差不传播（§2.2 组件 C）。
5. **V[SR_n] ≈ σ²(SR_obs)**（派生路径，§2.2 组件 E）。
6. **基准语义**：DSR 检验的是 `SR_true > SR*`，SR* 是 N 次尝试期望
   最好成绩；不是 `SR_true > 0`（那是 N=1 特例）。

---

## §8 边界情况与失败路径（授权 §10）

| # | 场景 | 期望 |
|---|---|---|
| E1 | N=1 | E[max Z]=0 → SR*=0 → DSR=PSR(0)=Φ(SR/σ)（解析锚点） |
| E2 | N ∈ {2,10,100,1000} | SR* 随 N **严格递增**（§8 反例测试：递增失败=bug） |
| E3 | SR=0, N≥2 | DSR = Φ(−E[max Z]) < 0.5（零观察 SR + 多重检验 ⇒ 低于对半） |
| E4 | T=1 | INSUFFICIENT_DATA + INSUFFICIENT_OBSERVATIONS |
| E5 | T ∈ [2,20) | WARNING + DSR_SMALL_SAMPLE，**保留数值** |
| E6 | T → 大（如 10⁵） | σ→0 ⇒ DSR→1（SR>0 时）；单调性测试 |
| E7 | γ3 ∈ {−2,−1,0,+1,+2} | 正偏度+正SR ⇒ σ↓ ⇒ DSR↑；负偏 ⇒ 反向 |
| E8 | γ4 ∈ {3,5,10,30} | γ4↑ ⇒ σ↑ ⇒ DSR↓（SR>SR* 时） |
| E9 | SR_ann ∈ {0,0.5,1,1.5,3,10,50}（AF=8760） | 全部有限概率，无 NaN/inf |
| E10 | 输入含 NaN/±inf | value=null + FAILED + NON_FINITE_INPUT |
| E11 | 输入类型错（str/None 容器） | value=null + FAILED + INVALID_INPUT |
| E12 | 零方差（σ 上游 ZERO_VOLATILITY） | 不进入 DSR（上游已失败）；直接喂 γ3=γ4=0 且 σ 退化 → 被开方数≤0 → FAILED |
| E13 | 被开方数 < 0（病态输入组合） | FAILED + INVALID_INPUT |
| E14 | annualized 无 AF / AF≤0 / AF 非有限 | FAILED + INVALID_INPUT（extra: `annualization_mismatch=true`；I4 约束下不使用 ANNUALIZATION_MISMATCH 作为 FAILED 码，见 §6.2 修订） |
| E15 | 峰度误传超额口径 | FAILED + INVALID_INPUT（不猜 +3） |
| E16 | N=0 / N<0 / N 非整数 / N>10⁹ | INVALID_INPUT（N=0 且有 SR_obs 是矛盾输入） |
| E17 | 账本缺失/空/无该实验 | NOT_PERFORMED + TRIAL_COUNT_NOT_CREDIBLE |
| E18 | 外部提供 expected_max_sharpe | 声明频率换算后使用；非有限 → FAILED |
| E19 | N → 10⁹（上界附近） | Φ⁻¹ 数值稳定（1−1/N=0.999999999），DSR 有限 |
| E20 | z 极端（SR 远超 SR*，如 z>40） | value=1.0（合法截断），有限、非 NaN |

**序列化**：所有边界输出经 `dumps_strict(allow_nan=False)` round-trip
测试——任何 NaN/Infinity 逃逸 = 测试失败。

---

## §9 独立参考实现与对账方案（授权 §11）

### §9.1 参考实现（`tests/reference/dsr_reference.py`）

**独立数值件，与生产实现零共享代码**（不用 `math.erf`、不用 Acklam）：

- `Φ_ref(x)`：Gauss–Legendre 积分 `∫₀ˣ φ(t)dt`（128 节点，
  |x|≤10 区间绝对误差 < 1e-14；|x|>10 截断误差 < 1e-22）+
  对称律 `Φ(−x)=1−Φ(x)`；
- `Φ⁻¹_ref(p)`：对 `Φ_ref` 的**二分法**（200 次迭代 → 区间宽 2⁻²⁰⁰，
  实际精度受 Φ_ref 精度约束 ~1e-13）；
- `E_maxZ_ref(N)`：**精确**阶统计量积分
  `∫ x·N·φ(x)·Φ_ref(x)^{N−1} dx`（[−10, 10] 上 Gauss–Legendre 512 节点）；
- `dsr_ref_closed(...)`：与生产**同一条闭式公式**，但全部数值件用
  Φ_ref / Φ⁻¹_ref（对账路径 B）；
- `dsr_ref_exact_emax(...)`：SR* 用精确 E_maxZ_ref（公式级近似分析路径 C）。

### §9.2 对账矩阵与容差

| 路径 | 比较 | 容差（abs/rel 取较宽者） |
|---|---|---|
| A vs B | 生产 DSR vs 参考闭式 DSR | **1e-9**（同一公式、独立数值件；超差=实现 bug） |
| B vs C | 参考闭式 vs 参考精确 E[max] | 记录偏差；**通过性判据**=§2.2 组件 D 表（N=2≤8%、N≥10≤3%、N≥100≤1%，趋势收窄） |
| 锚点 | E_maxZ_ref(2) vs 1/√π | **1e-6** |
| 锚点 | E_maxZ_ref(1) vs 0 | 精确 |
| 锚点 | Φ_ref(0)/Φ_ref(1.959964)/Φ_ref(−1.644854) | vs 0.5 / 0.975 / 0.05，**1e-12** |

对账覆盖 §8 的 E2/E3/E7/E8/E9 边界矩阵（N×T×γ3×γ4×SR 采样 ≥ 200 组合）。

---

## §10 第三方负向对照（授权 §12）

**立场**：`deflated_sharpe` 0.1.0 = `UNTRUSTED_REFERENCE`（仅负向对照）。
已判 `DEPENDENCY_BLOCKED` 的三条实证（z 值非概率 / 单位翻转 / 不用
V[SR_n]）以**可复现测试**固化：

1. `tests/integration/test_dsr_negative_control.py`：对 SR=1.5、N=1000、
   T=2000（附正态 γ3=0/γ4=3）：
   - 断言本实现输出 ∈ [0,1] 且为概率语义；
   - 调用 `deflated_sharpe` 包同参数，记录其输出于审计（§12 案例），
     断言其**与我们的 DSR 不是同一语义**（z 量级 / 可能出 [0,1]）；
   - 断言其输出 ≠ 我们的 DSR（容差外）——证明我们没有、也不应
     包装它；
2. AST 扫描：`scripts/quantlab/evaluation/dsr.py` **不 import**
   `deflated_sharpe`（负向对照只活在测试里）；
3. 单位混用演示（§4.3 反向）：同一 SR 年化直喂 σ 公式 vs 正确逐 bar
   路径，断言显著差异——把「为什么必须声明频率」钉成回归测试。

---

## §11 与现有代码的集成（全部 additive）

| 动作 | 文件 | 性质 |
|---|---|---|
| 新增模块 | `scripts/quantlab/evaluation/dsr.py` | 纯函数 + 1 个受控 IO 读取函数 |
| 新增理由码 | `scripts/quantlab/evaluation/status.py`（ReasonCode +2） | 词汇表 additive 登记 |
| 导出 | `scripts/quantlab/evaluation/__init__.py`（import dsr + 公开名） | additive |
| 更新计数断言 | `tests/unit/test_reason_code_coverage.py`（36→38） | **唯一被修改的既有测试**，语义即「词汇表变动须显式复核」 |
| 新增测试 | `tests/unit/test_dsr_{contract,edge_cases,units,trial_count,math}.py`、`tests/integration/test_dsr_negative_control.py`、`tests/reference/dsr_reference.py`、`tests/conftest.py`（sys.path 供参考包导入） | 全部新增 |
| **不改** | `metrics.py` / `engine.py` / `walk_forward.py` / `adapters.py` / `schema.py` / `contracts.py` / `governance.py` | 零改动 |
| **不接线** | DSR **不进入** `evaluate_segment` / 段级 rollup —— 接线属 Phase 2 P6，须另行授权 | 范围纪律 |

**影响面声明**：新增 `dsr.py` 参与 `versioning.code_version_hash()` 的
内容寻址范围 ⇒ `code_version` 哈希将变化（设计内行为，先例：Phase 1.5
`contracts.py` 改动使 `803b04b4…`→`532155fc…`）。无测试钉死具体哈希
（已核实仅断言格式/确定性/范围）。审计需记录旧→新哈希并重跑 A/B
回归证明生产行为零漂移（本任务不触碰任何生产路径代码）。

**历史资产零触碰**（授权 §14）：`svgresults.tsv`、`experiments/`、`data/`、
`configs/`、策略代码——一律只读或不动；结束时逐项 sha256 复核。

---

## §12 测试计划（授权 §10/§16）

| 文件 | 覆盖 | 关键断言 |
|---|---|---|
| test_dsr_contract.py | §6 输出契约 | I1–I8 全过；value∈[0,1]；z 不在 value；inputs 回显完整；dumps_strict round-trip；E2/E10/E11/E15/E16 |
| test_dsr_edge_cases.py | §8 全表 E1–E20 | 逐行对应；严格序列化 |
| test_dsr_units.py | §4 单位 | 频率不变性精确相等；混用拒绝；AF 缺失拒绝；年化/逐 bar 双口径回显 |
| test_dsr_trial_count.py | §3.5 | 账本缺失/空/无行/N=0 → NOT_PERFORMED+TRIAL_COUNT_NOT_CREDIBLE；可信 N 正常；**绝不猜测**；未知历史 → 不算 |
| test_dsr_math.py | 解析锚点 + §8 授权项 | N=1→PSR(0)；SR* 对 N 严格递增；E[maxZ](2)≈1/√π；σ 依赖 γ3/γ4/T（正负号方向测试）；正态特例 σ²=(1+SR²/2)/(T−1)；N→∞ DSR→0（固定 SR）；z>40 → value=1.0 |
| test_dsr_reference_reconciliation.py（unit） | §9.2 对账矩阵 | A vs B ≤ 1e-9 全过；B vs C 偏差在组件 D 容差内；锚点全过 |
| test_dsr_negative_control.py（integration） | §10 | SR=1.5/N=1000/T=2000 案例固化；UNTRUSTED_REFERENCE 语义断言；不 import 扫描 |
| test_reason_code_coverage.py（更新） | 词汇表 38 | 两个新码可达且有触发用例；UNREACHABLE 集合不变（仍 5） |

**测试纪律**：PTY 吞 summary → 一律 `--junitxml` 取权威计数；
预期新增 ≥ 60 项测试；既有 **352 passed 基线不允许任何回归**。

---

## §13 明确不做（授权 §13/§15）

- Monte Carlo、参数稳定性、Regime、Stress、Concentration、Risk of Ruin
  —— 全部 `NOT_IMPLEMENTED`，不写任何占位实现；
- 自相关修正的 σ(SR)（[BLP2012] 扩展式）—— Phase 2 可选增强；
- 跨试验方差 V[SR_n] 的真实估计（需账本积累试验级 SR）—— 契约已预留
  `expected_max_sharpe` 外部输入位；
- DSR 接入段级评估 / WFO 聚合 / 任何生产链路 —— P6 范围，另行授权；
- 修改任何历史产物 / 追加任何伪研究 trial。

---

## §14 验收判据（DSR_READY / DSR_BLOCKED，授权 §18）

**`DSR_READY` 当且仅当全部成立**：
1. 本设计文档先于代码存在（本文件即证）；
2. `dsr.py` 实现且全部 §8 边界按表行为；
3. 参考实现对账 A vs B ≤ 1e-9、锚点全过、组件 D 偏差容差内；
4. 第三方负向对照案例固化且通过；
5. 全量测试（既有 352 + 新增）**0 failed**（junitxml 权威计数）；
6. A/B 回归 PASS（生产行为零漂移）；
7. 历史资产 sha256 复核零变化；
8. `code_version` 变化已记录并解释；
9. 审计报告 `reports/dsr-implementation-audit.md`（14 节）完成。

任一不成立 → `DSR_BLOCKED` + 具体阻断项。**本任务完成后立即停止**，
等待 Phase 2 下一步授权（授权 §19）。

---

## §15 实现顺序（防「先代码后公式」）

1. 本设计文档（完成即本文件）；
2. `status.py` +2 理由码 → `dsr.py`（公式按 §2.2 组件 A–F 顺序实现）；
3. `tests/reference/dsr_reference.py`（先锚点后对账）；
4. 测试套件（§12 表）；
5. 全量测试 + junitxml 计数 + A/B 回归 + 资产哈希复核；
6. 审计报告 + 判定 + 停止。
