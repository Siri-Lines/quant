"""历史兼容适配器（Historical Compatibility Adapter）。

授权 §7：**不得**重写历史实验记录，**不得**捏造历史指标。

本模块把历史产物（``walk_forward_*.json`` 窗口记录、``results.tsv`` 行）
包装成一个**只读视图**，其唯一职责是**诚实地表述「历史产物支持什么、不支持什么」**：

- 历史产物里**确有其值、且口径已被本项目证明等价**的指标
  -> ``IMPORTED_FROM_HISTORICAL_ARTIFACT``（含 ``proof`` 与 ``caveat``）；
- 历史产物里**没有**、且**无法从现有数据重建**的指标
  -> ``NOT_PERFORMED`` + ``NOT_RECONSTRUCTABLE``（``value=None``）；
- **绝不**用插值、推断、或「合理猜测」补齐任何缺失值。

视图的 ``evaluation_schema_version`` 恒为 ``EVAL-0.0.0-LEGACY``，
且 ``schema.assert_version_readable()`` 会**拒绝**把它当作新评估结果消费
—— 这是防止「历史值被误当新算的值」的硬闸门。

为何多数指标不可重建（事实依据）：
    ``walk_forward_*.json`` 的窗口记录只保存 **5 个标量**
    （``sharpe`` / ``total_return`` / ``max_drawdown`` / ``trades`` / ``win_rate``）。
    **不保存** equity 曲线、returns 序列、逐笔明细。
    因此依赖这些输入的指标（波动率、Sortino、Calmar、盈亏比、平均盈亏、
    换手率、回撤持续期、恢复期、交易成本……）在**数学上不可能**从历史产物重建。
    本项目拒绝用「假设一条 equity 曲线」的方式伪造它们。
"""

from __future__ import annotations

from typing import Any

from .. import utils
from ..versioning import code_version_manifest
from .contracts import YEAR_DAYS
from .metrics import PHASE1_METRICS, SUPPORTING_METRICS
from .schema import LEGACY_SCHEMA_VERSION, METRIC_METHOD_VERSION
from .status import MetricStatus, RatificationStatus, ReasonCode

__all__ = [
    "LEGACY_PROVENANCE",
    "NOT_RECONSTRUCTABLE",
    "IMPORTED",
    "RECONSTRUCTABLE_METRIC_NAMES",
    "legacy_view_from_metric_dict",
    "legacy_view_from_wfo_payload",
    "legacy_view_from_results_row",
    "legacy_view_to_text",
]

#: 历史导入的溯源标记
LEGACY_PROVENANCE = "IMPORTED_FROM_HISTORICAL_ARTIFACT"

#: 不可重建（与「未执行」区分：这是**过去已执行但当时未记录**）
NOT_RECONSTRUCTABLE = ReasonCode.NOT_RECONSTRUCTABLE.value

#: 已导入
IMPORTED = "IMPORTED"

#: 历史产物键 -> (规范指标名, 口径等价性证明, 注意事项)
#:
#: 只有**已在本项目被实测证明口径等价**的映射才允许出现在此表。
#: 证明见 ``reports/evaluation-engine-phase1-implementation.md`` §Metric Definitions。
LEGACY_METRIC_MAP: dict[str, dict[str, Any]] = {
    "sharpe": {
        "canonical": "sharpe",
        "proof": "公式恒等：mean(r)/std(r,ddof=1)*sqrt(AF)；实测与 VBT 差 7.1e-14",
        "caveat": "历史值由 VectorBT 计算；AF 取 '365 days'/bar_freq，与 YEAR_DAYS=365 一致",
    },
    "max_drawdown": {
        "canonical": "max_drawdown",
        "proof": "(equity/equity.cummax()-1).min()；实测与 VBT 差 5.6e-16",
        "caveat": "带符号（负）；历史值同为 VBT 带符号口径，方向一致",
    },
    "total_return": {
        "canonical": "total_return",
        "proof": "ending/starting-1；实测与 VBT 差 2.8e-17",
        "caveat": "分母为 VBT init_cash（显式初始资金），非 equity[0]",
    },
    "trades": {
        "canonical": "trade_count",
        "proof": "VBT trades.count() 恒等于已平仓交易数；实测 60 == 60",
        "caveat": "历史键名为 'trades'，语义为 closed_trades",
    },
    "win_rate": {
        "canonical": "win_rate",
        "proof": "wins/closed；实测 canonical==VBT 逐位相等（diff=0.0）",
        "caveat": "零 PnL 交易计入分母；历史样本中零 PnL 笔数为 0",
    },
}

