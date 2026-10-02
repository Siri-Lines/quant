"""Phase 2 P4 —— WFA 契约层单元测试（授权 C1 / C3 / C5 / §五 / §九 / §十五 / §42.5）。

本文件只测**契约与聚合**（纯函数，无 IO、无 RAW、无 VBT）。
真实数据端到端在 ``tests/integration/test_p4_real_parquet_wfa.py``，
历史资格与门禁在 ``tests/integration/test_p4_wfa_oos_boundary.py``。

每条断言都对应授权里的**明文要求**，不是「顺手加的」：
  * C1  内部层级名不得冒充协议 §4 的 ``evaluation_tier``；
  * C3  两个维度必须**独立**，四种组合都必须可表达；
  * C5  §42.5 的 ``wfe_status_counts`` / ``wfe_distribution`` / ``WFE Method`` 必须存在；
  * §五 Window 模型字段齐备且 **additive**；
  * §十五 聚合不得把失败窗口漂白成漂亮的均值。
"""

from __future__ import annotations

import datetime as dt
import json
import math
from pathlib import Path

import pytest

#: 仓库根（用于校验协议文档与生产源码的静态事实）
ROOT = Path(__file__).resolve().parents[2]

from quantlab.evaluation import (
    INTERNAL_METRIC_TIER,
    PROTOCOL_EVALUATION_TIERS,
    PROTOCOL_EVALUATION_TIER,
    PROTOCOL_EVALUATION_TIER_STATUS,
    MetricStatus,
    ProtocolTierError,
    ReasonCode,
    build_evaluation_payload,
    build_input_from_arrays,
    evaluation_tier_block,
    wfa,
)
from quantlab.evaluation.contracts import EvaluationContext, validate_protocol_evaluation_tier

pytestmark = pytest.mark.unit


def _t(s: str) -> dt.datetime:
    return dt.datetime.fromisoformat(s)


def _rng(a: str, b: str) -> tuple[dt.datetime, dt.datetime]:
    return _t(a), _t(b)


#: 项目实际切分（只读常量：来自 configs/split_config.yaml 的声明值）
IS_TRAIN = _rng("2024-01-01", "2025-03-31")
IS_VALIDATE = _rng("2025-04-01", "2025-06-30")
OOS_LOCKED = _rng("2025-07-01", "2026-09-01")


# ======================================================================
# C1 —— evaluation_tier 必须使用协议 §4 的受控词汇
# ======================================================================


def test_c1_internal_tier_is_not_a_protocol_tier():
    """内部层级名属于**另一套**概念，绝不在协议取值集中。"""
    assert INTERNAL_METRIC_TIER == "CORE"
    assert INTERNAL_METRIC_TIER not in PROTOCOL_EVALUATION_TIERS
    assert PROTOCOL_EVALUATION_TIERS == ("EXPLORATORY", "MAJOR_CANDIDATE", "FINAL_CANDIDATE")
    for name in ("ROBUSTNESS", "STATISTICAL", "FULL"):
        assert name not in PROTOCOL_EVALUATION_TIERS


def test_c1_tier_block_is_null_and_not_performed():
    """P4 的正式语义：未声明 = ``null`` + ``NOT_PERFORMED``（不代填）。"""
    b = evaluation_tier_block()
    assert b["evaluation_tier"] is None
    assert b["evaluation_tier_status"] == PROTOCOL_EVALUATION_TIER_STATUS == "NOT_PERFORMED"
    assert b["evaluation_tier_vocabulary"] == list(PROTOCOL_EVALUATION_TIERS)
    assert PROTOCOL_EVALUATION_TIER is None


def test_c1_tier_validator_rejects_internal_names_and_free_text():
    """非协议枚举进入正式 ``evaluation_tier`` 必须**硬失败**。"""
    for bad in ("CORE", "ROBUSTNESS", "STATISTICAL", "FULL", "core", "exploratory", ""):
        with pytest.raises(ProtocolTierError):
            validate_protocol_evaluation_tier(bad)
    # None（未声明）与三个协议取值合法
    validate_protocol_evaluation_tier(None)
    for good in PROTOCOL_EVALUATION_TIERS:
        validate_protocol_evaluation_tier(good)


