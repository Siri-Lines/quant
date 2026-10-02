"""单元测试：负面/退化输入（授权 §17 明确要求的那一组）。

核心主张：**任何无法计算的情形都不得变成 NaN**，
必须是 ``value=None`` + 受控 ``status`` + 显式 ``reason``。
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from conftest import make_index, make_trades

from quantlab.evaluation import (
    PHASE1_METRICS,
    NonFiniteValueError,
    build_input_from_arrays,
    dumps_strict,
    evaluate_all_metrics,
    evaluate_segment,
    resolve_annualization,
    validate_input,
)
from quantlab.evaluation import metrics

pytestmark = pytest.mark.unit

VALUE_STATUSES = {"COMPLETED", "WARNING"}


def _assert_never_nan(result: dict) -> None:
    """统一断言：绝无 NaN / inf，且值-状态双向绑定。"""
    v = result["value"]
    if v is not None:
        assert isinstance(v, float), f"value 应为 float，实际 {type(v)}"
        assert math.isfinite(v), f"value 非有限: {v!r}"
        assert result["status"] in VALUE_STATUSES
    else:
        assert result["status"] not in VALUE_STATUSES
        assert result["reason"], "非取值状态必须有 reason"


@pytest.fixture
def af():
    return resolve_annualization("1h")


# ======================================================================
# 空 / 单点 序列
# ======================================================================


def test_empty_equity_and_returns(af):
    idx = pd.DatetimeIndex([], tz="UTC")
    eq = pd.Series([], index=idx, dtype="float64")
    r = pd.Series([], index=idx, dtype="float64")
    inp = build_input_from_arrays(
        equity=eq, returns=r, starting_capital=10000.0, segment="IS_Train", timeframe="1h"
    )
    errs = validate_input(inp)
    assert any("EMPTY_SERIES" in e for e in errs)

    seg = evaluate_segment(inp, _ctx())
    assert seg["evaluation_status"] == "FAILED"
    assert seg["failure_reason"]
    for name, m in seg["metrics"].items():
        assert m["value"] is None, f"{name} 不应有值"
        assert m["reason"] == "INVALID_INPUT"


def _ctx():
    from quantlab.evaluation import EvaluationContext, RESEARCH_PHASE

    return EvaluationContext(
        timeframe="1h", symbol="BTC/USDT:USDT", data_version="d",
        configuration_version="c", code_version="k", phase=RESEARCH_PHASE,
    )


def test_single_observation(af):
    idx = make_index(1)
    eq = pd.Series([10000.0], index=idx)
    r = pd.Series([0.0], index=idx)
    inp = build_input_from_arrays(
        equity=eq, returns=r, starting_capital=10000.0, segment="IS_Train", timeframe="1h"
    )
    # 单点：total_return 可为 0（有定义），但 std 类指标必须 INSUFFICIENT_DATA
    tr = metrics.total_return(inp)
    _assert_never_nan(tr)
    assert tr["value"] == pytest.approx(0.0)

    for fn, name in (
        (lambda: metrics.sharpe(inp, af), "sharpe"),
        (lambda: metrics.volatility(inp, af), "volatility"),
        (lambda: metrics.sortino(inp, af), "sortino"),
    ):
        m = fn()
        _assert_never_nan(m)
        assert m["status"] == "INSUFFICIENT_DATA"
        assert m["reason"] == "INSUFFICIENT_OBSERVATIONS"
        assert m["min_obs"] == 2

    mdd = metrics.max_drawdown(inp)
    _assert_never_nan(mdd)
    assert mdd["status"] == "FAILED"
    assert mdd["reason"] == "INVALID_INPUT"


# ======================================================================
# NaN / inf 输入
# ======================================================================


def test_nan_in_returns_is_dropped_and_counted(af):
    idx = make_index(6)
    r = pd.Series([0.001, np.nan, -0.002, 0.003, np.nan, 0.0005], index=idx)
    eq = pd.Series(np.cumprod(1 + r.fillna(0.0)) * 10000.0, index=idx)
    inp = build_input_from_arrays(
        equity=eq, returns=r, starting_capital=10000.0, segment="IS_Train", timeframe="1h"
    )
    m = metrics.sharpe(inp, af)
    _assert_never_nan(m)
    assert m["status"] == "COMPLETED"
    assert m["returns_dropped"] == 2
    assert m["n_observations"] == 4
    expected = (
        float(np.nanmean(r.to_numpy())) / float(np.nanstd(r.to_numpy(), ddof=1)) * math.sqrt(8760.0)
    )
    assert m["value"] == pytest.approx(expected, rel=1e-13)


def test_nan_in_equity_is_non_finite_input(af):
    idx = make_index(5)
    eq = pd.Series([100.0, np.nan, 102.0, 103.0, 104.0], index=idx)
    r = pd.Series([0.0] * 5, index=idx)
    inp = build_input_from_arrays(
        equity=eq, returns=r, starting_capital=100.0, segment="IS_Train", timeframe="1h"
    )
    errs = validate_input(inp)
    assert any("NON_FINITE_INPUT" in e for e in errs)
    m = metrics.max_drawdown(inp)
    _assert_never_nan(m)
    assert m["status"] == "FAILED"
    assert m["reason"] == "INVALID_INPUT"


def test_infinite_returns_is_failed_not_inf(af):
    idx = make_index(5)
    r = pd.Series([0.001, np.inf, -0.002, 0.003, 0.0005], index=idx)
    eq = pd.Series(np.linspace(100.0, 105.0, 5), index=idx)
    inp = build_input_from_arrays(
        equity=eq, returns=r, starting_capital=100.0, segment="IS_Train", timeframe="1h"
    )
    errs = validate_input(inp)
    assert any("NON_FINITE_INPUT" in e for e in errs)
    m = metrics.sharpe(inp, af)
    _assert_never_nan(m)
    assert m["status"] == "FAILED"
    assert m["reason"] == "NON_FINITE_INPUT"


def test_infinite_equity_does_not_yield_inf_mdd():
    idx = make_index(4)
    eq = pd.Series([100.0, np.inf, 90.0, 95.0], index=idx)
    inp = build_input_from_arrays(
        equity=eq, returns=pd.Series([0.0] * 4, index=idx), starting_capital=100.0,
        segment="IS_Train", timeframe="1h",
    )
    m = metrics.max_drawdown(inp)
    _assert_never_nan(m)
    assert m["status"] == "FAILED"


# ======================================================================
# 时间戳问题
# ======================================================================


def test_naive_timestamp_rejected():
    idx = pd.date_range("2024-01-01", periods=5, freq="1h")  # tz-naive
    eq = pd.Series([100.0, 101.0, 102.0, 103.0, 104.0], index=idx)
    inp = build_input_from_arrays(
        equity=eq, returns=eq.pct_change(), starting_capital=100.0,
        segment="IS_Train", timeframe="1h",
    )
    errs = validate_input(inp)
    assert any("NAIVE_TIMESTAMP" in e for e in errs)


def test_non_datetime_index_rejected():
    idx = pd.RangeIndex(5)  # 危险：会被 pd.DatetimeIndex 当纳秒 epoch -> 1970 假时间
    eq = pd.Series([100.0, 101.0, 102.0, 103.0, 104.0], index=idx)
    inp = build_input_from_arrays(
        equity=eq, returns=eq.pct_change(), starting_capital=100.0,
        segment="IS_Train", timeframe="1h",
    )
    errs = validate_input(inp)
    assert any("INVALID_INPUT" in e and "DatetimeIndex" in e for e in errs)


def test_non_monotonic_timestamps_rejected():
    idx = pd.DatetimeIndex(
        ["2024-01-03", "2024-01-01", "2024-01-02", "2024-01-04", "2024-01-05"], tz="UTC"
    )
    eq = pd.Series([100.0, 101.0, 102.0, 103.0, 104.0], index=idx)
    inp = build_input_from_arrays(
        equity=eq, returns=eq.pct_change(), starting_capital=100.0,
        segment="IS_Train", timeframe="1h",
    )
    errs = validate_input(inp)
    assert any("NON_MONOTONIC_INDEX" in e for e in errs)


def test_duplicate_timestamps_rejected():
    idx = pd.DatetimeIndex(["2024-01-01", "2024-01-01", "2024-01-02"], tz="UTC")
    eq = pd.Series([100.0, 101.0, 102.0], index=idx)
    inp = build_input_from_arrays(
        equity=eq, returns=eq.pct_change(), starting_capital=100.0,
        segment="IS_Train", timeframe="1h",
    )
    errs = validate_input(inp)
    assert any("DUPLICATE_INDEX" in e for e in errs)


def test_segment_unknown_rejected():
    idx = make_index(5)
    eq = pd.Series(np.linspace(100.0, 104.0, 5), index=idx)
    inp = build_input_from_arrays(
        equity=eq, returns=eq.pct_change(), starting_capital=100.0,
        segment="NOT_A_SEGMENT", timeframe="1h",
    )
    errs = validate_input(inp)
    assert any("INVALID_INPUT" in e for e in errs)


def test_returns_length_mismatch_rejected():
    idx = make_index(5)
    eq = pd.Series([100.0] * 5, index=idx)
    r = pd.Series([0.0] * 3, index=idx[:3])
    inp = build_input_from_arrays(
        equity=eq, returns=r, starting_capital=100.0, segment="IS_Train", timeframe="1h"
    )
    errs = validate_input(inp)
    assert any("长度" in e for e in errs)


def test_missing_timeframe_refuses_to_infer_annualization():
    """授权 §3：配置 timeframe 已知时不得从索引推断；未提供则**拒绝**。"""
    from quantlab.evaluation import EvaluationInputError

    idx = pd.date_range("2024-01-01", periods=10, freq="1D", tz="UTC")
    eq = pd.Series(np.linspace(100.0, 110.0, 10), index=idx)
    inp = build_input_from_arrays(
        equity=eq, returns=eq.pct_change(), starting_capital=100.0,
        segment="IS_Train", timeframe=None,
    )
    with pytest.raises(EvaluationInputError, match="timeframe 未提供"):
        inp.annualization()


def test_annualization_mismatch_produces_warning_not_silence():
    """索引推断的年化与配置不符 -> WARNING + 受控理由，权威值取配置。"""
    idx = pd.date_range("2024-01-01", periods=100, freq="4h", tz="UTC")
    eq = pd.Series(np.linspace(100.0, 120.0, 100), index=idx)
    r = eq.pct_change()
    inp = build_input_from_arrays(
        equity=eq, returns=r, starting_capital=100.0, segment="IS_Train", timeframe="1h",
    )
    af = inp.annualization()
    assert af.factor == 8760.0  # 权威值 = 配置
    assert af.observed_factor is not None
    assert af.agreement is False
    m = metrics.sharpe(inp, af)
    assert m["status"] == "WARNING"
    assert m["reason"] == "ANNUALIZATION_MISMATCH"
    assert m["value"] is not None  # 仍给出数值


# ======================================================================
# 交易表问题
# ======================================================================


def test_insufficient_trades_no_trades(base_input):
    m = metrics.profit_factor(base_input)  # trades=None
    _assert_never_nan(m)
    assert m["status"] == "INSUFFICIENT_DATA"
    assert m["reason"] == "NO_TRADES"
    assert metrics.win_rate(base_input)["reason"] == "NO_TRADES"
    assert metrics.trade_count(base_input)["reason"] == "NO_TRADES"
    assert metrics.transaction_costs(base_input)["reason"] == "NO_TRADES"


def test_empty_trades_dataframe(base_input):
    from dataclasses import replace

    inp = replace(base_input, trades=pd.DataFrame({"PnL": [], "Status": []}))
    m = metrics.profit_factor(inp)
    _assert_never_nan(m)
    assert m["status"] == "INSUFFICIENT_DATA"
    assert m["reason"] == "NO_TRADES"


def test_missing_pnl_column_is_failed(base_input):
    from dataclasses import replace

    inp = replace(base_input, trades=pd.DataFrame({"Status": ["Closed"]}))
    m = metrics.profit_factor(inp)
    _assert_never_nan(m)
    assert m["status"] == "FAILED"
    assert m["reason"] == "MISSING_TRADE_COLUMN"
    errs = validate_input(inp)
    assert any("MISSING_TRADE_COLUMN" in e for e in errs)


def test_trades_not_dataframe_is_rejected(base_input):
    from dataclasses import replace

    inp = replace(base_input, trades=[1, 2, 3])  # type: ignore[arg-type]
    errs = validate_input(inp)
    assert any("INVALID_INPUT" in e for e in errs)
    m = metrics.trade_count(inp)
    _assert_never_nan(m)
    assert m["status"] == "INSUFFICIENT_DATA"


# ======================================================================
# 失败的指标不得污染其他指标
# ======================================================================


def test_one_bad_metric_does_not_break_others(base_input):
    """除结构性输入错误外，单指标异常不阻断其余指标。"""
    from dataclasses import replace

    inp = replace(base_input, trades=pd.DataFrame({"PnL": [], "Status": []}))
    out = evaluate_all_metrics(inp, PHASE1_METRICS)
    assert len(out) == 17
    assert out["sharpe"]["status"] == "COMPLETED"
    assert out["trade_count"]["status"] == "INSUFFICIENT_DATA"


def test_all_metrics_never_emit_nan_under_hostile_inputs(base_input):
    """混合攻击：NaN + inf + 空交易表 + 零波动。"""
    from dataclasses import replace

    idx = make_index(10)
    eq = pd.Series([100.0] * 10, index=idx)          # 零波动
    r = pd.Series([0.0] * 9 + [np.nan], index=idx)   # 含 NaN
    inp = EvaluationInputWith(
        equity=eq, returns=r, starting_capital=100.0, segment="IS_Train",
        trades=pd.DataFrame({"PnL": [], "Status": []}), timeframe="1h",
    )
    out = evaluate_all_metrics(inp, PHASE1_METRICS)
    for name, m in out.items():
        _assert_never_nan(m)
        assert not (isinstance(m["value"], float) and math.isnan(m["value"])), name


def EvaluationInputWith(**kw):
    inp = build_input_from_arrays(
        equity=kw["equity"], returns=kw["returns"],
        starting_capital=kw["starting_capital"], segment=kw["segment"],
        timeframe=kw["timeframe"],
    )
    from dataclasses import replace

    return replace(inp, trades=kw.get("trades"))


# ======================================================================
# 严格 JSON：非有限值必须**写盘前**炸掉
# ======================================================================


def test_strict_json_rejects_nan():
    with pytest.raises(NonFiniteValueError, match="非有限"):
        dumps_strict({"a": {"b": float("nan")}})


def test_strict_json_rejects_infinity():
    with pytest.raises(NonFiniteValueError):
        dumps_strict({"x": [1.0, float("inf")]})


def test_strict_json_rejects_negative_infinity():
    with pytest.raises(NonFiniteValueError):
        dumps_strict([{"y": float("-inf")}])


def test_strict_json_rejects_numpy_nan():
    with pytest.raises(NonFiniteValueError):
        dumps_strict({"v": np.float64("nan")})


def test_strict_json_rejects_numpy_float32_inf():
    with pytest.raises(NonFiniteValueError):
        dumps_strict({"v": np.float32("inf")})


def test_strict_json_allows_none_and_finite():
    txt = dumps_strict({"a": None, "b": 0.0, "c": [1, 2.5], "d": "x"})
    assert '"a": null' in txt
    assert "NaN" not in txt


def test_strict_json_error_reports_path():
    with pytest.raises(NonFiniteValueError, match=r"\$\.seg\.metrics\.sharpe\.value"):
        dumps_strict({"seg": {"metrics": {"sharpe": {"value": float("nan")}}}})


def test_write_evaluation_json_fails_closed_and_writes_nothing(tmp_path):
    from quantlab.evaluation import SchemaValidationError, write_evaluation_json

    target = tmp_path / "should_not_exist.json"
    payload = {
        "evaluation_schema_version": "EVAL-1.0.0",
        "metric_method_version": "METRICS-1.0.0",
        "generated_at": "2026-01-01T00:00:00+00:00",
        "data_version": "d",
        "configuration_version": "c",
        "code_version": "k",
        "phase": "RESEARCH",
        "evaluation_tier": None,
        "segments": {
            "IS_Train": {
                "segment": "IS_Train",
                "evaluation_status": "COMPLETED",
                "metrics": {
                    "sharpe": {
                        "value": float("nan"),  # 非法
                        "status": "COMPLETED",
                        "reason": None,
                        "unit": "dimensionless",
                        "method_version": "sharpe@1.0.0",
                        "ratification": "RATIFIED",
                    }
                },
            }
        },
        "evaluation_status": "COMPLETED",
        "warnings": [],
        "failure_reason": None,
        "failure_conditions": [],
        "invalidation_flags": [],
        "metric_methods": {},
    }
    with pytest.raises((SchemaValidationError, NonFiniteValueError)):
        write_evaluation_json(target, payload)
    assert not target.exists(), "fail-closed 必须不落盘"
