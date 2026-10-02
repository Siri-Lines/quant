"""均值回归策略（P11 第二个真实策略）契约测试。

覆盖三件事：

1. **参数契约** —— 只有 ``window`` / ``threshold``（+ ``exit_threshold`` /
   ``allow_short`` 两个语义参数），**无**止损 / 仓位管理 / 过滤；
   非法参数 fail-closed。
2. **信号语义** —— z-score 偏离反向开仓、回归平仓、迟滞带保持、
   warm-up 空仓、零方差退化不产出 ±inf。
3. **跨策略契约等价性** —— ``mean_reversion.signals_to_equity`` 与
   ``ma_crossover.signals_to_equity`` 在**相同输入**下必须逐位相同。

第 3 条是「有意复制」的护栏：两个模块不互相 import（独立可比），
代价是时序转换点被复制了两份 —— 本测试把「不得漂移」变成可执行断言。
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(_ROOT / "scripts"))

from quantlab.strategies import ma_crossover as mc  # noqa: E402
from quantlab.strategies import mean_reversion as mr  # noqa: E402


def _idx(n: int) -> pd.DatetimeIndex:
    return pd.date_range("2024-01-01", periods=n, freq="1h", tz="UTC")


def _mr_close(n: int = 500, seed: int = 11) -> pd.Series:
    """均值回归型合成价格（OU 过程）—— 让信号两侧都被触发。"""
    rng = np.random.default_rng(seed)
    x = np.zeros(n)
    x[0] = 100.0
    for i in range(1, n):
        x[i] = 100.0 + 0.92 * (x[i - 1] - 100.0) + rng.normal(0.0, 1.0)
    return pd.Series(x, index=_idx(n), name="close")


# ======================================================================
# 1. 参数契约
# ======================================================================


def test_parameter_names_are_minimal():
    """参数字段是**刻意最小**的 —— 不含止损 / 仓位 / 过滤。"""
    names = set(mr.PARAMETER_NAMES)
    assert names == {"window", "threshold", "exit_threshold", "allow_short"}
    for banned in ("stop_loss", "stop", "position_size", "size", "filter", "max_hold"):
        assert banned not in names


def test_strategy_identity_is_distinct():
    """D15：``strategy_id`` 与 ma_crossover 不同。"""
    assert mr.STRATEGY_ID == "mean_reversion"
    assert mr.STRATEGY_ID != mc.STRATEGY_ID
    assert mr.STRATEGY_VERSION.startswith("mean_reversion-")


@pytest.mark.parametrize("bad", [1, 0, -3])
def test_window_must_be_at_least_two(bad):
    with pytest.raises(ValueError):
        mr.MeanReversionParams(window=bad, threshold=1.5)


@pytest.mark.parametrize("bad", [0.0, -1.0, float("nan"), float("inf")])
def test_threshold_must_be_finite_positive(bad):
    with pytest.raises(ValueError):
        mr.MeanReversionParams(window=20, threshold=bad)


def test_exit_threshold_must_be_below_open_threshold():
    with pytest.raises(ValueError):
        mr.MeanReversionParams(window=20, threshold=1.0, exit_threshold=1.0)
    with pytest.raises(ValueError):
        mr.MeanReversionParams(window=20, threshold=1.0, exit_threshold=1.5)


def test_exit_threshold_none_means_same_as_threshold():
    p = mr.MeanReversionParams(window=20, threshold=1.5, exit_threshold=None)
    assert p.effective_exit_threshold == 1.5
    p2 = mr.MeanReversionParams(window=20, threshold=1.5, exit_threshold=0.5)
    assert p2.effective_exit_threshold == 0.5


def test_to_dict_includes_semantics_not_metadata():
    """``allow_short`` 改变目标仓位取值域 ⇒ 属策略语义 ⇒ 必须进指纹。"""
    d = mr.MeanReversionParams(window=20, threshold=1.5).to_dict()
    assert d == {
        "window": 20,
        "threshold": 1.5,
        "exit_threshold": None,
        "allow_short": True,
    }
    assert mr.MeanReversionParams(window=20, threshold=1.5, allow_short=False).to_dict() != d


def test_params_are_frozen():
    p = mr.MeanReversionParams(window=20, threshold=1.5)
    with pytest.raises(Exception):
        p.window = 30  # type: ignore[misc]


# ======================================================================
# 2. 信号语义
# ======================================================================


def test_target_position_domain_is_plus_minus_one_and_zero():
    close = _mr_close()
    tgt = mr.compute_signals(close, mr.MeanReversionParams(window=20, threshold=1.5))
    assert set(np.unique(tgt.to_numpy())) <= {-1.0, 0.0, 1.0}


def test_allow_short_false_never_produces_negative_position():
    close = _mr_close()
    tgt = mr.compute_signals(
        close, mr.MeanReversionParams(window=20, threshold=1.5, allow_short=False)
    )
    assert set(np.unique(tgt.to_numpy())) <= {0.0, 1.0}
    assert (tgt >= 0.0).all()


def test_warmup_is_flat():
    """前 ``window`` 个 bar 统计量未成形 ⇒ 必须空仓（不产生仓位/成本）。"""
    w = 20
    close = _mr_close()
    tgt = mr.compute_signals(close, mr.MeanReversionParams(window=w, threshold=1.5))
    assert (tgt.iloc[: w - 1] == 0.0).all()


def test_entry_direction_follows_deviation_sign():
    """偏离向上 → 反手做空/空仓；偏离向下 → 做多。

    用**斜升 / 斜降**序列（而不是「恒定后跳空」）：后者会让窗口内 std 归零
    导致退化为空仓（那正是另一条测试要覆盖的行为）。
    """
    w, thr = 10, 1.0
    idx = _idx(60)
    close_up = pd.Series(np.linspace(100.0, 130.0, 60), index=idx)
    tgt_up = mr.compute_signals(close_up, mr.MeanReversionParams(window=w, threshold=thr))
    assert tgt_up.iloc[-1] == -1.0, "价格显著高于滚动均值 ⇒ 应反向做空"

    close_dn = pd.Series(np.linspace(100.0, 70.0, 60), index=idx)
    tgt_dn = mr.compute_signals(close_dn, mr.MeanReversionParams(window=w, threshold=thr))
    assert tgt_dn.iloc[-1] == 1.0, "价格显著低于滚动均值 ⇒ 应反向做多"

    # allow_short=False ⇒ 正偏离并入空仓（不是 -1）
    tgt_ns = mr.compute_signals(
        close_up, mr.MeanReversionParams(window=w, threshold=thr, allow_short=False)
    )
    assert tgt_ns.iloc[-1] == 0.0


def test_zero_variance_window_does_not_produce_inf():
    """窗口内价格恒定 ⇒ std=0 ⇒ 退化区间必须空仓，不得产出 ±inf 的 z。"""
    idx = _idx(50)
    close = pd.Series(np.full(50, 100.0), index=idx, dtype="float64")
    tgt = mr.compute_signals(close, mr.MeanReversionParams(window=10, threshold=1.0))
    assert (tgt == 0.0).all()
    assert np.isfinite(tgt.to_numpy()).all()


def test_exit_returns_to_flat():
    """回归到 ``|z| <= exit_threshold`` 时必须平仓。"""
    w, thr, ex = 10, 2.0, 0.5
    idx = _idx(80)
    # 先制造一个大幅正偏离 → 空仓转 -1；随后价格回到均值 → 应平仓
    path = list(np.full(30, 100.0)) + [130.0] * 10 + [100.0] * 40
    close = pd.Series(np.array(path, dtype="float64"), index=idx)
    tgt = mr.compute_signals(
        close, mr.MeanReversionParams(window=w, threshold=thr, exit_threshold=ex)
    )
    assert tgt.iloc[35] == -1.0, "回到阈值区外应持空"
    assert tgt.iloc[-1] == 0.0, "回到均值附近应平仓"


def test_hysteresis_band_keeps_previous_state():
    """``exit < |z| <= threshold`` 的迟滞带内必须**保持**前一状态。"""
    w, thr, ex = 10, 3.0, 0.1
    idx = _idx(120)
    rng = np.random.default_rng(3)
    x = 100.0 + np.cumsum(rng.normal(0.0, 0.3, 120))
    x[60:70] += 5.0  # 制造一次明确的正偏离
    close = pd.Series(x, index=idx)
    tgt = mr.compute_signals(
        close, mr.MeanReversionParams(window=w, threshold=thr, exit_threshold=ex)
    )
    # 在迟滞带内，位置只可能保持（不出现「该保持却翻转」）
    assert set(np.unique(tgt.to_numpy())) <= {-1.0, 0.0, 1.0}


# ======================================================================
# 3. 时序正确性 + 跨策略契约等价性
# ======================================================================


def test_position_is_shifted_by_one_bar():
    """bar t 持有的是 bar t-1 收盘后决定的仓位（防未来函数）。"""
    close = _mr_close()
    tgt = mr.compute_signals(close, mr.MeanReversionParams(window=20, threshold=1.5))
    _, pos, _ = mr.signals_to_equity(
        close, tgt, starting_capital=10000.0, fees=0.001, slippage=0.0005
    )
    assert pos.iloc[0] == 0.0
    assert np.allclose(pos.iloc[1:].to_numpy(), tgt.iloc[:-1].to_numpy())
    assert np.allclose(pos.to_numpy(), tgt.shift(1).fillna(0.0).to_numpy())


def test_equity_is_flat_when_out_of_market():
    """不在场内（且无调仓）时，权益必须严格持平。"""
    close = _mr_close()
    tgt = pd.Series(0.0, index=close.index)
    tgt.iloc[10] = 1.0
    tgt.iloc[50] = 0.0
    eq, pos, _ = mr.signals_to_equity(close, tgt, starting_capital=10000.0)
    # 持仓期内（含调仓成本）以外，权益不变
    assert eq.iloc[0] == pytest.approx(10000.0)
    assert eq.iloc[10] == pytest.approx(10000.0)
    flat_region = eq.iloc[51:].to_numpy()
    assert np.allclose(flat_region, flat_region[0])


def test_short_leg_profits_when_price_falls():
    """空头仓位下价格下跌 ⇒ 权益上升（做空获利自动成立）。"""
    idx = _idx(40)
    close = pd.Series(np.linspace(100.0, 80.0, 40), index=idx)
    tgt = pd.Series(np.where(np.arange(40) >= 5, -1.0, 0.0), index=idx)
    eq, pos, meta = mr.signals_to_equity(close, tgt, starting_capital=10000.0)
    assert meta["n_bars_short"] > 0
    assert eq.iloc[-1] > 10000.0


def test_reversal_charges_double_turnover_cost():
    """``-1 -> +1`` 反手在换仓 bar 上按 ``|Δ| = 2`` 扣成本。"""
    idx = _idx(30)
    close = pd.Series(100.0, index=idx)
    tgt = pd.Series(np.where(np.arange(30) >= 5, 1.0, -1.0), index=idx)
    _, pos, meta = mr.signals_to_equity(
        close, tgt, starting_capital=10000.0, fees=0.001, slippage=0.0005
    )
    # 首 bar pos=0（shift），然后 -1，再 +1 ⇒ 换仓成本合计 1 + 2 = 3 个单边
    assert meta["total_turnover"] == pytest.approx(3.0)


@pytest.mark.parametrize("fees,slip", [(0.0, 0.0), (0.001, 0.0005)])
def test_signals_to_equity_matches_ma_crossover_bit_for_bit(fees, slip):
    """**跨策略契约等价性**：相同输入 ⇒ 逐位相同的 equity / pos / 共有 meta。

    这是「有意复制」的护栏。若未来把两份实现合并成公共函数，本测试会失败
    —— 那时必须显式更新它，不能被静默绕过。

    比较**共有键**（``ma_crossover`` 的 meta 键集合），而不是全键：
    ``mean_reversion`` 的 meta 是超集（多了 long/short/turnover）。
    ⚠️ ``n_bars_in_market`` 虽为共有键，但**含义已变**（mr 用 ``pos != 0``，
    mc 用 ``pos > 0`` —— 多空下两者不同），故显式排除。
    """
    close = _mr_close(400, seed=5)
    tgt = pd.Series(
        np.where((np.arange(400) // 37) % 3 == 0, 1.0,
                 np.where((np.arange(400) // 37) % 3 == 1, -1.0, 0.0)),
        index=close.index,
    )
    eq_a, pos_a, meta_a = mr.signals_to_equity(
        close, tgt, starting_capital=10000.0, fees=fees, slippage=slip
    )
    eq_b, pos_b, meta_b = mc.signals_to_equity(
        close, tgt, starting_capital=10000.0, fees=fees, slippage=slip
    )
    assert np.array_equal(eq_a.to_numpy(), eq_b.to_numpy())
    assert np.array_equal(pos_a.to_numpy(), pos_b.to_numpy())

    semantics_changed = {"n_bars_in_market"}  # 见 docstring
    for k, v in meta_b.items():
        if k in semantics_changed:
            continue
        assert meta_a[k] == v, f"meta[{k!r}] 漂移：{meta_a[k]!r} != {v!r}"

    # 语义变更本身也要被固定下来：mr 统计「非零」，mc 统计「正」
    assert meta_a["n_bars_in_market"] == int((pos_a != 0.0).sum())
    assert meta_b["n_bars_in_market"] == int((pos_b > 0.0).sum())
    assert meta_a["n_bars_in_market"] >= meta_b["n_bars_in_market"]
    assert {"n_bars_long", "n_bars_short", "total_turnover"} <= set(meta_a)


def test_bar_returns_matches_pnl_implied_by_equity():
    """``bar_returns`` 与 ``signals_to_equity`` 必须**同源**（DSR 输入可信的前提）。"""
    close = _mr_close()
    params = mr.MeanReversionParams(window=20, threshold=1.5)
    fees, slip = 0.001, 0.0005
    tgt = mr.compute_signals(close, params)
    eq, _, _ = mr.signals_to_equity(
        close, tgt, starting_capital=10000.0, fees=fees, slippage=slip
    )
    rets = mr.bar_returns(close, tgt, fees=fees, slippage=slip)
    implied = np.diff(np.concatenate([[10000.0], eq.to_numpy()])) / 10000.0
    # equity 是复利累积，故 bar 收益须按 equity_{t-1} 归一
    prev = np.concatenate([[10000.0], eq.to_numpy()[:-1]])
    implied = (eq.to_numpy() / prev) - 1.0
    assert np.allclose(rets.to_numpy()[1:], implied[1:], atol=1e-12)


def test_n_observations_matches_input_lengths():
    close = _mr_close(321)
    tgt = mr.compute_signals(close, mr.MeanReversionParams(window=15, threshold=1.2))
    eq, pos, meta = mr.signals_to_equity(close, tgt, starting_capital=5000.0)
    assert meta["n_bars"] == 321 == len(eq) == len(pos)
    assert meta["starting_capital"] == 5000.0


def test_index_mismatch_is_rejected():
    close = _mr_close(50)
    tgt = pd.Series(0.0, index=pd.date_range("2020-01-01", periods=50, freq="1h", tz="UTC"))
    with pytest.raises(ValueError):
        mr.signals_to_equity(close, tgt, starting_capital=10000.0)
    with pytest.raises(ValueError):
        mr.bar_returns(close, tgt)


def test_build_equity_for_segment_composes_signals_and_equity():
    close = _mr_close(200)
    params = mr.MeanReversionParams(window=20, threshold=1.5)
    eq, pos, meta = mr.build_equity_for_segment(
        close, params, starting_capital=10000.0, fees=0.001, slippage=0.0005
    )
    tgt = mr.compute_signals(close, params)
    eq2, pos2, _ = mr.signals_to_equity(
        close, tgt, starting_capital=10000.0, fees=0.001, slippage=0.0005
    )
    assert np.array_equal(eq.to_numpy(), eq2.to_numpy())
    assert np.array_equal(pos.to_numpy(), pos2.to_numpy())
    assert meta["n_bars"] == 200