def test_c1_evaluation_tier_block_rejects_internal_name():
    with pytest.raises(ProtocolTierError):
        evaluation_tier_block("CORE")


def test_c1_declared_protocol_tier_is_completed():
    """人工声明合法 tier 时必须显示 COMPLETED（不是伪完成：值确实存在）。"""
    b = evaluation_tier_block("MAJOR_CANDIDATE")
    assert b["evaluation_tier"] == "MAJOR_CANDIDATE"
    assert b["evaluation_tier_status"] == MetricStatus.COMPLETED.value


def test_c1_context_does_not_default_fill_internal_tier():
    """防「默认自动填充 CORE」：``EvaluationContext`` 默认必须是**未声明**。"""
    ctx = EvaluationContext(
        timeframe="1h", symbol="S", data_version="d", configuration_version="c",
        code_version="k", phase="RESEARCH",
    )
    assert ctx.evaluation_tier is None
    assert ctx.internal_metric_tier == INTERNAL_METRIC_TIER
    with pytest.raises(ProtocolTierError):
        EvaluationContext(
            timeframe="1h", symbol="S", data_version="d", configuration_version="c",
            code_version="k", phase="RESEARCH", evaluation_tier="CORE",
        )


def test_c1_engine_payload_never_emits_internal_tier_as_evaluation_tier():
    """防「``evaluation_tier_status=COMPLETED`` 的伪完成状态」。"""
    import pandas as pd

    idx = pd.date_range("2024-01-01", periods=50, freq="1h", tz="UTC")
    r = pd.Series([0.001] * 50, index=idx)
    inp = build_input_from_arrays(
        equity=(1.0 + r).cumprod() * 10000.0, returns=r,
        starting_capital=10000.0, segment="IS_Train", timeframe="1h",
    )
    ctx = EvaluationContext(
        timeframe="1h", symbol="S", data_version="d", configuration_version="c",
        code_version="k", phase="RESEARCH",
    )
    payload = build_evaluation_payload({"IS_Train": inp}, ctx)
    assert payload["evaluation_tier"] is None
    assert payload["evaluation_tier_status"] == "NOT_PERFORMED"
    assert payload["evaluation_tier"] != INTERNAL_METRIC_TIER
    assert payload["evaluation_tier_vocabulary"] == list(PROTOCOL_EVALUATION_TIERS)
    # 内部层级作为**独立字段**暴露（可审计，但不冒充）
    assert payload["internal_metric_tier"] == INTERNAL_METRIC_TIER
    note = payload["internal_metric_tier_note"]
    assert "§4" in note or "协议" in note, "内部层级说明必须指向协议 §4 的区别"
    assert payload["evaluation_tier_note"]


# ======================================================================
# C3 —— 两个独立维度（四种组合必须可表达，且互不覆盖）
# ======================================================================


def test_c3_case1_legal_window_is_eligible():
    out = wfa.classify_window(
        train_range=_rng("2024-01-01", "2024-05-30"),
        test_range=_rng("2024-05-30", "2024-06-29"),
        research_boundary=IS_TRAIN,
        locked_oos_ranges=[OOS_LOCKED],
    )
    assert out["window_boundary_valid"] is True
    assert out["locked_oos_intersection"] is False
    assert out["oos_integrity_status"] == wfa.OOS_INTEGRITY_OK
    assert out["oos_evidence_eligible"] is True
    assert out["oos_integrity_reason"] is None


