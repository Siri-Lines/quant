"""Evaluation status / failure contract.

本模块定义**状态枚举**与**理由码词汇表**。它是整个评估层的语义基础。

设计纪律（协议 §5 / Rule 11；本设计 §6）：
  - 指标计算失败**绝不**用 NaN 表示；
  - 失败的指标 = ``value=None`` + ``status`` + ``reason``；
  - 缺失结果**不得**被解释为「成功的 0」。

状态轴（computation）与批准轴（ratification）**互相独立**：
  - ``MetricStatus``            —— 计算是否成功；
  - ``RatificationStatus``      —— 约定是否经项目批准。
两者都必须显式出现，不允许用其一掩盖另一。
"""

from __future__ import annotations

from enum import Enum

__all__ = [
    "MetricStatus",
    "EvaluationStatus",
    "RatificationStatus",
    "ReasonCode",
    "FailureCondition",
    "RESEARCH_PHASE",
    "FROZEN_EVALUATION_PHASE",
    "PHASE2_SCOPE",
    "rollup_status",
    "SEVERITY_ORDER",
    "VALUE_STATUSES",
    "NON_ESCALATING_STATUSES",
    "ADVISORY_REASONS",
]


# ======================================================================
# 状态枚举
# ======================================================================


class MetricStatus(str, Enum):
    """单个指标的状态。取任务书 §13 的 6 个 + 契约 §5 的 ``NOT_APPLICABLE``。

    ``NOT_APPLICABLE`` 与 ``FAILED`` 必须分离：
      - ``NOT_APPLICABLE`` —— **正确地无定义**（如零波动、无亏损笔）；
      - ``FAILED``         —— **程序/数据缺陷**。
    混用会把 bug 伪装成「正常不适用」。
    """

    COMPLETED = "COMPLETED"
    WARNING = "WARNING"
    NOT_PERFORMED = "NOT_PERFORMED"
    NOT_APPLICABLE = "NOT_APPLICABLE"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"
    INVALIDATED = "INVALIDATED"
    FAILED = "FAILED"


#: 段级状态与指标级状态共用同一枚举（契约 §5 要求「每个主要评估组件恰好一个显式状态」）。
EvaluationStatus = MetricStatus


class RatificationStatus(str, Enum):
    """约定批准状态。与计算状态正交。

    ``UNRATIFIED`` 出现时，该指标**不得**被当作权威口径引用。
    """

    RATIFIED = "RATIFIED"
    UNRATIFIED = "UNRATIFIED"
    NOT_APPLICABLE = "NOT_APPLICABLE"


#: 段级状态汇总顺序：越靠左越严重。
SEVERITY_ORDER: tuple[MetricStatus, ...] = (
    MetricStatus.INVALIDATED,
    MetricStatus.FAILED,
    MetricStatus.WARNING,
    MetricStatus.INSUFFICIENT_DATA,
    MetricStatus.NOT_PERFORMED,
    MetricStatus.NOT_APPLICABLE,
    MetricStatus.COMPLETED,
)

_SEVERITY_RANK: dict[str, int] = {s.value: i for i, s in enumerate(SEVERITY_ORDER)}

#: **携带数值**的状态：计算成功并给出有限结果（``WARNING`` = 已算出但需注意）。
VALUE_STATUSES: frozenset[str] = frozenset(
    {MetricStatus.COMPLETED.value, MetricStatus.WARNING.value}
)

#: **不参与段级升级**的状态。
#:
#: 理由：``NOT_APPLICABLE`` 是「正确地无定义」（如零波动、无亏损笔、
#: 最深回撤至样本末仍未恢复），它描述**策略/样本性质**，不是**评估失败**；
#: 若让它升级，任何一笔未恢复回撤都会把整段标成 ``NOT_APPLICABLE``，段级状态立即失去信息量。
NON_ESCALATING_STATUSES: frozenset[str] = frozenset(
    {MetricStatus.COMPLETED.value, MetricStatus.NOT_APPLICABLE.value}
)

# ``ADVISORY_REASONS`` 定义在文件末尾（依赖 ``ReasonCode``，避免前向引用）。


