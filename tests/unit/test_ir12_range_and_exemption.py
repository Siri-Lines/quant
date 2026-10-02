"""IR-12 与 ``ungoverned_scope`` 全局 fail-open 的回归测试（2026-09-24 修复）。

本文件覆盖**两个已修复的缺陷**：

1. **IR-12 —— 退化区间穿过相位门 fail-open**
   ``access._range_of`` 曾不校验 ``start < end``。半开区间相交
   （``a.start < b.end and b.start < a.end``）对退化区间（宽度 ≤ 0）恒为
   ``False`` ⇒ ``segments_intersecting`` 返回 ``()`` ⇒ ``_decide`` 落
   「不落在任何已声明段内 -> 不阻止」的兜底分支 ⇒ **静默放行**。
   现在 ``_range_of`` 直接拒绝退化/倒置区间，``guard_range`` 以
   ``ILLEGAL_REQUEST_RANGE`` 硬失败；``utils.slice_range`` 另在过门前
   调用 ``TimeRange.validate()``。

2. **``ungoverned_scope`` 全局 fail-open**
   豁免曾只携带 ``reason``，于是 ``guard_range`` / ``guard_segment``
   一旦看到任何豁免就对**所有**后续调用放行（与请求区间无关）。
   现在豁免必须携带其声明区间，只有与该区间相交的请求才放行；
   不声明区间 ⇒ 豁免实质无效（fail-closed 默认值）。

两个缺陷都必须覆盖用户指定的两个场景：``[t, t)`` 与 ``[t, t+1ns)``。
"""

from __future__ import annotations

import pandas as pd
import pytest

from quantlab import access, utils


@pytest.fixture(scope="module")
def oos_decl():
    d = access.declared_segments().get("OOS")
    assert d is not None and d.is_locked_in_research, "OOS 未被声明为锁段，前提已变化"
    return d


# ======================================================================
# IR-12：退化区间
# ======================================================================


@pytest.mark.unit
def test_ir12_zero_width_range_is_denied(oos_decl) -> None:
    """``[t, t)``（宽度 0）⇒ **拒绝**（修复前为静默放行）。"""
    t = oos_decl.start
    rng = utils.TimeRange.parse(t, t)
    assert rng.start == rng.end, "前提：该区间必须是退化区间"

    with pytest.raises(access.SegmentAccessDenied) as ei:
        access.guard_range(rng, phase=access.RESEARCH, purpose="ir12-zero-width")
    assert "ILLEGAL_REQUEST_RANGE" in str(ei.value)


@pytest.mark.unit
def test_ir12_zero_width_denied_in_every_phase(oos_decl) -> None:
    """退化区间的拒绝与相位无关（它是**非法输入**，不是相位问题）。"""
    t = oos_decl.start
    rng = utils.TimeRange.parse(t, t)
    for phase in (None, access.RESEARCH, access.FROZEN_EVALUATION):
        with pytest.raises(access.SegmentAccessDenied):
            access.guard_range(rng, phase=phase, purpose=f"ir12-phase={phase}")


@pytest.mark.unit
def test_ir12_one_nanosecond_range_is_legal_and_treated_normally(oos_decl) -> None:
    """``[t, t+1ns)``（正宽度）⇒ **合法**，仍走正常相位判定（RESEARCH 下被拒）。"""
    t = oos_decl.start
    rng = utils.TimeRange.parse(t, t + pd.Timedelta(nanoseconds=1))
    assert rng.start < rng.end, "前提：该区间必须有正宽度"

    with pytest.raises(access.SegmentAccessDenied) as ei:
        access.guard_range(rng, phase=access.RESEARCH, purpose="ir12-1ns")
    # 必须是「相位拒绝」而非「非法区间拒绝」—— 证明 1ns 是合法区间
    assert "OOS_BLOCKED_IN_RESEARCH_PHASE" in str(ei.value)

    # 同一区间在 FROZEN_EVALUATION 下放行 ⇒ 证明它确实被当作合法区间处理
    dec = access.guard_range(rng, phase=access.FROZEN_EVALUATION, purpose="ir12-1ns-frozen")
    assert dec.allowed is True