#: 可由历史产物**导入**的规范指标名集合。
RECONSTRUCTABLE_METRIC_NAMES: frozenset[str] = frozenset(
    v["canonical"] for v in LEGACY_METRIC_MAP.values()
)

#: 全部规范指标名（Phase 1 契约 + 支撑指标）。其余一律 NOT_RECONSTRUCTABLE。
_ALL_CANONICAL: tuple[str, ...] = PHASE1_METRICS + SUPPORTING_METRICS


def _legacy_metric(
    name: str,
    *,
    value: float | None,
    imported: bool,
    reason: str | None,
    provenance: str,
    **extra: Any,
) -> dict[str, Any]:
    """构造历史视图中的单指标项。**不产生 NaN，不产生推断值。**"""
    if imported and value is not None:
        status = MetricStatus.WARNING.value
        reason = reason or "IMPORTED_NOT_RECOMPUTED"
    else:
        status = MetricStatus.NOT_PERFORMED.value
        value = None
        reason = reason or NOT_RECONSTRUCTABLE
    return {
        "value": value,
        "status": status,
        "reason": reason,
        "unit": "see_canonical_definition",
        "method_version": f"{name}@{METRIC_METHOD_VERSION}",
        "n_observations": None,
        "ratification": (
            RatificationStatus.RATIFIED.value
            if imported
            else RatificationStatus.NOT_APPLICABLE.value
        ),
        "provenance": provenance,
        **extra,
    }


def _view_base(
    *,
    source_path: str,
    artifact_kind: str,
    segment: str | None,
) -> dict[str, Any]:
    return {
        "evaluation_schema_version": LEGACY_SCHEMA_VERSION,
        "view_type": "HISTORICAL_COMPATIBILITY_VIEW",
        "view_generated_at": utils.utc_now_iso(),
        "source_path": source_path,
        "artifact_kind": artifact_kind,
        "segment": segment,
        "series": "not_available",
        "recomputed": False,
        "no_fabrication_guarantee": (
            "本视图不含任何推断/插值/猜测值。不可重建的指标一律 "
            "value=null + status=NOT_PERFORMED + reason=NOT_RECONSTRUCTABLE。"
        ),
        "not_a_new_evaluation": (
            "本视图 schema 为 EVAL-0.0.0-LEGACY；assert_version_readable() "
            "会拒绝按当前契约消费，以防历史值被误认为新算结果。"
        ),
        "metric_method_version": METRIC_METHOD_VERSION,
        "year_days": YEAR_DAYS,
        "code_version_manifest": {
            "code_version": code_version_manifest()["code_version"],
            "note": "本视图的生成代码版本（历史值本身的代码版本见历史产物 env 字段）",
        },
    }


def legacy_view_from_metric_dict(
    metric_values: dict[str, Any],
    *,
    source_path: str = "<in-memory>",
    artifact_kind: str = "metric_dict",
    segment: str | None = None,
    engine_note: str | None = None,
) -> dict[str, Any]:
    """从「键名 -> 数值」的历史指标字典构造兼容视图。

    仅 ``LEGACY_METRIC_MAP`` 中登记的键会被导入；其余键被忽略并记录在
    ``ignored_keys``（**不**猜测它们的规范含义）。
    """
    view = _view_base(source_path=source_path, artifact_kind=artifact_kind, segment=segment)
    metrics: dict[str, Any] = {}
    imported: list[str] = []
    ignored: list[str] = []

    # 反查：历史键 -> 映射
    for key, raw in (metric_values or {}).items():
        mapping = LEGACY_METRIC_MAP.get(key)
        if mapping is None:
            ignored.append(key)
            continue
        canonical = mapping["canonical"]
        val = raw
        if val is None:
            metrics[canonical] = _legacy_metric(
                canonical,
                value=None,
                imported=False,
                reason="NOT_RECORDED_AT_TIME_OF_RUN",
                provenance="ABSENT_IN_ARTIFACT",
                historical_key=key,
            )
            continue
        try:
            fv = float(val)
        except Exception:
            metrics[canonical] = _legacy_metric(
                canonical,
                value=None,
                imported=False,
                reason=ReasonCode.INVALID_INPUT.value,
                provenance="UNPARSEABLE_IN_ARTIFACT",
                historical_key=key,
            )
            continue
        import math

        if not math.isfinite(fv):
            metrics[canonical] = _legacy_metric(
                canonical,
                value=None,
                imported=False,
                reason="NON_FINITE_IN_ARTIFACT",
                provenance="NON_FINITE_IN_ARTIFACT",
                historical_key=key,
            )
            continue
        metrics[canonical] = _legacy_metric(
            canonical,
            value=fv,
            imported=True,
            reason=None,
            provenance=LEGACY_PROVENANCE,
            historical_key=key,
            equivalence_proof=mapping["proof"],
            caveat=mapping["caveat"],
        )
        imported.append(canonical)

    # 其余全部指标 -> 不可重建
    for name in _ALL_CANONICAL:
        if name in metrics:
            continue
        metrics[name] = _legacy_metric(
            name,
            value=None,
            imported=False,
            reason=NOT_RECONSTRUCTABLE,
            provenance="REQUIRES_INPUTS_ABSENT_FROM_ARTIFACT",
            required_inputs=(
                "equity_curve / returns / trades"
                if name not in ("trade_count",)
                else "trades"
            ),
        )

    view["metrics"] = metrics
    view["imported_metrics"] = sorted(imported)
    view["not_reconstructable_metrics"] = sorted(
        n for n, m in metrics.items() if m["status"] == MetricStatus.NOT_PERFORMED.value
    )
    view["ignored_keys"] = sorted(ignored)
    view["reconstruction_status"] = (
        "RECONSTRUCTABLE_PARTIAL" if imported else "NOT_RECONSTRUCTABLE"
    )
    view["metric_status_counts"] = _counts(metrics)
    if engine_note:
        view["engine_note"] = engine_note
    return view


