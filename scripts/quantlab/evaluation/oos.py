"""P3 TRUE_OOS Single Evaluation —— 冻结策略的**一次性**终局评估（最小可用第一版）。

定义依据：``knowledge/phase2-canonical-protocol.md`` §7（D7 裁定）与 §14：

    ``P3 = TRUE_OOS Single Evaluation``
    TRUE_OOS = one-shot / locked / unseen / out-of-sample evaluation

**P3 不用于**：参数搜索 / 策略修改 / strategy selection / hyperparameter tuning。

本模块把「进入 TRUE_OOS 的九项前置」（§14.1）落成**可执行检查**，并把
「一次且仅一次」落成**台账强制**：

    九项前置（§14.1 —— 本版覆盖其中 6 项有代码可查者，余 3 项显式登记）
      ✅ IS_Train completed        -> 由 ``load_segment_series`` 的 phase 门承担
      ✅ IS_Validate completed     -> **查 `is_validate` 模块的系统写入记录**（IR-10）
      ✅ strategy frozen           -> ``FreezeDeclaration.strategy_frozen``
      ✅ parameters frozen         -> **查 `param_freeze` 模块的系统写入记录**（IR-7）
      ⚠️ evaluation tier declared  -> 本版**不强制**（协议允许未声明 = NOT_PERFORMED）
      ✅ dataset locked            -> ``FreezeDeclaration.data_processing_frozen``
      ✅ code version recorded     -> ``ctx.code_version`` 非空
      ✅ experiment lineage        -> ``FreezeDeclaration.experiment_id`` 非空
      ➕ 其余三项（data_processing/execution_assumptions/transaction_costs/universe
         frozen）一并由 ``FreezeDeclaration.is_complete()`` 强制。

关键设计决策（第一版，**已登记为待改进**）：
  1. **不新造取数路径** —— 直接复用 ``governance.load_segment_series``（G1–G7），
     使 P3 与既有 OOS 门是**同一道门**，而不是第二个旁路。
  2. **不新造台账** —— 复用 ``governance.OOSLedger``（append-only）。
  3. **失败即拒** —— 前置缺失抛 ``FreezeViolation``；重复评估抛
     ``EvaluationAlreadyPerformed``。两者都是显式异常，不返回「部分结果」。
  4. **不读 OOS 也能空跑** —— ``dry_run=True`` 时只验前置、不取数、不写台账，
     使「能不能进 TRUE_OOS」可以**在数据被消费之前**回答。

IR-10 修复（2026-09-24）：``IS_Validate completed`` 不再由调用方自报
------------------------------------------------------------------------
修复前 ``evaluate_true_oos(..., is_validate_completed=True)`` 的布尔形参
允许调用方**直接声明**前置已满足。现在该形参已被**删除**，改为查询
``evaluation.is_validate`` 中由系统写入的完成记录：

    ``is_validate.require_is_validate_completed(experiment_id)``

判定分三步：experiment_id 非空 / 存在完成记录 / 该记录 ``written_by == SYSTEM``。
因此「调用方传 True 但系统从未执行过验证」与「验证完成后状态被撤销/覆写」
都会在这一步被拒（``IsValidateError``），并以 ``FreezeViolation`` 形态对外
（保持 P3 既有的单一 fail-closed 出口）。

IR-7 修复（2026-09-24）：``PARAMETER_FROZEN`` 不再由调用方自报
-----------------------------------------------------------------
与 IR-10 同源的第二例。修复前 ``FreezeDeclaration.parameters_frozen`` 是一个
**调用方自报布尔字段**，等于把「参数已冻结」的判定权交给声明方。现在该项改为
查询 ``evaluation.param_freeze`` 中由系统写入的冻结记录：

    ``param_freeze.require_parameters_frozen(experiment_id)``

判定分三步：experiment_id 非空 / 存在冻结记录 / 该记录 ``written_by == SYSTEM``。
因此「声明 ``parameters_frozen=True`` 但系统从未记录过冻结」与「冻结后参数被改过」
都会被拒。**冻结之后同一 experiment 的参数不得再变** —— 要调参数必须新建
Experiment ID（协议 §14.2）；`param_freeze.assert_parameters_match` 提供
「手上的参数 == 被冻结的那组」的指纹比对。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from quantlab import access, utils

from .contracts import (
    PROTOCOL_EVALUATION_TIERS,
    AnnualizationInfo,
    EvaluationContext,
    EvaluationInput,
    FreezeDeclaration,
    Segment,
    build_input_from_arrays,
    derive_returns_from_equity,
)
from .engine import evaluate_segment
from .governance import (
    FreezeError,
    OOSLedger,
    ResearchPhase,
    basket_reference_close,
    load_segment_basket,
    load_segment_series,
    normalize_symbols as governance_normalize_symbols,
)
from .is_validate import (
    IsValidateError,
    IsValidateLedger,
    require_is_validate_completed,
)
from .metrics import PHASE1_METRICS, SUPPORTING_METRICS
from .param_freeze import (
    ParamFreezeError,
    ParamFreezeLedger,
    require_parameters_frozen,
)
from .risk import P2_VERSION, aggregate_risk, risk_verdict
from .schema import EVALUATION_SCHEMA_VERSION, dumps_strict
from .status import MetricStatus, ReasonCode

__all__ = [
    "OOS_EVALUATION_VERSION",
    "TRUE_OOS_SEGMENT",
    "FreezeViolation",
    "EvaluationAlreadyPerformed",
    "OOSEvaluationResult",
    "OOSChecklist",
    "evaluate_true_oos",
]

#: P3 模块版本。
#: ``0.1.1``（2026-09-25）：P11-D1 修复 —— 注入 equity 时 returns 由其反推
#: （``derive_returns_from_equity``），不再固定为标的买入并持有。
#: **patch 级变更**：不改判定规则、不改指标数学、不改协议，仅修断链。
OOS_EVALUATION_VERSION: str = "P3-OOS-0.2.0"

#: TRUE_OOS 的物理来源段（协议 §4.5：locked OOS）。
TRUE_OOS_SEGMENT: str = Segment.OOS

#: 产出文件名（写入调用方给定目录）。
_RESULT_FILENAME = "true_oos_evaluation.json"


class FreezeViolation(PermissionError):
    """进入 TRUE_OOS 的前置不满足（§14.1）。**fail-closed**。"""


class EvaluationAlreadyPerformed(FreezeError):
    """同一 ``experiment_id`` 已消费过 TRUE_OOS（§7.1 one-shot）。

    继承 ``governance.FreezeError``，使既有的 ``except FreezeError`` 也能捕获。
    """


@dataclass(frozen=True)
class OOSChecklist:
    """§14.1 九项前置的逐项检查记录。"""

    items: dict[str, bool]
    details: dict[str, str] = field(default_factory=dict)

    @property
    def failed(self) -> list[str]:
        return sorted(k for k, v in self.items.items() if not v)

    @property
    def ok(self) -> bool:
        return not self.failed

    def to_dict(self) -> dict[str, Any]:
        return {
            "items": dict(self.items),
            "details": dict(self.details),
            "failed": self.failed,
            "passed": self.ok,
        }


@dataclass
class OOSEvaluationResult:
    """TRUE_OOS 评估结果（**自包含**，可直接写盘）。"""

    payload: dict[str, Any]
    output_path: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return dict(self.payload)


def _build_checklist(
    ctx: EvaluationContext,
    freeze: FreezeDeclaration | None,
    *,
    is_validate_ledger: IsValidateLedger | None = None,
    param_freeze_ledger: ParamFreezeLedger | None = None,
) -> OOSChecklist:
    """§14.1 九项前置的逐项检查。**只读、不抛**。

    ``is_validate_completed`` 一项**不再**来自形参：它由
    ``is_validate.require_is_validate_completed`` 判定（IR-10）。
    ``parameters_frozen`` 一项同样**不再**来自 ``FreezeDeclaration``：它由
    ``param_freeze.require_parameters_frozen`` 判定（IR-7）。
    两处判定都会抛异常，这里捕获并把失败原因写进 ``details``，
    使「九项前置的完整清单」在预检阶段仍可一次看全，而不是在第一个失败点中断。
    """
    items: dict[str, bool] = {}
    details: dict[str, str] = {}

    fz = freeze.to_dict() if freeze is not None else {}
    missing = fz.get("missing")

    items["strategy_frozen"] = bool(fz.get("strategy_frozen"))
    details["strategy_frozen"] = "FreezeDeclaration.strategy_frozen"
    items["data_processing_frozen"] = bool(fz.get("data_processing_frozen"))
    items["execution_assumptions_frozen"] = bool(fz.get("execution_assumptions_frozen"))
    items["transaction_costs_frozen"] = bool(fz.get("transaction_costs_frozen"))
    items["universe_frozen"] = bool(fz.get("universe_frozen"))
    details["freeze_declaration_complete"] = (
        "FreezeDeclaration.is_complete()" if fz.get("complete") else f"缺失项={missing}"
    )
    items["freeze_declaration_complete"] = bool(fz.get("complete"))

    # ---- 归属 experiment_id（IR-10 与 IR-7 共用） ----
    exp_id = (
        str(getattr(ctx, "experiment_id", "") or "").strip()
        or str(fz.get("experiment_id", "") or "").strip()
    )

    # ---- IS_Validate completed：**系统写入记录**，不是调用方声明（IR-10） ----
    try:
        rec = require_is_validate_completed(exp_id, ledger=is_validate_ledger)
    except IsValidateError as exc:
        items["is_validate_completed"] = False
        details["is_validate_completed"] = f"系统记录检查失败：{exc}"
    else:
        items["is_validate_completed"] = True
        details["is_validate_completed"] = (
            "系统写入记录（IR-10）："
            f"written_by={rec.get('written_by')!r} executed_at={rec.get('executed_at')}"
        )

    # ---- parameters frozen：**系统写入记录**，不是调用方声明（IR-7） ----
    # 注意：`FreezeDeclaration.parameters_frozen` 字段仍在（协议 §2.2 字段兼容），
    # 但它**不再是判据** —— 判据是 param_freeze 台账里的系统写入记录。
    try:
        pfz = require_parameters_frozen(exp_id, ledger=param_freeze_ledger)
    except ParamFreezeError as exc:
        items["parameters_frozen"] = False
        details["parameters_frozen"] = f"系统冻结记录检查失败：{exc}"
    else:
        items["parameters_frozen"] = True
        details["parameters_frozen"] = (
            "系统写入冻结记录（IR-7）："
            f"written_by={pfz.get('written_by')!r} frozen_at={pfz.get('frozen_at')} "
            f"parameters_hash={str(pfz.get('parameters_hash',''))[:12]}…"
        )

    items["code_version_recorded"] = bool(str(getattr(ctx, "code_version", "") or "").strip())
    details["code_version_recorded"] = f"ctx.code_version={ctx.code_version!r}"

    items["experiment_lineage_recorded"] = bool(
        str(getattr(ctx, "experiment_id", "") or "").strip()
        or bool(str(fz.get("experiment_id", "") or "").strip())
    )
    details["experiment_lineage_recorded"] = "ctx.experiment_id 或 freeze.experiment_id 非空"

    # ⚠️ evaluation_tier **不**进入 items —— 协议允许「未声明 = NOT_PERFORMED」，
    # 把它当作硬前置会把合法的未声明状态误判为违规。改为记录在 details。
    details["evaluation_tier"] = (
        f"declared={ctx.evaluation_tier!r}"
        if ctx.evaluation_tier
        else "未声明（NOT_PERFORMED；协议允许，非阻塞）"
    )

    return OOSChecklist(items=items, details=details)


def evaluate_true_oos(
    symbol: "str | list[str] | tuple[str, ...]",
    timeframe: str,
    config: dict[str, Any],
    ctx: EvaluationContext,
    freeze: FreezeDeclaration | None,
    *,
    is_validate_ledger: IsValidateLedger | None = None,
    param_freeze_ledger: ParamFreezeLedger | None = None,
    ledger: OOSLedger | None = None,
    outdir: str | Path | None = None,
    split_path: str | None = None,
    metric_set: tuple[str, ...] = PHASE1_METRICS + SUPPORTING_METRICS,
    include_risk_layer: bool = True,
    dry_run: bool = False,
    starting_capital: float | None = None,
    equity: "pd.Series | None" = None,
) -> OOSEvaluationResult:
    """**TRUE_OOS 一次性终局评估**（P3 主入口）。

    参数
    ----
    symbol : str | list[str] | tuple[str, ...]
        **单标的**传字符串（既有行为）。
        **一篮子标的**传列表/元组（横截面，2026-09-25 新增）。多标的时：
          - 逐个标的过**同一道** ``load_segment_series`` 门（不引入旁路）；
          - 强制所有标的观测段**索引逐位一致**（不同栅格直接拒，不取交集）；
          - ``equity is None``（代理路径）时，参考序列 = **等权归一化**组合；
          - 真实横截面策略仍应注入由多空组合坍缩出的 ``equity``
            （``metrics.py``/``contracts.py`` 与标的数无关，坍缩在调用方完成）。
    is_validate_ledger : IsValidateLedger | None
        IS_Validate 完成记录的台账。``None`` 时使用默认路径
        ``experiments/is_validate_ledger.json``。**没有**对应的布尔形参 ——
        §14.1 第 2 项前置只能由系统写入的记录满足（IR-10）。
    param_freeze_ledger : ParamFreezeLedger | None
        参数冻结记录的台账。``None`` 时使用默认路径
        ``experiments/param_freeze_ledger.json``。**没有**对应的布尔形参，
        且 ``FreezeDeclaration.parameters_frozen`` **不再**是判据 ——
        §14.1 第 4 项前置只能由系统写入的冻结记录满足（IR-7）。
    ledger : OOSLedger | None
        评估台账。给出时：评估前查重（已评估 -> ``EvaluationAlreadyPerformed``），
        评估成功**之后**登记（G7）。``None`` 则不查重也不登记。
    outdir : str | Path | None
        给出时把结果 JSON 写盘（``true_oos_evaluation.json``）。
    dry_run : bool
        ``True`` 时**只验前置**：不取数、不评估、不写台账、不写盘。
        用于回答「现在能不能进 TRUE_OOS」而不消费任何 OOS 数据。
    equity : pd.Series | None
        真实策略的权益曲线（可选）。给出时**必须**与 OOS 观测段索引逐位一致 ——
        这是「策略在场内跟随价格、不在场内持平」的真实权益路径，满足
        「TRUE_OOS 结果必须建立在真实权益上」的要求。
        ``None``（默认）时退回**代理权益**（``close/close[0]*capital``，买入并持有
        占位策略），保持既有行为不变。

    异常
    ----
    FreezeViolation
        九项前置任一不满足（``dry_run`` 下同样抛 —— 这正是它的用途）；
        或 ``equity`` 索引与观测段不一致。
    EvaluationAlreadyPerformed
        台账显示该 ``experiment_id`` 已评估过 TRUE_OOS。
    """
    checklist = _build_checklist(
        ctx,
        freeze,
        is_validate_ledger=is_validate_ledger,
        param_freeze_ledger=param_freeze_ledger,
    )

    if not checklist.ok:
        raise FreezeViolation(
            f"{ReasonCode.FREEZE_DECLARATION_REQUIRED.value}: "
            f"进入 TRUE_OOS 的前置未满足 -> {checklist.failed}；"
            f"明细={json.dumps(checklist.details, ensure_ascii=False)}"
        )

    exp_id = (ctx.experiment_id or "").strip() or str(freeze.experiment_id).strip()
    symbols = _normalize_symbols(symbol)

    if dry_run:
        return OOSEvaluationResult(
            payload={
                "p3_version": OOS_EVALUATION_VERSION,
                "segment": TRUE_OOS_SEGMENT,
                "experiment_id": exp_id,
                "symbols": symbols if len(symbols) > 1 else None,
                "dry_run": True,
                "checklist": checklist.to_dict(),
                "eligible": True,
                "note": "preflight only —— 未取数、未评估、未写台账、未写盘",
            }
        )

    # ---- 查重（在取数**之前**，避免无谓消费） ----
    if ledger is not None:
        already, detail = ledger.has_evaluated(exp_id)
        if already:
            raise EvaluationAlreadyPerformed(
                f"{ReasonCode.OOS_ALREADY_EVALUATED.value}: experiment_id={exp_id!r} "
                f"已评估过 TRUE_OOS（{detail}）。须新建 Experiment ID（协议 §7.3 / §14.2）。"
            )

    # ---- 取数（复用既有唯一受门控入口 G1–G7） ----
    # 单标的走既有路径（逐位不变）；多标的走 load_segment_basket（同一道门）。
    if len(symbols) == 1:
        close, declared = load_segment_series(
            symbols[0],
            timeframe,
            config,
            TRUE_OOS_SEGMENT,
            phase=ResearchPhase.FROZEN_EVALUATION,
            freeze=freeze,
            split_path=split_path,
            ledger=None,  # 台账由本函数在**评估成功后**写，避免「取数失败也留痕」
        )
        basket: dict[str, "pd.Series"] | None = None
    else:
        basket, declared = load_segment_basket(
            symbols,
            timeframe,
            config,
            TRUE_OOS_SEGMENT,
            phase=ResearchPhase.FROZEN_EVALUATION,
            freeze=freeze,
            split_path=split_path,
            ledger=None,
        )
        # 代理路径参考序列 = 等权归一化组合（真实策略应注入 equity）
        close = basket_reference_close(basket, symbols)

    cap = float(starting_capital) if starting_capital is not None else _DEFAULT_CAPITAL
    if not (cap > 0.0):
        raise FreezeViolation(
            f"{ReasonCode.MISSING_STARTING_CAPITAL.value}: "
            f"starting_capital 必须 > 0（收到 {starting_capital!r}）"
        )
    equity_injected = equity is not None
    equity = _resolve_equity(equity, close, cap, segment=TRUE_OOS_SEGMENT)
    # P11-D1 修复（2026-09-25）：returns 必须与**实际注入的 equity** 同源。
    # 修复前此处写死 ``close.pct_change()`` ⇒ 消耗 returns 的风险调整类指标
    # （sharpe/sortino/volatility/矩族）描述的是标的买入并持有，而非该策略。
    returns = derive_returns_from_equity(equity, close)
    inp = build_input_from_arrays(
        equity=equity,
        returns=returns,
        starting_capital=cap,
        segment=TRUE_OOS_SEGMENT,
        declared_range=declared,
        timeframe=timeframe,
    )

    seg = evaluate_segment(inp, ctx, metric_set)

    # ---- P2 风险层（可关） ----
    risk_block: dict[str, Any] | None = None
    if include_risk_layer:
        risk_block = aggregate_risk(inp, seg.get("metrics") or {})
        risk_block["verdict_block"] = risk_verdict(risk_block)

    payload: dict[str, Any] = {
        "p3_version": OOS_EVALUATION_VERSION,
        "evaluation_schema_version": EVALUATION_SCHEMA_VERSION,
        "generated_at": utils.utc_now_iso(),
        "segment": TRUE_OOS_SEGMENT,
        "evaluation_type": "TRUE_OOS",
        "one_shot": True,
        "experiment_id": exp_id,
        "symbol": symbols[0] if len(symbols) == 1 else None,
        "symbols": symbols if len(symbols) > 1 else None,
        "basket_size": len(symbols),
        "checklist": checklist.to_dict(),
        "context": ctx.to_dict(),
        "freeze": freeze.to_dict() if freeze is not None else None,
        "declared_range": declared.to_dict(),
        "observed_range": {
            "start": close.index[0].isoformat() if len(close) else None,
            "end": close.index[-1].isoformat() if len(close) else None,
        },
        "n_observations": int(len(close)),
        "evaluation": seg,
        "risk": risk_block,
        "p2_version": P2_VERSION if include_risk_layer else None,
        "governance": {
            "phase": ResearchPhase.FROZEN_EVALUATION,
            "gate": (
                "governance.load_segment_series (G1–G7)"
                if len(symbols) == 1
                else "governance.load_segment_basket -> load_segment_series (G1–G7, same gate)"
            ),
            "ledger": ledger.summary() if ledger is not None else None,
            "is_validate_record": _is_validate_record_view(exp_id, is_validate_ledger),
            "param_freeze_record": _param_freeze_record_view(exp_id, param_freeze_ledger),
        },
        "notes": [
            "P3 第一版：TRUE_OOS 一次性评估，产出即终局记录。",
            "is_validate_completed 取自 is_validate 模块的**系统写入记录**"
            "（IR-10 已修复；不接受调用方自报布尔值）。",
            "parameters_frozen 取自 param_freeze 模块的**系统写入冻结记录**"
            "（IR-7 已修复；FreezeDeclaration.parameters_frozen 不再是判据）。",
            "任何 TRUE_OOS 之后的策略修改都必须新建 Experiment Node（协议 §14.2）。",
        ],
    }
    if basket is not None:
        payload["basket_reference"] = "equal_weight_normalized_composite"
        payload["basket_symbols"] = list(basket.keys())
        if equity_injected:
            payload["notes"].append(
                "多标的：参与评估的 equity 由调用方注入（多空组合坍缩），"
                "basket_reference_close 仅用于 equity=None 的代理路径。"
            )
        else:
            payload["notes"].append(
                "多标的：equity=None ⇒ 使用 basket_reference_close（等权归一化组合）"
                "作为代理权益，**不是**任何真实策略绩效。"
            )

    output_path: str | None = None
    if outdir is not None:
        d = Path(outdir)
        d.mkdir(parents=True, exist_ok=True)
        p = d / _RESULT_FILENAME
        # 协议 §21ter：TRUE_OOS 结果文件是**受保护**路径（locked OOS 相关）。
        # 一次评估只写一次（one-shot 语义）⇒ AUTHORIZED_CURRENT_ROUND（须登记佐证）。
        from .. import frozen_preflight as _fp

        _fp.assert_writable(p, intent="AUTHORIZED_CURRENT_ROUND")
        # 复用项目严格序列化（含 Timestamp 归一 + allow_nan=False 第二道防线）。
        p.write_text(dumps_strict(payload, indent=2) + "\n", encoding="utf-8")
        output_path = str(p)

    # ---- 评估成功后才登记台账（G7 语义：留痕针对「已发生的评估」） ----
    if ledger is not None and freeze is not None:
        ledger.append(
            experiment_id=exp_id,
            data_version=str(getattr(ctx, "data_version", "") or "UNSPECIFIED"),
            configuration_version=str(getattr(ctx, "configuration_version", "") or "UNSPECIFIED"),
            code_version=str(getattr(ctx, "code_version", "") or "UNSPECIFIED"),
            freeze=freeze,
            result_hash=utils.sha256_text(dumps_strict(payload)),
        )
        payload["governance"]["ledger"] = ledger.summary()

    return OOSEvaluationResult(payload=payload, output_path=output_path)


#: 未提供 ``starting_capital`` 时的显式默认（**不**从 equity[0] 反推）。
_DEFAULT_CAPITAL: float = 10000.0


def _normalize_symbols(symbol: "str | list[str] | tuple[str, ...]") -> list[str]:
    """规范化标的形参 -> 非空列表（委托 ``governance.normalize_symbols``）。

    保留本模块的薄封装，是为了让类型非法/空篮子在本入口以 ``FreezeViolation``
    （P3 的单一 fail-closed 出口）抛出，而不是裸 ``EvaluationInputError``。
    """
    try:
        return governance_normalize_symbols(symbol)
    except ValueError as exc:  # EvaluationInputError 的父类
        raise FreezeViolation(
            f"{ReasonCode.FREEZE_DECLARATION_REQUIRED.value}: {exc}"
        ) from exc


def _is_validate_record_view(
    experiment_id: str, ledger: IsValidateLedger | None
) -> dict[str, Any] | None:
    """把 IS_Validate 完成记录回显进 P3 产出（证明前置来自记录而非声明）。

    只读、不抛：此处 checklist 已通过，取不到记录属异常情况，
    返回 ``None`` 让产出如实反映「记录不可见」，而不是补造一个。
    """
    try:
        return require_is_validate_completed(experiment_id, ledger=ledger)
    except IsValidateError:
        return None


def _param_freeze_record_view(
    experiment_id: str, ledger: ParamFreezeLedger | None
) -> dict[str, Any] | None:
    """把参数冻结记录回显进 P3 产出（证明前置来自系统写入而非声明）。

    只读、不抛；语义同 ``_is_validate_record_view``（IR-7）。
    """
    try:
        return require_parameters_frozen(experiment_id, ledger=ledger)
    except ParamFreezeError:
        return None


def _equity_from_close(close, capital: float):
    """由 close 序列构造**归一化权益曲线**（close/close[0] * capital）。

    ⚠️ 这是**代理权益**，不是真实回测权益 —— 因为 P3 第一版不跑回测，
    直接把「买入并持有 close」当作占位策略的权益路径。

    真实策略接入时调用方传入真实 ``equity``（见 :func:`_resolve_equity`）；
    那时本函数**不被调用**。
    """
    import pandas as pd

    s = pd.Series(close, dtype="float64")
    if len(s) == 0:
        return s
    base = float(s.iloc[0])
    if base == 0.0 or base != base:
        return s
    return (s / base) * float(capital)


def _resolve_equity(equity, close, capital: float, *, segment: str):
    """选择真实权益或代理权益（真实策略接入路径，2026-09-25）。

    - ``equity is None`` → **保持既有行为**：代理权益 ``_equity_from_close``。
    - ``equity`` 给出 → **索引逐位一致性**校验后返回；不一致即 ``FreezeViolation``。
      强校验的理由：权益与观测段错位会**静默**产出错误指标，而在一次性终局
      评估里不存在「下次再修」的机会。
    """
    if equity is None:
        return _equity_from_close(close, capital)

    import pandas as pd

    s = pd.Series(equity, dtype="float64")
    if len(s) != len(close) or not s.index.equals(close.index):
        raise FreezeViolation(
            f"{ReasonCode.FREEZE_DECLARATION_REQUIRED.value}: 传入的 equity 与 "
            f"{segment} 观测段不一致（len(equity)={len(s)} vs len(close)={len(close)}；"
            "索引须逐位相同）。拒绝在对齐不确定的情况下产出评估结果。"
        )
    return s
