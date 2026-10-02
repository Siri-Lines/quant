"""DSR 边界情况测试（DSR-DESIGN §8 表 E1–E20；授权 §10）。

每条用例在注释中标注对应的表行号；失败一律
``value=null + status + reason``，任何输出不得含 NaN/±inf。
"""

from __future__ import annotations

import math

import pytest

from quantlab.evaluation import (
    DSRInput,
    MetricStatus,
    ReasonCode,
    deflated_sharpe_ratio,
    dumps_strict,
    expected_max_z,
    failed_field,
    make_field,
    sharpe_standard_error,
)
from quantlab.evaluation.dsr import normal_cdf

pytestmark = pytest.mark.unit


def _inp(sr=0.10, n=100, t=2000, g3=0.0, g4=3.0, freq="per_bar", af=None, **over):
    base = dict(
        observed_sharpe=make_field(sr, "x", frequency=freq),
        trial_count=make_field(n, "ledger"),
        sample_size=make_field(t, "x"),
        skewness=make_field(g3, "x", estimator="population"),
        kurtosis=make_field(g4, "x", estimator="population"),
        return_frequency=make_field("1h", "c"),
    )
    if af is not None:
        base["annualization_factor"] = make_field(af, "resolve_annualization")
    base.update(over)
    return DSRInput(**base)


def _value(inp):
    return deflated_sharpe_ratio(inp)


# ---------------------------------------------------------------- E1
def test_E1_n_equals_1_reduces_to_psr_zero():
    r = _value(_inp(n=1, sr=0.5, t=2000))
    se = sharpe_standard_error(0.5, 0.0, 3.0, 2000)
    assert r["intermediate"]["expected_max_sharpe_per_bar"] == 0.0
    assert r["value"] == pytest.approx(normal_cdf(0.5 / se), rel=1e-12)


# ---------------------------------------------------------------- E2
@pytest.mark.parametrize("pair", [(1, 2), (2, 10), (10, 100), (100, 1000)])
def test_E2_expected_max_sharpe_strictly_increasing_in_n(pair):
    lo, hi = pair
    rl = _value(_inp(n=lo))
    rh = _value(_inp(n=hi))
    el = rl["intermediate"]["e_max_z"]
    eh = rh["intermediate"]["e_max_z"]
    assert eh > el, (lo, hi, el, eh)


def test_E2_n_growth_with_no_change_would_be_a_bug():
    """授权 §8：N 增大而 E[max] 不动 = 实现 bug。"""
    vals = [expected_max_z(n) for n in (1, 2, 10, 100, 1000)]
    assert len(set(vals)) == len(vals)
    assert all(b > a for a, b in zip(vals, vals[1:]))


# ---------------------------------------------------------------- E3
def test_E3_zero_observed_sr_with_trials_is_below_half():
    for n in (2, 10, 100, 1000):
        r = _value(_inp(n=n, sr=0.0))
        assert r["value"] < 0.5, n
    # 且精确等于 Φ(−E[maxZ])
    r = _value(_inp(n=1000, sr=0.0))
    assert r["value"] == pytest.approx(normal_cdf(-r["intermediate"]["e_max_z"]), rel=1e-12)


# ---------------------------------------------------------------- E4
def test_E4_t_equals_1_insufficient():
    r = _value(_inp(t=1))
    assert r["value"] is None
    assert r["status"] == MetricStatus.INSUFFICIENT_DATA.value
    assert r["reason"] == ReasonCode.INSUFFICIENT_OBSERVATIONS.value


# ---------------------------------------------------------------- E5
@pytest.mark.parametrize("t", [2, 5, 19])
def test_E5_small_t_warns_but_keeps_value(t):
    r = _value(_inp(t=t))
    assert r["status"] == MetricStatus.WARNING.value
    assert r["reason"] == ReasonCode.DSR_SMALL_SAMPLE.value
    assert isinstance(r["value"], float)


# ---------------------------------------------------------------- E6
def test_E6_large_t_pushes_dsr_toward_one_for_positive_sr():
    """T 增大 ⇒ 证据增强；尾部饱和到 1.0 后非降（合法截断）。"""
    prev = None
    for t in (200, 20000, 2_000_000):
        v = _value(_inp(sr=0.1, t=t))["value"]
        if prev is not None:
            assert v >= prev
        prev = v
    assert prev > 0.999


