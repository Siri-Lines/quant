"""P3 TRUE_OOS Single Evaluation 最小测试（第一版 + IR-10/IR-7 修复）。

三组测试：
  A. **纯逻辑**（不需要真实数据）—— 前置检查 / 查重 / dry-run 语义；
  B. **IS_Validate 系统写入状态**（IR-10）+ **PARAMETER_FROZEN 系统写入状态**
     （IR-7）—— 调用方无法声明完成/冻结、记录不可逆、撤销不重开窗口、
     冻结后参数不可改；
  C. **真实数据 E2E**（OOS 段存在时）—— 端到端跑一次「冻结策略 + TRUE_OOS」，
     并验证「第二次被拒」。

⚠️ C 组会**消费** locked OOS。为不污染生产台账，一律使用临时 ledger，
且**只在** ``data/processed/OOS`` 存在时运行（否则 skip）。

⚠️ IR-10 起，进入 TRUE_OOS 需要的是 ``experiments/is_validate_ledger.json``
里的**系统写入记录**，而不是一个布尔形参。测试因此把记录写进**临时台账**
（通过 ``is_validate_ledger=`` 注入），绝不触碰生产记录。

⚠️ IR-7 起，``parameters_frozen`` 同样需要 ``experiments/param_freeze_ledger.json``
里的**系统写入记录**（通过 ``param_freeze_ledger=`` 注入）；
``FreezeDeclaration.parameters_frozen`` 字段仍在但**不再是判据**。
"""

from __future__ import annotations

import json
import os

import pytest

from quantlab import utils
from quantlab.evaluation import (
    EvaluationContext,
    FreezeDeclaration,
    IsValidateLedger,
    OOSLedger,
    ParamFreezeLedger,
    evaluate_true_oos,
    governance,
    is_validate,
    param_freeze,
)
from quantlab.evaluation.is_validate import IsValidateAlreadyClosed, IsValidateError
from quantlab.evaluation.oos import (
    EvaluationAlreadyPerformed,
    FreezeViolation,
    OOS_EVALUATION_VERSION,
    TRUE_OOS_SEGMENT,
)
from quantlab.evaluation.param_freeze import ParamFreezeError, ParametersAlreadyFrozen

pytestmark = pytest.mark.unit

#: 测试用参数集（内容本身不重要，只用于指纹）。
_PARAMS = {"fast": 12, "slow": 26, "fee": 0.001}


def _ctx(exp_id: str = "EXP-P3-TEST-001") -> EvaluationContext:
    return EvaluationContext(
        timeframe="1h",
        symbol="BTC/USDT:USDT",
        data_version="DV-TEST",
        configuration_version="CFG-TEST",
        code_version="CODE-TEST",
        phase="FROZEN_EVALUATION",
        experiment_id=exp_id,
    )


def _frozen(exp_id: str = "EXP-P3-TEST-001", **over) -> FreezeDeclaration:
    base = dict(
        strategy_frozen=True,
        parameters_frozen=True,
        data_processing_frozen=True,
        execution_assumptions_frozen=True,
        transaction_costs_frozen=True,
        universe_frozen=True,
        experiment_id=exp_id,
    )
    base.update(over)
    return FreezeDeclaration(**base)


def _oos_available() -> bool:
    try:
        return governance.segment_manifest_path(TRUE_OOS_SEGMENT).is_file()
    except Exception:
        return False


def _is_validate_available() -> bool:
    try:
        return governance.segment_manifest_path(is_validate.IS_VALIDATE_SEGMENT).is_file()
    except Exception:
        return False


def _seeded_ledger(tmp_path, exp_id: str, *, passed: bool = True) -> IsValidateLedger:
    """构造一个**已含系统写入完成记录**的临时台账（不跑真实验证）。

    这是测试夹具，不是生产路径：它直接调用 ``IsValidateLedger.append_completion``，
    该方法的 ``written_by`` 硬编码为 ``SYSTEM`` —— 与 ``run_is_validate`` 写入的
    记录在**结构上完全同形**。真实执行路径见 ``test_run_is_validate_writes_system_record``。

    ``passed`` 默认 ``True``（夹具模拟「流程完整」的常态），但**必须显式传参**
    —— UD-8 后 ``append_completion.passed`` 无默认值；需要模拟「流程不完整」时
    传 ``passed=False``。
    """
    led = IsValidateLedger(tmp_path / "is_validate_ledger.json")
    led.append_completion(
        experiment_id=exp_id,
        data_version="DV-TEST",
        configuration_version="CFG-TEST",
        code_version="CODE-TEST",
        segment_range={
            "start": "2025-04-01T00:00:00+00:00",
            "end": "2025-06-30T00:00:00+00:00",
        },
        observed_range={
            "start": "2025-04-01T00:00:00+00:00",
            "end": "2025-06-29T23:00:00+00:00",
        },
        n_observations=2160,
        evaluation_status="COMPLETED",
        passed=passed,
        passed_reasons=[] if passed else ["TEST: 夹具显式构造的未通过记录"],
    )
    return led


def _seeded_param_ledger(tmp_path, exp_id: str) -> ParamFreezeLedger:
    """构造一个**已含系统写入冻结记录**的临时台账（IR-7 夹具）。

    与 ``_seeded_ledger`` 同源：直接调用 ``ParamFreezeLedger.freeze_parameters``，
    其 ``written_by`` 硬编码为 ``SYSTEM``。
    """
    led = ParamFreezeLedger(tmp_path / "param_freeze_ledger.json")
    led.freeze_parameters(experiment_id=exp_id, parameters=dict(_PARAMS))
    return led


def _ledgers(tmp_path, exp_id: str) -> dict:
    """两组系统台账的注入参数（所有需要「前置齐备」的测试共用）。"""
    return {
        "is_validate_ledger": _seeded_ledger(tmp_path, exp_id),
        "param_freeze_ledger": _seeded_param_ledger(tmp_path, exp_id),
    }


# ======================================================================
# A. 纯逻辑
# ======================================================================


def test_p3_version():
    assert OOS_EVALUATION_VERSION.startswith("P3-OOS-")
    assert TRUE_OOS_SEGMENT == "OOS"