@pytest.mark.unit
def test_ir12_inverted_range_is_denied(oos_decl) -> None:
    """倒置区间（``end < start``）同样被拒。"""
    t = oos_decl.start
    rng = utils.TimeRange.parse(t + pd.Timedelta(hours=1), t)
    with pytest.raises(access.SegmentAccessDenied):
        access.guard_range(rng, phase=access.FROZEN_EVALUATION, purpose="ir12-inverted")


@pytest.mark.unit
def test_ir12_segments_intersecting_is_total_not_raising(oos_decl) -> None:
    """``segments_intersecting`` 是**纯查询**：退化区间返回 ``()``，不抛异常。

    这是刻意的分工 —— 查询函数不负责拒绝，拒绝由门（``guard_range``）负责。
    断言这一点是为了防止有人「修」成让查询函数抛异常（会破坏调用方契约）。
    """
    t = oos_decl.start
    assert access.segments_intersecting(utils.TimeRange.parse(t, t)) == ()
    # 有正宽度的区间正常返回
    assert access.segments_intersecting(
        utils.TimeRange.parse(t, t + pd.Timedelta(hours=1))
    ) == ("OOS",)


@pytest.mark.unit
def test_ir12_slice_range_rejects_degenerate_before_gate() -> None:
    """``utils.slice_range`` 在过门前就 ``validate()`` 退化区间（更早、更明确）。"""
    idx = pd.date_range("2025-07-01", periods=3, freq="1D", tz="UTC")
    df = pd.DataFrame({"close": [1.0, 2.0, 3.0]}, index=idx)
    rng = utils.TimeRange.parse(idx[0], idx[0])
    with pytest.raises(ValueError):
        utils.slice_range(df, rng, phase=access.RESEARCH, purpose="ir12-slice")


@pytest.mark.unit
def test_ir12_slice_range_normal_and_1ns_still_work() -> None:
    """回归：``[t, t+1ns)`` 与正常区间在 ``slice_range`` 下仍可工作（非退化路径未被误伤）。"""
    idx = pd.date_range("2025-01-01", periods=5, freq="1D", tz="UTC")
    df = pd.DataFrame({"close": [1.0, 2.0, 3.0, 4.0, 5.0]}, index=idx)
    # IS_Train 内（研究相位允许）
    rng = utils.TimeRange.parse(idx[0], idx[3])
    out = utils.slice_range(df, rng, phase=access.RESEARCH, purpose="ir12-normal")
    assert len(out) == 3
    # 1ns 区间：合法且半开 ⇒ 恰好包含起点那一根 bar（>= start 且 < start+1ns）
    tiny = utils.TimeRange.parse(idx[0], idx[0] + pd.Timedelta(nanoseconds=1))
    out2 = utils.slice_range(df, tiny, phase=access.RESEARCH, purpose="ir12-1ns-slice")
    assert len(out2) == 1
    assert out2.index[0] == idx[0]


# ======================================================================
# ungoverned_scope：作用域 = 其声明的区间
# ======================================================================


@pytest.mark.unit
def test_exemption_only_applies_within_its_declared_range(oos_decl) -> None:
    """豁免**只**对声明区间生效；区间外请求仍被正常拒绝。"""
    wide = utils.TimeRange.parse(oos_decl.start, oos_decl.start + pd.Timedelta(hours=1))

    # 区间外（IS_Train 内的一小段）
    elsewhere = (pd.Timestamp("2024-06-01", tz="UTC"), pd.Timestamp("2024-06-02", tz="UTC"))
    with access.ungoverned_scope("ir12-test: exempt elsewhere", ranges=elsewhere):
        with pytest.raises(access.SegmentAccessDenied):
            access.guard_range(wide, phase=access.RESEARCH, purpose="exempt-outside")