# ---------------------------------------------------------------- E7
def test_E7_positive_skew_with_positive_sr_increases_dsr():
    """sr=0.05（避免 z 饱和）：正偏 ⇒ σ↓ ⇒ DSR↑；负偏 ⇒ 反向。"""
    base = _value(_inp(sr=0.05, g3=0.0, g4=3.0))["value"]
    pos = _value(_inp(sr=0.05, g3=2.0, g4=3.0))["value"]
    neg = _value(_inp(sr=0.05, g3=-2.0, g4=3.0))["value"]
    assert pos > base > neg, (pos, base, neg)


# ---------------------------------------------------------------- E8
def test_E8_fatter_tails_decrease_dsr():
    values = [_value(_inp(sr=0.05, g4=k))["value"] for k in (3.0, 5.0, 10.0, 30.0)]
    assert all(a > b for a, b in zip(values, values[1:])), values


# ---------------------------------------------------------------- E9
@pytest.mark.parametrize("sr_ann", [0.0, 0.5, 1.0, 1.5, 3.0, 10.0, 50.0])
def test_E9_sharpe_magnitude_grid_all_finite_probabilities(sr_ann):
    r = _value(_inp(sr=sr_ann, freq="annualized", af=8760.0, n=1000, t=2000))
    assert isinstance(r["value"], float) and 0.0 <= r["value"] <= 1.0


# ---------------------------------------------------------------- E10
def test_E10_non_finite_inputs_fail_closed():
    for bad in (float("nan"), float("inf"), float("-inf")):
        for field in ("observed_sharpe", "skewness", "kurtosis"):
            inp = _inp(**{field: make_field(bad, "x", frequency="per_bar")
                          if field == "observed_sharpe"
                          else make_field(bad, "x", estimator="population")})
            r = _value(inp)
            assert r["value"] is None and r["status"] == "FAILED"
            assert r["reason"] == ReasonCode.NON_FINITE_INPUT.value


# ---------------------------------------------------------------- E11
def test_E11_wrong_container_types_fail_closed():
    for over, field in (
        (dict(observed_sharpe=make_field("0.1", "x", frequency="per_bar")), "observed_sharpe"),
        (dict(trial_count=make_field("100", "x")), "trial_count"),
        (dict(sample_size=make_field(None, "x")), "sample_size"),
        (dict(skewness=make_field(True, "x", estimator="population")), "skewness"),
        (dict(trial_count=make_field(10.5, "x")), "trial_count"),
        (dict(trial_count=make_field(True, "x")), "trial_count"),
    ):
        r = _value(_inp(**over))
        assert r["value"] is None and r["status"] == "FAILED", over
        assert r["reason"] == ReasonCode.INVALID_INPUT.value, over


# ---------------------------------------------------------------- E12/E13
def test_E12_zero_radicand_contradiction_fails():
    """被开方数 = 0（γ3·SR = 1 且 γ4=1）→ σ=0 → fail-closed。
    （真正的零方差收益在上游已因 ZERO_VOLATILITY 失败，不会到达 DSR。）"""
    with pytest.raises(ValueError):
        sharpe_standard_error(2.0, 0.5, 1.0, 100)
    r = _value(_inp(sr=2.0, g3=0.5, g4=1.0))
    assert r["value"] is None and r["status"] == "FAILED"
    assert r["reason"] == ReasonCode.INVALID_INPUT.value


def test_E13_negative_radicand_rejected():
    """被开方数 < 0（γ3·SR > 1 且 γ4=1）→ 方差估计非正 → 病态输入组合。"""
    with pytest.raises(ValueError):
        sharpe_standard_error(5.0, 1.0, 1.0, 100)
    r = _value(_inp(sr=5.0, g3=1.0, g4=1.0))
    assert r["value"] is None and r["status"] == "FAILED"
    assert r["reason"] == ReasonCode.INVALID_INPUT.value
    assert "radicand" in r.get("detail", "")


# ---------------------------------------------------------------- E14
@pytest.mark.parametrize("af", [None, 0.0, -365.0, float("nan"), float("inf")])
def test_E14_annualized_without_valid_af_fails(af):
    over = {}
    if af is not None:
        over["annualization_factor"] = make_field(af, "x")
    r = _value(_inp(sr=1.5, freq="annualized", n=10, **over))
    assert r["value"] is None and r["status"] == "FAILED"
    assert r["reason"] == ReasonCode.INVALID_INPUT.value
    assert r.get("annualization_mismatch") is True