def test_c3_case2_boundary_invalid_without_oos_contamination():
    """越界但**未**触碰 locked OOS：不得被伪装成 OOS 污染。

    这是 C3 明文禁止的两种写法之一（``if not in_is_train: eligible=False``）。
    """
    out = wfa.classify_window(
        train_range=_rng("2024-10-29", "2025-04-27"),   # 越出 IS_Train
        test_range=_rng("2025-04-27", "2025-06-26"),    # 落在 IS_Validate
        research_boundary=IS_TRAIN,
        locked_oos_ranges=[OOS_LOCKED],
    )
    assert out["window_boundary_valid"] is False
    assert out["locked_oos_intersection"] is False
    assert out["oos_integrity_status"] == wfa.OOS_INTEGRITY_OK
    assert out["oos_evidence_eligible"] is True, "无 OOS 污染不得被标成不合格证据"
    assert out["oos_integrity_reason"] is None
    assert out["window_boundary_status"] == MetricStatus.INVALIDATED.value
    assert out["window_boundary_detail"]


def test_c3_case3_boundary_valid_but_touches_locked_oos():
    """合规窗口触碰 locked OOS：证据资格必须为 False。

    注意：在当前项目的切分下（locked OOS ⊄ IS_Train）此组合**不可能发生**，
    故此处用「locked 段位于研究边界之内」的构造证明该组合**可被表达**。
    """
    boundary = _rng("2024-01-01", "2025-01-01")
    locked_inside = _rng("2024-06-01", "2024-07-01")
    out = wfa.classify_window(
        train_range=_rng("2024-01-01", "2024-06-01"),
        test_range=_rng("2024-06-15", "2024-07-15"),
        research_boundary=boundary,
        locked_oos_ranges=[locked_inside],
    )
    assert out["window_boundary_valid"] is True
    assert out["locked_oos_intersection"] is True
    assert out["oos_integrity_status"] == wfa.OOS_INTEGRITY_VIOLATION
    assert out["oos_evidence_eligible"] is False
    assert out["oos_integrity_reason"] == ReasonCode.OOS_BOUNDARY_VIOLATION.value


def test_c3_case4_both_dimensions_fail():
    out = wfa.classify_window(
        train_range=_rng("2024-12-28", "2025-06-26"),   # 越界
        test_range=_rng("2025-06-26", "2025-08-25"),    # 越界且触锁
        research_boundary=IS_TRAIN,
        locked_oos_ranges=[OOS_LOCKED],
    )
    assert out["window_boundary_valid"] is False
    assert out["locked_oos_intersection"] is True
    assert out["oos_integrity_status"] == wfa.OOS_INTEGRITY_VIOLATION
    assert out["oos_evidence_eligible"] is False
    assert out["oos_integrity_reason"] == ReasonCode.OOS_BOUNDARY_VIOLATION.value
    # 维度 A 的 reason **不得**借用 B 的码（否则两维度互相覆盖，C3 明文禁止）
    assert out["window_boundary_reason"] is None
    assert out["window_boundary_reason"] != out["oos_integrity_reason"]
    assert out["window_boundary_detail"]


def test_c3_dimensions_do_not_override_each_other():
    """A 与 B 必须由**独立**计算得出，不得互相赋值（C3 明文禁止的两种写法）。"""
    # 只改 B（locked 范围），A 的成分完全不变 -> A 的结论必须不变
    base = dict(
        train_range=_rng("2024-01-01", "2024-05-30"),
        test_range=_rng("2025-04-27", "2025-06-26"),  # 越界（IS_Validate）
        research_boundary=IS_TRAIN,
    )
    no_lock = wfa.classify_window(**base, locked_oos_ranges=[OOS_LOCKED])
    with_lock = wfa.classify_window(
        **base, locked_oos_ranges=[_rng("2025-05-01", "2025-06-01")]
    )
    assert no_lock["window_boundary_valid"] is with_lock["window_boundary_valid"] is False
    assert no_lock["locked_oos_intersection"] is False
    assert with_lock["locked_oos_intersection"] is True
    assert no_lock["oos_evidence_eligible"] is True
    assert with_lock["oos_evidence_eligible"] is False


