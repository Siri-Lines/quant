"""Step 2 —— RAW 数据审计（只读，永不修改 RAW）。

核心职责（协议 §9 / §23）：
  1. 对每个 (symbol, timeframe) 做结构 / 完整性 / 一致性检查。
  2. 所有缺口只**记录**，不修复、不填充 —— 缺口原因是 UNKNOWN 就写 UNKNOWN。
  3. 任何脚本都不得修改 RAW；本脚本对 RAW 严格只读。

检查项（共 22 项，见 CHECKS 与 run_checks）：
  结构类
    1  file_exists              RAW 文件存在
    2  schema_columns           列名与配置一致
    3  dtypes                   数值列 dtype 可计算
    4  index_is_datetime        索引是 datetime
    5  index_tz_utc             索引可标准化为 UTC
    6  no_nat                    无 NaT
    7  index_unique             索引唯一
    8  index_monotonic          索引单调递增
  完整性类
    9  row_count                行数 > 0
   10  expected_bar_count       期望 bar 数（按 timeframe 推导）
   11  coverage_ratio           实际/期望覆盖率
   12  gap_detection            缺口检测（相邻 bar 间隔 > timeframe）
   13  gap_reason_unknown       缺口原因一律 UNKNOWN（不臆造）
   14  first_bar_alignment      首 bar 是否对齐周期边界
   15  last_bar_recency         末 bar 是否足够新（停更检测）
  数值类
   16  no_null_ohlcv            OHLCV 无缺失
   17  high_ge_low              high >= low
   18  high_ge_open_close       high >= max(open, close)
   19  low_le_open_close        low <= min(open, close)
   20  volume_non_negative      volume >= 0
   21  extreme_return           单根 bar 极端收益率（> 配置阈值）
   22  zero_volume              零成交量 bar 计数
  只读类（关键）
   RO  no_raw_mutation          审计前后快照一致（证明审计没动 RAW）

用法：
  python scripts/audit_data.py
  python scripts/audit_data.py --json reports/audit.json
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pandas as pd  # noqa: E402

from quantlab import utils  # noqa: E402

# 每项检查的元数据：(id, label, 检查对象类型)
CHECK_META = [
    ("file_exists", "RAW 文件存在", "file"),
    ("schema_columns", "列名与配置一致", "schema"),
    ("dtypes", "数值列 dtype 正确", "schema"),
    ("index_is_datetime", "索引为 datetime", "schema"),
    ("index_tz_utc", "索引可标准化 UTC", "schema"),
    ("no_nat", "索引无 NaT", "schema"),
    ("index_unique", "索引唯一", "schema"),
    ("index_monotonic", "索引单调递增", "schema"),
    ("row_count", "行数 > 0", "integrity"),
    ("expected_bar_count", "期望 bar 数可计算", "integrity"),
    ("coverage_ratio", "覆盖率 = 实际/期望", "integrity"),
    ("gap_detection", "缺口检测", "integrity"),
    ("gap_reason_unknown", "缺口原因为 UNKNOWN", "integrity"),
    ("first_bar_alignment", "首 bar 对齐周期", "integrity"),
    ("last_bar_recency", "末 bar 时效性", "integrity"),
    ("no_null_ohlcv", "OHLCV 无缺失", "value"),
    ("high_ge_low", "high >= low", "value"),
    ("high_ge_open_close", "high >= max(open,close)", "value"),
    ("low_le_open_close", "low <= min(open,close)", "value"),
    ("volume_non_negative", "volume >= 0", "value"),
    ("extreme_return", "极端收益率检测", "value"),
    ("zero_volume", "零成交量 bar", "value"),
]

PASS = "PASS"
WARN = "WARN"
FAIL = "FAIL"
SKIP = "SKIP"

_ICON = {PASS: "PASS", WARN: "WARN", FAIL: "FAIL", SKIP: "SKIP"}


def _result(check_id: str, status: str, detail: str, **extra) -> dict:
    row = {"check": check_id, "status": status, "detail": detail}
    row.update(extra)
    return row


def audit_one(
    symbol: str,
    timeframe: str,
    config: dict,
    expected_columns: list[str],
    extreme_threshold: float,
    now_utc: pd.Timestamp,
) -> dict:
    """审计单个 (symbol, timeframe)。只读。"""
    checks: list[dict] = []
    path = utils.raw_file_path(symbol, timeframe, config)

    # --- 1. 文件存在 ---
    if not path.is_file():
        checks.append(_result("file_exists", FAIL, f"缺失: {path}"))
        return {
            "symbol": symbol,
            "timeframe": timeframe,
            "path": str(path),
            "checks": checks,
            "summary": {"PASS": 0, "WARN": 0, "FAIL": 1, "SKIP": len(CHECK_META) - 1},
            "overall": FAIL,
        }
    size = path.stat().st_size
    checks.append(_result("file_exists", PASS, f"{path.name} ({size} bytes)"))

    df = pd.read_parquet(path)
    if "date" in df.columns:
        df = df.set_index("date")
    raw_index = df.index
    df.index = utils.normalize_index_utc(raw_index)
    df = df.sort_index()

    # --- 2. 列名 ---
    actual_cols = [c for c in df.columns]
    missing = [c for c in expected_columns if c not in actual_cols and c != "date"]
    extra = [c for c in actual_cols if c not in expected_columns]
    if missing:
        checks.append(_result("schema_columns", FAIL, f"缺少列: {missing}；实际={actual_cols}"))
    elif extra:
        checks.append(_result("schema_columns", WARN, f"多余列: {extra}；实际={actual_cols}"))
    else:
        checks.append(_result("schema_columns", PASS, f"列={actual_cols}"))

    # --- 3. dtypes ---
    ohlcv = [c for c in ("open", "high", "low", "close", "volume") if c in df.columns]
    bad_dtype = [c for c in ohlcv if not pd.api.types.is_numeric_dtype(df[c])]
    if bad_dtype:
        checks.append(_result("dtypes", FAIL, f"非数值列: {[(c, str(df[c].dtype)) for c in bad_dtype]}"))
    else:
        checks.append(_result("dtypes", PASS, f"OHLCV 均为数值: { {c: str(df[c].dtype) for c in ohlcv} }"))

    # --- 4. 索引 datetime ---
    is_dt = isinstance(raw_index, pd.DatetimeIndex)
    checks.append(_result("index_is_datetime", PASS if is_dt else FAIL, f"type={type(raw_index).__name__}"))

    # --- 5. 索引 UTC 可用 ---
    try:
        _ = utils.normalize_index_utc(raw_index)
        checks.append(_result("index_tz_utc", PASS, f"tz={df.index.tz}"))
    except Exception as exc:  # pragma: no cover
        checks.append(_result("index_tz_utc", FAIL, f"无法标准化 UTC: {exc}"))

    # --- 6. NaT ---
    nat_count = int(pd.isna(df.index).sum())
    checks.append(
        _result("no_nat", PASS if nat_count == 0 else FAIL, f"NaT 数量={nat_count}")
    )

    # --- 7. 唯一 ---
    dup = int(df.index.duplicated().sum())
    checks.append(_result("index_unique", PASS if dup == 0 else FAIL, f"重复时间戳={dup}"))

    # --- 8. 单调 ---
    mono = bool(df.index.is_monotonic_increasing)
    checks.append(_result("index_monotonic", PASS if mono else FAIL, f"单调递增={mono}"))

    # --- 9. 行数 ---
    n = len(df)
    checks.append(_result("row_count", PASS if n > 0 else FAIL, f"行数={n}"))

    # --- 10/11. 期望 bar 数与覆盖率 ---
    if n == 0:
        checks.append(_result("expected_bar_count", SKIP, "无数据"))
        checks.append(_result("coverage_ratio", SKIP, "无数据"))
    else:
        tf_delta = utils.timeframe_to_timedelta(timeframe)
        span = df.index[-1] - df.index[0]
        expected = int(span / tf_delta) + 1
        checks.append(
            _result("expected_bar_count", PASS, f"跨度={span} / {tf_delta} -> 期望≈{expected}")
        )
        ratio = n / expected if expected else 0.0
        status = PASS if ratio >= 0.99 else (WARN if ratio >= 0.95 else FAIL)
        checks.append(
            _result("coverage_ratio", status, f"实际={n} 期望≈{expected} 覆盖率={ratio:.4%}")
        )

    # --- 12/13. 缺口检测（原因一律 UNKNOWN）---
    if n >= 2:
        tf_delta = utils.timeframe_to_timedelta(timeframe)
        diffs = df.index.to_series().diff()
        gap_mask = diffs > tf_delta
        gap_count = int(gap_mask.sum())
        gaps = []
        for ts, d in diffs[gap_mask].items():
            missing = int(d / tf_delta) - 1
            gaps.append(
                {
                    "at": ts.isoformat(),
                    "previous": (ts - d).isoformat(),
                    "interval": str(d),
                    "missing_bars": missing,
                    "reason": "UNKNOWN",  # 不臆造原因（协议要求）
                }
            )
        total_missing = sum(g["missing_bars"] for g in gaps)
        status = PASS if gap_count == 0 else WARN
        checks.append(
            _result(
                "gap_detection",
                status,
                f"缺口段数={gap_count} 缺失 bar 总数={total_missing}",
                gaps=gaps[:200],
                gap_count=gap_count,
                total_missing_bars=total_missing,
            )
        )
        bad_reason = [g for g in gaps if g.get("reason") != "UNKNOWN"]
        checks.append(
            _result(
                "gap_reason_unknown",
                PASS if not bad_reason else FAIL,
                f"全部缺口 reason=UNKNOWN（{len(gaps)} 段）",
            )
        )
    else:
        checks.append(_result("gap_detection", SKIP, "行数不足"))
        checks.append(_result("gap_reason_unknown", SKIP, "行数不足"))

    # --- 14. 首 bar 对齐 ---
    if n > 0:
        tf_delta = utils.timeframe_to_timedelta(timeframe)
        first = df.index[0]
        # 对齐判断：从 UTC epoch 起算的偏移是否整除 timeframe
        offset_ns = int((first - pd.Timestamp("1970-01-01", tz="UTC")).total_seconds())
        tf_sec = int(tf_delta.total_seconds())
        aligned = (offset_ns % tf_sec) == 0
        checks.append(
            _result(
                "first_bar_alignment",
                PASS if aligned else WARN,
                f"首 bar={first.isoformat()} 对齐周期边界={aligned}",
            )
        )
    else:
        checks.append(_result("first_bar_alignment", SKIP, "无数据"))

    # --- 15. 时效性 ---
    if n > 0:
        tf_delta = utils.timeframe_to_timedelta(timeframe)
        last = df.index[-1]
        lag = now_utc - last
        # 允许 2 个 bar + 6 小时下载延迟
        limit = tf_delta * 2 + pd.Timedelta(hours=6)
        status = PASS if lag <= limit else WARN
        checks.append(
            _result(
                "last_bar_recency",
                status,
                f"末 bar={last.isoformat()} 滞后={lag} 阈值={limit}",
            )
        )
    else:
        checks.append(_result("last_bar_recency", SKIP, "无数据"))

    # --- 16~22. 数值检查 ---
    if n > 0 and ohlcv:
        null_counts = {c: int(df[c].isna().sum()) for c in ohlcv}
        total_null = sum(null_counts.values())
        checks.append(
            _result(
                "no_null_ohlcv",
                PASS if total_null == 0 else FAIL,
                f"缺失总数={total_null} 明细={null_counts}",
            )
        )

        def _cmp(name: str, mask_func, label: str) -> None:
            bad = int((~mask_func(df)).sum())
            checks.append(
                _result(name, PASS if bad == 0 else FAIL, f"{label} 违规 bar 数={bad}")
            )

        _cmp("high_ge_low", lambda d: d["high"] >= d["low"], "high>=low")
        _cmp(
            "high_ge_open_close",
            lambda d: (d["high"] >= d["open"]) & (d["high"] >= d["close"]),
            "high>=max(open,close)",
        )
        _cmp(
            "low_le_open_close",
            lambda d: (d["low"] <= d["open"]) & (d["low"] <= d["close"]),
            "low<=min(open,close)",
        )
        _cmp("volume_non_negative", lambda d: d["volume"] >= 0, "volume>=0")

        # extreme return
        ret = df["close"].pct_change()
        ext = ret[ret.abs() > extreme_threshold]
        checks.append(
            _result(
                "extreme_return",
                PASS if len(ext) == 0 else WARN,
                f"|收益|>{extreme_threshold:.0%} 的 bar 数={len(ext)}",
                extremes=[
                    {"at": ts.isoformat(), "return": float(v)} for ts, v in ext.items()
                ][:50],
            )
        )

        # zero volume
        zv = int((df["volume"] == 0).sum())
        checks.append(
            _result(
                "zero_volume",
                PASS if zv == 0 else WARN,
                f"零成交量 bar 数={zv}（占比 {zv / n:.4%}）",
            )
        )
    else:
        for cid in (
            "no_null_ohlcv",
            "high_ge_low",
            "high_ge_open_close",
            "low_le_open_close",
            "volume_non_negative",
            "extreme_return",
            "zero_volume",
        ):
            checks.append(_result(cid, SKIP, "无数据"))

    summary = {PASS: 0, WARN: 0, FAIL: 0, SKIP: 0}
    for c in checks:
        summary[c["status"]] += 1
    overall = FAIL if summary[FAIL] else (WARN if summary[WARN] else PASS)

    return {
        "symbol": symbol,
        "timeframe": timeframe,
        "path": str(path),
        "file_size": size,
        "row_count": n,
        "first_bar": df.index[0].isoformat() if n else None,
        "last_bar": df.index[-1].isoformat() if n else None,
        "checks": checks,
        "summary": summary,
        "overall": overall,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Step2: RAW 数据审计（只读）")
    parser.add_argument("--config", default=None)
    parser.add_argument("--json", default=None, help="输出 JSON 报告路径")
    parser.add_argument("--symbols", nargs="*", default=None)
    parser.add_argument("--timeframes", nargs="*", default=None)
    parser.add_argument(
        "--universe",
        nargs="?",
        const="configs/universe.yaml",
        default=None,
        help="从横截面 universe 配置文件读取标的（默认 configs/universe.yaml）",
    )
    args = parser.parse_args(argv)

    config = utils.load_config(args.config)
    symbols, symbols_source = utils.resolve_symbol_set(
        config, args.symbols, args.universe
    )
    data_cfg = config.get("data", {})
    audit_cfg = config.get("audit", {})
    expected_columns = list(data_cfg.get("columns", []))
    extreme_threshold = float(audit_cfg.get("extreme_return_threshold", 0.30))

    raw_dir = utils.resolve_path(data_cfg.get("raw_dir", "data/raw"))
    before = {str(p.relative_to(raw_dir)): (p.stat().st_size, p.stat().st_mtime_ns)
              for p in raw_dir.rglob("*.parquet")} if raw_dir.is_dir() else {}

    now_utc = pd.Timestamp.now(tz="UTC")

    print("=" * 78)
    print("Step 2  RAW 数据审计（只读，缺口原因一律 UNKNOWN，不修复不填充）")
    print("=" * 78)
    print(f"  RAW 目录   : {raw_dir}")
    print(f"  标的来源   : {symbols_source}（{len(symbols) if symbols else 'config 默认'} 个标的）")
    print(f"  检查项数   : {len(CHECK_META)} 项/文件")
    print(f"  极端收益阈值: {extreme_threshold:.0%}")
    print()

    results = []
    for symbol, timeframe in utils.iter_symbol_timeframe(
        config, symbols, args.timeframes
    ):
        res = audit_one(symbol, timeframe, config, expected_columns, extreme_threshold, now_utc)
        results.append(res)
        s = res["summary"]
        print("-" * 78)
        print(f"[{res['overall']}] {symbol} {timeframe}  行数={res.get('row_count', 0)}")
        print(f"       {res['path']}")
        print(f"       PASS={s[PASS]} WARN={s[WARN]} FAIL={s[FAIL]} SKIP={s[SKIP]}")
        for c in res["checks"]:
            if c["status"] in (FAIL, WARN):
                print(f"       [{c['status']}] {c['check']}: {c['detail']}")
        if res.get("first_bar"):
            print(f"       范围: {res['first_bar']} -> {res['last_bar']}")

    after = {str(p.relative_to(raw_dir)): (p.stat().st_size, p.stat().st_mtime_ns)
             for p in raw_dir.rglob("*.parquet")} if raw_dir.is_dir() else {}
    mutated = before != after

    # 只读性验证（关键检查 23）
    ro_check = _result(
        "no_raw_mutation",
        PASS if not mutated else FAIL,
        f"审计前后 RAW 快照一致={not mutated}（文件数 {len(before)} -> {len(after)}）",
    )

    print()
    print("=" * 78)
    print("汇总")
    print("=" * 78)
    totals = {PASS: 0, WARN: 0, FAIL: 0, SKIP: 0}
    for res in results:
        for k in totals:
            totals[k] += res["summary"][k]
    print(f"  文件数        : {len(results)}")
    print(f"  检查项合计    : PASS={totals[PASS]} WARN={totals[WARN]} FAIL={totals[FAIL]} SKIP={totals[SKIP]}")
    print(f"  只读性验证    : [{ro_check['status']}] {ro_check['detail']}")

    worst = FAIL if any(r["overall"] == FAIL for r in results) or mutated else (
        WARN if any(r["overall"] == WARN for r in results) else PASS
    )
    print(f"  总体判定      : {worst}")

    payload = {
        "generated_at": utils.utc_now_iso(),
        "raw_dir": str(raw_dir),
        "total_checks_per_file": len(CHECK_META),
        "readonly_verification": ro_check,
        "files": results,
        "totals": totals,
        "overall": worst,
        "env": utils.env_fingerprint(),
        "config_hash": utils.config_hash(config),
    }

    out = args.json
    if out is None:
        out = utils.report_path(config, "audit_report.json")
    utils.write_json(out, payload)
    print(f"  报告已写出    : {utils.resolve_path(out)}")

    return 1 if worst == FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
