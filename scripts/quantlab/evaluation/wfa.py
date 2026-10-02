"""WFA 正式评估契约层（Phase 2 P4）。

角色
----
把「WFO 逐窗产物」提升为**正式评估能力**，显式给出：
    IS → OOS → Window → Aggregate → WFE

本模块**只做契约、分类与聚合**：
  - **不计算指标**（指标一律来自 ``metrics.py``，见授权 §八）；
  - **不切片、不取数**（切片由 ``utils.slice_range`` + ``access.guard_range`` 完成）；
  - **不重算 WFE 比值**（单窗 WFE 由调用方（``walk_forward.py``）算出，
    本模块只做**分类**与**聚合**，与既有口径逐字一致）。

两条不可让步的语义（Phase 2 P4 授权 C1 / C3 裁定）
--------------------------------------------------
1. **两个独立维度，禁止合并成一个「违规」布尔值**：
   - ``window_boundary_valid``     —— 窗口是否符合**本次 WFA 的研究边界定义**
     （research / experiment validity）；
   - ``locked_oos_intersection``   —— 窗口是否**相交已锁定的 OOS 区域**
     （evidence eligibility）。
   组合四种情况都必须能表达，且**互不覆盖**：

   ===================  =======================  ===================================
   window_boundary      locked_oos_intersection  含义
   ===================  =======================  ===================================
   valid                false                    正常候选
   invalid              false                    窗口本身不合规，**无** OOS 污染
   valid                true                     触碰 locked OOS，不得作 OOS 证据
   invalid              true                     两者同时存在
   ===================  =======================  ===================================

2. ``evaluation_tier`` 使用**协议 §4 的受控词汇**。
   基础设施运行本身不构成 tier 声明，故输出 ``null + NOT_PERFORMED``，
   **绝不用**内部层级名（``CORE`` 等）代填。
"""

from __future__ import annotations

import math
from typing import Any, Iterable, Sequence

from .contracts import (
    PROTOCOL_EVALUATION_TIERS,
    PROTOCOL_EVALUATION_TIER,
    PROTOCOL_EVALUATION_TIER_STATUS,
    validate_protocol_evaluation_tier,
)
from .projection import WFO_FIELD_MAP
from .status import MetricStatus, RatificationStatus, ReasonCode
from .wfe import DEFAULT_DENOMINATOR_MIN_ABS_SHARPE, aggregate_wfe

__all__ = [
    "WFA_CONTRACT_VERSION",
    "WINDOW_PROTOCOL_FIELDS",
    "WINDOW_FIELD_MAP",
    "WINDOW_METRIC_FIELDS",
    "OOS_INTEGRITY_OK",
    "OOS_INTEGRITY_VIOLATION",
    "OOS_INTEGRITY_NOT_ASSESSED",
    "OOS_INTEGRITY_STATUSES",
    "OOS_INTEGRITY_VOCABULARY_RATIFICATION",
    "OOS_INTEGRITY_PROTOCOL_REF",
    "WFE_STATUS_VALID",
    "WFE_STATUS_UNSTABLE",
    "WFE_DEFINITION",
    "WFA_OUTPUT_QUESTIONS",
    "classification_contract",
    "classify_window",
    "evaluation_tier_block",
    "window_wfe",
    "window_contract",
    "aggregate_wfa",
    "wfa_summary",
    "wfa_contract_documentation",
]


#: 本契约版本（与 schema / metric 版本独立演进）。
WFA_CONTRACT_VERSION: str = "WFA-1.0.0"


# ======================================================================
# §五 数据模型：Window 必须能表达的字段
# ======================================================================

#: 授权 §五 要求的 Window 字段（**协议 §42.3 同一清单 + test 区间 + 资格两字段**）。
#:
#: 其中 ``train_start`` / ``train_end`` / ``test_start`` / ``test_end`` 与既有
#: 产物的 ``is_start`` / ``is_end`` / ``oos_start`` / ``oos_end`` **语义等价**，
#: 按 C7 裁定**沿用既有命名**（不重命名，避免破坏历史可比性），
#: 映射关系由 ``WINDOW_FIELD_MAP`` 显式登记而非口头约定。
WINDOW_PROTOCOL_FIELDS: tuple[str, ...] = (
    "window_id",
    "train_start",
    "train_end",
    "test_start",
    "test_end",
    "is_train_period",
    "is_validate_period",
    "oos_period",
    "evaluation_tier",
    "evaluation_tier_status",
    "oos_integrity_status",
    "oos_evidence_eligible",
)

