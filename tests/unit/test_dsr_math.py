"""DSR 数学性质测试（DSR-DESIGN §2.2/§3；授权 §8）。

解析锚点 + 单调性/方向性 + N/T/分布依赖——「N 增大而 E[max] 不动 = bug」。
"""

from __future__ import annotations

import math

import pytest

from quantlab.evaluation import (
    DSRInput,
    expected_max_z,
    make_field,
    deflated_sharpe_ratio,
    normal_ppf,
    sharpe_standard_error,
)
from quantlab.evaluation.dsr import EULER_MASCHERONI, normal_cdf

pytestmark = pytest.mark.unit


def _inp(sr=0.1, n=100, t=2000, g3=0.0, g4=3.0, **over):
    base = dict(
        observed_sharpe=make_field(sr, "x", frequency="per_bar"),
        trial_count=make_field(n, "l"),
        sample_size=make_field(t, "x"),
        skewness=make_field(g3, "x", estimator="population"),
        kurtosis=make_field(g4, "x", estimator="population"),
        return_frequency=make_field("1h", "c"),
    )
    base.update(over)
    return DSRInput(**base)


# ------------------------------------------------------------------
# σ(SR)（Mertens 2002）
# ------------------------------------------------------------------


def test_se_normal_special_case_sigma_squared_formula():
    for sr in (0.0, 0.1, 0.5):
        se = sharpe_standard_error(sr, 0.0, 3.0, 1000)
        assert se**2 == pytest.approx((1.0 + sr * sr / 2.0) / 999.0, rel=1e-15)


def test_se_mertens_full_formula():
    sr, g3, g4, t = 0.3, -0.7, 6.0, 500
    se = sharpe_standard_error(sr, g3, g4, t)
    expect = math.sqrt((1.0 - g3 * sr + (g4 - 1.0) / 4.0 * sr * sr) / (t - 1))
    assert se == pytest.approx(expect, rel=1e-15)


def test_se_positive_skew_reduces_uncertainty_for_positive_sr():
    assert sharpe_standard_error(0.3, 1.0, 3.0, 500) < sharpe_standard_error(0.3, 0.0, 3.0, 500)
    assert sharpe_standard_error(0.3, -1.0, 3.0, 500) > sharpe_standard_error(0.3, 0.0, 3.0, 500)


# ------------------------------------------------------------------
# E[max Z_N]（[BLP2014] 闭式）
# ------------------------------------------------------------------


def test_emax_z_exact_values_at_design_points():
    """闭式在 N ∈ {1,2,10,100,1000} 的数值（DSR-DESIGN §2.2 组件 D 表，
    参考实现精确积分实测校准——见 test_dsr_reference_reconciliation）。"""
    assert expected_max_z(1) == 0.0
    assert expected_max_z(2) == pytest.approx(0.5197553442805941, rel=1e-12)
    assert expected_max_z(10) == pytest.approx(1.57459830134575, rel=1e-12)
    assert expected_max_z(100) == pytest.approx(2.530602893201684, rel=1e-12)
    assert expected_max_z(1000) == pytest.approx(3.2551215136526985, rel=1e-12)


def test_emax_z_matches_hand_computation_at_n2():
    z2 = normal_ppf(1.0 - 1.0 / (2.0 * math.e))
    assert expected_max_z(2) == pytest.approx(EULER_MASCHERONI * z2, rel=1e-12)


def test_emax_z_asymptotic_growth():
    """一阶渐近 √(2 ln N)：收敛慢（对数修正项），N≥1e6 后偏差 <10%。"""
    for n in (10**6, 10**9):
        expect = math.sqrt(2.0 * math.log(n))
        assert expected_max_z(n) == pytest.approx(expect, rel=0.10), n


# ------------------------------------------------------------------
# 端到端依赖与方向性（授权 §8）
# ------------------------------------------------------------------


def test_dsr_n1_equals_psr_zero_and_value_is_phi_of_z():
    r = deflated_sharpe_ratio(_inp(n=1, sr=0.5))
    se = sharpe_standard_error(0.5, 0.0, 3.0, 2000)
    assert r["value"] == pytest.approx(normal_cdf(0.5 / se), rel=1e-12)


def test_dsr_decreases_as_n_grows():
    """多重检验校正的语义：N 越大，同样的观察 SR 证据越弱（sr=0.05 避免饱和）。"""
    values = [deflated_sharpe_ratio(_inp(sr=0.05, n=n))["value"] for n in (1, 2, 10, 100, 1000)]
    assert all(a > b for a, b in zip(values, values[1:])), values


def test_dsr_zero_sr_equals_phi_of_minus_emax():
    r = deflated_sharpe_ratio(_inp(sr=0.0, n=100))
    z = r["intermediate"]["z_score"]
    assert z == pytest.approx(-r["intermediate"]["e_max_z"], rel=1e-12)
    assert r["value"] == pytest.approx(normal_cdf(-r["intermediate"]["e_max_z"]), rel=1e-12)


def test_t_growth_strengthens_evidence():
    values = [deflated_sharpe_ratio(_inp(sr=0.1, t=t))["value"] for t in (100, 2000, 200_000)]
    assert values == sorted(values) and values[0] < values[-1]


def test_sr0_n_large_dsr_small():
    """零观察 SR + 大 N ⇒ 证据几乎为零（不是 0.5 的对半）。"""
    v = deflated_sharpe_ratio(_inp(sr=0.0, n=1000))["value"]
    assert v < 0.01


def test_extreme_z_saturates_finitely():
    assert deflated_sharpe_ratio(_inp(sr=50.0, n=10))["value"] == 1.0
    # 负 SR + N=1e9：z ≈ −10.5 → 尾概率 < 1e-12（合法截断，非 NaN）
    v = deflated_sharpe_ratio(_inp(sr=-0.1, n=10**9))["value"]
    assert 0.0 <= v < 1e-12


def test_sr_star_depends_on_distribution_and_estimation_error():
    """SR* = E[maxZ]·σ(SR)：γ4↑ / |γ3·SR|↑ ⇒ σ↑ ⇒ SR*↑（授权 §8 三依赖之二）。"""
    base = deflated_sharpe_ratio(_inp(sr=0.3, g3=0.0, g4=3.0))
    fat = deflated_sharpe_ratio(_inp(sr=0.3, g3=0.0, g4=30.0))
    assert fat["intermediate"]["expected_max_sharpe_per_bar"] > base["intermediate"]["expected_max_sharpe_per_bar"]
    small_t = deflated_sharpe_ratio(_inp(sr=0.3, t=50))
    assert small_t["intermediate"]["expected_max_sharpe_per_bar"] > base["intermediate"]["expected_max_sharpe_per_bar"]


def test_value_is_probabilistic_interpretation():
    """DSR ≥ 0.95 的语义读法：95% 把握真实 SR 超过多重检验基准。
    （sr=0.05, T=2000：z = sr/σ − E[maxZ]；N=2 时 z≈1.71，N=1000 时 z≈−1.02。）"""
    r2 = deflated_sharpe_ratio(_inp(sr=0.05, n=2, t=2000))
    assert r2["value"] > 0.95
    # 同样的 SR，N 大 500 倍 → 证据被侵蚀
    assert deflated_sharpe_ratio(_inp(sr=0.05, n=1000, t=2000))["value"] < r2["value"]
