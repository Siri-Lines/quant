"""WFE aggregation consumer —— 补齐契约 §42.5 缺失的两个结构字段。

背景（审计 §10）：``walk_forward.py`` 已正确计算逐窗 WFE 并给出 5 个聚合标量
（mean/median/min/max + 2 个状态计数），但**缺少**：
    - ``wfe_status_counts``（结构体，而非两个并列标量）
    - ``wfe_distribution``（比值序列）

本模块**只做聚合**，**不重算** WFE、**不修改** ``walk_forward.py`` 的 WFE 逻辑
（授权 §15：WFO 成功路径必须数值不变）。

口径与 ``walk_forward.py`` 保持一致：**只有 ``VALID`` 的比值进入统计量**，
``UNSTABLE_DENOMINATOR`` 一律排除，避免污染分布。
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from .status import MetricStatus, ReasonCode

__all__ = [
    "WFE_STATUS_VALID",
    "WFE_STATUS_UNSTABLE",
    "WFE_DEFINITION",
    "DEFAULT_DENOMINATOR_MIN_ABS_SHARPE",
    "aggregate_wfe",
    "wfe_block",
]

#: 与 ``walk_forward.WFE_STATUS_VALID`` 字面一致（不 import 引擎，避免方向反转依赖）
WFE_STATUS_VALID = "VALID"
WFE_STATUS_UNSTABLE = "UNSTABLE_DENOMINATOR"

#: 与 ``walk_forward.DEFAULT_WFE_MIN_ABS_SHARPE`` 字面一致
DEFAULT_DENOMINATOR_MIN_ABS_SHARPE = 0.1

WFE_DEFINITION = "oos_sharpe / is_sharpe"


def _finite(x: Any) -> bool:
    try:
        return math.isfinite(float(x))
    except Exception:
        return False


def aggregate_wfe(
    windows: list[dict[str, Any]],
    *,
    denominator_min_abs_sharpe: float | None = None,
) -> dict[str, Any]:
    """聚合 WFE 诊断量。

    **不重算** WFE，只消费 windows 里已有的 ``wfe`` / ``wfe_status``。
    若窗口未带 ``wfe_status``，则按阈值**复现**分类（与引擎规则一致），
    并在输出中标记 ``status_inferred=True`` 以示区别。
    """
    thr = (
        float(denominator_min_abs_sharpe)
        if denominator_min_abs_sharpe is not None
        else DEFAULT_DENOMINATOR_MIN_ABS_SHARPE
    )

    valid_values: list[float] = []
    status_counts: dict[str, int] = {}
    inferred = False
    n_windows_considered = 0

    for w in windows or []:
        n_windows_considered += 1
        st = w.get("wfe_status")
        val = w.get("wfe")

        if st is None:
            inferred = True
            is_sh = (w.get("is_metrics") or {}).get("sharpe")
            if _finite(is_sh) and abs(float(is_sh)) >= thr:
                st = WFE_STATUS_VALID
            else:
                st = WFE_STATUS_UNSTABLE

        status_counts[st] = status_counts.get(st, 0) + 1

        if st == WFE_STATUS_VALID and _finite(val):
            valid_values.append(float(val))
        elif st == WFE_STATUS_VALID and not _finite(val):
            # 状态与值不一致：记账但不进入分布（结构性问题）
            status_counts["VALID_WITHOUT_VALUE"] = status_counts.get("VALID_WITHOUT_VALUE", 0) + 1

    arr = np.asarray(valid_values, dtype="float64")
    block: dict[str, Any] = {
        "wfe_definition": WFE_DEFINITION,
        "wfe_denominator_min_abs_sharpe": thr,
        "wfe_valid_count": int(status_counts.get(WFE_STATUS_VALID, 0)),
        "wfe_unstable_count": int(status_counts.get(WFE_STATUS_UNSTABLE, 0)),
        "wfe_status_counts": {
            WFE_STATUS_VALID: int(status_counts.get(WFE_STATUS_VALID, 0)),
            WFE_STATUS_UNSTABLE: int(status_counts.get(WFE_STATUS_UNSTABLE, 0)),
        },
        "wfe_distribution": [float(v) for v in arr],
        "wfe_distribution_note": "仅含 VALID 比值；UNSTABLE_DENOMINATOR 已排除（口径与 walk_forward 一致）",
        "n_windows_considered": n_windows_considered,
        "status_inferred": inferred,
        "status": MetricStatus.COMPLETED.value if arr.size else MetricStatus.INSUFFICIENT_DATA.value,
    }
    if arr.size == 0:
        block["reason"] = ReasonCode.INSUFFICIENT_OBSERVATIONS.value
        block["wfe_mean"] = None
        block["wfe_median"] = None
        block["wfe_min"] = None
        block["wfe_max"] = None
    else:
        block["wfe_mean"] = float(np.mean(arr))
        block["wfe_median"] = float(np.median(arr))
        block["wfe_min"] = float(np.min(arr))
        block["wfe_max"] = float(np.max(arr))
        block["reason"] = None
    return block


def wfe_block(payload: dict[str, Any]) -> dict[str, Any]:
    """从 ``walk_forward_*.json`` payload 直接生成 WFE 块（便利函数）。"""
    thr = (payload.get("wfe_config") or {}).get("denominator_min_abs_sharpe")
    return aggregate_wfe(payload.get("windows") or [], denominator_min_abs_sharpe=thr)