#: 协议字段名 -> 既有产物字段名（``equivalent``）或 ``None``（本契约新增）。
WINDOW_FIELD_MAP: dict[str, dict[str, Any]] = {
    "window_id": {"existing": "window_id", "equivalent": True},
    "train_start": {"existing": "is.is_start", "equivalent": True},
    "train_end": {"existing": "is.is_end", "equivalent": True},
    "test_start": {"existing": "oos.oos_start", "equivalent": True},
    "test_end": {"existing": "oos.oos_end", "equivalent": True},
    "is_train_period": {"existing": None, "equivalent": False},
    "is_validate_period": {"existing": None, "equivalent": False},
    "oos_period": {"existing": None, "equivalent": False},
    "evaluation_tier": {"existing": None, "equivalent": False},
    "evaluation_tier_status": {"existing": None, "equivalent": False},
    "oos_integrity_status": {"existing": None, "equivalent": False},
    "oos_evidence_eligible": {"existing": None, "equivalent": False},
}

#: §21 / C4：Window 必须能**识别**的指标投影字段（即 WFO 产物字段名）。
#:
#: 与 ``projection.WFO_FIELD_MAP`` 同源，避免出现「契约要求能识别 train CAGR、
#: 但字段清单是另一份手抄表」的漂移。
WINDOW_METRIC_FIELDS: tuple[str, ...] = tuple(fp.field for fp in WFO_FIELD_MAP)


# ======================================================================
# 两个独立维度
# ======================================================================

#: ``oos_integrity_status`` 受控取值。
OOS_INTEGRITY_OK = "OK"
OOS_INTEGRITY_VIOLATION = "VIOLATION"
OOS_INTEGRITY_NOT_ASSESSED = "NOT_ASSESSED"

OOS_INTEGRITY_STATUSES: tuple[str, ...] = (
    OOS_INTEGRITY_OK,
    OOS_INTEGRITY_VIOLATION,
    OOS_INTEGRITY_NOT_ASSESSED,
)

#: 词汇表批准状态。
#:
#: 事实：协议 ``knowledge/strategy-evaluation.md`` 原先只在 §42.3 列出字段名
#: ``oos_integrity_status``（:1305），未定义取值枚举；代码侧此前只有
#: ``engine.py`` 的 ``"NOT_ACCESSED_IN_RESEARCH_PHASE"`` 与 ``"OK"`` 两个自由字符串。
#: Phase 2 P4 授权 C3 裁定给出了 ``VIOLATION``；随后**用户正式批准**本三值枚举，
#: 并把定义写入协议 **§42.3.1**（``knowledge/strategy-evaluation.md:1308``），
#: 使代码、契约与报告有唯一依据。
#:
#: 设计说明（保留既有语义，不制造第二套词汇）：
#:   - 采用 C3 裁定的 ``VIOLATION``；
#:   - 保留既有 ``OK``；
#:   - **不**把 ``NOT_ACCESSED_IN_RESEARCH_PHASE`` 并入本词汇（它描述的是
#:     「研究相位从未取数」，与「已判定资格」是不同轴），本契约用 ``NOT_ASSESSED``
#:     表达「无法判定」。
OOS_INTEGRITY_VOCABULARY_RATIFICATION = RatificationStatus.RATIFIED.value
OOS_INTEGRITY_PROTOCOL_REF = "knowledge/strategy-evaluation.md#42.3.1"


#: 单窗 WFE 状态字面量 —— 与 ``walk_forward.WFE_STATUS_*`` / ``wfe.WFE_STATUS_*``
#: **逐字一致**（三处必须同字面，故此处不 import 引擎，避免方向反转依赖）。
WFE_STATUS_VALID = "VALID"
WFE_STATUS_UNSTABLE = "UNSTABLE_DENOMINATOR"

#: WFE 定义（协议 §22 要求实现显式文档化）。
WFE_DEFINITION = "oos_sharpe / is_sharpe"


def _finite(x: Any) -> bool:
    try:
        return math.isfinite(float(x))
    except Exception:
        return False


