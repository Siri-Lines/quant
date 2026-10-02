"""集成测试：历史兼容 + WFO 只读桥接（授权 §7 / §10 / §19）。

核心主张：**历史值不得被捏造**；无法重建的一律 ``NOT_RECONSTRUCTABLE``。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from quantlab import utils
from quantlab.evaluation import (
    LEGACY_SCHEMA_VERSION,
    SchemaValidationError,
    assert_version_readable,
    legacy,
    wfe,
    wfo_adapter,
)

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[2]
WFO_JSON = ROOT / "experiments" / "walk_forward_rolling.json"


# ======================================================================
# 静态事实：WFO 产物只含 5 个标量
# ======================================================================


def test_wfo_artifact_has_no_equity_returns_or_trades():
    """用事实钉死：既有 WFO 产物**不含**重建规范指标所需的输入。"""
    if not WFO_JSON.is_file():
        pytest.skip("缺少 WFO 产物")
    payload = json.loads(WFO_JSON.read_text(encoding="utf-8"))
    assert payload["windows"], "应有窗口记录"
    for w in payload["windows"]:
        for f in ("equity", "returns", "trades"):
            assert f not in w, f"窗口意外含有 {f}"
        assert set(w["is_metrics"]) == {
            "sharpe", "total_return", "max_drawdown", "trades", "win_rate"
        }


def test_wfo_reevaluation_capability_reports_blocked():
    if not WFO_JSON.is_file():
        pytest.skip("缺少 WFO 产物")
    payload = json.loads(WFO_JSON.read_text(encoding="utf-8"))
    cap = wfo_adapter.wfo_reevaluation_capability(payload)
    assert cap["can_reevaluate"] is False
    assert cap["reason"] == "WFO_REEVALUATION_REQUIRES_WINDOW_INPUT_EXPORT"
    assert cap["status"] == "NOT_PERFORMED"
    assert all(v is False for v in cap["present_inputs"].values())


def test_window_export_contract_is_documented_but_not_implemented():
    spec = wfo_adapter.wfo_window_export_spec()
    assert spec["implemented"] is False
    assert "starting_capital" in spec["schema"]
    assert "equity" in spec["schema"]
    assert "trades" in spec["schema"]


# ======================================================================
# 历史兼容视图：只导入可证明等价的指标
# ======================================================================


def _window_views():
    payload = json.loads(WFO_JSON.read_text(encoding="utf-8"))
    view = legacy.legacy_view_from_wfo_payload(
        payload, source_path="experiments/walk_forward_rolling.json"
    )
    return payload, view


def test_legacy_view_uses_legacy_schema_and_is_rejected_by_consumer():
    _, view = _window_views()
    assert view["evaluation_schema_version"] == LEGACY_SCHEMA_VERSION
    assert view["view_type"] == "HISTORICAL_COMPATIBILITY_VIEW"
    assert view["recomputed"] is False
    with pytest.raises(SchemaValidationError):
        assert_version_readable(view)


def test_legacy_view_imports_exactly_the_five_proven_metrics():
    _, view = _window_views()
    assert set(view["imported_window_metrics"] if "imported_window_metrics" in view else []) == set()
    for wid, w in view["windows"].items():
        for seg_label, sv in w["segment_views"].items():
            assert set(sv["imported_metrics"]) == {
                "sharpe", "total_return", "max_drawdown", "trade_count", "win_rate"
            }
            assert sv["reconstruction_status"] == "RECONSTRUCTABLE_PARTIAL"
            for name in sv["imported_metrics"]:
                m = sv["metrics"][name]
                assert m["value"] is not None
                assert m["provenance"] == "IMPORTED_FROM_HISTORICAL_ARTIFACT"
                assert m["equivalence_proof"]
                assert m["caveat"]


def test_legacy_view_never_fabricates_missing_metrics():
    _, view = _window_views()
    for wid, w in view["windows"].items():
        for seg_label, sv in w["segment_views"].items():
            for name in sv["not_reconstructable_metrics"]:
                m = sv["metrics"][name]
                assert m["value"] is None, f"{name} 不应有值（不可重建）"
                assert m["status"] == "NOT_PERFORMED"
                assert m["reason"] == "NOT_RECONSTRUCTABLE"
                assert m["ratification"] == "NOT_APPLICABLE"
                assert m["provenance"] == "REQUIRES_INPUTS_ABSENT_FROM_ARTIFACT"


def test_legacy_cagr_and_volatility_are_not_reconstructable():
    _, view = _window_views()
    wid = sorted(view["windows"])[0]
    sv = view["windows"][wid]["segment_views"]["IS_Train"]
    for name in ("cagr", "volatility", "sortino", "calmar", "profit_factor",
                 "average_win", "average_loss", "max_drawdown_duration", "recovery_time",
                 "transaction_costs", "turnover"):
        assert name in sv["not_reconstructable_metrics"], name


def test_legacy_aggregate_layer_is_not_promoted_to_metric_values():
    _, view = _window_views()
    agg = view["aggregate_availability"]
    assert agg["aggregate_level_only"] is True
    assert agg["status"] == "NOT_PERFORMED"
    assert agg["reason"] == "NOT_RECONSTRUCTABLE"
    assert "wfe_mean" in agg["available_keys"]


def test_legacy_view_has_no_nan_and_serializes_strictly():
    _, view = _window_views()
    from quantlab.evaluation import dumps_strict

    txt = dumps_strict(view)
    assert "NaN" not in txt
    assert "Infinity" not in txt


def test_legacy_view_from_results_row_imports_nothing():
    row = {
        "timestamp_utc": "2026-09-22T12:00:00+00:00",
        "experiment_id": "EXP-20260922-06-smoke",
        "stage": "PIPELINE_SMOKE_TEST",
        "oos_sharpe_mean": None,
        "wfe_mean": None,
        "status": "PIPELINE_OK",
    }
    view = legacy.legacy_view_from_results_row(row, source_path="results.tsv")
    assert view["reconstruction_status"] == "NOT_RECONSTRUCTABLE"
    assert view["imported_metrics"] == []
    assert all(m["value"] is None for m in view["metrics"].values())
    # 台账字段原样回显，但不被赋予规范语义
    assert view["ledger_aggregate_readback"]["fields"]["experiment_id"] == "EXP-20260922-06-smoke"
    assert "非规范指标" in view["ledger_aggregate_readback"]["note"]


def test_legacy_unknown_keys_are_ignored_not_guessed():
    view = legacy.legacy_view_from_metric_dict(
        {"sharpe": 1.5, "mystery_metric": 42.0, "sharpe_ratio_v2": 9.0},
        source_path="<test>",
    )
    assert "sharpe" in view["imported_metrics"]
    assert "mystery_metric" in view["ignored_keys"]
    assert "sharpe_ratio_v2" in view["ignored_keys"]
    assert "mystery_metric" not in view["metrics"]


def test_legacy_non_finite_historical_value_is_not_imported():
    view = legacy.legacy_view_from_metric_dict(
        {"sharpe": float("nan")}, source_path="<test>"
    )
    m = view["metrics"]["sharpe"]
    assert m["value"] is None
    assert m["reason"] == "NON_FINITE_IN_ARTIFACT"
    assert view["reconstruction_status"] == "NOT_RECONSTRUCTABLE"


def test_legacy_unparseable_value_is_not_coerced():
    view = legacy.legacy_view_from_metric_dict(
        {"sharpe": "not-a-number"}, source_path="<test>"
    )
    assert view["metrics"]["sharpe"]["value"] is None
    assert view["metrics"]["sharpe"]["reason"] == "INVALID_INPUT"


def test_legacy_view_reports_code_version_manifest():
    view = legacy.legacy_view_from_metric_dict({"sharpe": 1.0}, source_path="<test>")
    assert view["code_version_manifest"]["code_version"]
    assert "历史值本身" in view["code_version_manifest"]["note"]


def test_legacy_view_text_summary():
    _, view = _window_views()
    txt = legacy.legacy_view_to_text(view)
    assert "HISTORICAL COMPATIBILITY VIEW" in txt
    assert "NOT_RECONSTRUCTABLE" in txt


# ======================================================================
# WFE 聚合消费侧（补齐 §42.5 缺失的结构字段）
# ======================================================================


def test_wfe_block_adds_distribution_and_status_counts():
    payload = json.loads(WFO_JSON.read_text(encoding="utf-8"))
    block = wfo_adapter.wfo_wfe_block(payload)
    assert "wfe_distribution" in block
    assert isinstance(block["wfe_distribution"], list)
    assert set(block["wfe_status_counts"]) == {"VALID", "UNSTABLE_DENOMINATOR"}
    assert block["wfe_distribution_note"]
    assert block["wfe_definition"] == "oos_sharpe / is_sharpe"


def test_wfe_block_is_consistent_with_existing_aggregate():
    """**不重算** WFE：必须与既有 aggregate 完全一致。"""
    payload = json.loads(WFO_JSON.read_text(encoding="utf-8"))
    block = wfo_adapter.wfo_wfe_block(payload)
    assert block["all_consistent"] is True, block["consistency_vs_existing_aggregate"]
    for k in ("wfe_mean", "wfe_median", "wfe_min", "wfe_max",
              "wfe_valid_count", "wfe_unstable_count"):
        assert block["consistency_vs_existing_aggregate"][k]["match"] is True, k


def test_wfe_distribution_excludes_unstable_denominator():
    payload = json.loads(WFO_JSON.read_text(encoding="utf-8"))
    block = wfe.aggregate_wfe(payload["windows"])
    n_valid = block["wfe_status_counts"]["VALID"]
    assert len(block["wfe_distribution"]) == n_valid
    assert all(isinstance(v, float) for v in block["wfe_distribution"])


def test_aggregate_wfe_on_empty_windows():
    block = wfe.aggregate_wfe([])
    assert block["status"] == "INSUFFICIENT_DATA"
    assert block["reason"] == "INSUFFICIENT_OBSERVATIONS"
    assert block["wfe_mean"] is None
    assert block["wfe_distribution"] == []


def test_aggregate_wfe_infers_status_when_absent():
    block = wfe.aggregate_wfe(
        [{"wfe": 2.0, "is_metrics": {"sharpe": 0.5}}, {"wfe": None, "is_metrics": {"sharpe": 0.01}}]
    )
    assert block["status_inferred"] is True
    assert block["wfe_status_counts"] == {"VALID": 1, "UNSTABLE_DENOMINATOR": 1}
    assert block["wfe_distribution"] == [2.0]


def test_wfo_summary_preserves_segment_identity_and_flags_imported_values():
    payload = json.loads(WFO_JSON.read_text(encoding="utf-8"))
    s = wfo_adapter.wfo_summary(payload)
    assert s["n_windows"] == len(payload["windows"])
    assert s["boundary_semantics"] == "UTC half-open [start, end)"
    for w in s["windows"]:
        assert w["IS_Train"]["segment"] == "IS_Train"
        assert w["OOS"]["segment"] == "OOS"
        assert w["IS_Train"]["trade_count"]["provenance"] == (
            "IMPORTED_FROM_HISTORICAL_ARTIFACT"
        )
        assert w["IS_Train"]["start_date"]
        assert w["IS_Train"]["observations"] is not None
        assert w["oos_touched_for_selection"] is False


# ======================================================================
# 可选路径：对「已导出窗口输入」执行规范评估
# ======================================================================


def test_evaluate_wfo_window_export_rejects_incomplete_export():
    from quantlab.evaluation import EvaluationContext, RESEARCH_PHASE

    ctx = EvaluationContext(
        timeframe="1h", symbol="S", data_version="d", configuration_version="c",
        code_version="k", phase=RESEARCH_PHASE,
    )
    out = wfo_adapter.evaluate_wfo_window_export({"segment": "IS_Train"}, ctx)
    assert out["evaluation_status"] == "NOT_PERFORMED"
    assert "INVALID_INPUT" in out["failure_reason"]
    assert out["metrics"] == {}


def test_evaluate_wfo_window_export_works_when_complete():
    import numpy as np
    import pandas as pd

    from quantlab.evaluation import EvaluationContext, RESEARCH_PHASE

    idx = pd.date_range("2025-01-01", periods=200, freq="1h", tz="UTC")
    eq = pd.Series(10000.0 * np.exp(np.cumsum(np.full(200, 0.0001))), index=idx)
    export = {
        "window_id": "WF_01",
        "segment": "IS_Train",
        "timeframe": "1h",
        "starting_capital": 10000.0,
        "index": [t.isoformat() for t in idx],
        "equity": [float(v) for v in eq],
        "returns": [float(v) for v in eq.pct_change().fillna(0.0)],
        "trades": None,
    }
    ctx = EvaluationContext(
        timeframe="1h", symbol="S", data_version="d", configuration_version="c",
        code_version="k", phase=RESEARCH_PHASE,
    )
    out = wfo_adapter.evaluate_wfo_window_export(export, ctx)
    assert out["segment"] == "IS_Train"
    assert out["metrics"]["sharpe"]["status"] == "COMPLETED"
    assert out["observations"] == 200
