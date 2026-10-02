"""横截面策略模块单测（P15）。

覆盖模块级**不变式**（不是「结果好不好看」——那不该是测试）：
  1. 防未来函数：截断未来数据 / 改动最后一根 bar，历史权重逐位不变；
  2. 市场中性：净敞口恒为 0；
  3. ``signals_to_equity`` 与 ``bar_returns`` 口径一致（Sharpe/收益/样本量同源）；
  4. 参数校验 fail-closed（未知信号族/权重方案、退化窗口）；
  5. ``reversal == -momentum``（极性的精确定义）；
  6. warm-up 行为：窗口未成形时不持仓；
  7. 调仓频率确实控制换手（频率越高换手越大）。
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quantlab.strategies import cross_sectional as cs


def _prices(n_bars: int = 400, n_sym: int = 12, seed: int = 7) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2024-01-01", periods=n_bars, freq="1h", tz="UTC")
    cols = [f"S{i}" for i in range(n_sym)]
    rets = rng.normal(0, 0.01, (n_bars, n_sym))
    return pd.DataFrame(np.cumprod(1 + rets, axis=0) * 100.0, index=idx, columns=cols)


# ----------------------------------------------------------------------
# 1. 防未来函数（决定性）
# ----------------------------------------------------------------------


def test_no_future_function_truncation():
    """截断未来数据后，历史权重必须逐位相同（无未来函数）。"""
    px = _prices()
    p = cs.CrossSectionalParams(
        signal_family="vol_adjusted_momentum",
        ranking_window=24,
        n_quantiles=4,
        rebalance_frequency=6,
    )
    full = cs.build_target_weights(px, p)
    trunc = cs.build_target_weights(px.iloc[:300], p)
    assert np.allclose(full.iloc[:300].to_numpy(), trunc.to_numpy())


def test_no_future_function_last_bar_change():
    """改动**最后一根** bar 的 close，不得影响其之前任何权重。"""
    px = _prices()
    p = cs.CrossSectionalParams(
        signal_family="momentum", ranking_window=24, n_quantiles=4, rebalance_frequency=6
    )
    full = cs.build_target_weights(px, p)
    alt_px = px.copy()
    alt_px.iloc[-1] = alt_px.iloc[-1] * 1.5
    alt = cs.build_target_weights(alt_px, p)
    assert np.allclose(full.iloc[:-1].to_numpy(), alt.iloc[:-1].to_numpy())


def test_equity_shift_uses_previous_weights():
    """权益归属用的是 bar t-1 的权重（``shift(1)``）—— 首 bar 权益 = 初始资金。"""
    px = _prices()
    p = cs.CrossSectionalParams(
        signal_family="momentum", ranking_window=24, n_quantiles=4, rebalance_frequency=6
    )
    eq, w, _ = cs.build_equity_for_segment(
        px, p, starting_capital=10000.0, fees=0.0, slippage=0.0
    )
    assert float(eq.iloc[0]) == pytest.approx(10000.0)
    # w 就是 shift(1) 之后的持仓权重
    tw = cs.build_target_weights(px, p)
    assert np.allclose(w.to_numpy(), tw.shift(1).fillna(0.0).to_numpy())


# ----------------------------------------------------------------------
# 2. 市场中性
# ----------------------------------------------------------------------


def test_market_neutral_net_exposure_zero():
    """净敞口恒为 0（多头权重和 + 空头权重和 = 0）。"""
    px = _prices()
    for fam in cs.SIGNAL_FAMILIES:
        p = cs.CrossSectionalParams(
            signal_family=fam, ranking_window=24, n_quantiles=4, rebalance_frequency=6
        )
        tw = cs.build_target_weights(px, p)
        assert float(tw.sum(axis=1).abs().max()) < 1e-12, fam


def test_gross_exposure_is_one_when_in_position():
    """在场时总杠杆 = 1（多空各占一半总敞口）。"""
    px = _prices()
    p = cs.CrossSectionalParams(
        signal_family="momentum", ranking_window=24, n_quantiles=4, rebalance_frequency=6
    )
    tw = cs.build_target_weights(px, p)
    gross = tw.abs().sum(axis=1)
    active = gross > 0
    assert active.any()
    assert float((gross[active] - 1.0).abs().max()) < 1e-12


# ----------------------------------------------------------------------
# 3. 三处口径一致（equity / bar_returns / sharpe 同源）
# ----------------------------------------------------------------------


def test_bar_returns_matches_equity_cumprod():
    """``bar_returns`` 累积 = ``signals_to_equity`` 的权益比例（同一口径）。"""
    px = _prices()
    p = cs.CrossSectionalParams(
        signal_family="momentum", ranking_window=24, n_quantiles=4, rebalance_frequency=6
    )
    tw = cs.build_target_weights(px, p)
    eq, _, _ = cs.signals_to_equity(
        px, tw, starting_capital=10000.0, fees=0.001, slippage=0.0005
    )
    br = cs.bar_returns(px, tw, fees=0.001, slippage=0.0005)
    assert np.allclose(eq.to_numpy(), ((1.0 + br).cumprod() * 10000.0).to_numpy())


# ----------------------------------------------------------------------
# 4. 参数校验 fail-closed
# ----------------------------------------------------------------------


def test_unknown_signal_family_rejected():
    with pytest.raises(ValueError, match="signal_family"):
        cs.CrossSectionalParams(signal_family="nope", ranking_window=24, n_quantiles=4)


def test_unknown_weighting_rejected():
    with pytest.raises(ValueError, match="weighting"):
        cs.CrossSectionalParams(
            signal_family="momentum", ranking_window=24, n_quantiles=4, weighting="nope"
        )


@pytest.mark.parametrize("bad", [1, 0, -3])
def test_degenerate_windows_rejected(bad):
    with pytest.raises(ValueError):
        cs.CrossSectionalParams(signal_family="momentum", ranking_window=bad, n_quantiles=4)


def test_degenerate_quantiles_rejected():
    with pytest.raises(ValueError):
        cs.CrossSectionalParams(signal_family="momentum", ranking_window=24, n_quantiles=1)


def test_degenerate_rebalance_rejected():
    with pytest.raises(ValueError):
        cs.CrossSectionalParams(
            signal_family="momentum", ranking_window=24, n_quantiles=4, rebalance_frequency=0
        )


def test_params_roundtrip_to_dict():
    p = cs.CrossSectionalParams(
        signal_family="reversal",
        ranking_window=168,
        n_quantiles=8,
        rebalance_frequency=336,
        weighting="inverse_vol",
    )
    d = p.to_dict()
    assert set(d) == set(cs.PARAMETER_NAMES)
    assert d["ranking_window"] == 168 and d["n_quantiles"] == 8


# ----------------------------------------------------------------------
# 5. 极性
# ----------------------------------------------------------------------


def test_reversal_is_negative_momentum():
    px = _prices()
    pm = cs.CrossSectionalParams(signal_family="momentum", ranking_window=24, n_quantiles=4)
    pr = cs.CrossSectionalParams(signal_family="reversal", ranking_window=24, n_quantiles=4)
    sm = cs.compute_scores(px, pm)
    sr = cs.compute_scores(px, pr)
    assert np.allclose(sm.to_numpy(), -sr.to_numpy(), equal_nan=True)


# ----------------------------------------------------------------------
# 6. warm-up
# ----------------------------------------------------------------------


def test_warmup_no_position_before_window_forms():
    """前 ``ranking_window`` 个 bar 分数全 NaN ⇒ 不持仓。"""
    px = _prices(n_bars=200)
    p = cs.CrossSectionalParams(
        signal_family="momentum", ranking_window=24, n_quantiles=4, rebalance_frequency=1
    )
    tw = cs.build_target_weights(px, p)
    assert float(tw.iloc[:24].abs().sum().sum()) == 0.0


# ----------------------------------------------------------------------
# 7. 调仓频率控制换手
# ----------------------------------------------------------------------


def test_higher_rebalance_frequency_lowers_turnover():
    px = _prices(n_bars=2000)
    lo = cs.CrossSectionalParams(
        signal_family="momentum", ranking_window=24, n_quantiles=4, rebalance_frequency=24
    )
    hi = cs.CrossSectionalParams(
        signal_family="momentum", ranking_window=24, n_quantiles=4, rebalance_frequency=336
    )
    _, _, m_lo = cs.build_equity_for_segment(px, lo, starting_capital=10000.0)
    _, _, m_hi = cs.build_equity_for_segment(px, hi, starting_capital=10000.0)
    assert m_lo["total_turnover"] > m_hi["total_turnover"]
    assert m_lo["n_rebalance_bars"] > m_hi["n_rebalance_bars"]


def test_strategy_module_does_not_import_other_strategies():
    """三个策略模块必须独立可比 —— 源码中不得 import 另两个策略模块。"""
    import inspect

    src = inspect.getsource(cs)
    # 只检查真实的 import 语句，不检查 docstring 中的叙述（先剥离 docstring）。
    body = src.split('"""', 2)[-1]
    assert "import ma_crossover" not in body
    assert "import mean_reversion" not in body