def _ts(x: Any) -> Any:
    """把区间端点归一为 **UTC tz-aware Timestamp**（否则跨表示比较会 TypeError）。

    产物的 ``TimeRange.to_dict()`` 给的是 ISO 字符串，而调用方传进来的可能是
    ``TimeRange``（Timestamp）。两处混用是常态，故在**比较之前**统一。
    """
    if x is None:
        return None
    try:
        import pandas as pd

        t = pd.Timestamp(x)
        return t.tz_localize("UTC") if t.tz is None else t.tz_convert("UTC")
    except Exception:
        return x


def _rng_of(obj: Any) -> tuple[Any, Any] | None:
    """把 ``TimeRange`` / ``{"start":..,"end":..}`` / ``[start, end]`` 归一为二元组。"""
    if obj is None:
        return None
    if isinstance(obj, dict):
        s, e = obj.get("start"), obj.get("end")
    elif isinstance(obj, (tuple, list)) and len(obj) == 2:
        s, e = obj[0], obj[1]
    else:
        s, e = getattr(obj, "start", None), getattr(obj, "end", None)
    if s is None or e is None:
        return None
    return _ts(s), _ts(e)


def _contains(outer: tuple[Any, Any], inner: tuple[Any, Any]) -> bool:
    """半开区间包含：``outer.start <= inner.start and inner.end <= outer.end``。"""
    return bool(outer[0] <= inner[0] and inner[1] <= outer[1])


def _overlaps(a: tuple[Any, Any], b: tuple[Any, Any]) -> bool:
    """半开区间相交：``a.start < b.end and b.start < a.end``。"""
    return bool(a[0] < b[1] and b[0] < a[1])


def classify_window(
    *,
    train_range: Any,
    test_range: Any,
    research_boundary: Any = None,
    locked_oos_ranges: Sequence[Any] | None = None,
) -> dict[str, Any]:
    """**独立**计算两个维度（授权 C3：两个 predicate 必须独立计算）。

    参数
    ----
    train_range
        IS（训练）区间。
    test_range
        OOS（测试）区间。
    research_boundary
        本次 WFA 允许的研究边界（项目里 = ``IS_Train``）。
        ``None`` 表示无法判定（未提供切分配置）—— 此时
        ``window_boundary_valid = None`` + ``window_boundary_status = NOT_PERFORMED``。
    locked_oos_ranges
        已锁定的 OOS 区间列表。``None`` 表示无法判定。

    返回
    ----
    ``window_boundary_valid`` / ``window_boundary_status`` /
    ``window_boundary_reason`` / ``window_boundary_detail`` /
    ``locked_oos_intersection`` / ``oos_integrity_status`` /
    ``oos_integrity_reason`` / ``oos_evidence_eligible`` /
    ``locked_oos_intersected_segments``

    **禁止**出现的实现（C3 明文）::

        if not in_is_train:              # ← 让 A 覆盖 B
            oos_evidence_eligible = False
        if not intersects_locked_oos:    # ← 让 B 覆盖 A
            window_boundary_valid = True
    """
    t_rng = _rng_of(train_range)
    o_rng = _rng_of(test_range)
    b_rng = _rng_of(research_boundary)
    locked = [r for r in (_rng_of(x) for x in (locked_oos_ranges or [])) if r is not None]

    out: dict[str, Any] = {}

    # ---------- 维度 A：研究窗口边界（research / experiment validity）----------
    if t_rng is None or o_rng is None or b_rng is None:
        out["window_boundary_valid"] = None
        out["window_boundary_status"] = MetricStatus.NOT_PERFORMED.value
        out["window_boundary_reason"] = ReasonCode.SEGMENT_NOT_IN_SPLIT_CONFIG.value
        out["window_boundary_detail"] = (
            "无法判定窗口边界：缺少 train/test 区间或研究边界（切分配置不可用）。"
        )
    else:
        train_ok = _contains(b_rng, t_rng)
        test_ok = _contains(b_rng, o_rng)
        out["window_boundary_valid"] = bool(train_ok and test_ok)
        out["window_boundary_status"] = (
            MetricStatus.COMPLETED.value
            if out["window_boundary_valid"]
            else MetricStatus.INVALIDATED.value
        )
        if out["window_boundary_valid"]:
            out["window_boundary_reason"] = None
            out["window_boundary_detail"] = None
        else:
            out["window_boundary_detail"] = (
                f"IS{' 越界' if not train_ok else ' 界内'}；"
                f"OOS{' 越界' if not test_ok else ' 界内'}（研究边界 [{b_rng[0]}, {b_rng[1]})）"
            )
            # ⚠️ 缺口（已上报）：协议/代码**没有**登记专门表达
            # 「窗口越出研究边界但未触碰 locked OOS」的理由码。
            # C2 只授权新增 OOS_BOUNDARY_VIOLATION，且明令禁止「近邻码复用」，
            # 因此此处**不填** reason（保持 None），细节放 detail，
            # 是否为该语义登记理由码留待下一次授权。
            out["window_boundary_reason"] = None

    # ---------- 维度 B：locked OOS 相交（evidence eligibility）----------
    if o_rng is None or not locked:
        out["locked_oos_intersection"] = None
        out["locked_oos_intersected_segments"] = []
        out["oos_integrity_status"] = OOS_INTEGRITY_NOT_ASSESSED
        out["oos_integrity_reason"] = ReasonCode.SEGMENT_NOT_IN_SPLIT_CONFIG.value
        out["oos_evidence_eligible"] = None
    else:
        hit = [i for i, r in enumerate(locked) if _overlaps(o_rng, r)]
        out["locked_oos_intersection"] = bool(hit)
        out["locked_oos_intersected_segments"] = [
            {"start": _iso(locked[i][0]), "end": _iso(locked[i][1])} for i in hit
        ]
        if hit:
            out["oos_integrity_status"] = OOS_INTEGRITY_VIOLATION
            out["oos_integrity_reason"] = ReasonCode.OOS_BOUNDARY_VIOLATION.value
            out["oos_evidence_eligible"] = False
        else:
            out["oos_integrity_status"] = OOS_INTEGRITY_OK
            out["oos_integrity_reason"] = None
            out["oos_evidence_eligible"] = True

    # ⚠️ 刻意**不**把维度 B 的 ``OOS_BOUNDARY_VIOLATION`` 写进
    # ``window_boundary_reason``：那会让 A 的结论依赖 B 的结果，正是 C3 明文禁止的
    # 「两个判断互相覆盖」。A 的失败原因只落在 ``window_boundary_detail``（诊断文本），
    # ``window_boundary_reason`` 允许为 ``None``。
    # 用户已裁定（P4 收尾）：**暂不**为「窗口越出研究边界」登记专用理由码 ——
    # 布尔 + status + detail 已足够回答研究问题，不再扩张 ReasonCode 枚举。
    # 见 ``classification_contract()`` 的 ``window_boundary_reason_policy``。
    return out