def rollup_status(
    statuses: list[str],
    reasons: list[str | None] | None = None,
) -> str:
    """把一组指标状态汇总为段级状态（确定性、纯函数）。

    - 空列表 -> ``NOT_PERFORMED``
    - 否则取**可升级**状态中严重度最高者；无可升级状态则返回 ``COMPLETED``

    ``reasons`` 与 ``statuses`` 一一对应（可选）。提供后，``reason`` 属于
    ``ADVISORY_REASONS`` 的 ``WARNING`` 视为非升级（该约定未经批准这件事
    由 ``ratification`` 轴与顶层 ``ratification_summary`` 承载）。
    """
    if not statuses:
        return MetricStatus.NOT_PERFORMED.value

    rs = list(reasons) if reasons is not None else [None] * len(statuses)
    if len(rs) < len(statuses):
        rs += [None] * (len(statuses) - len(rs))

    escalating: list[str] = []
    for st, rc in zip(statuses, rs):
        if st not in _SEVERITY_RANK:
            escalating.append(MetricStatus.FAILED.value)
            continue
        if st in NON_ESCALATING_STATUSES:
            continue
        if st == MetricStatus.WARNING.value and rc in ADVISORY_REASONS:
            continue
        escalating.append(st)

    if not escalating:
        return MetricStatus.COMPLETED.value
    return min(escalating, key=lambda s: _SEVERITY_RANK[s])


# ======================================================================
# 理由码（受控词汇表）
# ======================================================================


class ReasonCode(str, Enum):
    """空值/降级/失效的**受控理由码**。

    自由文本理由不允许替代本表；如需新增，必须在此登记（否则不可审计）。
    """

    # ---- 输入合法性 ----
    INVALID_INPUT = "INVALID_INPUT"
    EMPTY_SERIES = "EMPTY_SERIES"
    NON_FINITE_INPUT = "NON_FINITE_INPUT"
    NON_MONOTONIC_INDEX = "NON_MONOTONIC_INDEX"
    DUPLICATE_INDEX = "DUPLICATE_INDEX"
    NAIVE_TIMESTAMP = "NAIVE_TIMESTAMP"
    MISSING_STARTING_CAPITAL = "MISSING_STARTING_CAPITAL"
    NON_POSITIVE_EQUITY = "NON_POSITIVE_EQUITY"
    NON_POSITIVE_DURATION = "NON_POSITIVE_DURATION"
    MISSING_TRADES_TABLE = "MISSING_TRADES_TABLE"
    MISSING_TRADE_COLUMN = "MISSING_TRADE_COLUMN"

    # ---- 样本量 ----
    INSUFFICIENT_OBSERVATIONS = "INSUFFICIENT_OBSERVATIONS"
    INSUFFICIENT_TRADES = "INSUFFICIENT_TRADES"
    NO_TRADES = "NO_TRADES"

    # ---- 数学退化 ----
    ZERO_VOLATILITY = "ZERO_VOLATILITY"
    NO_DOWNSIDE_OBSERVATIONS = "NO_DOWNSIDE_OBSERVATIONS"
    NO_LOSING_TRADES = "NO_LOSING_TRADES"
    NO_WINNING_TRADES = "NO_WINNING_TRADES"
    ZERO_DRAWDOWN = "ZERO_DRAWDOWN"
    ZERO_DENOMINATOR = "ZERO_DENOMINATOR"

    # ---- 回撤特例 ----
    NOT_RECOVERED_BY_END_OF_SAMPLE = "NOT_RECOVERED_BY_END_OF_SAMPLE"

    # ---- 约定未批准 ----
    MAR_CONVENTION_UNRATIFIED = "MAR_CONVENTION_UNRATIFIED"
    TURNOVER_CONVENTION_UNRATIFIED = "TURNOVER_CONVENTION_UNRATIFIED"
    ANNUALIZATION_MISMATCH = "ANNUALIZATION_MISMATCH"

    # ---- 相位 / 治理 ----
    OOS_BLOCKED_IN_RESEARCH_PHASE = "OOS_BLOCKED_IN_RESEARCH_PHASE"
    FREEZE_DECLARATION_REQUIRED = "FREEZE_DECLARATION_REQUIRED"
    FREEZE_DECLARATION_INCOMPLETE = "FREEZE_DECLARATION_INCOMPLETE"
    OOS_ALREADY_EVALUATED = "OOS_ALREADY_EVALUATED"
    SEGMENT_NOT_IN_SPLIT_CONFIG = "SEGMENT_NOT_IN_SPLIT_CONFIG"

    #: **证据资格**违规：某个 WFA 窗口的 test（OOS）区间与**已锁定的 OOS 段**相交，
    #: 即该窗口消费了冻结证据区间的数据。
    #:
    #: 语义边界（**不得与指标失败混用**）：
    #:   - 本码描述的是 **evaluation governance / evidence eligibility** 问题
    #:     （数据的**资格**被污染），**不是** metric calculation failure；
    #:   - 因此它**不**进入 ``FAILED_REASON_CODES``（指标算出与否与它无关）；
    #:   - 后果固定为：``oos_evidence_eligible = false``，该窗口不得作为 OOS 证据。
    #:
    #: 与近邻码的区别：
    #:   - ``OOS_BLOCKED_IN_RESEARCH_PHASE`` —— 内核相位门**拒绝读取**（fail-closed，
    #:     连评估都发生不了）；
    #:   - ``OOS_ALREADY_EVALUATED`` —— OOS 已被消费过（终局评估只能一次）；
    #:   - 本码 —— 读取**已经发生**（历史产物）或**在门之外**发生的区间相交，
    #:     需要事后把该窗口的证据资格隔离掉。
    #:
    #: 登记依据：Phase 2 P4 授权 §七（OOS 违规 / 历史边界违规必须以
    #: ``status + reason`` 表达，且 reason 必须来自受控词汇表）。
    #: 历史实例：``reports/evidence-eligibility/historical_oos_boundary_violations.json``
    #: 中的 6 条（WF_04/05/06 × rolling/expanding）。
    OOS_BOUNDARY_VIOLATION = "OOS_BOUNDARY_VIOLATION"

    # ---- 范围外 / 未实现 ----
    PHASE_2_SCOPE = "PHASE_2_SCOPE"
    NOT_IMPLEMENTED_IN_PHASE_1 = "NOT_IMPLEMENTED_IN_PHASE_1"

    # ---- DSR（Phase 2 前置；DSR-DESIGN-1.0.0 §6.2，2026-09-23 登记） ----
    #: 无可信 Trial Count（账本缺失/空/无该实验行/N=0 与存在 SR_obs 矛盾）
    #: —— ``NOT_PERFORMED``：诚实未算，绝不猜测 N。授权 §6。
    TRIAL_COUNT_NOT_CREDIBLE = "TRIAL_COUNT_NOT_CREDIBLE"
    #: 合法但小样本（2 <= T < 20）：sigma(SR) 一阶展开退化 —— ``WARNING``
    #: **保留数值**。不加入 ADVISORY_REASONS（数据质量警示应升级段级状态，
    #: 与「约定未批准」不同类）。
    DSR_SMALL_SAMPLE = "DSR_SMALL_SAMPLE"

    # ---- 历史兼容 ----
    METRIC_NOT_AVAILABLE_IN_LEGACY_ARTIFACT = "METRIC_NOT_AVAILABLE_IN_LEGACY_ARTIFACT"
    NOT_RECORDED_AT_TIME_OF_RUN = "NOT_RECORDED_AT_TIME_OF_RUN"
    NOT_RECONSTRUCTABLE = "NOT_RECONSTRUCTABLE"

    # ---- 程序缺陷 ----
    COMPUTATION_ERROR = "COMPUTATION_ERROR"
    BACKTEST_FAILED = "BACKTEST_FAILED"


