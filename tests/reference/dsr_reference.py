"""DSR **独立参考实现**（numerical reconciliation reference）。

定位（DSR-DESIGN §9，授权 §11）
--------------------------------------------------------------------
与生产实现 ``scripts/quantlab/evaluation/dsr.py`` **零共享数值件**：

| 数值件 | 生产实现 | 本参考实现 |
|---|---|---|
| Φ      | ``math.erfc``（C99）          | Gauss–Legendre 数值积分 φ(t)dt |
| Φ⁻¹    | Acklam 有理近似 + Halley 精化 | 对 Φ_ref 的**二分法** |
| E[max Z_N] | B&LdP 闭式（生产 ppf）   | ① 闭式（参考 ppf）——对账路径 B；② **精确阶统计量积分**——路径 C |

本文件**只被测试引用**，不被生产代码 import；它存在的唯一意义是
「两条独立计算路径必须在容差内一致，否则生产实现有 bug」。

不使用 ``math.erf`` / ``math.erfc`` / Acklam——保证独立性。
允许 numpy（节点/权重生成与向量化求值，不参与公式语义）。
"""

from __future__ import annotations

import math

import numpy as np

__all__ = [
    "EULER_MASCHERONI_REF",
    "normal_cdf_ref",
    "normal_ppf_ref",
    "expected_max_z_ref_closed",
    "expected_max_z_ref_exact",
    "dsr_ref_closed",
    "dsr_ref_exact_emax",
]

#: 与生产实现同一数学常数（常数本身无实现自由度；Euler–Mascheroni 是定义值）
EULER_MASCHERONI_REF: float = 0.5772156649015328606

_SQRT_2PI = math.sqrt(2.0 * math.pi)

#: 截断半径：|x| > 10 时 |Φ(x)−{0,1}| < 7.7e-24（对容差 1e-9 完全无害）
_TRUNC = 10.0

#: Gauss–Legendre 节点缓存 {节点数: (nodes, weights)}
_GL_CACHE: dict[int, tuple[np.ndarray, np.ndarray]] = {}


def _gl(n: int) -> tuple[np.ndarray, np.ndarray]:
    if n not in _GL_CACHE:
        _GL_CACHE[n] = np.polynomial.legendre.leggauss(n)
    return _GL_CACHE[n]


def _integrate_gl(f, a: float, b: float, n: int) -> float:
    """Gauss–Legendre 积分 ∫_a^b f(t) dt（n 节点，向量化）。"""
    x, w = _gl(n)
    half = 0.5 * (b - a)
    mid = 0.5 * (a + b)
    nodes = mid + half * x
    return float(half * np.dot(w, f(nodes)))


def _phi(t: np.ndarray) -> np.ndarray:
    return np.exp(-0.5 * t * t) / _SQRT_2PI


def _normal_sf_ref(x: float) -> float:
    """生存函数 sf(x) = P(Z > x)（x ≥ 0）：``sf(x) = ∫_x^10 φ(t)dt``（尾直接积分）。

    **为什么必须直接积分尾区间**（本参考实现的精度关键）：若用
    ``0.5 ± ∫₀|ˣ|``，尾概率 1−Φ(x)~1e-9 是两个 ~0.5 的数相减，
    绝对噪声 ~1e-15 → ppf 误差被 1/φ(x)≈1.6e8 放大到 ~1e-6，超出
    对账容差 1e-9。直接对 [x, 10] 积分：被积函数恒正、无相消，
    **相对**精度 ~1e-15 → ppf 误差 ~1e-16。
    """
    if x < 0.0:
        raise ValueError(f"_normal_sf_ref: 需要 x >= 0，实际 {x!r}")
    if x >= _TRUNC:
        return 0.0
    return _integrate_gl(_phi, x, _TRUNC, 200)


def normal_cdf_ref(x: float) -> float:
    """Φ(x) —— 经生存函数构造（尾精度与生产 erfc 同级）::

        x > 0: Φ(x) = 1 − sf(x)；  x < 0: Φ(x) = sf(−x)；  Φ(0) = 0.5

    |x| > 10 截断为 0/1（误差 < 7.7e-24）。
    """
    x = float(x)
    if not math.isfinite(x):
        raise ValueError(f"normal_cdf_ref: 非有限输入 {x!r}")
    if x == 0.0:
        return 0.5
    if x > 0.0:
        return 1.0 - _normal_sf_ref(x) if x < _TRUNC else 1.0
    # x < 0：对称律 Φ(−a) = sf(a)
    return _normal_sf_ref(-x) if x > -_TRUNC else 0.0