def test_c3_unknown_inputs_are_not_assessed_not_silently_ok():
    """无法判定时必须 ``NOT_ASSESSED`` / ``None``，**不得**静默当作 OK。"""
    out = wfa.classify_window(train_range=None, test_range=None,
                              research_boundary=None, locked_oos_ranges=None)
    assert out["window_boundary_valid"] is None
    assert out["window_boundary_status"] == MetricStatus.NOT_PERFORMED.value
    assert out["window_boundary_reason"] == ReasonCode.SEGMENT_NOT_IN_SPLIT_CONFIG.value
    assert out["locked_oos_intersection"] is None
    assert out["oos_integrity_status"] == wfa.OOS_INTEGRITY_NOT_ASSESSED
    assert out["oos_evidence_eligible"] is None


def test_c3_integrity_vocabulary_and_ratification_are_declared():
    c = wfa.classification_contract()
    assert c["dimensions_are_independent"] is True
    assert len(c["combination_table"]) == 4
    assert set(c["oos_integrity_statuses"]) == set(wfa.OOS_INTEGRITY_STATUSES)
    # 用户正式批准该三值枚举（C2 裁定），且必须指向协议里的唯一定义处
    assert c["oos_integrity_vocabulary_ratification"] == "RATIFIED"
    assert c["oos_integrity_vocabulary_ratification"] == wfa.OOS_INTEGRITY_VOCABULARY_RATIFICATION
    assert c["oos_integrity_protocol_ref"] == "knowledge/strategy-evaluation.md#42.3.1"
    assert c["oos_integrity_statuses"] == ["OK", "VIOLATION", "NOT_ASSESSED"]


def test_c2_ratified_enum_has_no_unratified_marker_left_anywhere():
    """C2 裁定要求**移除** ``UNRATIFIED_PROTOCOL_LACKS_ENUM`` 标记。

    静态检查：生产代码与契约层不得再出现该旧标记（历史报告/回归产物除外，
    它们是被冻结的证据，不属于本轮可改写对象）。
    """
    src = (ROOT / "scripts" / "quantlab" / "evaluation" / "wfa.py").read_text(encoding="utf-8")
    assert "UNRATIFIED_PROTOCOL_LACKS_ENUM" not in src
    blob = json.dumps(wfa.classification_contract(), ensure_ascii=False)
    assert "UNRATIFIED" not in blob
    # 批准状态必须与项目既有的批准轴词表一致（RATIFIED ∈ RatificationStatus）
    from quantlab.evaluation.status import RatificationStatus

    assert wfa.OOS_INTEGRITY_VOCABULARY_RATIFICATION == RatificationStatus.RATIFIED.value


def test_c2_protocol_document_declares_the_enum():
    """C2 裁定要求把枚举写入**正式协议文档**（唯一定义处）。"""
    doc = (ROOT / "knowledge" / "strategy-evaluation.md").read_text(encoding="utf-8")
    assert "#### 42.3.1 `oos_integrity_status` — controlled enumeration" in doc
    section = doc.split("#### 42.3.1")[1].split("\n---")[0]
    for token in ("OK", "VIOLATION", "NOT_ASSESSED"):
        assert token in section, f"协议 §42.3.1 缺少受控取值 {token}"
    assert "OOS_BOUNDARY_VIOLATION" in section
    assert "quantlab.evaluation.wfa" in section
    # §42.3 的字段清单本身不得被改写（只在其后追加子节）
    assert "oos_integrity_status\n```" in doc


def test_c1_window_boundary_reason_policy_is_the_ruling_not_a_gap():
    """C1 裁定：**暂不**新增 ReasonCode；这不是缺口，而是有意的最小协议面。"""
    c = wfa.classification_contract()
    assert c["window_boundary_reason_policy"] == "NOT_REGISTERED_BY_RULING"
    assert "暂不新增" in c["window_boundary_reason_ruling"]
    assert "known_gap" not in c, "C1 已裁定不是缺口，不得再以缺口形式登记"
    # 布尔与 status 仍在，reason 允许为 None
    out = wfa.classify_window(
        train_range=_rng("2024-10-29", "2025-04-27"),
        test_range=_rng("2025-04-27", "2025-06-26"),
        research_boundary=IS_TRAIN,
        locked_oos_ranges=[OOS_LOCKED],
    )
    assert out["window_boundary_valid"] is False
    assert out["window_boundary_status"] == MetricStatus.INVALIDATED.value
    assert out["window_boundary_reason"] is None
    assert out["window_boundary_detail"]


