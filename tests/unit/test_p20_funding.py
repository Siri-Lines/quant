"""P20：资金费率成本项（对齐 / 符号 / 开关 / 零变化回归）。

对应任务书 B4 的五条硬要求：
1. **关闭回归** —— ``funding_rates=None`` 时逐位复现旧口径；
2. **4h/8h 混排** —— 同一段里 8h 与 4h 标的共存，各按自身节奏结算；
3. **+1ms 偏移** —— ``floor("h")`` 归一后才与 bar 对齐；
4. **多付空收符号** —— ``rate>0`` 时长腿付、短腿收；
5. **注入常数费率手算对照** —— 解析解与实现逐位一致。
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quantlab import funding as fnd
from quantlab.strategies import cross_sectional as cs

HOUR = pd.Timedelta(hours=1)


# ----------------------------------------------------------------------
# 夹具：合成 bar 栅格（3 天 1h）与两档节奏的费率记录
# ----------------------------------------------------------------------
def _bars(n_hours: int = 72, start: str = "2024-01-01") -> pd.DatetimeIndex:
    return pd.date_range(start=start, periods=n_hours, freq="1h", tz="UTC")


def _close(bars: pd.DatetimeIndex, cols: list[str], *, drift: float = 0.001) -> pd.DataFrame:
    """确定性价格：每根 bar 按列序号做不同斜率，避免除零/零波动。"""
    n = len(bars)
    data = {}
    for j, col in enumerate(cols):
        data[col] = 100.0 * np.exp((drift * (j + 1)) * np.arange(n))
    return pd.DataFrame(data, index=bars)


def _records(
    symbol: str,
    hours: tuple[int, ...],
    bars: pd.DatetimeIndex,
    *,
    rate: float,
    offset_ms: int = 0,
) -> list[dict]:
    """在 ``bars`` 覆盖的整点上按给定小时集合生成结算记录。"""
    end = bars[-1] + HOUR
    stamps = pd.date_range(bars[0].floor("D"), end, freq="1h", tz="UTC", inclusive="left")
    picked = [t for t in stamps if t.hour in hours]
    return [
        {
            "symbol": symbol,
            "fundingTime": int(t.timestamp() * 1000) + offset_ms,
            "fundingRate": rate,
            "markPrice": 100.0,
            "rateType": "Regular",
        }
        for t in picked
    ]


# ----------------------------------------------------------------------
# 1. 关闭回归：funding_rates=None 与旧公式逐位一致
# ----------------------------------------------------------------------
def test_funding_disabled_is_bit_identical_to_legacy_formula():
    bars = _bars()
    cols = ["A", "B", "C"]
    close = _close(bars, cols)
    params = cs.CrossSectionalParams(
        signal_family="momentum",
        ranking_window=24,
        n_quantiles=2,
        rebalance_frequency=24,
        weighting="equal_weight",
    )
    tw = cs.build_target_weights(close, params)

    # 旧口径的逐字重写（P18 之前的唯一实现）
    c = pd.DataFrame(close, dtype="float64")
    t = pd.DataFrame(tw, dtype="float64").reindex(index=c.index, columns=c.columns)
    w = t.shift(1).fillna(0.0)
    rets = c.pct_change().fillna(0.0)
    legacy = (w * rets).sum(axis=1) - (w - w.shift(1).fillna(0.0)).abs().sum(axis=1) * (
        0.001 + 0.0005
    )

    got = cs.bar_returns(close, tw, fees=0.001, slippage=0.0005)
    np.testing.assert_array_equal(got.to_numpy(), legacy.to_numpy())

    eq_off, _, _ = cs.build_equity_for_segment(
        close, params, starting_capital=10_000.0, fees=0.001, slippage=0.0005
    )
    eq_ref = (1.0 + legacy).cumprod() * 10_000.0
    np.testing.assert_array_equal(eq_off.to_numpy(), eq_ref.to_numpy())


# ----------------------------------------------------------------------
# 2. 4h/8h 混排
# ----------------------------------------------------------------------
def test_mixed_4h_and_8h_cadence_is_detected_and_aligned():
    bars = _bars(72)
    recs = pd.DataFrame(
        _records("EIGHT/USDT:USDT", (0, 8, 16), bars, rate=0.0001)
        + _records("FOUR/USDT:USDT", (0, 4, 8, 12, 16, 20), bars, rate=0.0002)
    )
    norm = fnd.normalize_records(recs)
    cadence = fnd.detect_cadence(norm)
    assert cadence["EIGHT/USDT:USDT"].interval_hours == 8
    assert cadence["FOUR/USDT:USDT"].interval_hours == 4
    assert cadence["FOUR/USDT:USDT"].per_day == 6

    cols = ["EIGHT/USDT:USDT", "FOUR/USDT:USDT"]
    rates, meta = fnd.build_aligned_rates(recs, bars, cols)
    assert meta["by_interval"]["8"] == ["EIGHT/USDT:USDT"]
    assert meta["by_interval"]["4"] == ["FOUR/USDT:USDT"]

    # 8h 标的：只有 0/8/16 点在非零；4h 标的：6 个点全非零
    nz8 = list(rates.index[rates["EIGHT/USDT:USDT"] != 0.0])
    nz4 = list(rates.index[rates["FOUR/USDT:USDT"] != 0.0])
    assert {t.hour for t in nz8} == {0, 8, 16}
    assert {t.hour for t in nz4} == {0, 4, 8, 12, 16, 20}
    assert len(nz8) == 9 and len(nz4) == 18  # 3 天
    assert (rates["EIGHT/USDT:USDT"] == 0.0001).sum() == 9


# ----------------------------------------------------------------------
# 3. +1ms 偏移
# ----------------------------------------------------------------------
def test_plus_one_millisecond_offset_is_floored_to_hour():
    bars = _bars(24)
    recs = pd.DataFrame(
        _records("BTC/USDT:USDT", (0, 8, 16), bars, rate=0.0003, offset_ms=1)
    )
    raw_ts = pd.to_datetime(recs["fundingTime"], unit="ms", utc=True)
    assert (raw_ts != raw_ts.dt.floor("h")).all(), "夹具应全部带 +1ms 偏移"

    norm = fnd.normalize_records(recs)
    assert (norm[fnd.COL_FUNDING_HOUR] == norm[fnd.COL_FUNDING_HOUR].dt.floor("h")).all()
    assert norm[fnd.COL_FUNDING_HOUR].dt.minute.eq(0).all()

    rates, _ = fnd.build_aligned_rates(recs, bars, ["BTC/USDT:USDT"])
    # 偏移未归一会导致与 bar 索引完全对不上（全 0）
    assert (rates["BTC/USDT:USDT"] != 0.0).sum() == 3


def test_half_open_segment_excludes_settlement_on_right_endpoint():
    """段右端点上的结算属于下一段 —— 必须排除（半开区间纪律）。"""
    bars = _bars(24)  # [2024-01-01 00:00, 2024-01-02 00:00)
    recs = _records("BTC/USDT:USDT", (0, 8, 16), bars, rate=0.0003)
    right_endpoint = bars[-1] + HOUR  # 2024-01-02 00:00 = 段外第一刻
    extra = dict(recs[0])
    extra["fundingTime"] = int(right_endpoint.timestamp() * 1000)
    recs = recs + [extra]

    rates, meta = fnd.build_aligned_rates(pd.DataFrame(recs), bars, ["BTC/USDT:USDT"])
    assert meta["window"] == ["2024-01-01 00:00:00+00:00", "2024-01-02 00:00:00+00:00"]
    assert meta["n_records"] == 3, "右端点那条必须被半开区间排除"
    assert (rates["BTC/USDT:USDT"] != 0.0).sum() == 3
    assert right_endpoint not in rates.index


# ----------------------------------------------------------------------
# 4. 符号：多付空收
# ----------------------------------------------------------------------
def test_long_pays_and_short_receives_when_rate_positive():
    bars = _bars(24)
    cols = ["A", "B"]
    w = pd.DataFrame({"A": [0.5] * len(bars), "B": [-0.5] * len(bars)}, index=bars)
    rate = 0.001
    rates = pd.DataFrame(rate, index=bars, columns=cols)

    cost = fnd.funding_cost_series(w, rates)
    # 多 0.5 付 0.5*rate；空 0.5 收 0.5*rate ⇒ 净 0
    assert cost.iloc[1] == pytest.approx(0.5 * rate - 0.5 * rate, abs=0.0)

    only_long = pd.DataFrame({"A": [0.5] * len(bars), "B": [0.0] * len(bars)}, index=bars)
    assert fnd.funding_cost_series(only_long, rates).iloc[0] == pytest.approx(0.5 * rate)
    only_short = pd.DataFrame({"A": [0.0] * len(bars), "B": [-0.5] * len(bars)}, index=bars)
    assert fnd.funding_cost_series(only_short, rates).iloc[0] == pytest.approx(-0.5 * rate)


# ----------------------------------------------------------------------
# 5. 常数费率手算对照
# ----------------------------------------------------------------------
def test_constant_rate_hand_calculation_matches_equity():
    bars = _bars(72)
    cols = ["A", "B", "C", "D"]
    close = _close(bars, cols)
    rate = 0.0004
    rates = pd.DataFrame(rate, index=bars, columns=cols)

    # 恒定目标权重：全多头 0.25（w = tw.shift(1)，首 bar 为 0）
    tw = pd.DataFrame(0.25, index=bars, columns=cols)
    eq, w, _ = cs.signals_to_equity(
        close,
        tw,
        starting_capital=1.0,
        fees=0.0,
        slippage=0.0,
        funding_rates=rates,
    )
    w = w.fillna(0.0)
    # 手算：每 bar funding_cost = Σ w*rate = 0.25*4*rate = rate（w 恒为 0.25）
    # 首 bar w=0 ⇒ 只付 (n-1) 次
    n = len(bars)
    expected_total = (n - 1) * (4 * 0.25 * rate)
    # 价格恒定 ⇒ gross_pnl = 0 ⇒ 权益只受 funding 拖累；用总成本反推校验
    c = pd.DataFrame(close, dtype="float64")
    rets = c.pct_change().fillna(0.0)
    gross = (w * rets).sum(axis=1)
    got_cost = (w * rates).sum(axis=1)
    assert got_cost.iloc[1:].sum() == pytest.approx(expected_total, rel=0, abs=1e-15)
    pnl = gross - got_cost
    np.testing.assert_allclose(eq.to_numpy(), (1.0 + pnl).cumprod().to_numpy(), rtol=0, atol=0)


# ----------------------------------------------------------------------
# 6. fail-closed：不得静默补 0
# ----------------------------------------------------------------------
def test_missing_settlement_raises_instead_of_zero_fill():
    bars = _bars(48)
    recs = pd.DataFrame(_records("BTC/USDT:USDT", (0, 8, 16), bars, rate=0.0001))
    recs = recs.drop(index=recs.index[3]).reset_index(drop=True)

    # 缺一条 ⇒ 节奏出现 16h 间隔（或覆盖不足）⇒ 必须抛错，绝不静默补 0
    with pytest.raises(fnd.FundingAlignmentError):
        fnd.build_aligned_rates(recs, bars, ["BTC/USDT:USDT"])


def test_alignment_raises_when_expected_hour_missing_but_cadence_intact():
    bars = _bars(48)
    recs = pd.DataFrame(_records("BTC/USDT:USDT", (0, 8, 16), bars, rate=0.0001))
    norm = fnd.normalize_records(recs)
    cadence = fnd.detect_cadence(norm)
    wide = fnd.to_wide(norm)
    # 人为删掉一条「应结算」的整点 ⇒ 对齐阶段必须硬失败
    drop_at = wide.index[4]
    wide_broken = wide.drop(index=drop_at)
    with pytest.raises(fnd.FundingAlignmentError, match="应结算小时缺数据"):
        fnd.align_to_bars(wide_broken, bars, ["BTC/USDT:USDT"], cadence)


def test_duplicate_settlement_in_same_hour_is_rejected():
    bars = _bars(24)
    recs = _records("BTC/USDT:USDT", (0, 8, 16), bars, rate=0.0001)
    dup = dict(recs[0])
    dup["fundingTime"] = dup["fundingTime"] + 1  # 同一小时再来一条
    with pytest.raises(fnd.FundingAlignmentError, match="重复"):
        fnd.normalize_records(pd.DataFrame(recs + [dup]))


def test_unknown_settlement_hour_is_rejected():
    bars = _bars(24)
    recs = _records("BTC/USDT:USDT", (0, 8, 16), bars, rate=0.0001)
    bad = dict(recs[0])
    bad["fundingTime"] = int(pd.Timestamp("2024-01-01 03:00", tz="UTC").timestamp() * 1000)
    with pytest.raises(fnd.FundingAlignmentError, match="不在"):
        fnd.normalize_records(pd.DataFrame([bad]))


def test_no_ffill_semantics_only_settlement_hour_is_nonzero():
    """回归「禁止 ffill」：非结算小时必须是 0，而不是上一期费率的复制。"""
    bars = _bars(24)
    recs = pd.DataFrame(_records("BTC/USDT:USDT", (0, 8, 16), bars, rate=0.0007))
    rates, _ = fnd.build_aligned_rates(recs, bars, ["BTC/USDT:USDT"])
    col = rates["BTC/USDT:USDT"]
    assert col.loc[col.index.hour == 8].eq(0.0007).all()
    assert col.loc[col.index.hour == 9].eq(0.0).all()
    assert col.loc[col.index.hour == 7].eq(0.0).all()
    # 若误用 ffill，08:00 的值会被复制到 08~15 共 8 根 bar
    assert int((col != 0.0).sum()) == 3


# ----------------------------------------------------------------------
# 7. 配置开关必须显式（无静默默认）
# ----------------------------------------------------------------------
def test_config_switch_is_mandatory():
    with pytest.raises(fnd.FundingConfigError, match="缺少 costs.funding"):
        fnd.read_funding_settings({"costs": {"fees": 0.001, "slippage": 0.0005}})
    with pytest.raises(fnd.FundingConfigError, match="enabled"):
        fnd.read_funding_settings({"costs": {"funding": {"raw_dir": "x"}}})
    with pytest.raises(fnd.FundingConfigError, match="bool"):
        fnd.read_funding_settings({"costs": {"funding": {"enabled": "false"}}})
    with pytest.raises(fnd.FundingConfigError, match="raw_dir"):
        fnd.read_funding_settings({"costs": {"funding": {"enabled": True}}})


def test_config_switch_reads_repo_config_explicitly():
    from quantlab import utils

    settings = fnd.read_funding_settings(utils.load_config())
    assert settings["enabled"] is False, "P20 交付时默认必须是关闭（回归口径）"
    assert str(settings["raw_dir"]).endswith("funding")


# ----------------------------------------------------------------------
# 8. 索引一致性守卫先于 reindex
# ----------------------------------------------------------------------
def test_mismatched_funding_shape_is_rejected_not_reindexed():
    bars = _bars(24)
    close = _close(bars, ["A", "B"])
    tw = pd.DataFrame(0.0, index=bars, columns=["A", "B"])
    bad = pd.DataFrame(0.0, index=bars[:-1], columns=["A", "B"])
    with pytest.raises(ValueError, match="索引不一致"):
        cs.bar_returns(close, tw, funding_rates=bad)

    bad_cols = pd.DataFrame(0.0, index=bars, columns=["B", "A"])
    with pytest.raises(ValueError, match="列"):
        cs.bar_returns(close, tw, funding_rates=bad_cols)
