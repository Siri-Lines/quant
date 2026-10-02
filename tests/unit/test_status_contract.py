"""单元测试：状态 / 失败契约与批准轴（授权 §13 / §2 / §5）。"""

from __future__ import annotations

import pytest

from quantlab.evaluation import (
    ADVISORY_REASONS,
    MetricStatus,
    RatificationStatus,
    ReasonCode,
    rollup_status,
)
from quantlab.evaluation.schema import validate_metric_result
from quantlab.evaluation.status import (
    NON_ESCALATING_STATUSES,
    VALUE_STATUSES,
    FailureCondition,
)

pytestmark = pytest.mark.unit


# ======================================================================
# 枚举完整性
# ======================================================================


def test_status_enum_has_the_seven_required_values():
    """授权 §13 至少要有的状态全部存在。"""
    got = {s.value for s in MetricStatus}
    assert {
        "COMPLETED", "WARNING", "NOT_PERFORMED", "INSUFFICIENT_DATA",
        "INVALIDATED", "FAILED",
    } <= got
    assert "NOT_APPLICABLE" in got
    assert len(got) == 7


def test_value_statuses_are_exactly_completed_and_warning():
    assert VALUE_STATUSES == {"COMPLETED", "WARNING"}


def test_ratification_axis_is_orthogonal():
    assert {s.value for s in RatificationStatus} == {
        "RATIFIED", "UNRATIFIED", "NOT_APPLICABLE"
    }


def test_failure_conditions_cover_protocol_section_32():
    """协议 §32 的 9 个失败条件必须全部登记。"""
    assert len(FailureCondition) == 9
    assert "DATA_LEAKAGE" in {f.value for f in FailureCondition}
    assert "NO_PLACEHOLDER" not in {f.value for f in FailureCondition}


def test_advisory_reasons_are_the_two_unratified_conventions():
    assert ADVISORY_REASONS == {
        "MAR_CONVENTION_UNRATIFIED",
        "TURNOVER_CONVENTION_UNRATIFIED",
    }
    for r in ADVISORY_REASONS:
        assert r in {c.value for c in ReasonCode}


# ======================================================================
# rollup_status
# ======================================================================


def test_rollup_empty_is_not_performed():
    assert rollup_status([]) == MetricStatus.NOT_PERFORMED.value


def test_rollup_takes_most_severe_escalating_status():
    """设计 §6.2 严重度序：``INVALIDATED > FAILED > WARNING > INSUFFICIENT_DATA
    > NOT_APPLICABLE > COMPLETED``（左侧优先）。

    因此「已算出但需注意」（WARNING）比「算不出来」（INSUFFICIENT_DATA）**更严重**：
    后者说明该指标此段本就不适用/数据不够，前者说明口径或数据存在实际隐患。
    """
    got = rollup_status(
        ["COMPLETED", "WARNING", "INSUFFICIENT_DATA", "COMPLETED"],
        [None, "ANNUALIZATION_MISMATCH", "INSUFFICIENT_OBSERVATIONS", None],
    )
    assert got == "WARNING"  # WARNING(rank 2) 优先于 INSUFFICIENT_DATA(rank 3)

    got2 = rollup_status(
        ["COMPLETED", "INSUFFICIENT_DATA", "FAILED"],
        [None, "INSUFFICIENT_OBSERVATIONS", "COMPUTATION_ERROR"],
    )
    assert got2 == "FAILED"

    got3 = rollup_status(
        ["COMPLETED", "WARNING", "INVALIDATED"],
        [None, "ANNUALIZATION_MISMATCH", "DATA_LEAKAGE_DETECTED"],
    )
    assert got3 == "INVALIDATED"  # 最左优先


def test_rollup_ignores_advisory_warnings():
    """咨询性 WARNING（约定未批准）**不得**把段级状态拉成 WARNING。"""
    got = rollup_status(
        ["WARNING", "WARNING", "COMPLETED"],
        ["MAR_CONVENTION_UNRATIFIED", "TURNOVER_CONVENTION_UNRATIFIED", None],
    )
    assert got == "COMPLETED"


