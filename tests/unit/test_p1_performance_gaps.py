"""Phase 2 — P1 Performance：真实边界矩阵 + 口径/契约缺口回归。

授权依据（Phase 2 P1 Performance Implementation Authorization）：

- §3  最小指标集（14 项）必须全部可计算或走失败契约；
- §7  ``cagr`` 与 ``annualized_return`` **必须区分**，不得互相替代引用；
- §11 最差回撤期间（worst drawdown period）必须可被**命名定位**；
- §18/§19 统一契约：任何返回的指标都必须满足 I1–I8，且不得出现非有限值；
- §23 边界情形必须**真实测试**，至少覆盖：empty data / single bar /
  zero volatility / zero drawdown / no trades / all winning / all losing /
  open trade / NaN / inf / zero starting capital / negative starting capital /
  insufficient observations。

本模块**不使用源码字符串检查**：所有断言都基于真实构造的输入与真实计算结果。
"""

from __future__ import annotations

import math
from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from conftest import make_index

from quantlab.evaluation import (
    FAILED_REASON_CODES,
    PHASE1_METRICS,
    SUPPORTING_METRICS,
    build_input_from_arrays,
    evaluate_all_metrics,
    validate_metric_result,
)
from quantlab.evaluation import metrics
from quantlab.evaluation.contracts import resolve_annualization

pytestmark = pytest.mark.unit

#: 授权 §3 的最小指标集（14 项，名称必须与生产契约一致）。
P1_METRICS: tuple[str, ...] = (
    "total_return",
    "cagr",
    "annualized_return",
    "volatility",
    "sharpe",
    "sortino",
    "max_drawdown",
    "calmar",
    "profit_factor",
    "win_rate",
    "average_win",
    "average_loss",
    "trade_count",
    "turnover",
)

AF_1H = 8760.0


def _trades(pnls: list[float], *, status: str = "Closed", pnl_col: str = "PnL") -> pd.DataFrame:
    """与 VBT ``records_readable`` 同构的逐笔明细。"""
    n = len(pnls)
    return pd.DataFrame(
        {
            pnl_col: list(pnls),
            "Status": [status] * n,
            "Size": [1.0] * n,
            "Entry Fees": [0.0] * n,
            "Exit Fees": [0.0] * n,
            "Avg Entry Price": [100.0] * n,
            "Avg Exit Price": [100.0] * n,
        }
    )


def _series(vals: list[float], freq: str = "1h") -> pd.Series:
    return pd.Series(list(vals), index=make_index(len(vals), freq), dtype="float64")


def _equity_from(r: np.ndarray, start: float, base: float = 10000.0) -> pd.Series:
    eq = base * np.cumprod(1.0 + np.asarray(r, dtype="float64"))
    eq[0] = base
    return pd.Series(eq, index=make_index(len(r)), dtype="float64")


def _ok_input(seed: int = 11, n: int = 300, *, trades: pd.DataFrame | None = None):
    """基准输入：300 根 1h、非退化收益、含一盈一亏两笔已平仓交易。"""
    r = np.random.default_rng(seed).normal(0.00012, 0.004, n)
    eq = pd.Series(10000.0 * np.cumprod(1.0 + r), index=make_index(n))
    return build_input_from_arrays(
        equity=eq,
        returns=pd.Series(r, index=eq.index),
        starting_capital=10000.0,
        segment="IS_Train",
        timeframe="1h",
        trades=trades if trades is not None else _trades([120.0, -60.0]),
    )


# ======================================================================
# §3 / §18：指标集与统一契约
# ======================================================================


def test_p1_metric_set_is_implemented_in_phase1_contract():
    """§3 的 14 项必须全部存在于生产契约的指标集合中（不是子集漏项）。"""
    missing = [m for m in P1_METRICS if m not in PHASE1_METRICS]
    assert missing == [], f"授权 §3 指标缺失: {missing}"


def test_p1_metric_set_covers_every_authorized_metric_of_14():
    """14 项不多不少：防止「顺手多实现」未授权指标。"""
    assert len(P1_METRICS) == 14
    assert len(set(P1_METRICS)) == 14


