"""IS_Validate Execution —— IS_Validate 阶段的**系统写入**完成状态（IR-10 修复）。

背景（协议 §5.5 / §19.1 `IR-10`）
----------------------------------
修复前，`IS_Validate` 的「已完成」是**调用方自报的一个布尔值**：

    evaluate_true_oos(..., is_validate_completed=True)

这有三个问题：

  1. **可声明的状态不是状态** —— 调用方传 `True` 只表达「我认为它完成了」，
     没有任何证据表明系统真的跑过 validation；
  2. **不可逆性无从谈起** —— 布尔值可以随便传 `False` 再传 `True`，
     等于把「已冻结的验证窗口」反复重新打开（协议 §5.2 第 5 条明令禁止
     「反复读取形成隐性 selection loop」）；
  3. **没有留痕** —— 无法回答「这个 experiment 到底有没有做过 IS_Validate」。

本模块把该状态改为**系统写入的 append-only 记录**：

    run_is_validate(...)      -> 系统**真正执行**一次 IS_Validate 并写记录
    is_validate_record(...)   -> 只读查询（无记录 / 记录被撤销 -> None）
    require_is_validate_completed(...) -> fail-closed 前置检查（供 P3 使用）

三条不变式
----------
  A. **只有 `run_is_validate()` 能产生「完成」** —— 记录里带
     ``written_by = SYSTEM_WRITER``；任何外部传入的「声明」都不会被当成记录
     （`require_is_validate_completed` 只看电子记录，不接布尔参数）。
  B. **不可逆** —— 记录写入后**不得**被删除或改回未完成。
     `revoke()` 不复用「删除」语义，而是**追加**一条撤销记录；撤销后
     `is_validate_record()` 返回 `None`（= 未完成），且**再次 `run_is_validate`
     会被拒绝**（`IS_VALIDATE_ALREADY_CLOSED`），从而无法通过「撤销 + 重跑」
     重新开放验证窗口。
  C. **同一 experiment 只允许一次** —— `run_is_validate` 对已有完成记录的
     experiment 直接拒绝（无论是否曾被撤销）。

`IS_VALIDATE_PASSED`（本版 0.2.0 加入；0.3.0 收紧写入口）
--------------------------------------
`IS_VALIDATE_COMPLETED` 回答「跑没跑过」，`IS_VALIDATE_PASSED` 回答
「跑得完不完整」。后者是**纯流程完整性**判定（协议 §5.4），三个条件：

  P1. 未中途报错（``evaluation_status`` 不在失败集合内）；
  P2. 未跳过应覆盖的数据段（观测区间覆盖声明区间）；
  P3. 未跳数据（``n_observations`` == 声明段应有 bar 数）。

**不含任何性能/指标阈值** —— 它是 sanity check，不是 selection filter。
策略表现再差，只要流程走完了就是 `PASSED`；流程没走完即使收益为正也是
`NOT_PASSED`。这一点与其局限由 ``IS_VALIDATE_PASSED_DEFINITION`` /
``IS_VALIDATE_PASSED_LIMITATIONS`` 两个常量和协议 §5.4 明文固定；
将来若要加性能门槛，必须**新的裁定**（不得悄悄并入本条判定）。

0.3.0 的收紧（``append_completion.passed`` 必填）：默认值 `False` 会让
「忘记传」与「明确判为不通过」在台账里不可区分 —— 那等于把一次程序疏漏
伪装成一次判定结论。漏传现在直接 `TypeError`（fail-fast），不写记录。

复用既有机制（不新造）
----------------------
  - 取数走 ``governance.load_segment_series(..., Segment.IS_VALIDATE, phase=RESEARCH)``
    —— 与 P3 走 OOS 是**同一道门**（G1–G7），不新建取数旁路；
  - 指标由 ``engine.evaluate_segment`` 产出 —— 与 P1/P2/P3 同一评估引擎；
  - 台账是 append-only JSON —— 形态与 ``governance.OOSLedger`` 同源。

诚实声明
--------
与 ``governance`` 模块一致：本机制是**审计闸门**，不是防篡改机制。
拥有文件写权限者仍可绕过。协议 §16 的实质要求是**可审计**，不是**不可绕过**。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from quantlab import utils

from .contracts import (
    PROTOCOL_EVALUATION_TIERS,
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
    ResearchPhase,
    basket_reference_close,
    load_segment_basket,
    load_segment_series,
    normalize_symbols,
)
from .metrics import PHASE1_METRICS, SUPPORTING_METRICS
from .schema import EVALUATION_SCHEMA_VERSION, dumps_strict
from .status import MetricStatus, ReasonCode

__all__ = [
    "IS_VALIDATE_VERSION",
    "IS_VALIDATE_SEGMENT",
    "SYSTEM_WRITER",
    "IS_VALIDATE_LEDGER_FILENAME",
    "IS_VALIDATE_ALREADY_CLOSED",
    "IS_VALIDATE_RECORD_KIND",
    "IS_VALIDATE_REVOCATION_KIND",
    "IS_VALIDATE_PASSED_DEFINITION",
    "IS_VALIDATE_PASSED_LIMITATIONS",
    "IsValidateError",
    "IsValidateAlreadyClosed",
    "IsValidateLedger",
    "IsValidateResult",
    "run_is_validate",
    "is_validate_record",
    "is_validate_completed",
    "require_is_validate_completed",
    "is_validate_passed",
    "is_validate_passed_record",
    "require_is_validate_passed",
]

#: 模块版本（IS_VALIDATE_PASSED 于 0.2.0 加入；判据为**纯流程完整性**，无阈值）。
#: 0.3.0：`append_completion.passed` 由默认 `False` 改为**必填**（UD-8；漏传 -> TypeError）。
#: IS_Validate 模块版本。
#: ``0.3.1``（2026-09-25）：P11-D1 修复 —— 与 P3 同源，注入 equity 时 returns
#: 由其反推。**patch 级**：不改判定（``IS_VALIDATE_PASSED`` 仍是纯流程完整性，
#: 不含任何指标数值）⇒ 本修复**不影响** ``passed`` 判定。
IS_VALIDATE_VERSION: str = "ISV-0.4.0"

#: IS_Validate 的物理来源段（协议 §5.1）。
IS_VALIDATE_SEGMENT: str = Segment.IS_VALIDATE

#: 默认台账路径（相对项目根）。
IS_VALIDATE_LEDGER_FILENAME: str = "experiments/is_validate_ledger.json"

#: 记录中 `written_by` 的**唯一合法值** —— 证明记录由系统写入。
#:
#: 「系统写入」在这里的**可判定形式** = ``written_by == SYSTEM_WRITER``；
#: 该值只在本模块内部写入，``run_is_validate`` 不接受调用方覆盖它。
SYSTEM_WRITER: str = "SYSTEM"

#: 记录种类。撤销事实以**追加**方式表达，不删除已有记录（append-only）。
IS_VALIDATE_RECORD_KIND: str = "IS_VALIDATE_COMPLETED"
IS_VALIDATE_REVOCATION_KIND: str = "IS_VALIDATE_REVOKED"

#: 该 experiment 的 IS_Validate 闭环已关闭、不可重开。
IS_VALIDATE_ALREADY_CLOSED: str = "IS_VALIDATE_ALREADY_CLOSED"

#: `IS_VALIDATE_PASSED` 的**正式定义**（协议 §5.4 的通过判据，纯流程完整性）。
#:
#: 这是**可机器验证**的三个条件，**不含任何性能/指标阈值**：
#:   P1. 执行未中途报错 —— 完成记录的 ``evaluation_status`` 不是失败状态；
#:   P2. 覆盖应覆盖的数据段 —— 观测首 bar 不晚于声明起点、末 bar 不早于声明
#:       区间的最后一个 bar；
#:   P3. 未跳过数据 —— ``n_observations`` 与声明段应有的 bar 数一致。
#:
#: **它不是 selection filter。** 策略表现再差，只要流程走完了就是 `PASSED`；
#: 反过来，流程没走完即使收益为正也是 `NOT_PASSED`。若将来要加**性能门槛**，
#: 必须**新的裁定**，不得悄悄并进这条判定（见 ``IS_VALIDATE_PASSED_LIMITATIONS``）。
IS_VALIDATE_PASSED_DEFINITION: str = (
    "IS_Validate 阶段被完整执行、未中途报错、未跳过应覆盖的数据段 -> PASSED。"
    "纯流程完整性检查，不含任何性能/指标阈值。"
)

#: `IS_VALIDATE_PASSED` 的**局限声明**（必须与判据一同呈现，防止被误读为质量结论）。
IS_VALIDATE_PASSED_LIMITATIONS: str = (
    "PASSED 只代表 IS_Validate 流程被完整执行过，**不代表策略质量**。"
    "它不评估收益、Sharpe、回撤或任何阈值；表现再差的策略在流程完整时同样 PASSED。"
    "未来若需引入性能门槛，必须经**新的协议裁定**并作为**独立判据**加入，"
    "不得并入本判定（否则等于在无裁定的情况下改变进入 TRUE_OOS 的门槛）。"
    "本判据是 sanity check，不是 selection filter。"
)

_PROJECT_ROOT = Path(__file__).resolve().parents[3]

#: `load_segment_series` 的 research 相位**显式**值（本模块只可能在 RESEARCH 读）。
_RESEARCH = ResearchPhase.RESEARCH


class IsValidateError(RuntimeError):
    """IS_Validate 系统执行的状态机违规。**fail-closed**。"""


class IsValidateAlreadyClosed(IsValidateError):
    """同一 experiment 的 IS_Validate 已闭环，**不得**重开。

    出现条件：该 experiment 已有完成记录（无论是否被撤销）时再次调用
    ``run_is_validate``。这挡住了「先撤销、再重跑」的变相重开路径（不变式 B）。
    """


# ======================================================================
# 台账（append-only）
# ======================================================================


class IsValidateLedger:
    """IS_Validate 系统执行台账。**append-only**。

    默认路径 ``experiments/is_validate_ledger.json``。
    每条记录含 ``written_by`` —— 这是 P3 前置检查用来判定
    「状态由系统写入而非外部声明」的字段。

    与 ``governance.OOSLedger`` 同样刻意不做防篡改，只做「留下痕迹」。
    """

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = (
            Path(path)
            if path
            else (_PROJECT_ROOT / "experiments" / "is_validate_ledger.json")
        )

    # ---------------------------------------------------------------- IO

    def load(self) -> dict[str, Any]:
        if not self.path.is_file():
            return {"is_validate_records": []}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return {"is_validate_records": []}
            if not isinstance(data.get("is_validate_records"), list):
                return {"is_validate_records": []}
            return data
        except Exception:
            return {"is_validate_records": []}

    def _write(self, data: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # 协议 §21ter：append-only 台账为受保护路径；追加属声明性写入。
        from .. import frozen_preflight as _fp

        _fp.assert_writable(self.path, intent="AUTHORIZED_CURRENT_ROUND")
        self.path.write_text(
            json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
            encoding="utf-8",
        )

    # ------------------------------------------------------------ 查询

    def records(self, experiment_id: str) -> list[dict[str, Any]]:
        """该 experiment 的**全部**记录（含撤销），按写入顺序。"""
        return [
            r
            for r in self.load().get("is_validate_records", [])
            if r.get("experiment_id") == experiment_id
        ]

    def completion_record(self, experiment_id: str) -> dict[str, Any] | None:
        """有效完成记录。**已被撤销 -> None**（撤销是追加事实，不是删除）。"""
        revoked = False
        latest_completion: dict[str, Any] | None = None
        for rec in self.records(experiment_id):
            kind = rec.get("record_kind")
            if kind == IS_VALIDATE_REVOCATION_KIND:
                revoked = True
            elif kind == IS_VALIDATE_RECORD_KIND:
                # 记录已存在就不能被撤销（不变式 B 的写侧守卫）。
                # 若台账被手工篡改成「完成后撤销」，这里**不**把它当成有效完成。
                latest_completion = rec
                revoked = False
        if revoked:
            return None
        return latest_completion

    def is_closed(self, experiment_id: str) -> bool:
        """该 experiment 的 IS_Validate **是否已闭环**（完成过，无论是否撤销）。

        这是 ``run_is_validate`` 的拒绝条件：闭环后不可重跑。
        """
        return any(
            r.get("record_kind") == IS_VALIDATE_RECORD_KIND
            for r in self.records(experiment_id)
        )

    def has_revocation(self, experiment_id: str) -> bool:
        return any(
            r.get("record_kind") == IS_VALIDATE_REVOCATION_KIND
            for r in self.records(experiment_id)
        )

    # ------------------------------------------------------------ 写入

    def _append_record(self, rec: dict[str, Any]) -> dict[str, Any]:
        data = self.load()
        data.setdefault("is_validate_records", []).append(rec)
        self._write(data)
        return rec

    def append_completion(
        self,
        *,
        experiment_id: str,
        data_version: str,
        configuration_version: str,
        code_version: str,
        segment_range: dict[str, str],
        observed_range: dict[str, str | None],
        n_observations: int,
        evaluation_status: str,
        passed: bool,
        result_hash: str | None = None,
        passed_reasons: list[str] | None = None,
    ) -> dict[str, Any]:
        """写入「系统已执行 IS_Validate」记录。

        ``written_by`` **硬编码**为 ``SYSTEM_WRITER`` —— 本方法没有对应形参，
        因此调用方**无法**通过传参伪造系统身份。

        ``passed`` / ``passed_reasons`` 由 ``run_is_validate`` 依**纯流程完整性**
        判据算出后写入（见 ``IS_VALIDATE_PASSED_DEFINITION``）。

        ⚠️ **``passed`` 是必填的关键字参数**（UD-8 小修，2026-09-24）：
        本方法**没有**默认值。此前默认 ``False``（fail-closed）看似安全，但它的
        实际后果是**调用方漏传时静默记为未通过** —— 一个「不传就等于不通过」的
        默认值，会让「忘记传」与「明确判定为不通过」在台账里**不可区分**，
        从而把一次程序疏漏伪装成一次判定结论。改为必填后，漏传直接
        ``TypeError``（fail-fast），不会写入任何记录。

        判定结果**不得**由调用方自由填写语义：本方法仍是低层写入口，
        ``passed`` 的含义由 ``IS_VALIDATE_PASSED_DEFINITION`` 固定；生产路径
        请用 ``run_is_validate``（它自己调用 ``_judge_is_validate_passed``）。
        """
        return self._append_record(
            {
                "record_kind": IS_VALIDATE_RECORD_KIND,
                "experiment_id": experiment_id,
                "segment": IS_VALIDATE_SEGMENT,
                "executed_at": utils.utc_now_iso(),
                "written_by": SYSTEM_WRITER,
                "is_validate_version": IS_VALIDATE_VERSION,
                "data_version": data_version,
                "configuration_version": configuration_version,
                "code_version": code_version,
                "declared_range": dict(segment_range),
                "observed_range": dict(observed_range),
                "n_observations": int(n_observations),
                "evaluation_status": evaluation_status,
                "result_hash": result_hash,
                "passed": bool(passed),
                "passed_reasons": list(passed_reasons or []),
                "passed_definition": IS_VALIDATE_PASSED_DEFINITION,
                "status": MetricStatus.COMPLETED.value,
            }
        )

    def append_revocation(
        self,
        *,
        experiment_id: str,
        reason: str,
        revoked_by: str = SYSTEM_WRITER,
        invalidates_window: bool = False,
    ) -> dict[str, Any]:
        """**追加**一条撤销记录（不删除既有记录）。

        语义要点（不变式 B）：
          - 撤销**不会**重新打开验证窗口。把 ``invalidates_window=True`` 记录在案，
            是为了让「这次撤销意味着该窗口的验证结果作废」可被审计；
            但**无论该值为何**，``run_is_validate`` 都不会再接受同一 experiment
            （``is_closed`` 只看是否完成过）。这是刻意的：允许「撤销后重跑」
            就等于允许把已冻结窗口反复重新开放。
        """
        return self._append_record(
            {
                "record_kind": IS_VALIDATE_REVOCATION_KIND,
                "experiment_id": experiment_id,
                "segment": IS_VALIDATE_SEGMENT,
                "revoked_at": utils.utc_now_iso(),
                "written_by": str(revoked_by),
                "reason": str(reason),
                "invalidates_window": bool(invalidates_window),
                "is_validate_version": IS_VALIDATE_VERSION,
            }
        )

    def summary(self) -> dict[str, Any]:
        recs = self.load().get("is_validate_records", [])
        completed = [
            r.get("experiment_id")
            for r in recs
            if r.get("record_kind") == IS_VALIDATE_RECORD_KIND
        ]
        return {
            "path": str(self.path),
            "exists": self.path.is_file(),
            "n_records": len(recs),
            "n_completions": len(completed),
            "n_revocations": len(recs) - len(completed),
            "experiment_ids": completed,
        }


# ======================================================================
# 系统执行
# ======================================================================


class IsValidateResult:
    """``run_is_validate`` 的返回值（轻量容器）。"""

    __slots__ = ("payload", "record")

    def __init__(self, payload: dict[str, Any], record: dict[str, Any]) -> None:
        self.payload = payload
        self.record = record

    def to_dict(self) -> dict[str, Any]:
        return dict(self.payload)


def run_is_validate(
    symbol: "str | list[str] | tuple[str, ...]",
    timeframe: str,
    config: dict[str, Any],
    ctx: EvaluationContext,
    *,
    ledger: IsValidateLedger | None = None,
    split_path: str | None = None,
    metric_set: tuple[str, ...] = PHASE1_METRICS + SUPPORTING_METRICS,
    starting_capital: float | None = None,
    equity: "pd.Series | None" = None,
) -> IsValidateResult:
    """**系统执行一次 IS_Validate**，并写入完成记录。

    这是产生「IS_Validate completed」的**唯一**途径。

    参数
    ----
    symbol : str | list[str] | tuple[str, ...]
        **单标的**传字符串（既有行为）。**一篮子标的**传列表/元组
        （横截面，2026-09-25 新增）：逐标的过**同一道**门，强制观测段
        索引逐位一致（不同栅格直接拒），``equity is None`` 时代理权益为
        等权归一化组合。真实横截面策略应注入组合权益。
    ctx : EvaluationContext
        必须带非空 ``experiment_id``（协议 §14.1「experiment lineage recorded」）；
        其 ``phase`` 字段本函数**不使用** —— 相位由本函数显式声明为
        ``RESEARCH``（IS_Validate 属于研究相位可读段，见 §14.3）。
    ledger : IsValidateLedger | None
        ``None`` 时使用默认路径 ``experiments/is_validate_ledger.json``。
        传 ``_InMemoryLedger`` 或指向临时路径的台账即可避免污染生产记录。
    equity : pd.Series | None
        真实策略的权益曲线（可选）。给出时**必须**与取数得到的 ``close`` 索引
        逐位一致 —— 这是「策略在场内跟随价格、不在场内持平」的真实权益路径。
        ``None``（默认）时退回**代理权益**（``close/close[0]*capital``，买入并持有
        占位策略），保持既有行为不变。

    异常
    ----
    IsValidateAlreadyClosed
        该 experiment 已闭环（完成过）—— 不可重跑（不变式 B/C）。
    FreezeError
        ``experiment_id`` 为空（无法归属）；或 ``equity`` 索引与观测段不一致。

    返回
    ----
    IsValidateResult
        ``payload`` 含本次评估的段结果与执行元数据；``record`` 是写入的完成记录。
    """
    exp_id = str(getattr(ctx, "experiment_id", "") or "").strip()
    if not exp_id:
        raise FreezeError(
            f"{ReasonCode.FREEZE_DECLARATION_REQUIRED.value}: run_is_validate 需要非空 "
            "experiment_id（协议 §14.1：experiment lineage recorded）"
        )

    led = ledger if ledger is not None else IsValidateLedger()
    symbols = normalize_symbols(symbol)

    # 不变式 B/C：闭环后不可重开（先查，再取数 —— 避免无谓消费）。
    if led.is_closed(exp_id):
        raise IsValidateAlreadyClosed(
            f"{IS_VALIDATE_ALREADY_CLOSED}: experiment_id={exp_id!r} 的 IS_Validate "
            "已由系统执行过（闭环）。协议 §5.2 第 5 条禁止反复读取验证窗口形成隐性 "
            "selection loop；撤销**不会**重新开放该窗口，如需重新验证请新建 "
            "Experiment ID（协议 §14.2 同源规则）。"
        )

    # ---- 取数：与 P3 走 OOS 是同一道门（G1–G7），不新建旁路 ----
    if len(symbols) == 1:
        close, declared = load_segment_series(
            symbols[0],
            timeframe,
            config,
            IS_VALIDATE_SEGMENT,
            phase=_RESEARCH,
            split_path=split_path,
        )
        basket: dict[str, "pd.Series"] | None = None
    else:
        basket, declared = load_segment_basket(
            symbols,
            timeframe,
            config,
            IS_VALIDATE_SEGMENT,
            phase=_RESEARCH,
            split_path=split_path,
        )
        close = basket_reference_close(basket, symbols)

    cap = float(starting_capital) if starting_capital is not None else _DEFAULT_CAPITAL
    if not (cap > 0.0):
        raise FreezeError(
            f"{ReasonCode.MISSING_STARTING_CAPITAL.value}: "
            f"starting_capital 必须 > 0（收到 {starting_capital!r}）"
        )
    equity_injected = equity is not None
    equity = _resolve_equity(equity, close, cap, segment=IS_VALIDATE_SEGMENT)
    # P11-D1 修复（2026-09-25）：returns 必须与**实际注入的 equity** 同源
    # （与 P3 同源、同理由；见 contracts.derive_returns_from_equity）。
    returns = derive_returns_from_equity(equity, close)
    inp = build_input_from_arrays(
        equity=equity,
        returns=returns,
        starting_capital=cap,
        segment=IS_VALIDATE_SEGMENT,
        declared_range=declared,
        timeframe=timeframe,
    )

    seg = evaluate_segment(inp, ctx, metric_set)

    observed = {
        "start": close.index[0].isoformat() if len(close) else None,
        "end": close.index[-1].isoformat() if len(close) else None,
    }

    # ---- IS_VALIDATE_PASSED：**纯流程完整性**判定（无任何阈值） ----
    passed, passed_failures = _judge_is_validate_passed(
        declared=declared.to_dict(),
        observed=observed,
        n_observations=int(len(close)),
        evaluation_status=str(seg.get("evaluation_status") or ""),
        timeframe=timeframe,
        failure_reason=seg.get("failure_reason"),
    )

    payload: dict[str, Any] = {
        "is_validate_version": IS_VALIDATE_VERSION,
        "evaluation_schema_version": EVALUATION_SCHEMA_VERSION,
        "generated_at": utils.utc_now_iso(),
        "segment": IS_VALIDATE_SEGMENT,
        "evaluation_type": "IS_VALIDATE",
        "scope": "IN_SAMPLE_VALIDATION",
        "experiment_id": exp_id,
        "phase": _RESEARCH,
        "completed": True,
        "written_by": SYSTEM_WRITER,
        "passed": bool(passed),
        "passed_reasons": list(passed_failures),
        "passed_definition": IS_VALIDATE_PASSED_DEFINITION,
        "passed_limitations": IS_VALIDATE_PASSED_LIMITATIONS,
        "symbol": symbols[0] if len(symbols) == 1 else None,
        "symbols": symbols if len(symbols) > 1 else None,
        "basket_size": len(symbols),
        "context": ctx.to_dict(),
        "declared_range": declared.to_dict(),
        "observed_range": observed,
        "n_observations": int(len(close)),
        "evaluation": seg,
        "governance": {
            "phase": _RESEARCH,
            "gate": (
                "governance.load_segment_series (G1–G7)"
                if len(symbols) == 1
                else "governance.load_segment_basket -> load_segment_series (G1–G7, same gate)"
            ),
            "ledger": led.summary(),
        },
        "notes": [
            "IS_Validate 完成状态由本函数**系统写入**（IR-10）；调用方不得自行声明。",
            "同一 experiment 只能闭环一次；撤销不重新开放验证窗口。",
            "IS_VALIDATE_PASSED 是**纯流程完整性**判定（未报错 + 未跳段），"
            "**不含**任何性能/指标阈值 —— 它不代表策略质量。",
            "IS_Validate ≠ TRUE_OOS：前者在 IS 内、可读于研究相位；"
            "后者是 locked OOS、one-shot。",
        ],
    }
    if basket is not None:
        payload["basket_reference"] = "equal_weight_normalized_composite"
        payload["basket_symbols"] = list(basket.keys())
        payload["notes"].append(
            "多标的：equity=" + ("调用方注入（多空组合坍缩）" if equity_injected
                                 else "None ⇒ basket_reference_close（等权归一化组合，代理路径）")
            + "。"
        )

    rec = led.append_completion(
        experiment_id=exp_id,
        data_version=str(getattr(ctx, "data_version", "") or "UNSPECIFIED"),
        configuration_version=str(
            getattr(ctx, "configuration_version", "") or "UNSPECIFIED"
        ),
        code_version=str(getattr(ctx, "code_version", "") or "UNSPECIFIED"),
        segment_range=declared.to_dict(),
        observed_range=observed,
        n_observations=int(len(close)),
        evaluation_status=str(seg.get("evaluation_status") or ""),
        result_hash=utils.sha256_text(dumps_strict(payload)),
        passed=bool(passed),
        passed_reasons=list(passed_failures),
    )
    payload["record"] = rec
    payload["governance"]["ledger"] = led.summary()
    return IsValidateResult(payload=payload, record=rec)


# ======================================================================
# 只读查询 + fail-closed 前置检查（供 P3 使用）
# ======================================================================


def is_validate_record(
    experiment_id: str, *, ledger: IsValidateLedger | None = None
) -> dict[str, Any] | None:
    """返回该 experiment 的**系统写入**完成记录；无（或被撤销）-> ``None``。

    **不接受布尔参数** —— 这是 IR-10 修复的核心：状态只能来自电子记录。
    """
    led = ledger if ledger is not None else IsValidateLedger()
    return led.completion_record(str(experiment_id).strip())


def is_validate_completed(
    experiment_id: str, *, ledger: IsValidateLedger | None = None
) -> bool:
    """``is_validate_record(...) is not None`` 的布尔视图（只读便利函数）。"""
    return is_validate_record(experiment_id, ledger=ledger) is not None


def require_is_validate_completed(
    experiment_id: str, *, ledger: IsValidateLedger | None = None
) -> dict[str, Any]:
    """fail-closed 前置检查：**没有系统写入的完成记录即抛** ``IsValidateError``。

    返回记录本身（调用方需要 ``executed_at`` / ``result_hash`` 时可用）。

    检查分三步，失败原因各自不同（便于审计「为什么被拒」）：
      1. experiment_id 为空 -> 拒绝（无法归属）；
      2. 无记录 -> 拒绝（**这正是「调用方自己声明 True」被拒的路径**）；
      3. 有记录但该记录不是系统写入（``written_by != SYSTEM``，
         即台账被手工塞进一条外部声明）-> 拒绝。
    """
    exp_id = str(experiment_id or "").strip()
    if not exp_id:
        raise IsValidateError(
            f"{ReasonCode.FREEZE_DECLARATION_REQUIRED.value}: "
            "IS_Validate 前置检查需要非空 experiment_id"
        )

    led = ledger if ledger is not None else IsValidateLedger()

    if led.is_closed(exp_id) and led.completion_record(exp_id) is None:
        raise IsValidateError(
            f"{IS_VALIDATE_ALREADY_CLOSED}: experiment_id={exp_id!r} 的 IS_Validate "
            "曾被系统执行但已完成撤销，当前**不存在**有效完成记录 —— "
            "不得据此进入 TRUE_OOS（须新建 Experiment ID）。"
        )

    rec = led.completion_record(exp_id)
    if rec is None:
        raise IsValidateError(
            f"{ReasonCode.FREEZE_DECLARATION_REQUIRED.value}: experiment_id={exp_id!r} "
            "**没有系统执行的 IS_Validate 完成记录**。IS_Validate completed 是系统写入"
            "状态（IR-10），不接受调用方自报的布尔值 —— 请先调用 "
            "evaluation.is_validate.run_is_validate(...)。"
        )

    if str(rec.get("written_by", "")) != SYSTEM_WRITER:
        raise IsValidateError(
            f"{ReasonCode.FREEZE_DECLARATION_REQUIRED.value}: experiment_id={exp_id!r} "
            f"的 IS_Validate 记录 written_by={rec.get('written_by')!r} "
            f"!= {SYSTEM_WRITER!r} —— 该状态**不是系统写入**的，拒绝作为前置。"
        )

    return rec


#: 未提供 ``starting_capital`` 时的显式默认（与 P3 同值、同理由：**不**从 equity[0] 反推）。
_DEFAULT_CAPITAL: float = 10000.0


def _equity_from_close(close, capital: float):
    """由 close 序列构造**归一化权益曲线**（close/close[0] * capital）。

    ⚠️ 代理权益（与 P3 第一版同源）：不跑真实回测。IS_Validate 的作用是
    「证明系统确实在该段上执行过验证并留下可审计记录」，不是产出真实策略业绩。

    给出 ``equity=`` 时本函数**不被调用**（见 :func:`_resolve_equity`）。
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
      这条路径让 868 个既有测试逐位不变。
    - ``equity`` 给出 → 做**索引逐位一致性**校验后返回；不一致即 ``FreezeError``。
      之所以强校验（而不是对齐 / 重排 / ffill），是因为权益与观测段的错位会**静默**
      产出错误的指标 —— 那种错误在终局评估里不可接受。
    """
    if equity is None:
        return _equity_from_close(close, capital)

    import pandas as pd

    s = pd.Series(equity, dtype="float64")
    if len(s) != len(close) or not s.index.equals(close.index):
        raise FreezeError(
            f"{ReasonCode.FREEZE_DECLARATION_REQUIRED.value}: 传入的 equity 与 "
            f"{segment} 观测段不一致（len(equity)={len(s)} vs len(close)={len(close)}；"
            "索引须逐位相同）。拒绝在对齐不确定的情况下产出评估结果。"
        )
    return s


#: 供 P3 复用的协议 tier 词汇（避免 P3 侧再 import 一次；显式 re-export 便于测试）。
PROTOCOL_TIERS: tuple[str, ...] = PROTOCOL_EVALUATION_TIERS

#: 未被使用的签名占位（FreezeDeclaration / EvaluationInput 仅在类型提示层面相关）。
_ = (FreezeDeclaration, EvaluationInput)


# ======================================================================
# IS_VALIDATE_PASSED —— **纯流程完整性**判定（无阈值；user 授权 2026-09-24）
# ======================================================================
#
# 判据的**全部**内容（三个条件，缺一即 NOT_PASSED）：
#   P1 未中途报错：``evaluation_status`` 不在失败集合内；
#   P2 未跳过应覆盖的数据段：观测首 bar 不晚于声明起点、
#      观测末 bar 不早于「声明区间的最后一个 bar」；
#   P3 未跳过数据：``n_observations`` == 声明段应有的 bar 数。
#
# **刻意不含**：任何收益/Sharpe/回撤/胜率阈值。原因见
# ``IS_VALIDATE_PASSED_LIMITATIONS``：加阈值等于在无裁定的情况下抬高进入
# TRUE_OOS 的门槛，属于必须经新裁定的语义变更。

#: 视为「中途报错」的评估状态 —— **只含真正的执行失败**。
#:
#: ⚠️ 这里刻意**只**列 `FAILED` 与 `INVALIDATED`，**不含**
#: `INSUFFICIENT_DATA` / `NOT_APPLICABLE` / `NOT_PERFORMED`：
#:
#:   - ``INSUFFICIENT_DATA``（如 ``NO_TRADES`` / 零波动）表示某个指标**在给定输入上
#:     正确地无定义** —— 它是**数据/占位策略**的属性，不是「流程没走完」。
#:     当前 P3/IS_Validate 用的**代理权益**（buy-and-hold close）天然没有交易，
#:     于是 trade-based 指标全部 `NO_TRADES`；若把它算作流程失败，
#:     `IS_VALIDATE_PASSED` 就**偷偷变成了一个质量/口径门槛** ——
#:     这正是授权明文禁止的（「不因为策略表现差就拦截」）。
#:   - ``NOT_APPLICABLE`` 同理（数学退化，如零波动）。
#:
#: 因此「未中途报错」= 段级状态**不是** `FAILED`/`INVALIDATED`，
#: 且**没有** ``failure_reason``。指标级的 INSUFFICIENT_DATA 一律不影响判定。
_FAILED_EVALUATION_STATUSES: frozenset[str] = frozenset(
    {
        MetricStatus.FAILED.value,
        MetricStatus.INVALIDATED.value,
    }
)


def _judge_is_validate_passed(
    *,
    declared: dict[str, Any],
    observed: dict[str, Any],
    n_observations: int,
    evaluation_status: str,
    timeframe: str,
    failure_reason: str | None = None,
) -> tuple[bool, list[str]]:
    """**纯流程完整性**判定。返回 ``(passed, failures)``，**不抛**。

    ``failures`` 里是**逐条**未满足的条件说明（空列表 = 通过），便于审计
    「为什么没通过」。判定**只**看流程，不看任何指标数值 ——
    因此本函数**从不**读取 ``seg["metrics"]``，**也不**把
    ``INSUFFICIENT_DATA`` / ``NOT_APPLICABLE`` 当作失败（见
    ``_FAILED_EVALUATION_STATUSES`` 的说明：那是数据/占位策略的属性，
    不是流程失败；把它算作失败就等于偷偷加了一个质量门槛）。
    """
    failures: list[str] = []

    # ---- P1：未中途报错 ----
    status = str(evaluation_status or "").strip()
    if not status:
        failures.append("P1 未中途报错：评估状态缺失（无法证明执行未报错）")
    elif status in _FAILED_EVALUATION_STATUSES:
        failures.append(f"P1 未中途报错：evaluation_status={status!r} 表示执行失败")
    if str(failure_reason or "").strip():
        failures.append(
            f"P1 未中途报错：段级 failure_reason={failure_reason!r} —— 执行中途报错"
        )

    # ---- P2：覆盖应覆盖的数据段 ----
    obs_start = str(observed.get("start") or "").strip()
    obs_end = str(observed.get("end") or "").strip()
    dec_start = str(declared.get("start") or "").strip()
    dec_end = str(declared.get("end") or "").strip()
    if not obs_start or not obs_end:
        failures.append("P2 覆盖数据段：观测区间为空（未覆盖任何 bar）")
    elif not dec_start or not dec_end:
        failures.append("P2 覆盖数据段：声明区间缺失（无从判断是否覆盖）")
    else:
        # ISO8601 UTC 字符串可直接按字典序比较（同偏移、同精度）。
        if obs_start > dec_start:
            failures.append(
                f"P2 覆盖数据段：观测首 bar {obs_start} 晚于声明起点 {dec_start} —— "
                "段开头被跳过"
            )
        # 半开区间 [start, end)：最后一个应覆盖的 bar < end。
        # 这里做**保守**判定：观测末 bar 必须严格 < 声明终点，否则越界；
        # 且必须落在声明的最后一段内。不引入「允许丢几根」的容差（那会是阈值）。
        if obs_end >= dec_end:
            failures.append(
                f"P2 覆盖数据段：观测末 bar {obs_end} 不早于声明终点 {dec_end} —— "
                "越出 IS_Validate 声明区间"
            )

    # ---- P3：未跳过数据（观测数 == 声明段应有的 bar 数） ----
    expected = _expected_bars(dec_start, dec_end, timeframe)
    if expected is None:
        failures.append("P3 未跳过数据：无法由声明区间解析出应有 bar 数")
    elif int(n_observations) != expected:
        failures.append(
            f"P3 未跳过数据：n_observations={int(n_observations)} "
            f"!= 声明段应有 bar 数 {expected}（存在跳过的数据）"
        )

    return (not failures), failures


def _expected_bars(dec_start: str, dec_end: str, timeframe: str) -> int | None:
    """由声明区间与 timeframe 算出**应有** bar 数（半开 ``[start, end)``）。

    复用 ``utils.bars_per_day(tf)``（项目唯一口径），不新造映射表。
    返回 ``None`` 表示无法解析（调用方据此判为未通过，而不是猜一个数）。
    """
    if not dec_start or not dec_end or not timeframe:
        return None
    try:
        import pandas as pd

        start = pd.Timestamp(dec_start)
        end = pd.Timestamp(dec_end)
    except Exception:
        return None
    if pd.isna(start) or pd.isna(end) or end <= start:
        return None
    try:
        per_day = int(utils.bars_per_day(timeframe))
    except Exception:
        return None
    if per_day <= 0:
        return None
    seconds = (end - start).total_seconds()
    # 半开区间 [start, end) 的 bar 数 = 区间秒数 / bar 秒数（整除即精确）。
    bar_seconds = 86400.0 / per_day
    return int(round(seconds / bar_seconds))


def is_validate_passed_record(
    experiment_id: str, *, ledger: IsValidateLedger | None = None
) -> dict[str, Any] | None:
    """返回**通过了**流程完整性检查的完成记录；否则 ``None``。

    判定依据是记录里的 ``passed`` 字段（由 ``run_is_validate`` 依
    ``_judge_is_validate_passed`` 写入），**不是**调用方传入的任何值。
    记录不存在、被撤销、或 ``passed`` 非真 -> ``None``。
    """
    rec = is_validate_record(experiment_id, ledger=ledger)
    if rec is None:
        return None
    if not bool(rec.get("passed")):
        return None
    return rec


def is_validate_passed(
    experiment_id: str, *, ledger: IsValidateLedger | None = None
) -> bool:
    """``is_validate_passed_record(...) is not None`` 的布尔视图。"""
    return is_validate_passed_record(experiment_id, ledger=ledger) is not None


def require_is_validate_passed(
    experiment_id: str, *, ledger: IsValidateLedger | None = None
) -> dict[str, Any]:
    """fail-closed 前置检查：**未通过流程完整性检查即抛** ``IsValidateError``。

    与 ``require_is_validate_completed`` 的关系：本函数**先**要求完成记录存在
    （复用其三步校验），**再**要求该记录的 ``passed`` 为真。因此
    「从未执行」与「执行了但流程不完整」被区分为两条不同的失败原因。

    **注意**：本函数只表达「流程完整性通过」；它**不**表达策略质量。
    见 ``IS_VALIDATE_PASSED_LIMITATIONS``。
    """
    rec = require_is_validate_completed(experiment_id, ledger=ledger)
    if not bool(rec.get("passed")):
        reasons = rec.get("passed_reasons") or []
        raise IsValidateError(
            f"{ReasonCode.FREEZE_DECLARATION_REQUIRED.value}: "
            f"experiment_id={str(experiment_id).strip()!r} 的 IS_Validate 虽已执行，"
            "但**流程完整性检查未通过**（IS_VALIDATE_PASSED = false）—— "
            f"原因：{reasons}。判定口径：{IS_VALIDATE_PASSED_DEFINITION} "
            "（纯流程完整性，不含性能阈值）"
        )
    return rec

