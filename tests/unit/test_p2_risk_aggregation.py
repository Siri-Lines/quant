"""P2 Risk Aggregation Layer 最小测试（第一版）。

覆盖目标（**不是**完备性证明，而是「能跑 + 契约不变式不被违反」）：
  1. 每个指标的**状态机**：COMPLETED / WARNING / NOT_APPLICABLE /
     INSUFFICIENT_DATA / FAILED 的选择符合其声明的语义；
  2. **绝不出现 NaN/Inf 作为 value**（复用项目核心纪律）；
  3. ``aggregate_risk`` 编排形状恒定（key 集合固定，缺数据也不塌缩）；
  4. ``risk_verdict`` 只从受控词表取值；
  5. P2 **不重复实现** P1 指标（名字集合互不相交）。
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from quantlab.evaluation import build_input_from_arrays, risk
from quantlab.evaluation.metrics import PHASE1_METRICS, SUPPORTING_METRICS

pytestmark = pytest.mark.unit


def _mk(vals, *, start: str = "2024-01-01", freq: str = "1h", sc: float = 10000.0):
    idx = pd.date_range(start, periods=len(vals), freq=freq, tz="UTC")
    r = pd.Series(list(vals), index=idx, dtype="float64")
    eq = (1.0 + r).cumprod() * sc
    return build_input_from_arrays(
        equity=eq, returns=r, starting_capital=sc, segment="IS_Train", timeframe=freq
    )


def _random_inp(n: int = 300, seed: int = 11, sigma: float = 0.01):
    idx = pd.date_range("2024-01-01", periods=n, freq="1h", tz="UTC")
    r = pd.Series(np.random.default_rng(seed).normal(0.0, sigma, n), index=idx)
    eq = 10000.0 * (1.0 + r).cumprod()
    return build_input_from_arrays(
        equity=eq, returns=r, starting_capital=10000.0, segment="IS_Train", timeframe="1h"
    )


# ======================================================================
# 版本与边界
# ======================================================================


def test_p2_version_and_metrics_registered():
    assert risk.P2_VERSION.startswith("P2-RISK-")
    assert set(risk.P2_METRICS) == {
        "exposure",
        "leverage",
        "tail_risk",
        "risk_concentration",
        "risk_adjusted_aggregation",
    }


def test_p2_does_not_duplicate_p1_metrics():
    """P2 增量指标名与 P1（17 契约 + 8 支撑）**不得相交**（§6.1/§6.4）。"""
    p1 = set(PHASE1_METRICS) | set(SUPPORTING_METRICS)
    assert set(risk.P2_METRICS).isdisjoint(p1), (
        f"P2 重复实现了 P1 指标：{sorted(set(risk.P2_METRICS) & p1)}"
    )


def test_p2_out_of_scope_is_registered():
    for k in ("risk_of_ruin", "liquidity_risk", "funding_cost"):
        assert k in risk.P2_OUT_OF_SCOPE, f"{k} 未显式登记为范围外/暂不做"


# ======================================================================
# 1) exposure
# ======================================================================


def test_exposure_all_nonzero_bars_is_one():
    m = risk.exposure(_random_inp())
    assert m["status"] == "WARNING"
    assert m["value"] == pytest.approx(1.0)
    assert "近似" in m["caveat"]


def test_exposure_all_zero_returns_is_not_applicable():
    m = risk.exposure(_mk([0.0] * 50))
    assert m["status"] == "NOT_APPLICABLE"
    assert m["value"] is None
    assert m["reason"] == "ZERO_VOLATILITY"


def test_exposure_partial(tmp_path):
    vals = [0.01] * 10 + [0.0] * 30
    m = risk.exposure(_mk(vals))
    assert m["value"] == pytest.approx(0.25)


def test_exposure_rejects_inf():
    m = risk.exposure(_mk([0.01, float("inf"), 0.02]))
    assert m["status"] == "FAILED"
    assert m["reason"] == "NON_FINITE_INPUT"


# ======================================================================
# 2) leverage
# ======================================================================


def test_leverage_completed_and_caveated():
    m = risk.leverage(_random_inp())
    assert m["status"] == "WARNING"
    assert m["value"] is not None and m["value"] > 0
    assert "不是真实杠杆" in m["caveat"]


def test_leverage_insufficient_data_on_single_observation():
    m = risk.leverage(_mk([0.01]))
    assert m["status"] == "INSUFFICIENT_DATA"
    assert m["reason"] == "INSUFFICIENT_OBSERVATIONS"


def test_leverage_zero_denominator():
    m = risk.leverage(_mk([0.0, 0.0, 0.0, 0.0]))
    assert m["status"] == "NOT_APPLICABLE"
    assert m["reason"] == "ZERO_DENOMINATOR"


# ======================================================================
# 3) tail_risk
# ======================================================================


def test_tail_risk_historical_var_and_cvar_ordering():
    m = risk.tail_risk(_random_inp(sigma=0.02), confidence=0.95)
    assert m["status"] == "COMPLETED"
    # VaR 与 CVaR 均为正损失量；CVaR（条件均值）必然 >= VaR（分位）
    assert m["cvar"] >= m["var"] >= 0.0
    assert m["worst_bar_return"] <= 0.0
    assert m["confidence"] == 0.95


def test_tail_risk_insufficient_data():
    m = risk.tail_risk(_mk([0.01]))
    assert m["status"] == "INSUFFICIENT_DATA"


def test_tail_risk_rejects_bad_confidence():
    m = risk.tail_risk(_random_inp(), confidence=1.5)
    assert m["status"] == "FAILED"
    assert m["reason"] == "INVALID_INPUT"


def test_tail_risk_is_not_parametrically_assumed():
    """均匀收益 ``[-0.5, 0.5]`` 的 5% 分位 ≈ -0.45 ⇒ 历史分位法 VaR ≈ 0.45。

    若实现误用正态假设，同样样本会得到远小于 0.45 的 VaR —— 本断言因此
    同时锁住「方法名」与「数值量级」。
    """
    vals = list(np.linspace(-0.5, 0.5, 201))
    m = risk.tail_risk(_mk(vals), confidence=0.95)
    assert m["status"] == "COMPLETED"
    assert m["method"].startswith("historical_quantile")
    assert m["var"] == pytest.approx(0.45, abs=0.02)


# ======================================================================
# 4) risk_concentration
# ======================================================================


def test_concentration_single_positive_bar_is_one():
    vals = [0.10] + [-0.001] * 19
    m = risk.risk_concentration(_mk(vals))
    assert m["status"] == "COMPLETED"
    assert m["value"] == pytest.approx(1.0)
    assert m["hhi"] == pytest.approx(1.0)


def test_concentration_no_positive_bars_not_applicable():
    m = risk.risk_concentration(_mk([-0.01] * 30))
    assert m["status"] == "NOT_APPLICABLE"
    assert m["reason"] == "NO_WINNING_TRADES"


def test_concentration_hhi_bounds():
    m = risk.risk_concentration(_random_inp())
    assert 0.0 < m["hhi"] <= 1.0
    assert m["top_bar_share"] <= 1.0
    assert "position concentration" in m["scope_note"]


# ======================================================================
# 5) risk_adjusted_aggregation
# ======================================================================


def test_aggregation_insufficient_when_p1_missing():
    m = risk.risk_adjusted_aggregation({})
    assert m["status"] == "INSUFFICIENT_DATA"
    assert m["value"] is None
    assert m["missing_inputs"]


def test_aggregation_computes_ratio_when_inputs_present():
    p1 = {
        "total_return": {"value": 0.20},
        "turnover": {"value": 4.0},
        "calmar": {"value": 1.5},
        "max_drawdown_duration": {"value": 10.0},
        "recovery_time": {"value": 5.0},
    }
    m = risk.risk_adjusted_aggregation(p1)
    assert m["status"] == "COMPLETED"
    assert m["value"] == pytest.approx(0.05)
    assert m["parts"]["calmar_over_mdd_duration"] == pytest.approx(0.15)
    assert m["parts"]["recovery_to_dd_ratio"] == pytest.approx(0.5)


def test_aggregation_zero_denominator_flagged_not_guessed():
    p1 = {
        "total_return": {"value": 0.20},
        "turnover": {"value": 0.0},
    }
    m = risk.risk_adjusted_aggregation(p1)
    assert m["status"] == "INSUFFICIENT_DATA"
    assert any("turnover=0" in x for x in m["missing_inputs"])


# ======================================================================
# 编排
# ======================================================================


def test_aggregate_risk_shape_is_constant_across_inputs():
    a = risk.aggregate_risk(_random_inp(), {})
    b = risk.aggregate_risk(_mk([0.01]), {})
    assert set(a["metrics"]) == set(b["metrics"]) == set(risk.P2_METRICS)
    for blk in (a, b):
        assert blk["layer"] == "P2"
        assert blk["p2_version"] == risk.P2_VERSION
        assert set(blk["metric_status_counts"]) >= {"COMPLETED", "FAILED"}


def test_aggregate_risk_has_no_nonfinite_values():
    blk = risk.aggregate_risk(_random_inp(), {})
    for name, m in blk["metrics"].items():
        v = m["value"]
        if v is not None:
            assert math.isfinite(float(v)), f"{name} 产出了非有限值 {v}"


def test_aggregate_risk_metadata_completeness_reported():
    blk = risk.aggregate_risk(_random_inp(), {})
    assert isinstance(blk["metadata_completeness"], dict)
    assert set(blk["metadata_completeness"]) == set(risk.P2_METRICS)
    assert blk["release_note"].startswith("P2 第一版")


def test_risk_verdict_vocabulary_is_controlled():
    allowed = {
        "LOW_RISK_SIGNAL",
        "ELEVATED_TAIL_RISK",
        "CONCENTRATION_DEPENDENT",
        "INSUFFICIENT_EVIDENCE",
    }
    blk = risk.aggregate_risk(_random_inp(sigma=0.06), {})
    v = risk.risk_verdict(blk)
    assert v["verdict"] in allowed
    assert set(v["all_signals"]) <= allowed
    assert v["ratification"] == "UNRATIFIED"


def test_risk_verdict_flags_heavy_tail():
    """左尾质量 > 5%：``[0.001]*90 + [-0.30]*10`` ⇒ 5% 分位落进尾部 ⇒ VaR > 0.05。

    注意：5% 分位需要**至少 5% 的观测**落在尾部才会被取到 —— 105 根里只有
    5 根重尾时（4.8%）分位仍落在正常 bar 上。这不是缺陷，是历史分位法的
    定义；本用例因此显式把尾部质量提到 10%。
    """
    vals = [0.001] * 90 + [-0.30] * 10
    blk = risk.aggregate_risk(_mk(vals), {})
    assert blk["metrics"]["tail_risk"]["value"] > 0.05
    v = risk.risk_verdict(blk)
    assert v["verdict"] == "ELEVATED_TAIL_RISK"


def test_tail_risk_zero_variance_is_not_applicable():
    """零方差输入：VaR == 0 属「正确地无定义」，必须 NOT_APPLICABLE 而非 COMPLETED 0。"""
    m = risk.tail_risk(_mk([0.0] * 50))
    assert m["status"] == "NOT_APPLICABLE"
    assert m["value"] is None
    assert m["reason"] == "ZERO_VOLATILITY"


def test_risk_verdict_insufficient_when_no_tail():
    """全零收益：尾部不可算（NOT_APPLICABLE）⇒ 结论必须是 INSUFFICIENT_EVIDENCE。"""
    blk = risk.aggregate_risk(_mk([0.0] * 10), {})
    v = risk.risk_verdict(blk)
    assert blk["metrics"]["tail_risk"]["status"] == "NOT_APPLICABLE"
    assert v["verdict"] == "INSUFFICIENT_EVIDENCE"
    assert "LOW_RISK_SIGNAL" not in v["all_signals"]


def test_low_risk_signal_never_coexists_with_risk_signals():
    """``LOW_RISK_SIGNAL`` 是「未发现风险」的结论，**不得**与风险信号并列。"""
    for vals in (
        [0.001] * 100 + [-0.30] * 5,      # 重尾
        [0.10] + [-0.001] * 19,           # 高集中
        list(np.random.default_rng(3).normal(0, 0.001, 200)),
    ):
        v = risk.risk_verdict(risk.aggregate_risk(_mk(vals), {}))
        if "LOW_RISK_SIGNAL" in v["all_signals"]:
            assert v["all_signals"] == ["LOW_RISK_SIGNAL"], v