def test_rollup_ignores_not_applicable():
    """NOT_APPLICABLE 描述策略/样本性质，不是评估失败 -> 不升级。"""
    assert "NOT_APPLICABLE" in NON_ESCALATING_STATUSES
    got = rollup_status(
        ["NOT_APPLICABLE", "COMPLETED", "NOT_APPLICABLE"],
        ["NOT_RECOVERED_BY_END_OF_SAMPLE", None, "NO_LOSING_TRADES"],
    )
    assert got == "COMPLETED"


def test_rollup_without_reasons_still_escalates_warning():
    """未提供 reasons 时保守处理：WARNING 照常升级（不静默豁免）。"""
    assert rollup_status(["WARNING", "COMPLETED"]) == "WARNING"


def test_rollup_unknown_status_becomes_failed():
    assert rollup_status(["COMPLETED", "BOGUS"]) == "FAILED"


def test_rollup_all_not_applicable_is_completed():
    got = rollup_status(
        ["NOT_APPLICABLE"] * 3,
        ["ZERO_DRAWDOWN", "NO_LOSING_TRADES", "NO_WINNING_TRADES"],
    )
    assert got == "COMPLETED"


def test_rollup_invalidated_beats_everything():
    assert rollup_status(["FAILED", "INVALIDATED"], ["COMPUTATION_ERROR", None]) == "INVALIDATED"


def test_rollup_reasons_shorter_than_statuses_is_safe():
    got = rollup_status(["COMPLETED", "WARNING"], ["MAR_CONVENTION_UNRATIFIED"])
    # 第二个 WARNING 没有对应 reason -> 保守升级
    assert got == "WARNING"


# ======================================================================
# 契约不变式 I1–I8（schema.validate_metric_result）
# ======================================================================


def _m(**kw):
    base = {
        "value": 1.0,
        "status": "COMPLETED",
        "reason": None,
        "unit": "ratio",
        "method_version": "x@1.0.0",
        "ratification": "RATIFIED",
    }
    base.update(kw)
    return base


def test_invariant_ok_cases_produce_no_errors():
    assert validate_metric_result("m", _m()) == []
    assert validate_metric_result(
        "m", _m(status="WARNING", value=2.0, reason="MAR_CONVENTION_UNRATIFIED")
    ) == []
    assert validate_metric_result(
        "m", _m(status="NOT_APPLICABLE", value=None, reason="ZERO_DRAWDOWN",
                ratification="NOT_APPLICABLE")
    ) == []


def test_invariant_i2_completed_requires_finite_value():
    errs = validate_metric_result("m", _m(value=None))
    assert any("I2" in e for e in errs)


def test_invariant_i2_warning_requires_value_kept():
    errs = validate_metric_result("m", _m(status="WARNING", value=None, reason="R"))
    assert any("I2" in e for e in errs)


def test_invariant_i3_null_status_requires_null_value_and_reason():
    errs = validate_metric_result("m", _m(status="FAILED", value=3.0, reason="COMPUTATION_ERROR"))
    assert any("I3" in e for e in errs)
    errs2 = validate_metric_result("m", _m(status="FAILED", value=None, reason=None))
    assert any("I3" in e for e in errs2)


def test_invariant_i4_failed_reason_must_be_controlled():
    errs = validate_metric_result("m", _m(status="FAILED", value=None, reason="whatever"))
    assert any("I4" in e for e in errs)


def test_invariant_i5_nan_never_allowed():
    errs = validate_metric_result("m", _m(value=float("nan")))
    assert any("I5" in e for e in errs)
    errs2 = validate_metric_result("m", _m(value=float("inf")))
    assert any("I5" in e for e in errs2)


def test_invariant_i6_requires_unit_and_method_version():
    assert any("I6" in e for e in validate_metric_result("m", _m(unit="")))
    assert any("I6" in e for e in validate_metric_result("m", _m(method_version="")))


def test_invariant_i7_ratification_must_be_controlled():
    errs = validate_metric_result("m", _m(ratification="PROBABLY"))
    assert any("I7" in e for e in errs)


def test_invariant_i8_completed_must_not_carry_reason():
    errs = validate_metric_result("m", _m(status="COMPLETED", reason="SOMETHING"))
    assert any("I8" in e for e in errs)


def test_missing_required_keys_reported():
    errs = validate_metric_result("m", {"value": 1.0})
    assert len(errs) >= 4
    assert all("缺少必需键" in e for e in errs)


def test_invalid_status_reported():
    errs = validate_metric_result("m", _m(status="DONE"))
    assert any("非法 status" in e for e in errs)
