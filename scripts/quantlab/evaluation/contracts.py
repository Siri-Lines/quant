"""Evaluation Data Contract.

**唯一的评估输入契约。** 本模块不做任何计算，只做：定义 + 校验 + 年化解析。

关键强制项（授权 §13）：
    ``starting_capital`` **必须显式提供**，禁止从 ``equity[0]`` 反推。

    实测证据：VBT 的 ``eq.iloc[0]`` 已扣首根 K 线手续费/滑点
    （``9985.02`` vs ``init_cash = 10000``）。若用 ``equity[0]`` 作分母，
    ``total_return`` 会静默偏离 ~0.57%。因此该字段是**必填**且在缺失时
    **拒绝评估**（fail-closed），不做任何兜底推断。

年化（授权 §3，最终决定）：
    ``YEAR_DAYS = 365``，``annualization_factor = 365 / bar_interval_in_days``。
    1D=365 / 4h=2190 / 1h=8760 / 15m=35040。**不使用 365.25**。
    **当配置的 timeframe 已知时，不得从观测索引推断年化。**
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from quantlab import utils

from .status import MetricStatus, ReasonCode

__all__ = [
    "YEAR_DAYS",
    "REPRO_TOLERANCE",
    "MIN_OBS",
    "DEFAULT_SORTINO_MAR",
    "SORTINO_MAR_STATUS",
    "INTERNAL_METRIC_TIER",
    "DEFERRED_TIERS",
    "PROTOCOL_EVALUATION_TIERS",
    "PROTOCOL_EVALUATION_TIER",
    "PROTOCOL_EVALUATION_TIER_STATUS",
    "PROTOCOL_EVALUATION_TIER_NOTE",
    "ProtocolTierError",
    "validate_protocol_evaluation_tier",
    "SEGMENT_ORDER",
    "EvaluationInputError",
    "Segment",
    "AnnualizationInfo",
    "EvaluationInput",
    "EvaluationContext",
    "FreezeDeclaration",
    "resolve_annualization",
    "normalize_timeframe_token",
    "validate_input",
    "derive_returns_from_equity",
    "build_input_from_arrays",
]


#: 项目内部 timeframe 词元**区分大小写**：``m`` = 分钟、``M`` = 月
#: （``utils.timeframe_to_timedelta`` 对 ``'1M'`` 特殊处理为 30 天）。
#: 但 ``d/D``、``h/H``、``w/W`` 不存在这种歧义。
#: 因此只归一**无歧义**的后缀，把 ``1D`` / ``1H`` / ``1W`` 等常见写法映射到
#: ``utils`` 实际接受的 ``1d`` / ``1h`` / ``1w``。**绝不**改动 ``m`` / ``M``。
_UNAMBIGUOUS_UNIT_ALIASES: dict[str, str] = {"D": "d", "H": "h", "W": "w"}


def normalize_timeframe_token(timeframe: str) -> str:
    """把 timeframe 归一为 ``utils`` 接受的词元。

    **实测事实**：``utils.timeframe_to_timedelta`` 的单位表是
    ``{"m":1, "h":60, "d":1440, "w":10080}``（全小写）+ 特例 ``'1M'``；
    因此 ``utils.timeframe_to_timedelta('1D')`` 会**抛 ValueError**。
    项目内部规范词元是 ``1d``（见 ``bars_per_day`` 文档：``1d -> 1``）。

    本函数是**唯一的**归一入口：只处理大小写无歧义的 D/H/W。
    """
    tf = str(timeframe).strip()
    if not tf:
        return tf
    unit = tf[-1]
    if unit in _UNAMBIGUOUS_UNIT_ALIASES:
        return tf[:-1] + _UNAMBIGUOUS_UNIT_ALIASES[unit]
    return tf


# ======================================================================
# 常量
# ======================================================================

#: 年化基准天数。**最终决定，不得改为 365.25**（授权 §3）。
YEAR_DAYS: int = 365

#: 复现比对容差。**沿用既有硬编码值**（`verify_isolation.py:98`），
#: 只是从「硬编码」提升为「具名常量 + 写入输出」，并未新造阈值。
REPRO_TOLERANCE: dict[str, float] = {"rtol": 1e-9, "atol": 1e-12}

#: 最小观测数。std 的自由度要求（数学必然，非业务阈值）。
MIN_OBS: int = 2

#: Sortino 目标收益（逐 bar）。授权 §2：`MAR = 0.0`，但**项目尚未批准**。
DEFAULT_SORTINO_MAR: float = 0.0

#: Sortino MAR 批准状态（授权 §2 要求显式暴露）。
SORTINO_MAR_STATUS: str = "UNRATIFIED"

#: **内部指标层级**（Phase 1 授权 §6 登记）。
#:
#: ⚠️ **这不是协议 §4 的 ``evaluation_tier``。**
#: 协议 ``knowledge/strategy-evaluation.md`` §4（:154–158）规定的受控取值是
#: ``EXPLORATORY`` / ``MAJOR_CANDIDATE`` / ``FINAL_CANDIDATE``，
#: 与 ``CORE`` / ``ROBUSTNESS`` / ``STATISTICAL`` / ``FULL`` **不是同一套词汇**。
#: 本常量描述的是「本阶段实现了哪一组评估组件」，属于**内部实现概念**；
#: 正式产物中的 ``evaluation_tier`` 必须使用 ``PROTOCOL_EVALUATION_TIERS``。
#:
#: Phase 2 P4 授权 C1 裁定：内部名保留为独立概念，**不得冒充**协议 ``evaluation_tier``。
INTERNAL_METRIC_TIER: str = "CORE"

#: 未来内部层级（授权 §6 明确 **OUT OF SCOPE**，此处仅登记名称，不实现）。
DEFERRED_TIERS: tuple[str, ...] = ("ROBUSTNESS", "STATISTICAL", "FULL")

#: 协议 §4 的 ``evaluation_tier`` **受控取值**（唯一权威词汇表）。
PROTOCOL_EVALUATION_TIERS: tuple[str, ...] = (
    "EXPLORATORY",
    "MAJOR_CANDIDATE",
    "FINAL_CANDIDATE",
)

#: P4 阶段产物中 ``evaluation_tier`` 的取值：**未声明**（``None``）。
#:
#: 依据（Phase 2 P4 授权 C1 裁定）：
#:   - 协议 §4 要求「每次评估在开始前声明 ``evaluation_tier``」，且给出 3 个受控取值；
#:   - P4 基础设施运行本身**不代表**任何实验已达到某个 tier；
#:   - 因此不得把 ``CORE`` 等内部名映射成协议取值，也不得默认填充。
PROTOCOL_EVALUATION_TIER: None = None

#: ``evaluation_tier`` 未声明时的状态（与 ``None`` 成对出现，见设计 §9.2 空值策略）。
PROTOCOL_EVALUATION_TIER_STATUS: str = "NOT_PERFORMED"

#: 未声明的解释（**说明文本，不是 reason** —— 理由码另有受控词汇表）。
PROTOCOL_EVALUATION_TIER_NOTE: str = (
    "协议 §4 的 evaluation_tier 必须由**人工在评估开始前声明**，"
    "取值为 EXPLORATORY / MAJOR_CANDIDATE / FINAL_CANDIDATE 之一。"
    "基础设施（WFA / 指标引擎）运行本身不构成某个 tier 的声明，"
    "故此处如实输出 null + NOT_PERFORMED，**不**用内部层级名（如 CORE）代填。"
)


class ProtocolTierError(ValueError):
    """``evaluation_tier`` 取值不在协议 §4 受控词汇表中。"""


def validate_protocol_evaluation_tier(value: object) -> None:
    """校验 ``evaluation_tier`` 是否合法。非法即抛 ``ProtocolTierError``。

    合法集合 = ``None``（未声明）∪ ``PROTOCOL_EVALUATION_TIERS``。
    任何内部层级名（``CORE`` 等）或自造字符串都会被拒绝 —— 这是 C1 裁定的
    「非协议枚举不得进入正式 ``evaluation_tier``」的可执行形式。
    """
    if value is None:
        return
    if value in PROTOCOL_EVALUATION_TIERS:
        return
    raise ProtocolTierError(
        f"evaluation_tier={value!r} 不在协议 §4 的受控取值 "
        f"{list(PROTOCOL_EVALUATION_TIERS)} 中（None 表示未声明）。"
        "内部层级名（如 CORE）属于 INTERNAL_METRIC_TIER，不得写入该字段。"
    )


#: 段顺序（固定，与 `split_engine.SEGMENT_ORDER` 语义一致）。
SEGMENT_ORDER: tuple[str, ...] = ("IS_Train", "IS_Validate", "OOS")

#: 逐笔明细必需列（来自 VBT `records_readable`，实测 14 列）。
TRADE_REQUIRED_COLUMNS: tuple[str, ...] = ("PnL", "Status")
TRADE_OPTIONAL_COLUMNS: tuple[str, ...] = (
    "Entry Timestamp",
    "Exit Timestamp",
    "Size",
    "Avg Entry Price",
    "Avg Exit Price",
    "Entry Fees",
    "Exit Fees",
    "Return",
    "Direction",
    "Position Id",
)


class EvaluationInputError(ValueError):
    """输入违反数据契约。**fail-closed**：不静默修复。"""


# ======================================================================
# 段
# ======================================================================


class Segment:
    """段名常量容器（用字符串而非 Enum，便于与 JSON / 配置直接互通）。"""

    IS_TRAIN = "IS_Train"
    IS_VALIDATE = "IS_Validate"
    OOS = "OOS"
    #: 非三段用途：WFO 单窗 / 全样本评估
    FULL_SAMPLE = "Full_Sample"

    ALL: tuple[str, ...] = SEGMENT_ORDER + (FULL_SAMPLE,)


# ======================================================================
# 年化解析
# ======================================================================


@dataclass(frozen=True)
class AnnualizationInfo:
    """年化口径解析结果。

    ``factor`` 是**唯一权威值**，来自**配置的 timeframe**。
    ``observed_factor`` 仅用于一致性核对，**绝不**作为权威值（授权 §3）。
    """

    timeframe: str
    factor: float
    source: str
    bar_delta_seconds: float
    observed_factor: float | None
    agreement: bool | None
    agreement_note: str | None = None
    #: 调用方**原始传入**的词元（如授权的 ``1D``）
    timeframe_input: str | None = None
    #: 是否发生词元归一（``1D`` -> ``1d``）
    timeframe_normalized: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "timeframe": self.timeframe,
            "timeframe_input": self.timeframe_input,
            "timeframe_normalized": self.timeframe_normalized,
            "annualization_factor": self.factor,
            "annualization_source": self.source,
            "bar_delta_seconds": self.bar_delta_seconds,
            "observed_index_annualization_factor": self.observed_factor,
            "annualization_agreement": self.agreement,
            "annualization_agreement_note": self.agreement_note,
            "year_days": YEAR_DAYS,
            "formula": "annualization_factor = YEAR_DAYS / bar_interval_in_days",
        }


def _infer_bar_delta(index: pd.Index) -> pd.Timedelta | None:
    """从观测索引推断 bar 间隔（**仅用于一致性核对**）。"""
    if not isinstance(index, pd.DatetimeIndex) or len(index) < 2:
        return None
    diffs = pd.Series(index).diff().dropna()
    if diffs.empty:
        return None
    delta = diffs.median()
    if pd.isna(delta) or delta <= pd.Timedelta(0):
        return None
    return pd.Timedelta(delta)


def resolve_annualization(timeframe: str, index: pd.Index | None = None) -> AnnualizationInfo:
    """解析年化口径。

    **权威值来自配置的 timeframe**（授权 §3：不得从索引推断）。
    索引仅用于产生 ``observed_factor`` 与 ``agreement``，用于暴露潜在口径分歧。

    词元归一：见 ``normalize_timeframe_token`` —— 授权的 ``1D`` 会被映射到
    项目内部的 ``1d``（``utils`` 的单位表全小写）。``m`` / ``M`` 语义不同，不改。
    """
    raw = str(timeframe).strip()
    if not raw:
        raise EvaluationInputError("timeframe 为空：无法解析年化口径")

    tf = normalize_timeframe_token(raw)

    bar_delta = utils.timeframe_to_timedelta(tf)
    if bar_delta <= pd.Timedelta(0):
        raise EvaluationInputError(f"非法 timeframe: {raw!r}")

    factor = float(pd.Timedelta(days=YEAR_DAYS) / bar_delta)
    source = f"configured_timeframe:{tf}"

    # 与 "bars_per_day(tf) * 365" 必须一致（同一年化定义的两条推导路径）。
    derived = float(utils.annualization_factor(tf, days_per_year=YEAR_DAYS))
    if not math.isclose(factor, derived, rel_tol=1e-12):
        raise EvaluationInputError(
            f"年化推导自相矛盾: {factor} (365/bar_delta) != {derived} (bars_per_day*365)"
        )

    observed: float | None = None
    agreement: bool | None = None
    note: str | None = None
    if index is not None:
        obs_delta = _infer_bar_delta(index)
        if obs_delta is not None:
            observed = float(pd.Timedelta(days=YEAR_DAYS) / obs_delta)
            agreement = math.isclose(observed, factor, rel_tol=1e-12)
            if not agreement:
                note = (
                    "观测索引推断的年化因子与配置 timeframe 不一致；"
                    "权威值取配置 timeframe。可能存在缺失 bar 或不规则采样。"
                )
    return AnnualizationInfo(
        timeframe=tf,
        factor=factor,
        source=source,
        bar_delta_seconds=float(bar_delta.total_seconds()),
        observed_factor=observed,
        agreement=agreement,
        agreement_note=note,
        timeframe_input=raw,
        timeframe_normalized=(tf != raw),
    )


# ======================================================================
# 输入契约
# ======================================================================


@dataclass(frozen=True)
class EvaluationInput:
    """评估引擎的**唯一**输入契约。

    只包含仓库真实可产出的数据（见设计 §4）。不含任何「听起来有用」的发明字段。
    """

    # ---- 时序数据（必填） ----
    equity: pd.Series
    returns: pd.Series

    # ---- 资金（必填，授权 §13） ----
    starting_capital: float

    # ---- 段身份（必填） ----
    segment: str

    # ---- 交易明细（条件必填） ----
    trades: pd.DataFrame | None = None

    # ---- 声明区间（可选，用于一致性断言） ----
    declared_range: utils.TimeRange | None = None

    # ---- 结束资金（可选；默认取 equity[-1]） ----
    ending_capital: float | None = None

    # ---- 年化（可选；默认由 timeframe 解析） ----
    timeframe: str | None = None

    # ---- 附加上下文（指标回显用） ----
    fees_rate: float | None = None
    slippage_rate: float | None = None

    # ---- 派生（由 __post_init__ 填充，不参与相等性） ----
    _bar_delta: pd.Timedelta | None = field(default=None, compare=False, repr=False)
    _annualization: AnnualizationInfo | None = field(default=None, compare=False, repr=False)

    # --------------------------------------------------------------
    @property
    def bar_delta(self) -> pd.Timedelta:
        if self._bar_delta is None:
            d = _infer_bar_delta(self.equity.index)
            if d is None:
                raise EvaluationInputError("无法从 equity 索引推断 bar 间隔")
            object.__setattr__(self, "_bar_delta", d)
        return self._bar_delta  # type: ignore[return-value]

    @property
    def start_date(self) -> pd.Timestamp:
        return pd.Timestamp(self.equity.index[0])

    @property
    def end_date(self) -> pd.Timestamp:
        return pd.Timestamp(self.equity.index[-1])

    @property
    def observations(self) -> int:
        return int(len(self.equity))

    def resolved_ending_capital(self) -> float:
        if self.ending_capital is not None:
            return float(self.ending_capital)
        return float(self.equity.iloc[-1])

    def annualization(self) -> AnnualizationInfo:
        if self._annualization is None:
            if not self.timeframe:
                raise EvaluationInputError(
                    "timeframe 未提供：无法解析年化口径（授权 §3 禁止从索引推断权威年化）"
                )
            info = resolve_annualization(self.timeframe, self.equity.index)
            object.__setattr__(self, "_annualization", info)
        return self._annualization  # type: ignore[return-value]


@dataclass(frozen=True)
class EvaluationContext:
    """版本锚 + 相位 + 层级。**来自外部注入，不由评估层推断。**"""

    timeframe: str
    symbol: str
    data_version: str
    configuration_version: str
    code_version: str
    phase: str
    #: 协议 §4 的 ``evaluation_tier``：**必须由人工在评估开始前声明**。
    #: 默认 ``None`` = 未声明（配套 ``evaluation_tier_status=NOT_PERFORMED``）。
    #: **不得**用内部层级名（``CORE`` 等）代填 —— 见 ``validate_protocol_evaluation_tier``。
    evaluation_tier: str | None = PROTOCOL_EVALUATION_TIER
    #: 内部层级（本阶段实现了哪一组评估组件）。**与协议 §4 的 ``evaluation_tier``
    #: 不是同一概念**，只作为独立字段暴露，便于审计「本阶段能力边界」。
    internal_metric_tier: str = INTERNAL_METRIC_TIER
    experiment_id: str | None = None
    strategy_version: str | None = None
    code_version_scope: tuple[str, ...] | None = None

    def __post_init__(self) -> None:
        # fail-closed：非协议取值不得进入正式 ``evaluation_tier``（C1 裁定）。
        validate_protocol_evaluation_tier(self.evaluation_tier)

    def to_dict(self) -> dict[str, Any]:
        return {
            "experiment_id": self.experiment_id,
            "strategy_version": self.strategy_version,
            "data_version": self.data_version,
            "configuration_version": self.configuration_version,
            "code_version": self.code_version,
            "code_version_scope": list(self.code_version_scope or ()),
            "phase": self.phase,
            "evaluation_tier": self.evaluation_tier,
            "internal_metric_tier": self.internal_metric_tier,
            "timeframe": self.timeframe,
            "symbol": self.symbol,
        }


@dataclass(frozen=True)
class FreezeDeclaration:
    """冻结声明（`data-pool.md` §6 的 6 项 + Experiment ID）。

    OOS 在 ``FROZEN_EVALUATION`` 相被消费前**必须**提供，且 6 项全为 True。
    """

    strategy_frozen: bool = False
    parameters_frozen: bool = False
    data_processing_frozen: bool = False
    execution_assumptions_frozen: bool = False
    transaction_costs_frozen: bool = False
    universe_frozen: bool = False
    experiment_id: str = ""

    REQUIRED_FIELDS: tuple[str, ...] = (
        "strategy_frozen",
        "parameters_frozen",
        "data_processing_frozen",
        "execution_assumptions_frozen",
        "transaction_costs_frozen",
        "universe_frozen",
    )

    def missing(self) -> list[str]:
        return [f for f in self.REQUIRED_FIELDS if not getattr(self, f)]

    def is_complete(self) -> bool:
        return not self.missing() and bool(self.experiment_id.strip())

    def to_dict(self) -> dict[str, Any]:
        d = {f: bool(getattr(self, f)) for f in self.REQUIRED_FIELDS}
        d["experiment_id"] = self.experiment_id
        d["missing"] = self.missing()
        d["complete"] = self.is_complete()
        return d


# ======================================================================
# 校验
# ======================================================================


def validate_input(inp: EvaluationInput) -> list[str]:
    """返回错误列表（空 = 合法）。**只读、不修改输入、不抛异常。**

    调用方决定「报错即拒绝」还是「降级记录」。
    """
    errors: list[str] = []

    # ---- starting_capital：必填且必须为有限正数 ----
    # Q5 / NR-8：**不使用 float("nan") 作哨兵**。哨兵 NaN 有两个问题：
    #   ① 它是全项目唯一被构造出来的 NaN，一旦被复制/透传就会变成「静默失败」的种子；
    #   ② 非数值输入会被 `except` 记一次错、再被 `not isfinite` 记第二次（重复报错）。
    # 改为显式 `None` 分支：控制流靠「是否解析成功」表达，不靠数值魔法。
    sc: float | None
    try:
        sc = float(inp.starting_capital)
    except Exception:
        errors.append(f"{ReasonCode.MISSING_STARTING_CAPITAL.value}: starting_capital 非数值")
        sc = None
    if sc is None:
        pass  # 已记录「非数值」，不重复追加
    elif not math.isfinite(sc):
        errors.append(f"{ReasonCode.MISSING_STARTING_CAPITAL.value}: starting_capital 非有限")
    elif sc <= 0:
        errors.append(f"{ReasonCode.MISSING_STARTING_CAPITAL.value}: starting_capital 必须 > 0")

    # ---- segment ----
    if inp.segment not in Segment.ALL:
        errors.append(f"{ReasonCode.INVALID_INPUT.value}: 未知 segment={inp.segment!r}")

    # ---- equity ----
    eq = inp.equity
    if not isinstance(eq, pd.Series):
        errors.append(f"{ReasonCode.INVALID_INPUT.value}: equity 必须是 pd.Series")
        return errors
    if len(eq) == 0:
        errors.append(f"{ReasonCode.EMPTY_SERIES.value}: equity 为空")
        return errors
    if not isinstance(eq.index, pd.DatetimeIndex):
        errors.append(
            f"{ReasonCode.INVALID_INPUT.value}: equity 索引必须是 DatetimeIndex（实际 {type(eq.index).__name__}）"
        )
        return errors
    if eq.index.tz is None:
        errors.append(f"{ReasonCode.NAIVE_TIMESTAMP.value}: equity 索引必须 tz-aware UTC")
    if not eq.index.is_monotonic_increasing:
        errors.append(f"{ReasonCode.NON_MONOTONIC_INDEX.value}: equity 索引非单调递增")
    if eq.index.has_duplicates:
        errors.append(f"{ReasonCode.DUPLICATE_INDEX.value}: equity 索引含重复时间戳")
    eqf = pd.to_numeric(eq, errors="coerce")
    if eqf.isna().any() or not np.isfinite(eqf.to_numpy(dtype="float64")).all():
        errors.append(f"{ReasonCode.NON_FINITE_INPUT.value}: equity 含 NaN/inf")

    # ---- returns ----
    rt = inp.returns
    if not isinstance(rt, pd.Series):
        errors.append(f"{ReasonCode.INVALID_INPUT.value}: returns 必须是 pd.Series")
    else:
        if len(rt) != len(eq):
            errors.append(
                f"{ReasonCode.INVALID_INPUT.value}: returns 长度({len(rt)}) != equity 长度({len(eq)})"
            )
        if not rt.index.equals(eq.index):
            errors.append(f"{ReasonCode.INVALID_INPUT.value}: returns 索引与 equity 不一致")
        rtf = pd.to_numeric(rt, errors="coerce")
        # NaN 允许（会被 dropna），但 inf 不允许
        inf_mask = np.isinf(rtf.to_numpy(dtype="float64"))
        if inf_mask.any():
            errors.append(f"{ReasonCode.NON_FINITE_INPUT.value}: returns 含 inf")

    # ---- trades ----
    if inp.trades is not None:
        if not isinstance(inp.trades, pd.DataFrame):
            errors.append(f"{ReasonCode.INVALID_INPUT.value}: trades 必须是 pd.DataFrame")
        else:
            missing = [c for c in TRADE_REQUIRED_COLUMNS if c not in inp.trades.columns]
            if missing:
                errors.append(
                    f"{ReasonCode.MISSING_TRADE_COLUMN.value}: trades 缺少必需列 {missing}"
                )

    # ---- declared_range 一致性（警告级，不阻断） ----
    if inp.declared_range is not None and len(eq) > 0:
        if not inp.declared_range.contains(pd.Timestamp(eq.index[0])):
            errors.append(
                f"{ReasonCode.INVALID_INPUT.value}: 实测起点 {eq.index[0]} 不在声明区间 "
                f"{inp.declared_range} 内"
            )

    return errors


def derive_returns_from_equity(
    equity: "pd.Series | None", close: pd.Series
) -> pd.Series:
    """从**实际权益曲线**反推逐 bar 收益率；``equity is None`` 时退回买入并持有。

    P11-D1 修复（2026-09-25）
    -------------------------
    缺陷：``evaluate_true_oos`` / ``run_is_validate`` 接受 ``equity=`` 注入真实
    策略权益，但内部**始终**写 ``returns = close.pct_change().fillna(0.0)``
    （标的买入并持有）。后果是同一份产出里：

    - 消费 ``equity`` 的指标（``total_return`` / ``cagr`` / ``max_drawdown`` /
      ``calmar`` / 回撤族 / ``exposure``）= **策略的**；
    - 消费 ``returns`` 的指标（``sharpe`` / ``sortino`` / ``volatility`` /
      ``downside_deviation`` / 矩族）= **标的买入并持有的**。

    读者会把后者当成策略的风险调整收益 —— 那是错的（实测量级差 6 个数量级）。

    语义
    ----
    - ``equity is not None`` → ``equity.pct_change().fillna(0.0)``。首 bar 无前值，
      与既有 ``close.pct_change()`` 一样记 ``0.0``（不是「策略未持仓」，而是
      「无可用前值」——两者在首 bar 上恰好都应为 0）。
    - ``equity is None`` → **保持既有行为不变**：``close.pct_change().fillna(0.0)``
      （代理权益 = 买入并持有，两个序列同源，本就不存在断链）。

    返回值的索引与 ``equity``（给出时）逐位一致，因此仍满足
    :func:`validate_input` 对 ``returns`` 索引的一致性要求。
    """
    src = equity if equity is not None else close
    s = pd.Series(src, dtype="float64")
    return s.pct_change().fillna(0.0)


def build_input_from_arrays(
    *,
    equity: pd.Series,
    returns: pd.Series,
    starting_capital: float,
    segment: str,
    trades: pd.DataFrame | None = None,
    declared_range: utils.TimeRange | None = None,
    timeframe: str | None = None,
    fees_rate: float | None = None,
    slippage_rate: float | None = None,
) -> EvaluationInput:
    """构造 ``EvaluationInput``（便利函数，便于测试与 adapter 复用）。"""
    return EvaluationInput(
        equity=equity,
        returns=returns,
        starting_capital=float(starting_capital),
        segment=segment,
        trades=trades,
        declared_range=declared_range,
        ending_capital=float(equity.iloc[-1]) if len(equity) else None,
        timeframe=timeframe,
        fees_rate=fees_rate,
        slippage_rate=slippage_rate,
    )


#: 供外部引用（避免重复定义）
METRIC_STATUS_COMPLETED = MetricStatus.COMPLETED.value
