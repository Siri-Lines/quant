"""DSR 输出契约测试（DSR-DESIGN §6；授权 §9）。

核心不变式：
  - ``value`` 携带数值 ⟺ ``status ∈ {COMPLETED, WARNING}``（I1–I8 全过）；
  - DSR 是概率：``0 ≤ value ≤ 1``；
  - **z 分数只进 intermediate，绝不进 value**；
  - 任何输出经 ``dumps_strict``（allow_nan=False）round-trip 零逃逸。
"""

from __future__ import annotations

import json

import pytest

from quantlab.evaluation import (
    DSRInput,
    MetricStatus,
    ReasonCode,
    deflated_sharpe_ratio,
    dumps_strict,
    failed_field,
    make_field,
    validate_metric_result,
)

pytestmark = pytest.mark.unit


def _inp(**over):
    base = dict(
        observed_sharpe=make_field(0.10, "metrics.sharpe", frequency="per_bar"),
        trial_count=make_field(500, "trial_ledger#EXP(executed_trials=500)"),
        sample_size=make_field(2000, "metrics.sharpe(n_observations=2000)"),
        skewness=make_field(-0.2, "population_moments", estimator="population"),
        kurtosis=make_field(4.0, "population_moments", estimator="population"),
        return_frequency=make_field("1h", "config.timeframe"),
    )
    base.update(over)
    return DSRInput(**base)


# ======================================================================
# 输出契约结构（授权 §9：{value,status,reason,inputs,method,source}）
# ======================================================================


def test_output_contains_all_required_contract_keys():
    r = deflated_sharpe_ratio(_inp())
    for key in ("value", "status", "reason", "unit", "method_version",
                "n_observations", "ratification", "method", "formula",
                "source", "inputs", "intermediate", "known_approximations"):
        assert key in r, key


def test_output_identifies_literature_method_and_source():
    r = deflated_sharpe_ratio(_inp())
    assert r["method"] == "BLP2014-DSR"
    assert "Bailey" in r["source"] and "López de Prado" in r["source"]
    assert r["formula"] == "Φ((SR_obs − SR*)/σ(SR))"
    assert r["method_version"] == "dsr@DSR-1.0.0"
    assert r["ratification"] == "RATIFIED"


def test_unit_is_probability():
    r = deflated_sharpe_ratio(_inp())
    assert r["unit"] == "probability"


def test_inputs_echo_contains_all_eight_fields_with_source():
    r = deflated_sharpe_ratio(_inp())
    echo = r["inputs"]
    for name in ("observed_sharpe", "trial_count", "sample_size", "skewness",
                 "kurtosis", "annualization_factor", "return_frequency",
                 "expected_max_sharpe"):
        assert name in echo, name
    f = echo["observed_sharpe"]
    assert set(f) >= {"value", "status", "reason", "source"}
    assert f["source"] == "metrics.sharpe"
    # trial_count 的 source 携带口径（授权 §7：source 可审计）
    assert "executed_trials=500" in echo["trial_count"]["source"]
    # 换算记录
    assert "conversions" in echo
    assert echo["conversions"]["observed_sharpe_per_bar"] == 0.10


def test_intermediate_contains_z_score_and_components_but_z_is_not_the_value():
    r = deflated_sharpe_ratio(_inp())
    inter = r["intermediate"]
    for key in ("sr_per_bar", "se_sharpe_per_bar", "e_max_z",
                "expected_max_sharpe_per_bar", "z_score"):
        assert key in inter, key
    # z 分数与 value 是两个不同的量：value = Φ(z)，不是 z
    import math
    from quantlab.evaluation.dsr import normal_cdf
    assert r["value"] == pytest.approx(normal_cdf(inter["z_score"]), abs=1e-15)
    assert r["value"] != inter["z_score"]


def test_value_is_probability_in_unit_interval():
    for sr in (-1.0, -0.2, 0.0, 0.05, 0.1, 0.3, 1.0, 3.0, 10.0):
        v = deflated_sharpe_ratio(_inp(observed_sharpe=make_field(sr, "x", frequency="per_bar")))["value"]
        assert 0.0 <= v <= 1.0, (sr, v)


def test_known_approximations_declared_machine_readably():
    r = deflated_sharpe_ratio(_inp())
    approx = set(r["known_approximations"])
    assert "emax_blp2014_closed_form" in approx
    assert "plugin_moments_error_not_propagated" in approx
    assert "independent_trials_assumption" in approx
    assert "v_srn_approximated_by_se_squared" in approx  # 派生路径默认


