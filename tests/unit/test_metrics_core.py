"""单元测试：17 个契约指标的数值正确性。

每个指标都用**可手算的合成输入**验证，而不是「跑一遍看输出像不像」。
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from conftest import make_equity, make_index, make_trades

from quantlab.evaluation import (
    PHASE1_METRICS,
    EvaluationInput,
    build_input_from_arrays,
    metrics,
    resolve_annualization,
)
from quantlab.evaluation.contracts import YEAR_DAYS

pytestmark = pytest.mark.unit


@pytest.fixture
def af():
    return resolve_annualization("1h")


# ======================================================================
# 年化：授权 §3 的 4 个既定值
# ======================================================================


@pytest.mark.parametrize(
    "tf,expected",
    [("1D", 365.0), ("4h", 2190.0), ("1h", 8760.0), ("15m", 35040.0)],
)
def test_annualization_convention_is_365_days(tf, expected):
    info = resolve_annualization(tf)
    assert info.factor == pytest.approx(expected, rel=1e-12)
    assert YEAR_DAYS == 365
    # `source` 记录的是**实际驱动计算的规范写法**（已归一为小写），
    # 用户原始写法保留在 `timeframe_input` 中 —— 二者都不丢，才可审计。
    assert info.source == f"configured_timeframe:{tf.lower()}"
    assert info.timeframe_input == tf


def test_annualization_never_uses_365_25():
    """明确钉死：不得使用 365.25。"""
    assert resolve_annualization("1D").factor == 365.0
    assert resolve_annualization("1h").factor != 365.25 * 24


# ======================================================================
# Total Return / CAGR
# ======================================================================


def test_total_return_uses_explicit_starting_capital():
    """授权 §13：分母必须是显式 starting_capital，**不得**用 equity[0]。"""
    idx = make_index(3)
    # equity[0] != starting_capital（模拟首根已扣手续费）
    eq = pd.Series([9985.02, 10100.0, 10230.0], index=idx)
    r = eq.pct_change()
    inp = build_input_from_arrays(
        equity=eq, returns=r, starting_capital=10000.0, segment="IS_Train", timeframe="1h"
    )
    m = metrics.total_return(inp)
    assert m["status"] == "COMPLETED"
    assert m["value"] == pytest.approx(10230.0 / 10000.0 - 1.0, rel=1e-15)
    # 若错误地用 equity[0] 作分母会得到不同值 —— 断言两者不等，证明测试有区分力
    assert m["value"] != pytest.approx(10230.0 / 9985.02 - 1.0, rel=1e-9)
    assert m["denominator_source"] == "explicit_starting_capital"


def test_total_return_missing_starting_capital_is_failed_not_nan():
    idx = make_index(3)
    eq = pd.Series([100.0, 101.0, 102.0], index=idx)
    inp = build_input_from_arrays(
        equity=eq, returns=eq.pct_change(), starting_capital=0.0,
        segment="IS_Train", timeframe="1h",
    )
    m = metrics.total_return(inp)
    assert m["status"] == "FAILED"
    assert m["value"] is None
    assert m["reason"] == "MISSING_STARTING_CAPITAL"


def test_cagr_annualizes_over_actual_span():
    idx = pd.date_range("2024-01-01", periods=8761, freq="1h", tz="UTC")  # 恰好 365 天
    eq = pd.Series(np.linspace(10000.0, 12100.0, len(idx)), index=idx)
    inp = build_input_from_arrays(
        equity=eq, returns=eq.pct_change(), starting_capital=10000.0,
        segment="IS_Train", timeframe="1h",
    )
    m = metrics.cagr(inp)
    assert m["status"] == "COMPLETED"
    # 恰好 1 年 -> CAGR == total_return
    assert m["value"] == pytest.approx(0.21, rel=1e-6)


# ======================================================================
# Annualized Return / Volatility
# ======================================================================


def test_annualized_return_is_mean_times_af(af):
    r = pd.Series([0.001, -0.002, 0.003, 0.0005], index=make_index(4))
    eq = pd.Series(np.cumprod(1 + r) * 10000.0, index=r.index)
    inp = build_input_from_arrays(
        equity=eq, returns=r, starting_capital=10000.0, segment="IS_Train", timeframe="1h"
    )
    m = metrics.annualized_return(inp, af)
    assert m["value"] == pytest.approx(float(np.mean(r.to_numpy())) * 8760.0, rel=1e-15)
    assert m["annualization"] == 8760.0


def test_volatility_is_sample_std_times_sqrt_af(af):
    r = pd.Series([0.001, -0.002, 0.003, 0.0005, -0.001], index=make_index(5))
    eq = pd.Series(np.cumprod(1 + r) * 10000.0, index=r.index)
    inp = build_input_from_arrays(
        equity=eq, returns=r, starting_capital=10000.0, segment="IS_Train", timeframe="1h"
    )
    m = metrics.volatility(inp, af)
    expected = float(r.std(ddof=1)) * math.sqrt(8760.0)
    assert m["value"] == pytest.approx(expected, rel=1e-15)
    assert m["volatility_estimator"] == "sample_std_ddof1"


def test_volatility_zero_volatility_is_not_applicable():
    """零波动 -> Sharpe 无定义（NOT_APPLICABLE），而不是除以 0 得 inf。"""
    n = 50
    eq = pd.Series([10000.0] * n, index=make_index(n))
    r = pd.Series([0.0] * n, index=eq.index)
    inp = build_input_from_arrays(
        equity=eq, returns=r, starting_capital=10000.0, segment="IS_Train", timeframe="1h"
    )
    m = metrics.sharpe(inp, resolve_annualization("1h"))
    assert m["status"] == "NOT_APPLICABLE"
    assert m["reason"] == "ZERO_VOLATILITY"
    assert m["value"] is None


# ======================================================================
# Sharpe / Sortino
# ======================================================================


def test_sharpe_formula(af):
    r = pd.Series([0.001, -0.002, 0.003, 0.0005, -0.001, 0.002], index=make_index(6))
    eq = pd.Series(np.cumprod(1 + r) * 10000.0, index=r.index)
    inp = build_input_from_arrays(
        equity=eq, returns=r, starting_capital=10000.0, segment="IS_Train", timeframe="1h"
    )
    m = metrics.sharpe(inp, af)
    expected = float(r.mean()) / float(r.std(ddof=1)) * math.sqrt(8760.0)
    assert m["value"] == pytest.approx(expected, rel=1e-15)
    assert m["risk_free_rate_annual"] == 0.0
    assert m["missing_handling"] == "dropna"


def test_sharpe_risk_free_is_annual_and_converted_per_bar(af):
    r = pd.Series([0.001, -0.002, 0.003, 0.0005, -0.001, 0.002], index=make_index(6))
    eq = pd.Series(np.cumprod(1 + r) * 10000.0, index=r.index)
    inp = build_input_from_arrays(
        equity=eq, returns=r, starting_capital=10000.0, segment="IS_Train", timeframe="1h"
    )
    m = metrics.sharpe(inp, af, risk_free=0.05)
    assert m["risk_free_rate_per_bar"] == pytest.approx(0.05 / 8760.0, rel=1e-15)
    expected = (float(r.mean()) - 0.05 / 8760.0) / float(r.std(ddof=1)) * math.sqrt(8760.0)
    assert m["value"] == pytest.approx(expected, rel=1e-14)


def test_sortino_mar_is_zero_and_marked_unratified(af):
    """授权 §2：MAR = 0.0，且必须显式标记 UNRATIFIED。"""
    r = pd.Series([0.001, -0.002, 0.003, -0.001, 0.002, -0.004], index=make_index(6))
    eq = pd.Series(np.cumprod(1 + r) * 10000.0, index=r.index)
    inp = build_input_from_arrays(
        equity=eq, returns=r, starting_capital=10000.0, segment="IS_Train", timeframe="1h"
    )
    m = metrics.sortino(inp, af)
    assert m["target_mar"] == 0.0
    assert m["target_mar_status"] == "UNRATIFIED"
    assert m["ratification"] == "UNRATIFIED"
    # WARNING 必须**保留数值**（已算出但需注意）
    assert m["status"] == "WARNING"
    assert m["value"] is not None
    arr = r.to_numpy()
    dd = float(np.sqrt(np.mean(np.minimum(arr - 0.0, 0.0) ** 2)))
    assert m["value"] == pytest.approx(float(np.mean(arr)) / dd * math.sqrt(8760.0), rel=1e-14)


def test_sortino_no_downside_is_not_applicable(af):
    r = pd.Series([0.001, 0.002, 0.003, 0.004, 0.005, 0.006], index=make_index(6))
    eq = pd.Series(np.cumprod(1 + r) * 10000.0, index=r.index)
    inp = build_input_from_arrays(
        equity=eq, returns=r, starting_capital=10000.0, segment="IS_Train", timeframe="1h"
    )
    m = metrics.sortino(inp, af)
    assert m["status"] == "NOT_APPLICABLE"
    assert m["reason"] == "NO_DOWNSIDE_OBSERVATIONS"
    assert m["value"] is None


# ======================================================================
# 回撤 / 持续期 / 恢复 / Calmar
# ======================================================================


def test_max_drawdown_signed_and_matches_manual():
    idx = make_index(6)
    eq = pd.Series([100.0, 120.0, 90.0, 95.0, 130.0, 125.0], index=idx)
    inp = build_input_from_arrays(
        equity=eq, returns=eq.pct_change(), starting_capital=100.0,
        segment="IS_Train", timeframe="1h",
    )
    m = metrics.max_drawdown(inp)
    # peak 120 -> trough 90 => -25%
    assert m["value"] == pytest.approx(-0.25, rel=1e-15)
    assert m["value"] < 0  # 带符号（负）
    assert m["signed"] is True
    assert m["basis"] == "equity_currency"


def test_max_drawdown_duration_and_recovery_days():
    idx = pd.date_range("2024-01-01", periods=5, freq="1D", tz="UTC")
    eq = pd.Series([100.0, 120.0, 90.0, 100.0, 121.0], index=idx)
    inp = build_input_from_arrays(
        equity=eq, returns=eq.pct_change(), starting_capital=100.0,
        segment="IS_Train", timeframe="1D",
    )
    dur = metrics.max_drawdown_duration(inp)
    # peak 2024-01-02 -> trough 2024-01-03 = 1 天
    assert dur["value"] == pytest.approx(1.0, rel=1e-12)
    assert dur["definition"] == "peak_to_trough_days_of_max_drawdown"

    rec = metrics.recovery_time(inp)
    # trough 01-03 -> 首次回到 >=120 是 01-05 = 2 天
    assert rec["value"] == pytest.approx(2.0, rel=1e-12)
    assert rec["recovered"] is True


def test_recovery_time_unrecovered_is_explicit_not_zero():
    """协议 §10：未恢复必须**显式**表达，绝不静默写 0。"""
    idx = pd.date_range("2024-01-01", periods=4, freq="1D", tz="UTC")
    eq = pd.Series([100.0, 120.0, 80.0, 90.0], index=idx)  # 至样本末未回到 120
    inp = build_input_from_arrays(
        equity=eq, returns=eq.pct_change(), starting_capital=100.0,
        segment="IS_Train", timeframe="1D",
    )
    m = metrics.recovery_time(inp)
    assert m["value"] is None
    assert m["status"] == "NOT_APPLICABLE"
    assert m["reason"] == "NOT_RECOVERED_BY_END_OF_SAMPLE"
    assert m["recovered"] is False
    assert m["statement"] == "Not recovered by end of sample."
    # 关键：不等于 0
    assert m["value"] != 0.0


def test_max_drawdown_zero_when_monotonic_increasing():
    idx = make_index(5)
    eq = pd.Series([100.0, 101.0, 102.0, 103.0, 104.0], index=idx)
    inp = build_input_from_arrays(
        equity=eq, returns=eq.pct_change(), starting_capital=100.0,
        segment="IS_Train", timeframe="1h",
    )
    assert metrics.max_drawdown(inp)["value"] == pytest.approx(0.0, abs=1e-15)
    dur = metrics.max_drawdown_duration(inp)
    assert dur["status"] == "NOT_APPLICABLE"
    assert dur["reason"] == "ZERO_DRAWDOWN"
    assert metrics.recovery_time(inp)["reason"] == "ZERO_DRAWDOWN"


def test_calmar_is_cagr_over_abs_mdd(base_input):
    c = metrics.cagr(base_input)
    d = metrics.max_drawdown(base_input)
    m = metrics.calmar(base_input, c, d)
    if m["status"] == "COMPLETED":
        assert m["value"] == pytest.approx(c["value"] / abs(d["value"]), rel=1e-14)


def test_calmar_zero_drawdown_is_not_applicable():
    idx = make_index(300)
    eq = pd.Series(np.linspace(100.0, 130.0, 300), index=idx)
    inp = build_input_from_arrays(
        equity=eq, returns=eq.pct_change(), starting_capital=100.0,
        segment="IS_Train", timeframe="1h",
    )
    c = metrics.cagr(inp)
    d = metrics.max_drawdown(inp)
    m = metrics.calmar(inp, c, d)
    assert m["status"] == "NOT_APPLICABLE"
    assert m["reason"] == "ZERO_DRAWDOWN"


# ======================================================================
# 交易级指标
# ======================================================================


def test_profit_factor_gross_profit_over_abs_gross_loss(base_input, trades_df):
    from dataclasses import replace

    inp = replace(base_input, trades=trades_df)
    m = metrics.profit_factor(inp)
    pnl = trades_df["PnL"]
    expected = pnl[pnl > 0].sum() / abs(pnl[pnl < 0].sum())
    assert m["value"] == pytest.approx(expected, rel=1e-14)
    assert m["pnl_basis"] == "net_of_fees"


def test_win_rate_average_win_average_loss(base_input, trades_df):
    from dataclasses import replace

    inp = replace(base_input, trades=trades_df)
    pnl = trades_df["PnL"]
    wr = metrics.win_rate(inp)
    assert wr["value"] == pytest.approx(float((pnl > 0).sum()) / len(pnl), rel=1e-15)
    assert wr["denominator"] == "closed_trades_with_valid_pnl"

    aw = metrics.average_win(inp)
    assert aw["value"] == pytest.approx(float(pnl[pnl > 0].mean()), rel=1e-15)
    al = metrics.average_loss(inp)
    assert al["value"] == pytest.approx(float(pnl[pnl < 0].mean()), rel=1e-15)
    assert al["value"] < 0


def test_trade_count_equals_closed_trades_and_exposes_caliber(base_input):
    from dataclasses import replace

    tr = make_trades([10.0, -5.0, 20.0, -8.0])
    inp = replace(base_input, trades=tr)
    m = metrics.trade_count(inp)
    assert m["value"] == 4.0
    assert m["numerator_definition"] == "closed_trades"
    assert m["closed_trades"] == 4
    assert m["open_trades"] == 0
    assert m["entries"] == 4
    assert m["exits"] == 4
    assert m["total_positions"] == 4


def test_open_trades_are_excluded_from_closed_metrics(base_input):
    from dataclasses import replace

    tr = make_trades([10.0, -5.0, 999.0, 999.0], status="Closed")
    tr.loc[2, "Status"] = "Open"
    tr.loc[3, "Status"] = "Open"
    inp = replace(base_input, trades=tr)
    m = metrics.trade_count(inp)
    assert m["closed_trades"] == 2
    assert m["open_trades"] == 2
    assert m["value"] == 2.0
    # 未平仓的 999 不得进入盈利统计
    pf = metrics.profit_factor(inp)
    assert pf["gross_profit"] == pytest.approx(10.0, rel=1e-15)


def test_no_losing_trades_profit_factor_not_applicable(base_input):
    from dataclasses import replace

    inp = replace(base_input, trades=make_trades([10.0, 20.0, 30.0]))
    m = metrics.profit_factor(inp)
    assert m["status"] == "NOT_APPLICABLE"
    assert m["reason"] == "NO_LOSING_TRADES"
    assert m["value"] is None
    assert m["gross_loss"] == 0.0


def test_no_winning_trades_average_win_not_applicable(base_input):
    from dataclasses import replace

    inp = replace(base_input, trades=make_trades([-10.0, -20.0]))
    m = metrics.average_win(inp)
    assert m["status"] == "NOT_APPLICABLE"
    assert m["reason"] == "NO_WINNING_TRADES"


def test_transaction_costs_are_disclosed_and_pnl_not_double_counted(base_input):
    """授权 §14：PnL 已含费用，不得重复扣。本指标是**独立披露**。"""
    from dataclasses import replace

    tr = make_trades([10.0, -5.0], fees=7.0)
    inp = replace(base_input, trades=tr)
    m = metrics.transaction_costs(inp)
    assert m["value"] == pytest.approx(4 * 7.0, rel=1e-15)  # 2 笔 × (entry+exit) × 7
    assert m["status"] == "COMPLETED"
    assert "Pnl" in m["double_counting_note"] or "PnL" in m["double_counting_note"]
    # PnL 求和不受费用影响
    assert tr["PnL"].sum() == pytest.approx(5.0, rel=1e-15)


def test_turnover_is_exposed_but_unratified(base_input):
    """授权 §5：项目无既有换手率定义 -> 必须标记 UNRATIFIED 并暴露定义字段。"""
    from dataclasses import replace

    tr = make_trades([10.0, -5.0], entry_prices=100.0, exit_prices=110.0, size=2.0)
    inp = replace(base_input, trades=tr)
    m = metrics.turnover(inp)
    for k in (
        "turnover_definition",
        "turnover_formula",
        "turnover_unit",
        "turnover_source",
        "turnover_status",
    ):
        assert k in m, f"缺少披露字段 {k}"
    assert m["turnover_status"] == "UNRATIFIED"
    assert m["ratification"] == "UNRATIFIED"
    assert m["status"] == "WARNING"
    # 计算 = sum(|size*entry| + |size*exit|) / mean(equity)
    traded = (2.0 * 100.0 + 2.0 * 110.0) * 2
    assert m["value"] == pytest.approx(traded / float(inp.equity.mean()), rel=1e-14)


def test_turnover_without_required_columns_is_insufficient_data(base_input):
    from dataclasses import replace

    tr = pd.DataFrame({"PnL": [1.0], "Status": ["Closed"]})
    inp = replace(base_input, trades=tr)
    m = metrics.turnover(inp)
    assert m["status"] == "INSUFFICIENT_DATA"
    assert m["reason"] == "MISSING_TRADE_COLUMN"
    assert m["turnover_status"] == "UNRATIFIED"


# ======================================================================
# 编排：17 个契约指标必须全部产出，且形状一致
# ======================================================================


def test_all_phase1_metrics_present_with_contract_shape(base_input):
    out = metrics.evaluate_all_metrics(base_input, PHASE1_METRICS)
    assert set(out) == set(PHASE1_METRICS)
    assert len(PHASE1_METRICS) == 17
    for name, m in out.items():
        for k in ("value", "status", "reason", "unit", "method_version", "ratification"):
            assert k in m, f"{name} 缺少 {k}"
        assert m["method_version"].startswith(name + "@")
        assert m["status"] in {
            "COMPLETED", "WARNING", "NOT_PERFORMED", "NOT_APPLICABLE",
            "INSUFFICIENT_DATA", "INVALIDATED", "FAILED",
        }
        if m["status"] in ("COMPLETED", "WARNING"):
            assert isinstance(m["value"], float) and math.isfinite(m["value"])
        else:
            assert m["value"] is None and m["reason"]
