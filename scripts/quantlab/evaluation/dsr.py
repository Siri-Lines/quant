"""Deflated Sharpe Ratio（DSR）—— **自研权威实现**（Phase 2 前置）。

设计依据：``reports/dsr-design.md``（DSR-DESIGN-1.0.0，**先于本文件存在**）。
授权：《Phase 2 DSR Prerequisite Authorization》（2026-09-23），范围仅
``DSR_PREREQUISITE``——不接线生产链路（P6 另行授权）、不实现其余 Phase 2 组件。

回答的问题（授权 §20）
--------------------------------------------------------------------
在计入「尝试了多少策略（N）」「样本量（T）」「收益分布（γ3/γ4）」
「多重检验（N 次尝试后的选择偏差）」之后，观察到的 Sharpe 有多少统计证据支持。

数学定义（Bailey & López de Prado 2014, JPM 40(5)；全部逐 bar 单位）::

    DSR = Prob[ SR_true > SR* | SR_obs, T, γ3, γ4, N ]
        = Φ( (SR_obs − SR*) / σ(SR_obs) )

    σ(SR)  = sqrt( (1 − γ3·SR + (γ4−1)/4·SR²) / (T−1) )     # Mertens 2002
    SR*    = E[max Z_N] · σ(SR)                              # 派生路径（默认）
    E[max Z_N] = (1−γ)·Φ⁻¹(1−1/N) + γ·Φ⁻¹(1−1/(N·e))         # N ≥ 2
    E[max Z_1] = 0                                           # 特判（闭式在 N=1 发散）

**DSR ∈ [0,1] 是概率**。z 分数只是中间量，绝不作为 ``value`` 输出（授权 §9）。

设计纪律（与 metrics.py 同源）
--------------------------------------------------------------------
1. **不 import vectorbt**；只用 stdlib / numpy / pandas；
2. **失败绝不静默变 NaN**：失败 = ``value=None`` + ``status`` + ``reason``；
3. **不 import deflated_sharpe**（第三方包 = ``UNTRUSTED_REFERENCE``，
   仅作测试中的负向对照，见 ``tests/integration/test_dsr_negative_control.py``）；
4. 核心计算函数 ``deflated_sharpe_ratio`` 是**纯函数**（无 IO / 无全局状态）；
   ``trial_count_from_ledger`` 是本模块**唯一 IO 函数**，仅供编排层调用；
5. 单位规则（授权 §5）：一切 Sharpe 量先换算到**逐 bar**再计算；
   年化必须显式声明 ``annualization_factor``，禁止任何未声明混用。

Trial Count（授权 §6；**D3 收紧** 2026-09-25，见协议 §3）
--------------------------------------------------------------------
N = **DSR N**，其权威定义（协议 §3.1）是

    dsr_n = COUNT(unique trial_id WHERE counts_toward_dsr_n == true)

计数单位是**唯一 ``trial_id``**——**不是** ``len(df)`` / 窗口数 / 执行次数
/ 行数 / 模拟次数（§3.3 绝对禁止）。哪些操作计入由 §2.4 的
**Trial Definition Matrix**（13 类，T-01…T-13）裁定：只有 ``T-01`` /
``T-02`` / ``T-07`` 计入；``T-03``（窗口）/``T-06``（Monte Carlo）/
``T-11``（OOS 终局）等一律不计；``T-13``（历史）为 ``UNKNOWN``。

唯一权威来源 = ``experiments/trial_ledger.tsv``（append-only TSV）。无可信 N
⇒ ``NOT_PERFORMED + TRIAL_COUNT_NOT_CREDIBLE``——**绝不猜测、绝不默认 N=1**。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Mapping

import numpy as np
import pandas as pd

from .status import MetricStatus, RatificationStatus, ReasonCode

__all__ = [
    "DSR_METHOD_VERSION",
    "EULER_MASCHERONI",
    "MAX_TRIALS",
    "DSR_MIN_SAMPLE",
    "DSR_SMALL_SAMPLE_THRESHOLD",
    "FREQ_PER_BAR",
    "FREQ_ANNUALIZED",
    "MOMENT_ESTIMATOR_POPULATION",
    "MOMENT_ESTIMATOR_ADJUSTED",
    "DSRField",
    "DSRInput",
    "make_field",
    "failed_field",
    "normal_cdf",
    "normal_ppf",
    "expected_max_z",
    "sharpe_standard_error",
    "population_moments",
    "trial_count_from_ledger",
    "deflated_sharpe_ratio",
]

# ======================================================================
# 常量（DSR-DESIGN §2.2 / §3.2 / §6.2）
# ======================================================================

#: 方法版本（独立于 METRICS-1.0.0 演进）
DSR_METHOD_VERSION: str = "DSR-1.0.0"

#: Euler–Mascheroni 常数（E[max Z_N] 闭式，[BLP2014]）
EULER_MASCHERONI: float = 0.5772156649015328606

#: 试验次数硬上界（Φ⁻¹ 尾部数值精度边界；不存在 10^9 次尝试的真实实验）
MAX_TRIALS: int = 10**9

#: σ(SR) 的硬样本下界（需 T−1 > 0）
DSR_MIN_SAMPLE: int = 2

#: 小样本警示阈值（σ(SR) 一阶展开在 T<20 相对误差常 >10%）——WARNING 保留数值
DSR_SMALL_SAMPLE_THRESHOLD: int = 20

#: Sharpe 频率声明词汇
FREQ_PER_BAR = "per_bar"
FREQ_ANNUALIZED = "annualized"
_VALID_FREQUENCIES: frozenset[str] = frozenset({FREQ_PER_BAR, FREQ_ANNUALIZED})

#: 矩估计量声明词汇（population = 文献口径；adjusted = pandas G1/G2 有偏校正）
MOMENT_ESTIMATOR_POPULATION = "population"
MOMENT_ESTIMATOR_ADJUSTED = "adjusted"
_VALID_MOMENT_ESTIMATORS: frozenset[str] = frozenset(
    {MOMENT_ESTIMATOR_POPULATION, MOMENT_ESTIMATOR_ADJUSTED}
)

_SQRT2 = math.sqrt(2.0)
_SQRT_2PI = math.sqrt(2.0 * math.pi)

#: 输出中的公式与文献标识（授权 §9 的 method / source）
_DSR_METHOD: str = "BLP2014-DSR"
_DSR_FORMULA: str = "Φ((SR_obs − SR*)/σ(SR))"
_DSR_SOURCE: str = (
    "Bailey & López de Prado (2014), JPM 40(5); "
    "PSR: Bailey & López de Prado (2012), JOR 15(2); "
    "SE: Mertens (2002); approved by Phase 2 DSR Prerequisite Authorization (2026-09-23)"
)

#: 已知近似条目（机器可读；DSR-DESIGN §2.2 各组件「已知近似」）
_APPROX_EMAX_CLOSED_FORM = "emax_blp2014_closed_form"
_APPROX_V_SRN_SE = "v_srn_approximated_by_se_squared"
_APPROX_PLUGIN_MOMENTS = "plugin_moments_error_not_propagated"
_APPROX_IID_TRIALS = "independent_trials_assumption"
_APPROX_ADJUSTED_MOMENTS = "adjusted_moment_estimators_o1_over_t"


# ======================================================================
# 数值件：Φ 与 Φ⁻¹（DSR-DESIGN §2.2 组件 F）
# ======================================================================


def normal_cdf(x: float) -> float:
    """标准正态 CDF：``Φ(x) = 0.5·erfc(−x/√2)``。

    用 ``erfc``（而非 erf）保持负尾精度；``|x|`` 极大时合法返回 0.0/1.0
    （截断误差 < 1e-300，非 NaN）。
    """
    return 0.5 * math.erfc(-float(x) / _SQRT2)


def normal_ppf(p: float) -> float:
    """标准正态分位函数 ``Φ⁻¹(p)``。

    实现：Acklam 有理近似初值 + **一次 Halley 迭代**（以 erfc 为残差），
    p ∈ (0,1) 内绝对误差 < 1e-15（与参考实现实测对账，DSR-DESIGN §9.2）。

    Raises:
        ValueError: p ∉ (0,1)（fail-closed：Φ⁻¹(0/1)=±∞，本模块绝不产出非有限值）。
    """
    p = float(p)
    if not math.isfinite(p) or p <= 0.0 or p >= 1.0:
        raise ValueError(f"normal_ppf 需要 p ∈ (0,1)，实际 {p!r}")

    # --- Acklam 有理近似（标准系数） ---
    a = (
        -3.969683028665376e01, 2.209460984245205e02, -2.759285104469687e02,
        1.383577518672690e02, -3.066479806614716e01, 2.506628277459239e00,
    )
    b = (
        -5.447609879822406e01, 1.615858368580409e02, -1.556989798598866e02,
        6.680131188771972e01, -1.328068155288572e01,
    )
    c = (
        -7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e00,
        -2.549732539343734e00, 4.374664141464968e00, 2.938163982698783e00,
    )
    d = (
        7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e00,
        3.754408661907416e00,
    )
    p_low, p_high = 0.02425, 1.0 - 0.02425

    if p < p_low:
        q = math.sqrt(-2.0 * math.log(p))
        x = (
            (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5])
            / ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0)
        )
    elif p <= p_high:
        q = p - 0.5
        r = q * q
        x = (
            (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q
            / (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1.0)
        )
    else:
        q = math.sqrt(-2.0 * math.log(1.0 - p))
        x = -(
            (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5])
            / ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0)
        )

    # --- Halley 精化（|x| <= 35 时 exp(x²/2) 不溢出；本模块 |x| <= ~6） ---
    # 残差 f = Φ(x) − p，但在**尾域**计算避免大数相消（对账实测修订）：
    # p→1 时直接算 ``Φ(x) − p`` 是两个 ~1 的数相消，噪声 ~2e-16 被
    # 1/φ(x)≈1.6e8 放大到 ~1e-8；改算 ``(1−p) − sf(x)``（两侧均为小量）。
    if abs(x) <= 35.0:
        if x >= 0.0:
            e = (1.0 - p) - 0.5 * math.erfc(x / _SQRT2)  # f = (1−p) − sf(x)
        else:
            e = 0.5 * math.erfc(-x / _SQRT2) - p  # f = Φ(x) − p（均 <= 0.5，无相消）
        u = e * _SQRT_2PI * math.exp(x * x / 2.0)  # f / φ(x)
        x = x - u / (1.0 + x * u / 2.0)
    return x


def expected_max_z(n_trials: int) -> float:
    """N 个 i.i.d. 标准正态的**期望最大值** E[max Z_N]（[BLP2014] 闭式）。

    - N = 1 → **0.0**（精确特判：闭式在 N=1 处 Φ⁻¹(0) = −∞ 发散）；
    - N ≥ 2 → ``(1−γ)·Φ⁻¹(1−1/N) + γ·Φ⁻¹(1−1/(N·e))``。

    已知近似（DSR-DESIGN §2.2 组件 D 表）：闭式 vs 精确阶统计量积分
    在 N=2 偏低 ~8%、N≥10 偏高 <2.4%、N≥100 <1%——**文献公式的性质**，
    非实现缺陷。

    Raises:
        ValueError: N ∉ [1, MAX_TRIALS] 或非整数。
    """
    if isinstance(n_trials, bool) or not isinstance(
        n_trials, (int, np.integer)
    ):
        raise ValueError(f"expected_max_z 需要整数 N，实际 {type(n_trials).__name__}")
    n = int(n_trials)
    if n < 1 or n > MAX_TRIALS:
        raise ValueError(f"expected_max_z 需要 N ∈ [1, {MAX_TRIALS}]，实际 {n}")
    if n == 1:
        return 0.0
    z1 = normal_ppf(1.0 - 1.0 / n)
    z2 = normal_ppf(1.0 - 1.0 / (n * math.e))
    return (1.0 - EULER_MASCHERONI) * z1 + EULER_MASCHERONI * z2


# ======================================================================
# σ(SR) 与总体矩（DSR-DESIGN §2.2 组件 C / §3.3 / §3.4）
# ======================================================================


def sharpe_standard_error(
    sr_per_bar: float,
    skewness: float,
    kurtosis_raw: float,
    sample_size: int,
) -> float:
    """SR 估计量的标准误（Mertens 2002 / [BLP2012]，非正态一阶修正）::

        σ(SR) = sqrt( (1 − γ3·SR + (γ4−1)/4·SR²) / (T−1) )

    - 全部量**逐 bar 口径**（单位规则见模块 docstring 第 5 条）；
    - ``kurtosis_raw`` 是**原始**四阶标准化矩（正态=3），不是超额峰度；
    - 正态收益特例：σ² = (1 + SR²/2)/(T−1)。

    Raises:
        ValueError: 输入非有限 / T < 2 / 被开方数 ≤ 0（方差估计非正 ——
            只可能来自不一致的输入组合，fail-closed 拒绝）。
    """
    sr = float(sr_per_bar)
    g3 = float(skewness)
    g4 = float(kurtosis_raw)
    if not (math.isfinite(sr) and math.isfinite(g3) and math.isfinite(g4)):
        raise ValueError("sharpe_standard_error: 输入含非有限值")
    if isinstance(sample_size, bool) or not isinstance(sample_size, (int, np.integer)):
        raise ValueError(
            f"sharpe_standard_error: sample_size 需要整数，实际 {type(sample_size).__name__}"
        )
    t = int(sample_size)
    if t < DSR_MIN_SAMPLE:
        raise ValueError(f"sharpe_standard_error: T >= {DSR_MIN_SAMPLE} 必须，实际 {t}")
    radicand = 1.0 - g3 * sr + (g4 - 1.0) / 4.0 * sr * sr
    if radicand <= 0.0:
        raise ValueError(
            "sharpe_standard_error: 被开方数 <= 0 "
            f"(radicand={radicand!r}; 输入组合不一致：SR={sr!r}, γ3={g3!r}, γ4={g4!r})"
        )
    return math.sqrt(radicand / (t - 1))


def population_moments(returns: pd.Series) -> dict[str, Any]:
    """收益序列的**总体矩**（文献口径：γ3 = m3/m2^{3/2}，γ4 = m4/m2²，ddof=0）。

    这是 DSR 输入的**规范来源**（DSR-DESIGN §3.3/§3.4）——
    与 ``metrics.skewness`` / ``metrics.kurtosis_raw``（pandas 有偏校正 G1/G2）
    是**不同估计量**；用后者时必须在 ``DSRField.meta`` 声明
    ``estimator="adjusted"``。

    Returns:
        dict: ``{"skewness": g1, "kurtosis_raw": g4, "n_observations": n,
        "second_moment": m2, "estimator": "population"}``。

    Raises:
        ValueError: 输入非数值 / 含 ±inf / 非空观测 < 4 / 零方差
            （零方差的 Sharpe 应在上游因 ``ZERO_VOLATILITY`` 失败）。
    """
    s = pd.to_numeric(pd.Series(returns), errors="coerce").dropna()
    arr = s.to_numpy(dtype="float64")
    if arr.size and bool(np.isinf(arr).any()):
        raise ValueError("population_moments: 收益含 ±inf")
    n = int(arr.size)
    if n < 4:
        raise ValueError(f"population_moments: 至少 4 个非空观测（峰度），实际 {n}")
    centered = arr - arr.mean()
    m2 = float(np.mean(centered**2))
    if m2 <= 0.0:
        raise ValueError("population_moments: 零方差（上游 Sharpe 应已失败于 ZERO_VOLATILITY）")
    m3 = float(np.mean(centered**3))
    m4 = float(np.mean(centered**4))
    return {
        "skewness": m3 / m2**1.5,
        "kurtosis_raw": m4 / m2**2,
        "n_observations": n,
        "second_moment": m2,
        "estimator": MOMENT_ESTIMATOR_POPULATION,
    }


# ======================================================================
# 输入契约（DSR-DESIGN §5；授权 §7：每个输入携带 value/status/reason/source）
# ======================================================================


@dataclass(frozen=True)
class DSRField:
    """单个 DSR 输入：``{value, status, reason, source, meta}``。

    ``status != COMPLETED`` 的字段会让 DSR 立即失败并**传播该 reason**
    （不猜、不修、不降级继续）。
    """

    value: Any
    status: str = MetricStatus.COMPLETED.value
    reason: str | None = None
    source: str = ""
    meta: Mapping[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "value": self.value,
            "status": self.status,
            "reason": self.reason,
            "source": self.source,
            **dict(self.meta),
        }


def make_field(value: Any, source: str, **meta: Any) -> DSRField:
    """构造 COMPLETED 输入字段。"""
    return DSRField(value=value, status=MetricStatus.COMPLETED.value, reason=None, source=source, meta=meta)


def failed_field(
    reason: str | ReasonCode,
    source: str,
    status: str | MetricStatus = MetricStatus.NOT_PERFORMED,
    **meta: Any,
) -> DSRField:
    """构造失败/不可用输入字段（value=None）。"""
    rc = reason.value if isinstance(reason, ReasonCode) else str(reason)
    st = status.value if isinstance(status, MetricStatus) else str(status)
    return DSRField(value=None, status=st, reason=rc, source=source, meta=meta)


#: 固定校验顺序（确定性：第一个失败者胜出；DSR-DESIGN §5.2）
_FIELD_ORDER: tuple[str, ...] = (
    "observed_sharpe",
    "trial_count",
    "sample_size",
    "skewness",
    "kurtosis",
    "annualization_factor",
    "return_frequency",
    "expected_max_sharpe",
)


@dataclass(frozen=True)
class DSRInput:
    """DSR 输入契约（DSR-DESIGN §5.1）。

    必填：``observed_sharpe``（meta: frequency）、``trial_count``、
    ``sample_size``、``skewness`` / ``kurtosis``（meta: estimator）、
    ``return_frequency``（信息性）。
    可选：``annualization_factor``（任一 frequency="annualized" 时**必填**）、
    ``expected_max_sharpe``（缺省走派生路径；提供时 meta: frequency）。
    """

    observed_sharpe: DSRField
    trial_count: DSRField
    sample_size: DSRField
    skewness: DSRField
    kurtosis: DSRField
    return_frequency: DSRField
    annualization_factor: DSRField | None = None
    expected_max_sharpe: DSRField | None = None

    def fields_in_order(self) -> list[tuple[str, DSRField | None]]:
        vals: dict[str, DSRField | None] = {
            "observed_sharpe": self.observed_sharpe,
            "trial_count": self.trial_count,
            "sample_size": self.sample_size,
            "skewness": self.skewness,
            "kurtosis": self.kurtosis,
            "annualization_factor": self.annualization_factor,
            "return_frequency": self.return_frequency,
            "expected_max_sharpe": self.expected_max_sharpe,
        }
        return [(k, vals[k]) for k in _FIELD_ORDER]

    def inputs_echo(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for name, f in self.fields_in_order():
            out[name] = f.to_dict() if f is not None else None
        return out


# ======================================================================
# Trial Count 的唯一权威来源（DSR-DESIGN §3.5 / §5.3；授权 §6）
# ======================================================================


def trial_count_from_ledger(
    ledger_path: str,
    experiment_id: str,
) -> DSRField:
    """从 ``experiments/trial_ledger.tsv`` 读取 **DSR N**（**本模块唯一 IO 函数**）。

    D3 / 协议 §3.1：**N 的权威定义**是

        dsr_n = COUNT(unique trial_id WHERE counts_toward_dsr_n == true)

    计数单位是**唯一 ``trial_id``**，**不是** ``len(df)`` / 窗口数 / 执行次数
    / 行数 / 模拟次数（§3.3 列为绝对禁止）。

    读取路径（``trials.dsr_n_from_ledger``）负责去重；本函数只做「有没有可信 N」
    的判定与字段包装：

    - 账本存在且有 ``dsr_n >= 1`` → ``make_field(dsr_n)``，meta 里带五计数
      （execution / trial / unique_parameter / selection_opportunity / dsr_n），
      让人能看清这个数字由哪几类操作构成；
    - 账本缺失 / 空 / N=0（与存在 SR_obs 矛盾）/ 读取异常 →
      ``NOT_PERFORMED + TRIAL_COUNT_NOT_CREDIBLE``，source 记录实况。

    **绝不猜测 N、绝不默认 N=1**（授权 §6 最重要原则）。
    """
    # 局部导入：保持 dsr 顶层导入轻量，并避免包初始化期的潜在循环
    from ..trials import dsr_n_from_ledger

    try:
        info = dsr_n_from_ledger(ledger_path)
        if info.get("dsr_n_status") != "COMPUTED":
            return failed_field(
                ReasonCode.TRIAL_COUNT_NOT_CREDIBLE,
                f"trial_ledger:{ledger_path}(missing)",
                MetricStatus.NOT_PERFORMED,
            )
        n = info.get("dsr_n")
        if not isinstance(n, (int, np.integer)) or int(n) < 1:
            return failed_field(
                ReasonCode.TRIAL_COUNT_NOT_CREDIBLE,
                f"trial_ledger:{ledger_path}#{experiment_id}(dsr_n=0)",
                MetricStatus.NOT_PERFORMED,
                execution_count=info.get("execution_count"),
                trial_count=info.get("trial_count"),
            )
        # 归属校验：该实验自己必须贡献了至少一个计入 N 的唯一 trial_id。
        # （DSR N 是**全局**选择空间的大小，但「这个 experiment 有没有资格谈
        #  多重检验」取决于它是否真的产生过选择机会 —— 无则不可信。）
        exp_trials = _experiment_dsr_trial_ids(str(ledger_path), experiment_id)
        if exp_trials is None:
            return failed_field(
                ReasonCode.TRIAL_COUNT_NOT_CREDIBLE,
                f"trial_ledger:{ledger_path}#{experiment_id}(read_error)",
                MetricStatus.NOT_PERFORMED,
            )
        if not exp_trials:
            return failed_field(
                ReasonCode.TRIAL_COUNT_NOT_CREDIBLE,
                f"trial_ledger:{ledger_path}#{experiment_id}(no_counting_trials)",
                MetricStatus.NOT_PERFORMED,
                global_dsr_n=int(n),
            )
        return make_field(
            int(n),
            (
                f"trial_ledger:{ledger_path}#{experiment_id}"
                f"(dsr_n={int(n)}; unique trial_id where counts_toward_dsr_n==true; "
                f"experiment contributes {len(exp_trials)})"
            ),
            execution_count=info.get("execution_count"),
            trial_count=info.get("trial_count"),
            unique_parameter_count=info.get("unique_parameter_count"),
            selection_opportunity_count=info.get("selection_opportunity_count"),
            counts_toward_dsr_n_true_rows=info.get("counts_toward_dsr_n_true_rows"),
            counts_toward_dsr_n_unknown_rows=info.get("counts_toward_dsr_n_unknown_rows"),
            historical_dsr_n=info.get("historical_dsr_n"),
            definition=info.get("dsr_n_definition"),
            definition_version=info.get("dsr_n_definition_version"),
            forbidden_n_sources=list(info.get("forbidden_n_sources_note") or []),
        )
    except Exception as exc:  # 读取异常同样不可信 —— 诚实失败
        return failed_field(
            ReasonCode.TRIAL_COUNT_NOT_CREDIBLE,
            f"trial_ledger:{ledger_path}(read_error:{type(exc).__name__})",
            MetricStatus.NOT_PERFORMED,
        )


def _experiment_dsr_trial_ids(ledger_path: str, experiment_id: str) -> set[str] | None:
    """该 experiment 贡献的、计入 N 的**唯一 trial_id** 集合（读失败 -> None）。

    这是「DSR N 是全局量，但归属必须是局部的」的实现：N 取全局唯一
    ``trial_id`` 数，而「这个 experiment 可否谈多重检验」看它自己是否
    产生过计入 N 的 trial。
    """
    try:
        from ..trials import TrialLedger, _truthy  # noqa: PLC2701 (内部工具复用)

        df = TrialLedger(ledger_path).load()
        if df.empty:
            return set()
        sub = df[df["experiment_id"].astype(str) == str(experiment_id)]
        if sub.empty:
            return set()
        if "counts_toward_dsr_n" not in sub.columns:
            return set()
        mask = _truthy(sub["counts_toward_dsr_n"])
        ids = set(sub.loc[mask, "trial_id"].astype(str)) - {"", "nan", "None"}
        return ids
    except Exception:
        return None


# ======================================================================
# 主计算（DSR-DESIGN §2.2 组件 A/B/E；授权 §9 输出契约）
# ======================================================================


class _Invalid(Exception):
    """内部校验异常：携带 (reason, detail)，由主函数映射为失败契约。"""

    def __init__(self, reason: ReasonCode, detail: str) -> None:
        super().__init__(detail)
        self.reason = reason
        self.detail = detail


def _as_finite_float(value: Any, name: str) -> float:
    """数值容器的 fail-closed 解析（拒绝 bool / 非数值 / 非有限）。"""
    if isinstance(value, bool) or not isinstance(
        value, (int, float, np.integer, np.floating)
    ):
        raise _Invalid(
            ReasonCode.INVALID_INPUT,
            f"{name}: 需要数值，实际 {type(value).__name__}={value!r}",
        )
    v = float(value)
    if not math.isfinite(v):
        raise _Invalid(
            ReasonCode.NON_FINITE_INPUT, f"{name}: 非有限值 {value!r}"
        )
    return v


def _as_int(value: Any, name: str, minimum: int, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(
        value, (int, float, np.integer, np.floating)
    ):
        raise _Invalid(
            ReasonCode.INVALID_INPUT,
            f"{name}: 需要整数，实际 {type(value).__name__}={value!r}",
        )
    v = float(value)
    if not math.isfinite(v) or v != int(v):
        raise _Invalid(ReasonCode.INVALID_INPUT, f"{name}: 非整数值 {value!r}")
    iv = int(v)
    if iv < minimum or iv > maximum:
        raise _Invalid(
            ReasonCode.INVALID_INPUT,
            f"{name}: 越界 {iv}（要求 [{minimum}, {maximum}]）",
        )
    return iv


def _frequency_of(f: DSRField, name: str) -> str:
    freq = f.meta.get("frequency") if f.meta else None
    if freq not in _VALID_FREQUENCIES:
        raise _Invalid(
            ReasonCode.INVALID_INPUT,
            f"{name}.meta.frequency 必须声明 ∈ {sorted(_VALID_FREQUENCIES)}，"
            f"实际 {freq!r}（单位声明制，DSR-DESIGN §4.1）",
        )
    return str(freq)


def _resolve_annualization_factor(inp: DSRInput, needed: bool) -> float | None:
    """解析 AF：``needed``（存在年化声明）时必填且有限正；否则可选校验。

    非有限 / 非正 AF 都归入**年化口径错误**（ANNUALIZATION_MISMATCH →
    输出层映射 INVALID_INPUT + ``annualization_mismatch`` 标记），
    而非一般非有限输入 —— AF 是单位声明的组成部分。
    """
    f = inp.annualization_factor
    if f is None:
        if needed:
            raise _Invalid(
                ReasonCode.ANNUALIZATION_MISMATCH,
                "frequency=annualized 但未提供 annualization_factor（fail-closed，禁止默认）",
            )
        return None
    raw = f.value
    if isinstance(raw, bool) or not isinstance(
        raw, (int, float, np.integer, np.floating)
    ):
        raise _Invalid(
            ReasonCode.INVALID_INPUT,
            f"annualization_factor: 需要数值，实际 {type(raw).__name__}={raw!r}",
        )
    af = float(raw)
    if not math.isfinite(af) or af <= 0.0:
        raise _Invalid(
            ReasonCode.ANNUALIZATION_MISMATCH,
            f"annualization_factor 必须为有限正数，实际 {raw!r}",
        )
    return af


def _to_per_bar(sr: float, freq: str, af: float | None) -> float:
    """唯一合法的年化→逐 bar 换算通道：``SR_bar = SR_ann / √AF``。"""
    if freq == FREQ_PER_BAR:
        return sr
    if af is None:
        raise _Invalid(
            ReasonCode.ANNUALIZATION_MISMATCH,
            "annualized 声明缺少 annualization_factor",
        )
    return sr / math.sqrt(af)


def _dsr_na(
    status: str,
    reason: str | None,
    inp: DSRInput,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """失败构造：value=None + status + reason + inputs 回显（不变式与契约一致）。"""
    out: dict[str, Any] = {
        "value": None,
        "status": status,
        "reason": reason if reason else ReasonCode.COMPUTATION_ERROR.value,
        "unit": "probability",
        "method_version": f"dsr@{DSR_METHOD_VERSION}",
        "n_observations": None,
        "ratification": RatificationStatus.RATIFIED.value,
        "method": _DSR_METHOD,
        "formula": _DSR_FORMULA,
        "source": _DSR_SOURCE,
        "inputs": inp.inputs_echo(),
        "intermediate": None,
        "known_approximations": None,
    }
    if extra:
        out.update(extra)
    return out


def deflated_sharpe_ratio(inp: DSRInput) -> dict[str, Any]:
    """**纯函数**主计算（授权 §9 输出契约；不变式兼容 schema.validate_metric_result）。

    校验顺序固定（``_FIELD_ORDER``，第一个失败者胜出，确定性可审计）：
    先传播任何 ``status != COMPLETED`` 的输入，再逐项校验数值/口径/单位，
    最后计算。**任何失败都绝不产出数值，绝不产出 NaN/±inf。**
    """
    # ---- 0) 传播非 COMPLETED 输入（不猜、不修、不降级继续） ----
    for name, f in inp.fields_in_order():
        if f is None:
            continue
        if f.status != MetricStatus.COMPLETED.value:
            st = f.status if f.status in {s.value for s in MetricStatus} else MetricStatus.FAILED.value
            rc = f.reason if f.reason else ReasonCode.COMPUTATION_ERROR.value
            return _dsr_na(st, rc, inp, {"failed_input": name})
    # 必填字段缺失检查（dataclass 必填项由类型系统保证；可选字段的缺省语义如下）

    try:
        # ---- 1) observed_sharpe + 频率声明 ----
        sr_raw = _as_finite_float(inp.observed_sharpe.value, "observed_sharpe")
        sr_freq = _frequency_of(inp.observed_sharpe, "observed_sharpe")
        emr: DSRField | None = inp.expected_max_sharpe
        emr_freq: str | None = None
        if emr is not None:
            emr_freq = _frequency_of(emr, "expected_max_sharpe")
        af_needed = sr_freq == FREQ_ANNUALIZED or (
            emr_freq == FREQ_ANNUALIZED
        )
        af = _resolve_annualization_factor(inp, af_needed)

        # ---- 2) trial_count（授权 §6） ----
        n_trials = _as_int(inp.trial_count.value, "trial_count", 1, MAX_TRIALS)

        # ---- 3) sample_size ----
        t_raw = inp.sample_size.value
        if isinstance(t_raw, bool) or not isinstance(
            t_raw, (int, float, np.integer, np.floating)
        ):
            raise _Invalid(
                ReasonCode.INVALID_INPUT,
                f"sample_size: 需要整数，实际 {type(t_raw).__name__}={t_raw!r}",
            )
        t_f = float(t_raw)
        if not math.isfinite(t_f) or t_f != int(t_f):
            raise _Invalid(ReasonCode.INVALID_INPUT, f"sample_size: 非整数值 {t_raw!r}")
        t = int(t_f)
        if t < DSR_MIN_SAMPLE:
            return _dsr_na(
                MetricStatus.INSUFFICIENT_DATA.value,
                ReasonCode.INSUFFICIENT_OBSERVATIONS.value,
                inp,
                {"failed_input": "sample_size", "detail": f"T={t} < {DSR_MIN_SAMPLE}"},
            )

        # ---- 4) 偏度 / 峰度（口径声明） ----
        g3 = _as_finite_float(inp.skewness.value, "skewness")
        g4 = _as_finite_float(inp.kurtosis.value, "kurtosis")
        g3_est = (inp.skewness.meta or {}).get("estimator")
        g4_est = (inp.kurtosis.meta or {}).get("estimator")
        for est_name, est in (("skewness", g3_est), ("kurtosis", g4_est)):
            if est not in _VALID_MOMENT_ESTIMATORS:
                raise _Invalid(
                    ReasonCode.INVALID_INPUT,
                    f"{est_name}.meta.estimator ∈ {sorted(_VALID_MOMENT_ESTIMATORS)} "
                    f"必须声明（excess 峰度拒绝——不猜测 +3），实际 {est!r}",
                )
        # ---- 5) return_frequency（信息性，但必须是字符串） ----
        rf = inp.return_frequency.value
        if not isinstance(rf, str) or not rf:
            raise _Invalid(
                ReasonCode.INVALID_INPUT,
                f"return_frequency: 需要非空字符串，实际 {type(rf).__name__}={rf!r}",
            )

        # ---- 6) 统一到逐 bar（单位规则；DSR-DESIGN §4） ----
        sr_bar = _to_per_bar(sr_raw, sr_freq, af)
        emr_bar: float | None = None
        if emr is not None:
            emr_bar = _to_per_bar(
                _as_finite_float(emr.value, "expected_max_sharpe"),
                str(emr_freq),
                af,
            )

        # ---- 7) 计算（组件 A–F 顺序） ----
        try:
            se_bar = sharpe_standard_error(sr_bar, g3, g4, t)
        except ValueError as exc:
            # 被开方数 <= 0 等退化 → 精确映射 INVALID_INPUT（不落 COMPUTATION_ERROR 兜底）
            raise _Invalid(ReasonCode.INVALID_INPUT, str(exc)) from exc
        e_max_z = expected_max_z(n_trials)
        approximations = [
            _APPROX_EMAX_CLOSED_FORM,
            _APPROX_PLUGIN_MOMENTS,
            _APPROX_IID_TRIALS,
        ]
        if g3_est == MOMENT_ESTIMATOR_ADJUSTED or g4_est == MOMENT_ESTIMATOR_ADJUSTED:
            approximations.append(_APPROX_ADJUSTED_MOMENTS)
        if emr_bar is None:
            # 派生路径（默认）：V[SR_n] ≈ σ²(SR_obs)（DSR-DESIGN §2.2 组件 E）
            emr_bar = e_max_z * se_bar
            approximations.append(_APPROX_V_SRN_SE)
            emr_source = "derived: E[max Z_N]·σ(SR_obs)"
        else:
            emr_source = str(emr.source) or "external"
        z_score = (sr_bar - emr_bar) / se_bar
        value = normal_cdf(z_score)
        # Φ 合法返回 0.0/1.0（截断）；防御性夹取仅容忍浮点噪声
        if value < 0.0:
            value = 0.0
        elif value > 1.0:
            value = 1.0
        if not math.isfinite(value):  # pragma: no cover —— 理论不可达，fail-closed
            return _dsr_na(
                MetricStatus.FAILED.value,
                ReasonCode.COMPUTATION_ERROR.value,
                inp,
                {"detail": "DSR 结果非有限（不可达分支）"},
            )

        # ---- 8) 状态（小样本 WARNING 保留数值） ----
        if t < DSR_SMALL_SAMPLE_THRESHOLD:
            status = MetricStatus.WARNING.value
            reason: str | None = ReasonCode.DSR_SMALL_SAMPLE.value
        else:
            status = MetricStatus.COMPLETED.value
            reason = None

        inputs = inp.inputs_echo()
        inputs["conversions"] = {
            "observed_sharpe_per_bar": sr_bar,
            "observed_sharpe_frequency": sr_freq,
            "expected_max_sharpe_per_bar": emr_bar,
            "annualization_factor": af,
            "rule": "SR_bar = SR_ann / √AF；SE(SR_ann) = √AF·SE(SR_bar)（估计量线性缩放）",
        }
        intermediate = {
            "sr_per_bar": sr_bar,
            "se_sharpe_per_bar": se_bar,
            "se_sharpe_annualized": (math.sqrt(af) * se_bar) if af else None,
            "e_max_z": e_max_z,
            "expected_max_sharpe_per_bar": emr_bar,
            "expected_max_sharpe_source": emr_source,
            "z_score": z_score,  # 中间量：**不是 DSR**（授权 §9）
        }
        return {
            "value": value,
            "status": status,
            "reason": reason,
            "unit": "probability",
            "method_version": f"dsr@{DSR_METHOD_VERSION}",
            "n_observations": t,
            "ratification": RatificationStatus.RATIFIED.value,
            "method": _DSR_METHOD,
            "formula": _DSR_FORMULA,
            "source": _DSR_SOURCE,
            "inputs": inputs,
            "intermediate": intermediate,
            "known_approximations": approximations,
        }

    except _Invalid as exc:
        # FAILED 的 reason 受 I4 约束：ANNUALIZATION_MISMATCH 细节进 extra（设计修订 §6.2）
        reason = (
            ReasonCode.INVALID_INPUT.value
            if exc.reason is ReasonCode.ANNUALIZATION_MISMATCH
            else exc.reason.value
        )
        extra: dict[str, Any] = {"detail": exc.detail}
        if exc.reason is ReasonCode.ANNUALIZATION_MISMATCH:
            extra["annualization_mismatch"] = True
        return _dsr_na(MetricStatus.FAILED.value, reason, inp, extra)
    except Exception as exc:  # 兜底：意外算术异常（永不静默）
        return _dsr_na(
            MetricStatus.FAILED.value,
            ReasonCode.COMPUTATION_ERROR.value,
            inp,
            {"detail": f"{type(exc).__name__}: {exc}"},
        )