# ======================================================================
# C4 / §21 / §五 —— Window 模型
# ======================================================================


def _synthetic_window(**over) -> dict:
    w = {
        "window_id": "WF_TEST",
        "method": "rolling",
        "status": "OK",
        "is": {"start": "2024-01-01T00:00:00+00:00", "end": "2024-05-30T00:00:00+00:00"},
        "oos": {"start": "2024-05-30T00:00:00+00:00", "end": "2024-06-29T00:00:00+00:00"},
        "is_metrics": {"sharpe": 0.5, "total_return": 0.1, "max_drawdown": -0.05,
                       "trades": 30, "win_rate": 0.5, "cagr": 0.2},
        "oos_metrics": {"sharpe": 0.4, "total_return": 0.05, "max_drawdown": -0.03,
                        "trades": 12, "win_rate": 0.45, "cagr": 0.1},
        "wfe": 0.8,
        "wfe_status": "VALID",
    }
    w.update(over)
    return w


def test_window_model_exposes_all_five_section_fields():
    """§五：Window 至少应能表达 11 个字段（授权原文清单）。"""
    out = wfa.window_contract(
        _synthetic_window(), method="rolling",
        research_boundary=IS_TRAIN, locked_oos_ranges=[OOS_LOCKED],
    )
    for f in wfa.WINDOW_PROTOCOL_FIELDS:
        assert f in out, f"Window 模型缺少 §五 要求字段 {f}"
    assert set(wfa.WINDOW_PROTOCOL_FIELDS) == set(wfa.WINDOW_FIELD_MAP)


def test_window_model_keeps_existing_names_and_documents_mapping():
    """C7：沿用既有命名（``is_*``/``oos_*``），映射关系**显式登记**而非口头约定。"""
    out = wfa.window_contract(
        _synthetic_window(), method="rolling",
        research_boundary=IS_TRAIN, locked_oos_ranges=[OOS_LOCKED],
    )
    assert out["is"]["start"] == out["train_start"]
    assert out["is"]["end"] == out["train_end"]
    assert out["oos"]["start"] == out["test_start"]
    assert out["oos"]["end"] == out["test_end"]
    fmap = out["window_field_map"]
    assert fmap["train_start"]["existing"] == "is.is_start"
    assert fmap["test_end"]["existing"] == "oos.oos_end"
    assert fmap["oos_evidence_eligible"]["equivalent"] is False


def test_window_model_is_additive_and_never_overwrites_producer_values():
    src = _synthetic_window()
    before = {k: v for k, v in src.items()}
    out = wfa.window_contract(
        src, method="rolling",
        research_boundary=IS_TRAIN, locked_oos_ranges=[OOS_LOCKED],
    )
    for k, v in before.items():
        assert out[k] == v, f"契约层覆盖了生产者产出的既有键 {k}"
    assert src == before, "不得就地修改输入（历史产物只读消费）"


def test_window_model_reports_missing_metric_as_none_not_fabricated():
    """历史窗口缺 ``cagr`` 时必须如实为空，**不得**用 total_return 冒充。"""
    w = _synthetic_window()
    w["is_metrics"] = {"sharpe": 0.5, "total_return": 0.1, "max_drawdown": -0.05,
                       "trades": 30, "win_rate": 0.5}
    out = wfa.window_contract(w, method="rolling",
                              research_boundary=IS_TRAIN, locked_oos_ranges=[OOS_LOCKED])
    assert w["is_metrics"].get("cagr") is None
    assert out["is_metrics"]["cagr"] is None
    assert out["is_metrics"]["total_return"] == 0.1


def test_c4_cagr_is_in_the_projection_field_map():
    """C4：canonical 引擎的 ``cagr`` 必须在 WFO 产物字段映射中。"""
    from quantlab.evaluation import WFO_FIELD_MAP, WFO_METRIC_SET

    fields = {fp.field for fp in WFO_FIELD_MAP}
    assert "cagr" in fields
    assert "cagr" in WFO_METRIC_SET
    assert {fp.field for fp in WFO_FIELD_MAP if fp.field == "cagr"} == {"cagr"}