def _counts(metrics: dict[str, Any]) -> dict[str, int]:
    counts = {s.value: 0 for s in MetricStatus}
    for m in metrics.values():
        st = m.get("status")
        if st in counts:
            counts[st] += 1
    return counts


def legacy_view_from_wfo_payload(
    payload: dict[str, Any],
    *,
    source_path: str = "<wfo payload>",
) -> dict[str, Any]:
    """把一个 ``walk_forward_*.json`` payload 转成兼容视图集合。

    结构::

        {
          "aggregate_metrics": {...},   # 聚合层（跨窗均值），非段级指标
          "windows": { "<window_id>": <view for is_metrics>, ... },
          "aggregate_availability": {...},
        }
    """
    agg = payload.get("aggregate") or {}
    windows_out: dict[str, Any] = {}

    for w in payload.get("windows") or []:
        wid = str(w.get("window_id"))
        views: dict[str, Any] = {}
        for seg_key, seg_label in (("is_metrics", "IS_Train"), ("oos_metrics", "OOS")):
            mvals = w.get(seg_key)
            if not isinstance(mvals, dict):
                continue
            views[seg_label] = legacy_view_from_metric_dict(
                mvals,
                source_path=source_path,
                artifact_kind="wfo_window_metrics",
                segment=seg_label,
                engine_note=(
                    f"window={wid}; status={w.get('status')}; "
                    f"wfe={w.get('wfe')!r}; wfe_status={w.get('wfe_status')!r}"
                ),
            )
        windows_out[wid] = {
            "window_id": wid,
            "status": w.get("status"),
            "is": w.get("is"),
            "oos": w.get("oos"),
            "wfe": w.get("wfe"),
            "wfe_status": w.get("wfe_status"),
            "selected_params": w.get("selected_params"),
            "segment_views": views,
        }

    # 聚合层：这些是**跨窗统计量**，不是任何单个段/指标的规范值 -> 一律不导入
    aggregate_availability = {
        "aggregate_level_only": True,
        "note": (
            "aggregate 字段是跨窗统计量（均值/中位/比例），"
            "不对应任何单个段的规范指标定义，故**不导入**为指标值。"
        ),
        "available_keys": sorted(agg.keys()),
        "values": {
            k: (float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else v)
            for k, v in agg.items()
        },
        "status": MetricStatus.NOT_PERFORMED.value,
        "reason": NOT_RECONSTRUCTABLE,
    }

    return {
        **_view_base(
            source_path=source_path,
            artifact_kind="walk_forward_payload",
            segment=None,
        ),
        "n_windows": len(windows_out),
        "windows": windows_out,
        "aggregate_availability": aggregate_availability,
        "reconstruction_status": (
            "RECONSTRUCTABLE_PARTIAL" if windows_out else "NOT_RECONSTRUCTABLE"
        ),
    }


