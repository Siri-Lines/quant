"""资金费率（funding rate）成本项：记录 → 宽表 → 对齐到 1h bar。

本模块只做**数据形状变换与断言**，不做任何 I/O 写盘、不 import 台账。
成本数学在 :mod:`quantlab.strategies.cross_sectional`（策略层）里算，
保证 ``signals_to_equity`` / ``bar_returns`` 用**同一套**口径。

对齐语义（P19 推荐算法 A，见 ``reports/phase2-p19-funding-design.md`` §5.3）
--------------------------------------------------------------------
* 结算时刻是**离散时间点**，不是每根 bar 都有一个值 ⇒ **事件式**对齐；
* ``fundingTime`` 有 ``+1ms`` 偏移的脏记录 ⇒ 一律 ``floor("h")`` 归一；
* **不做 ``reindex(method="ffill")``** —— 那会把 8h 前的费率前推到 8 根 bar 上
  （成本放大 8 倍），是本项最容易犯的错；
* **不做 ``rate / 8``** —— 不同标的 8h / 4h 混排，逐个事件自带费率才对；
* 「该小时本无结算」⇒ 结构性 0.0（合理）；
  「该有结算却缺数据」⇒ :class:`FundingAlignmentError` **硬失败**（不得静默为 0）。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Mapping, Sequence

import numpy as np
import pandas as pd

#: Binance USDT-M 永续的结算小时（UTC）。全部标的是这 6 个小时的子集。
SETTLEMENT_HOURS_UTC: tuple[int, ...] = (0, 4, 8, 12, 16, 20)

#: 观察到的合法结算间隔（小时）。8h ⇒ 3 次/天；4h ⇒ 6 次/天。
LEGAL_INTERVALS_HOURS: tuple[int, ...] = (4, 8)

COL_SYMBOL = "symbol"
COL_FUNDING_TIME = "fundingTime"
COL_FUNDING_RATE = "fundingRate"
COL_MARK_PRICE = "markPrice"
COL_RATE_TYPE = "rateType"
COL_FUNDING_HOUR = "funding_hour"

REQUIRED_COLUMNS: tuple[str, ...] = (COL_SYMBOL, COL_FUNDING_TIME, COL_FUNDING_RATE)


class FundingAlignmentError(ValueError):
    """资金费率数据不满足对齐前置条件（fail-closed，绝不静默补 0）。"""


class FundingConfigError(ValueError):
    """配置里的 ``costs.funding`` 缺失/类型不对（**无隐式默认**）。"""


def read_funding_settings(config: Mapping[str, object]) -> dict[str, object]:
    """读取并**强制校验** ``costs.funding`` 开关（P20 B3：不得有静默默认）。

    规则：
      * ``costs`` / ``costs.funding`` 必须存在；
      * ``enabled`` 必须是**真正的 bool**（``False`` 与 ``None`` 不可混用，
        字符串 ``"false"`` 一律拒绝 —— 那是「可声明的状态不是状态」）；
      * ``enabled=True`` 时必须同时给出非空 ``raw_dir``。
    """
    costs = config.get("costs")
    if not isinstance(costs, Mapping):
        raise FundingConfigError("配置缺少 costs 区块")
    if "funding" not in costs:
        raise FundingConfigError(
            "配置缺少 costs.funding —— 资金费率开关**必须显式声明**"
            "（如 `funding: {enabled: false}`），不接受隐式默认"
        )
    block = costs["funding"]
    if not isinstance(block, Mapping):
        raise FundingConfigError(f"costs.funding 必须是映射，实际 {type(block).__name__}")
    if "enabled" not in block:
        raise FundingConfigError("costs.funding.enabled 必须显式给出 true/false")
    enabled = block["enabled"]
    if not isinstance(enabled, bool):
        raise FundingConfigError(
            f"costs.funding.enabled 必须是 bool，实际 {type(enabled).__name__}={enabled!r}"
            "（字符串 'false' 不等于 False）"
        )
    raw_dir = str(block.get("raw_dir") or "").strip()
    if enabled and not raw_dir:
        raise FundingConfigError("costs.funding.enabled=true 时必须给出非空 raw_dir")
    return {"enabled": enabled, "raw_dir": raw_dir}


@dataclass(frozen=True)
class CadenceInfo:
    """单个标的的结算节奏（**从数据自身推断**，不硬编码）。"""

    symbol: str
    hours: tuple[int, ...]
    interval_hours: int
    n_settlements: int
    first: pd.Timestamp
    last: pd.Timestamp

    @property
    def per_day(self) -> int:
        return 24 // self.interval_hours


def normalize_records(records: pd.DataFrame) -> pd.DataFrame:
    """规范化长表：``fundingTime``(ms) → UTC 整点，**保留原始列**。

    断言（任一条不满足即抛 :class:`FundingAlignmentError`）：
      * 必需列齐全，且 ``fundingRate`` 可转 float；
      * ``funding_hour`` 落在 :data:`SETTLEMENT_HOURS_UTC` 内；
      * 同一 ``(symbol, funding_hour)`` **至多一条**（重复 ⇒ 语义不明，不得静默取一）。
    """
    if not isinstance(records, pd.DataFrame):
        raise FundingAlignmentError("records 必须是 DataFrame")
    missing = [c for c in REQUIRED_COLUMNS if c not in records.columns]
    if missing:
        raise FundingAlignmentError(f"缺少必需列：{missing}（实际列={list(records.columns)}）")
    if len(records) == 0:
        raise FundingAlignmentError("records 为空 —— 拒绝在空集合上做对齐")

    out = records.copy()
    ts = pd.to_datetime(out[COL_FUNDING_TIME], unit="ms", utc=True, errors="raise")
    out[COL_FUNDING_HOUR] = ts.dt.floor("h")

    rate = pd.to_numeric(out[COL_FUNDING_RATE], errors="raise")
    if not np.isfinite(rate.to_numpy(dtype="float64")).all():
        raise FundingAlignmentError("fundingRate 含非有限值")
    out[COL_FUNDING_RATE] = rate.astype("float64")

    bad_hour = ~out[COL_FUNDING_HOUR].dt.hour.isin(SETTLEMENT_HOURS_UTC)
    if bool(bad_hour.any()):
        offenders = sorted(
            {str(x) for x in out.loc[bad_hour, COL_FUNDING_HOUR].head(5)}
        )
        raise FundingAlignmentError(
            f"{int(bad_hour.sum())} 条结算时刻不在 {SETTLEMENT_HOURS_UTC} UTC 内，"
            f"例如 {offenders}"
        )

    dup = out.duplicated(subset=[COL_SYMBOL, COL_FUNDING_HOUR], keep=False)
    if bool(dup.any()):
        offenders = out.loc[dup, [COL_SYMBOL, COL_FUNDING_HOUR]].head(5).to_dict("records")
        raise FundingAlignmentError(
            f"{int(dup.sum())} 条 (symbol, funding_hour) 重复 —— 同一小时多次结算的"
            f"语义不明，拒绝静默取一或求和；例如 {offenders}"
        )

    return out.sort_values([COL_SYMBOL, COL_FUNDING_HOUR]).reset_index(drop=True)


def detect_cadence(records: pd.DataFrame) -> dict[str, CadenceInfo]:
    """从 ``funding_hour`` 差分**推断**每个标的的结算节奏。

    硬断言：每个标的的相邻间隔必须唯一且 ∈ :data:`LEGAL_INTERVALS_HOURS`。
    **禁止**调用方假设「一律 8h」（实测 40 标的中 6 个是 4h）。
    """
    if COL_FUNDING_HOUR not in records.columns:
        records = normalize_records(records)
    out: dict[str, CadenceInfo] = {}
    for sym, grp in records.groupby(COL_SYMBOL, sort=True):
        hours_series = grp[COL_FUNDING_HOUR].sort_values()
        if len(hours_series) < 2:
            raise FundingAlignmentError(f"{sym} 只有 {len(hours_series)} 条结算记录 —— 无法推断节奏")
        diffs = hours_series.diff().dropna().dt.total_seconds().div(3600.0)
        uniq = sorted({float(x) for x in diffs.unique()})
        if len(uniq) != 1:
            raise FundingAlignmentError(
                f"{sym} 的结算间隔不唯一：{uniq} —— 中途换过节奏，需显式裁定分段口径"
            )
        interval = int(round(uniq[0]))
        if interval not in LEGAL_INTERVALS_HOURS:
            raise FundingAlignmentError(
                f"{sym} 的结算间隔 {interval}h 不在 {LEGAL_INTERVALS_HOURS} 内"
            )
        hours = tuple(sorted({int(h) for h in hours_series.dt.hour.unique()}))
        if len(hours) != 24 // interval:
            raise FundingAlignmentError(
                f"{sym} 的结算小时 {hours} 与间隔 {interval}h 不一致"
                f"（应为 {24 // interval} 个时点）"
            )
        out[str(sym)] = CadenceInfo(
            symbol=str(sym),
            hours=hours,
            interval_hours=interval,
            n_settlements=int(len(hours_series)),
            first=hours_series.iloc[0],
            last=hours_series.iloc[-1],
        )
    return out


def to_wide(records: pd.DataFrame) -> pd.DataFrame:
    """长表 → 宽表（index=``funding_hour``，columns=symbol，values=费率）。"""
    if COL_FUNDING_HOUR not in records.columns:
        records = normalize_records(records)
    wide = records.pivot(
        index=COL_FUNDING_HOUR, columns=COL_SYMBOL, values=COL_FUNDING_RATE
    )
    wide = wide.sort_index()
    wide.index.name = COL_FUNDING_HOUR
    return wide.astype("float64")


def inspect_coverage(
    records: pd.DataFrame,
    cadence: Mapping[str, CadenceInfo],
    *,
    start: pd.Timestamp,
    end: pd.Timestamp,
) -> dict[str, dict[str, object]]:
    """逐标的覆盖体检（**不抛错**，返回 status 供调用方决定）。

    ``status`` 取值：

    * ``OK`` —— 区间内条数达到期望，且无内部缺口；
    * ``TRUNCATED`` —— 序列在 ``end`` **之前**结束（合约下架/改名属正常，不是缺口）；
    * ``HEAD_MISSING`` —— 序列在 ``start`` **之后**才开始；
    * ``GAP`` —— 区间内有 > 一个间隔的空洞（**真缺陷**）；
    * ``SHORT`` —— 条数不足但找不到明确边界（**真缺陷**）。

    ``validate_coverage`` 是它的严格包装：任何非 ``OK`` 都抛错。
    """
    if not (start < end):
        raise FundingAlignmentError(f"空/倒置区间：start={start} end={end}")
    span_h = (end - start).total_seconds() / 3600.0
    out: dict[str, dict[str, object]] = {}
    for sym, info in cadence.items():
        allst = records.loc[records[COL_SYMBOL] == sym, COL_FUNDING_HOUR].sort_values()
        inside = allst[(allst >= start) & (allst < end)]
        expected = int(np.ceil(span_h / info.interval_hours))
        interval = float(info.interval_hours)

        status = "OK"
        max_gap = interval if len(inside) >= 2 else 0.0
        if len(inside) >= 2:
            gaps = inside.diff().dropna().dt.total_seconds().div(3600.0)
            max_gap = float(gaps.max())
            if max_gap > interval:
                status = "GAP"
        if status == "OK" and len(inside) != expected:
            last_before_end = allst[allst < end]
            if len(last_before_end) and last_before_end.iloc[-1] < end - pd.Timedelta(hours=info.interval_hours):
                status = "TRUNCATED"
            elif len(allst) and allst.iloc[0] > start:
                status = "HEAD_MISSING"
            else:
                status = "SHORT"

        out[sym] = {
            "status": status,
            "interval_hours": info.interval_hours,
            "n_settlements": int(len(inside)),
            "expected": expected,
            "max_gap_hours": max_gap,
            "first_in_window": str(inside.iloc[0]) if len(inside) else "",
            "last_in_window": str(inside.iloc[-1]) if len(inside) else "",
            "first_raw": str(allst.iloc[0]) if len(allst) else "",
            "last_raw": str(allst.iloc[-1]) if len(allst) else "",
        }
    return out


def validate_coverage(
    records: pd.DataFrame,
    cadence: Mapping[str, CadenceInfo],
    *,
    start: pd.Timestamp,
    end: pd.Timestamp,
) -> dict[str, dict[str, object]]:
    """严格版：``status != OK`` 即 :class:`FundingAlignmentError`（fail-closed）。"""
    report = inspect_coverage(records, cadence, start=start, end=end)
    bad = {s: r for s, r in report.items() if r["status"] != "OK"}
    if bad:
        detail = "; ".join(
            f"{s}={r['status']}({r['n_settlements']}/{r['expected']}, "
            f"末条={r['last_raw'] or '-'}, 最大间隔={r['max_gap_hours']}h)"
            for s, r in list(bad.items())[:5]
        )
        raise FundingAlignmentError(
            f"{len(bad)} 个标的在本段内覆盖不完整：{detail}"
        )
    return report


def align_to_bars(
    wide: pd.DataFrame,
    bar_index: pd.DatetimeIndex,
    columns: Sequence[str],
    cadence: Mapping[str, CadenceInfo],
) -> pd.DataFrame:
    """把宽表费率对齐到 bar 栅格，返回与 ``bar_index × columns`` 同形的矩阵。

    * **索引一致性守卫在 reindex 之前**（``reindex`` 会静默重排）；
    * 非结算小时 ⇒ ``0.0``（结构性无结算，合理）；
    * 应结算却缺 ⇒ :class:`FundingAlignmentError`（**不得静默为 0**）；
    * 半开区间：``bar_index`` 最后一个 bar 之后的结算**不进入**本段。
    """
    idx = pd.DatetimeIndex(bar_index)
    if idx.tz is None:
        raise FundingAlignmentError("bar_index 必须 tz-aware（UTC）")
    if not idx.is_monotonic_increasing or idx.has_duplicates:
        raise FundingAlignmentError("bar_index 必须严格递增且无重复")
    cols = list(columns)
    if len(cols) != len(set(cols)):
        raise FundingAlignmentError("columns 含重复标的")

    missing_cadence = [c for c in cols if c not in cadence]
    if missing_cadence:
        raise FundingAlignmentError(
            f"以下标的有 bar 但无资金费率节奏信息：{missing_cadence}"
        )
    extra = [c for c in wide.columns if c not in cols]
    if extra:
        raise FundingAlignmentError(f"宽表含未在 columns 中的标的：{extra[:5]}")

    # ---- 索引一致性守卫：必须先于任何 reindex ----
    if not wide.index.is_monotonic_increasing:
        raise FundingAlignmentError("宽表 funding_hour 索引非递增 —— 拒绝重排")

    sub = wide.reindex(index=idx, columns=cols)
    if list(sub.columns) != cols:
        raise FundingAlignmentError("reindex 后列序与 columns 不一致")

    hours = idx.hour.to_numpy()
    n_expected = 0
    for sym in cols:
        expected_mask = np.isin(hours, np.asarray(cadence[sym].hours, dtype=int))
        col = sub[sym]
        values = col.to_numpy(dtype="float64")
        is_na = np.isnan(values)
        missing = expected_mask & is_na
        if bool(missing.any()):
            sample = [str(x) for x in idx[missing][:3]]
            raise FundingAlignmentError(
                f"{sym} 有 {int(missing.sum())} 个应结算小时缺数据"
                f"（节奏 {cadence[sym].interval_hours}h，例如 {sample}）"
                f" —— 拒绝静默补 0（INSUFFICIENT_DATA）"
            )
        # 结构性无结算 ⇒ 0.0（此时 is_na 为 True 的只可能是非结算小时）
        sub[sym] = np.where(is_na, 0.0, values)
        n_expected += int(expected_mask.sum())

    if n_expected == 0:
        raise FundingAlignmentError("对齐后没有任何应结算小时 —— 检查段区间与数据区间是否相交")

    return sub.astype("float64")


def funding_cost_series(
    weights_signed: pd.DataFrame, rates_aligned: pd.DataFrame
) -> pd.Series:
    """``funding_cost[t] = Σ_i w[i,t] * rate[i,t]``（正 = 付出）。

    ``w`` **有符号**（多正、空负）⇒ ``rate>0`` 时多头付、空头收。
    **不做 /8**：每条费率已经是该次结算的实际比率。
    """
    if not weights_signed.index.equals(rates_aligned.index):
        raise FundingAlignmentError("weights 与 rates 的 bar 索引不一致 —— 拒绝重排")
    if list(weights_signed.columns) != list(rates_aligned.columns):
        raise FundingAlignmentError("weights 与 rates 的列（标的）顺序不一致")
    if bool(rates_aligned.isna().to_numpy().any()):
        raise FundingAlignmentError("rates 含缺失值 —— 须先经 align_to_bars 填补结构性 0")
    return (weights_signed * rates_aligned).sum(axis=1).rename("funding_cost")


# ----------------------------------------------------------------------
# 读取 RAW（只读；不写盘）
# ----------------------------------------------------------------------


def symbol_to_filename(symbol: str) -> str:
    """``1000LUNC/USDT:USDT`` → ``1000LUNC_USDT_USDT_funding.csv``。"""
    return symbol.replace("/", "_").replace(":", "_") + "_funding.csv"


def load_raw_records(raw_dir: "str | Path", symbols: Iterable[str]) -> pd.DataFrame:
    """从 ``raw_dir`` 读取逐标的 CSV，拼成长表（**缺文件即失败**）。"""
    from pathlib import Path as _Path

    root = _Path(raw_dir)
    if not root.is_dir():
        raise FundingAlignmentError(f"资金费率 RAW 目录不存在：{root}")
    frames: list[pd.DataFrame] = []
    missing: list[str] = []
    for sym in symbols:
        p = root / symbol_to_filename(sym)
        if not p.is_file():
            missing.append(sym)
            continue
        df = pd.read_csv(p)
        if COL_FUNDING_HOUR not in df.columns:
            raise FundingAlignmentError(f"{p.name} 缺少 {COL_FUNDING_HOUR} 列")
        df[COL_FUNDING_HOUR] = pd.to_datetime(df[COL_FUNDING_HOUR], utc=True, errors="raise")
        frames.append(df)
    if missing:
        raise FundingAlignmentError(
            f"{len(missing)} 个标的无资金费率文件：{missing}（先跑 download_funding.py）"
        )
    if not frames:
        raise FundingAlignmentError("没有任何资金费率记录")
    return pd.concat(frames, ignore_index=True)


def build_aligned_rates(
    records: pd.DataFrame,
    bar_index: pd.DatetimeIndex,
    columns: Sequence[str],
) -> tuple[pd.DataFrame, dict[str, object]]:
    """端到端：长表 → 归一 → 节奏 → 覆盖校验 → 对齐到 bar 栅格。

    覆盖窗口取 ``[bar_index[0], bar_index[-1] + 1 bar)`` —— **半开**，
    右端点上的结算属于下一段，必须排除。
    """
    idx = pd.DatetimeIndex(bar_index)
    if len(idx) < 2:
        raise FundingAlignmentError("bar 少于 2 根 —— 无法推断步长")
    step = idx[1] - idx[0]
    if step != pd.Timedelta(hours=1):
        raise FundingAlignmentError(f"只支持 1h bar，实际步长 {step}")
    start = idx[0]
    end = idx[-1] + step

    norm = normalize_records(records)
    norm = norm[(norm[COL_FUNDING_HOUR] >= start) & (norm[COL_FUNDING_HOUR] < end)]
    cadence = detect_cadence(norm)
    coverage = validate_coverage(norm, cadence, start=start, end=end)
    rates = align_to_bars(to_wide(norm), idx, columns, cadence)
    meta = {
        "window": [str(start), str(end)],
        "n_records": int(len(norm)),
        "cadence": {
            s: {"interval_hours": c.interval_hours, "hours": list(c.hours)}
            for s, c in cadence.items()
        },
        "coverage": coverage,
        "by_interval": {
            str(k): sorted(s for s, c in cadence.items() if c.interval_hours == k)
            for k in sorted({c.interval_hours for c in cadence.values()})
        },
    }
    return rates, meta
