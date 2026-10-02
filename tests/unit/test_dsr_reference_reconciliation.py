"""DSR 独立参考实现对账（DSR-DESIGN §9；授权 §11）。

两条**零共享数值件**的计算路径：
  A（生产）：erfc + Acklam/Halley + 闭式
  B（参考）：Gauss–Legendre Φ + 尾域二分 Φ⁻¹ + 同一闭式
对账容差 **1e-9**（超差 = 生产实现 bug）。
另有路径 C（精确阶统计量 E[max]）量化闭式的**公式级近似**（组件 D 表）。

导入说明：参考实现 ``tests/reference/dsr_reference.py`` 非测试文件，pytest
不自动收录其目录；在此**局部**登记 ``tests/reference`` 到 sys.path（**不得**
新建 ``tests/conftest.py`` 全局登记 —— 项目根已有 ``conftest.py``，tests/ 下
再放同名文件会以模块名 ``conftest`` 遮蔽根 fixture，Phase 1.5 教训的镜像）。
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import pytest

_REFERENCE_DIR = Path(__file__).resolve().parents[1] / "reference"
if str(_REFERENCE_DIR) not in sys.path:
    sys.path.insert(0, str(_REFERENCE_DIR))

from quantlab.evaluation import DSRInput, make_field
from quantlab.evaluation import dsr as prod

from dsr_reference import (
    dsr_ref_closed,
    dsr_ref_exact_emax,
    expected_max_z_ref_exact,
    normal_cdf_ref,
    normal_ppf_ref,
)

pytestmark = pytest.mark.unit


def _inp(sr, n, t, g3, g4):
    return DSRInput(
        observed_sharpe=make_field(sr, "x", frequency="per_bar"),
        trial_count=make_field(n, "l"),
        sample_size=make_field(t, "x"),
        skewness=make_field(g3, "x", estimator="population"),
        kurtosis=make_field(g4, "x", estimator="population"),
        return_frequency=make_field("1h", "c"),
    )


# ------------------------------------------------------------------
# 数值件锚点
# ------------------------------------------------------------------


@pytest.mark.parametrize("x", [0.0, 1.0, -1.0, 1.959964, -1.644854, 3.0, -3.0, 5.998, -8.0, 9.5])
def test_cdf_two_paths_agree_below_1e12(x):
    assert abs(prod.normal_cdf(x) - normal_cdf_ref(x)) < 1e-12


@pytest.mark.parametrize("p", [
    0.5, 0.05, 0.975, 0.8413447, 0.99, 0.999, 0.999999999,
    1 - 1 / (1000 * math.e), 0.001, 0.9999999999, 1 - 1e-9, 1 - 1e-9 / math.e, 0.6, 0.3,
])
def test_ppf_two_paths_agree_below_1e9(p):
    assert abs(prod.normal_ppf(p) - normal_ppf_ref(p)) < 1e-9


def test_ppf_round_trip_cdf():
    for p in (0.001, 0.025, 0.3, 0.5, 0.7, 0.975, 0.999, 1 - 1e-7):
        assert prod.normal_cdf(prod.normal_ppf(p)) == pytest.approx(p, rel=1e-9)


# ------------------------------------------------------------------
# 精确阶统计量锚点（路径 C 的自检）
# ------------------------------------------------------------------


def test_exact_emax_n1_is_zero():
    assert expected_max_z_ref_exact(1) == 0.0


def test_exact_emax_n2_is_one_over_sqrt_pi():
    """E[max of 2 std normals] = E|X−Y|/2 = 1/√π（解析恒等式）。"""
    assert expected_max_z_ref_exact(2) == pytest.approx(1.0 / math.sqrt(math.pi), abs=1e-6)


# ------------------------------------------------------------------
# 闭式 vs 精确（公式级近似，组件 D 表的实测复核）
# ------------------------------------------------------------------


def test_closed_form_approximation_within_component_d_tolerance():
    """容差（DSR-DESIGN §2.2 组件 D）：|rel| ≤ 8%（N=2）、≤3%（N≥10）、≤1%（N≥100）。"""
    tolerances = {2: 0.08, 10: 0.03, 100: 0.01, 1000: 0.01}
    measured = {}
    for n, tol in tolerances.items():
        c = prod.expected_max_z(n)
        e = expected_max_z_ref_exact(n)
        rel = abs(c - e) / e
        measured[n] = (c, e, rel)
        assert rel <= tol, (n, c, e, rel)
    # N≥10 后偏差量级随 N 收窄
    assert measured[100][2] < measured[10][2] < measured[2][2]
    assert measured[1000][2] < measured[100][2]


# ------------------------------------------------------------------
# A vs B：生产 vs 参考闭式（实现 bug 的判据）
# ------------------------------------------------------------------


def test_reconciliation_grid_production_vs_reference_closed():
    worst = 0.0
    worst_case = None
    n_cases = 0
    for n in (1, 2, 10, 100, 1000):
        for t in (30, 200, 2000):
            for g3, g4 in ((0.0, 3.0), (-1.0, 6.0), (1.0, 4.0), (2.0, 30.0), (-2.0, 5.0)):
                for sr in (0.0, 0.05, 0.1, 0.5, 1.0, 2.0):
                    a = prod.deflated_sharpe_ratio(_inp(sr, n, t, g3, g4))["value"]
                    b = dsr_ref_closed(sr, g3, g4, t, n)
                    d = abs(a - b)
                    n_cases += 1
                    if d > worst:
                        worst, worst_case = d, (sr, n, t, g3, g4, a, b)
    assert worst < 1e-9, worst_case


def test_reconciliation_includes_n_upper_bound():
    a = prod.deflated_sharpe_ratio(_inp(0.1, 10**9, 2000, 0.0, 3.0))["value"]
    b = dsr_ref_closed(0.1, 0.0, 3.0, 2000, 10**9)
    assert abs(a - b) < 1e-9


# ------------------------------------------------------------------
# A vs C：公式级近似的传播上界（不是实现 bug，是文献近似）
# ------------------------------------------------------------------


def test_exact_emax_variant_differs_within_documented_propagation_bound():
    """E[max] 偏差 ≤8%（N=2）经 Φ 传播后 |ΔDSR| ≤ φ(z)·ΔE ≤ 0.5·0.045 ≈ 0.03。
    断言生产与路径 C 的差落在此界内，且随 N 收窄。"""
    for n, bound in ((2, 0.03), (10, 0.02), (100, 0.01), (1000, 0.01)):
        sr, g3, g4, t = 0.3, 0.0, 3.0, 2000
        a = prod.deflated_sharpe_ratio(_inp(sr, n, t, g3, g4))["value"]
        c = dsr_ref_exact_emax(sr, g3, g4, t, n)
        assert abs(a - c) <= bound, (n, a, c)


def test_reference_refuses_degenerate_inputs():
    with pytest.raises(ValueError):
        normal_ppf_ref(0.0)
    with pytest.raises(ValueError):
        normal_ppf_ref(1.0)
    with pytest.raises(ValueError):
        normal_cdf_ref(float("nan"))
    with pytest.raises(ValueError):
        expected_max_z_ref_exact(0)
