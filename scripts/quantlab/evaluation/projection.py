"""Production projection —— 把 canonical 引擎结果投影为**生产产物字段**。

为什么需要这一层（审计 CF-2 / B2）
------------------------------------------------------------------
Phase 1 交付了 25 个 canonical 指标，但**没有任何生产消费者**：
``walk_forward.py`` 的 5 个产物字段仍由 VectorBT 直接计算。
「有引擎但没接线」不能靠「引擎里也有一份同样的公式」来弥补 ——
必须存在**唯一一条**把回测产物变成发布数值的路径，且那条路径调用引擎。

职责边界（刻意很窄）
------------------------------------------------------------------
本模块**只做映射**，不做计算、不做 IO、不碰 VectorBT。
计算全部在 ``metrics.py``；本模块负责：
  1. 声明「产物字段 -> canonical 指标 + 口径」的映射（``WFO_FIELD_MAP``）；
  2. 生成**provenance**（谁算的、哪个口径、VBT 扮演什么角色），
     使产物自己就能证明「数值来自引擎」。

VBT 的角色（授权 §12）
------------------------------------------------------------------
``adapters.py`` 仍然是唯一 import vectorbt 的地方，且只用于
**组合模拟（portfolio simulation）与对账**。指标数值一律来自 ``metrics.py``。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .contracts import EvaluationInput
from .metrics import (
    METRIC_METHOD_VERSION,
    TRADE_BASIS_CLOSED,
    TRADE_BASIS_POSITIONS,
    TRADE_BASES,
    evaluate_all_metrics,
)

__all__ = [
    "WFO_FIELD_MAP",
    "WFO_METRIC_SET",
    "project_wfo_metrics",
    "projection_provenance",
]


@dataclass(frozen=True)
class FieldProjection:
    """一个产物字段的投影规则。"""

    field: str
    metric: str
    basis: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"field": self.field, "metric": self.metric, "trade_basis": self.basis}


#: **WFO 产物字段 -> canonical 指标**的映射。
#:
#: 逐笔字段刻意使用 ``positions`` 口径：既有产物中的 ``trades`` / ``win_rate``
#: 原本就是 VectorBT 的 ``pf.trades.count()`` / ``pf.trades.win_rate()``，
#: 而 VBT 的这两个属性按**全部 trade records（含未平仓）**计。改用 ``closed``
#: 会让已发布数值在「样本末仍有持仓」的窗口上发生变化 —— 那是**语义变更**，
#: 不属于基础设施闭合的范围。因此这里保持口径不变，只把口径**写明**。
WFO_FIELD_MAP: tuple[FieldProjection, ...] = (
    FieldProjection("total_return", "total_return"),
    FieldProjection("sharpe", "sharpe"),
    FieldProjection("max_drawdown", "max_drawdown"),
    FieldProjection("trades", "trade_count", TRADE_BASIS_POSITIONS),
    FieldProjection("win_rate", "win_rate", TRADE_BASIS_POSITIONS),
    # ---- Phase 2 P4（C4）：协议 §21 要求逐窗识别 ``train CAGR`` ----
    # 既有产物只有 ``total_return``，与 CAGR **不是同一量**（见 P1 审计 §3.1：
    # 几何复利 vs 算术外推，不存在精确等价点）。因此按协议补出真正的 ``cagr``。
    FieldProjection("cagr", "cagr"),
)

#: 需要引擎计算的 canonical 指标集合（去重后）
WFO_METRIC_SET: tuple[str, ...] = tuple(
    dict.fromkeys(fp.metric for fp in WFO_FIELD_MAP)
)

#: 产物字段名 -> 产物记录里的字段名（``trades`` 在 canonical 侧叫 ``trade_count``）
PRODUCT_FIELD = {fp.field: fp.metric for fp in WFO_FIELD_MAP}


def project_wfo_metrics(
    inp: EvaluationInput,
    *,
    trade_basis: str = TRADE_BASIS_POSITIONS,
) -> dict[str, Any]:
    """把 ``EvaluationInput`` 投影为 WFO 产物所需的字段结果。

    返回::

        {
          "fields": {<产物字段名>: <canonical metric result>},
          "metrics": {<全部 canonical 指标>},
          "provenance": {...},
        }

    ``fields`` 的值是**完整的 canonical 指标结果**（含 status / reason / basis），
    调用方据此把「算出来没有」与「算出来是多少」分开处理 —— 不允许把
    失败状态压缩成一个沉默的 ``None``。
    """
    if trade_basis not in TRADE_BASES:
        raise ValueError(f"未知 trade_basis={trade_basis!r}，可选 {TRADE_BASES}")

    metrics = evaluate_all_metrics(inp, WFO_METRIC_SET, trade_basis=trade_basis)

    fields: dict[str, dict[str, Any]] = {}
    for fp in WFO_FIELD_MAP:
        m = metrics.get(fp.metric)
        if m is None:  # pragma: no cover - 映射表与指标集同源，不应发生
            raise KeyError(f"canonical 指标缺失: {fp.metric}")
        fields[fp.field] = m

    return {"fields": fields, "metrics": metrics, "provenance": projection_provenance(inp, trade_basis)}


def projection_provenance(inp: EvaluationInput, trade_basis: str) -> dict[str, Any]:
    """数值来源声明 —— 写进产物，使「谁算的」可被独立核对。"""
    return {
        "engine": "quantlab.evaluation.metrics",
        "metric_method_version": METRIC_METHOD_VERSION,
        "trade_basis": trade_basis,
        "field_map": [fp.to_dict() for fp in WFO_FIELD_MAP],
        "vectorbt_role": "portfolio_simulation_and_reconciliation_only",
        "metric_values_source": "canonical_engine",
        "segment": inp.segment,
        "timeframe": inp.timeframe,
        "starting_capital": float(inp.starting_capital),
        "default_trade_basis_when_unspecified": TRADE_BASIS_CLOSED,
    }