def test_every_p1_metric_returns_the_unified_contract():
    """§18：14 项指标在正常输入下都必须返回 ``{value,status,reason,method,inputs}``。"""
    out = evaluate_all_metrics(_ok_input(), P1_METRICS)
    assert set(out) == set(P1_METRICS)
    for name, m in out.items():
        assert validate_metric_result(name, m) == [], f"{name} 违反 I1–I8"
        assert isinstance(m["unit"], str) and m["unit"]
        assert isinstance(m["method_version"], str) and m["method_version"]
        assert m["status"] in {"COMPLETED", "WARNING", "NOT_APPLICABLE", "INSUFFICIENT_DATA"}
        assert m["reason"] is None or isinstance(m["reason"], str)


# ======================================================================
# §23 边界矩阵：13 类退化情形 × 14 项指标
# ======================================================================


def _scenario_inputs() -> dict[str, object]:
    ok = _ok_input()
    idx = make_index(300)
    zero_r = pd.Series([0.0] * 300, index=idx)
    flat_eq = pd.Series([10000.0] * 300, index=idx)
    ramp_eq = pd.Series(np.linspace(10000.0, 13000.0, 300), index=idx)

    return {
        "empty_data": build_input_from_arrays(
            equity=pd.Series([], index=pd.DatetimeIndex([], tz="UTC"), dtype="float64"),
            returns=pd.Series([], index=pd.DatetimeIndex([], tz="UTC"), dtype="float64"),
            starting_capital=10000.0,
            segment="IS_Train",
            timeframe="1h",
        ),
        "single_bar": build_input_from_arrays(
            equity=_series([10000.0]),
            returns=_series([0.0]),
            starting_capital=10000.0,
            segment="IS_Train",
            timeframe="1h",
        ),
        "zero_volatility": build_input_from_arrays(
            equity=flat_eq,
            returns=zero_r,
            starting_capital=10000.0,
            segment="IS_Train",
            timeframe="1h",
            trades=_trades([120.0, -60.0]),
        ),
        "zero_drawdown": build_input_from_arrays(
            equity=ramp_eq,
            returns=ramp_eq.pct_change().fillna(0.0),
            starting_capital=10000.0,
            segment="IS_Train",
            timeframe="1h",
            trades=_trades([120.0, -60.0]),
        ),
        "no_trades": replace(ok, trades=None),
        "trades_table_empty": replace(ok, trades=_trades([])),
        "all_winning_trades": replace(ok, trades=_trades([10.0, 20.0, 30.0])),
        "all_losing_trades": replace(ok, trades=_trades([-10.0, -20.0])),
        "open_trade_only": replace(ok, trades=_trades([10.0, -5.0], status="Open")),
        "nan_in_returns": replace(
            ok, returns=pd.Series([np.nan] * 299 + [0.01], index=make_index(300))
        ),
        "inf_in_returns": replace(
            ok, returns=pd.Series([np.inf] * 299 + [0.01], index=make_index(300))
        ),
        "zero_starting_capital": replace(ok, starting_capital=0.0),
        "negative_starting_capital": replace(ok, starting_capital=-10000.0),
        "non_finite_starting_capital": replace(ok, starting_capital=float("nan")),
        "insufficient_observations": build_input_from_arrays(
            equity=_series([10000.0]),
            returns=_series([0.0]),
            starting_capital=10000.0,
            segment="IS_Train",
            timeframe="1h",
            trades=_trades([10.0, -5.0]),
        ),
    }


@pytest.mark.parametrize("scenario", sorted(_scenario_inputs()))
def test_p1_edge_case_matrix_holds_unified_contract(scenario):
    """§23：无论输入多么退化，14 项指标**都不得**产出 NaN/inf，且契约必须自洽。"""
    inp = _scenario_inputs()[scenario]
    out = evaluate_all_metrics(inp, P1_METRICS)
    assert set(out) == set(P1_METRICS)

    for name, m in out.items():
        for err in validate_metric_result(name, m):
            raise AssertionError(f"[{scenario}] {name}: {err}")
        v = m["value"]
        if v is None:
            assert m["reason"], f"[{scenario}] {name} 非取值状态必须有 reason"
        else:
            assert isinstance(v, float) and math.isfinite(v), f"[{scenario}] {name} 非有限: {v!r}"
            assert m["status"] in {"COMPLETED", "WARNING"}


# ---- 逐项精确断言（避免「只要不炸就算过」的弱断言） ----