# ======================================================================
# §六 / §22 —— 单窗 WFE
# ======================================================================


def test_wfe_definition_is_explicitly_documented():
    """协议 §22：WFE 公式必须由实现显式文档化。"""
    assert wfa.WFE_DEFINITION == "oos_sharpe / is_sharpe"
    assert wfa.wfa_contract_documentation()["wfe_definition"] == wfa.WFE_DEFINITION


@pytest.mark.parametrize(
    "is_s,oos_s,expect_status,expect_reason,expect_wfe",
    [
        (0.5, 0.35, "VALID", None, 0.7),
        (0.5, -0.25, "VALID", None, -0.5),
        (0.01, 0.4, "UNSTABLE_DENOMINATOR", "ZERO_DENOMINATOR", None),
        (-0.05, 0.4, "UNSTABLE_DENOMINATOR", "ZERO_DENOMINATOR", None),
        (0.5, None, "UNSTABLE_DENOMINATOR", "INSUFFICIENT_OBSERVATIONS", None),
        (None, 0.4, "UNSTABLE_DENOMINATOR", "INSUFFICIENT_OBSERVATIONS", None),
        (float("nan"), 0.4, "UNSTABLE_DENOMINATOR", "INSUFFICIENT_OBSERVATIONS", None),
    ],
)
def test_window_wfe_matrix(is_s, oos_s, expect_status, expect_reason, expect_wfe):
    out = wfa.window_wfe(is_s, oos_s)
    assert out["wfe_status"] == expect_status
    assert out["reason"] == expect_reason
    if expect_wfe is None:
        assert out["wfe"] is None
    else:
        assert out["wfe"] == pytest.approx(expect_wfe)
    assert out["wfe_definition"] == wfa.WFE_DEFINITION


def test_window_wfe_never_returns_nan():
    for a, b in [(0.5, 0.5), (0.0, 1.0), (1.0, 0.0), (float("inf"), 1.0), (1.0, float("-inf"))]:
        out = wfa.window_wfe(a, b)
        v = out["wfe"]
        assert v is None or math.isfinite(v)


def test_unstable_denominator_is_never_treated_as_valid_observation():
    """协议 §22：``UNSTABLE_DENOMINATOR`` 不得被当作普通有效观测。"""
    r = wfa.window_wfe(0.001, 5.0)
    assert r["wfe_status"] == "UNSTABLE_DENOMINATOR"
    assert r["wfe"] is None


# ======================================================================
# §十五 / §42.5 —— 聚合
# ======================================================================


def _agg_windows() -> list[dict]:
    return [
        wfa.window_contract(_synthetic_window(window_id="WF_01"), method="rolling",
                            research_boundary=IS_TRAIN, locked_oos_ranges=[OOS_LOCKED]),
        wfa.window_contract(
            _synthetic_window(
                window_id="WF_02",
                oos={"start": "2025-06-26T00:00:00+00:00", "end": "2025-08-25T00:00:00+00:00"},
            ),
            method="rolling", research_boundary=IS_TRAIN, locked_oos_ranges=[OOS_LOCKED],
        ),
        wfa.window_contract(
            _synthetic_window(
                window_id="WF_03", wfe=None, wfe_status="UNSTABLE_DENOMINATOR",
                is_metrics={"sharpe": 0.01, "total_return": 0.0, "max_drawdown": -0.01,
                            "trades": 5, "win_rate": None, "cagr": None},
            ),
            method="rolling", research_boundary=IS_TRAIN, locked_oos_ranges=[OOS_LOCKED],
        ),
    ]