def classification_contract() -> dict[str, Any]:
    """分类语义的机器可读说明（四种组合、两维度独立、reason 词汇）。"""
    return {
        "wfa_contract_version": WFA_CONTRACT_VERSION,
        "dimensions_are_independent": True,
        "combination_table": [
            {
                "window_boundary_valid": True,
                "locked_oos_intersection": False,
                "meaning": "正常候选：具备 OOS evidence eligibility",
                "oos_evidence_eligible": True,
            },
            {
                "window_boundary_valid": False,
                "locked_oos_intersection": False,
                "meaning": "WFA 窗口本身不合规，但**没有** OOS 污染",
                "oos_evidence_eligible": True,
            },
            {
                "window_boundary_valid": True,
                "locked_oos_intersection": True,
                "meaning": "触碰 locked OOS：不得作为 OOS 证据",
                "oos_evidence_eligible": False,
            },
            {
                "window_boundary_valid": False,
                "locked_oos_intersection": True,
                "meaning": "同时存在窗口违规与 OOS evidence contamination",
                "oos_evidence_eligible": False,
            },
        ],
        "oos_integrity_statuses": list(OOS_INTEGRITY_STATUSES),
        "oos_integrity_vocabulary_ratification": OOS_INTEGRITY_VOCABULARY_RATIFICATION,
        "oos_integrity_protocol_ref": OOS_INTEGRITY_PROTOCOL_REF,
        "reasons": {
            "oos_integrity_violation": ReasonCode.OOS_BOUNDARY_VIOLATION.value,
            "boundary_not_assessable": ReasonCode.SEGMENT_NOT_IN_SPLIT_CONFIG.value,
            "research_boundary_exit_without_oos": None,
        },
        # 用户已裁定（P4 收尾）：**暂不**为「窗口越出研究边界但未触碰 locked OOS」
        # 新增 ReasonCode —— 该场景的布尔与 status 已足够回答研究问题，
        # 再扩张枚举属于无意义扩大协议面。故 window_boundary_reason 允许为 None，
        # 具体原因保留在 window_boundary_detail（诊断文本，非受控 reason）。
        "window_boundary_reason_policy": (
            "NOT_REGISTERED_BY_RULING"
        ),
        "window_boundary_reason_ruling": (
            "用户裁决：暂不新增 ReasonCode。window_boundary_valid 负责布尔判定；"
            "window_boundary_reason 可以为 None；具体原因保留在 window_boundary_detail / "
            "diagnostics。不为单独的窗口边界失败扩张 ReasonCode 枚举。"
            "注意这**不是缺口**，而是有意的最小协议面。"
        ),
    }


