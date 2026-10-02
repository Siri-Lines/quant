"""集成测试：规范引擎 vs VectorBT **对账**（授权 §12 / §18）。

VectorBT 在这里**只作对账基准**，不是权威实现。
目标：数学期望等价处达 ~1e-12；**不强行**要求语义不同的口径相等。
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("vectorbt")

import vectorbt as vbt  # noqa: E402

from quantlab.evaluation import (  # noqa: E402
    EvaluationContext,
    RESEARCH_PHASE,
    adapters,
    evaluate_segment,
    metrics,
)

pytestmark = pytest.mark.integration

TOL = 1e-12
BARS = 3000


def _index(n: int = BARS, freq: str = "1h") -> pd.DatetimeIndex:
    return pd.date_range("2024-01-01", periods=n, freq=freq, tz="UTC")


def _portfolio(seed: int = 7, n: int = BARS, freq: str = "1h", fees: float = 0.001,
               slippage: float = 0.0005, init_cash: float = 10000.0):
    rng = np.random.default_rng(seed)
    idx = _index(n, freq)
    close = pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.0015, n))), index=idx)
    entries = pd.Series(False, index=idx)
    entries.iloc[::50] = True
    exits = pd.Series(False, index=idx)
    exits.iloc[30::50] = True
    pf = vbt.Portfolio.from_signals(
        close=close, entries=entries, exits=exits, fees=fees, slippage=slippage,
        init_cash=init_cash, freq=freq, direction="longonly",
    )
    return pf, close


def _ctx(tf: str = "1h") -> EvaluationContext:
    return EvaluationContext(
        timeframe=tf, symbol="BTC/USDT:USDT", data_version="d",
        configuration_version="c", code_version="k", phase=RESEARCH_PHASE,
    )


# ======================================================================
# 架构不变式：metrics.py 永不 import vectorbt（授权 §12）
# ======================================================================


def test_metrics_module_does_not_import_vectorbt():
    """核心主张：指标引擎与 VectorBT **解耦**。

    在**干净子进程**中导入评估层，断言 vectorbt 从未被加载。
    """
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    code = (
        "import sys; sys.path.insert(0, 'scripts');"
        "import quantlab.evaluation.metrics as m;"
        "import quantlab.evaluation.engine as e;"
        "assert 'vectorbt' not in sys.modules, 'vectorbt 被意外加载';"
        "print('CLEAN')"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code], cwd=str(root), capture_output=True, text=True
    )
    assert proc.returncode == 0, proc.stderr
    assert "CLEAN" in proc.stdout


def test_only_adapters_may_reference_vectorbt():
    """静态检查：只有 adapters.py 允许出现 vectorbt 字样。"""
    from pathlib import Path

    pkg = Path(__file__).resolve().parents[2] / "scripts" / "quantlab" / "evaluation"
    offenders = []
    for p in sorted(pkg.glob("*.py")):
        if p.name == "adapters.py":
            continue
        src = p.read_text(encoding="utf-8")
        # 允许注释/文档里提到 VectorBT，但不得真正 import
        for line in src.splitlines():
            s = line.strip()
            if s.startswith("import vectorbt") or s.startswith("from vectorbt"):
                offenders.append(f"{p.name}: {s}")
    assert not offenders, f"仅 adapters.py 可 import vectorbt，违规: {offenders}"


def test_adapters_package_init_imports_all_layers():
    import quantlab.evaluation as ev

    for name in (
        "status", "contracts", "schema", "metrics", "adapters", "engine",
        "governance", "wfe", "wfa", "legacy", "wfo_adapter",
        # Phase 2：P2 风险聚合层 / P3 TRUE_OOS 一次性评估
        "risk", "oos",
    ):
        assert hasattr(ev, name), f"包未导出子模块 {name}"


# ======================================================================
# 对账：Sharpe
# ======================================================================


@pytest.mark.parametrize("seed", [1, 7, 42, 2026])
def test_sharpe_matches_vectorbt_within_1e12(seed):
    pf, _ = _portfolio(seed=seed)
    inp = adapters.from_portfolio(pf, segment="IS_Train", timeframe="1h")
    canon = metrics.sharpe(inp, inp.annualization())["value"]
    ref = float(pf.sharpe_ratio())
    assert canon == pytest.approx(ref, abs=1e-12), f"Δ={abs(canon - ref):.3e}"


@pytest.mark.parametrize("seed", [3, 11])
def test_sharpe_matches_with_zero_fees(seed):
    pf, _ = _portfolio(seed=seed, fees=0.0, slippage=0.0)
    inp = adapters.from_portfolio(pf, segment="IS_Train", timeframe="1h")
    canon = metrics.sharpe(inp, inp.annualization())["value"]
    assert canon == pytest.approx(float(pf.sharpe_ratio()), abs=1e-12)


# ======================================================================
# 对账：Max Drawdown
# ======================================================================


@pytest.mark.parametrize("seed", [1, 7, 42, 2026])
def test_max_drawdown_matches_vectorbt_within_1e12(seed):
    pf, _ = _portfolio(seed=seed)
    inp = adapters.from_portfolio(pf, segment="IS_Train", timeframe="1h")
    canon = metrics.max_drawdown(inp)["value"]
    ref = float(pf.max_drawdown())
    assert canon == pytest.approx(ref, abs=1e-12), f"Δ={abs(canon - ref):.3e}"
    # 两者都是带符号（负）口径 —— 方向一致，不存在「符号相反」问题
    assert (canon <= 0) == (ref <= 0)


@pytest.mark.parametrize("seed", [5, 99])
def test_max_drawdown_matches_with_zero_fees(seed):
    pf, _ = _portfolio(seed=seed, fees=0.0, slippage=0.0)
    inp = adapters.from_portfolio(pf, segment="IS_Train", timeframe="1h")
    assert metrics.max_drawdown(inp)["value"] == pytest.approx(
        float(pf.max_drawdown()), abs=1e-12
    )


# ======================================================================
# 对账：Total Return（**必须**用显式 starting_capital）
# ======================================================================


@pytest.mark.parametrize("seed", [1, 7, 42])
def test_total_return_matches_vectorbt_using_explicit_starting_capital(seed):
    pf, _ = _portfolio(seed=seed)
    inp = adapters.from_portfolio(pf, segment="IS_Train", timeframe="1h")
    assert inp.starting_capital == 10000.0
    canon = metrics.total_return(inp)["value"]
    assert canon == pytest.approx(float(pf.total_return()), abs=1e-12)


def test_total_return_would_be_wrong_if_derived_from_equity_zero():
    """证明「禁止从 equity[0] 反推」不是形式主义：两种算法实测有差异。"""
    pf, _ = _portfolio(seed=7)
    eq = pf.value()
    init = 10000.0
    correct = float(pf.total_return())
    wrong = float(eq.iloc[-1]) / float(eq.iloc[0]) - 1.0
    assert abs(correct - wrong) > 1e-6, "若两者相等，本测试失去意义"
    assert float(eq.iloc[0]) != init, "首根权益已含手续费/滑点，应 != init_cash"


# ======================================================================
# 对账：trade_count / win_rate
# ======================================================================


@pytest.mark.parametrize("seed", [1, 7, 42, 2026])
def test_trade_count_matches_vectorbt(seed):
    pf, _ = _portfolio(seed=seed)
    inp = adapters.from_portfolio(pf, segment="IS_Train", timeframe="1h")
    assert metrics.trade_count(inp)["value"] == float(pf.trades.count())


@pytest.mark.parametrize("seed", [1, 7, 42, 2026])
def test_win_rate_matches_vectorbt(seed):
    pf, _ = _portfolio(seed=seed)
    inp = adapters.from_portfolio(pf, segment="IS_Train", timeframe="1h")
    canon = metrics.win_rate(inp)["value"]
    ref = float(pf.trades.win_rate())
    assert canon == pytest.approx(ref, abs=1e-12), f"Δ={abs(canon - ref):.3e}"


# ======================================================================
# 手续费：PnL 是净额（不重复扣）
# ======================================================================


def test_pnl_is_net_of_fees_no_double_counting():
    pf, _ = _portfolio(seed=7)
    inp = adapters.from_portfolio(pf, segment="IS_Train", timeframe="1h")
    rr = pf.trades.records_readable
    pnl_sum = float(rr["PnL"].sum())
    final_minus_init = float(pf.value().iloc[-1]) - 10000.0
    assert pnl_sum == pytest.approx(final_minus_init, abs=1e-6)
    # 交易成本是**独立披露**，不应等于（也不应从）PnL 推导
    tc = metrics.transaction_costs(inp)["value"]
    fees = float((rr["Entry Fees"] + rr["Exit Fees"]).sum())
    assert tc == pytest.approx(fees, abs=1e-9)
    assert tc > 0


# ======================================================================
# 适配器：starting_capital 失败即拒绝（fail-closed）
# ======================================================================


def test_adapter_refuses_when_init_cash_unavailable():
    class Bare:
        def value(self):
            return pd.Series([100.0, 101.0], index=_index(2))

        def returns(self):
            return pd.Series([0.0, 0.01], index=_index(2))

        @property
        def trades(self):
            raise RuntimeError("no trades")

    with pytest.raises(adapters.PortfolioExtractionError, match="starting_capital"):
        adapters.from_portfolio(Bare(), segment="IS_Train", timeframe="1h")


def test_adapter_refuses_non_datetime_index():
    class BadIdx:
        init_cash = [10000.0]

        def value(self):
            return pd.Series([100.0, 101.0], index=[0, 1])

        def returns(self):
            return pd.Series([0.0, 0.01], index=[0, 1])

        @property
        def trades(self):
            raise RuntimeError

    with pytest.raises(adapters.PortfolioExtractionError, match="DatetimeIndex"):
        adapters.from_portfolio(BadIdx(), segment="IS_Train", timeframe="1h")


def test_adapter_normalizes_index_to_utc():
    idx = pd.date_range("2024-01-01", periods=3, freq="1h", tz="Asia/Shanghai")

    class TzPf:
        init_cash = [10000.0]

        def value(self):
            return pd.Series([100.0, 101.0, 102.0], index=idx)

        def returns(self):
            return pd.Series([0.0, 0.01, 0.01], index=idx)

        @property
        def trades(self):
            raise RuntimeError

    inp = adapters.from_portfolio(TzPf(), segment="IS_Train", timeframe="1h")
    assert str(inp.equity.index.tz) == "UTC"
    assert inp.equity.index.name == "date"


# ======================================================================
# 端到端：回测 -> 评估 -> 输出
# ======================================================================


def test_backtest_to_segment_evaluation_end_to_end():
    pf, _ = _portfolio(seed=7)
    inp = adapters.from_portfolio(pf, segment="IS_Train", timeframe="1h")
    seg = evaluate_segment(inp, _ctx())
    assert seg["segment"] == "IS_Train"
    assert seg["observations"] == BARS
    assert seg["evaluation_status"] in {
        "COMPLETED", "WARNING", "NOT_APPLICABLE", "INSUFFICIENT_DATA", "FAILED", "INVALIDATED"
    }
    m = seg["metrics"]
    assert m["sharpe"]["status"] == "COMPLETED"
    assert m["sharpe"]["value"] == pytest.approx(float(pf.sharpe_ratio()), abs=1e-12)
    assert m["max_drawdown"]["value"] == pytest.approx(float(pf.max_drawdown()), abs=1e-12)
    assert m["trade_count"]["value"] == float(pf.trades.count())
    # 咨询性 WARNING 不得把段级状态拉成 WARNING
    assert seg["evaluation_status"] == "COMPLETED"
    assert seg["ratification_summary"]["n_unratified"] >= 1
    assert "sortino" in seg["ratification_summary"]["unratified_metrics"]


def test_synthesize_exposure_is_labelled_as_derived():
    pf, _ = _portfolio(seed=7)
    idx = pf.value().index
    trades = pf.trades.records_readable
    exp, meta = adapters.synthesize_exposure(trades, idx)
    assert exp is not None
    assert meta["derived"] is True
    assert meta["method"] == "trade_interval_projection"
    assert 0.0 <= meta["exposure_ratio"] <= 1.0


def test_synthesize_exposure_without_trades_reports_insufficient():
    _, close = _portfolio(seed=7)
    exp, meta = adapters.synthesize_exposure(None, close.index)
    assert exp is None
    assert meta["status"] == "INSUFFICIENT_DATA"
    assert meta["reason"] == "NO_TRADES"


# ======================================================================
# P1 §24：多 timeframe × 多样本量 对账
# ======================================================================
#
# 授权 §24 要求「至少选择多个 timeframe / seed / sample size」。
# 既有测试覆盖 4 个 seed 但只有 1h × 单一 BARS；本组补齐后两者。
# VBT 的 `freq` 别名与项目的 timeframe 词元不同（"15min" vs "15m"），
# 故每例显式给出 (我们的 tf, VBT freq, bars, seed)。

P1_TF_CASES: list[tuple[str, str, int, int]] = [
    ("1h", "1h", 3000, 7),
    ("4h", "4h", 1500, 7),
    ("1D", "1D", 500, 7),
    ("15m", "15min", 4000, 42),
    ("1h", "1h", 600, 42),   # 小样本
    ("4h", "4h", 250, 99),   # 更小样本（5 笔交易）
]

P1_AF_BY_TF: dict[str, float] = {"15m": 35040.0, "1h": 8760.0, "4h": 2190.0, "1D": 365.0}


def _pf_at(vbt_freq: str, n: int, seed: int, fees: float = 0.001,
           slippage: float = 0.0005, init_cash: float = 10000.0):
    """与 ``_portfolio`` 同构，但 VBT freq 词元可独立指定。"""
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2024-01-01", periods=n, freq=vbt_freq, tz="UTC")
    close = pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.0015, n))), index=idx)
    entries = pd.Series(False, index=idx)
    entries.iloc[::50] = True
    exits = pd.Series(False, index=idx)
    exits.iloc[30::50] = True
    return vbt.Portfolio.from_signals(
        close=close, entries=entries, exits=exits, fees=fees, slippage=slippage,
        init_cash=init_cash, freq=vbt_freq, direction="longonly",
    )


@pytest.mark.parametrize("our_tf,vbt_freq,n,seed", P1_TF_CASES)
def test_p1_annualization_factor_matches_vbt_convention(our_tf, vbt_freq, n, seed):
    """年化因子必须与 VBT 从 freq 推出的 bars-per-year 一致——否则 Sharpe 必然对不上。"""
    pf = _pf_at(vbt_freq, n, seed)
    inp = adapters.from_portfolio(pf, segment="IS_Train", timeframe=our_tf)
    af = inp.annualization()
    assert af.factor == pytest.approx(P1_AF_BY_TF[our_tf], rel=1e-12)
    # VBT 侧交叉验证：Sharpe 对账通过 = 两侧年化口径一致
    assert af.agreement is not False


@pytest.mark.parametrize("our_tf,vbt_freq,n,seed", P1_TF_CASES)
def test_p1_sharpe_reconciles_across_timeframes_and_sizes(our_tf, vbt_freq, n, seed):
    pf = _pf_at(vbt_freq, n, seed)
    inp = adapters.from_portfolio(pf, segment="IS_Train", timeframe=our_tf)
    canon = metrics.sharpe(inp, inp.annualization())["value"]
    ref = float(pf.sharpe_ratio())
    assert abs(canon - ref) <= TOL, f"{our_tf} n={n} Δ={abs(canon - ref):.3e}"


@pytest.mark.parametrize("our_tf,vbt_freq,n,seed", P1_TF_CASES)
def test_p1_max_drawdown_and_total_return_reconcile_multi_timeframe(our_tf, vbt_freq, n, seed):
    pf = _pf_at(vbt_freq, n, seed)
    inp = adapters.from_portfolio(pf, segment="IS_Train", timeframe=our_tf)
    mdd = metrics.max_drawdown(inp)["value"]
    tr = metrics.total_return(inp)["value"]
    assert abs(mdd - float(pf.max_drawdown())) <= TOL
    assert abs(tr - float(pf.total_return())) <= TOL


@pytest.mark.parametrize("our_tf,vbt_freq,n,seed", P1_TF_CASES)
def test_p1_trade_count_and_win_rate_reconcile_multi_timeframe(our_tf, vbt_freq, n, seed):
    pf = _pf_at(vbt_freq, n, seed)
    inp = adapters.from_portfolio(pf, segment="IS_Train", timeframe=our_tf)
    assert metrics.trade_count(inp)["value"] == float(pf.trades.count())
    assert abs(metrics.win_rate(inp)["value"] - float(pf.trades.win_rate())) <= TOL


@pytest.mark.parametrize("our_tf,vbt_freq,n,seed", P1_TF_CASES)
def test_p1_volatility_reconciles_with_vbt(our_tf, vbt_freq, n, seed):
    """波动率：VBT 的 annualized_volatility() 与 ``std(ddof=1)*sqrt(AF)`` 对账。"""
    pf = _pf_at(vbt_freq, n, seed)
    inp = adapters.from_portfolio(pf, segment="IS_Train", timeframe=our_tf)
    canon = metrics.volatility(inp, inp.annualization())["value"]
    ref = float(pf.annualized_volatility())
    assert abs(canon - ref) <= TOL, f"{our_tf} n={n} Δ={abs(canon - ref):.3e}"