def normal_ppf_ref(p: float) -> float:
    """Φ⁻¹(p) —— 对**尾概率**的二分法（远尾精度的关键，见 ``_normal_sf_ref``）::

        p >= 0.5: 解 sf(x) = 1−p 于 [0, 10]；   p < 0.5: 解 sf(y) = p，答案 −y

    240 次迭代使区间宽度 20·2⁻²⁴⁰ ≪ 机器精度；实际精度受 sf 相对噪声
    ~1e-15 约束 → ppf 误差 ~1e-15（远小于对账容差 1e-9）。
    """
    p = float(p)
    if not math.isfinite(p) or p <= 0.0 or p >= 1.0:
        raise ValueError(f"normal_ppf_ref: 需要 p ∈ (0,1)，实际 {p!r}")
    if p == 0.5:
        return 0.0
    if p > 0.5:
        target = 1.0 - p  # sf(x) = target, x ∈ [0, 10]
        lo, hi = 0.0, _TRUNC
        for _ in range(240):
            mid = 0.5 * (lo + hi)
            if _normal_sf_ref(mid) > target:
                lo = mid  # sf 递减：尾还太大 → x 右移
            else:
                hi = mid
        return 0.5 * (lo + hi)
    target = p  # sf(y) = target, y ∈ [0, 10], 答案 −y
    lo, hi = 0.0, _TRUNC
    for _ in range(240):
        mid = 0.5 * (lo + hi)
        if _normal_sf_ref(mid) > target:
            lo = mid
        else:
            hi = mid
    return -(0.5 * (lo + hi))


def expected_max_z_ref_closed(n_trials: int) -> float:
    """E[max Z_N] —— B&LdP 闭式（参考 ppf）。与生产同一公式、不同数值件。"""
    n = int(n_trials)
    if n < 1 or n > 10**9:
        raise ValueError(f"N ∈ [1, 1e9] 必须，实际 {n}")
    if n == 1:
        return 0.0
    z1 = normal_ppf_ref(1.0 - 1.0 / n)
    z2 = normal_ppf_ref(1.0 - 1.0 / (n * math.e))
    return (1.0 - EULER_MASCHERONI_REF) * z1 + EULER_MASCHERONI_REF * z2


def expected_max_z_ref_exact(n_trials: int) -> float:
    """E[max Z_N] —— **精确**阶统计量积分（与闭式不同的数学对象）::

        E[max Z_N] = ∫ x · N · φ(x) · Φ(x)^{N−1} dx   （[−10, 10]，GL 512 节点）

    用于量化生产闭式的**公式级近似**（DSR-DESIGN §2.2 组件 D 表），
    不是实现 bug 的判据。N=1 → E[Z] = 0（精确）。
    """
    n = int(n_trials)
    if n < 1 or n > 10**9:
        raise ValueError(f"N ∈ [1, 1e9] 必须，实际 {n}")
    if n == 1:
        return 0.0

    def integrand(x: np.ndarray) -> np.ndarray:
        cdf = np.array([normal_cdf_ref(float(v)) for v in x])
        return x * n * _phi(x) * np.power(cdf, n - 1)

    return _integrate_gl(integrand, -_TRUNC, _TRUNC, 512)


def _se_ref(sr_bar: float, skew: float, kurt_raw: float, t: int) -> float:
    """σ(SR) —— 与生产同一 Mertens 公式（3 步算术，无实现自由度可言）。"""
    radicand = 1.0 - skew * sr_bar + (kurt_raw - 1.0) / 4.0 * sr_bar * sr_bar
    if radicand <= 0.0:
        raise ValueError(f"_se_ref: radicand={radicand!r} <= 0")
    return math.sqrt(radicand / (t - 1))


def dsr_ref_closed(
    sr_bar: float,
    skew: float,
    kurt_raw: float,
    sample_size: int,
    n_trials: int,
) -> float:
    """对账路径 B：与生产**同一闭式公式**，数值件全部独立（Φ_ref / ppf_ref）。"""
    se = _se_ref(sr_bar, skew, kurt_raw, sample_size)
    emax = expected_max_z_ref_closed(n_trials)
    z = (sr_bar - emax * se) / se
    return normal_cdf_ref(z)


def dsr_ref_exact_emax(
    sr_bar: float,
    skew: float,
    kurt_raw: float,
    sample_size: int,
    n_trials: int,
) -> float:
    """对账路径 C：SR* 用**精确** E[max Z]（量化闭式的公式级近似）。"""
    se = _se_ref(sr_bar, skew, kurt_raw, sample_size)
    emax = expected_max_z_ref_exact(n_trials)
    z = (sr_bar - emax * se) / se
    return normal_cdf_ref(z)