# ======================================================================
# C1：evaluation_tier 块
# ======================================================================


def evaluation_tier_block(value: object = PROTOCOL_EVALUATION_TIER) -> dict[str, Any]:
    """构造 ``evaluation_tier`` 块（协议 §4 受控词汇；未声明 -> null + NOT_PERFORMED）。

    非协议取值直接抛 ``ProtocolTierError``（fail-closed），
    因此内部层级名 ``CORE`` 不可能出现在该字段。
    """
    validate_protocol_evaluation_tier(value)
    return {
        "evaluation_tier": value,
        "evaluation_tier_status": (
            MetricStatus.COMPLETED.value if value else PROTOCOL_EVALUATION_TIER_STATUS
        ),
        "evaluation_tier_vocabulary": list(PROTOCOL_EVALUATION_TIERS),
        "evaluation_tier_note": (
            "协议 §4 的 evaluation_tier 必须由人工在评估开始前声明。"
            "本契约层不代填、不映射内部层级名。"
        ),
    }


# ======================================================================
# 单窗 WFE（分类，不重算比值）
# ======================================================================


def window_wfe(
    is_sharpe: Any,
    oos_sharpe: Any,
    *,
    denominator_min_abs_sharpe: float = DEFAULT_DENOMINATOR_MIN_ABS_SHARPE,
) -> dict[str, Any]:
    """单窗 WFE = ``oos_sharpe / is_sharpe``，附显式状态与理由。

    口径与 ``walk_forward.run_window`` **逐字一致**（授权 §六：不重算、不改口径）：
    ``|IS Sharpe| < 阈值`` 时分母不稳定 -> ``wfe=None`` + ``UNSTABLE_DENOMINATOR``。
    """
    thr = float(denominator_min_abs_sharpe)
    base = {
        "wfe_definition": WFE_DEFINITION,
        "wfe_denominator_min_abs_sharpe": thr,
    }
    if not _finite(is_sharpe):
        return {
            **base,
            "wfe": None,
            "wfe_status": WFE_STATUS_UNSTABLE,
            "status": MetricStatus.INSUFFICIENT_DATA.value,
            "reason": ReasonCode.INSUFFICIENT_OBSERVATIONS.value,
            "wfe_note": "IS Sharpe 不可用：无法构成分母",
        }
    if not _finite(oos_sharpe):
        return {
            **base,
            "wfe": None,
            "wfe_status": WFE_STATUS_UNSTABLE,
            "status": MetricStatus.INSUFFICIENT_DATA.value,
            "reason": ReasonCode.INSUFFICIENT_OBSERVATIONS.value,
            "wfe_note": "OOS Sharpe 不可用：无法构成分子",
        }
    if abs(float(is_sharpe)) < thr:
        return {
            **base,
            "wfe": None,
            "wfe_status": WFE_STATUS_UNSTABLE,
            "status": MetricStatus.WARNING.value,
            "reason": ReasonCode.ZERO_DENOMINATOR.value,
            "wfe_note": (
                f"|IS Sharpe|={abs(float(is_sharpe)):.6f} < 阈值 {thr}："
                "分母不稳定，比值不予输出（协议 §22）"
            ),
        }
    return {
        **base,
        "wfe": float(oos_sharpe) / float(is_sharpe),
        "wfe_status": WFE_STATUS_VALID,
        "status": MetricStatus.COMPLETED.value,
        "reason": None,
        "wfe_note": None,
    }


# ======================================================================
# Window 契约记录（§五 模型 + §42.3 + §21 + C4）
# ======================================================================