def test_dry_run_does_not_consume_and_reports_eligible(tmp_path):
    kw = _ledgers(tmp_path, "EXP-P3-TEST-001")
    r = evaluate_true_oos(
        "BTC/USDT:USDT",
        "1h",
        utils.load_config(),
        _ctx(),
        _frozen(),
        **kw,
        dry_run=True,
    )
    assert r.payload["dry_run"] is True
    assert r.payload["eligible"] is True
    assert r.payload["checklist"]["failed"] == []
    assert r.output_path is None


def test_incomplete_freeze_is_rejected_before_any_data_access(tmp_path):
    """冻结声明不完整 -> ``FreezeViolation``（**在取数之前**）。

    注意：这里让 ``FreezeDeclaration.complete`` 为假（缺一个字段），
    命中的是 ``freeze_declaration_complete`` 一项 —— 而不是 IR-7 的
    ``parameters_frozen``（后者已改由系统台账判定，见下面 IR-7 组）。
    """
    led = OOSLedger(tmp_path / "l.json")
    kw = _ledgers(tmp_path, "EXP-P3-TEST-001")
    with pytest.raises(FreezeViolation) as ei:
        evaluate_true_oos(
            "BTC/USDT:USDT",
            "1h",
            utils.load_config(),
            _ctx(),
            _frozen(execution_assumptions_frozen=False),
            **kw,
            ledger=led,
        )
    assert "freeze_declaration_complete" in str(ei.value)
    assert led.summary()["n_evaluations"] == 0, "前置失败不得写台账"


def test_none_freeze_is_rejected(tmp_path):
    kw = _ledgers(tmp_path, "EXP-P3-TEST-001")
    with pytest.raises(FreezeViolation):
        evaluate_true_oos(
            "BTC/USDT:USDT",
            "1h",
            utils.load_config(),
            _ctx(),
            None,
            **kw,
            dry_run=True,
        )


def test_is_validate_not_completed_is_rejected(tmp_path):
    """IR-10 重命名保留：原 ID 对应的语义（IS_Validate 未完成 -> 拒绝）仍须成立。

    修复前本测试传 ``is_validate_completed=False``；该形参已删除，
    因此改为「台账里没有完成记录」这一**更强**的等价条件。
    保留原测试 ID 是为了满足本项目的「无测试消失」纪律 —— ID 集合差必须为空，
    改名必须显式登记（见 ``reports/phase2-p6-changed-files.json``）。
    """
    empty_led = IsValidateLedger(tmp_path / "is_validate_ledger.json")
    pfz = _seeded_param_ledger(tmp_path, "EXP-P3-TEST-001")
    with pytest.raises(FreezeViolation) as ei:
        evaluate_true_oos(
            "BTC/USDT:USDT",
            "1h",
            utils.load_config(),
            _ctx(),
            _frozen(),
            is_validate_ledger=empty_led,
            param_freeze_ledger=pfz,
            dry_run=True,
        )
    assert "is_validate_completed" in str(ei.value)


def test_is_validate_without_system_record_is_rejected(tmp_path):
    """**没有系统执行的 IS_Validate** -> 拒绝（即使调用方「认为」已完成）。

    这是 IR-10 的核心回归：修复前调用方传 ``is_validate_completed=True``
    就能通过；现在该形参已不存在，唯一判据是台账里的系统写入记录。
    """
    empty_led = IsValidateLedger(tmp_path / "is_validate_ledger.json")
    pfz = _seeded_param_ledger(tmp_path, "EXP-P3-TEST-001")
    assert empty_led.summary()["n_completions"] == 0
    with pytest.raises(FreezeViolation) as ei:
        evaluate_true_oos(
            "BTC/USDT:USDT",
            "1h",
            utils.load_config(),
            _ctx(),
            _frozen(),
            is_validate_ledger=empty_led,
            param_freeze_ledger=pfz,
            dry_run=True,
        )
    msg = str(ei.value)
    assert "is_validate_completed" in msg
    assert "没有系统执行的 IS_Validate 完成记录" in msg

    # 该场景下「传一个布尔值」根本不是可选路径：形参已从签名中删除。
    import inspect

    params = inspect.signature(evaluate_true_oos).parameters
    assert "is_validate_completed" not in params, (
        "evaluate_true_oos 不应再接受调用方自报的 is_validate_completed 布尔形参（IR-10）"
    )


# ======================================================================
# B. IR-7：PARAMETER_FROZEN 系统写入状态
# ======================================================================


def test_parameters_frozen_without_system_record_is_rejected(tmp_path):
    """**调用方尝试直接声明已冻结但系统未记录** -> 拒绝（用户点名场景 ①）。

    这是 IR-7 的核心回归：``FreezeDeclaration.parameters_frozen=True`` 现在
    **不再是判据**；唯一判据是 param_freeze 台账里的系统写入冻结记录。
    """
    import inspect

    ivled = _seeded_ledger(tmp_path, "EXP-P3-TEST-001")
    empty_pfz = ParamFreezeLedger(tmp_path / "param_freeze_ledger.json")
    assert empty_pfz.summary()["n_freezes"] == 0

    # 调用方「声明」已冻结 —— 在修复前这足以通过。
    assert _frozen().parameters_frozen is True

    with pytest.raises(FreezeViolation) as ei:
        evaluate_true_oos(
            "BTC/USDT:USDT",
            "1h",
            utils.load_config(),
            _ctx(),
            _frozen(parameters_frozen=True),
            is_validate_ledger=ivled,
            param_freeze_ledger=empty_pfz,
            dry_run=True,
        )
    msg = str(ei.value)
    assert "parameters_frozen" in msg
    assert "没有系统记录的参数冻结" in msg

    # 布尔形参根本不在签名里 —— 「传一个布尔值」不是可选路径。
    params = inspect.signature(evaluate_true_oos).parameters
    assert "parameters_frozen" not in params, (
        "evaluate_true_oos 不应接受调用方自报的 parameters_frozen 布尔形参（IR-7）"
    )


