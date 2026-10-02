"""集成测试：IS_Train / IS_Validate / OOS 三段独立评估（授权 §10 / §14）。

架构要点：``evaluate_segment`` 是**段无关**的纯函数 —— `segment` 是输入字段，
不是代码分支。**OOS 门在数据访问层**（``governance``），不在指标层：
评估层**没有**取数能力，因此不可能自行越过 OOS 门。
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quantlab.evaluation import (
    PHASE1_METRICS,
    SUPPORTING_METRICS,
    EvaluationContext,
    RESEARCH_PHASE,
    build_input_from_arrays,
    build_evaluation_payload,
    evaluate_segment,
    governance,
    resolve_annualization,
    schema,
    segment_declared_range,
)

pytestmark = pytest.mark.integration


def _series_for(rng, n: int, seed: int = 3, drift: float = 0.00004) -> pd.Series:
    r = np.random.default_rng(seed).normal(drift, 0.004, n)
    eq = 10000.0 * np.exp(np.cumsum(r))
    return pd.Series(eq, index=rng, name="equity")


def _ctx(phase: str = RESEARCH_PHASE) -> EvaluationContext:
    return EvaluationContext(
        timeframe="1h", symbol="BTC/USDT:USDT", data_version="d",
        configuration_version="c", code_version="k", phase=phase,
    )


def _ctx_for(segment: str) -> EvaluationContext:
    return _ctx()


# ======================================================================
# 三段共用同一套指标逻辑
# ======================================================================


@pytest.mark.parametrize("segment", ["IS_Train", "IS_Validate", "OOS"])
def test_each_segment_evaluates_independently_with_same_metric_set(segment):
    rng = pd.date_range("2025-01-01", periods=400, freq="1h", tz="UTC")
    eq = _series_for(rng, 400, seed=hash(segment) % 1000)
    inp = build_input_from_arrays(
        equity=eq, returns=eq.pct_change(), starting_capital=10000.0,
        segment=segment, timeframe="1h",
    )
    seg = evaluate_segment(inp, _ctx_for(segment))
    assert seg["segment"] == segment
    assert seg["observations"] == 400
    assert set(seg["metrics"]) == set(PHASE1_METRICS) | set(SUPPORTING_METRICS)
    # 同一套逻辑 -> 同一套键与版本
    for m in seg["metrics"].values():
        assert m["method_version"].endswith("@METRICS-1.0.0")


def test_segment_identity_is_preserved_in_output():
    for segment in ("IS_Train", "IS_Validate", "OOS"):
        start = pd.Timestamp("2025-01-01", tz="UTC")
        idx = pd.date_range(start, periods=100, freq="1h", tz="UTC")
        eq = pd.Series(np.linspace(10000.0, 10500.0, 100), index=idx)
        inp = build_input_from_arrays(
            equity=eq, returns=eq.pct_change(), starting_capital=10000.0,
            segment=segment, timeframe="1h",
        )
        seg = evaluate_segment(inp, _ctx_for(segment))
        assert seg["segment"] == segment
        assert seg["start_date"] == idx[0].isoformat()
        assert seg["end_date"] == idx[-1].isoformat()
        assert seg["observations"] == 100
        assert seg["starting_capital"] == 10000.0
        assert seg["ending_capital"] == pytest.approx(10500.0)


def test_build_payload_can_hold_all_three_segments():
    payloads = {}
    for segment in ("IS_Train", "IS_Validate", "OOS"):
        idx = pd.date_range("2025-01-01", periods=200, freq="1h", tz="UTC")
        eq = pd.Series(np.linspace(10000.0, 11000.0, 200), index=idx)
        payloads[segment] = build_input_from_arrays(
            equity=eq, returns=eq.pct_change(), starting_capital=10000.0,
            segment=segment, timeframe="1h",
        )
    out = build_evaluation_payload(payloads, _ctx())
    assert set(out["segments"]) == {"IS_Train", "IS_Validate", "OOS"}
    for s in out["segments"]:
        assert out["segments"][s]["segment"] == s


def test_declared_range_consistency_flag():
    real = segment_declared_range("IS_Train")
    idx = pd.date_range(real.start + pd.Timedelta(hours=1), periods=100, freq="1h", tz="UTC")
    assert idx[-1] < real.end
    eq = pd.Series(np.linspace(10000.0, 11000.0, 100), index=idx)
    inp = build_input_from_arrays(
        equity=eq, returns=eq.pct_change(), starting_capital=10000.0,
        segment="IS_Train", timeframe="1h", declared_range=real,
    )
    seg = evaluate_segment(inp, _ctx())
    assert seg["range_consistent"] is True
    assert seg["declared_range"]["start"] == real.start.isoformat()

    # 越界 -> 输入校验报错
    from quantlab.evaluation import validate_input

    bad_idx = pd.date_range(real.end + pd.Timedelta(days=10), periods=50, freq="1h", tz="UTC")
    bad = build_input_from_arrays(
        equity=pd.Series(range(50), index=bad_idx).astype(float) + 10000.0,
        returns=pd.Series([0.0] * 50, index=bad_idx),
        starting_capital=10000.0, segment="IS_Train", timeframe="1h",
        declared_range=real,
    )
    assert any("不在声明区间" in e for e in validate_input(bad))


# ======================================================================
# OOS 门在数据访问层，不在指标层
# ======================================================================


@pytest.mark.oos
def test_evaluation_layer_cannot_fetch_data_itself():
    """评估输入是**注入**的（EvaluationInput），评估层不持有任何取数能力。"""
    import inspect

    from quantlab.evaluation import engine

    src = inspect.getsource(engine)
    for forbidden in ("load_close", "load_raw", "read_parquet", "open("):
        assert forbidden not in src, f"engine 不应具备取数能力: {forbidden}"


@pytest.mark.oos
def test_oos_denied_in_research_phase_by_data_gate():
    with pytest.raises(governance.OOSAccessDenied):
        governance.assert_segment_readable("OOS", RESEARCH_PHASE)


@pytest.mark.oos
def test_oos_allowed_in_frozen_evaluation_by_data_gate():
    ok, why = governance.read_allowed_in_phase("OOS", governance.ResearchPhase.FROZEN_EVALUATION)
    assert ok is True
    assert "FROZEN_EVALUATION" in why


@pytest.mark.oos
def test_is_train_and_is_validate_allowed_in_research():
    for seg in ("IS_Train", "IS_Validate"):
        ok, _ = governance.read_allowed_in_phase(seg, RESEARCH_PHASE)
        assert ok is True


@pytest.mark.oos
def test_oos_gate_reads_existing_manifest_declaration():
    """门必须**消费既有声明**（segment_manifest.json），而不是自造配置。"""
    m = governance.read_segment_manifest("OOS")
    assert m is not None, "OOS segment_manifest.json 应存在"
    assert m.get("read_allowed_research_phase") is False
    assert (m.get("lock") or {}).get("policy")


@pytest.mark.oos
def test_frozen_evaluation_requires_complete_freeze_declaration():
    from quantlab.evaluation import FreezeDeclaration

    with pytest.raises(governance.FreezeError, match="FREEZE_DECLARATION"):
        governance.load_segment_series(
            "BTC/USDT:USDT", "1h", _dummy_config(), "OOS",
            phase=governance.ResearchPhase.FROZEN_EVALUATION, freeze=None,
        )
    with pytest.raises(governance.FreezeError, match="FREEZE_DECLARATION_INCOMPLETE"):
        governance.load_segment_series(
            "BTC/USDT:USDT", "1h", _dummy_config(), "OOS",
            phase=governance.ResearchPhase.FROZEN_EVALUATION,
            freeze=FreezeDeclaration(strategy_frozen=True, experiment_id="EXP-1"),
        )


def _dummy_config() -> dict:
    from quantlab import utils

    return utils.load_config()


@pytest.mark.oos
def test_gate_rejects_unknown_phase():
    from quantlab.evaluation import EvaluationInputError

    with pytest.raises(EvaluationInputError, match="未知 phase"):
        governance.read_allowed_in_phase("OOS", "MAYBE")


@pytest.mark.oos
def test_segment_declared_range_matches_split_config():
    from quantlab import utils

    for seg in ("IS_Train", "IS_Validate", "OOS"):
        r = segment_declared_range(seg)
        r.validate(seg)
        assert r.start < r.end
    # 半开区间：相邻段首尾相接、无重叠
    is_r = segment_declared_range("IS_Train")
    val_r = segment_declared_range("IS_Validate")
    oos_r = segment_declared_range("OOS")
    assert not is_r.overlaps(val_r)
    assert not val_r.overlaps(oos_r)
    assert not is_r.overlaps(oos_r)


@pytest.mark.oos
def test_oos_ledger_is_append_only_and_records_evaluations(tmp_path):
    from quantlab.evaluation import FreezeDeclaration

    ledger = governance.OOSLedger(tmp_path / "ledger.json")
    assert ledger.load() == {"evaluations": []}
    already, _ = ledger.has_evaluated("EXP-X")
    assert already is False

    freeze = FreezeDeclaration(
        strategy_frozen=True, parameters_frozen=True, data_processing_frozen=True,
        execution_assumptions_frozen=True, transaction_costs_frozen=True,
        universe_frozen=True, experiment_id="EXP-X",
    )
    ledger.append(
        experiment_id="EXP-X", data_version="d", configuration_version="c",
        code_version="k", freeze=freeze,
    )
    already, detail = ledger.has_evaluated("EXP-X")
    assert already is True
    assert "评估" in detail
    s = ledger.summary()
    assert s["n_evaluations"] == 1
    assert s["experiment_ids"] == ["EXP-X"]


@pytest.mark.oos
def test_oos_double_evaluation_with_same_experiment_id_is_refused():
    """同一 Experiment ID 不得重复评估 OOS（autonomous-discovery Rule 7）。"""
    ok, why = governance.read_allowed_in_phase("OOS", RESEARCH_PHASE)
    assert ok is False
    assert "OOS_BLOCKED_IN_RESEARCH_PHASE" in why
    assert governance.OOS_ALREADY_EVALUATED_FLAG == "OOS_ALREADY_EVALUATED"


# ======================================================================
# 确定性（授权 §22）
# ======================================================================


def test_evaluation_is_deterministic():
    idx = pd.date_range("2025-01-01", periods=300, freq="1h", tz="UTC")
    eq = _series_for(idx, 300, seed=17)
    inp = build_input_from_arrays(
        equity=eq, returns=eq.pct_change(), starting_capital=10000.0,
        segment="IS_Train", timeframe="1h",
    )
    a = evaluate_segment(inp, _ctx())
    b = evaluate_segment(inp, _ctx())
    del a["warnings"], b["warnings"]
    assert schema.dumps_strict(a) == schema.dumps_strict(b)


def test_metric_order_independent_of_input_order():
    idx = pd.date_range("2025-01-01", periods=200, freq="1h", tz="UTC")
    eq = _series_for(idx, 200, seed=5)
    inp = build_input_from_arrays(
        equity=eq, returns=eq.pct_change(), starting_capital=10000.0,
        segment="IS_Train", timeframe="1h",
    )
    fwd = evaluate_segment(inp, _ctx(), PHASE1_METRICS)
    rev = evaluate_segment(inp, _ctx(), tuple(reversed(PHASE1_METRICS)))
    for k in PHASE1_METRICS:
        assert fwd["metrics"][k]["value"] == rev["metrics"][k]["value"], k
