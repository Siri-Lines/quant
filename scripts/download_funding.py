"""下载 Binance USDT-M 永续**资金费率**（funding rate）到 RAW（P20）。

与 ``download_data.py`` 的关系
------------------------------
``download_data.py`` 只调 ``/fapi/v1/klines``（OHLCV）。资金费率是**独立数据族**
（时间点、非 bar 栅格，见 ``reports/phase2-p13-funding-rate-recon.md`` §3.1），
所以单独一个下载器，写到 ``<raw_dir>/funding/`` 子目录，**不碰 K 线文件**。

写盘
----
一律经 :func:`quantlab.frozen_preflight.guarded_write_text`（已接线原语）——
不直接 ``open(...,"w")`` / ``to_parquet``，因此无需登记写盘白名单。

落盘形态
--------
``<raw_dir>/funding/<SYMBOL>_funding.csv``，列：
``symbol, fundingTime, fundingRate, markPrice, rateType, funding_hour``

* ``fundingTime`` / ``markPrice`` / ``rateType`` 是**原始列**，逐字节保留 API 返回值；
* ``funding_hour`` = ``fundingTime`` 的 ``floor("h")``（UTC）——
  API 有 ``+1ms`` 偏移的脏记录（实测 437 条），不归一就与 1h bar 对不上。

校验（不通过即非零退出）
------------------------
1. 每个标的的结算间隔**从数据推断**，必须唯一且 ∈ {4h, 8h}；
2. 结算小时必须落在 {0,4,8,12,16,20} UTC；
3. ``[start, end)`` 内**逐标的 100% 覆盖**（条数 = span/interval，最大间隔 = interval）；
4. 同一 ``(symbol, funding_hour)`` 至多一条。

**不读、不写任何 OOS / 台账产物**；区间默认截止到 ``2025-07-01``（TRUE_OOS 起点之前），
避免把 OOS 段的数据拉进工作区。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Sequence

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(_ROOT / "scripts"))

import pandas as pd  # noqa: E402

from quantlab import funding as fnd  # noqa: E402
from quantlab import utils  # noqa: E402
from quantlab.frozen_preflight import guarded_write_text  # noqa: E402

FAPI_BASE = "https://fapi.binance.com"
FUNDING_ENDPOINT = "/fapi/v1/fundingRate"
PAGE_LIMIT = 1000  # Binance /fapi/v1/fundingRate 硬上限
PROXY_VARS = (
    "http_proxy", "https_proxy", "all_proxy",
    "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY",
    "no_proxy", "NO_PROXY",
)
UNIVERSE_PATH = "configs/universe-pit.yaml"
DEFAULT_START = "2024-01-01"
DEFAULT_END = "2025-07-01"  # IS_Train + IS_Validate 的右端；**不含 TRUE_OOS**
TIMEOUT = 30
RETRIES = 3
SLEEP_BETWEEN_SYMBOLS = 0.25


def _log(msg: str) -> None:
    print(msg, flush=True)


def strip_proxy_env() -> None:
    """进程内删除代理变量（本机系统代理会让 fapi 返回 502）。"""
    for key in PROXY_VARS:
        os.environ.pop(key, None)


def _symbol_to_filename(symbol: str) -> str:
    """``1000LUNC/USDT:USDT`` → ``1000LUNC_USDT_USDT_funding.csv``（单一来源在 funding 模块）。"""
    return fnd.symbol_to_filename(symbol)


def _ms(day: str) -> int:
    return int(pd.Timestamp(day, tz="UTC").timestamp() * 1000)


def fetch_funding(symbol: str, *, start_ms: int, end_ms: int) -> list[dict[str, Any]]:
    """分页拉取 ``[start_ms, end_ms)`` 内的全部结算记录（按 fundingTime 升序）。"""
    out: list[dict[str, Any]] = []
    cursor = start_ms
    while True:
        query = urllib.parse.urlencode(
            {
                "symbol": symbol.replace("/", "").replace(":USDT", ""),
                "startTime": cursor,
                "endTime": end_ms - 1,
                "limit": PAGE_LIMIT,
            }
        )
        url = f"{FAPI_BASE}{FUNDING_ENDPOINT}?{query}"
        last_exc: Exception | None = None
        for attempt in range(1, RETRIES + 1):
            try:
                with urllib.request.urlopen(url, timeout=TIMEOUT) as resp:
                    payload = json.loads(resp.read().decode("utf-8"))
                break
            except Exception as exc:  # noqa: BLE001 - 网络层统一重试
                last_exc = exc
                if attempt == RETRIES:
                    raise RuntimeError(f"{symbol} 拉取失败（{RETRIES} 次）：{exc}") from exc
                time.sleep(1.0 * attempt)
        if last_exc is not None and not isinstance(payload, list):
            raise RuntimeError(f"{symbol} 返回非列表：{type(payload)}")
        if not isinstance(payload, list):
            raise RuntimeError(f"{symbol} 返回非列表：{type(payload)}")
        if not payload:
            break
        out.extend(payload)
        if len(payload) < PAGE_LIMIT:
            break
        cursor = int(payload[-1]["fundingTime"]) + 1
    return out


def _records_frame(symbol: str, rows: Sequence[dict[str, Any]]) -> pd.DataFrame:
    """API 原始行 → 原始列全保留 + ``funding_hour``（floor 到整点）。"""
    if not rows:
        raise fnd.FundingAlignmentError(f"{symbol} 返回 0 条结算记录")
    df = pd.DataFrame(rows)
    for col in (fnd.COL_MARK_PRICE, fnd.COL_RATE_TYPE):
        if col not in df.columns:
            df[col] = ""
    df = df[[
        fnd.COL_SYMBOL,
        fnd.COL_FUNDING_TIME,
        fnd.COL_FUNDING_RATE,
        fnd.COL_MARK_PRICE,
        fnd.COL_RATE_TYPE,
    ]].copy()
    df[fnd.COL_SYMBOL] = symbol
    df[fnd.COL_FUNDING_TIME] = pd.to_numeric(df[fnd.COL_FUNDING_TIME], errors="raise").astype("int64")
    df[fnd.COL_FUNDING_RATE] = pd.to_numeric(df[fnd.COL_FUNDING_RATE], errors="raise").astype("float64")
    df[fnd.COL_FUNDING_HOUR] = (
        pd.to_datetime(df[fnd.COL_FUNDING_TIME], unit="ms", utc=True).dt.floor("h")
    )
    return df.sort_values(fnd.COL_FUNDING_TIME).reset_index(drop=True)


def _csv_text(df: pd.DataFrame) -> str:
    """确定性 CSV 文本（``funding_hour`` 用 ISO8601 UTC）。"""
    out = df.copy()
    out[fnd.COL_FUNDING_HOUR] = out[fnd.COL_FUNDING_HOUR].dt.strftime("%Y-%m-%dT%H:%M:%S%z")
    return out.to_csv(index=False, lineterminator="\n")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="下载 Binance USDT-M 永续资金费率到 RAW")
    ap.add_argument("--start", default=DEFAULT_START, help="起始日（UTC 含）")
    ap.add_argument("--end", default=DEFAULT_END, help="结束日（UTC 不含）")
    ap.add_argument("--universe", default=UNIVERSE_PATH, help="标的来源（PIT universe）")
    ap.add_argument("--outdir", default=None, help="输出目录（默认取 config 的 raw_dir/funding）")
    ap.add_argument("--symbols", nargs="*", default=None, help="覆盖标的列表（调试用）")
    ap.add_argument("--dry-run", action="store_true", help="只拉取校验，不写盘")
    args = ap.parse_args(argv)

    strip_proxy_env()
    config = utils.load_config()
    raw_dir = str((config.get("data") or {}).get("raw_dir") or "").strip()
    if not raw_dir:
        _log("[funding] 拒绝：config.data.raw_dir 未声明")
        return 2
    outdir = Path(args.outdir) if args.outdir else Path(raw_dir) / "funding"
    outdir.mkdir(parents=True, exist_ok=True)

    if args.symbols:
        symbols = list(args.symbols)
    else:
        up = _ROOT / args.universe
        if not up.is_file():
            _log(f"[funding] 拒绝：universe 不存在 {args.universe}")
            return 2
        symbols = utils.universe_symbols(utils.load_universe(up))
    if not symbols:
        _log("[funding] 拒绝：标的列表为空")
        return 2

    start = pd.Timestamp(args.start, tz="UTC")
    end = pd.Timestamp(args.end, tz="UTC")
    if not (start < end):
        _log(f"[funding] 拒绝：空/倒置区间 {start} -> {end}")
        return 2
    start_ms, end_ms = _ms(args.start), _ms(args.end)

    _log("=" * 78)
    _log(f"资金费率下载：{len(symbols)} 标的  [{start} , {end})")
    _log(f"输出目录：{outdir}   dry_run={args.dry_run}")
    _log("=" * 78)

    frames: list[pd.DataFrame] = []
    failures: list[dict[str, str]] = []
    for i, sym in enumerate(symbols, 1):
        try:
            rows = fetch_funding(sym, start_ms=start_ms, end_ms=end_ms)
            df = _records_frame(sym, rows)
            frames.append(df)
            if not args.dry_run:
                target = outdir / _symbol_to_filename(sym)
                written = guarded_write_text(target, _csv_text(df))
                _log(f"  [{i:02d}/{len(symbols)}] {sym:<22} {len(df):>5} 条 -> {written.name}")
            else:
                _log(f"  [{i:02d}/{len(symbols)}] {sym:<22} {len(df):>5} 条 (dry-run)")
        except Exception as exc:  # noqa: BLE001
            failures.append({"symbol": sym, "error": str(exc)})
            _log(f"  [{i:02d}/{len(symbols)}] {sym:<22} ❌ {exc}")
        time.sleep(SLEEP_BETWEEN_SYMBOLS)

    if not frames:
        _log("[funding] 全部失败 —— 不产出任何结论")
        return 1

    records = pd.concat(frames, ignore_index=True)
    _log("\n" + "-" * 78)
    _log("校验：归一 / 节奏推断 / 覆盖度")
    _log("-" * 78)
    try:
        norm = fnd.normalize_records(records)
        cadence = fnd.detect_cadence(norm)
        report = fnd.inspect_coverage(norm, cadence, start=start, end=end)
    except fnd.FundingAlignmentError as exc:
        _log(f"[funding] 校验失败：{exc}")
        return 1

    by_interval: dict[int, list[str]] = {}
    for sym, info in cadence.items():
        by_interval.setdefault(info.interval_hours, []).append(sym)
    for interval in sorted(by_interval):
        group = sorted(by_interval[interval])
        _log(
            f"  {interval}h 节奏（{24 // interval} 次/天）：{len(group)} 个标的 —— "
            + ", ".join(s.split("/")[0] for s in group)
        )

    # 归一：有多少条带亚秒偏移（必须 floor 才与 1h bar 对得上）
    ts = pd.to_datetime(records[fnd.COL_FUNDING_TIME], unit="ms", utc=True)
    offsets = int((ts != ts.dt.floor("h")).sum())
    _log(f"  记录总数 = {len(norm)}；带亚秒偏移（floor 前 ≠ 整点）= {offsets} 条（已归一）")

    hard = {s: r for s, r in report.items() if r["status"] in ("GAP", "SHORT")}
    soft = {s: r for s, r in report.items() if r["status"] in ("TRUNCATED", "HEAD_MISSING")}
    if soft:
        _log(f"\n  ⚠️ {len(soft)} 个标的序列未铺满请求区间（**合约生命周期**，非数据缺口）：")
        for sym, r in sorted(soft.items()):
            _log(
                f"    {sym:<22} {r['status']:<12} 区间内 {r['n_settlements']}/{r['expected']}，"
                f"原始首末 = {r['first_raw']} → {r['last_raw']}"
            )
    if hard:
        _log(f"\n[funding] ❌ {len(hard)} 个标的区间内**有真实缺口**：")
        for sym, r in sorted(hard.items()):
            _log(
                f"    {sym:<22} {r['status']:<12} {r['n_settlements']}/{r['expected']}，"
                f"最大间隔 {r['max_gap_hours']}h（节奏 {r['interval_hours']}h）"
            )
        return 1

    if failures:
        _log(f"\n[funding] ❌ {len(failures)} 个标的下载失败：")
        for f in failures:
            _log(f"    {f['symbol']}: {f['error']}")
        return 1

    n_ok = sum(1 for r in report.values() if r["status"] == "OK")
    _log(
        f"\n[funding] ✅ 通过：归一 / 节奏识别（{len(by_interval)} 档）/ "
        f"区间内完整 {n_ok} 个标的，无内部缺口"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