def window_contract(
    window: dict[str, Any],
    *,
    method: str,
    research_boundary: Any = None,
    locked_oos_ranges: Sequence[Any] | None = None,
    is_train_period: Any = None,
    is_validate_period: Any = None,
    oos_period: Any = None,
    evaluation_tier: object = PROTOCOL_EVALUATION_TIER,
) -> dict[str, Any]:
    """把一条 WFO 窗口记录补成**契约完备**的 Window 模型。

    **additive**：不删除、不覆盖调用方已有的键；只补齐缺失的契约字段。
    可安全地对**历史产物**调用（只读消费）：历史窗口缺的字段会被如实补为
    ``null + NOT_PERFORMED``，而不是被伪造成看似完整的值。
    """
    is_rng = window.get("is")
    oos_rng = window.get("oos")
    train_range = is_rng
    test_range = oos_rng

    cls = classify_window(
        train_range=train_range,
        test_range=test_range,
        research_boundary=research_boundary,
        locked_oos_ranges=locked_oos_ranges,
    )

    out: dict[str, Any] = dict(window)
    out.update(cls)

    # ---- §21 / C4：逐窗必须能识别 ``train CAGR`` 等投影字段 ----
    # 只做**补齐**：源里没有的投影字段如实补 ``None``（"未提供"），
    # 绝不用 ``total_return`` 之类别的量冒充 CAGR
    # （授权 C4 + P1 审计 §3.1：几何复利 ≠ 算术外推，不存在精确等价点）。
    # 既有值一律不动。
    out["is_metrics"] = _fill_metric_fields(window.get("is_metrics"))
    out["oos_metrics"] = _fill_metric_fields(window.get("oos_metrics"))

    # ---- §42.3 Data / Split Integrity ----
    out["is_train_period"] = (
        is_train_period if is_train_period is not None
        else (dict(is_rng) if isinstance(is_rng, dict) else _rng_dict(is_rng))
    )
    out["is_validate_period"] = (
        is_validate_period if is_validate_period is not None else None
    )
    out["oos_period"] = (
        oos_period if oos_period is not None
        else (dict(oos_rng) if isinstance(oos_rng, dict) else _rng_dict(oos_rng))
    )
    out.update(evaluation_tier_block(evaluation_tier))

    # ---- §五：协议名与既有名的等价映射（C7：沿用既有名 + 显式登记映射）----
    out["train_start"] = _iso(_rng_of(train_range)[0]) if _rng_of(train_range) else None
    out["train_end"] = _iso(_rng_of(train_range)[1]) if _rng_of(train_range) else None
    out["test_start"] = _iso(_rng_of(test_range)[0]) if _rng_of(test_range) else None
    out["test_end"] = _iso(_rng_of(test_range)[1]) if _rng_of(test_range) else None
    out["window_field_map"] = {k: dict(v) for k, v in WINDOW_FIELD_MAP.items()}
    out["wfa_contract_version"] = WFA_CONTRACT_VERSION
    return out


def _rng_dict(rng: Any) -> dict[str, Any] | None:
    r = _rng_of(rng)
    if r is None:
        return None
    return {"start": _iso(r[0]), "end": _iso(r[1])}


def _fill_metric_fields(side: Any) -> Any:
    """把某一侧的指标字典补成**契约完备**。

    规则（严格 additive）：
      - ``None`` / 非 dict 原样返回（失败侧的 ``None`` 本身就是有效信息）；
      - dict 则对 ``WINDOW_METRIC_FIELDS`` 里**缺失**的字段补 ``None``；
      - 既有键的值**一律不改**（不 cast、不替代、不算派生量）。

    ``None`` 表示「该指标未被提供」，与「指标算出来是 0」在语义上不同，
    因此这里绝不用别的量（例如 ``total_return``）去填 CAGR。
    """
    if side is None or not isinstance(side, dict):
        return side
    out = dict(side)
    for f in WINDOW_METRIC_FIELDS:
        out.setdefault(f, None)
    return out


def _iso(x: Any) -> Any:
    if x is None:
        return None
    iso = getattr(x, "isoformat", None)
    return iso() if callable(iso) else str(x)


# ======================================================================
# §十五 聚合
# ======================================================================