@pytest.mark.unit
def test_exemption_without_range_is_inert(oos_decl) -> None:
    """``ranges`` 缺省 = 不覆盖任何区间 ⇒ 豁免实质无效（fail-closed 默认值）。"""
    wide = utils.TimeRange.parse(oos_decl.start, oos_decl.start + pd.Timedelta(hours=1))
    with access.ungoverned_scope("ir12-test: no ranges"):
        with pytest.raises(access.SegmentAccessDenied):
            access.guard_range(wide, phase=access.RESEARCH, purpose="exempt-inert")


@pytest.mark.unit
def test_exemption_covers_declared_range(oos_decl) -> None:
    """豁免覆盖 OOS 声明区间 ⇒ 该区间内请求放行（豁免仍可用，未被收紧到失效）。"""
    wide = utils.TimeRange.parse(oos_decl.start, oos_decl.start + pd.Timedelta(hours=1))
    with access.ungoverned_scope(
        "ir12-test: forensic review", ranges=utils.TimeRange.parse(oos_decl.start, oos_decl.end)
    ):
        dec = access.guard_range(wide, phase=access.RESEARCH, purpose="exempt-covered")
        assert dec.allowed is True
        assert dec.reason == "UNGOVERNED_EXEMPT"


@pytest.mark.unit
def test_exemption_rejects_degenerate_range(oos_decl) -> None:
    """豁免区间本身退化 ⇒ ``ValueError``（否则豁免成为 IR-12 的绕过口）。"""
    t = oos_decl.start
    with pytest.raises(ValueError):
        with access.ungoverned_scope("ir12-test: degenerate exempt", ranges=(t, t)):
            pass  # pragma: no cover


@pytest.mark.unit
def test_exemption_record_carries_ranges_for_audit(oos_decl) -> None:
    """豁免登记册必须记录其声明区间（否则无法回答「放过的是哪个区间」）。"""
    before = len(access.ungoverned_suspensions())
    with access.ungoverned_scope(
        "ir12-test: audit trail", ranges=utils.TimeRange.parse(oos_decl.start, oos_decl.end)
    ):
        pass
    recs = access.ungoverned_suspensions()
    assert len(recs) == before + 1
    last = recs[-1]
    assert last["reason"] == "ir12-test: audit trail"
    assert last["ranges"], "豁免记录必须携带区间"
    assert last["ranges"][0][0].startswith("2025-07-01")


@pytest.mark.unit
def test_exemption_does_not_leak_after_context_exit(oos_decl) -> None:
    """``with`` 退出后豁免必须失效（``ContextVar`` 语义未被破坏）。"""
    wide = utils.TimeRange.parse(oos_decl.start, oos_decl.start + pd.Timedelta(hours=1))
    with access.ungoverned_scope(
        "ir12-test: leak check", ranges=utils.TimeRange.parse(oos_decl.start, oos_decl.end)
    ):
        assert access.current_exemption() is not None
    assert access.current_exemption() is None
    assert access.current_exemption_record() is None
    with pytest.raises(access.SegmentAccessDenied):
        access.guard_range(wide, phase=access.RESEARCH, purpose="exempt-leak")


@pytest.mark.unit
def test_guard_segment_requires_exemption_to_cover_the_segment(oos_decl) -> None:
    """``guard_segment`` 只在豁免覆盖**该段声明区间**时放行。"""
    elsewhere = (pd.Timestamp("2024-06-01", tz="UTC"), pd.Timestamp("2024-06-02", tz="UTC"))
    with access.ungoverned_scope("ir12-test: elsewhere only", ranges=elsewhere):
        with pytest.raises(access.SegmentAccessDenied):
            access.guard_segment("OOS", phase=access.RESEARCH, purpose="seg-outside")

    with access.ungoverned_scope(
        "ir12-test: covers OOS", ranges=utils.TimeRange.parse(oos_decl.start, oos_decl.end)
    ):
        dec = access.guard_segment("OOS", phase=access.RESEARCH, purpose="seg-covered")
        assert dec.allowed is True
        assert dec.reason == "UNGOVERNED_EXEMPT"