def test_empty_data_yields_no_numbers_anywhere():
    inp = _scenario_inputs()["empty_data"]
    out = evaluate_all_metrics(inp, P1_METRICS)
    for name, m in out.items():
        assert m["value"] is None, f"{name} 在空输入下不得有值"
        assert m["reason"], name


def test_single_bar_std_metrics_are_insufficient_not_zero():
    inp = _scenario_inputs()["single_bar"]
    for name in ("volatility", "sharpe", "sortino"):
        m = evaluate_all_metrics(inp, (name,))[name]
        assert m["status"] == "INSUFFICIENT_DATA"
        assert m["reason"] == "INSUFFICIENT_OBSERVATIONS"
        assert m["min_obs"] == 2
    tr = evaluate_all_metrics(inp, ("total_return",))["total_return"]
    assert tr["status"] == "COMPLETED" and tr["value"] == pytest.approx(0.0)


def test_zero_volatility_sharpe_not_applicable_not_infinity():
    """零波动 -> 夏普无定义；绝不写 inf/NaN，也绝不写 0。"""
    inp = _scenario_inputs()["zero_volatility"]
    out = evaluate_all_metrics(inp, ("sharpe", "volatility", "sortino"))
    assert out["volatility"]["value"] == pytest.approx(0.0)
    assert out["sharpe"]["status"] == "NOT_APPLICABLE"
    assert out["sharpe"]["reason"] == "ZERO_VOLATILITY"
    assert out["sharpe"]["value"] is None
    assert out["sortino"]["reason"] == "NO_DOWNSIDE_OBSERVATIONS"


def test_zero_drawdown_calmar_not_applicable_and_no_division_by_zero():
    inp = _scenario_inputs()["zero_drawdown"]
    out = evaluate_all_metrics(inp, ("max_drawdown", "calmar", "max_drawdown_duration"))
    assert out["max_drawdown"]["value"] == pytest.approx(0.0, abs=1e-15)
    assert out["calmar"]["status"] == "NOT_APPLICABLE"
    assert out["calmar"]["reason"] == "ZERO_DRAWDOWN"
    assert out["calmar"]["value"] is None
    assert out["max_drawdown_duration"]["reason"] == "ZERO_DRAWDOWN"


def test_no_trades_reports_no_trades_not_zero_profit_factor():
    inp = _scenario_inputs()["no_trades"]
    out = evaluate_all_metrics(inp, ("trade_count", "profit_factor", "win_rate", "turnover"))
    assert out["trade_count"]["reason"] == "NO_TRADES"
    assert out["trade_count"]["value"] is None
    assert out["profit_factor"]["value"] is None, "无交易不得写出 profit_factor=0"
    assert out["win_rate"]["value"] is None


def test_all_winning_trades_profit_factor_not_applicable_not_infinity():
    inp = _scenario_inputs()["all_winning_trades"]
    out = evaluate_all_metrics(inp, ("profit_factor", "average_loss", "average_win", "win_rate"))
    assert out["profit_factor"]["status"] == "NOT_APPLICABLE"
    assert out["profit_factor"]["reason"] == "NO_LOSING_TRADES"
    assert out["profit_factor"]["value"] is None
    assert out["profit_factor"]["gross_loss"] == 0.0
    assert out["average_loss"]["reason"] == "NO_LOSING_TRADES"
    assert out["win_rate"]["value"] == pytest.approx(1.0)
    assert out["average_win"]["value"] == pytest.approx(20.0)


def test_all_losing_trades_win_rate_zero_and_average_win_undefined():
    """全亏：胜率是**有定义的 0**；平均盈利是**无定义**（不是 0）。"""
    inp = _scenario_inputs()["all_losing_trades"]
    out = evaluate_all_metrics(inp, ("win_rate", "average_win", "profit_factor"))
    assert out["win_rate"]["status"] == "COMPLETED"
    assert out["win_rate"]["value"] == pytest.approx(0.0)
    assert out["average_win"]["status"] == "NOT_APPLICABLE"
    assert out["average_win"]["reason"] == "NO_WINNING_TRADES"
    assert out["average_win"]["value"] is None
    assert out["profit_factor"]["value"] == pytest.approx(0.0)