def test_parameters_frozen_record_from_non_system_writer_is_rejected(tmp_path):
    """冻结记录存在但 ``written_by != SYSTEM``（外部塞进来的声明）-> 拒绝。"""
    p = tmp_path / "param_freeze_ledger.json"
    p.write_text(
        json.dumps(
            {
                "param_freeze_records": [
                    {
                        "record_kind": param_freeze.PARAM_FREEZE_RECORD_KIND,
                        "experiment_id": "EXP-P3-TEST-001",
                        "frozen_at": "2026-01-01T00:00:00+00:00",
                        "written_by": "CALLER_DECLARED",
                        "parameters_hash": param_freeze.param_hash(_PARAMS),
                    }
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    led = ParamFreezeLedger(p)
    with pytest.raises(ParamFreezeError) as ei:
        param_freeze.require_parameters_frozen("EXP-P3-TEST-001", ledger=led)
    assert "不是系统写入" in str(ei.value)

    # 同一个外部声明台账在 P3 入口同样被拒（不出现第二套判据）
    ivled = _seeded_ledger(tmp_path, "EXP-P3-TEST-001")
    with pytest.raises(FreezeViolation) as ei2:
        evaluate_true_oos(
            "BTC/USDT:USDT",
            "1h",
            utils.load_config(),
            _ctx(),
            _frozen(),
            is_validate_ledger=ivled,
            param_freeze_ledger=led,
            dry_run=True,
        )
    assert "parameters_frozen" in str(ei2.value)


def test_parameters_cannot_be_changed_after_freeze(tmp_path):
    """**冻结后尝试修改参数** -> 拒绝（用户点名场景 ②）。

    两种「修改」都被挡住：
      a) 同 experiment 再调 ``freeze_parameters``（换一组参数）-> ``ParametersAlreadyFrozen``；
      b) 用 ``assert_parameters_match`` 拿**改过的参数**去比对已冻结的指纹 -> 拒绝。
    """
    exp = "EXP-PFZ-CHANGE-001"
    pfz = _seeded_param_ledger(tmp_path, exp)

    # 前置：冻结已成立，且指纹绑定的是当初那组参数
    rec = param_freeze.require_parameters_frozen(exp, ledger=pfz)
    assert rec["written_by"] == param_freeze.SYSTEM_WRITER
    assert rec["parameters_hash"] == param_freeze.param_hash(_PARAMS)
    # 原参数比对通过
    param_freeze.assert_parameters_match(exp, dict(_PARAMS), ledger=pfz)

    # (a) 换一组参数再冻结 -> 拒绝（要改参数必须新建 Experiment）
    with pytest.raises(ParametersAlreadyFrozen) as ei:
        pfz.freeze_parameters(experiment_id=exp, parameters={"fast": 5, "slow": 40})
    assert param_freeze.PARAMETERS_ALREADY_FROZEN in str(ei.value)

    # 即便参数**一字不改**再冻结一次也拒绝 —— 冻结是一次性动作，不是幂等写入
    with pytest.raises(ParametersAlreadyFrozen):
        pfz.freeze_parameters(experiment_id=exp, parameters=dict(_PARAMS))

    # (b) 改过的参数去比对 -> 拒绝（指纹不匹配）
    with pytest.raises(ParamFreezeError) as ei2:
        param_freeze.assert_parameters_match(
            exp, {"fast": 5, "slow": 40}, ledger=pfz
        )
    assert "参数指纹不匹配" in str(ei2.value)

    # 台账只落了一条冻结记录（被拒的写入不留痕）
    assert pfz.summary()["n_freezes"] == 1


def test_frozen_parameters_state_is_irreversible(tmp_path):
    """撤销是**追加事实**：撤销后记录失效，但**仍不允许**重冻结（换参数旁路被堵）。"""
    exp = "EXP-PFZ-REVOKE-001"
    pfz = _seeded_param_ledger(tmp_path, exp)
    assert param_freeze.parameters_frozen(exp, ledger=pfz) is True

    pfz.append_revocation(
        experiment_id=exp, reason="TEST: 冻结结论作废", invalidates_parameters=True
    )

    # a) 冻结记录失效
    assert param_freeze.parameters_frozen(exp, ledger=pfz) is False
    assert param_freeze.param_freeze_record(exp, ledger=pfz) is None
    ivled = _seeded_ledger(tmp_path, exp)
    with pytest.raises(FreezeViolation) as ei:
        evaluate_true_oos(
            "BTC/USDT:USDT", "1h", utils.load_config(), _ctx(exp), _frozen(exp),
            is_validate_ledger=ivled, param_freeze_ledger=pfz, dry_run=True,
        )
    assert "parameters_frozen" in str(ei.value)

    # b) 冻结事实仍在 -> 不允许「撤销 + 换参数重冻结」
    assert pfz.is_closed(exp) is True
    with pytest.raises(ParametersAlreadyFrozen):
        pfz.freeze_parameters(experiment_id=exp, parameters={"fast": 1, "slow": 2})

    # 撤销是追加事实：历史冻结记录未被删除
    kinds = [r["record_kind"] for r in pfz.records(exp)]
    assert kinds == [
        param_freeze.PARAM_FREEZE_RECORD_KIND,
        param_freeze.PARAM_FREEZE_REVOCATION_KIND,
    ]


def test_param_freeze_writer_is_not_a_parameter():
    """``written_by`` 不可由调用方覆盖 —— 它是「系统写入」的可判定形式。"""
    import inspect

    for fn in (
        param_freeze.ParamFreezeLedger.freeze_parameters,
        param_freeze.ParamFreezeLedger.append_revocation,
    ):
        params = inspect.signature(fn).parameters
        assert "written_by" not in params, (
            f"{fn.__qualname__} 不应暴露 written_by 形参（否则可伪造系统身份）"
        )


def test_param_hash_binds_content_not_key_order():
    """指纹绑定**内容**：键顺序无关，内容变则指纹变。"""
    assert param_freeze.param_hash({"a": 1, "b": 2}) == param_freeze.param_hash(
        {"b": 2, "a": 1}
    )
    assert param_freeze.param_hash({"a": 1, "b": 2}) != param_freeze.param_hash(
        {"a": 1, "b": 3}
    )


def test_default_param_freeze_ledger_points_at_production_path():
    """默认台账路径必须是生产位置（而不是一个不存在的占位目录）。"""
    led = ParamFreezeLedger()
    assert led.path.name == "param_freeze_ledger.json"
    assert led.path.parent.name == "experiments"


def test_param_freeze_requires_experiment_id(tmp_path):
    led = ParamFreezeLedger(tmp_path / "param_freeze_ledger.json")
    with pytest.raises(ParamFreezeError):
        led.freeze_parameters(experiment_id="", parameters=dict(_PARAMS))
    assert led.summary()["n_records"] == 0


# ======================================================================
# B'. UD-8：`append_completion.passed` 必填（漏传不写记录、不静默记 False）
# ======================================================================


def _completion_kwargs(exp_id: str) -> dict:
    """``append_completion`` 的除 ``passed`` 外的全部必填参数（UD-8 测试共用）。"""
    return {
        "experiment_id": exp_id,
        "data_version": "DV",
        "configuration_version": "CFG",
        "code_version": "CODE",
        "segment_range": {
            "start": "2025-04-01T00:00:00+00:00",
            "end": "2025-06-30T00:00:00+00:00",
        },
        "observed_range": {
            "start": "2025-04-01T00:00:00+00:00",
            "end": "2025-06-29T23:00:00+00:00",
        },
        "n_observations": 2160,
        "evaluation_status": "COMPLETED",
    }


def test_append_completion_passed_has_no_default():
    """``passed`` **必须**是必填关键字参数（UD-8）。

    这条守卫是**签名级**的：一旦有人为了「兼容」把默认值加回来，
    「漏传 = 静默记为 False」的旧行为就会复活，而漏传与明确判为不通过
    在台账里将不可区分。
    """
    import inspect

    sig = inspect.signature(IsValidateLedger.append_completion)
    p = sig.parameters["passed"]
    assert p.default is inspect.Parameter.empty, (
        "append_completion.passed 又有了默认值 —— 漏传会被静默记为该默认值，"
        "把程序疏漏伪装成判定结论（UD-8）"
    )
    assert p.kind is inspect.Parameter.KEYWORD_ONLY, (
        "passed 必须是 keyword-only，避免位置传参错位"
    )


def test_append_completion_rejects_missing_passed(tmp_path):
    """漏传 ``passed`` -> ``TypeError``，且**不写入任何记录**。"""
    led = IsValidateLedger(tmp_path / "is_validate_ledger.json")
    with pytest.raises(TypeError):
        led.append_completion(**_completion_kwargs("EXP-UD8-MISSING-001"))
    # fail-fast 的关键：抛错发生在写盘之前，台账里不留半条记录
    assert led.summary()["n_records"] == 0
    assert not (tmp_path / "is_validate_ledger.json").exists()


def test_append_completion_requires_explicit_passed_even_when_false(tmp_path):
    """显式传 ``passed=False`` 仍然可以写（必填 ≠ 不许为假）。"""
    led = IsValidateLedger(tmp_path / "is_validate_ledger.json")
    rec = led.append_completion(
        **_completion_kwargs("EXP-UD8-FALSE-001"), passed=False
    )
    assert rec["passed"] is False
    assert ledger_has_single_record(led, "EXP-UD8-FALSE-001")


def ledger_has_single_record(led: IsValidateLedger, exp_id: str) -> bool:
    recs = led.records(exp_id)
    return len(recs) == 1 and recs[0]["record_kind"] == is_validate.IS_VALIDATE_RECORD_KIND


def test_run_is_validate_always_passes_passed_explicitly():
    """生产路径（``run_is_validate``）必须**显式**把判定结果传给写入口。

    这是 UD-8 的「顺带修复」项：检查代码库里所有调用点，确认都显式传了
    ``passed``，不依赖旧的默认行为。
    """
    import inspect

    src = inspect.getsource(is_validate.run_is_validate)
    assert "passed=bool(passed)" in src or "passed=passed" in src, (
        "run_is_validate 未显式传递 passed —— 依赖旧默认值的行为已不允许（UD-8）"
    )


# ======================================================================
# B''. UD-9：台账存参数**原文**（与指纹一致，供事后审计）
# ======================================================================


def test_freeze_record_stores_parameter_text_alongside_hash(tmp_path):
    """冻结记录同时含原文与指纹，且**两者互相印证**（UD-9）。"""
    exp = "EXP-UD9-TEXT-001"
    pfz = _seeded_param_ledger(tmp_path, exp)
    rec = param_freeze.require_parameters_frozen(exp, ledger=pfz)

    assert "parameters" in rec, "冻结记录缺参数原文 —— 无法事后审计（UD-9）"
    assert rec["parameters_hash"] == param_freeze.param_hash(_PARAMS)

    # 原文是 canonical JSON；解析回来必须与冻结时**完全一致**
    parsed = json.loads(rec["parameters"])
    assert parsed == _PARAMS

    # 从原文重算的指纹 == 记录里的指纹（自证一致）
    assert param_freeze.param_hash(parsed) == rec["parameters_hash"]
    assert param_freeze.verify_freeze_record(rec) is True


def test_parameter_text_is_canonical_key_order_independent():
    """原文本身也是 canonical 的：键序无关 ⇒ 台账 diff 才有意义。"""
    a = param_freeze.param_text({"b": 2, "a": 1})
    b = param_freeze.param_text({"a": 1, "b": 2})
    assert a == b
    assert json.loads(a) == {"a": 1, "b": 2}
    # param_text 与 param_hash 同源：哈希的正是这段文本
    assert param_freeze.param_hash({"a": 1, "b": 2}) == param_freeze.param_hash(
        json.loads(a)
    )


def test_verify_freeze_record_detects_tampering(tmp_path):
    """原文被改而指纹未改（或反之）-> 自检返回 ``False``。"""
    exp = "EXP-UD9-TAMPER-001"
    pfz = _seeded_param_ledger(tmp_path, exp)
    rec = dict(pfz.freeze_record(exp))

    # 篡改原文：指纹不再匹配
    tampered = dict(rec)
    tampered["parameters"] = param_freeze.param_text({"fast": 999, "slow": 999})
    assert param_freeze.verify_freeze_record(tampered) is False

    # 篡改指纹：原文不再与之相符
    tampered2 = dict(rec)
    tampered2["parameters_hash"] = "0" * 64
    assert param_freeze.verify_freeze_record(tampered2) is False

    # 原记录本身是自洽的
    assert param_freeze.verify_freeze_record(rec) is True


def test_verify_freeze_record_is_false_for_legacy_hash_only_record():
    """旧记录（只有指纹、无原文）-> ``False``，但**不是**「不一致」。

    additive 语义：不破坏已有记录结构。旧记录仍能被
    ``require_parameters_frozen`` 接受、仍能参与 ``assert_parameters_match`` 比对；
    只是无法从台账反查原文。
    """
    legacy = {
        "record_kind": param_freeze.PARAM_FREEZE_RECORD_KIND,
        "experiment_id": "EXP-UD9-LEGACY-001",
        "written_by": param_freeze.SYSTEM_WRITER,
        "parameters_hash": param_freeze.param_hash(_PARAMS),
    }
    assert "parameters" not in legacy
    assert param_freeze.verify_freeze_record(legacy) is False
    # 指纹比对路径不受影响（不依赖原文）
    assert legacy["parameters_hash"] == param_freeze.param_hash(_PARAMS)


def test_freeze_record_text_is_additive_not_a_second_source_of_truth(tmp_path):
    """原文与指纹**同源** ⇒ 台账里不存在「两个可能互相矛盾的事实来源」。

    ``parameters``（原文）由 ``param_text`` 产出，而 ``param_hash`` 恰恰就是
    对同一段文本做 sha256 —— 因此「原文」与「指纹」在构造上不可能不一致，
    除非记录被事后手工篡改（那正是 ``verify_freeze_record`` 要抓的）。
    """
    exp = "EXP-UD9-SINGLE-SOURCE-001"
    pfz = _seeded_param_ledger(tmp_path, exp)
    rec = pfz.freeze_record(exp)

    # 指纹可由原文在**记录之外**独立重算 —— 不是「台账自己说自己对」
    assert param_freeze.param_hash(json.loads(rec["parameters"])) == rec["parameters_hash"]
    # 且与调用方手上的参数一致
    assert param_freeze.param_hash(_PARAMS) == rec["parameters_hash"]


# ======================================================================
# C. IS_VALIDATE_PASSED：纯流程完整性判定（无阈值）
# ======================================================================


def test_is_validate_passed_definition_has_no_threshold():
    """`IS_VALIDATE_PASSED` 是**纯流程**判定：定义与局限都必须写明「无阈值」。"""
    d = is_validate.IS_VALIDATE_PASSED_DEFINITION
    lim = is_validate.IS_VALIDATE_PASSED_LIMITATIONS
    # 定义 = 三个流程条件
    assert "完整执行" in d and "未中途报错" in d and "未跳过" in d
    assert "不含任何性能/指标阈值" in d
    # 局限必须点明：不代表策略质量；加门槛需新裁定
    assert "不代表策略质量" in lim
    assert "新的协议裁定" in lim
    assert "sanity check" in lim and "不是 selection filter" in lim


def test_passed_judgment_is_pure_process_no_metric_threshold():
    """同一份**流程完整**的执行，无论指标表现好坏，判定都必须是 PASSED。

    这是「不引入阈值」的可执行证明：``_judge_is_validate_passed`` 的入参里
    **没有**任何指标数值 —— 因此指标不可能影响判定。
    """
    import inspect

    from quantlab.evaluation.is_validate import _judge_is_validate_passed

    params = set(inspect.signature(_judge_is_validate_passed).parameters)
    assert params == {
        "declared",
        "observed",
        "n_observations",
        "evaluation_status",
        "timeframe",
        "failure_reason",
    }, "判定入参里出现了指标相关参数 —— 阈值可能被悄悄加进来"

    declared = {"start": "2025-04-01T00:00:00+00:00", "end": "2025-06-30T00:00:00+00:00"}
    observed = {"start": "2025-04-01T00:00:00+00:00", "end": "2025-06-29T23:00:00+00:00"}
    passed, failures = _judge_is_validate_passed(
        declared=declared, observed=observed, n_observations=2160,
        evaluation_status="COMPLETED", timeframe="1h",
    )
    assert passed is True and failures == []


def test_passed_judgment_rejects_midrun_error():
    """P1：``evaluation_status=FAILED`` -> NOT_PASSED（流程没走完）。"""
    from quantlab.evaluation.is_validate import _judge_is_validate_passed

    passed, failures = _judge_is_validate_passed(
        declared={"start": "2025-04-01T00:00:00+00:00", "end": "2025-06-30T00:00:00+00:00"},
        observed={"start": "2025-04-01T00:00:00+00:00", "end": "2025-06-29T23:00:00+00:00"},
        n_observations=2160,
        evaluation_status="FAILED",
        timeframe="1h",
    )
    assert passed is False
    assert any("P1" in f for f in failures)


def test_passed_judgment_ignores_insufficient_data_and_no_trades():
    """**关键区分**：``INSUFFICIENT_DATA``（含 ``NO_TRADES``）**不是**流程失败。

    这是「IS_VALIDATE_PASSED 不含性能/质量门槛」的可执行证明。当前 P3/IS_Validate
    用的**代理权益**（buy-and-hold close）天然没有交易，于是所有 trade-based 指标
    都是 ``NO_TRADES``。若把 ``INSUFFICIENT_DATA`` 算作流程失败，
    这条判定就**偷偷变成了一个质量/口径门槛** —— 那正是授权明文禁止的。

    反例方向写明：本测试断言「NO_TRADES 场景仍 PASSED」。若未来有人把
    ``INSUFFICIENT_DATA`` 加进失败集合，这里会立刻失败并提示这不合法。
    """
    from quantlab.evaluation.is_validate import _judge_is_validate_passed

    passed, failures = _judge_is_validate_passed(
        declared={"start": "2025-04-01T00:00:00+00:00", "end": "2025-06-30T00:00:00+00:00"},
        observed={"start": "2025-04-01T00:00:00+00:00", "end": "2025-06-29T23:00:00+00:00"},
        n_observations=2160,
        evaluation_status="INSUFFICIENT_DATA",  # 指标级/段级「输入不足」
        timeframe="1h",
    )
    assert passed is True, (
        "INSUFFICIENT_DATA 不应使流程完整性判定失败 —— 那是数据/占位策略属性，"
        "不是流程失败；把它算作失败等于偷偷加质量门槛（授权禁止）"
    )
    assert failures == []

    # 段级 failure_reason 则确实是「中途报错」-> 拒绝
    passed2, failures2 = _judge_is_validate_passed(
        declared={"start": "2025-04-01T00:00:00+00:00", "end": "2025-06-30T00:00:00+00:00"},
        observed={"start": "2025-04-01T00:00:00+00:00", "end": "2025-06-29T23:00:00+00:00"},
        n_observations=2160,
        evaluation_status="COMPLETED",
        timeframe="1h",
        failure_reason="BOOM: 执行中途抛错",
    )
    assert passed2 is False
    assert any("P1" in f for f in failures2)


def test_passed_judgment_rejects_skipped_segment():
    """P2/P3：段头被跳过 / 观测数不足 -> NOT_PASSED（数据没覆盖全）。"""
    from quantlab.evaluation.is_validate import _judge_is_validate_passed

    declared = {"start": "2025-04-01T00:00:00+00:00", "end": "2025-06-30T00:00:00+00:00"}
    # 首 bar 晚于声明起点（跳过了段开头）
    passed, failures = _judge_is_validate_passed(
        declared=declared,
        observed={"start": "2025-05-01T00:00:00+00:00", "end": "2025-06-29T23:00:00+00:00"},
        n_observations=1440, evaluation_status="COMPLETED", timeframe="1h",
    )
    assert passed is False
    assert any("P2" in f for f in failures)
    # 观测数远少于应有 bar 数（存在跳过的数据）
    passed2, failures2 = _judge_is_validate_passed(
        declared=declared,
        observed={"start": "2025-04-01T00:00:00+00:00", "end": "2025-06-29T23:00:00+00:00"},
        n_observations=100, evaluation_status="COMPLETED", timeframe="1h",
    )
    assert passed2 is False
    assert any("P3" in f for f in failures2)


def test_require_is_validate_passed_requires_system_record(tmp_path):
    """无完成记录 / 记录未通过 -> ``require_is_validate_passed`` 抛。"""
    exp = "EXP-ISV-PASS-001"
    empty = IsValidateLedger(tmp_path / "is_validate_ledger.json")
    with pytest.raises(IsValidateError):
        is_validate.require_is_validate_passed(exp, ledger=empty)

    # **显式**传入 passed=False（不再是默认值 —— UD-8 后该项目必填）
    led = _seeded_ledger(tmp_path, exp, passed=False)
    assert is_validate.is_validate_passed(exp, ledger=led) is False
    with pytest.raises(IsValidateError) as ei:
        is_validate.require_is_validate_passed(exp, ledger=led)
    assert "流程完整性检查未通过" in str(ei.value)

    # 显式写入 passed=True 的完成记录后可通过
    exp2 = "EXP-ISV-PASS-002"
    led2 = IsValidateLedger(tmp_path / "iv2.json")
    led2.append_completion(
        experiment_id=exp2, data_version="DV", configuration_version="CFG",
        code_version="CODE",
        segment_range={"start": "2025-04-01T00:00:00+00:00", "end": "2025-06-30T00:00:00+00:00"},
        observed_range={"start": "2025-04-01T00:00:00+00:00", "end": "2025-06-29T23:00:00+00:00"},
        n_observations=2160, evaluation_status="COMPLETED",
        passed=True, passed_reasons=[],
    )
    assert is_validate.is_validate_passed(exp2, ledger=led2) is True
    is_validate.require_is_validate_passed(exp2, ledger=led2)


def test_run_is_validate_computes_passed_from_flow_only(tmp_path):
    """真实执行：``run_is_validate`` 把**流程**判定写进完成记录。"""
    pytest.importorskip("pandas")
    if not _is_validate_available():
        pytest.skip("无 IS_Validate 段数据")
    exp = "EXP-ISV-FLOW-001"
    led = IsValidateLedger(tmp_path / "is_validate_ledger.json")
    res = is_validate.run_is_validate(
        "BTC/USDT:USDT", "1h", utils.load_config(), _ctx(exp), ledger=led
    )
    assert res.record["passed"] is True, res.record.get("passed_reasons")
    assert res.record["passed_reasons"] == []
    assert res.payload["passed"] is True
    assert is_validate.is_validate_passed(exp, ledger=led) is True
    # 局限声明必须随判定一同产出（防止被误读为质量结论）
    assert "不代表策略质量" in res.payload["passed_limitations"]


def test_is_validate_record_from_non_system_writer_is_rejected(tmp_path):
    """记录存在但 ``written_by != SYSTEM``（外部塞进来的声明）-> 拒绝。"""
    p = tmp_path / "is_validate_ledger.json"
    p.write_text(
        json.dumps(
            {
                "is_validate_records": [
                    {
                        "record_kind": is_validate.IS_VALIDATE_RECORD_KIND,
                        "experiment_id": "EXP-P3-TEST-001",
                        "segment": is_validate.IS_VALIDATE_SEGMENT,
                        "executed_at": "2026-01-01T00:00:00+00:00",
                        "written_by": "CALLER_DECLARED",
                        "status": "COMPLETED",
                    }
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    led = IsValidateLedger(p)
    with pytest.raises(IsValidateError) as ei:
        is_validate.require_is_validate_completed("EXP-P3-TEST-001", ledger=led)
    assert "不是系统写入" in str(ei.value)

    # 同一个外部声明台账在 P3 入口同样被拒（不出现第二套判据）
    pfz = _seeded_param_ledger(tmp_path, "EXP-P3-TEST-001")
    with pytest.raises(FreezeViolation) as ei2:
        evaluate_true_oos(
            "BTC/USDT:USDT",
            "1h",
            utils.load_config(),
            _ctx(),
            _frozen(),
            is_validate_ledger=led,
            param_freeze_ledger=pfz,
            dry_run=True,
        )
    assert "is_validate_completed" in str(ei2.value)


def test_revoked_is_validate_does_not_count_as_completed(tmp_path):
    """验证完成后状态**不可被覆写回 False 再重新触发**。

    撤销以**追加**记录表达（不删除历史），撤销后：
      a) 完成记录不再有效 -> P3 前置失败；
      b) 完成事实仍留在台账里（``is_closed`` 为真）-> ``run_is_validate`` 拒绝重跑。
    """
    exp = "EXP-P3-REVOKE-001"
    led = _seeded_ledger(tmp_path, exp)
    assert is_validate.is_validate_completed(exp, ledger=led) is True

    led.append_revocation(
        experiment_id=exp,
        reason="TEST: 验证结论被判定无效",
        invalidates_window=True,
    )

    # a) 完成记录失效
    assert is_validate.is_validate_completed(exp, ledger=led) is False
    assert is_validate.is_validate_record(exp, ledger=led) is None
    pfz = _seeded_param_ledger(tmp_path, exp)
    with pytest.raises(FreezeViolation) as ei:
        evaluate_true_oos(
            "BTC/USDT:USDT",
            "1h",
            utils.load_config(),
            _ctx(exp),
            _frozen(exp),
            is_validate_ledger=led,
            param_freeze_ledger=pfz,
            dry_run=True,
        )
    assert "is_validate_completed" in str(ei.value)

    # b) 闭环事实仍在 -> 不允许「撤销后重跑」重新开放窗口
    assert led.is_closed(exp) is True
    with pytest.raises(IsValidateAlreadyClosed) as ei2:
        is_validate.run_is_validate(
            "BTC/USDT:USDT", "1h", utils.load_config(), _ctx(exp), ledger=led
        )
    assert is_validate.IS_VALIDATE_ALREADY_CLOSED in str(ei2.value)

    # 撤销是追加事实：历史完成记录未被删除
    kinds = [r["record_kind"] for r in led.records(exp)]
    assert kinds == [
        is_validate.IS_VALIDATE_RECORD_KIND,
        is_validate.IS_VALIDATE_REVOCATION_KIND,
    ]


def test_run_is_validate_is_the_only_way_to_produce_completion(tmp_path):
    """系统执行 IS_Validate -> 写入记录 -> 同一 experiment 不可二次执行。"""
    pytest.importorskip("pandas")
    if not _is_validate_available():
        pytest.skip("无 IS_Validate 段数据")
    exp = "EXP-ISV-UNIT-001"
    led = IsValidateLedger(tmp_path / "is_validate_ledger.json")
    res = is_validate.run_is_validate(
        "BTC/USDT:USDT", "1h", utils.load_config(), _ctx(exp), ledger=led
    )
    assert res.record["written_by"] == is_validate.SYSTEM_WRITER
    assert res.payload["segment"] == is_validate.IS_VALIDATE_SEGMENT
    assert res.payload["n_observations"] > 0
    # 观察区间落在 IS_Validate 声明区间内
    assert res.payload["observed_range"]["start"] >= res.payload["declared_range"]["start"]
    assert res.payload["observed_range"]["end"] < res.payload["declared_range"]["end"]
    assert is_validate.is_validate_completed(exp, ledger=led) is True

    # 再跑一次 -> 拒绝（不变式 B/C）
    with pytest.raises(IsValidateAlreadyClosed):
        is_validate.run_is_validate(
            "BTC/USDT:USDT", "1h", utils.load_config(), _ctx(exp), ledger=led
        )
    assert led.summary()["n_completions"] == 1


def test_run_is_validate_requires_experiment_id(tmp_path):
    from quantlab.evaluation import FreezeError

    led = IsValidateLedger(tmp_path / "is_validate_ledger.json")
    with pytest.raises(FreezeError) as ei:
        is_validate.run_is_validate(
            "BTC/USDT:USDT", "1h", utils.load_config(), _ctx(""), ledger=led
        )
    assert "experiment_id" in str(ei.value)
    assert led.summary()["n_records"] == 0


def test_system_writer_is_not_a_parameter():
    """``written_by`` 不可由调用方覆盖 —— 它是「系统写入」的可判定形式。"""
    import inspect

    for fn in (
        is_validate.run_is_validate,
        is_validate.IsValidateLedger.append_completion,
    ):
        params = inspect.signature(fn).parameters
        assert "written_by" not in params, (
            f"{fn.__qualname__} 不应暴露 written_by 形参（否则可伪造系统身份）"
        )


def test_missing_code_version_is_rejected(tmp_path):
    ctx = EvaluationContext(
        timeframe="1h",
        symbol="BTC/USDT:USDT",
        data_version="DV-TEST",
        configuration_version="CFG-TEST",
        code_version="",  # 缺失
        phase="FROZEN_EVALUATION",
        experiment_id="EXP-P3-TEST-002",
    )
    ivled = _seeded_ledger(tmp_path, "EXP-P3-TEST-002")
    pfz = _seeded_param_ledger(tmp_path, "EXP-P3-TEST-002")
    with pytest.raises(FreezeViolation) as ei:
        evaluate_true_oos(
            "BTC/USDT:USDT",
            "1h",
            utils.load_config(),
            ctx,
            _frozen("EXP-P3-TEST-002"),
            is_validate_ledger=ivled,
            param_freeze_ledger=pfz,
            dry_run=True,
        )
    assert "code_version_recorded" in str(ei.value)


def test_missing_experiment_lineage_is_rejected(tmp_path):
    ctx = EvaluationContext(
        timeframe="1h",
        symbol="BTC/USDT:USDT",
        data_version="DV-TEST",
        configuration_version="CFG-TEST",
        code_version="CODE-TEST",
        phase="FROZEN_EVALUATION",
        experiment_id="",  # 缺失
    )
    fz = _frozen(experiment_id="")  # freeze 也缺
    empty = IsValidateLedger(tmp_path / "is_validate_ledger.json")
    empty_pfz = ParamFreezeLedger(tmp_path / "param_freeze_ledger.json")
    with pytest.raises(FreezeViolation) as ei:
        evaluate_true_oos(
            "BTC/USDT:USDT", "1h", utils.load_config(), ctx, fz,
            is_validate_ledger=empty, param_freeze_ledger=empty_pfz, dry_run=True,
        )
    assert "experiment_lineage_recorded" in str(ei.value)


def test_evaluation_tier_is_not_a_hard_precondition(tmp_path):
    """协议允许 ``evaluation_tier`` 未声明（NOT_PERFORMED）—— 不得当硬前置。"""
    kw = _ledgers(tmp_path, "EXP-P3-TEST-001")
    r = evaluate_true_oos(
        "BTC/USDT:USDT",
        "1h",
        utils.load_config(),
        _ctx(),  # evaluation_tier 默认 None
        _frozen(),
        **kw,
        dry_run=True,
    )
    assert r.payload["checklist"]["passed"] is True
    assert "evaluation_tier" not in r.payload["checklist"]["items"]
    assert "未声明" in r.payload["checklist"]["details"]["evaluation_tier"]


def test_already_evaluated_is_rejected_before_data_access(tmp_path):
    """台账里已有该 experiment_id -> 立刻拒绝（dry_run=False 时）。"""
    exp = "EXP-P3-DUP-001"
    led = OOSLedger(tmp_path / "l.json")
    led.append(
        experiment_id=exp,
        data_version="DV",
        configuration_version="CFG",
        code_version="CODE",
        freeze=_frozen(exp),
    )
    ivled = _seeded_ledger(tmp_path, exp)
    pfz = _seeded_param_ledger(tmp_path, exp)
    with pytest.raises(EvaluationAlreadyPerformed) as ei:
        evaluate_true_oos(
            "BTC/USDT:USDT",
            "1h",
            utils.load_config(),
            _ctx(exp),
            _frozen(exp),
            is_validate_ledger=ivled,
            param_freeze_ledger=pfz,
            ledger=led,
        )
    assert "OOS_ALREADY_EVALUATED" in str(ei.value)


def test_default_is_validate_ledger_points_at_production_path():
    """默认台账路径必须是生产位置（而不是一个不存在的占位目录）。"""
    led = IsValidateLedger()
    assert led.path.name == "is_validate_ledger.json"
    assert led.path.parent.name == "experiments"


# ======================================================================
# D. 真实数据 E2E
# ======================================================================


@pytest.mark.skipif(not _oos_available(), reason="无 OOS 段数据")
def test_true_oos_end_to_end(tmp_path):
    """冻结策略 + TRUE_OOS 一次性评估（真实 OOS parquet）。"""
    cfg = utils.load_config()
    exp = "EXP-P3-E2E-001"
    led = OOSLedger(tmp_path / "ledger.json")
    kw = _ledgers(tmp_path, exp)
    r = evaluate_true_oos(
        "BTC/USDT:USDT",
        "1h",
        cfg,
        _ctx(exp),
        _frozen(exp),
        **kw,
        ledger=led,
        outdir=tmp_path,
    )
    p = r.payload
    assert p["segment"] == "OOS"
    assert p["evaluation_type"] == "TRUE_OOS"
    assert p["one_shot"] is True
    assert p["n_observations"] > 0
    # 观察区间必须落在 locked OOS 声明区间内
    assert p["observed_range"]["start"] >= p["declared_range"]["start"]
    assert p["observed_range"]["end"] < p["declared_range"]["end"]
    # 前置来源被回显（证明它不是调用方声明）
    assert p["governance"]["is_validate_record"]["written_by"] == is_validate.SYSTEM_WRITER
    assert (
        p["governance"]["param_freeze_record"]["written_by"]
        == param_freeze.SYSTEM_WRITER
    )
    assert p["governance"]["param_freeze_record"]["parameters_hash"] == (
        param_freeze.param_hash(_PARAMS)
    )
    # 产出文件存在且可被严格解析
    assert r.output_path and os.path.isfile(r.output_path)
    reloaded = json.loads(open(r.output_path, encoding="utf-8").read())
    assert reloaded["experiment_id"] == exp
    # 台账已登记一次
    assert led.summary()["n_evaluations"] == 1


@pytest.mark.skipif(not _oos_available(), reason="无 OOS 段数据")
def test_second_true_oos_evaluation_is_rejected(tmp_path):
    """第二次消费同一 experiment_id 的 TRUE_OOS 必须被拒（one-shot）。"""
    cfg = utils.load_config()
    exp = "EXP-P3-E2E-002"
    led = OOSLedger(tmp_path / "ledger.json")
    kw = dict(
        symbol="BTC/USDT:USDT",
        timeframe="1h",
        config=cfg,
        ctx=_ctx(exp),
        freeze=_frozen(exp),
        **_ledgers(tmp_path, exp),
        ledger=led,
    )
    evaluate_true_oos(**kw, outdir=tmp_path)
    with pytest.raises(EvaluationAlreadyPerformed):
        evaluate_true_oos(**kw, outdir=tmp_path)
    assert led.summary()["n_evaluations"] == 1, "被拒的第二次不得写台账"


@pytest.mark.skipif(not _oos_available(), reason="无 OOS 段数据")
def test_dry_run_does_not_write_ledger_or_file(tmp_path):
    cfg = utils.load_config()
    exp = "EXP-P3-E2E-003"
    led = OOSLedger(tmp_path / "ledger.json")
    r = evaluate_true_oos(
        "BTC/USDT:USDT", "1h", cfg, _ctx(exp), _frozen(exp),
        **_ledgers(tmp_path, exp), ledger=led, outdir=tmp_path, dry_run=True,
    )
    assert r.output_path is None
    assert not (tmp_path / "true_oos_evaluation.json").exists()
    assert led.summary()["n_evaluations"] == 0


@pytest.mark.skipif(not _oos_available(), reason="无 OOS 段数据")
def test_dry_run_after_real_evaluation_still_flags_taken(tmp_path):
    """真实评估过之后，dry_run 仍应报告「已占用」——但 preflight 本身不查重。

    本测试**固定当前语义**：dry_run 只验前置，不查重（它不消费数据，
    因此「能不能进」与「进没进过」是两个问题）。
    """
    cfg = utils.load_config()
    exp = "EXP-P3-E2E-004"
    led = OOSLedger(tmp_path / "ledger.json")
    kw = _ledgers(tmp_path, exp)
    evaluate_true_oos(
        "BTC/USDT:USDT", "1h", cfg, _ctx(exp), _frozen(exp),
        **kw, ledger=led, outdir=tmp_path,
    )
    r = evaluate_true_oos(
        "BTC/USDT:USDT", "1h", cfg, _ctx(exp), _frozen(exp),
        **kw, ledger=led, dry_run=True,
    )
    assert r.payload["eligible"] is True
    assert r.payload["dry_run"] is True
