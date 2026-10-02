"""OOS Governance —— 两相门（gate），**不是**一刀封锁。

授权 §16 / Decision D：
    - ``RESEARCH`` 相：OOS **不得**用于参数选择 / 策略排序 / 优化 / 策略发现；
    - ``FROZEN_EVALUATION`` 相：OOS **可以**用于终局评估、最终指标、最终报告。

设计原则（设计 §8.2）：**消费既有声明，不新造机制。**
    ``data/processed/<seg>/segment_manifest.json`` 已经包含
    ``read_allowed_research_phase`` 与 ``lock`` 两个字段，
    但此前**没有任何代码读取它们**（审计已确认 0 命中）。
    本模块是这两个声明的第一个消费者 —— 不新增配置文件、不新增配置字段。

诚实声明：本门是**审计闸门（audit gate）**，不是防篡改机制。
拥有文件写权限者仍可绕过。协议 §16 的实质要求是**可审计**，不是**不可绕过**。
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import pandas as pd

from quantlab import access, utils

from .contracts import (
    SEGMENT_ORDER,
    EvaluationInputError,
    FreezeDeclaration,
    Segment,
)
from .status import FROZEN_EVALUATION_PHASE, RESEARCH_PHASE, MetricStatus, ReasonCode

__all__ = [
    "ResearchPhase",
    "OOSAccessDenied",
    "PhaseNotDeclared",
    "FreezeError",
    "segment_manifest_path",
    "read_segment_manifest",
    "read_allowed_in_phase",
    "assert_segment_readable",
    "segment_declared_range",
    "load_segment_series",
    "OOSLedger",
    "OOS_ALREADY_EVALUATED_FLAG",
    "EvidenceStatus",
    "EVIDENCE_STATUS_VALUES",
]

_PROJECT_ROOT = Path(__file__).resolve().parents[3]
_PROCESSED_DIR = _PROJECT_ROOT / "data" / "processed"

#: 段名 -> processed 目录名（两者当前同名，显式映射以防未来分叉）
_SEGMENT_DIR = {
    Segment.IS_TRAIN: "IS_Train",
    Segment.IS_VALIDATE: "IS_Validate",
    Segment.OOS: "OOS",
}

#: 段名 -> split_config.yaml 中的键
_SEGMENT_CONFIG_KEY = {
    Segment.IS_TRAIN: "is_train",
    Segment.IS_VALIDATE: "is_validate",
    Segment.OOS: "oos",
}

OOS_ALREADY_EVALUATED_FLAG = "OOS_ALREADY_EVALUATED"


class ResearchPhase:
    """相位常量容器。"""

    RESEARCH = RESEARCH_PHASE
    FROZEN_EVALUATION = FROZEN_EVALUATION_PHASE

    ALL: tuple[str, ...] = (RESEARCH, FROZEN_EVALUATION)


#: OOS 在当前相位不可访问 -> **fail-closed**。
#:
#: Phase 1.5：本异常**改为内核异常 ``quantlab.access.SegmentAccessDenied`` 的别名**。
#: 原因：真正的门已下沉到 ``utils.slice_range``（唯一取数咽喉），抛的是内核异常；
#: 若此处保留一个独立类，``except governance.OOSAccessDenied`` 将**捕不到**内核拒绝，
#: 那会让「门已强制」变成一句不成立的话。别名保证调用方语义不变且确实捕获得到。
OOSAccessDenied = access.SegmentAccessDenied

#: 未声明相位却试图切到被锁段（``OOSAccessDenied`` 的**子类**，故二者都能捕获）。
#: 单独暴露是为了让「忘记声明相位」可被显式测试与统计。
PhaseNotDeclared = access.PhaseNotDeclared


class FreezeError(PermissionError):
    """冻结声明缺失或不完整。"""


# ======================================================================
# 既有声明读取
# ======================================================================


def segment_manifest_path(segment: str) -> Path:
    d = _SEGMENT_DIR.get(segment)
    if d is None:
        raise EvaluationInputError(f"未知 segment={segment!r}（无 processed 目录映射）")
    return _PROCESSED_DIR / d / "segment_manifest.json"


def read_segment_manifest(segment: str) -> dict[str, Any] | None:
    p = segment_manifest_path(segment)
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def read_allowed_in_phase(segment: str, phase: str) -> tuple[bool, str]:
    """返回 ``(是否允许, 说明)``。**只读既有声明，不猜测。**

    规则：
      - manifest 缺失 -> 不阻止（回退到通用规则），但说明标记为 UNKNOWN
      - ``read_allowed_research_phase is False`` 且相位为 RESEARCH -> 拒绝
      - 其他 -> 允许
    """
    manifest = read_segment_manifest(segment)
    if manifest is None:
        return True, "SEGMENT_MANIFEST_MISSING: 无既有声明，按通用相位规则处理"

    allowed_research = manifest.get("read_allowed_research_phase", None)
    lock = manifest.get("lock") or {}

    if phase == ResearchPhase.RESEARCH:
        if allowed_research is False:
            policy = lock.get("policy", "OOS_LOCKED_DURING_RESEARCH")
            unlock = lock.get(
                "unlock_condition",
                "仅在参数冻结并通过 IS_Validate 后，方可读取一次做终局评估。",
            )
            return False, (
                f"{ReasonCode.OOS_BLOCKED_IN_RESEARCH_PHASE.value}: "
                f"manifest 声明 read_allowed_research_phase=False；"
                f"lock.policy={policy}；unlock_condition={unlock}"
            )
        return True, f"manifest 声明 read_allowed_research_phase={allowed_research}"

    if phase == ResearchPhase.FROZEN_EVALUATION:
        return True, "FROZEN_EVALUATION 相：允许消费 OOS 做终局评估（Decision D / 授权 §16）"

    raise EvaluationInputError(f"未知 phase={phase!r}，可选 {ResearchPhase.ALL}")


def assert_segment_readable(segment: str, phase: str) -> None:
    ok, why = read_allowed_in_phase(segment, phase)
    if not ok:
        raise OOSAccessDenied(why)


# ======================================================================
# 区间解析（复用既有切分来源）
# ======================================================================


def segment_declared_range(segment: str, split_path: str | None = None) -> utils.TimeRange:
    """从 ``configs/split_config.yaml``（回退 ``data/splits/``）读取段的声明区间。"""
    split, _p, _src = utils.load_split_config_with_source(split_path)
    ranges, _keys = utils.parse_split_segments(split)
    key = _SEGMENT_CONFIG_KEY.get(segment)
    if key is None or key not in ranges:
        raise EvaluationInputError(
            f"{ReasonCode.SEGMENT_NOT_IN_SPLIT_CONFIG.value}: 段 {segment!r} 不在切分配置中"
            f"（已有段: {sorted(ranges)}）"
        )
    rng = ranges[key]
    rng.validate(segment)
    return rng


# ======================================================================
# 受门控的读取
# ======================================================================


def load_segment_series(
    symbol: str,
    timeframe: str,
    config: dict[str, Any],
    segment: str,
    *,
    phase: str,
    freeze: FreezeDeclaration | None = None,
    split_path: str | None = None,
    ledger: "OOSLedger | None" = None,
) -> tuple[pd.Series, utils.TimeRange]:
    """**唯一受门控的段读取入口**。返回 ``(切片后的 close, 声明区间)``。

    门检查顺序（任一失败即拒绝）：
      G1  段必须在切分配置中
      G2  相位合法性
      G3  manifest ``read_allowed_research_phase`` 与相位相容
      G4  FROZEN_EVALUATION 相消费 OOS 时必须提供**完整**冻结声明
      G5  （可选，提供 ledger 时）同一 experiment_id 的 OOS 不得重复评估
      G6  **内核门**（``utils.load_segment`` -> ``utils.slice_range`` -> ``access.guard_range``）：
          这是 Phase 1.5 增加的**第二道、且不可绕过**的强制点。
          G1–G5 是本函数的入口自检；即使调用方完全不调用本函数，
          直接 ``utils.slice_range(close, oos_range)`` 也会被 G6 拦截。

    G7  （可选，提供 ledger 时）FROZEN_EVALUATION 消费 OOS **成功后自动登记台账** ——
        使「OOS 只评估一次」从「函数若被调用会拒绝」变成「流程留有痕迹」（审计 NR-4）。
    """
    rng = segment_declared_range(segment, split_path)

    if phase not in ResearchPhase.ALL:
        raise EvaluationInputError(f"未知 phase={phase!r}，可选 {ResearchPhase.ALL}")

    assert_segment_readable(segment, phase)

    if segment == Segment.OOS and phase == ResearchPhase.FROZEN_EVALUATION:
        if freeze is None:
            raise FreezeError(
                f"{ReasonCode.FREEZE_DECLARATION_REQUIRED.value}: "
                "FROZEN_EVALUATION 相消费 OOS 必须提供 FreezeDeclaration"
                "（data-pool.md §6 的 6 项 + Experiment ID）"
            )
        if not freeze.is_complete():
            raise FreezeError(
                f"{ReasonCode.FREEZE_DECLARATION_INCOMPLETE.value}: "
                f"缺失项={freeze.missing()} experiment_id={freeze.experiment_id!r}"
            )
        if ledger is not None:
            already, detail = ledger.has_evaluated(freeze.experiment_id)
            if already:
                raise FreezeError(
                    f"{OOS_ALREADY_EVALUATED_FLAG}: experiment_id={freeze.experiment_id!r} "
                    f"已评估过 OOS（{detail}）。须新建 Experiment ID"
                    "（autonomous-discovery Rule 7 / 附录 K）。"
                )

    # G6：相位显式下传，经唯一的受门控取数原语完成 load + slice。
    # 同时 attest 冻结声明，使内核判定记录里能区分
    # 「带完整冻结声明的 OOS 访问」与「裸 FROZEN_EVALUATION 访问」。
    with access.phase_scope(phase), access.attest_freeze(freeze):
        series, _rng = utils.load_segment(
            symbol, timeframe, config, segment, phase=phase, split_path=split_path
        )

    # G7：成功消费 OOS 后登记台账（append-only；仅在提供 ledger 时）
    if (
        segment == Segment.OOS
        and phase == ResearchPhase.FROZEN_EVALUATION
        and ledger is not None
        and freeze is not None
    ):
        ledger.append(
            experiment_id=freeze.experiment_id,
            data_version=freeze_data_version_hint(freeze),
            configuration_version=str(getattr(freeze, "configuration_version", "") or "UNSPECIFIED"),
            code_version=str(getattr(freeze, "code_version", "") or "UNSPECIFIED"),
            freeze=freeze,
        )

    return series, rng


def freeze_data_version_hint(freeze: FreezeDeclaration) -> str:
    """冻结声明中若携带 data_version 则用之；否则显式标记 ``UNSPECIFIED``（不猜）。"""
    return str(getattr(freeze, "data_version", "") or "UNSPECIFIED")


# ======================================================================
# 多标的（横截面）段读取
# ======================================================================


class BasketAlignmentError(EvaluationInputError):
    """一篮子标的的观测段**索引不一致**（长度或时间戳不同）。

    fail-closed：横截面组合权益要求所有标的在**同一时间栅格**上，
    否则任何跨标的排序/分组都会静默错位。不一致时直接拒绝，不取交集
    （取交集会**静默丢弃**数据且不告知）。
    """


def normalize_symbols(symbol: Any) -> list[str]:
    """把 ``symbol`` 形参规范化为**非空标的列表**（单标的/一篮子统一入口）。

    - ``str`` -> ``[str]``（去空白）
    - ``list``/``tuple`` -> 逐项 str 化并去空白；空项丢弃
    - 其他类型 / 空结果 -> ``EvaluationInputError``（**不猜**标的、不静默退化）

    顺序保留（横截面分组/排序依赖稳定顺序）。这是 P3/IS_Validate 两个
    入口共用的规范化原语，避免两处各写一份而产生语义漂移。
    """
    if isinstance(symbol, str):
        raw = [symbol]
    elif isinstance(symbol, (list, tuple)):
        raw = list(symbol)
    else:
        raise EvaluationInputError(
            f"symbol 类型非法（{type(symbol).__name__}）；须为 str 或 list/tuple"
        )
    out: list[str] = []
    for item in raw:
        if item is None:
            continue
        s = str(item).strip()
        if s:
            out.append(s)
    if not out:
        raise EvaluationInputError("symbol 解析后为空（不猜标的、不静默退化成空篮子）")
    return out


def load_segment_basket(
    symbols: "list[str] | tuple[str, ...]",
    timeframe: str,
    config: dict[str, Any],
    segment: str,
    *,
    phase: str,
    freeze: FreezeDeclaration | None = None,
    split_path: str | None = None,
    ledger: "OOSLedger | None" = None,
    require_aligned: bool = True,
) -> tuple["dict[str, pd.Series]", utils.TimeRange]:
    """**多标的**受门控段读取：逐标的过 ``load_segment_series``（同一道门）。

    返回 ``({symbol: close 切片}, 声明区间)``，其中每个 Series 的索引
    **必须逐位相同**（``require_aligned=True`` 时，默认）。

    设计要点
      - 复用 ``load_segment_series`` 逐个过门 → 不会引入第二条旁路；
        横截面与单标的是**同一道门**（G1–G7）。
      - 不在此处做任何组合坍缩 —— 组合权益由**调用方**注入
        （``evaluate_true_oos(equity=...)``）。本函数只负责「把一篮子
        标的的 close 安全取出来」并强制栅格一致。
      - ``ledger`` 语义：只对**第一个**标的透传一次，避免同一 experiment_id
        在多标的循环里被重复登记（G7 是「一次评估留一条痕」）。
    """
    syms = [str(s) for s in (symbols or [])]
    if not syms:
        raise BasketAlignmentError(
            f"{ReasonCode.FREEZE_DECLARATION_REQUIRED.value}: "
            "load_segment_basket 收到空的 symbols（不猜标的）"
        )

    out: dict[str, pd.Series] = {}
    rng: utils.TimeRange | None = None
    for i, sym in enumerate(syms):
        s, r = load_segment_series(
            sym, timeframe, config, segment,
            phase=phase, freeze=freeze, split_path=split_path,
            ledger=ledger if i == 0 else None,
        )
        if rng is None:
            rng = r
        elif not (rng.start == r.start and rng.end == r.end):
            raise BasketAlignmentError(
                f"{ReasonCode.FREEZE_DECLARATION_REQUIRED.value}: "
                f"标的 {sym} 的段声明区间 {r} 与 {syms[0]} 的 {rng} 不一致"
            )
        out[sym] = s

    assert rng is not None
    if require_aligned:
        ref_sym = syms[0]
        ref = out[ref_sym]
        for sym in syms[1:]:
            s = out[sym]
            if len(s) != len(ref) or not s.index.equals(ref.index):
                raise BasketAlignmentError(
                    f"{ReasonCode.FREEZE_DECLARATION_REQUIRED.value}: "
                    f"一篮子标的观测段未对齐 —— {sym}(len={len(s)}) vs "
                    f"{ref_sym}(len={len(ref)})。横截面要求同一时间栅格；"
                    "拒绝取交集（会静默丢数据）。"
                )
    return out, rng


def basket_reference_close(
    basket: "dict[str, pd.Series]",
    symbols: "list[str] | tuple[str, ...] | None" = None,
) -> pd.Series:
    """由一篮子 close 构造**等权归一化参考序列**（仅用于 ``equity is None`` 代理）。

    每个标的先各自除以自身首值（归一化到 1.0），再等权平均。
    这是「一篮子买入并持有」的代理权益比例序列 —— 与单标的
    ``_equity_from_close`` 的语义（``close/close[0]``）自然兼容：
    单标的时结果逐位等于 ``close/close[0]``。

    ⚠️ 该序列**只用于代理路径**（``equity=None``）。真实横截面策略必须
    注入由多空组合坍缩出的组合权益，不得用本函数冒充策略绩效。
    """
    syms = list(symbols) if symbols is not None else list(basket.keys())
    if not syms:
        raise BasketAlignmentError("basket_reference_close 收到空标的集")
    norm = None
    for sym in syms:
        s = pd.Series(basket[sym], dtype="float64")
        if len(s) == 0:
            # 空序列不是「首值为 NaN」，而是**退化输入** —— 必须显式拒绝，
            # 不得以 NaN 静默继续（违反 Q5「生产代码禁构造 NaN」契约）。
            raise BasketAlignmentError(
                f"{ReasonCode.FREEZE_DECLARATION_REQUIRED.value}: "
                f"标的 {sym} 的 close 序列为空，无法归一化"
            )
        base = float(s.iloc[0])
        if base == 0.0 or not math.isfinite(base):
            raise BasketAlignmentError(
                f"{ReasonCode.FREEZE_DECLARATION_REQUIRED.value}: "
                f"标的 {sym} 的首值非法（{base!r}），无法归一化"
            )
        z = s / base
        norm = z if norm is None else norm + z
    assert norm is not None
    return (norm / float(len(syms))).rename("basket_reference_close")


# ======================================================================
# OOS 评估台账（append-only 审计痕）
# ======================================================================


#: 证据解读状态（``evidence_status``）的**受控取值域**。
#:
#: 这是**元数据**，不是评估结果本身：它回答「这条已发生的记录应当如何被解读」，
#: 而**不**回答「评估是否发生过 / 是否合法」。见协议 §21quinquies。
#:
#: - ``TRUSTED``              —— 默认；无附加保留，可作为证据引用。
#: - ``UNTRUSTED_REFERENCE``  —— 评估在系统层**合法执行**（one-shot 已消费、
#:   记录真实且不可篡改），但其**结果不得被当作策略真实表现的证据**使用。
#:   保留原因**独立于评估机制本身**（例如：上游数据构造存在 look-ahead）。
#:   该状态**不**撤销、**不**重跑、**不**改变历史记录的任何已有字段。
EVIDENCE_STATUS_TRUSTED: str = "TRUSTED"
EVIDENCE_STATUS_UNTRUSTED_REFERENCE: str = "UNTRUSTED_REFERENCE"

#: 允许写入 ``evidence_status`` 的取值集合（fail-closed：未知值拒绝）。
EVIDENCE_STATUS_VALUES: tuple[str, ...] = (
    EVIDENCE_STATUS_TRUSTED,
    EVIDENCE_STATUS_UNTRUSTED_REFERENCE,
)

#: ``evidence_status`` 的**可信度偏序**（数值**越小越可信**）。
#:
#: 用途：``amend_evidence_status`` 只允许 **降级**（改到更不可信），
#: **禁止升级**。理由（本轮的裁定）：
#:   * 标注是「如何解读已发生记录」的**保守**元数据。允许事后**升级**等于
#:     允许在看过结果后把「不可信」翻成「可信」—— 那正是 look-ahead 想防的事，
#:     且与 one-shot / 「不因结果好坏调整判定」纪律直接冲突。
#:   * 降级（TRUSTED → UNTRUSTED_REFERENCE）是**保守方向**：发现新缺陷时
#:     追加保留，永远安全。
#: 「撤销一次降级」的正确做法**不是**升级，而是**新开一条评估记录**（新 experiment_id）
#: 或走明确的新裁定 —— 降级在**同一条记录**内不可逆。
EVIDENCE_STATUS_TRUST_ORDER: dict[str, int] = {
    EVIDENCE_STATUS_TRUSTED: 0,
    EVIDENCE_STATUS_UNTRUSTED_REFERENCE: 1,
}


class EvidenceStatus:
    """``evidence_status`` 取值的常量容器（与 :data:`EVIDENCE_STATUS_VALUES` 同源）。"""

    TRUSTED = EVIDENCE_STATUS_TRUSTED
    UNTRUSTED_REFERENCE = EVIDENCE_STATUS_UNTRUSTED_REFERENCE
    VALUES = EVIDENCE_STATUS_VALUES


class OOSLedger:
    """OOS 评估台账。**append-only**。

    默认路径 ``experiments/oos_evaluation_ledger.json``。
    设计上刻意不做「防篡改」，只做「留下痕迹」——重复评估必须显式越权才可能发生。

    台账结构（**additive**，见协议 §21quinquies）::

        {"evaluations": [ { ...既有字段..., "evidence_status": {...} | null }, ... ]}

    ``evidence_status`` 为**可选**字段：既有记录（未标注）读回为 ``None``，
    语义等价于 ``TRUSTED``。「如何解读」的标注**不改动**记录的
    ``result_hash`` / ``freeze_hash`` / ``status`` 或任何评估产物 ——
    记录本身仍是「真实发生过、不可重跑」的一次性事实。
    """

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path else (_PROJECT_ROOT / "experiments" / "oos_evaluation_ledger.json")

    def load(self) -> dict[str, Any]:
        if not self.path.is_file():
            return {"evaluations": []}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or "evaluations" not in data:
                return {"evaluations": []}
            return data
        except Exception:
            return {"evaluations": []}

    def has_evaluated(self, experiment_id: str) -> tuple[bool, str]:
        for rec in self.load().get("evaluations", []):
            if rec.get("experiment_id") == experiment_id:
                return True, f"已于 {rec.get('evaluated_at')} 评估"
        return False, ""

    def evidence_status_of(self, experiment_id: str) -> dict[str, Any] | None:
        """读回某条已评估记录的 ``evidence_status``（无标注/无记录 ⇒ ``None``）。

        只读、不抛。``None`` 语义等于 ``TRUSTED``（未标注 = 无附加保留）。
        """
        for rec in self.load().get("evaluations", []):
            if rec.get("experiment_id") == experiment_id:
                es = rec.get("evidence_status")
                return es if isinstance(es, dict) else None
        return None

    def annotate_evidence_status(
        self,
        *,
        experiment_id: str,
        status: str,
        reason: str,
        references: list[str] | None = None,
        annotated_at: str | None = None,
    ) -> dict[str, Any]:
        """给**已存在**的评估记录加/更新「如何解读」的元数据标注（**additive**）。

        语义边界（协议 §21quinquies，**必读**）
        --------------------------------------
        本方法**只**做一件事：给一条**已经真实发生过**的记录写一个
        ``evidence_status`` 子对象。它：

        * **不**改 ``result_hash`` / ``freeze_hash`` / ``status`` / ``evaluated_at``
          或任何既有字段（除本字段自身外，其余字段逐字节不变）；
        * **不**删除、**不**重排、**不**修改任何历史条目（append-only 性质保持）；
        * **不**触发任何重新评估，**不**影响 ``dsr_n``；
        * 对**不存在**的 ``experiment_id`` 直接抛错（fail-closed）——
          「给不存在的记录加标注」会凭空造出一条未发生过的评估。

        参数
        ----
        experiment_id : str
            目标记录（必须已存在于台账中）。
        status : str
            取值须 ∈ :data:`EVIDENCE_STATUS_VALUES`（未知值 fail-closed）。
        reason : str
            简短原因（**必填**，空串拒绝 —— 「沉默的默认值」是缺陷类别，UD-8）。
        references : list[str] | None
            佐证文件名（如审计报告），可为空列表。
        annotated_at : str | None
            标注时间；``None`` ⇒ 当前 UTC。

        返回
        ----
        dict
            写入的 ``evidence_status`` 子对象。
        """
        st = str(status).strip()
        if st not in EVIDENCE_STATUS_VALUES:
            raise ValueError(
                f"未知 evidence_status={status!r}；仅支持 {EVIDENCE_STATUS_VALUES}"
                "（不静默退化）"
            )
        rs = str(reason).strip()
        if not rs:
            raise ValueError(
                "evidence_status.reason 不得为空 —— 「如何解读」必须显式说明，"
                "空串属沉默默认值（UD-8）"
            )

        data = self.load()
        evals = data.get("evaluations", [])
        target = None
        for rec in evals:
            if rec.get("experiment_id") == experiment_id:
                target = rec
                break
        if target is None:
            raise KeyError(
                f"EVIDENCE_STATUS_TARGET_NOT_FOUND: 台账中没有 experiment_id="
                f"{experiment_id!r} 的评估记录 —— 不得给未发生过的评估加标注"
            )

        payload: dict[str, Any] = {
            "status": st,
            "reason": rs,
            "references": [str(r) for r in (references or [])],
            "annotated_at": annotated_at or utils.utc_now_iso(),
            "annotation_nature": (
                "metadatum_only: 不撤销、不重跑、不改既有字段；"
                "记录本身仍是真实发生过的一次性评估（协议 §21quinquies）"
            ),
        }
        target["evidence_status"] = payload

        self.path.parent.mkdir(parents=True, exist_ok=True)
        # 协议 §21ter：append-only 台账是**受保护**路径。标注是**新增元数据**
        # （不删历史、不改既有事实），性质与 append 同级 ⇒ AUTHORIZED_CURRENT_ROUND。
        from .. import frozen_preflight as _fp

        _fp.assert_writable(self.path, intent="AUTHORIZED_CURRENT_ROUND")
        # 显式 `newline="\n"`：`Path.write_text()` 在 Windows 文本模式下会把 `\n`
        # 翻译成 `\r\n`，使「只加一个键」的标注在字节层面改写每一行行尾（P15-D3）。
        with open(self.path, "w", encoding="utf-8", newline="\n") as _f:
            _f.write(
                json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
            )
        return payload

    def amend_evidence_status(
        self,
        *,
        experiment_id: str,
        field: str,
        from_value: Any,
        to_value: Any,
        rationale: str,
    ) -> dict[str, Any]:
        """对**已有** ``evidence_status`` 做**可追溯修订**（additive，不覆盖历史）。

        与 :meth:`annotate_evidence_status` 的分工
        ------------------------------------------
        * ``annotate_evidence_status`` = **首次**给记录加「如何解读」的标注；
        * ``amend_evidence_status``    = **事后修订**该标注的**某个字段**。

        为什么需要单列一个方法（本接口的存在理由）
        ------------------------------------------
        直接改写 ``evidence_status`` 里的字段会**抹掉原值**，读者只看到「现在是什么」，
        看不到「原来是什么、什么时候、为什么改」—— 这正是「**原时间戳掩盖修订**」
        这一缺陷类别。本方法把每次修订落成 ``revisions[]`` 的一条**不可变记录**
        （``field`` / ``from`` / ``to`` / ``rationale`` / ``amended_at``），
        并**保留**原 ``annotated_at``（首次标注时刻）不被动摇。

        系统写入的三条件（与 IR-7 / IR-10 同一模式）
        -------------------------------------------
        1. **只有系统能产生 `amended_at`**：本方法**没有** ``amended_at`` 形参，
           时间戳**硬编码**取自 :func:`quantlab.utils.utc_now_iso`（系统时钟）。
           调用方**无法**自报时间 —— 「可声明的状态不是状态」。
        2. **不可逆**：修订只**追加** ``revisions[]``，**不**删除既有修订、
           **不**改写 ``annotated_at``、**不**改任何评估事实字段。
           「撤销一次修订」的正确做法是**再追加一条**把字段改回去的修订，
           而不是删历史。
        3. **校验来源**而非字段值：判据是「是否存在 ``revisions[]`` 记录」，
           而不是「某个布尔字段是否被设成 True」。
        4. **``status`` 字段只允许降级**：修订 ``status`` 时仅接受
           ``TRUSTED → UNTRUSTED_REFERENCE``（保守方向），**任何升级一律拒绝**
           （``EVIDENCE_STATUS_UPGRADE_FORBIDDEN``）。理由见
           :data:`EVIDENCE_STATUS_TRUST_ORDER`。其余字段（如 ``reason``）不受方向限制。

        参数
        ----
        experiment_id : str
            目标记录（须已存在且**已有** ``evidence_status``）。
        field : str
            被修订的字段名（如 ``"reason"``），须**已存在**于当前 ``evidence_status``
            （不静默新增字段 —— 新增字段属 ``annotate`` 的职责）。
            若 ``field == "status"``，则 ``to_value`` 必须比 ``from_value`` **更不可信**。
        from_value : Any
            调用方声明的「修订前值」。必须与**当前磁盘值**一致（fail-closed）——
            否则说明调用方的认知与台账不符，修订会基于错误前提。
        to_value : Any
            修订后的值。将写回 ``evidence_status[field]``。
        rationale : str
            **必填**修订理由（空串拒绝）。

        返回
        ----
        dict
            新追加的那条 ``revision`` 记录。
        """
        fld = str(field).strip()
        if not fld:
            raise ValueError("amend_evidence_status: field 不得为空")
        rsn = str(rationale).strip()
        if not rsn:
            raise ValueError(
                "amend_evidence_status: rationale 不得为空 —— "
                "「为什么改」必须显式说明（否则修订不可审计）"
            )

        data = self.load()
        target = None
        for rec in data.get("evaluations", []):
            if rec.get("experiment_id") == experiment_id:
                target = rec
                break
        if target is None:
            raise KeyError(
                f"EVIDENCE_STATUS_TARGET_NOT_FOUND: 台账中没有 experiment_id="
                f"{experiment_id!r} 的评估记录 —— 不得给未发生过的评估加修订"
            )
        es = target.get("evidence_status")
        if not isinstance(es, dict):
            raise KeyError(
                f"EVIDENCE_STATUS_NOT_ANNOTATED: {experiment_id!r} 尚无 evidence_status "
                "—— 修订的前提是先有标注（请先 annotate_evidence_status）"
            )
        if fld not in es:
            raise KeyError(
                f"EVIDENCE_STATUS_FIELD_NOT_FOUND: evidence_status 中不存在字段 {fld!r}"
                "—— 修订只能改**已有**字段；新增字段属 annotate 的职责"
            )
        # ----------------------------------------------------------------
        # `status` 字段的方向性护栏（本轮裁定）：**只允许降级，禁止升级**。
        # 见 :data:`EVIDENCE_STATUS_TRUST_ORDER` 的说明。这一条**先于** from 校验，
        # 以便「升级企图」总是以方向性错误被拒（而非可能先撞 from 不符）。
        # ----------------------------------------------------------------
        if fld == "status":
            from_st = str(from_value).strip()
            to_st = str(to_value).strip()
            if from_st not in EVIDENCE_STATUS_TRUST_ORDER:
                raise ValueError(
                    f"EVIDENCE_STATUS_UNKNOWN_FROM_STATUS: {from_value!r} 不是合法 "
                    f"evidence_status（仅 {EVIDENCE_STATUS_VALUES}）"
                )
            if to_st not in EVIDENCE_STATUS_TRUST_ORDER:
                raise ValueError(
                    f"EVIDENCE_STATUS_UNKNOWN_TO_STATUS: {to_value!r} 不是合法 "
                    f"evidence_status（仅 {EVIDENCE_STATUS_VALUES}）"
                )
            if EVIDENCE_STATUS_TRUST_ORDER[to_st] < EVIDENCE_STATUS_TRUST_ORDER[from_st]:
                raise ValueError(
                    f"EVIDENCE_STATUS_UPGRADE_FORBIDDEN: 禁止升级 "
                    f"{from_st!r} → {to_st!r}。evidence_status 只允许**降级**"
                    "（TRUSTED → UNTRUSTED_REFERENCE）；事后升级 = 看过结果后"
                    "把「不可信」翻成「可信」，与 one-shot / 「不因结果好坏调整判定」"
                    "冲突。若确需恢复可信，必须**新开一条评估记录**（新 experiment_id）"
                    "或走明确的新裁定。"
                )
        # fail-closed：调用方声明的 from 必须等于当前磁盘值。
        current = es.get(fld)
        if current != from_value:
            raise ValueError(
                f"EVIDENCE_STATUS_FROM_MISMATCH: {fld!r} 的声明修订前值 "
                f"{from_value!r} 与台账现值 {current!r} 不一致 —— "
                "修订必须基于台账的真实当前值（拒绝在错误前提上追加修订）"
            )
        if to_value == from_value:
            raise ValueError(
                "EVIDENCE_STATUS_NO_OP: to_value 与 from_value 相同 —— 无实质修订，"
                "不得制造空修订记录"
            )

        # *****系统时钟*****：无对应形参，调用方不得自报时间。
        amended_at = utils.utc_now_iso()
        revision = {
            "amended_at": amended_at,
            "field": fld,
            "from": from_value,
            "to": to_value,
            "rationale": rsn,
        }
        # 追加（不删、不改既有修订）；**不触碰** annotated_at。
        es.setdefault("revisions", []).append(revision)
        es[fld] = to_value

        self.path.parent.mkdir(parents=True, exist_ok=True)
        from .. import frozen_preflight as _fp

        _fp.assert_writable(self.path, intent="AUTHORIZED_CURRENT_ROUND")
        # 显式 `newline="\n"`：防 Windows 文本模式把 `\n` 译成 `\r\n`（P15-D3）。
        with open(self.path, "w", encoding="utf-8", newline="\n") as _f:
            _f.write(
                json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
            )
        return revision

    def revisions_of(self, experiment_id: str) -> list[dict[str, Any]]:
        """读回某条记录的**修订历史**（无标注/无修订 ⇒ 空列表）。只读、不抛。"""
        es = self.evidence_status_of(experiment_id)
        if not isinstance(es, dict):
            return []
        revs = es.get("revisions")
        return [r for r in revs if isinstance(r, dict)] if isinstance(revs, list) else []

    def append(
        self,
        *,
        experiment_id: str,
        data_version: str,
        configuration_version: str,
        code_version: str,
        freeze: FreezeDeclaration,
        result_hash: str | None = None,
    ) -> dict[str, Any]:
        data = self.load()
        rec = {
            "experiment_id": experiment_id,
            "segment": Segment.OOS,
            "evaluated_at": utils.utc_now_iso(),
            "data_version": data_version,
            "configuration_version": configuration_version,
            "code_version": code_version,
            "freeze_hash": utils.sha256_text(json.dumps(freeze.to_dict(), sort_keys=True)),
            "freeze": freeze.to_dict(),
            "result_hash": result_hash,
            "status": MetricStatus.COMPLETED.value,
        }
        data.setdefault("evaluations", []).append(rec)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # 协议 §21ter：append-only 台账是**受保护**路径。追加是新的事实（不删历史），
        # 属声明性写入 ⇒ AUTHORIZED_CURRENT_ROUND（仍须当期清单登记佐证）。
        from .. import frozen_preflight as _fp

        _fp.assert_writable(self.path, intent="AUTHORIZED_CURRENT_ROUND")
        # 显式 `newline="\n"`（同 `annotate_evidence_status`，防 Windows 换行翻译，P15-D3）。
        with open(self.path, "w", encoding="utf-8", newline="\n") as _f:
            _f.write(
                json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
            )
        return rec

    def summary(self) -> dict[str, Any]:
        evals = self.load().get("evaluations", [])
        return {
            "path": str(self.path),
            "exists": self.path.is_file(),
            "n_evaluations": len(evals),
            "experiment_ids": [e.get("experiment_id") for e in evals],
            # 元数据回显（协议 §21quinquies）：有标注者列出，未标注者不出现在这里
            # （未标注语义 = TRUSTED，不必显式列出）。
            "evidence_status": {
                str(e.get("experiment_id")): (e.get("evidence_status") or {}).get("status")
                for e in evals
                if isinstance(e.get("evidence_status"), dict)
            },
        }
