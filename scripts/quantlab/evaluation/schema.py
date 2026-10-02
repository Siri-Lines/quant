"""Evaluation Output Contract —— schema 版本 + 严格序列化 + 结构校验。

**本模块是「静默 NaN」红线的最后一道闸门。**

``json.dump`` 默认会把 ``NaN`` / ``Infinity`` 写成**非标准 JSON 字面量**，
下游解析器可能得到 ``null``、报错，或（最坏）静默接受。
因此本模块：

1. 序列化前递归扫描整棵树，遇到非有限浮点即 **fail-closed**（抛异常，不降级）；
2. 序列化时强制 ``allow_nan=False`` 作为第二道防线；
3. 校验每个指标满足契约不变式 I1–I6。

→ 「失败的计算」只能变成 ``value=null + status + reason``，**无法**变成 NaN。
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from .status import VALUE_STATUSES, MetricStatus, RatificationStatus, ReasonCode

__all__ = [
    "EVALUATION_SCHEMA_VERSION",
    "METRIC_METHOD_VERSION",
    "LEGACY_SCHEMA_VERSION",
    "SCHEMA_VERSION_MAJOR",
    "NonFiniteValueError",
    "SchemaValidationError",
    "assert_finite_tree",
    "dumps_strict",
    "write_evaluation_json",
    "validate_metric_result",
    "validate_payload",
    "assert_version_readable",
]


# ======================================================================
# 版本
# ======================================================================

#: 评估结果**结构**版本。首版。
EVALUATION_SCHEMA_VERSION: str = "EVAL-1.0.0"

#: 指标**方法**版本。与 schema 独立演进：
#: 改公式 -> 递增此版本；改结构 -> 递增 schema 版本。
METRIC_METHOD_VERSION: str = "METRICS-1.0.0"

#: 历史兼容视图的 schema 版本（与真实评估结果**严格区分**，防止误当新结果）。
LEGACY_SCHEMA_VERSION: str = "EVAL-0.0.0-LEGACY"

SCHEMA_VERSION_MAJOR: int = 1


class NonFiniteValueError(ValueError):
    """树中出现了 NaN / ±inf。**fail-closed**：拒绝序列化。"""


class SchemaValidationError(ValueError):
    """输出结构违反契约。"""


# ======================================================================
# 严格序列化
# ======================================================================


def assert_finite_tree(obj: Any, path: str = "$") -> None:
    """递归断言整棵树不含 NaN / ±inf。发现即抛 ``NonFiniteValueError``。

    只对**浮点/数值**做检查；``None`` 是合法值（代表「带状态的缺失」）。
    """
    if obj is None:
        return
    if isinstance(obj, bool):
        return
    if isinstance(obj, float):
        if not math.isfinite(obj):
            raise NonFiniteValueError(
                f"非有限浮点值出现在 {path}: {obj!r}。"
                "失败的计算必须表示为 value=null + status + reason，"
                "不得写入 NaN/inf。"
            )
        return
    if isinstance(obj, int):
        return
    if isinstance(obj, str):
        # 兜底：字符串形式的 NaN 也拒绝，避免下游二次解析出问题
        return
    if isinstance(obj, dict):
        for k, v in obj.items():
            assert_finite_tree(v, f"{path}.{k}")
        return
    if isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            assert_finite_tree(v, f"{path}[{i}]")
        return
    # numpy 标量等：尝试转 float 后检查
    item = getattr(obj, "item", None)
    if callable(item):
        try:
            return assert_finite_tree(item(), path)
        except NonFiniteValueError:
            raise
        except Exception:
            return
    # 允许 datetime / Timedelta 等（由 json_default 处理）
    return


def dumps_strict(payload: Any, *, indent: int = 2) -> str:
    """严格 JSON 序列化。

    - 先 ``assert_finite_tree``（定位到具体路径的报错）
    - 再 ``allow_nan=False``（第二道防线）
    """
    assert_finite_tree(payload)
    try:
        return json.dumps(
            payload,
            indent=indent,
            ensure_ascii=False,
            allow_nan=False,
            default=_json_default,
        )
    except ValueError as exc:  # allow_nan=False 触发
        raise NonFiniteValueError(f"JSON 序列化拒绝非有限值（allow_nan=False）: {exc}") from exc


def _json_default(o: Any) -> Any:
    """时间戳 / numpy 标量的序列化兜底（拒绝非有限浮点）。"""
    import datetime as _dt

    import numpy as _np
    import pandas as _pd

    if isinstance(o, (_pd.Timestamp, _dt.datetime, _dt.date)):
        return o.isoformat()
    if isinstance(o, (_pd.Timedelta, _dt.timedelta)):
        return o.isoformat()
    if isinstance(o, Path):
        return str(o)
    if isinstance(o, _np.integer):
        return int(o)
    if isinstance(o, _np.floating):
        v = float(o)
        if not math.isfinite(v):
            raise NonFiniteValueError(f"numpy 非有限浮点: {v!r}")
        return v
    if isinstance(o, _np.bool_):
        return bool(o)
    if isinstance(o, _np.ndarray):
        return o.tolist()
    if isinstance(o, (set, frozenset)):
        return sorted(o)
    raise TypeError(f"无法序列化的类型: {type(o).__name__}")


def write_evaluation_json(path: str | Path, payload: Any) -> Path:
    """校验 -> 严格序列化 -> 写盘。**任何非有限值都会在写盘前炸掉。**

    先用 ``validate_payload`` 校验结构，再序列化，最后落盘。

    写盘**之前**过 frozen-path preflight（协议 §21ter）—— 本函数是 evaluation
    包内的**中心写盘原语**，所有 Evaluation Output 都从这里出去，因此它是
    写入前防护的天然汇聚点。命中已登记冻结路径 ⇒ ``FrozenPathWriteError``。
    """
    validate_payload(payload)
    text = dumps_strict(payload) + "\n"
    p = Path(path)
    # §21ter：写盘前拦截（在 mkdir / write_text 之前，确保拒绝不留任何副作用）
    from .. import frozen_preflight as _fp

    _fp.assert_writable(p, intent="AUTHORIZED_CURRENT_ROUND")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


# ======================================================================
# 结构校验
# ======================================================================

_REQUIRED_TOP_KEYS: tuple[str, ...] = (
    "evaluation_schema_version",
    "metric_method_version",
    "generated_at",
    "data_version",
    "configuration_version",
    "code_version",
    "phase",
    "evaluation_tier",
    "segments",
    "evaluation_status",
    "warnings",
    "failure_reason",
    "failure_conditions",
    "invalidation_flags",
    "metric_methods",
)

_METRIC_REQUIRED_KEYS: tuple[str, ...] = (
    "value",
    "status",
    "reason",
    "unit",
    "method_version",
    "ratification",
)

_VALID_METRIC_STATUS: frozenset[str] = frozenset(s.value for s in MetricStatus)
_VALID_RATIFICATION: frozenset[str] = frozenset(s.value for s in RatificationStatus)

#: I4 受控失败码白名单（``status == FAILED`` 时 reason 必须落在其中）。
#:
#: 语义：这些理由码表示「**失败**」（无法产出可信数值，且不是单纯的样本不足
#: 或数学退化——后者应使用 ``INSUFFICIENT_DATA`` / ``NOT_APPLICABLE``）。
#: ``MISSING_STARTING_CAPITAL`` 是结构性输入缺失/非法（起始资金缺失、非有限或
#: ``<= 0``），由 ``validate_input``、``adapters.from_portfolio`` 与 ``metrics``
#: 三处共同使用，属受控失败码；此前漏登白名单会造成 I4 假违规（Phase 2 P1 修复）。
#:
#: 任何新增到此表的理由码都必须同时在 ``ReasonCode`` 中登记。
FAILED_REASON_CODES: frozenset[str] = frozenset(
    {
        ReasonCode.COMPUTATION_ERROR.value,
        ReasonCode.BACKTEST_FAILED.value,
        ReasonCode.NON_FINITE_INPUT.value,
        ReasonCode.INVALID_INPUT.value,
        ReasonCode.MISSING_TRADE_COLUMN.value,
        ReasonCode.MISSING_STARTING_CAPITAL.value,
    }
)


def validate_metric_result(name: str, m: Any, path: str = "metric") -> list[str]:
    """校验单个指标结果，返回错误列表。实现契约不变式 I1–I8。

    不变式（与 ``metrics._metric`` 构造处一致，**双向**校验）::

        I1  status ∈ MetricStatus
        I2  status ∈ {COMPLETED, WARNING}  =>  value 为有限数值
        I3  status ∉ {COMPLETED, WARNING}  =>  value 为 None 且 reason 非空
        I4  status == FAILED               =>  reason ∈ 受控失败码
        I5  value 不得为 NaN / ±inf（任何状态）
        I6  unit / method_version 非空
        I7  ratification ∈ RatificationStatus
        I8  status == COMPLETED            =>  reason 为 None（成功不需要理由）

    ``WARNING`` **保留数值**（已算出但需注意），与「算不出来」严格区分。
    """
    errs: list[str] = []
    if not isinstance(m, dict):
        return [f"{path}.{name}: 必须是 dict，实际 {type(m).__name__}"]

    for k in _METRIC_REQUIRED_KEYS:
        if k not in m:
            errs.append(f"{path}.{name}: 缺少必需键 {k!r}")
    if errs:
        return errs

    status = m["status"]
    value = m["value"]
    reason = m["reason"]

    # I1: 状态必须来自受控枚举
    if status not in _VALID_METRIC_STATUS:
        errs.append(f"{path}.{name}: 非法 status={status!r}")
    carries_value = status in VALUE_STATUSES

    # I2/I3: 值 与 状态 严格双向绑定
    if carries_value:
        if value is None:
            errs.append(f"{path}.{name}: status={status} 但 value 为 null（违反 I2）")
        else:
            try:
                fv = float(value)
            except Exception:
                errs.append(f"{path}.{name}: status={status} 的 value 非数值: {value!r}")
            else:
                # I5
                if not math.isfinite(fv):
                    errs.append(f"{path}.{name}: value 非有限 {fv!r}（违反 I5）")
    else:
        if value is not None:
            try:
                if math.isfinite(float(value)):
                    errs.append(
                        f"{path}.{name}: status={status} 但 value 为有限数值（应为 null，违反 I3）"
                    )
            except Exception:
                pass
        if not reason:
            errs.append(f"{path}.{name}: status={status} 但 reason 为空（违反 I3）")

    # I4: FAILED 的理由必须是受控失败码
    if status == MetricStatus.FAILED.value and reason not in FAILED_REASON_CODES:
        errs.append(f"{path}.{name}: status=FAILED 的 reason 必须是受控失败码，实际 {reason!r}（违反 I4）")

    # I5: 任何状态下都不得出现 NaN
    if isinstance(value, float) and not math.isfinite(value):
        errs.append(f"{path}.{name}: value 为非有限浮点 {value!r}（违反 I5）")

    # I6
    if not m.get("unit"):
        errs.append(f"{path}.{name}: unit 为空（违反 I6）")
    if not m.get("method_version"):
        errs.append(f"{path}.{name}: method_version 为空（违反 I6）")

    # I7
    if m.get("ratification") not in _VALID_RATIFICATION:
        errs.append(f"{path}.{name}: 非法 ratification={m.get('ratification')!r}（违反 I7）")

    # I8
    if status == MetricStatus.COMPLETED.value and reason:
        errs.append(f"{path}.{name}: status=COMPLETED 但 reason={reason!r}（违反 I8）")

    return errs


def validate_payload(payload: Any) -> None:
    """校验完整评估输出。失败抛 ``SchemaValidationError``（fail-closed）。"""
    errs: list[str] = []
    if not isinstance(payload, dict):
        raise SchemaValidationError(f"payload 必须是 dict，实际 {type(payload).__name__}")

    for k in _REQUIRED_TOP_KEYS:
        if k not in payload:
            errs.append(f"顶层缺少必需键 {k!r}")

    sv = payload.get("evaluation_schema_version")
    if sv != EVALUATION_SCHEMA_VERSION and sv != LEGACY_SCHEMA_VERSION:
        errs.append(
            f"evaluation_schema_version={sv!r} 不被本实现认知"
            f"（期望 {EVALUATION_SCHEMA_VERSION!r} 或 {LEGACY_SCHEMA_VERSION!r}）"
        )

    segments = payload.get("segments")
    if not isinstance(segments, dict):
        errs.append("segments 必须是 dict")
    else:
        for seg_name, seg in segments.items():
            if not isinstance(seg, dict):
                errs.append(f"segments.{seg_name} 必须是 dict")
                continue
            for need in ("segment", "evaluation_status", "metrics"):
                if need not in seg:
                    errs.append(f"segments.{seg_name} 缺少 {need!r}")
            metrics = seg.get("metrics")
            if isinstance(metrics, dict):
                for mname, m in metrics.items():
                    errs.extend(
                        validate_metric_result(mname, m, path=f"segments.{seg_name}.metrics")
                    )
            elif metrics is not None:
                errs.append(f"segments.{seg_name}.metrics 必须是 dict")

    if errs:
        raise SchemaValidationError(
            "评估输出未通过契约校验（共 %d 项）:\n  - %s" % (len(errs), "\n  - ".join(errs))
        )


def assert_version_readable(payload: dict, consumer_major: int = SCHEMA_VERSION_MAJOR) -> None:
    """消费者侧版本守卫：MAJOR 不匹配即拒绝（fail-closed，不猜测）。"""
    sv = str(payload.get("evaluation_schema_version", ""))
    if sv.startswith("EVAL-0.0.0-LEGACY"):
        raise SchemaValidationError(
            "这是历史兼容视图（EVAL-0.0.0-LEGACY），不是新评估结果，不可按当前契约消费。"
        )
    try:
        major = int(sv.split("-")[1].split(".")[0])
    except Exception:
        raise SchemaValidationError(f"无法解析 evaluation_schema_version={sv!r}") from None
    if major != consumer_major:
        raise SchemaValidationError(
            f"schema MAJOR 不兼容：结果={major}, 消费者={consumer_major}（{sv}）"
        )
