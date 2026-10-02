"""单元测试：数据契约、输出契约、版本化、代码版本（授权 §4 / §13 / §16 / §17）。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from quantlab import utils, versioning
from quantlab.evaluation import (
    EVALUATION_SCHEMA_VERSION,
    LEGACY_SCHEMA_VERSION,
    METRIC_METHOD_VERSION,
    EvaluationContext,
    EvaluationInputError,
    FreezeDeclaration,
    SchemaValidationError,
    assert_version_readable,
    build_evaluation_payload,
    build_input_from_arrays,
    resolve_annualization,
    validate_payload,
)
from quantlab.evaluation.contracts import (
    DEFAULT_SORTINO_MAR,
    INTERNAL_METRIC_TIER,
    MIN_OBS,
    PROTOCOL_EVALUATION_TIERS,
    PROTOCOL_EVALUATION_TIER,
    PROTOCOL_EVALUATION_TIER_STATUS,
    REPRO_TOLERANCE,
    SEGMENT_ORDER,
    SORTINO_MAR_STATUS,
    YEAR_DAYS,
    Segment,
    normalize_timeframe_token,
)

pytestmark = pytest.mark.unit


# ======================================================================
# 契约常量（授权 §2 / §3 / §6）
# ======================================================================


def test_frozen_contract_constants():
    assert YEAR_DAYS == 365
    assert MIN_OBS == 2
    assert DEFAULT_SORTINO_MAR == 0.0
    assert SORTINO_MAR_STATUS == "UNRATIFIED"
    assert SEGMENT_ORDER == ("IS_Train", "IS_Validate", "OOS")
    assert REPRO_TOLERANCE == {"rtol": 1e-9, "atol": 1e-12}
    # Phase 2 P4（C1 裁定）：内部层级名与协议 §4 的 evaluation_tier **不是**同一套词汇。
    assert INTERNAL_METRIC_TIER == "CORE"
    assert PROTOCOL_EVALUATION_TIERS == (
        "EXPLORATORY", "MAJOR_CANDIDATE", "FINAL_CANDIDATE",
    )
    assert PROTOCOL_EVALUATION_TIER is None
    assert PROTOCOL_EVALUATION_TIER_STATUS == "NOT_PERFORMED"
    assert INTERNAL_METRIC_TIER not in PROTOCOL_EVALUATION_TIERS


def test_repro_tolerance_matches_existing_hardcoded_value():
    """容差沿用 verify_isolation.py 的既有硬编码值（未新造阈值）。"""
    src = (Path(__file__).resolve().parents[2] / "scripts" / "verify_isolation.py").read_text(
        encoding="utf-8"
    )
    assert "rtol=1e-9" in src
    assert "atol=1e-12" in src


def test_segment_registry():
    assert Segment.IS_TRAIN == "IS_Train"
    assert Segment.IS_VALIDATE == "IS_Validate"
    assert Segment.OOS == "OOS"
    assert set(SEGMENT_ORDER) <= set(Segment.ALL)


# ======================================================================
# 年化解析（授权 §3）
# ======================================================================


def test_annualization_derivation_is_self_consistent():
    """两条推导路径必须一致：365/bar_delta == bars_per_day*365。

    ``resolve_annualization`` 接受用户友好写法（``1D``），而 ``utils`` 的
    timeframe 解析器只认**规范小写**（``1d``）。比较前必须先归一：否则比的是
    「两个解析器的宽容度差异」，而不是「年化约定是否一致」—— 前者与授权 §3 无关。
    """
    for tf in ("1D", "4h", "1h", "15m", "5m"):
        canon = normalize_timeframe_token(tf)
        info = resolve_annualization(tf)
        assert info.factor == pytest.approx(utils.annualization_factor(canon), rel=1e-12)
        assert info.bar_delta_seconds == pytest.approx(
            utils.timeframe_to_timedelta(canon).total_seconds(), rel=1e-12
        )
        # 原始写法必须被保留在 annualization 信息里（可审计「用户输入了什么」）
        assert info.timeframe_input == tf


def test_annualization_empty_timeframe_raises():
    with pytest.raises(EvaluationInputError):
        resolve_annualization("")


def test_annualization_observed_factor_is_advisory_only():
    import pandas as pd

    idx = pd.date_range("2024-01-01", periods=50, freq="1h", tz="UTC")
    info = resolve_annualization("1h", idx)
    assert info.factor == 8760.0
    assert info.observed_factor == pytest.approx(8760.0)
    assert info.agreement is True

    info2 = resolve_annualization("1h", pd.date_range("2024-01-01", periods=50, freq="4h", tz="UTC"))
    assert info2.factor == 8760.0  # 权威值仍是配置
    assert info2.agreement is False
    assert info2.agreement_note


# ======================================================================
# starting_capital 必填（授权 §13）
# ======================================================================


@pytest.mark.parametrize("bad", [0.0, -1.0, float("nan"), float("inf")])
def test_starting_capital_must_be_finite_positive(bad):
    import pandas as pd

    idx = pd.date_range("2024-01-01", periods=5, freq="1h", tz="UTC")
    eq = pd.Series([100.0, 101.0, 102.0, 103.0, 104.0], index=idx)
    inp = build_input_from_arrays(
        equity=eq, returns=eq.pct_change(), starting_capital=bad,
        segment="IS_Train", timeframe="1h",
    )
    from quantlab.evaluation import validate_input

    errs = validate_input(inp)
    assert any("MISSING_STARTING_CAPITAL" in e for e in errs)


def test_ending_capital_defaults_to_last_equity():
    import pandas as pd

    idx = pd.date_range("2024-01-01", periods=3, freq="1h", tz="UTC")
    eq = pd.Series([100.0, 101.0, 102.0], index=idx)
    inp = build_input_from_arrays(
        equity=eq, returns=eq.pct_change(), starting_capital=100.0,
        segment="IS_Train", timeframe="1h",
    )
    assert inp.resolved_ending_capital() == pytest.approx(102.0)


# ======================================================================
# 冻结声明（data-pool §6）
# ======================================================================


def test_freeze_declaration_requires_all_six_plus_experiment_id():
    assert not FreezeDeclaration().is_complete()
    assert len(FreezeDeclaration().missing()) == 6

    complete = FreezeDeclaration(
        strategy_frozen=True,
        parameters_frozen=True,
        data_processing_frozen=True,
        execution_assumptions_frozen=True,
        transaction_costs_frozen=True,
        universe_frozen=True,
        experiment_id="EXP-TEST-01",
    )
    assert complete.is_complete()
    assert complete.missing() == []
    assert complete.to_dict()["complete"] is True


def test_freeze_declaration_without_experiment_id_is_incomplete():
    d = FreezeDeclaration(
        strategy_frozen=True, parameters_frozen=True, data_processing_frozen=True,
        execution_assumptions_frozen=True, transaction_costs_frozen=True,
        universe_frozen=True, experiment_id="  ",
    )
    assert not d.is_complete()


# ======================================================================
# 输出契约 + 版本化（授权 §16 / §17）
# ======================================================================


def test_schema_versions_are_pinned():
    assert EVALUATION_SCHEMA_VERSION == "EVAL-1.0.0"
    assert METRIC_METHOD_VERSION == "METRICS-1.0.0"
    assert LEGACY_SCHEMA_VERSION == "EVAL-0.0.0-LEGACY"


def test_output_contract_has_all_required_fields(base_input, context):
    payload = build_evaluation_payload({"IS_Train": base_input}, context)

    # ---- 顶层契约（设计 §9.1）----
    # 注意：`segment` / `start_date` / `end_date` / `observations` 是**段级**字段
    # （见下方 seg 断言与设计 §9.1「三段结果」）。顶层是 `segments` 映射 +
    # `is_train_period`/`is_validate_period`/`oos_period` 三段区间，二者不可混淆。
    for k in (
        "evaluation_schema_version", "metric_method_version", "generated_at",
        # 身份与版本锚
        "experiment_id", "experiment_id_status", "strategy_version", "data_version",
        "configuration_version", "code_version", "code_version_scope",
        "random_seed", "stochastic_components", "reproducibility_status",
        "reproducibility_tolerance",
        # 相位与层级
        "phase", "evaluation_tier", "evaluation_tier_status",
        "evaluation_tier_vocabulary", "evaluation_tier_note",
        "internal_metric_tier", "internal_metric_tier_note",
        # 区间
        "timeframe", "symbol", "year_days", "annualization_factor",
        "annualization_factor_status", "is_train_period", "is_validate_period",
        "oos_period", "oos_integrity_status",
        # 汇总
        "segments", "evaluation_status", "metric_status_counts", "ratification_summary",
        "warnings", "failure_reason", "failure_conditions", "invalidation_flags",
        # 方法论 / Phase 2 预留 / 环境
        "metric_methods", "sortino_mar", "sortino_mar_status",
        "statistical", "robustness", "evidence_assessment_status", "env",
    ):
        assert k in payload, f"输出契约缺少顶层字段 {k}"

    # 单段输入时：本段区间已填，其余两段必须为 null 但**键存在**（不静默缺席）
    assert payload["is_train_period"] is not None
    assert payload["is_validate_period"] is None
    assert payload["oos_period"] is None
    # 年化因子必须已上提到顶层且与约定一致（1h -> 8760）
    assert payload["annualization_factor"] == pytest.approx(8760.0)
    assert payload["annualization_factor_status"] == "COMPLETED"
    # 空值策略：可空身份字段必须同时携带状态（设计 §9.2），杜绝「无状态空值」
    assert payload["experiment_id"] is None
    assert payload["experiment_id_status"] in {"NOT_PERFORMED", "COMPLETED"}

    # ---- 段级契约（设计 §9.1「三段结果」+ §9.2）----
    seg = payload["segments"]["IS_Train"]
    for k in ("segment", "start_date", "end_date", "declared_range", "range_consistent",
              "observations", "starting_capital", "ending_capital", "timeframe", "symbol",
              "metrics", "metric_status_counts", "ratification_summary",
              "evaluation_status", "warnings", "failure_reason", "annualization"):
        assert k in seg, f"段结果缺少 {k}"
    assert seg["segment"] == "IS_Train"
    for name in (
        "total_return", "cagr", "annualized_return", "volatility", "sharpe", "sortino",
        "max_drawdown", "max_drawdown_duration", "recovery_time", "calmar",
        "profit_factor", "win_rate", "average_win", "average_loss", "trade_count",
        "turnover", "transaction_costs",
    ):
        assert name in seg["metrics"], f"段结果缺少指标 {name}"


def test_output_payload_passes_own_validation(base_input, context):
    payload = build_evaluation_payload({"IS_Train": base_input}, context)
    validate_payload(payload)  # 不抛即通过


def test_version_guard_rejects_legacy_view():
    with pytest.raises(SchemaValidationError, match="历史兼容视图"):
        assert_version_readable({"evaluation_schema_version": LEGACY_SCHEMA_VERSION})


def test_version_guard_rejects_future_major():
    with pytest.raises(SchemaValidationError, match="MAJOR"):
        assert_version_readable({"evaluation_schema_version": "EVAL-2.0.0"})


def test_version_guard_accepts_current_major():
    assert_version_readable({"evaluation_schema_version": EVALUATION_SCHEMA_VERSION})


def test_version_guard_rejects_unparseable():
    with pytest.raises(SchemaValidationError):
        assert_version_readable({"evaluation_schema_version": "NOT-A-VERSION"})


def test_validation_rejects_payload_missing_top_keys(base_input, context):
    payload = build_evaluation_payload({"IS_Train": base_input}, context)
    del payload["segments"]
    with pytest.raises(SchemaValidationError, match="segments"):
        validate_payload(payload)


def test_validation_rejects_metric_without_ratification(base_input, context):
    payload = build_evaluation_payload({"IS_Train": base_input}, context)
    del payload["segments"]["IS_Train"]["metrics"]["sharpe"]["ratification"]
    with pytest.raises(SchemaValidationError, match="ratification"):
        validate_payload(payload)


def test_phase2_blocks_present_and_explicitly_not_performed(base_input, context):
    """授权 §11：Phase 2 项**不得**被实现，但必须**显式标注未执行**。"""
    payload = build_evaluation_payload({"IS_Train": base_input}, context)
    rob = payload["robustness"]
    for comp in ("monte_carlo", "parameter_stability", "regime_analysis", "stress_test"):
        assert comp in rob
        assert rob[comp]["status"] == "NOT_PERFORMED"
        assert rob[comp]["reason"] == "PHASE_2_SCOPE"
    st = payload["statistical"]
    assert st["dsr_status"] == "NOT_PERFORMED"
    assert st["dsr"] is None
    assert st["trial_count_status"] == "NOT_PERFORMED"
    assert st["configured_trials"] is None


def test_no_stochastic_components_in_phase1(base_input, context):
    payload = build_evaluation_payload({"IS_Train": base_input}, context)
    assert payload["stochastic_components"] == []
    assert payload["random_seed"] is None


# ======================================================================
# 代码版本（授权 §4）
# ======================================================================


def test_code_version_scope_documented_and_resolved():
    doc = versioning.code_version_scope_doc()
    assert doc["include"] == ["scripts/quantlab/**/*.py"]
    assert doc["participating_files"]
    assert any("evaluation" in f for f in doc["participating_files"])
    assert any(f.endswith("utils.py") for f in doc["participating_files"])


def test_code_version_scope_excludes_reports_logs_cache_experiments_data():
    files = [p.relative_to(versioning.project_root()).as_posix()
             for p in versioning.resolve_scope_files()]
    for f in files:
        assert not f.startswith("reports/")
        assert not f.startswith("logs/")
        assert not f.startswith("cache/")
        assert not f.startswith("experiments/")
        assert not f.startswith("data/")
        assert not f.startswith("freqtrade/")
        assert "__pycache__" not in f


def test_code_version_excludes_no_code_files():
    """铁律：整个项目目录不得参与哈希（否则报告/产物会污染版本指纹）。"""
    files = versioning.resolve_scope_files()
    assert files, "scope 不应为空"
    for p in files:
        assert p.suffix == ".py"
        assert "scripts/quantlab" in p.as_posix()


def test_code_version_is_deterministic():
    a = versioning.code_version_hash()
    b = versioning.code_version_hash()
    assert a == b
    assert len(a) == 64


def test_code_version_changes_when_a_scoped_file_changes(tmp_path):
    """行为验证：改动受管文件内容 -> 哈希必须变化。"""
    root = tmp_path
    d = root / "scripts" / "quantlab"
    d.mkdir(parents=True)
    f = d / "mod.py"
    f.write_text("x = 1\n", encoding="utf-8")
    h1 = versioning.code_version_hash(root)
    f.write_text("x = 2\n", encoding="utf-8")
    h2 = versioning.code_version_hash(root)
    assert h1 != h2


def test_code_version_ignores_unscoped_changes(tmp_path):
    root = tmp_path
    d = root / "scripts" / "quantlab"
    d.mkdir(parents=True)
    (d / "mod.py").write_text("x = 1\n", encoding="utf-8")
    (root / "reports").mkdir()
    (root / "reports" / "r.md").write_text("v1", encoding="utf-8")
    h1 = versioning.code_version_hash(root)
    (root / "reports" / "r.md").write_text("v2", encoding="utf-8")
    assert versioning.code_version_hash(root) == h1


def test_code_version_ignores_pycache(tmp_path):
    root = tmp_path
    d = root / "scripts" / "quantlab" / "__pycache__"
    d.mkdir(parents=True)
    (d / "junk.cpython-313.pyc").write_bytes(b"\x00\x01")
    (root / "scripts" / "quantlab" / "mod.py").write_text("x = 1\n", encoding="utf-8")
    files = [p.as_posix() for p in versioning.resolve_scope_files(root)]
    assert not any("__pycache__" in f for f in files)


def test_code_version_refuses_empty_scope(tmp_path):
    with pytest.raises(RuntimeError, match="解析为空"):
        versioning.code_version_manifest(tmp_path)


def test_dependency_versions_reports_missing_as_none():
    dep = versioning.dependency_versions()
    assert dep["python"]
    assert dep["numpy"]
    # 未安装的包必须为 None（不猜测）
    for k in ("deflated_sharpe", "statsmodels"):
        assert k in dep


def test_manifest_serializes_as_strict_json():
    m = versioning.code_version_manifest()
    txt = json.dumps(m, allow_nan=False)
    assert EVALUATION_SCHEMA_VERSION  # 同时确认版本常量可导入
    assert "code_version" in json.loads(txt)


# ======================================================================
# utils.write_json_strict（新增，不得影响 write_json）
# ======================================================================


def test_write_json_strict_refuses_nan(tmp_path):
    with pytest.raises(utils.NonFiniteJSONError, match="非有限"):
        utils.write_json_strict(tmp_path / "x.json", {"a": float("nan")})
    assert not (tmp_path / "x.json").exists()


def test_write_json_strict_accepts_none(tmp_path):
    p = utils.write_json_strict(tmp_path / "ok.json", {"a": None, "b": 1.5})
    assert p.is_file()
    assert json.loads(p.read_text(encoding="utf-8"))["a"] is None


def test_legacy_write_json_behavior_unchanged(tmp_path):
    """既有 write_json 行为**不变**（向后兼容）：仍允许写 NaN。"""
    p = utils.write_json(tmp_path / "legacy.json", {"a": float("nan")})
    txt = p.read_text(encoding="utf-8")
    assert "NaN" in txt  # 既有行为：非标准 JSON 字面量


# ======================================================================
# 上下文
# ======================================================================


def test_context_never_infers_versions():
    """版本锚必须**外部注入**，不由评估层推断。"""
    ctx = EvaluationContext(
        timeframe="1h", symbol="S", data_version="d", configuration_version="c",
        code_version="k", phase="RESEARCH",
    )
    d = ctx.to_dict()
    assert d["data_version"] == "d"
    assert d["configuration_version"] == "c"
    assert d["code_version"] == "k"
    # Phase 2 P4（C1 裁定）：未声明即为 null；**不得**默认填充内部层级名 CORE。
    assert d["evaluation_tier"] is None
    assert d["internal_metric_tier"] == INTERNAL_METRIC_TIER
    assert d["experiment_id"] is None
    assert d["code_version_scope"] == []
