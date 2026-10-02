"""Trial Ledger —— **只追加的研究历史权威记录**。

为什么需要它（审计 CF-3 / B3 / 报告 §14）
------------------------------------------------------------------
Phase 1 审计确认：项目**没有任何**在语义上等于 Trial Count 的记录。

  - ``experiments/walk_forward_<method>_is_trials.csv``：文件名**只取决于 method**
    ⇒ 第二次运行**覆盖**第一次的全部试验行；
  - **没有 ``experiment_id`` 列** ⇒ 无法把试验归属到实验；
  - ``results.tsv`` 只有每实验的**聚合量**，没有 trial 级记录、没有分项计数。

后果：DSR / Multiple Testing 的核心输入 ``N``（试验次数）不存在。
**「N 是多少」在统计层是第一个要回答的问题，而它在产物体系里无处可查。**

本模块提供**权威来源**：一张只追加的账本，一次运行一行、一 trial 一行。

三条不可让步的原则（任务书 §5 / §6）
------------------------------------------------------------------
1. **只追加，永不覆盖**：``append`` 以 ``"a"`` 模式写，header 仅在文件为空时写入。
   行数只能单调增加 —— 这正是「历史不可被销毁」的可检验形式。
2. **每个 trial 必须可归属**：含 ``experiment_id`` / ``run_id`` / ``trial_id`` /
   版本锚（strategy / configuration / data / code）/ 时间戳 / 状态。
3. **不猜造历史**：既有产物无法恢复的 trial 历史，只能标
   ``UNKNOWN`` / ``PARTIAL``（见 ``historical_assessment``）。**绝不补造 trial_id。**

Trial Count 的定义（任务书 §5「最重要原则」）
------------------------------------------------------------------
    Trial Count = **已尝试的 trial 总数**，不是「最终选中的策略数」。
若某次搜索试探了 001..500 并选中 500，则 ``Trial Count = 500``。

因此账本把 ``COMPLETED`` / ``FAILED`` / ``REJECTED`` / ``INVALID`` / ``ABORTED``
**全部计入** ``executed_trials``，并额外给出 ``selected_trials``（=1 per window）
与 ``valid_trials``（通过门槛者）—— 分子分母都显式，不留给读者猜。
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Iterable, Sequence

import pandas as pd

__all__ = [
    "LEDGER_SCHEMA_VERSION",
    "TrialStatus",
    "TrialRecord",
    "TrialLedger",
    "historical_assessment",
    "HISTORICAL_COUNT_UNKNOWN",
    "HISTORICAL_COUNT_PARTIAL",
    "TRIAL_LEDGER",
    "TRIAL_LEDGER_FILENAME",
    "DSR_N_DEFINITION_VERSION",
    "DSR_N_DEFINITION",
    "TrialKind",
    "TRIAL_KIND_MATRIX",
    "TrialKindSpec",
    "TRIAL_KIND_MONTE_CARLO",
    "TRIAL_KIND_SINGLE_IS_BACKTEST",
    "TRIAL_KIND_OOS_EVALUATION",
    "trial_kind_spec",
    "classify_operation",
    "trial_kind_matrix_documentation",
    "dsr_n_from_ledger",
    "five_counts",
]

#: 账本结构版本（独立于 EVAL schema / METRICS 版本演进）。
#: 1.1.0（2026-09-25）：按协议 §20.2 / IR-6 **additive** 扩展，
#: 新增 ``counts_toward_dsr_n`` / ``selection_opportunity`` /
#: ``parent_experiment_id`` / ``strategy_id`` / ``protocol_version`` /
#: ``search_space_version`` / ``evaluation_type`` / ``modification_reason``
#: 八列（正是 §20.3 登记的缺失项）。旧记录仍可读（列缺失 -> 空串）。
#: 1.3.0（2026-09-26）：协议 §21quinquies **additive** 增加通用
#: ``evidence_status`` 列（「这条已发生记录应如何被解读」的元数据；
#: 留空 = 无附加保留）。既有 272 行由 ``_migrate_header_if_needed`` 补空串。
LEDGER_SCHEMA_VERSION = "TRIAL-LEDGER-1.3.0"

#: 生产账本的**规范文件名**（协议 §20.1：Append-only TSV，**不建 JSON**）。
TRIAL_LEDGER_FILENAME: str = "trial_ledger.tsv"

#: 生产账本相对项目根的路径。
TRIAL_LEDGER: str = f"experiments/{TRIAL_LEDGER_FILENAME}"

#: 历史 trial 计数无法完整恢复时的两种诚实标记
HISTORICAL_COUNT_UNKNOWN = "UNKNOWN"
HISTORICAL_COUNT_PARTIAL = "PARTIAL"


class TrialStatus(str, Enum):
    """trial 生命周期状态。**不允许只记录成功者**。"""

    #: 跑完并产出指标
    COMPLETED = "COMPLETED"
    #: 跑完但**未通过门槛**（如 ``trades < min_trades_is``）—— 这是「被拒绝」，不是「失败」
    REJECTED = "REJECTED"
    #: 计算过程出错（异常 / 回测失败）
    FAILED = "FAILED"
    #: 结果违反指标契约（出现 NaN / 缺必需字段）
    INVALID = "INVALID"
    #: 运行被中途终止（如相位门拒绝、进程中断）—— trial 未完成
    ABORTED = "ABORTED"


#: 所有状态（用于计数与断言「全部状态都出现，缺者为 0」）
ALL_TRIAL_STATUSES: tuple[str, ...] = tuple(s.value for s in TrialStatus)


class TrialKind(str, Enum):
    """协议 §2.4 **Trial Definition Matrix** 的 13 类操作（T-01…T-13）。

    这是协议已经裁定的分类，**实现不得自行推断**（§2.5）。
    每个 kind 的三项布尔属性与 ``counts_toward_dsr_n`` 由
    :data:`TRIAL_KIND_MATRIX` 固定，任何实现改动都必须先改协议。
    """

    #: 单次 IS 网格回测（固定窗、固定组合）
    T01_SINGLE_IS_BACKTEST = "T-01"
    #: WFO 逐窗参数搜索（一窗内全部组合；展开为 T-01 集合）
    T02_WFO_PER_WINDOW_SEARCH = "T-02"
    #: WFO 窗口本身 —— **不是** trial（窗口是属性，不是主体）
    T03_WFO_WINDOW = "T-03"
    #: Multiple Testing 的假设检验 —— **消费** N，不产生 N
    T04_MULTIPLE_TESTING_TEST = "T-04"
    #: DSR 的一次计算 —— 统计校正，不产生新的选择机会
    T05_DSR_COMPUTATION = "T-05"
    #: Monte Carlo 单次重采样 —— 对**同一**策略的分布刻画
    T06_MONTE_CARLO_RESAMPLE = "T-06"
    #: Parameter Stability 单次邻域扰动 —— 每个扰动点是独立参数候选
    T07_PARAM_STABILITY_PERTURBATION = "T-07"
    #: Regime 分层分析 —— 对既有结果的重切分
    T08_REGIME_STRATIFICATION = "T-08"
    #: Stress 单次场景回测 —— 合成扰动，不参与参数选择
    T09_STRESS_SCENARIO = "T-09"
    #: Concentration 分析 —— 分析而非实验
    T10_CONCENTRATION_ANALYSIS = "T-10"
    #: OOS 单次终局评估（P3）—— 终局消费，只读一次
    T11_OOS_FINAL_EVALUATION = "T-11"
    #: 定稿重跑 / 复现跑 —— 复现不产生新假设
    T12_FINAL_RERUN_REPRODUCTION = "T-12"
    #: 历史不可恢复项（账本建立前）—— **禁止补造**（§3.3）
    T13_HISTORICAL_UNRECOVERABLE = "T-13"


@dataclass(frozen=True)
class TrialKindSpec:
    """T-xx 的五行裁定（协议 §2.4 一行的机器可读形式）。"""

    kind: str
    operation: str
    is_execution: bool
    is_trial: bool
    is_selection_opportunity: bool
    counts_toward_dsr_n: bool | None
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "trial_kind": self.kind,
            "operation": self.operation,
            "is_execution": self.is_execution,
            "is_trial": self.is_trial,
            "is_selection_opportunity": self.is_selection_opportunity,
            "counts_toward_dsr_n": self.counts_toward_dsr_n,
            "reason": self.reason,
        }


#: **协议 §2.4 的唯一权威转写**（T-01…T-13）。
#:
#: ⚠️ 改这张表 = 改协议。实现层不得在这里「顺手调一个布尔值」——
#: 需要变更必须先有新的协议裁定，然后同步改本表与 §2.4。
#:
#: ``T-13`` 的 ``counts_toward_dsr_n`` 是 ``None``（= **UNKNOWN**），
#: 不是 ``False`` —— 「不知道」和「明确不算」是两件事，折叠它们
#: 就是 §3.4 禁止的「补造历史 N」。
TRIAL_KIND_MATRIX: dict[str, TrialKindSpec] = {
    TrialKind.T01_SINGLE_IS_BACKTEST.value: TrialKindSpec(
        kind="T-01",
        operation="单次 IS 网格回测（固定窗、固定组合）",
        is_execution=True,
        is_trial=True,
        is_selection_opportunity=True,
        counts_toward_dsr_n=True,
        reason="单次参数候选评估，直接影响选择",
    ),
    TrialKind.T02_WFO_PER_WINDOW_SEARCH.value: TrialKindSpec(
        kind="T-02",
        operation="WFO 逐窗参数搜索（一窗内全部组合）",
        is_execution=True,
        is_trial=True,
        is_selection_opportunity=True,
        counts_toward_dsr_n=True,
        reason="每组合都是独立选择机会（展开为 T-01 集合）",
    ),
    TrialKind.T03_WFO_WINDOW.value: TrialKindSpec(
        kind="T-03",
        operation="WFO 窗口本身（window）",
        is_execution=False,
        is_trial=False,
        is_selection_opportunity=False,
        counts_toward_dsr_n=False,
        reason="窗口是 Trial 的**属性**（window_id），不是主体",
    ),
    TrialKind.T04_MULTIPLE_TESTING_TEST.value: TrialKindSpec(
        kind="T-04",
        operation="Multiple Testing 的假设检验",
        is_execution=True,
        is_trial=False,
        is_selection_opportunity=False,
        counts_toward_dsr_n=False,
        reason="它**消费** N，**不产生** N",
    ),
    TrialKind.T05_DSR_COMPUTATION.value: TrialKindSpec(
        kind="T-05",
        operation="DSR 的一次计算",
        is_execution=True,
        is_trial=False,
        is_selection_opportunity=False,
        counts_toward_dsr_n=False,
        reason="统计校正，不产生新的选择机会",
    ),
    TrialKind.T06_MONTE_CARLO_RESAMPLE.value: TrialKindSpec(
        kind="T-06",
        operation="Monte Carlo 单次重采样",
        is_execution=True,
        is_trial=False,
        is_selection_opportunity=False,
        counts_toward_dsr_n=False,
        reason=(
            "重采样是对**同一**策略的分布刻画，不产生新假设；"
            "若计入会把 N 抬到失真（10^4 量级）"
        ),
    ),
    TrialKind.T07_PARAM_STABILITY_PERTURBATION.value: TrialKindSpec(
        kind="T-07",
        operation="Parameter Stability 单次邻域扰动",
        is_execution=True,
        is_trial=True,
        is_selection_opportunity=True,
        counts_toward_dsr_n=True,
        reason="每个扰动点是**独立参数候选**，构成真实的参数选择空间",
    ),
    TrialKind.T08_REGIME_STRATIFICATION.value: TrialKindSpec(
        kind="T-08",
        operation="Regime 分层分析",
        is_execution=True,
        is_trial=False,
        is_selection_opportunity=False,
        counts_toward_dsr_n=False,
        reason="是对既有结果的重切分，不产生新候选",
    ),
    TrialKind.T09_STRESS_SCENARIO.value: TrialKindSpec(
        kind="T-09",
        operation="Stress 单次场景回测",
        is_execution=True,
        is_trial=False,
        is_selection_opportunity=False,
        counts_toward_dsr_n=False,
        reason="场景是**合成扰动**，不参与参数选择",
    ),
    TrialKind.T10_CONCENTRATION_ANALYSIS.value: TrialKindSpec(
        kind="T-10",
        operation="Concentration 分析",
        is_execution=True,
        is_trial=False,
        is_selection_opportunity=False,
        counts_toward_dsr_n=False,
        reason="分析而非实验",
    ),
    TrialKind.T11_OOS_FINAL_EVALUATION.value: TrialKindSpec(
        kind="T-11",
        operation="OOS 单次终局评估（P3）",
        is_execution=True,
        is_trial=False,
        is_selection_opportunity=False,
        counts_toward_dsr_n=False,
        reason="终局**消费**，不产生候选；且只读一次",
    ),
    TrialKind.T12_FINAL_RERUN_REPRODUCTION.value: TrialKindSpec(
        kind="T-12",
        operation="定稿重跑 / 复现跑",
        is_execution=True,
        is_trial=False,
        is_selection_opportunity=False,
        counts_toward_dsr_n=False,
        reason="复现不产生新假设",
    ),
    TrialKind.T13_HISTORICAL_UNRECOVERABLE.value: TrialKindSpec(
        kind="T-13",
        operation="历史不可恢复项（账本建立前）",
        is_execution=False,
        is_trial=False,
        is_selection_opportunity=False,
        counts_toward_dsr_n=None,  # UNKNOWN —— 既不是 True 也不是 False
        reason="**禁止补造**（§3.3）",
    ),
}

#: ``T-06``（Monte Carlo）的显式常量，供测试与调用方引用（禁止魔法字符串）。
TRIAL_KIND_MONTE_CARLO: str = TrialKind.T06_MONTE_CARLO_RESAMPLE.value

#: ``T-01``（单次 IS 回测）的显式常量。
TRIAL_KIND_SINGLE_IS_BACKTEST: str = TrialKind.T01_SINGLE_IS_BACKTEST.value

#: ``T-11``（OOS 单次终局评估）的显式常量 —— 由 §2.4 裁定**不计入** N。
TRIAL_KIND_OOS_EVALUATION: str = TrialKind.T11_OOS_FINAL_EVALUATION.value


def trial_kind_spec(kind: str) -> TrialKindSpec:
    """按 ``trial_kind`` 取协议 §2.4 的裁定行。

    Raises:
        KeyError: 未登记的操作类型 —— **fail-closed**（§2.5：不得由实现者
            自行推断未登记操作的归类；遇到未知 kind 只能拒绝，不能默认放行）。
    """
    k = str(kind or "").strip()
    if k not in TRIAL_KIND_MATRIX:
        raise KeyError(
            f"未登记的 trial_kind={k!r} —— 协议 §2.4 的 13 类操作之外的操作"
            "不得由实现者自行推断归类（§2.5）。请先取得新的协议裁定。"
        )
    return TRIAL_KIND_MATRIX[k]


def classify_operation(kind: str) -> dict[str, Any]:
    """返回该操作的五项裁定（``is_execution`` / ``is_trial`` /
    ``is_selection_opportunity`` / ``counts_toward_dsr_n`` + reason）。

    这是 §2.4 矩阵的查询入口 —— **任何**「这次算不算 N」的判定都必须
    经过这里，不得在调用方写死布尔值。
    """
    return trial_kind_spec(kind).to_dict()


def trial_kind_matrix_documentation() -> dict[str, Any]:
    """矩阵的机器可读文档（供测试与报告引用，防实现与协议漂移）。"""
    return {
        "protocol_section": "§2.4 Trial Definition Matrix",
        "n_kinds": len(TRIAL_KIND_MATRIX),
        "dsr_n_counts_kinds": sorted(
            k for k, s in TRIAL_KIND_MATRIX.items() if s.counts_toward_dsr_n is True
        ),
        "non_counting_kinds": sorted(
            k for k, s in TRIAL_KIND_MATRIX.items() if s.counts_toward_dsr_n is False
        ),
        "unknown_kinds": sorted(
            k for k, s in TRIAL_KIND_MATRIX.items() if s.counts_toward_dsr_n is None
        ),
        "kinds": {k: s.to_dict() for k, s in TRIAL_KIND_MATRIX.items()},
    }

#: 列顺序（固定；header 只写一次，追加时顺序必须一致）。
#:
#: 1.1.0（2026-09-25）：按 §20.2 补齐 IR-6 登记的 8 个缺失列，见尾部
#: ``# ---- IR-6 补齐`` 区块。**additive**：旧账本（1.0.0，30 列）仍可读，
#: 缺失列读回为空串；新账本写出 38 列。
#:
#: 1.2.0（2026-09-25）：横截面基础设施轮（P13）新增**通用参数槽**与
#: **横截面参数列**，解决 P11-D2 / P11-D3。仍然 **additive**：1.0.0 / 1.1.0
#: 账本仍可读（缺失列读回为空串）；新账本写出 47 列。
#: 关键点：``params_json`` 是**任意策略参数的通用槽**（不再把参数硬塞进
#: ``fast_window``/``slow_window`` 这两个语义专属列），
#: ``params_json_hash`` 是它与 ``param_hash`` 的一致性锚（防「写了 JSON 却
#: 与指纹不符」）。横截面专属列见尾部 ``# ---- P13 横截面`` 区块。
LEDGER_COLUMNS: tuple[str, ...] = (
    "ledger_schema_version",
    "logged_at_utc",
    "experiment_id",
    "run_id",
    "trial_id",
    "trial_kind",
    "window_id",
    "method",
    "strategy_version",
    "configuration_version",
    "data_version",
    "code_version",
    "phase",
    "segment",
    "fast_window",
    "slow_window",
    "param_hash",
    "status",
    "reason",
    "eligible",
    "is_selected",
    "sharpe",
    "total_return",
    "max_drawdown",
    "trades",
    "win_rate",
    "trade_basis",
    "metric_status_json",
    "config_hash",
    "source_artifact",
    # ---- IR-6 补齐（§20.3 登记的缺失项；additive，2026-09-25）----
    "counts_toward_dsr_n",
    "selection_opportunity",
    "parent_experiment_id",
    "strategy_id",
    "protocol_version",
    "search_space_version",
    "evaluation_type",
    "modification_reason",
    # ---- P13 横截面（additive，2026-09-25；解决 P11-D2 / P11-D3）----
    #: 任意策略参数的**通用 JSON 槽**（解决 P11-D3）：不再要求参数适配
    #: ``fast_window`` / ``slow_window`` 的语义。对双窗口策略可留空（沿用旧列）。
    "params_json",
    #: ``sha256(canonical_json(parsed(params_json)))`` 前 16 位 —— **仅**当
    #: ``params_json`` 非空时填写，且必须等于 ``param_hash``（一致性锚）。
    "params_json_hash",
    #: 横截面：排序/信号计算窗口（bar 数）。非横截面策略留空。
    "ranking_window",
    #: 横截面：多空分组数（quantile / bucket 数）。非横截面策略留空。
    "n_quantiles",
    #: 横截面：调仓频率（如 ``"1h"`` / ``"1D"``）。非横截面策略留空。
    "rebalance_frequency",
    #: 横截面：universe 定义的**引用**（如 ``"configs/universe.yaml"``）。
    "universe_ref",
    #: 横截面：universe 的**内容指纹**（``universe.yaml`` 的 sha256），
    #: 保证「同一 universe_id 在不同时刻指向不同标的集」可被发现。
    "universe_hash",
    #: 横截面：本 trial 实际使用的标的数（组合成员数）。
    "universe_size",
    #: 横截面：多空权重方案（如 ``"equal_weight"`` / ``"inverse_vol"``）。
    "weighting",
    # ---- 协议 §21quinquies（additive，2026-09-26）----
    #: **证据解读状态**（通用元数据，非评估结果）：回答「这条已发生的 trial
    #: 记录应如何被解读」，而非「它是否发生过 / 是否合法」。
    #: 留空 = 无附加保留（= ``TRUSTED``）。当前受控取值见
    #: ``evaluation.governance.EVIDENCE_STATUS_VALUES``（``TRUSTED`` /
    #: ``UNTRUSTED_REFERENCE``）。**该字段不参与任何判定、不影响 dsr_n。**
    "evidence_status",
)


def param_hash(params: dict[str, Any]) -> str:
    """参数组合的稳定指纹（用于去重与「有效独立试验数」估计）。"""
    payload = json.dumps(params, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


@dataclass
class TrialRecord:
    """一个 trial 的账本行。字段与 ``LEDGER_COLUMNS`` 一一对应。"""

    experiment_id: str
    run_id: str
    trial_id: str
    status: str
    trial_kind: str = "IS_SEARCH"
    window_id: str | None = None
    method: str | None = None
    strategy_version: str | None = None
    configuration_version: str | None = None
    data_version: str | None = None
    code_version: str | None = None
    phase: str | None = None
    segment: str | None = None
    fast_window: int | None = None
    slow_window: int | None = None
    param_hash: str | None = None
    reason: str | None = None
    eligible: bool | None = None
    is_selected: bool = False
    sharpe: float | None = None
    total_return: float | None = None
    max_drawdown: float | None = None
    trades: int | None = None
    win_rate: float | None = None
    trade_basis: str | None = None
    metric_status_json: str | None = None
    config_hash: str | None = None
    source_artifact: str | None = None
    logged_at_utc: str | None = None
    ledger_schema_version: str = LEDGER_SCHEMA_VERSION
    # ---- IR-6 补齐（协议 §20.2）----
    #: 该 trial 是否计入 DSR N。**权威来源是 §2.4 矩阵**，不由调用方自由填写：
    #: 写入前请用 ``trial_kind_spec(kind).counts_toward_dsr_n`` 取值，或直接用
    #: :meth:`TrialLedger.record_trial`（它自己查矩阵）。
    counts_toward_dsr_n: bool | None = None
    #: 该行是否构成一次**选择机会**（§2.4 的 ``is_selection_opportunity``）。
    selection_opportunity: bool | None = None
    parent_experiment_id: str | None = None
    strategy_id: str | None = None
    protocol_version: str | None = None
    search_space_version: str | None = None
    evaluation_type: str | None = None
    modification_reason: str | None = None
    # ---- P13 横截面（协议 §20 additive；解决 P11-D2 / P11-D3）----
    #: 任意策略参数的**通用 JSON 槽**。对非双窗口策略，把完整规范参数写在这里，
    #: 不再硬塞进 ``fast_window`` / ``slow_window``。
    params_json: str | None = None
    #: ``params_json`` 的规范化指纹，必须与 ``param_hash`` 一致（一致性锚）。
    params_json_hash: str | None = None
    ranking_window: int | None = None
    n_quantiles: int | None = None
    rebalance_frequency: str | None = None
    universe_ref: str | None = None
    universe_hash: str | None = None
    universe_size: int | None = None
    weighting: str | None = None
    # ---- 协议 §21quinquies（additive，2026-09-26）----
    #: 证据解读状态（通用元数据）：``None`` / 空串 = 无附加保留。
    #: **不影响** ``counts_toward_dsr_n`` / ``selection_opportunity`` / 任何判定。
    evidence_status: str | None = None

    def __post_init__(self) -> None:
        # 一致性锚（fail-closed）：只要 ``params_json`` 非空，它解析出的规范指纹
        # 必须与 ``param_hash`` 相符 —— 否则「写了参数却与指纹不符」会静默通过。
        # 这是 P11-D3「参数需从指纹反解」缺陷的修复落点：**正向可读**且**自洽**。
        if self.params_json:
            canonical = param_hash(json.loads(self.params_json))
            if self.params_json_hash is None:
                object.__setattr__(self, "params_json_hash", canonical)
            elif self.params_json_hash != canonical:
                raise ValueError(
                    f"params_json_hash={self.params_json_hash!r} 与 "
                    f"canonical_json(params_json) 的指纹 {canonical!r} 不符"
                )
            if self.param_hash is not None and self.param_hash != canonical:
                raise ValueError(
                    f"param_hash={self.param_hash!r} 与 params_json 的指纹 "
                    f"{canonical!r} 不符 —— 「参数原文」与「参数指纹」必须同源"
                )

    def to_row(self) -> dict[str, Any]:
        d = asdict(self)
        return {c: d.get(c) for c in LEDGER_COLUMNS}


class TrialLedger:
    """只追加的 trial 账本（TSV）。

    **不做防篡改**（与 ``OOSLedger`` 同一立场）：本账本保证的是
    「写入只增不减」与「每行可归属」，不是「拥有文件写权限者无法改history」。
    """

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    # ------------------------------------------------------------------
    def exists(self) -> bool:
        return self.path.is_file()

    def load(self) -> pd.DataFrame:
        if not self.path.is_file() or self.path.stat().st_size == 0:
            return pd.DataFrame(columns=list(LEDGER_COLUMNS))
        return pd.read_csv(self.path, sep="\t", dtype=str, keep_default_na=False)

    # ------------------------------------------------------------------
    # 证据解读标注（协议 §21quinquies，additive 元数据，2026-09-26）
    # ------------------------------------------------------------------
    def evidence_status_of(self, trial_id: str) -> str | None:
        """读回某 trial 的 ``evidence_status``（无标注 / 无该行 ⇒ ``None``）。

        只读、不抛。``None`` / 空串语义 = 无附加保留（= ``TRUSTED``）。
        """
        if not self.path.is_file() or self.path.stat().st_size == 0:
            return None
        # 直接读表头定位列，避免 load() 在旧 schema 上因缺列报错。
        header = self._existing_header() or []
        if "evidence_status" not in header:
            return None
        i_tid = header.index("trial_id")
        i_es = header.index("evidence_status")
        with open(self.path, "r", encoding="utf-8", newline="") as f:
            for line in f.read().splitlines()[1:]:
                cells = line.split("\t")
                if len(cells) > max(i_tid, i_es) and cells[i_tid] == trial_id:
                    val = cells[i_es].strip()
                    return val or None
        return None

    def annotate_evidence_status(
        self,
        *,
        trial_id: str,
        status: str,
        reason: str | None = None,
        references: list[str] | None = None,
    ) -> dict[str, Any]:
        """给**已存在**的 trial 行写 ``evidence_status``（additive 元数据）。

        语义边界（协议 §21quinquies，与 ``OOSLedger.annotate_evidence_status`` 同规格）
        --------------------------------------------------------------------------
        * **只改一个单元格**：目标行的 ``evidence_status`` 列。其余所有行的
          所有单元格、以及目标行的**其余全部列**，必须**逐字节不变** ——
          本方法在写盘前用前后对照强制断言这一点（不符即 ``RuntimeError``，
          fail-closed，绝不落盘）。
        * **不**新增行、**不**删除行、**不**改变行序（append-only 的行集合与
          顺序保持不变）。
        * **不**触碰 ``counts_toward_dsr_n`` / ``trial_kind`` / ``param_hash`` 等
          任何参与判定的列 ⇒ **对 ``dsr_n`` 零影响**。
        * 目标 ``trial_id`` 不存在 ⇒ ``KeyError``（不造行）。

        参数
        ----
        trial_id : str
            目标行（须已存在）。
        status : str
            受控取值（见 ``evaluation.governance.EVIDENCE_STATUS_VALUES``）。
        reason : str | None
            简短原因；``None`` 允许（TSV 单列存不下结构化子对象，原因写入
            审计报告与协议，本列只存受控状态词）。若给出，写入形式为
            ``"<status>"``，原因不入本列以保持列语义单一。
        references : list[str] | None
            兼容形参；TSV 单列不承载，仅供参考（写入审计报告）。

        返回
        ----
        dict
            ``{"trial_id", "evidence_status", "changed_cells", "rows"}``。
        """
        from .evaluation.governance import EVIDENCE_STATUS_VALUES

        st = str(status).strip()
        if st not in EVIDENCE_STATUS_VALUES:
            raise ValueError(
                f"未知 evidence_status={status!r}；仅支持 {EVIDENCE_STATUS_VALUES}"
            )
        if not self.path.is_file() or self.path.stat().st_size == 0:
            raise KeyError(f"EVIDENCE_STATUS_TARGET_NOT_FOUND: 账本不存在或为空")

        header = self._existing_header()
        if header is None:
            raise KeyError("EVIDENCE_STATUS_TARGET_NOT_FOUND: 账本无表头")
        # 若磁盘表头尚无 evidence_status 列，先做 additive 迁移（补列 + 补空串）。
        self._migrate_header_if_needed()
        header = self._existing_header()
        assert header is not None
        if "evidence_status" not in header:
            raise ValueError(
                "账本表头缺少 evidence_status 列且迁移未补上 —— 非 additive schema，拒绝标注"
            )

        i_tid = header.index("trial_id")
        i_es = header.index("evidence_status")

        with open(self.path, "r", encoding="utf-8", newline="") as f:
            raw_lines = f.read().splitlines()
        disk_header = raw_lines[0]
        body = raw_lines[1:]

        found = False
        new_body: list[str] = []
        for line in body:
            cells = line.split("\t")
            if len(cells) > i_tid and cells[i_tid] == trial_id:
                if found:
                    raise ValueError(
                        f"账本中 trial_id={trial_id!r} 出现多次，拒绝标注（归属不唯一）"
                    )
                found = True
                old = cells[i_es] if len(cells) > i_es else ""
                cells = list(cells) + [""] * (len(header) - len(cells))
                cells[i_es] = st
                new_body.append("\t".join(cells))
                _ = old
            else:
                new_body.append(line)
        if not found:
            raise KeyError(
                f"EVIDENCE_STATUS_TARGET_NOT_FOUND: 账本中没有 trial_id={trial_id!r} 的行"
            )

        # ---- 写前不变式：header 不变；除目标单元格外，全部行/列逐字节不变 ----
        new_header = disk_header
        if new_header != raw_lines[0]:
            raise RuntimeError("表头被意外修改，拒绝落盘")
        if len(new_body) != len(body):
            raise RuntimeError("行数被意外改变，拒绝落盘")
        changed_cells = 0
        for old_line, new_line in zip(body, new_body):
            if old_line == new_line:
                continue
            oc, nc = old_line.split("\t"), new_line.split("\t")
            if len(oc) != len(nc):
                raise RuntimeError("某行列数被意外改变，拒绝落盘")
            diffs = [j for j in range(len(oc)) if oc[j] != nc[j]]
            if diffs != [i_es]:
                raise RuntimeError(
                    f"目标行除 evidence_status 外还有列被改动（列索引={diffs}），拒绝落盘"
                )
            changed_cells += 1
        if changed_cells != 1:
            raise RuntimeError(
                f"期望恰好 1 个单元格被改，实际 {changed_cells}，拒绝落盘"
            )

        from . import frozen_preflight as _fp

        _fp.assert_writable(self.path, intent="AUTHORIZED_CURRENT_ROUND")
        # **必须用 newline="\n" 显式关闭换行翻译**（P15-D3）。`Path.write_text()`
        # 在 Windows 上以 text 模式（newline=None）打开，会把每个 `\n` 翻译成
        # `\r\n` —— 结果：即便「逻辑上只改了 1 个单元格」，磁盘上**每一行**的
        # 行尾字节都被改写（实测 3 → 273 个 CRLF），既违反「只改一个单元格」
        # 的最小扰动原则，又让表头末列名带上尾随 `\r`（严格消费者读到
        # `evidence_status\r`）。同一缺陷也存在于 `_migrate_header_if_needed`。
        with open(self.path, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join([new_header] + new_body) + "\n")
        return {
            "trial_id": trial_id,
            "evidence_status": st,
            "changed_cells": changed_cells,
            "rows": len(new_body),
        }

    def _existing_header(self) -> list[str] | None:
        """读回磁盘上的表头（第一行）。文件不存在/为空 → ``None``。"""
        if not self.path.is_file() or self.path.stat().st_size == 0:
            return None
        with open(self.path, "r", encoding="utf-8", newline="") as f:
            first = f.readline()
        if not first:
            return None
        # 兼容 CRLF（旧账本可能以 \r\n 落盘）：本地新写入用 \n，但读回须剥掉 \r，
        # 否则最后一列会带尾随 \r，导致「表头 == LEDGER_COLUMNS」判定永远为假。
        return first.rstrip("\r\n").split("\t")

    def _migrate_header_if_needed(self) -> bool:
        """**表头迁移**（additive / backward compatible，§20.6）。

        P15 实测暴露的缺陷（**P15-D1**）：``append`` 原先**只在文件为空时写表头**
        （``need_header = is_file() or size==0``）。当 schema 由 38 列 additive
        扩到 47 列后，旧账本（38 列表头）收到一条 **47 列**新行 ⇒ 文件变成
        「38 列表头 + 47 列数据行」的结构不一致状态，下一次 ``load()`` 直接
        ``ParserError: Expected 38 fields, saw 47``。

        正解：把旧表头**补齐**到当前 ``LEDGER_COLUMNS``，同时把**每一行既有数据**
        按「缺列填空串」对齐到 47 列。这**不改变任何已有字段的值**（缺列原本就不存在，
        §20.6 允许其读回为空串），因而是 additive 迁移而非数据篡改。

        返回是否发生了迁移（供测试/审计观察）。
        """
        header = self._existing_header()
        if header is None or header == list(LEDGER_COLUMNS):
            return False
        # 既有表头必须**只**含当前列的**有序子序列**（旧 schema 是当前 schema 的前缀），
        # 否则说明发生了**非 additive** 的列重排/改名 —— 必须 fail-closed，不能瞎对齐。
        target = list(LEDGER_COLUMNS)
        if header != target[: len(header)]:
            raise ValueError(
                f"账本表头与当前 LEDGER_COLUMNS 不是「有序前缀」关系，拒绝自动迁移："
                f"磁盘表头={header!r}，期望前缀={target[: len(header)]!r}。"
                "非 additive 的 schema 变更必须单独做 migration 任务（§17.4 / §20.6）。"
            )
        with open(self.path, "r", encoding="utf-8", newline="") as f:
            rows = [ln.rstrip("\r\n") for ln in f.read().splitlines()]
        body = rows[1:]
        n_old = len(header)
        n_new = len(target)
        rewritten = ["\t".join(target)]
        for line in body:
            cells = line.split("\t")
            if len(cells) == n_new:
                rewritten.append(line)  # 已是新 schema（混合态），原样保留
            elif len(cells) == n_old:
                cells = cells + [""] * (n_new - n_old)  # 缺列填空串
                rewritten.append("\t".join(cells))
            else:
                raise ValueError(
                    f"账本数据行列数 {len(cells)} 既非旧 schema({n_old}) 也非"
                    f"新 schema({n_new})，拒绝迁移（行={line[:80]!r}）。"
                )
        # 同 `annotate_evidence_status`：显式 `newline="\n"`，禁止 Windows
        # 文本模式把 `\n` 翻译为 `\r\n`（P15-D3）。迁移只应补列，不应批量
        # 改写既有行的行尾字节。
        with open(self.path, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(rewritten) + "\n")
        return True

    def append(self, records: Sequence[TrialRecord]) -> int:
        """追加写入。**永不覆盖**：以 ``"a"`` 模式打开，header 仅在文件为空时写。

        返回写入行数。
        """
        rows = [r.to_row() for r in records]
        if not rows:
            return 0
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # 协议 §21ter：append-only 台账为受保护路径。`mode="a"` 永不覆盖既有行，
        # 但仍是写盘 ⇒ 写前过门（AUTHORIZED_CURRENT_ROUND，须当期登记佐证）。
        from . import frozen_preflight as _fp

        _fp.assert_writable(self.path, intent="AUTHORIZED_CURRENT_ROUND")
        # **表头迁移**（P15-D1）：若磁盘表头是当前 schema 的旧前缀，先补齐表头与
        # 既有行的列数，否则 append 会写出「旧表头 + 新行」的损坏文件。
        # 迁移本身是**对既有文件的写盘**，同样须过门（此处已在上一步过门）。
        self._migrate_header_if_needed()
        need_header = (not self.path.is_file()) or self.path.stat().st_size == 0
        df = pd.DataFrame(rows, columns=list(LEDGER_COLUMNS))
        df.to_csv(
            self.path,
            mode="a",
            header=need_header,
            index=False,
            sep="\t",
            encoding="utf-8",
            lineterminator="\n",
        )
        return len(rows)

    # ------------------------------------------------------------------
    def record_trial(
        self,
        *,
        experiment_id: str,
        run_id: str,
        trial_id: str,
        trial_kind: str,
        status: str = TrialStatus.COMPLETED.value,
        **kwargs: Any,
    ) -> TrialRecord:
        """构造并追加一条 trial 记录，``counts_toward_dsr_n`` /
        ``selection_opportunity`` **由 §2.4 矩阵派生**。

        这是「这次是否计入 N」**不得由调用方自报**的实现落点：本方法没有
        ``counts_toward_dsr_n`` 形参（会被 ``**kwargs`` 拒收），值只能来自
        :func:`trial_kind_spec`。要改变某类操作的归类，唯一的路径是改协议。

        Raises:
            KeyError: ``trial_kind`` 未在 §2.4 登记（fail-closed，不推断）。
            TypeError: 试图通过 ``kwargs`` 传 ``counts_toward_dsr_n`` /
                ``selection_opportunity``（那两个值不由调用方决定）。
        """
        for forbidden in ("counts_toward_dsr_n", "selection_opportunity"):
            if forbidden in kwargs:
                raise TypeError(
                    f"record_trial() 不接受 {forbidden!r} —— 该值由协议 §2.4 的"
                    "Trial Definition Matrix 派生（见 trial_kind_spec）。"
                    "「是否计入 N」不得由调用方自报。"
                )
        spec = trial_kind_spec(trial_kind)
        rec = TrialRecord(
            experiment_id=experiment_id,
            run_id=run_id,
            trial_id=trial_id,
            trial_kind=spec.kind,
            status=status,
            counts_toward_dsr_n=spec.counts_toward_dsr_n,
            selection_opportunity=spec.is_selection_opportunity,
            **kwargs,
        )
        self.append([rec])
        return rec

    # ------------------------------------------------------------------
    def dsr_n(self) -> dict[str, Any]:
        """**DSR N**（协议 §3.1）与 §3.2 的五计数分离。

        ``dsr_n = COUNT(unique trial_id WHERE counts_toward_dsr_n == true)``

        **计数单位是唯一 ``trial_id``**，不是 dataframe 行数（§3.1/§3.3）。
        本方法**不**提供任何「按行数」的捷径；五计数必须独立可算且分别报告。
        """
        df = self.load()
        return _five_counts_from_frame(df)

    # ------------------------------------------------------------------
    def counts(self, experiment_id: str | None = None) -> dict[str, Any]:
        """Trial Count 的**分项计数**。

        ``total_trials`` = 账本中该实验的**全部行数** = 「已尝试的 trial 总数」。
        这正是任务书 §5「最重要原则」要求的量：搜索 001..500 并选中 500 ⇒ 500。
        """
        df = self.load()
        if experiment_id is not None:
            df = df[df["experiment_id"] == experiment_id]
        if df.empty:
            return {
                "experiment_id": experiment_id,
                "total_trials": 0,
                "by_status": {s: 0 for s in ALL_TRIAL_STATUSES},
                "configured_trials": None,
                "executed_trials": 0,
                "valid_trials": 0,
                "selected_trials": 0,
                "n_param_hashes": 0,
                "windows": [],
                "source": "trial_ledger",
            }
        by_status = {s: int((df["status"] == s).sum()) for s in ALL_TRIAL_STATUSES}
        eligible = df["eligible"].astype(str).str.lower().isin(("true", "1"))
        selected = df["is_selected"].astype(str).str.lower().isin(("true", "1"))
        return {
            "experiment_id": experiment_id,
            "total_trials": int(len(df)),
            "by_status": by_status,
            #: 「配置了多少」与「跑了多少」必须能分开看
            "configured_trials": df["expected_configured"].dropna().iloc[0]
            if "expected_configured" in df.columns and df["expected_configured"].notna().any()
            else None,
            "executed_trials": int(len(df)),
            "valid_trials": int(eligible.sum()),
            "selected_trials": int(selected.sum()),
            "n_param_hashes": int(df["param_hash"].nunique()),
            "windows": sorted({w for w in df["window_id"].dropna().unique() if w}),
            "source": "trial_ledger",
        }


# ======================================================================
# DSR N 与五计数分离（协议 §3.1 / §3.2 / §3.3）
# ======================================================================

#: DSR N 定义版本（协议 §3.5 的 ``dsr_n_definition_version``）。
DSR_N_DEFINITION_VERSION: str = "DSR-N-1.0.0"

#: DSR N 的**正式定义文本**（随每次计算一同回显，让人能看懂数字怎么来的）。
DSR_N_DEFINITION: str = (
    "dsr_n = COUNT(unique trial_id WHERE counts_toward_dsr_n == true)。"
    "计数单位是唯一 trial_id，不是 dataframe 行数、不是窗口数、不是执行次数。"
)

#: 绝对禁止作为 N 来源的量（§3.3）—— 用于在回显中显式列出「这些值不是 N」。
_FORBIDDEN_N_SOURCES: tuple[str, ...] = (
    "len(df)",
    "number of windows",
    "number of executions",
    "number of rows",
    "number of simulations",
)


def _truthy(series: pd.Series) -> pd.Series:
    """把 TSV 读回的字符串布尔列解析成 bool（``"true"``/``"True"``/``"1"``）。"""
    return series.astype(str).str.strip().str.lower().isin(("true", "1"))


def _count_unknown_rows(df: pd.DataFrame, unknown_rows: pd.Series) -> int:
    """统计 ``counts_toward_dsr_n`` 为 **UNKNOWN** 的行数。

    两种情况都算 UNKNOWN（§3.4：都**不得**被折叠成「不算」）：
      - 该行的 ``counts_toward_dsr_n`` 值为空/非布尔（含 ``T-13``）；
      - **整列不存在**（1.0.0 旧账本）—— 此时**每一行**都是 UNKNOWN，
        不是「全部不算」。旧账本没有这个字段 ⇒ 我们对它一无所知。
    """
    if "counts_toward_dsr_n" not in df.columns:
        return int(len(df))
    return int(unknown_rows.sum())


def _five_counts_from_frame(df: pd.DataFrame) -> dict[str, Any]:
    """由账本 DataFrame 计算 §3.2 的五计数（**唯一入口**，杜绝调用方各算一套）。

    - ``execution_count`` —— ``is_execution`` 属性为真的行数；
      *当前账本每行 = 一次执行*，故等于行数（这是**定义**，不是走捷径）；
    - ``trial_count`` —— 满足 §2.2 Trial Contract 的**唯一 ``trial_id``** 数，
      即 ``trial_kind`` 在 §2.4 矩阵中 ``is_trial == true`` 的行；
    - ``unique_parameter_count`` —— 唯一 ``param_hash`` 数；
    - ``selection_opportunity_count`` —— ``is_selection_opportunity == true`` 的
      **唯一 ``trial_id``** 数；
    - ``dsr_n`` —— ``counts_toward_dsr_n == true`` 的**唯一 ``trial_id``** 数。

    三者（execution / trial / dsr_n）**必须能独立计算**（§2.3）——
    本函数不把它们合并，返回的就是三（五）个不同的数。
    """
    if df.empty:
        return {
            "execution_count": 0,
            "trial_count": 0,
            "unique_parameter_count": 0,
            "selection_opportunity_count": 0,
            "dsr_n": 0,
            "dsr_n_status": "COMPUTED",
            "dsr_n_source": "trial_ledger(empty)",
            "dsr_n_definition": DSR_N_DEFINITION,
            "dsr_n_definition_version": DSR_N_DEFINITION_VERSION,
            "counts_toward_dsr_n_true_rows": 0,
            "counts_toward_dsr_n_unknown_rows": 0,
            "forbidden_n_sources_note": list(_FORBIDDEN_N_SOURCES),
        }

    counts_true = (
        _truthy(df["counts_toward_dsr_n"])
        if "counts_toward_dsr_n" in df.columns
        else pd.Series([False] * len(df), index=df.index)
    )
    # UNKNOWN 行（T-13 或旧账本缺列）：既非 true 也非 false
    # —— 不能悄悄算成「不算」（§3.4 禁止补造）。
    raw = (
        df["counts_toward_dsr_n"].astype(str).str.strip().str.lower()
        if "counts_toward_dsr_n" in df.columns
        else pd.Series([""] * len(df), index=df.index)
    )
    unknown_rows = (~raw.isin(("true", "1", "false", "0"))) | (raw == "")
    sel = (
        _truthy(df["selection_opportunity"])
        if "selection_opportunity" in df.columns
        else pd.Series([False] * len(df), index=df.index)
    )

    # §2.2「满足 Trial Contract」= 该 kind 在 §2.4 矩阵里 is_trial == true。
    # 由矩阵派生，不读调用方字段 —— 与 counts_toward_dsr_n 同一原则。
    if "trial_kind" in df.columns:
        try:
            is_trial_mask = df["trial_kind"].astype(str).map(
                lambda k: bool(TRIAL_KIND_MATRIX[k.strip()].is_trial)
                if k.strip() in TRIAL_KIND_MATRIX
                else False
            )
        except Exception:  # pragma: no cover - 防御
            is_trial_mask = pd.Series([False] * len(df), index=df.index)
    else:  # pragma: no cover - 旧账本无 trial_kind 时退化为全部行
        is_trial_mask = pd.Series([True] * len(df), index=df.index)

    # §3.1：按**唯一 trial_id** 去重计数（不是 len(df[counts_true])）。
    dsr_ids = set(df.loc[counts_true, "trial_id"].astype(str)) - {"", "nan", "None"}
    sel_ids = set(df.loc[sel, "trial_id"].astype(str)) - {"", "nan", "None"}
    trial_ids = set(df.loc[is_trial_mask, "trial_id"].astype(str)) - {"", "nan", "None"}
    param_hashes = set(df["param_hash"].astype(str)) - {"", "nan", "None"}

    unknown_true = _count_unknown_rows(df, unknown_rows)

    return {
        "execution_count": int(len(df)),
        "trial_count": int(len(trial_ids)),
        "unique_parameter_count": int(len(param_hashes)),
        "selection_opportunity_count": int(len(sel_ids)),
        "dsr_n": int(len(dsr_ids)),
        "dsr_n_status": "COMPUTED",
        "dsr_n_source": (
            f"trial_ledger(unique trial_id with counts_toward_dsr_n==true; "
            f"rows_true={int(counts_true.sum())}, unique_ids={len(dsr_ids)})"
        ),
        "dsr_n_definition": DSR_N_DEFINITION,
        "dsr_n_definition_version": DSR_N_DEFINITION_VERSION,
        "counts_toward_dsr_n_true_rows": int(counts_true.sum()),
        "counts_toward_dsr_n_unknown_rows": unknown_true,
        "forbidden_n_sources_note": list(_FORBIDDEN_N_SOURCES),
    }


def five_counts(ledger: TrialLedger | str | Path) -> dict[str, Any]:
    """§3.2 五计数分离的公共入口（接受 ``TrialLedger`` 或路径）。"""
    led = ledger if isinstance(ledger, TrialLedger) else TrialLedger(ledger)
    return _five_counts_from_frame(led.load())


def dsr_n_from_ledger(ledger: TrialLedger | str | Path) -> dict[str, Any]:
    """**DSR N 的权威读取**（协议 §3.1）。

    ``dsr_n = COUNT(unique trial_id WHERE counts_toward_dsr_n == true)``

    五计数同时返回（§3.2 要求可分别报告）。若账本不存在 → 返回
    ``dsr_n_status = NOT_PERFORMED``（**绝不默认 N=1**、绝不猜测）。
    若存在 T-13（历史不可恢复）行 → 额外标注 ``history_has_unknown_rows``，
    提示该 N 是**账本建立之后**的完整计数，历史部分仍为 ``UNKNOWN``（§3.4）。
    """
    led = ledger if isinstance(ledger, TrialLedger) else TrialLedger(ledger)
    if not led.exists():
        return {
            "dsr_n": None,
            "dsr_n_status": "NOT_PERFORMED",
            "dsr_n_source": f"trial_ledger:{led.path}(missing)",
            "dsr_n_definition": DSR_N_DEFINITION,
            "dsr_n_definition_version": DSR_N_DEFINITION_VERSION,
            "execution_count": None,
            "trial_count": None,
            "unique_parameter_count": None,
            "selection_opportunity_count": None,
            "historical_dsr_n": "UNKNOWN",
            "note": "账本不存在 —— 无可信 N（§3.3）。不得以 len(df)/windows/executions 代替。",
        }
    out = _five_counts_from_frame(led.load())
    out["history_has_unknown_rows"] = out["counts_toward_dsr_n_unknown_rows"] > 0
    out["historical_dsr_n"] = (
        "UNKNOWN" if out["history_has_unknown_rows"] else "NOT_APPLICABLE"
    )
    out["ledger_path"] = str(led.path)
    return out


# ======================================================================
# 历史 trial 计数的诚实评估（任务书 §6：绝不猜造）
# ======================================================================


def historical_assessment(
    experiments_dir: str | Path,
    results_tsv: str | Path | None = None,
) -> dict[str, Any]:
    """评估**账本建立之前**的历史 trial 计数能否恢复。

    本函数**只读**，且**不生成任何 trial_id**。
    能确定的写清楚，不能确定的标 ``UNKNOWN`` / ``PARTIAL``。
    """
    exp = Path(experiments_dir)
    trial_files = sorted(exp.glob("*_is_trials.csv"))
    surviving_rows: dict[str, int] = {}
    for p in trial_files:
        try:
            surviving_rows[p.name] = int(len(pd.read_csv(p)))
        except Exception:
            surviving_rows[p.name] = -1

    n_wfo_experiments = 0
    if results_tsv is not None and Path(results_tsv).is_file():
        try:
            r = pd.read_csv(results_tsv, sep="\t")
            n_wfo_experiments = int(r["engine"].astype(str).str.contains("WFO").sum())
        except Exception:
            n_wfo_experiments = -1

    attributable = 0  # 无 experiment_id 列 ⇒ 一行都无法归属
    total_surviving = sum(v for v in surviving_rows.values() if v > 0)

    status = HISTORICAL_COUNT_PARTIAL if total_surviving else HISTORICAL_COUNT_UNKNOWN

    return {
        "status": status,
        "surviving_trial_files": surviving_rows,
        "surviving_trial_rows": total_surviving,
        "rows_attributable_to_experiment_id": attributable,
        "n_wfo_experiments_in_results_tsv": n_wfo_experiments,
        "per_experiment_trial_count": HISTORICAL_COUNT_UNKNOWN,
        "unrecoverable": (
            "``walk_forward_<method>_is_trials.csv`` 的文件名只取决于 method，"
            "因此同方法的多次运行互相覆盖；且表内无 ``experiment_id`` 列。"
            "⇒ 至少 2 个方法的更早一次运行（results.tsv 中更早的 WFO 记录）的 trial 历史"
            "已不可恢复，存活文件也无法归属到具体 experiment_id。"
        ),
        "rule": "禁止补造 trial_id 或推测历史 N；需要历史 N 时必须先裁定其口径。",
    }