def test_aggregate_wfa_exposes_counts_not_just_a_mean():
    """§十五：不得 ``np.nanmean(wfe_values)`` 后只给一个漂亮均值。"""
    agg = wfa.aggregate_wfa(_agg_windows(), method="rolling")
    for k in ("total_windows", "valid_windows", "invalid_windows", "excluded_windows",
              "excluded_window_ids", "invalid_window_ids", "exclusion_reasons",
              "window_status_counts", "oos_integrity_status_counts", "window_boundary_counts"):
        assert k in agg, f"聚合缺少 §十五 要求字段 {k}"
    assert agg["total_windows"] == 3
    assert agg["excluded_windows"] == 1
    assert agg["excluded_window_ids"] == ["WF_02"]
    assert agg["exclusion_reasons"][0]["reason"] == ReasonCode.OOS_BOUNDARY_VIOLATION.value
    assert agg["oos_integrity_status_counts"] == {"OK": 2, "VIOLATION": 1}
    assert agg["status"] == MetricStatus.COMPLETED.value


def test_aggregate_wfa_wfe_block_has_section_42_5_fields():
    agg = wfa.aggregate_wfa(_agg_windows(), method="rolling")
    w = agg["wfe"]
    for k in ("wfe_definition", "wfe_status", "wfe_mean", "wfe_median", "wfe_min",
              "wfe_max", "wfe_distribution", "wfe_status_counts", "wfe_valid_count",
              "wfe_unstable_count"):
        assert k in w, f"WFE 聚合缺少 §42.5 字段 {k}"
    # 只有 VALID 进分布
    assert w["wfe_status_counts"] == {"VALID": 2, "UNSTABLE_DENOMINATOR": 1}
    assert len(w["wfe_distribution"]) == 2
    assert w["wfe_valid_count"] == 2
    # §42.5 的 wfe_status 是**聚合级**状态，且必须声明其作用域（不得冒充单窗结论）
    assert w["wfe_status"] == wfa.WFE_STATUS_VALID
    assert w["wfe_status_scope"] == "aggregate_observation_availability"
    assert w["wfe_status_vocabulary"] == [wfa.WFE_STATUS_VALID, wfa.WFE_STATUS_UNSTABLE]


def test_aggregate_wfa_wfe_status_is_unstable_when_no_valid_observation():
    """没有任何 VALID 观测时不得显示 VALID，且原因由 status/reason 承载。"""
    ws = [
        wfa.window_contract(
            _synthetic_window(window_id="WF_U", wfe=None, wfe_status="UNSTABLE_DENOMINATOR"),
            method="rolling", research_boundary=IS_TRAIN, locked_oos_ranges=[OOS_LOCKED],
        )
    ]
    agg = wfa.aggregate_wfa(ws, method="rolling")
    assert agg["wfe"]["wfe_status"] == wfa.WFE_STATUS_UNSTABLE
    assert agg["wfe"]["wfe_valid_count"] == 0
    assert agg["wfe"]["status"] == MetricStatus.INSUFFICIENT_DATA.value
    assert agg["wfe"]["reason"] == ReasonCode.INSUFFICIENT_OBSERVATIONS.value


def test_window_contract_backfills_missing_metric_fields_as_none():
    """§21 / C4：投影字段必须**存在**（键在），缺失时值为 ``None``。

    「键不存在」与「值为 None」在消费侧含义不同：前者无法区分
    「本契约不含该字段」与「该窗口没提供」，故契约层必须补齐键。
    """
    src = _synthetic_window()
    src["oos_metrics"] = {"sharpe": 0.4}          # 只有一项
    out = wfa.window_contract(src, method="rolling",
                              research_boundary=IS_TRAIN, locked_oos_ranges=[OOS_LOCKED])
    for f in wfa.WINDOW_METRIC_FIELDS:
        assert f in out["is_metrics"], f"is_metrics 缺少投影字段 {f}"
        assert f in out["oos_metrics"], f"oos_metrics 缺少投影字段 {f}"
    assert out["oos_metrics"]["sharpe"] == 0.4
    assert out["oos_metrics"]["cagr"] is None
    assert out["oos_metrics"]["total_return"] is None
    # 源字典不得被就地修改
    assert src["oos_metrics"] == {"sharpe": 0.4}
    # 指标字段清单必须与 projection 同源（禁止手抄漂移）
    from quantlab.evaluation import WFO_FIELD_MAP

    assert wfa.WINDOW_METRIC_FIELDS == tuple(fp.field for fp in WFO_FIELD_MAP)