def aggregate_wfa(
    windows: Iterable[dict[str, Any]],
    *,
    method: str | None = None,
    denominator_min_abs_sharpe: float | None = None,
) -> dict[str, Any]:
    """聚合 WFA 逐窗结果。

    与授权 §十五 的硬约束一致：**不得**把
    ``np.nanmean(wfe_values)`` 包装成漂亮的 ``wfe_mean`` 就算完事。
    必须显式暴露窗口计数、被排除窗口、状态计数与分布。

    本函数：
      - 复用 ``wfe.aggregate_wfe``（**唯一** WFE 聚合实现，只有 ``VALID`` 进分布）；
      - 显式给出 ``total_windows`` / ``valid_windows`` / ``invalid_windows`` /
        ``excluded_windows`` / ``evaluated_windows``；
      - 显式给出 ``excluded_window_ids`` 与 ``excluded_reasons``（受控码或明确标记为
        结构性缺失，不用自由文本冒充 reason）；
      - 聚合结果整体带 ``status`` + ``reason``（空输入 = ``INSUFFICIENT_DATA``）。
    """
    ws = list(windows or [])
    thr = (
        float(denominator_min_abs_sharpe)
        if denominator_min_abs_sharpe is not None
        else float(DEFAULT_DENOMINATOR_MIN_ABS_SHARPE)
    )

    total = len(ws)
    status_counts: dict[str, int] = {}
    integrity_counts: dict[str, int] = {}
    boundary_counts: dict[str, int] = {}
    evaluated = 0
    excluded_ids: list[str] = []
    excluded_reasons: list[dict[str, Any]] = []
    invalid_ids: list[str] = []

    for w in ws:
        wid = str(w.get("window_id"))
        st = str(w.get("status"))
        status_counts[st] = status_counts.get(st, 0) + 1

        integ = w.get("oos_integrity_status")
        if integ is not None:
            integrity_counts[str(integ)] = integrity_counts.get(str(integ), 0) + 1

        bv = w.get("window_boundary_valid")
        bkey = "NOT_ASSESSED" if bv is None else ("VALID" if bv else "INVALID")
        boundary_counts[bkey] = boundary_counts.get(bkey, 0) + 1

        if w.get("oos_metrics"):
            evaluated += 1

        if w.get("oos_evidence_eligible") is False:
            excluded_ids.append(wid)
            excluded_reasons.append(
                {
                    "window_id": wid,
                    "reason": w.get("oos_integrity_reason"),
                    "dimension": "locked_oos_intersection",
                }
            )
        elif bv is False:
            invalid_ids.append(wid)
            excluded_reasons.append(
                {
                    "window_id": wid,
                    "reason": w.get("window_boundary_reason"),
                    "dimension": "window_boundary",
                    "detail": w.get("window_boundary_detail"),
                }
            )

    wfe_block = dict(aggregate_wfe(ws, denominator_min_abs_sharpe=thr))
    # ---- §42.5：聚合层也必须给出 ``wfe_status`` ----
    # 注意这是**聚合级**状态（"是否有可进入分布的 VALID 观测"），
    # 不是把某个窗口的比值重算一遍。协议 §42.5 只提供
    # ``VALID`` / ``UNSTABLE_DENOMINATOR`` 两个词元，因此当没有任何 VALID 观测时
    # 只能落到 ``UNSTABLE_DENOMINATOR``；其**原因**由本块的 ``status`` +
    # ``reason``（``INSUFFICIENT_DATA`` / ``INSUFFICIENT_OBSERVATIONS``）承载。
    wfe_block["wfe_status"] = (
        WFE_STATUS_VALID if wfe_block.get("wfe_valid_count") else WFE_STATUS_UNSTABLE
    )
    wfe_block["wfe_status_scope"] = "aggregate_observation_availability"
    wfe_block["wfe_status_vocabulary"] = [WFE_STATUS_VALID, WFE_STATUS_UNSTABLE]

    block: dict[str, Any] = {
        "wfa_contract_version": WFA_CONTRACT_VERSION,
        "method": method,
        "total_windows": total,
        "evaluated_windows": evaluated,
        "valid_windows": total - len(invalid_ids) - len(excluded_ids),
        "invalid_windows": len(invalid_ids),
        "excluded_windows": len(excluded_ids),
        "excluded_window_ids": excluded_ids,
        "invalid_window_ids": invalid_ids,
        "exclusion_reasons": excluded_reasons,
        "window_status_counts": status_counts,
        "oos_integrity_status_counts": integrity_counts,
        "window_boundary_counts": boundary_counts,
        # ---- WFE：唯一聚合实现，含 distribution / status_counts / 定义 ----
        "wfe": wfe_block,
    }
    if total == 0:
        block["status"] = MetricStatus.INSUFFICIENT_DATA.value
        block["reason"] = ReasonCode.INSUFFICIENT_OBSERVATIONS.value
    else:
        block["status"] = MetricStatus.COMPLETED.value
        block["reason"] = None
    return block