def test_adjusted_moment_estimators_add_approximation_entry():
    r = deflated_sharpe_ratio(_inp(
        skewness=make_field(-0.2, "metrics.skewness", estimator="adjusted"),
        kurtosis=make_field(4.0, "metrics.kurtosis_raw", estimator="adjusted"),
    ))
    assert "adjusted_moment_estimators_o1_over_t" in r["known_approximations"]


# ======================================================================
# 不变式 I1–I8（经 schema.validate_metric_result，与生产指标同一条契约）
# ======================================================================


@pytest.mark.parametrize("over,expect_status", [
    (dict(), "COMPLETED"),
    (dict(sample_size=make_field(10, "x")), "WARNING"),
    (dict(trial_count=failed_field(ReasonCode.TRIAL_COUNT_NOT_CREDIBLE,
                                   "trial_ledger:missing")), "NOT_PERFORMED"),
    (dict(observed_sharpe=make_field(float("nan"), "x", frequency="per_bar")), "FAILED"),
    (dict(observed_sharpe=make_field("oops", "x", frequency="per_bar")), "FAILED"),
])
def test_validate_metric_result_passes_for_all_statuses(over, expect_status):
    r = deflated_sharpe_ratio(_inp(**over))
    assert r["status"] == expect_status, r
    errs = validate_metric_result("dsr", r)
    assert errs == [], errs


def test_failed_result_reason_is_in_i4_controlled_set():
    r = deflated_sharpe_ratio(_inp(
        observed_sharpe=make_field("bad", "x", frequency="per_bar")))
    assert r["status"] == "FAILED"
    assert r["reason"] in {
        ReasonCode.COMPUTATION_ERROR.value,
        ReasonCode.NON_FINITE_INPUT.value,
        ReasonCode.INVALID_INPUT.value,
    }
    assert validate_metric_result("dsr", r) == []


def test_completed_carries_no_reason_and_value_is_finite_float():
    r = deflated_sharpe_ratio(_inp())
    assert r["status"] == "COMPLETED"
    assert r["reason"] is None
    assert isinstance(r["value"], float)


def test_small_sample_warning_retains_value():
    r = deflated_sharpe_ratio(_inp(sample_size=make_field(10, "x")))
    assert r["status"] == "WARNING"
    assert r["reason"] == ReasonCode.DSR_SMALL_SAMPLE.value
    assert isinstance(r["value"], float) and 0.0 <= r["value"] <= 1.0


# ======================================================================
# 严格序列化（静默 NaN 三层防线的第三层）
# ======================================================================


def test_dumps_strict_round_trip_all_statuses():
    for over in (dict(),
                 dict(sample_size=make_field(10, "x")),
                 dict(trial_count=failed_field(ReasonCode.TRIAL_COUNT_NOT_CREDIBLE, "l"))):
        r = deflated_sharpe_ratio(_inp(**over))
        s = dumps_strict(r)
        back = json.loads(s)
        assert "NaN" not in s and "Infinity" not in s
        assert back["value"] == r["value"]


def test_no_nan_in_any_value_or_intermediate():
    r = deflated_sharpe_ratio(_inp(
        observed_sharpe=make_field(2.5, "x", frequency="per_bar"),
        skewness=make_field(-1.5, "x", estimator="population"),
        kurtosis=make_field(10.0, "x", estimator="population"),
    ))
    assert r["value"] is not None
    for k, v in r["intermediate"].items():
        if isinstance(v, float):
            assert v == v and abs(v) != float("inf"), k


# ======================================================================
# n_observations / 溯源
# ======================================================================


def test_n_observations_equals_sample_size():
    assert deflated_sharpe_ratio(_inp())["n_observations"] == 2000


def test_method_version_survives_package_export():
    from quantlab.evaluation import DSR_METHOD_VERSION
    assert DSR_METHOD_VERSION == "DSR-1.0.0"


def test_status_enum_completeness_of_failure_paths():
    """失败路径只允许出现在受控状态集合内（不得自造状态）。"""
    valid = {s.value for s in MetricStatus}
    for over in (
        dict(observed_sharpe=make_field(None, "x", frequency="per_bar")),
        dict(trial_count=make_field(0, "x")),
        dict(kurtosis=make_field(2.0, "x", estimator="excess")),
        dict(skewness=make_field(0.0, "x")),
    ):
        r = deflated_sharpe_ratio(_inp(**over))
        assert r["status"] in valid
        if r["status"] not in ("COMPLETED", "WARNING"):
            assert r["value"] is None and r["reason"]