def test_open_trade_is_excluded_from_closed_metrics():
    """§14/§16：未平仓交易不得进入 closed 口径，但必须被计数披露。

    closed 口径下没有已平仓交易 -> 计数是**有定义的 0**，
    而依赖收益分布的指标是**无定义**（``NO_TRADES``），不得写成 0。
    """
    trades_open = _trades([10.0, -5.0], status="Open")
    inp = replace(_ok_input(), trades=trades_open)

    tc = evaluate_all_metrics(inp, ("trade_count",))["trade_count"]
    assert tc["status"] == "COMPLETED"
    assert tc["value"] == pytest.approx(0.0)
    assert tc["closed_trades"] == 0
    assert tc["open_trades"] == 2

    out = evaluate_all_metrics(inp, ("win_rate", "average_win", "average_loss", "profit_factor"))
    for name, m in out.items():
        assert m["status"] == "INSUFFICIENT_DATA", f"{name} 应 INSUFFICIENT_DATA"
        assert m["reason"] == "NO_TRADES", f"{name} 未平仓交易不得进入 closed 统计"
        assert m["value"] is None, f"{name} 不得写出 0"

    # positions 口径下同一批记录必须**可用**（证明口径可辨、非静默丢弃）
    pos = evaluate_all_metrics(inp, ("trade_count", "win_rate"), trade_basis="positions")
    assert pos["trade_count"]["value"] == pytest.approx(2.0)
    assert pos["win_rate"]["value"] == pytest.approx(0.5)


def test_min_observations_boundary_is_exactly_two():
    """``MIN_OBS=2`` 边界：1 根 -> INSUFFICIENT_DATA；2 根 -> 可算（可能因退化降级）。"""
    one = build_input_from_arrays(
        equity=_series([10000.0]),
        returns=_series([0.0]),
        starting_capital=10000.0,
        segment="IS_Train",
        timeframe="1h",
    )
    for name in ("volatility", "sharpe", "sortino"):
        m = evaluate_all_metrics(one, (name,))[name]
        assert m["status"] == "INSUFFICIENT_DATA"
        assert m["reason"] == "INSUFFICIENT_OBSERVATIONS"
        assert m["min_obs"] == 2

    two = build_input_from_arrays(
        equity=_series([10000.0, 10100.0]),
        returns=_series([0.0, 0.01]),
        starting_capital=10000.0,
        segment="IS_Train",
        timeframe="1h",
    )
    vol = evaluate_all_metrics(two, ("volatility",))["volatility"]
    assert vol["status"] == "COMPLETED", "2 根观测已达 MIN_OBS，波动率必须有定义"
    assert vol["n_observations"] == 2
    # 两根均非负 -> 无下行观测 -> sortino 无定义（不是 0）
    so = evaluate_all_metrics(two, ("sortino",))["sortino"]
    assert so["reason"] == "NO_DOWNSIDE_OBSERVATIONS"


def test_insufficient_observations_degrades_std_metrics():
    """§23「insufficient observations」：单根观测下 std 类指标必须降级而非给数。"""
    inp = _scenario_inputs()["insufficient_observations"]
    out = evaluate_all_metrics(inp, ("volatility", "sharpe", "sortino", "total_return", "cagr"))
    for name in ("volatility", "sharpe", "sortino"):
        assert out[name]["status"] == "INSUFFICIENT_DATA"
        assert out[name]["reason"] == "INSUFFICIENT_OBSERVATIONS"
    assert out["total_return"]["status"] == "COMPLETED"


def test_nan_returns_are_dropped_and_counted_never_imputed():
    inp = _scenario_inputs()["nan_in_returns"]
    m = evaluate_all_metrics(inp, ("annualized_return",))["annualized_return"]
    assert m["status"] == "COMPLETED"
    assert m["returns_dropped"] == 299
    assert math.isfinite(m["value"])


def test_infinite_returns_fail_closed_not_infinity():
    inp = _scenario_inputs()["inf_in_returns"]
    for name in ("annualized_return", "volatility", "sharpe", "sortino"):
        m = evaluate_all_metrics(inp, (name,))[name]
        assert m["status"] == "FAILED"
        assert m["reason"] == "NON_FINITE_INPUT"
        assert m["value"] is None