# ======================================================================
# §九 输出契约：15 个问题
# ======================================================================

#: 授权 §九要求输出契约必须能回答的问题（问题文本 + 回答字段）。
WFA_OUTPUT_QUESTIONS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("experiment_id", ("experiment_id",)),
    ("windows", ("wfa_contract.windows[]",)),
    ("train_ranges", ("wfa_contract.windows[].train_start/train_end",)),
    ("validation_ranges", ("wfa_contract.windows[].is_validate_period",)),
    ("oos_ranges", ("wfa_contract.windows[].test_start/test_end",)),
    ("evaluation_tier", ("evaluation_tier", "evaluation_tier_status")),
    ("oos_governance_pass", ("wfa_contract.windows[].window_boundary_valid",
                             "is_train_boundary")),
    ("oos_evidence_eligibility", ("wfa_contract.windows[].oos_evidence_eligible",)),
    ("metrics_used", ("metric_authority.field_map",)),
    ("per_metric_status", ("wfa_contract.windows[].is_metrics_status",
                           "wfa_contract.windows[].oos_metrics_status")),
    ("wfe_computation", ("wfa_contract.window_wfe_definition",
                         "wfa_contract.windows[].wfe_definition")),
    ("wfe_aggregate", ("aggregate.wfe",)),
    ("excluded_windows", ("aggregate.excluded_window_ids", "aggregate.invalid_window_ids")),
    ("exclusion_reasons", ("aggregate.exclusion_reasons",)),
    ("oos_boundary_violation", ("wfa_contract.windows[].locked_oos_intersection",
                                "wfa_contract.windows[].oos_integrity_reason")),
)


def wfa_summary(
    windows: Sequence[dict[str, Any]],
    *,
    experiment_id: str | None = None,
    method: str | None = None,
    denominator_min_abs_sharpe: float | None = None,
) -> dict[str, Any]:
    """把逐窗契约记录汇总为「回答 §九 15 问」的 WFA 块。"""
    agg = aggregate_wfa(
        windows, method=method, denominator_min_abs_sharpe=denominator_min_abs_sharpe
    )
    viol = [
        {
            "window_id": w.get("window_id"),
            "reason": w.get("oos_integrity_reason"),
            "intersected_segments": w.get("locked_oos_intersected_segments"),
        }
        for w in windows
        if w.get("locked_oos_intersection") is True
    ]
    return {
        "wfa_contract_version": WFA_CONTRACT_VERSION,
        "experiment_id": experiment_id,
        "method": method,
        "window_wfe_definition": WFE_DEFINITION,
        "windows": list(windows),
        "aggregate": agg,
        "oos_boundary_violations": viol,
        "questions_answered": [q for q, _ in WFA_OUTPUT_QUESTIONS],
    }


def wfa_contract_documentation() -> dict[str, Any]:
    """契约自描述（写进产物，使「WFA 是什么」不依赖口头约定）。"""
    return {
        "wfa_contract_version": WFA_CONTRACT_VERSION,
        "chain": ["IS", "OOS", "Window", "Aggregate", "WFE"],
        "window_protocol_fields": list(WINDOW_PROTOCOL_FIELDS),
        "window_field_map": {k: dict(v) for k, v in WINDOW_FIELD_MAP.items()},
        "wfe_definition": WFE_DEFINITION,
        "wfe_status_values": [WFE_STATUS_VALID, WFE_STATUS_UNSTABLE],
        "wfe_aggregation": (
            "只有 wfe_status=VALID 的比值进入 mean/median/min/max 与 distribution；"
            "UNSTABLE_DENOMINATOR 排除并单独计数"
        ),
        "classification": classification_contract(),
        "output_questions": [
            {"question": q, "answered_by": list(f)} for q, f in WFA_OUTPUT_QUESTIONS
        ],
        "metric_authority": "quantlab.evaluation.metrics",
        "vectorbt_role": "portfolio_simulation_and_reconciliation_only",
    }