def test_E14_per_bar_without_af_is_legal():
    r = _value(_inp(sr=0.1, freq="per_bar"))
    assert r["status"] == "COMPLETED"


# ---------------------------------------------------------------- E15
def test_E15_excess_kurtosis_declaration_rejected():
    r = _value(_inp(kurtosis=make_field(2.0, "x", estimator="excess")))
    assert r["value"] is None and r["reason"] == ReasonCode.INVALID_INPUT.value
    # 未声明 estimator 同样拒绝（fail-closed）
    r2 = _value(_inp(skewness=make_field(0.0, "x")))
    assert r2["value"] is None and r2["reason"] == ReasonCode.INVALID_INPUT.value


# ---------------------------------------------------------------- E16
@pytest.mark.parametrize("n", [0, -5, 10**9 + 1, 10.5])
def test_E16_invalid_trial_counts_rejected(n):
    r = _value(_inp(n=n))
    assert r["value"] is None and r["status"] == "FAILED"
    assert r["reason"] == ReasonCode.INVALID_INPUT.value


# ---------------------------------------------------------------- E17
def test_E17_ledger_failures_propagate_as_not_performed():
    r = _value(_inp(n=100, trial_count=failed_field(
        ReasonCode.TRIAL_COUNT_NOT_CREDIBLE, "trial_ledger:missing")))
    assert r["value"] is None
    assert r["status"] == MetricStatus.NOT_PERFORMED.value
    assert r["reason"] == ReasonCode.TRIAL_COUNT_NOT_CREDIBLE.value


# ---------------------------------------------------------------- E18
def test_E18_external_expected_max_sharpe_honoured_and_converted():
    emr = 0.05
    r = _value(_inp(sr=0.1, n=100, expected_max_sharpe=make_field(
        emr, "cross-trial variance", frequency="per_bar")))
    assert r["intermediate"]["expected_max_sharpe_per_bar"] == pytest.approx(emr)
    assert r["intermediate"]["expected_max_sharpe_source"] == "cross-trial variance"
    assert "v_srn_approximated_by_se_squared" not in r["known_approximations"]
    # 年化提供的 EMR 会被换算到逐 bar
    r2 = _value(_inp(sr=0.1, n=100, expected_max_sharpe=make_field(
        emr * math.sqrt(365.0), "external", frequency="annualized"),
        annualization_factor=make_field(365.0, "x")))
    assert r2["intermediate"]["expected_max_sharpe_per_bar"] == pytest.approx(emr)
    # 非有限 EMR 拒绝
    r3 = _value(_inp(expected_max_sharpe=make_field(float("nan"), "x", frequency="per_bar")))
    assert r3["value"] is None and r3["status"] == "FAILED"


# ---------------------------------------------------------------- E19
def test_E19_n_near_upper_bound_numerically_stable():
    r = _value(_inp(n=10**9, sr=0.1, t=2000))
    assert 0.0 <= r["value"] <= 1.0
    assert r["intermediate"]["e_max_z"] == pytest.approx(6.0903890096409, rel=1e-6)


# ---------------------------------------------------------------- E20
def test_E20_extreme_z_saturates_to_legal_boundary():
    r = _value(_inp(sr=10.0, n=1, t=2000))
    assert r["value"] == 1.0  # 合法截断（Φ(21) 在 float64 下为 1.0），非 NaN
    r2 = _value(_inp(sr=-10.0, n=1000, t=2000))
    assert r2["value"] == 0.0


# ---------------------------------------------------------------- 序列化兜底
def test_all_edge_outputs_survive_strict_serialisation():
    outs = [
        _inp(n=1), _inp(n=2), _inp(t=1), _inp(t=5), _inp(sr=0.0),
        _inp(n=10**9), _inp(freq="annualized", sr=1.5),  # 缺 AF
        _inp(n=0), _inp(kurtosis=make_field(2.0, "x", estimator="excess")),
    ]
    for inp in outs:
        r = deflated_sharpe_ratio(inp)
        s = dumps_strict(r)
        assert "NaN" not in s and "Infinity" not in s