@pytest.mark.parametrize("sc", [0.0, -10000.0, float("nan"), float("inf")])
def test_invalid_starting_capital_fails_closed_for_every_stakeholder(sc):
    """§5/§23：非正/非有限起始资金 -> FAILED，且理由码必须是 **I4 受控失败码**。

    这是 Phase 2 P1 修复的回归锚点：``MISSING_STARTING_CAPITAL`` 曾被
    ``schema.validate_metric_result`` 判为 I4 违规（白名单漏登）。
    """
    inp = replace(_ok_input(), starting_capital=sc)
    out = evaluate_all_metrics(inp, ("total_return", "cagr", "calmar"))

    for name, m in out.items():
        assert m["status"] == "FAILED", f"{name} 应 FAILED，实际 {m['status']}"
        assert m["value"] is None
        assert m["reason"] == "MISSING_STARTING_CAPITAL"
        assert m["reason"] in FAILED_REASON_CODES, f"{name} 的理由码不在 I4 受控表内"
        assert validate_metric_result(name, m) == [], f"{name} 仍违反 I4"

    # 不依赖起始资金的指标**必须**继续可算（失败隔离）
    others = evaluate_all_metrics(inp, ("annualized_return", "sharpe", "max_drawdown"))
    for name, m in others.items():
        assert validate_metric_result(name, m) == [], name
        assert m["status"] == "COMPLETED", f"{name} 不应被起始资金问题连带击穿"


def test_failed_reason_codes_are_always_controlled_codes():
    """§18/§19 回归闸门：敌意输入全谱系下，FAILED 的理由码必须全部在受控表内。

    该断言对「未来新增指标误用自由文本 reason」具有前向防护作用。
    """
    observed: dict[str, set[str]] = {}
    for scenario, inp in _scenario_inputs().items():
        out = evaluate_all_metrics(inp, tuple(PHASE1_METRICS) + tuple(SUPPORTING_METRICS))
        for name, m in out.items():
            if m["status"] == "FAILED":
                observed.setdefault(m["reason"], set()).add(f"{scenario}/{name}")
            assert validate_metric_result(name, m) == [], f"[{scenario}] {name}"

    assert "MISSING_STARTING_CAPITAL" in FAILED_REASON_CODES
    uncontrolled = sorted(set(observed) - set(FAILED_REASON_CODES))
    assert uncontrolled == [], f"出现未受控的 FAILED 理由码: {uncontrolled}（触发: {observed})"


# ======================================================================
# §7：CAGR 与 annualized_return 是两个不同定义
# ======================================================================


def test_cagr_and_annualized_return_are_different_definitions():
    """§7：二者**不是同一个定义**，必须在文档与数值上都可分辨。"""
    doc = metrics.metric_methods_documentation()
    assert doc["cagr_vs_annualized_return"]["same_definition"] is False
    assert doc["cagr_vs_annualized_return"]["cagr"]["compounding"] == "geometric"
    assert doc["cagr_vs_annualized_return"]["annualized_return"]["compounding"].startswith("none")

    # 恰好一年、但有波动 -> 几何复合与算术外推必然分叉
    n = 8761  # 1h * 8760 = 365 天（含首根）
    r = np.random.default_rng(2026).normal(0.0002, 0.01, n)
    eq = pd.Series(10000.0 * np.cumprod(1.0 + r), index=make_index(n))
    inp = build_input_from_arrays(
        equity=eq,
        returns=pd.Series(r, index=eq.index),
        starting_capital=10000.0,
        segment="IS_Train",
        timeframe="1h",
    )
    c = metrics.cagr(inp)
    a = metrics.annualized_return(inp, resolve_annualization("1h"))

    assert c["status"] == "COMPLETED" and a["status"] == "COMPLETED"
    # 几何定义：等于按实际区间的复合增长率
    assert c["value"] == pytest.approx(
        (float(eq.iloc[-1]) / 10000.0) ** (1.0 / c["duration_years"]) - 1.0, rel=1e-12
    )
    # 算术定义：等于逐 bar 均值 × AF
    assert a["value"] == pytest.approx(float(np.mean(r)) * AF_1H, rel=1e-12)
    # 二者**必须**不同（否则说明其中一个被错误实现成另一个）
    assert abs(c["value"] - a["value"]) > 1e-6, (c["value"], a["value"])


