"""真实数据端到端验证（Phase 1.5 新增；此前**零**真实数据用例）。

审计缺口
--------
Phase 1 的 252 个用例**全部**基于合成数据（conftest 的确定性夹具）。
这意味着「引擎在真实 RAW 上能否跑通」从未被验证过 —— 而真实数据的
索引时区、bar 密度、缺口、NaN 分布与合成数据都不同。

本文件补上这一层，链路严格按生产顺序：

    RAW parquet
      -> utils.load_segment（受相位门治理的读）
      -> VBT 组合模拟（只是模拟，不是指标权威）
      -> adapters.from_portfolio
      -> evaluate_all_metrics（39 项：17 契约 + 8 支撑 + 14 其它）
      -> engine.build_evaluation_payload
      -> schema.write_evaluation_json（严格 JSON，allow_nan=False）

边界（**只做验证，不产出正式结果**）
----------------------------------
  * 只读 RAW / 配置 / manifest，**不写**任何 ``data/`` 内容；
  * 输出写到 ``tmp_path``，**不触碰** ``results.tsv`` / ``svgresults.tsv`` / ``experiments/``
    （前后哈希比对，见 ``test_no_ledger_or_result_pollution``）；
  * **不读 OOS 数据**：OOS 门的 FROZEN_EVALUATION 路径只用 gate 探针验证可达性，
    不实际读取被锁段（避免任何形式的 OOS 消耗）；
  * 不做任何参数搜索 / 选择（那是 WFO 的职责，不是本测试的）。
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from quantlab import access, utils
from quantlab.evaluation import (
    PHASE1_METRICS,
    SUPPORTING_METRICS,
    EvaluationContext,
    RESEARCH_PHASE,
    Segment,
    adapters,
    build_evaluation_payload,
    metrics,
    schema,
)

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[2]
SYMBOL = "BTC/USDT:USDT"
TIMEFRAME = "1h"


def _sha(p: Path) -> str | None:
    if not p.is_file():
        return None
    return hashlib.sha256(p.read_bytes()).hexdigest()


@pytest.fixture(scope="module")
def raw_close():
    """读取真实 RAW 的 IS_Train 段（唯一允许的研究相位读取）。

    作用域=module：真实数据加载约 1 秒，避免每个用例重复 IO。
    """
    config = utils.load_config(None)
    with access.phase_scope(access.RESEARCH):
        close, rng = utils.load_segment(SYMBOL, TIMEFRAME, config, "IS_Train")
    return close, rng, config


# ======================================================================
# 1) 真实数据本身的形状与治理
# ======================================================================


def test_real_raw_is_loadable_and_well_formed(raw_close):
    """真实 RAW 必须可读，且索引满足契约（UTC、单调、无重复、有量）。"""
    close, rng, _cfg = raw_close
    assert len(close) > 10_000, f"IS_Train 段样本量异常：{len(close)}"
    assert isinstance(close.index, pd.DatetimeIndex)
    assert str(close.index.tz) == "UTC", f"索引时区必须是 UTC，实际 {close.index.tz}"
    assert close.index.is_monotonic_increasing, "索引必须单调递增"
    assert not close.index.has_duplicates, "索引不得有重复时间戳"
    assert np.isfinite(close.to_numpy(dtype="float64")).all(), "收盘价含非有限值"
    # 区间必须与切分配置声明一致（半开 [start, end)）
    declared = utils.declared_segment_range("IS_Train")
    assert rng.start == declared.start and rng.end == declared.end
    assert close.index[0] >= declared.start and close.index[-1] < declared.end


def test_real_oos_is_denied_in_research_phase(raw_close):
    """真实数据上的相位门：RESEARCH 相读 OOS -> 内核拒绝（不是「约定不读」）。"""
    _close, _rng, config = raw_close
    with access.phase_scope(access.RESEARCH):
        with pytest.raises(access.SegmentAccessDenied):
            utils.load_segment(SYMBOL, TIMEFRAME, config, "OOS")


def test_real_oos_gate_is_reachable_under_frozen_evaluation_without_reading():
    """FROZEN_EVALUATION 相下 OOS 段在**门层面**可达（不实际读取数据）。

    只调用 ``guard_segment`` 咨询门；不调用任何切片/IO。
    这样既证明「两相模型不是纸面规则」，又**零 OOS 数据消耗**。
    """
    with access.phase_scope(access.FROZEN_EVALUATION):
        d = access.guard_segment("OOS", purpose="gate probe (no data read)")
    assert d.allowed is True
    assert d.phase == access.FROZEN_EVALUATION
    assert "OOS" in d.intersected


def test_real_manifest_supplies_data_version():
    """data_version 必须来自 manifest（真实值，不能是占位符）。"""
    mf = ROOT / "data" / "manifests" / "manifest.json"
    assert mf.is_file(), "缺少 manifest.json：数据版本不可追溯"
    dv = json.loads(mf.read_text(encoding="utf-8")).get("data_version")
    assert dv and len(str(dv)) >= 16, f"data_version 可疑：{dv!r}"


# ======================================================================
# 2) 真实数据上的完整指标链
# ======================================================================


def _run_chain(close: pd.Series) -> tuple[dict, dict]:
    """真实平仓价 -> VBT 模拟 -> 适配器 -> canonical 指标 -> 段结果。"""
    import vectorbt as vbt

    entries, exits = _signals(close)
    pf = vbt.Portfolio.from_signals(
        close=close,
        entries=entries,
        exits=exits,
        fees=0.001,
        slippage=0.0005,
        init_cash=10000.0,
        freq="1h",
        direction="longonly",
    )
    inp = adapters.from_portfolio(
        pf,
        segment=Segment.IS_TRAIN,
        starting_capital=10000.0,
        timeframe=TIMEFRAME,
        fees_rate=0.001,
        slippage_rate=0.0005,
    )
    ctx = EvaluationContext(
        timeframe=TIMEFRAME,
        symbol=SYMBOL,
        data_version="REAL_E2E_PROBE",
        configuration_version="REAL_E2E_PROBE",
        code_version="REAL_E2E_PROBE",
        phase=RESEARCH_PHASE,
    )
    payload = build_evaluation_payload({Segment.IS_TRAIN: inp}, ctx)
    return payload, {"pf": pf, "inp": inp, "entries": entries, "exits": exits}


def _signals(close: pd.Series) -> tuple[pd.Series, pd.Series]:
    """与 WFO 引擎同一信号口径（双均线交叉），并按契约 shift(1)。"""
    fast = close.rolling(12, min_periods=12).mean()
    slow = close.rolling(26, min_periods=26).mean()
    raw_entry = (fast > slow) & (fast.shift(1) <= slow.shift(1))
    raw_exit = (fast < slow) & (fast.shift(1) >= slow.shift(1))
    return (
        raw_entry.shift(1).fillna(False).astype(bool),
        raw_exit.shift(1).fillna(False).astype(bool),
    )


def test_real_chain_produces_fully_valid_metric_set(raw_close):
    """39 项指标全部产出，且**每一项**都通过 schema 的不变式校验。"""
    close, _rng, _cfg = raw_close
    payload, _art = _run_chain(close)

    seg = payload["segments"][Segment.IS_TRAIN]
    got = set(seg["metrics"])
    expected = set(PHASE1_METRICS + SUPPORTING_METRICS)
    assert expected <= got, f"缺少指标：{sorted(expected - got)}"

    problems: list[str] = []
    for name, m in seg["metrics"].items():
        problems += schema.validate_metric_result(name, m, f"$.{name}")
    assert problems == [], "\n".join(problems)

    # 真实数据上核心指标必须真的算出来了（不是整片 NOT_PERFORMED）
    for name in ("total_return", "sharpe", "max_drawdown", "trade_count", "cagr"):
        assert seg["metrics"][name]["status"] == "COMPLETED", (name, seg["metrics"][name])


def test_real_chain_matches_vectorbt_on_real_data(raw_close):
    """真实数据上的对账：canonical 指标 vs VectorBT 直算，契约 ≤1e-12 / 计数精确。"""
    close, _rng, _cfg = raw_close
    _payload, art = _run_chain(close)
    inp, pf = art["inp"], art["pf"]

    M, A, R = 1e-12, 1e-12, 1e-12
    tr = metrics.total_return(inp)["value"]
    sh = metrics.sharpe(inp, inp.annualization())["value"]
    dd = metrics.max_drawdown(inp)["value"]
    tc = metrics.trade_count(inp, basis=metrics.TRADE_BASIS_POSITIONS)["value"]

    assert abs(tr - float(pf.total_return())) <= A + R * abs(float(pf.total_return()))
    assert abs(sh - float(pf.sharpe_ratio())) <= A + R * abs(float(pf.sharpe_ratio()))
    assert abs(dd - float(pf.max_drawdown())) <= M + R * abs(float(pf.max_drawdown()))
    assert tc == float(pf.trades.count()), f"成交计数必须精确：{tc} vs {pf.trades.count()}"


def test_real_chain_is_deterministic(raw_close):
    """同一真实输入重复跑 -> 数值逐位一致（可复现性）。"""
    close, _rng, _cfg = raw_close
    p1, _ = _run_chain(close)
    p2, _ = _run_chain(close)
    m1 = p1["segments"][Segment.IS_TRAIN]["metrics"]
    m2 = p2["segments"][Segment.IS_TRAIN]["metrics"]
    assert set(m1) == set(m2)
    for name in m1:
        assert m1[name]["value"] == m2[name]["value"], f"{name} 不可复现"
        assert m1[name]["status"] == m2[name]["status"]


def test_real_chain_strict_json_roundtrip(raw_close, tmp_path):
    """严格 JSON：写盘后必须能读回，且**不存在** NaN/Infinity 字面量。"""
    close, _rng, _cfg = raw_close
    payload, _art = _run_chain(close)
    out = tmp_path / "eval.json"
    schema.write_evaluation_json(out, payload)

    text = out.read_text(encoding="utf-8")
    assert "NaN" not in text and "Infinity" not in text
    reloaded = json.loads(text)
    seg = reloaded["segments"][Segment.IS_TRAIN]
    # 非 COMPLETED/WARNING 的指标必须是 null（不得是 0 或哨兵值）
    for name, m in seg["metrics"].items():
        if m["status"] not in ("COMPLETED", "WARNING"):
            assert m["value"] is None, f"{name} 的 value 应为 null，实际 {m['value']!r}"
            assert m["reason"], f"{name} 缺少 reason"
        else:
            assert math.isfinite(float(m["value"])), f"{name} 非有限值"


def test_no_ledger_or_result_pollution(tmp_path):
    """端到端链路**不得**写 results.tsv / svgresults.tsv / experiments/ / data/。"""
    watched = [
        ROOT / "results.tsv",
        ROOT / "svgresults.tsv",
        ROOT / "experiments" / "trial_ledger.tsv",
        ROOT / "experiments" / "oos_evaluation_ledger.json",
        ROOT / "data" / "manifests" / "manifest.json",
    ]
    before = {str(p): _sha(p) for p in watched}
    before_exp = sorted(p.name for p in (ROOT / "experiments").glob("*"))
    before_data = sorted(p.name for p in (ROOT / "data" / "processed").glob("*"))

    # 跑一遍真实链路（输出只落 tmp_path）
    config = utils.load_config(None)
    with access.phase_scope(access.RESEARCH):
        close, _rng = utils.load_segment(SYMBOL, TIMEFRAME, config, "IS_Train")
    payload, _art = _run_chain(close)
    schema.write_evaluation_json(tmp_path / "probe.json", payload)

    after = {str(p): _sha(p) for p in watched}
    assert before == after, f"被禁写的产物发生变化：{before} -> {after}"
    assert before_exp == sorted(p.name for p in (ROOT / "experiments").glob("*"))
    assert before_data == sorted(p.name for p in (ROOT / "data" / "processed").glob("*"))


def test_real_raw_files_are_never_modified(tmp_path):
    """RAW 是唯一事实来源：本测试前后 parquet 的 sha256 必须完全一致。"""
    raw = sorted((ROOT / "data" / "raw" / "binance" / "futures").glob("*.parquet"))
    assert raw, "找不到 RAW parquet"
    before = {p.name: _sha(p) for p in raw}

    config = utils.load_config(None)
    with access.phase_scope(access.RESEARCH):
        utils.load_segment(SYMBOL, TIMEFRAME, config, "IS_Train")

    assert before == {p.name: _sha(p) for p in raw}, "RAW 被修改（违反只读铁律）"