def legacy_view_from_results_row(
    row: dict[str, Any],
    *,
    source_path: str = "results.tsv",
) -> dict[str, Any]:
    """从 ``results.tsv`` 的一行构造兼容视图。

    ``results.tsv`` 存的是**聚合层**结果（``oos_sharpe_mean`` / ``wfe_mean`` /
    ``oos_positive_ratio``），**不含任何单段指标**。因此本视图的全部规范指标
    都是 ``NOT_RECONSTRUCTABLE``，只把该行原样回显为
    ``ledger_aggregate_readback``（**不赋予规范语义**）。
    """
    view = _view_base(
        source_path=source_path,
        artifact_kind="results_tsv_row",
        segment=None,
    )
    metrics = {
        name: _legacy_metric(
            name,
            value=None,
            imported=False,
            reason=NOT_RECONSTRUCTABLE,
            provenance="LEDGER_STORES_AGGREGATES_ONLY",
        )
        for name in _ALL_CANONICAL
    }
    view["metrics"] = metrics
    view["imported_metrics"] = []
    view["not_reconstructable_metrics"] = sorted(metrics)
    view["metric_status_counts"] = _counts(metrics)
    view["reconstruction_status"] = "NOT_RECONSTRUCTABLE"
    view["ledger_aggregate_readback"] = {
        "note": (
            "以下键为实验台账的**聚合/元数据**字段，非规范指标。"
            "本视图不对其做任何解释或换算。"
        ),
        "fields": {
            k: v
            for k, v in (row or {}).items()
            if isinstance(v, (str, int, float, bool, type(None)))
        },
    }
    return view


def legacy_view_to_text(view: dict[str, Any]) -> str:
    """人类可读摘要（审计用）。

    必须同时覆盖两类视图，否则摘要会对历史产物**沉默**（审计失效）：

    * ``artifact_kind == metric_dict`` —— 指标在顶层 ``metrics``；
    * ``artifact_kind == walk_forward_payload`` —— 指标埋在
      ``windows[wf].segment_views[seg].metrics``，需逐窗逐段统计。
    """
    lines = [
        "=" * 78,
        "HISTORICAL COMPATIBILITY VIEW",
        "=" * 78,
        f"  schema        : {view.get('evaluation_schema_version')}",
        f"  source        : {view.get('source_path')}",
        f"  artifact kind : {view.get('artifact_kind')}",
        f"  segment       : {view.get('segment')}",
        f"  status        : {view.get('reconstruction_status')}",
    ]

    n_imported_total = 0
    n_nrc_total = 0

    def _counts(metrics: dict[str, Any]) -> tuple[list[str], list[str]]:
        imp = [
            k
            for k, v in metrics.items()
            if isinstance(v, dict) and v.get("provenance") == LEGACY_PROVENANCE
        ]
        nrc = [
            k
            for k, v in metrics.items()
            if isinstance(v, dict) and v.get("reason") == NOT_RECONSTRUCTABLE
        ]
        return imp, nrc

    metrics = view.get("metrics")
    if isinstance(metrics, dict):
        imp = view.get("imported_metrics")
        imp = list(imp) if imp is not None else _counts(metrics)[0]
        nrc = view.get("not_reconstructable_metrics")
        nrc = list(nrc) if nrc is not None else _counts(metrics)[1]
        n_imported_total += len(imp)
        n_nrc_total += len(nrc)
        lines.append(f"  导入指标({len(imp)}) : {', '.join(imp) if imp else '(无)'}")
        lines.append(
            f"  不可重建({len(nrc)}) : {len(nrc)} 项（value=null, reason=NOT_RECONSTRUCTABLE）"
        )

    windows = view.get("windows")
    if isinstance(windows, dict):
        for wf_id, wf in windows.items():
            seg_views = (wf or {}).get("segment_views") or {}
            for seg_name, sv in seg_views.items():
                m = (sv or {}).get("metrics")
                if not isinstance(m, dict):
                    continue
                imp, nrc = _counts(m)
                n_imported_total += len(imp)
                n_nrc_total += len(nrc)
                lines.append(
                    f"  [{wf_id}/{seg_name}] 导入 {len(imp)} 项；"
                    f"不可重建 {len(nrc)} 项（reason=NOT_RECONSTRUCTABLE）"
                )

    if n_imported_total or n_nrc_total:
        lines.append(
            f"  合计          : 导入 {n_imported_total} 项 / 不可重建 {n_nrc_total} 项"
            "（不可重建项一律 value=null, reason=NOT_RECONSTRUCTABLE，绝不推断）"
        )

    if view.get("n_windows") is not None:
        lines.append(f"  窗口数        : {view.get('n_windows')}")
    return "\n".join(lines)