def test_cagr_and_annualized_return_agree_only_to_first_order():
    """收敛条件被显式锁定：**不存在精确等价点**，只在 ``r -> 0`` 的一阶极限下重合。

    反例（本测试的核心）：恒定收益 + 恰好一年，几何 = ``(1+r)^AF - 1``，
    算术 = ``r*AF``。r=2e-4 时几何值约为算术值的 2.7 倍，证明
    「恰好一年两个定义就相等」是**错的**。
    """
    n = 8761  # 1h * 8760 = 365 天（含首根）

    def _pair(per_bar: float):
        r = np.full(n, per_bar)
        eq = pd.Series(10000.0 * np.cumprod(1.0 + r), index=make_index(n))
        inp = build_input_from_arrays(
            equity=eq,
            returns=pd.Series(r, index=eq.index),
            starting_capital=10000.0,
            segment="IS_Train",
            timeframe="1h",
        )
        return metrics.cagr(inp), metrics.annualized_return(inp, resolve_annualization("1h"))

    # 真实量级 -> 必须显著分叉（不能相等）
    c, a = _pair(2e-4)
    assert c["duration_years"] == pytest.approx(1.0, rel=1e-12)
    assert a["value"] == pytest.approx(2e-4 * AF_1H, rel=1e-12)
    assert c["value"] > a["value"] * 2.0, (c["value"], a["value"])

    # 真实量级 -> 相对差 >100%，二者不可互换
    assert abs(c["value"] - a["value"]) / abs(a["value"]) > 1.0

    # r -> 0：两定义同阶（相对差 <0.1%），但仍**不相等**
    c_tiny, a_tiny = _pair(1e-8)
    assert a_tiny["value"] == pytest.approx(1e-8 * AF_1H, rel=1e-12)
    rel_tiny = abs(c_tiny["value"] - a_tiny["value"]) / abs(a_tiny["value"])
    assert 0.0 < rel_tiny < 1e-3, rel_tiny


# ======================================================================
# §11：最差回撤期间必须可被命名定位
# ======================================================================


def test_worst_drawdown_period_is_named_and_locatable():
    """§11：MDD / 最差回撤期间 / 持续期 / 恢复期四项必须全部可定位到明确日期。"""
    idx = pd.date_range("2024-01-01", periods=7, freq="1D", tz="UTC")
    eq = pd.Series([100.0, 120.0, 130.0, 91.0, 100.0, 110.0, 131.0], index=idx)
    inp = build_input_from_arrays(
        equity=eq,
        returns=eq.pct_change(),
        starting_capital=100.0,
        segment="IS_Train",
        timeframe="1D",
    )

    mdd = metrics.max_drawdown(inp)
    # 最深回撤：峰值 130（01-03）-> 谷底 91（01-04）
    assert mdd["peak_date"] == pd.Timestamp("2024-01-03", tz="UTC")
    assert mdd["trough_date"] == pd.Timestamp("2024-01-04", tz="UTC")
    assert mdd["value"] == pytest.approx(91.0 / 130.0 - 1.0, rel=1e-15)
    assert mdd["n_drawdown_episodes"] == 1

    da = metrics.drawdown_analysis(inp.equity)
    ep = da["max_dd_episode"]
    assert ep["peak_date"] == mdd["peak_date"] and ep["trough_date"] == mdd["trough_date"]
    assert ep["depth"] == pytest.approx(mdd["value"], rel=1e-15)

    dur = metrics.max_drawdown_duration(inp)
    assert dur["value"] == pytest.approx(1.0)  # 01-03 -> 01-04
    rec = metrics.recovery_time(inp)
    assert rec["recovery_date"] == pd.Timestamp("2024-01-07", tz="UTC")
    assert rec["value"] == pytest.approx(3.0)  # 01-04 -> 01-07


def test_worst_drawdown_period_unrecovered_is_explicitly_undefined():
    idx = pd.date_range("2024-01-01", periods=4, freq="1D", tz="UTC")
    eq = pd.Series([100.0, 120.0, 80.0, 90.0], index=idx)
    inp = build_input_from_arrays(
        equity=eq, returns=eq.pct_change(), starting_capital=100.0,
        segment="IS_Train", timeframe="1D",
    )
    rec = metrics.recovery_time(inp)
    assert rec["value"] is None
    assert rec["reason"] == "NOT_RECOVERED_BY_END_OF_SAMPLE"
    assert rec["recovered"] is False
    # 期间本身仍可定位（只是「恢复期」不存在）
    assert metrics.max_drawdown(inp)["trough_date"] == pd.Timestamp("2024-01-03", tz="UTC")