# ======================================================================
# 失败条件（协议 §32 的 9 项）
# ======================================================================


class FailureCondition(str, Enum):
    """协议 §32 强制显式检查的 9 个失败条件。"""

    DATA_LEAKAGE = "DATA_LEAKAGE"
    LOOKAHEAD_BIAS = "LOOKAHEAD_BIAS"
    INVALID_OOS = "INVALID_OOS"
    UNREALISTIC_EXECUTION = "UNREALISTIC_EXECUTION"
    UNRECORDED_TRIALS = "UNRECORDED_TRIALS"
    PARAMETER_INSTABILITY = "PARAMETER_INSTABILITY"
    EXTREME_REGIME_DEPENDENCE = "EXTREME_REGIME_DEPENDENCE"
    EXCESSIVE_COST_SENSITIVITY = "EXCESSIVE_COST_SENSITIVITY"
    NON_REPRODUCIBLE_RESULT = "NON_REPRODUCIBLE_RESULT"


# ======================================================================
# 常量
# ======================================================================

#: 研究相位标识（Decision D / 授权 §16）
RESEARCH_PHASE = "RESEARCH"

#: 冻结评估相位标识
FROZEN_EVALUATION_PHASE = "FROZEN_EVALUATION"

#: Phase 2 未实现项的统一理由码
PHASE2_SCOPE = ReasonCode.PHASE_2_SCOPE.value

#: **咨询性**理由码（定义于 ``ReasonCode`` 之后，避免前向引用）。
#: 见 ``rollup_status`` 文档：这类警告不升级段级状态。
ADVISORY_REASONS: frozenset[str] = frozenset(
    {
        ReasonCode.MAR_CONVENTION_UNRATIFIED.value,
        ReasonCode.TURNOVER_CONVENTION_UNRATIFIED.value,
    }
)
