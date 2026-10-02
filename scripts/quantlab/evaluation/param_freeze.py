"""Parameter Freeze —— ``PARAMETER_FROZEN`` 的**系统写入**不可逆台账（IR-7 修复）。

背景（协议 §5.4 / §5.5 / §19.1 `IR-7`）
--------------------------------------
修复前，进入 TRUE_OOS 的第三项证明 `PARAMETER_FROZEN` 是 `FreezeDeclaration`
里的一个**调用方自报布尔字段**：

    FreezeDeclaration(parameters_frozen=True, ...)

这与 `IR-10` 之前 `IS_Validate` 的情况是**同一个病**：

  1. **可声明的状态不是状态** —— ``parameters_frozen=True`` 只表达「我认为参数
     已经冻结」，没有任何证据表明系统真的记录过一次冻结动作，更没有任何东西
     绑定「冻结的是哪一组参数」；
  2. **不可逆性无从谈起** —— 布尔字段可以随便传 `True`/`False`。更糟的是：
     同一个 `experiment_id` 可以在「参数已冻结」的名义下**换一组参数**再评估，
     这恰恰是协议 §5.2 第 4 条与 §14.2 禁止的行为（改参数必须新建 Experiment）；
  3. **没有留痕** —— 无法回答「这个 experiment 冻结的参数指纹是什么」。

本模块把该状态改为**系统写入的 append-only 记录**（与 `is_validate.py` 同源模式）：

    freeze_parameters(...)        -> 系统**真正记录**一次参数冻结 + 参数指纹
    parameter_freeze_record(...)  -> 只读查询（无记录 / 记录被撤销 -> None）
    require_parameters_frozen(...) -> fail-closed 前置检查（供 P3 使用）

四条不变式
----------
  A. **只有 `freeze_parameters()` 能产生「已冻结」** —— 记录里带
     ``written_by = SYSTEM_WRITER``；``require_parameters_frozen`` 只看记录，
     **不接布尔参数**（``FreezeDeclaration.parameters_frozen`` 已不再是判据）。
  B. **参数不可变** —— 同一 `experiment_id` 冻结之后，其参数指纹**不得**再变。
     再次调用 `freeze_parameters`（无论指纹是否相同）都会被拒绝
     （``PARAMETERS_ALREADY_FROZEN``）。**要改参数必须新建 Experiment ID**
     （协议 §14.2）。
  C. **不可逆** —— 记录写入后**不得**被删除或改回未冻结。`revoke()` 不复用
     「删除」语义，而是**追加**一条撤销记录；撤销后 `parameter_freeze_record()`
     返回 `None`（= 未冻结），且**再次 `freeze_parameters` 仍被拒绝**，
     从而无法通过「撤销 + 重冻结」把一组**新参数**塞进同一个 Experiment。
  D. **指纹绑定参数内容** —— 记录里的 ``parameters_hash`` =
     ``sha256(json.dumps(parameters, sort_keys=True))``。因此「冻结后参数是否
     被改过」是**可判定**的：调用方把自己的参数集交给
     `assert_parameters_match`，指纹不同即拒绝。

  E. **原文 + 指纹并存**（UD-9，2026-09-24）—— 记录同时写入
     ``parameters``（参数原文的 canonical JSON 形式）与 ``parameters_hash``。
     指纹用于**快速比对**（一次字符串相等即可判定「是否同一组参数」），
     原文用于**事后审计**（回答「当初冻结的到底是哪组参数」）。
     二者**必须一致**：读回记录后可用 ``param_hash(rec["parameters"])``
     重新导出指纹并与 ``parameters_hash`` 比对（``verify_freeze_record``）。
     这是**additive** 变更：原有字段一个不少，旧记录（只有指纹、无原文）
     仍然有效 —— 只是无法从中反查原文。

与 `FreezeDeclaration` 的分工（**重要**，避免误读为「两条判据」）
----------------------------------------------------------------
本模块**不**取代 `FreezeDeclaration`。`FreezeDeclaration` 仍是**声明**：
它表达「策略作者声明了哪六项已冻结」。本模块提供的是其中
`parameters frozen` 一项的**可信状态来源**。P3 入口对二者的用法不同：

  - 其余五项（strategy / data_processing / execution_assumptions /
    transaction_costs / universe）仍读 `FreezeDeclaration` 字段；
  - ``parameters_frozen`` 一项改由本模块的**系统写入记录**判定。

`FreezeDeclaration.parameters_frozen` 字段本身保留（协议 §2.2 / §4.2 的字段
兼容要求：不得删除既有字段），但它**不再**是 TRUE_OOS 的判据 —— 这一点由
`tests/regression/test_wfo_regression.py` 的签名/结构守卫固定。

复用既有机制（不新造）
----------------------
  - 参数指纹用 ``utils.sha256_text``（与 `OOSLedger` 的 ``freeze_hash`` 同源）；
  - 台账形态与 ``is_validate.IsValidateLedger`` / ``governance.OOSLedger`` 同构；
  - 时间戳用 ``utils.utc_now_iso()``。

诚实声明
--------
与 ``governance`` / ``is_validate`` 一致：本机制是**审计闸门**，不是防篡改机制。
拥有文件写权限者仍可绕过。协议 §16 的实质要求是**可审计**，不是**不可绕过**。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from quantlab import utils

__all__ = [
    "PARAM_FREEZE_VERSION",
    "SYSTEM_WRITER",
    "PARAM_FREEZE_LEDGER_FILENAME",
    "PARAMETERS_ALREADY_FROZEN",
    "PARAM_FREEZE_RECORD_KIND",
    "PARAM_FREEZE_REVOCATION_KIND",
    "ParamFreezeError",
    "ParametersAlreadyFrozen",
    "param_hash",
    "param_text",
    "verify_freeze_record",
    "ParamFreezeLedger",
    "param_freeze_record",
    "parameters_frozen",
    "require_parameters_frozen",
    "assert_parameters_match",
]

#: 模块版本。
PARAM_FREEZE_VERSION: str = "PFZ-0.2.0"

#: 默认台账路径（相对项目根）。
PARAM_FREEZE_LEDGER_FILENAME: str = "experiments/param_freeze_ledger.json"

#: 记录中 `written_by` 的**唯一合法值** —— 证明记录由系统写入。
#:
#: 与 ``is_validate.SYSTEM_WRITER`` 取**同一字面量**（`"SYSTEM"`），
#: 因为「系统写入」在本项目里是一个跨模块的统一判据，不是两个不同的东西。
#: 该值只在本模块内部写入，`freeze_parameters` 不接受调用方覆盖它。
SYSTEM_WRITER: str = "SYSTEM"

#: 记录种类。撤销事实以**追加**方式表达，不删除已有记录（append-only）。
PARAM_FREEZE_RECORD_KIND: str = "PARAMETER_FROZEN"
PARAM_FREEZE_REVOCATION_KIND: str = "PARAMETER_FREEZE_REVOKED"

#: 该 experiment 的参数已冻结；再次冻结（含换参数）被拒。
PARAMETERS_ALREADY_FROZEN: str = "PARAMETERS_ALREADY_FROZEN"

_PROJECT_ROOT = Path(__file__).resolve().parents[3]


class ParamFreezeError(RuntimeError):
    """参数冻结状态机的违规。**fail-closed**。"""


class ParametersAlreadyFrozen(ParamFreezeError):
    """同一 experiment 的参数已冻结，**不得**再冻结（含换一组参数）。

    这是不变式 B/C 的守卫：出现条件是该 experiment 已有冻结记录
    （无论是否被撤销）时再次调用 ``freeze_parameters``。
    **要调整参数必须新建 Experiment ID**（协议 §14.2）。
    """


# ======================================================================
# 参数指纹
# ======================================================================


def param_hash(parameters: Any) -> str:
    """参数集的**内容指纹**（canonical JSON -> sha256）。

    与 ``governance.OOSLedger.append`` 的 ``freeze_hash`` 同一手法：
    ``json.dumps(..., sort_keys=True)`` 使**键顺序无关**，只绑定内容。
    ``default=str`` 让非 JSON 原生类型（如 ``Timestamp`` / ``Decimal``）
    有确定表示，避免指纹随对象 repr 变化。

    与 ``param_text`` 的关系：``param_hash(param_text(p)) == param_hash(p)``
    —— 因为 ``param_text`` 产出的就是本函数所哈希的那个 canonical JSON 串。
    """
    return utils.sha256_text(param_text(parameters))


def param_text(parameters: Any) -> str:
    """参数集的**canonical 文本形式**（即 ``param_hash`` 所哈希的那个串）。

    UD-9：台账里存原文用这个函数产出，**不是**直接用 ``repr``/``str``，
    因为：

      - canonical（``sort_keys=True``）⇒ 同一组参数永远得到同一段文本，
        台账 diff 才有意义；
      - 它与 ``parameters_hash`` 同源 ⇒ 读回原文后可以**重算指纹自证一致**，
        而不是「存了一份无从校验的副本」；
      - ``default=str`` 与 ``param_hash`` 保持一致，否则两者会算出不同指纹。

    ⚠️ 这里**不**做 ``sha256`` —— 原文本身就是要被审计的对象。
    """
    return json.dumps(parameters, sort_keys=True, ensure_ascii=False, default=str)


# ======================================================================
# 台账（append-only）
# ======================================================================


class ParamFreezeLedger:
    """参数冻结系统台账。**append-only**。

    默认路径 ``experiments/param_freeze_ledger.json``。
    每条记录含 ``written_by`` —— 这是 P3 前置检查用来判定
    「状态由系统写入而非外部声明」的字段。
    """

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = (
            Path(path)
            if path
            else (_PROJECT_ROOT / "experiments" / "param_freeze_ledger.json")
        )

    # ---------------------------------------------------------------- IO

    def load(self) -> dict[str, Any]:
        if not self.path.is_file():
            return {"param_freeze_records": []}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return {"param_freeze_records": []}
            if not isinstance(data.get("param_freeze_records"), list):
                return {"param_freeze_records": []}
            return data
        except Exception:
            return {"param_freeze_records": []}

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
            for r in self.load().get("param_freeze_records", [])
            if r.get("experiment_id") == experiment_id
        ]

    def freeze_record(self, experiment_id: str) -> dict[str, Any] | None:
        """有效冻结记录。**已被撤销 -> None**（撤销是追加事实，不是删除）。"""
        revoked = False
        latest: dict[str, Any] | None = None
        for rec in self.records(experiment_id):
            kind = rec.get("record_kind")
            if kind == PARAM_FREEZE_REVOCATION_KIND:
                revoked = True
            elif kind == PARAM_FREEZE_RECORD_KIND:
                latest = rec
                revoked = False
        if revoked:
            return None
        return latest

    def is_closed(self, experiment_id: str) -> bool:
        """该 experiment 的参数**是否已冻结过**（无论是否被撤销）。

        这是 ``freeze_parameters`` 的拒绝条件：一旦冻结过就不可再冻结 ——
        否则「撤销 + 用新参数重冻结」会变成改参数的旁路。
        """
        return any(
            r.get("record_kind") == PARAM_FREEZE_RECORD_KIND
            for r in self.records(experiment_id)
        )

    def has_revocation(self, experiment_id: str) -> bool:
        return any(
            r.get("record_kind") == PARAM_FREEZE_REVOCATION_KIND
            for r in self.records(experiment_id)
        )

    # ------------------------------------------------------------ 写入

    def _append_record(self, rec: dict[str, Any]) -> dict[str, Any]:
        data = self.load()
        data.setdefault("param_freeze_records", []).append(rec)
        self._write(data)
        return rec

    def freeze_parameters(
        self,
        *,
        experiment_id: str,
        parameters: Any,
        strategy_id: str = "",
        strategy_version: str = "",
        search_space_hash: str = "",
        parameter_grid_hash: str = "",
        evaluation_type: str = "",
    ) -> dict[str, Any]:
        """写入「系统已冻结该 experiment 的参数」记录。

        ``written_by`` **硬编码**为 ``SYSTEM_WRITER`` —— 本方法没有对应形参，
        因此调用方**无法**通过传参伪造系统身份。

        **一次性**：``experiment_id`` 已有冻结记录（无论是否撤销）即抛
        ``ParametersAlreadyFrozen``。要换参数请**新建 Experiment ID**。

        记录同时写入**原文与指纹**（UD-9，additive）：
          - ``parameters_hash`` = ``param_hash(parameters)`` —— 供**快速比对**；
          - ``parameters`` = ``param_text(parameters)`` 的 canonical JSON ——
            供**事后审计**（回答「当初冻结的到底是哪组参数」）。

        两者**同源**：``param_hash(json.loads(rec["parameters"]))`` 必然等于
        ``rec["parameters_hash"]``（可用 ``verify_freeze_record`` 复核）。
        谁要证明「我手上的参数就是被冻结的那组」，用
        ``assert_parameters_match(experiment_id, parameters)`` 即可 ——
        那是**单组合**比对，不需要解析原文。
        """
        exp_id = str(experiment_id or "").strip()
        if not exp_id:
            raise ParamFreezeError(
                f"{PARAMETERS_ALREADY_FROZEN}: freeze_parameters 需要非空 "
                "experiment_id（协议 §12.5：身份不可互换；无归属的冻结不可审计）"
            )
        if self.is_closed(exp_id):
            raise ParametersAlreadyFrozen(
                f"{PARAMETERS_ALREADY_FROZEN}: experiment_id={exp_id!r} 的参数已由系统"
                "冻结过。协议 §14.2 规定 TRUE_OOS 之后不得修改策略参数；同理，"
                "**冻结之后如需调整参数必须新建 Experiment ID**。撤销不会重新开放"
                "冻结窗口 —— 否则「撤销 + 换参数重冻结」将绕过本条。"
            )
        return self._append_record(
            {
                "record_kind": PARAM_FREEZE_RECORD_KIND,
                "experiment_id": exp_id,
                "frozen_at": utils.utc_now_iso(),
                "written_by": SYSTEM_WRITER,
                "param_freeze_version": PARAM_FREEZE_VERSION,
                "parameters": param_text(parameters),
                "parameters_hash": param_hash(parameters),
                "parameters_keys": sorted(str(k) for k in (parameters or {}).keys())
                if isinstance(parameters, dict)
                else [],
                "strategy_id": str(strategy_id or ""),
                "strategy_version": str(strategy_version or ""),
                "search_space_hash": str(search_space_hash or ""),
                "parameter_grid_hash": str(parameter_grid_hash or ""),
                "evaluation_type": str(evaluation_type or ""),
            }
        )

    def append_revocation(
        self,
        *,
        experiment_id: str,
        reason: str,
        revoked_by: str = SYSTEM_WRITER,
        invalidates_parameters: bool = False,
    ) -> dict[str, Any]:
        """**追加**一条撤销记录（不删除既有记录）。

        语义要点（不变式 C）：
          - 撤销**不会**重新打开冻结窗口。把 ``invalidates_parameters=True``
            记录在案，是为了让「这次撤销意味着被冻结的参数集作废」可被审计；
            但**无论该值为何**，``freeze_parameters`` 都不会再接受同一 experiment
            （``is_closed`` 只看是否冻结过）。
        """
        return self._append_record(
            {
                "record_kind": PARAM_FREEZE_REVOCATION_KIND,
                "experiment_id": str(experiment_id or "").strip(),
                "revoked_at": utils.utc_now_iso(),
                "written_by": str(revoked_by),
                "reason": str(reason),
                "invalidates_parameters": bool(invalidates_parameters),
                "param_freeze_version": PARAM_FREEZE_VERSION,
            }
        )

    def summary(self) -> dict[str, Any]:
        recs = self.load().get("param_freeze_records", [])
        frozen = [
            r.get("experiment_id")
            for r in recs
            if r.get("record_kind") == PARAM_FREEZE_RECORD_KIND
        ]
        return {
            "path": str(self.path),
            "exists": self.path.is_file(),
            "n_records": len(recs),
            "n_freezes": len(frozen),
            "n_revocations": len(recs) - len(frozen),
            "experiment_ids": frozen,
        }


# ======================================================================
# 只读查询 + fail-closed 前置检查（供 P3 使用）
# ======================================================================


def param_freeze_record(
    experiment_id: str, *, ledger: ParamFreezeLedger | None = None
) -> dict[str, Any] | None:
    """返回该 experiment 的**系统写入**冻结记录；无（或被撤销）-> ``None``。

    **不接受布尔参数** —— 这是 IR-7 修复的核心：状态只能来自电子记录。
    """
    led = ledger if ledger is not None else ParamFreezeLedger()
    return led.freeze_record(str(experiment_id).strip())


def parameters_frozen(
    experiment_id: str, *, ledger: ParamFreezeLedger | None = None
) -> bool:
    """``param_freeze_record(...) is not None`` 的布尔视图（只读便利函数）。"""
    return param_freeze_record(experiment_id, ledger=ledger) is not None


def require_parameters_frozen(
    experiment_id: str, *, ledger: ParamFreezeLedger | None = None
) -> dict[str, Any]:
    """fail-closed 前置检查：**没有系统写入的冻结记录即抛** ``ParamFreezeError``。

    返回记录本身（调用方需要 ``parameters_hash`` / ``frozen_at`` 时可用）。

    检查分三步，失败原因各自不同（便于审计「为什么被拒」）：
      1. experiment_id 为空 -> 拒绝（无法归属）；
      2. 无记录 -> 拒绝（**这正是「调用方自己声明 parameters_frozen=True」被拒的路径**）；
      3. 有记录但该记录不是系统写入（``written_by != SYSTEM``，
         即台账被手工塞进一条外部声明）-> 拒绝。
    """
    exp_id = str(experiment_id or "").strip()
    if not exp_id:
        raise ParamFreezeError(
            f"{PARAMETERS_ALREADY_FROZEN}: PARAMETER_FROZEN 前置检查需要非空 "
            "experiment_id"
        )

    led = ledger if ledger is not None else ParamFreezeLedger()

    if led.is_closed(exp_id) and led.freeze_record(exp_id) is None:
        raise ParamFreezeError(
            f"{PARAMETERS_ALREADY_FROZEN}: experiment_id={exp_id!r} 的参数曾被系统冻结"
            "但已完成撤销，当前**不存在**有效冻结记录 —— 不得据此进入 TRUE_OOS"
            "（须新建 Experiment ID）。"
        )

    rec = led.freeze_record(exp_id)
    if rec is None:
        raise ParamFreezeError(
            f"{PARAMETERS_ALREADY_FROZEN}: experiment_id={exp_id!r} "
            "**没有系统记录的参数冻结**。PARAMETER_FROZEN 是系统写入状态（IR-7），"
            "不接受调用方自报的布尔值（`FreezeDeclaration.parameters_frozen` "
            "不再是判据）—— 请先调用 evaluation.param_freeze.freeze_parameters(...)。"
        )

    if str(rec.get("written_by", "")) != SYSTEM_WRITER:
        raise ParamFreezeError(
            f"{PARAMETERS_ALREADY_FROZEN}: experiment_id={exp_id!r} 的参数冻结记录 "
            f"written_by={rec.get('written_by')!r} != {SYSTEM_WRITER!r} —— "
            "该状态**不是系统写入**的，拒绝作为前置。"
        )

    return rec


def assert_parameters_match(
    experiment_id: str,
    parameters: Any,
    *,
    ledger: ParamFreezeLedger | None = None,
) -> dict[str, Any]:
    """证明「手上的参数 == 已冻结的那一组」。

    先过 ``require_parameters_frozen``（无记录即拒），再比对指纹；
    指纹不同即抛 ``ParamFreezeError`` —— 这正是「冻结后尝试修改参数」的
    **可判定落点**。返回值同 ``require_parameters_frozen``。

    注意：本函数只做**比对**，不做「写新冻结」。改参数的正确做法是新建
    Experiment ID 并对其调用 ``freeze_parameters``。
    """
    rec = require_parameters_frozen(experiment_id, ledger=ledger)
    actual = param_hash(parameters)
    declared = str(rec.get("parameters_hash", ""))
    if actual != declared:
        raise ParamFreezeError(
            f"{PARAMETERS_ALREADY_FROZEN}: experiment_id={str(experiment_id).strip()!r} "
            f"的参数指纹不匹配 —— 冻结时 {declared[:12]}…，当前 {actual[:12]}…。"
            "参数在冻结之后**不得**被修改；如需调整必须**新建 Experiment ID**"
            "（协议 §14.2 / §12.7：参数搜索不递增 strategy_version，"
            "而是产生新的 Experiment）。"
        )
    return rec


def verify_freeze_record(rec: dict[str, Any]) -> bool:
    """自证记录**内部一致**：原文与指纹相符。

    UD-9 的关键约束 —— 存原文**不能**变成「存一份无从校验的副本」。
    本函数从 ``rec["parameters"]``（canonical JSON 串）反解并重算指纹，
    要求它等于 ``rec["parameters_hash"]``。台账被手工改过（改了原文没改指纹，
    或反之）即返回 ``False``。

    返回 ``False`` 的两种情况都要区分对待，故只返回布尔值、不抛：
      - 记录**没有** ``parameters`` 字段（旧记录 / 指纹-only）-> ``False``
        （不是「不一致」，是「无原文可校验」）；
      - 原文存在但重算指纹不符 -> ``False``。
    需要知道是哪一种时，直接检查 ``"parameters" in rec``。
    """
    raw = rec.get("parameters")
    if raw is None:
        return False
    try:
        parsed = json.loads(raw) if isinstance(raw, str) else raw
    except Exception:
        return False
    return param_hash(parsed) == str(rec.get("parameters_hash", ""))