def test_window_contract_keeps_failed_side_as_none():
    """失败侧（``is_metrics=None``）保持 ``None``，不得伪造成全 None 的字典。"""
    src = _synthetic_window()
    src["is_metrics"] = None
    out = wfa.window_contract(src, method="rolling",
                              research_boundary=IS_TRAIN, locked_oos_ranges=[OOS_LOCKED])
    assert out["is_metrics"] is None
    assert out["oos_metrics"]["cagr"] == 0.1



def test_aggregate_wfa_empty_input_is_insufficient_data_not_zero():
    agg = wfa.aggregate_wfa([], method="rolling")
    assert agg["total_windows"] == 0
    assert agg["status"] == MetricStatus.INSUFFICIENT_DATA.value
    assert agg["reason"] == ReasonCode.INSUFFICIENT_OBSERVATIONS.value
    assert agg["wfe"]["wfe_mean"] is None


def test_aggregate_wfa_invalid_boundary_window_is_counted_separately():
    """维度 A 失败的窗口计入 invalid，但**不**计入 OOS 证据被排除。

    注意：``is`` 是 Python 保留字，不能作关键字实参，故此处先取默认窗口再覆写区间。
    """
    src = _synthetic_window(window_id="WF_X")
    src["is"] = {"start": "2024-10-29T00:00:00+00:00", "end": "2025-04-27T00:00:00+00:00"}
    src["oos"] = {"start": "2025-04-27T00:00:00+00:00", "end": "2025-06-26T00:00:00+00:00"}
    w = wfa.window_contract(
        src, method="rolling", research_boundary=IS_TRAIN, locked_oos_ranges=[OOS_LOCKED],
    )
    agg = wfa.aggregate_wfa([w], method="rolling")
    assert agg["invalid_windows"] == 1
    assert agg["excluded_windows"] == 0
    assert agg["invalid_window_ids"] == ["WF_X"]


# ======================================================================
# §九 —— 输出契约 15 问
# ======================================================================


def test_output_contract_answers_all_fifteen_questions():
    qs = wfa.WFA_OUTPUT_QUESTIONS
    assert len(qs) == 15
    names = [q for q, _ in qs]
    for need in ("experiment_id", "windows", "train_ranges", "validation_ranges",
                 "oos_ranges", "evaluation_tier", "oos_governance_pass",
                 "oos_evidence_eligibility", "metrics_used", "per_metric_status",
                 "wfe_computation", "wfe_aggregate", "excluded_windows",
                 "exclusion_reasons", "oos_boundary_violation"):
        assert need in names, f"§九 第 N 问缺失：{need}"
    doc = wfa.wfa_contract_documentation()
    assert len(doc["output_questions"]) == 15
    for item in doc["output_questions"]:
        assert item["answered_by"], f"问题 {item['question']} 未声明由哪个字段回答"


def test_summary_block_carries_oos_boundary_violations():
    s = wfa.wfa_summary(_agg_windows(), experiment_id="EXP-X", method="rolling")
    assert s["experiment_id"] == "EXP-X"
    assert s["window_wfe_definition"] == wfa.WFE_DEFINITION
    assert [v["window_id"] for v in s["oos_boundary_violations"]] == ["WF_02"]
    assert s["oos_boundary_violations"][0]["reason"] == ReasonCode.OOS_BOUNDARY_VIOLATION.value


def test_classification_contract_lists_no_free_text_reasons():
    """§七：reason 必须来自受控码（此处检查契约自描述里没有编造新词表）。"""
    c = wfa.classification_contract()
    assert c["reasons"]["oos_integrity_violation"] in {rc.value for rc in ReasonCode}
    assert c["reasons"]["boundary_not_assessable"] in {rc.value for rc in ReasonCode}
    # 维度 A 单独为假时**没有**受控码（已知缺口，已上报）——必须显式为 None 而非编造
    assert c["reasons"]["research_boundary_exit_without_oos"] is None
