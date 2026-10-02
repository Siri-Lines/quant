"""支撑性指标的行为测试（Phase 1.5 补齐）。

背景（审计缺口）
----------------
``SUPPORTING_METRICS`` 的 8 个指标在 Phase 1 结束时**零测试覆盖**，
但它们正是 Phase 2（DSR / 分布分析 / 风险指标整合）的**前置输入**：
一旦它们的口径或失败语义在第 1.5 阶段被无意改坏，Phase 2 会建立在不牢的地基上。

本文件对每个指标断言三件事：
  normal   —— 正常输入下 ``COMPLETED`` 且数值可复算 / 有符号与量纲意义；
  boundary —— 样本量或退化输入下的**显式**降级（不是 NaN、不是异常）；
  failure  —— 结构性坏输入下的 ``FAILED`` + 受控理由码。

并额外断言两个**跨指标不变式**：
  1. ``kurtosis_raw == kurtosis_excess + 3``（Pearson raw 与 Fisher excess 的定义关系）；
  2. 任一 ``COMPLETED`` 的支撑性指标都**不得**是 NaN / ±inf（失败契约）。
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from quantlab.evaluation import (
    DEFAULT_SORTINO_MAR,
    MIN_OBS,
    SORTINO_MAR_STATUS,
    ReasonCode,
    build_input_from_arrays,
    metrics,
    resolve_annualization,
)

pytestmark = pytest.mark.unit

#: 支撑性指标全集（与 SUPPORTING_METRICS 对齐；此处显式复制以避免测试依赖实现顺序）
SUPPORTING = (
    "downside_deviation",
    "average_drawdown",
    "longest_underwater_period",
    "skewness",
    "kurtosis_excess",
    "kurtosis_raw",
    "worst_period_return",
    "best_period_return",
)

#: 8 个收益观测（含正负），用于 normal 路径
RETURNS = [0.001, -0.002, 0.003, -0.004, 0.005, -0.006, 0.002, -0.001]


def _mk(vals, *, freq: str = "1h") -> object:
    """由收益序列构造 EvaluationInput（权益 = 累乘，保证与收益自洽）。"""
    idx = pd.date_range("2024-01-01", periods=len(vals), freq=freq, tz="UTC")
    r = pd.Series(list(vals), index=idx, dtype="float64")
    eq = (1.0 + r).cumprod() * 10000.0
    return build_input_from_arrays(
        equity=eq, returns=r, starting_capital=10000.0, segment="IS_Train", timeframe=freq
    )


def _call(name: str, inp) -> dict:
    """统一调用入口（把 ``af`` 参数差异收口在一处）。"""
    if name == "downside_deviation":
        return metrics.downside_deviation(inp, resolve_annualization(inp.timeframe or "1h"))
    return getattr(metrics, name)(inp)


@pytest.fixture
def inp():
    return _mk(RETURNS)


# ======================================================================
# 0) 全体不变量
# ======================================================================


@pytest.mark.parametrize("name", SUPPORTING)
def test_supporting_metric_completed_value_is_finite(name, inp):
    """COMPLETED 的支撑性指标**不得**返回 NaN / ±inf（失败契约的底线）。"""
    m = _call(name, inp)
    assert m["status"] == "COMPLETED", (name, m)
    assert m["value"] is not None
    assert math.isfinite(float(m["value"])), f"{name} 返回非有限值 {m['value']!r}"


@pytest.mark.parametrize("name", SUPPORTING)
def test_supporting_metric_result_shape_is_uniform(name, inp):
    """所有指标结果必须携带同一组元字段（口径可审计的最小集合）。"""
    m = _call(name, inp)
    for key in ("value", "status", "reason", "unit", "method_version"):
        assert key in m, f"{name} 缺少元字段 {key}"
    assert m["reason"] is None


@pytest.mark.parametrize("name", SUPPORTING)
def test_supporting_metric_is_in_declared_registry(name):
    """本文件覆盖的 8 个名字必须与实现登记的 ``SUPPORTING_METRICS`` 完全一致。"""
    from quantlab.evaluation import SUPPORTING_METRICS

    assert set(SUPPORTING) == set(SUPPORTING_METRICS)


# ======================================================================
# 1) downside_deviation
# ======================================================================


def test_downside_deviation_normal_and_mar_disclosure(inp):
    """下行偏差 = sqrt(mean(min(r-MAR,0)^2)) * sqrt(AF)，且**必须**披露 MAR 未批准。"""
    m = _call("downside_deviation", inp)
    r = np.array(RETURNS, dtype="float64")
    mar = DEFAULT_SORTINO_MAR
    expected = float(np.sqrt(np.mean(np.minimum(r - mar, 0.0) ** 2))) * math.sqrt(8760.0)
    assert m["value"] == pytest.approx(expected, rel=1e-12)
    # MAR 是本项目**未批准**的约定：必须随结果暴露，不能只存在于文档里
    assert m["target_mar"] == mar
    assert m["target_mar_status"] == SORTINO_MAR_STATUS == "UNRATIFIED"


def test_downside_deviation_boundary_min_obs():
    """恰好 MIN_OBS 个观测 -> COMPLETED；少一个 -> INSUFFICIENT_OBSERVATIONS。"""
    ok = metrics.downside_deviation(
        _mk([0.01, -0.01]), resolve_annualization("1h")
    )
    assert ok["status"] == "COMPLETED"
    assert ok["n_observations"] == MIN_OBS

    bad = metrics.downside_deviation(_mk([0.01]), resolve_annualization("1h"))
    assert bad["status"] == "INSUFFICIENT_DATA"
    assert bad["reason"] == ReasonCode.INSUFFICIENT_OBSERVATIONS.value


def test_downside_deviation_zero_when_no_shortfall():
    """全部收益都不低于 MAR -> 下行偏差恰为 0（不是 None、不是 NaN）。"""
    m = metrics.downside_deviation(_mk([0.01, 0.02, 0.03]), resolve_annualization("1h"))
    assert m["status"] == "COMPLETED"
    assert m["value"] == 0.0


def test_downside_deviation_non_finite_input_fails():
    """出现 ±inf -> FAILED / NON_FINITE_INPUT（**不得**静默丢弃）。"""
    m = metrics.downside_deviation(
        _mk([0.01, float("inf"), -0.02]), resolve_annualization("1h")
    )
    assert m["status"] == "FAILED"
    assert m["reason"] == ReasonCode.NON_FINITE_INPUT.value
    assert m["value"] is None


def test_downside_deviation_nan_is_dropped_not_failed():
    """NaN 收益按契约被**丢弃**而不是报错（与 ``_returns_array`` 语义一致）。

    已知披露缺口：本指标结果**未**回显被丢弃的观测数（``annualized_return`` 有
    ``returns_dropped``，此处没有）。本测试固定当前行为，缺口在 closure 报告中列为残留项。
    """
    m = metrics.downside_deviation(
        _mk([0.01, float("nan"), -0.02]), resolve_annualization("1h")
    )
    assert m["status"] == "COMPLETED"
    assert m["value"] > 0.0  # 负收益仍在，故下行偏差 > 0
    assert "returns_dropped" not in m, "若实现补上了该字段，请同步更新本断言与报告"


# ======================================================================
# 2) average_drawdown
# ======================================================================


def test_average_drawdown_normal_is_non_positive(inp):
    """平均回撤 = mean(drawdown | drawdown < 0)，必为 ≤ 0 且与 max_drawdown 同量纲。"""
    m = metrics.average_drawdown(inp)
    assert m["status"] == "COMPLETED"
    assert m["value"] <= 0.0
    mdd = metrics.max_drawdown(inp)
    assert abs(m["value"]) <= abs(mdd["value"]) + 1e-15


def test_average_drawdown_boundary_never_underwater():
    """从不水下 -> 恰为 0.0（定义显式声明），而不是 None。"""
    m = metrics.average_drawdown(_mk([0.001] * 6))
    assert m["status"] == "COMPLETED"
    assert m["value"] == 0.0
    assert "never underwater" in m["definition"]


def test_average_drawdown_failure_bad_drawdown_analysis(inp):
    """传入 ill-formed 的 drawdown 分析结果 -> FAILED / INVALID_INPUT（fail-closed）。"""
    m = metrics.average_drawdown(inp, {"ok": False})
    assert m["status"] == "FAILED"
    assert m["reason"] == ReasonCode.INVALID_INPUT.value


# ======================================================================
# 3) longest_underwater_period
# ======================================================================


def test_longest_underwater_period_normal(inp):
    m = metrics.longest_underwater_period(inp)
    assert m["status"] == "COMPLETED"
    assert m["value"] > 0.0
    assert m["unit"] == "days"
    # 期数不可能超过整个样本时长
    assert m["value"] <= inp.observations * (1 / 24) + 1e-9


def test_longest_underwater_period_boundary_zero_drawdown():
    """从不水下 -> NOT_APPLICABLE / ZERO_DRAWDOWN（不是 0 天，而是「不存在该事件」）。"""
    m = metrics.longest_underwater_period(_mk([0.001] * 6))
    assert m["status"] == "NOT_APPLICABLE"
    assert m["reason"] == ReasonCode.ZERO_DRAWDOWN.value
    assert m["value"] is None


def test_longest_underwater_period_failure_bad_drawdown_analysis(inp):
    m = metrics.longest_underwater_period(inp, {"ok": False})
    assert m["status"] == "FAILED"
    assert m["reason"] == ReasonCode.INVALID_INPUT.value


# ======================================================================
# 4-6) 矩：skewness / kurtosis_excess / kurtosis_raw
# ======================================================================


def test_skewness_matches_pandas_unbiased(inp):
    m = metrics.skewness(inp)
    assert m["status"] == "COMPLETED"
    assert m["value"] == pytest.approx(float(pd.Series(RETURNS).skew()), rel=1e-12)
    assert "unbiased" in m["estimator"]


def test_skewness_boundary_insufficient_observations():
    """偏度需要 ≥ 3 个观测；只有 2 个 -> INSUFFICIENT_OBSERVATIONS。"""
    m = metrics.skewness(_mk([0.01, 0.02]))
    assert m["status"] == "INSUFFICIENT_DATA"
    assert m["reason"] == ReasonCode.INSUFFICIENT_OBSERVATIONS.value


def test_skewness_degenerate_constant_returns_is_not_nan():
    """零方差收益是「退化但合法」的输入：不得泄漏 NaN。"""
    m = metrics.skewness(_mk([0.001] * 6))
    assert m["status"] == "COMPLETED"
    assert math.isfinite(float(m["value"]))


def test_kurtosis_excess_matches_pandas_fisher(inp):
    m = metrics.kurtosis_excess(inp)
    assert m["status"] == "COMPLETED"
    assert m["value"] == pytest.approx(float(pd.Series(RETURNS).kurt()), rel=1e-12)
    assert "Fisher" in m["estimator"]


def test_kurtosis_raw_is_excess_plus_three(inp):
    """**跨指标不变式**：Pearson raw = Fisher excess + 3（两指标必须同时成立）。"""
    raw = metrics.kurtosis_raw(inp)
    exc = metrics.kurtosis_excess(inp)
    assert raw["status"] == exc["status"] == "COMPLETED"
    assert raw["value"] - exc["value"] == pytest.approx(3.0, abs=1e-12)
    assert "Pearson" in raw["estimator"]


@pytest.mark.parametrize("fn", ["kurtosis_excess", "kurtosis_raw"])
def test_kurtosis_boundary_insufficient_observations(fn):
    """峰度需要 ≥ 4 个观测；3 个 -> INSUFFICIENT_OBSERVATIONS。"""
    m = getattr(metrics, fn)(_mk([0.01, 0.02, 0.03]))
    assert m["status"] == "INSUFFICIENT_DATA"
    assert m["reason"] == ReasonCode.INSUFFICIENT_OBSERVATIONS.value


def test_moments_failure_all_nan_returns():
    """全部 NaN -> 观测被丢空 -> INSUFFICIENT_OBSERVATIONS（不是 COMPUTATION_ERROR）。"""
    m = metrics.skewness(_mk([float("nan")] * 4))
    assert m["status"] == "INSUFFICIENT_DATA"
    assert m["reason"] == ReasonCode.INSUFFICIENT_OBSERVATIONS.value


# ======================================================================
# 7-8) worst_period_return / best_period_return
# ======================================================================


def test_worst_and_best_period_return_normal(inp):
    w = metrics.worst_period_return(inp)
    b = metrics.best_period_return(inp)
    assert w["status"] == b["status"] == "COMPLETED"
    assert w["value"] == min(RETURNS)
    assert b["value"] == max(RETURNS)
    assert w["value"] <= b["value"]


def test_worst_and_best_period_return_boundary_single_observation():
    """单观测下两者相等（边界但良定义，不是 INSUFFICIENT_DATA）。"""
    w = metrics.worst_period_return(_mk([0.004]))
    b = metrics.best_period_return(_mk([0.004]))
    assert w["status"] == b["status"] == "COMPLETED"
    assert w["value"] == b["value"] == 0.004


@pytest.mark.parametrize(
    "fn", ["worst_period_return", "best_period_return"]
)
def test_period_return_failure_paths(fn):
    """两条失败路径各自对应不同理由码：空样本 vs 非有限值。"""
    empty = getattr(metrics, fn)(_mk([float("nan"), float("nan")]))
    assert empty["status"] == "INSUFFICIENT_DATA"
    assert empty["reason"] == ReasonCode.INSUFFICIENT_OBSERVATIONS.value

    inf_case = getattr(metrics, fn)(_mk([0.01, float("inf")]))
    assert inf_case["status"] == "FAILED"
    assert inf_case["reason"] == ReasonCode.NON_FINITE_INPUT.value
    assert inf_case["value"] is None


# ======================================================================
# 9) 与 Phase 1 主指标集的关系：支撑性指标必须能被一并评估
# ======================================================================


def test_supporting_metrics_evaluate_together_with_phase1(inp):
    """39 项一起评估时，支撑性指标**不得**拖垮主指标（单指标失败不传染）。"""
    from quantlab.evaluation import PHASE1_METRICS, SUPPORTING_METRICS, evaluate_all_metrics

    out = evaluate_all_metrics(inp, PHASE1_METRICS + SUPPORTING_METRICS)
    assert set(out) == set(PHASE1_METRICS + SUPPORTING_METRICS)
    for name in SUPPORTING:
        assert out[name]["status"] in ("COMPLETED", "NOT_APPLICABLE", "INSUFFICIENT_DATA")
        assert out[name]["value"] is None or math.isfinite(float(out[name]["value"]))
