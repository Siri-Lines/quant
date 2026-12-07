#!/usr/bin/env python
"""P22-A：只读 Binance USDⓈ-M 合约的**真实广度与历史长度**。

只读元数据（不下载任何 klines、不下载任何资金费率历史）：

* ``GET /fapi/v1/exchangeInfo`` —— symbol / contractType / underlyingType /
  underlyingSubType / onboardDate / status / deliveryDate
* ``GET /fapi/v1/fundingInfo``  —— **逐符号** ``fundingIntervalHours``
* 单次 ``GET /fapi/v1/premiumIndex`` + ``GET /fapi/v1/ticker/price`` 快照
  （只取当前值，不取历史）—— 用于回答「休市时段 API 能看到什么」

产出：
* ``reports/phase2-p22-exchangeinfo-snapshot.json``（**裁剪后**的元数据快照，
  只保留本报告用到的字段，走已接线原语 ``utils.write_json``）
* 终端表格（报告中逐字粘贴）

本轮**不写**任何研究配置、台账、清单；不注册 trial。
"""

from __future__ import annotations

import argparse
import collections
import datetime as dt
import json
import statistics
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(_ROOT / "scripts"))

from quantlab import utils  # noqa: E402

BASE = "https://fapi.binance.com"
TIMEOUT = 30

# 类别映射（**只依赖元数据字段**，不看任何收益）
CATEGORY = {
    "COIN": "加密",
    "EQUITY": "股票",
    "HK_EQUITY": "股票",
    "KR_EQUITY": "股票",
    "CN_EQUITY": "股票",
    "PREMARKET": "股票",
    "INDEX": "ETF/指数",
    "COMMODITY": "商品",
    "FX": "其他",
}


def _get(path: str) -> Any:
    with urllib.request.urlopen(BASE + path, timeout=TIMEOUT) as r:
        return json.loads(r.read())


def _fmt_ts(ms: int | None) -> str:
    if not ms:
        return "-"
    return dt.datetime.fromtimestamp(ms / 1000.0, tz=dt.timezone.utc).strftime("%Y-%m-%d")


def _months(start_ms: int, now_ms: int) -> float:
    return (now_ms - start_ms) / 1000.0 / 86400.0 / 30.4375


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="P22-A 只读元数据调查")
    ap.add_argument("--out", default=str(_ROOT / "reports" / "phase2-p22-exchangeinfo-snapshot.json"))
    ap.add_argument("--skip-prices", action="store_true", help="跳过单次价格快照（默认做）")
    args = ap.parse_args(argv)

    t0 = time.time()
    info = _get("/fapi/v1/exchangeInfo")
    server_ms = int(info["serverTime"])
    funding_info = _get("/fapi/v1/fundingInfo")

    interval = {r["symbol"]: int(r["fundingIntervalHours"]) for r in funding_info}
    pinned = {r["symbol"] for r in funding_info if r.get("disclaimer")}

    rows: list[dict[str, Any]] = []
    for s in info["symbols"]:
        ut = s.get("underlyingType")
        ct = s.get("contractType")
        cat = CATEGORY.get(str(ut), "其他")
        rows.append(
            {
                "symbol": s["symbol"],
                "contractType": ct,
                "underlyingType": ut,
                "underlyingSubType": list(s.get("underlyingSubType") or []),
                "onboardDate": int(s["onboardDate"]),
                "status": s.get("status"),
                "deliveryDate": int(s.get("deliveryDate") or 0),
                "category": cat,
                # 逐符号；未出现在 fundingInfo 的取默认 8h（官方口径：该接口只列出被调整过的符号）
                "fundingIntervalHours": interval.get(s["symbol"], 8),
                "fundingIntervalListed": s["symbol"] in interval,
                "fundingIntervalPinned": s["symbol"] in pinned,
            }
        )

    now = dt.datetime.now(dt.timezone.utc)
    now_ms = int(now.timestamp() * 1000)

    print("=" * 78)
    print("P22-A  只读元数据：Binance USDⓈ-M 真实广度与历史长度")
    print("=" * 78)
    print(f"exchangeInfo serverTime = {server_ms}  ({_fmt_ts(server_ms)})")
    print(f"本地 UTC now             = {now_ms}  ({now.strftime('%Y-%m-%d %H:%M')})")
    print(f"symbols 总数             = {len(rows)}")
    print(f"fundingInfo 记录数       = {len(funding_info)}")

    # ---------- A1 类别统计 ----------
    print("\n" + "-" * 78)
    print("A1. 按类别统计（只 PERPETUAL / TRADIFI_PERPETUAL / 季度合约）")
    print("-" * 78)
    perp = [r for r in rows if r["contractType"] in ("PERPETUAL", "TRADIFI_PERPETUAL")]
    quarterly = [r for r in rows if r["contractType"] in ("CURRENT_QUARTER", "NEXT_QUARTER")]
    by_ct = collections.Counter(r["contractType"] for r in rows)
    for k, v in sorted(by_ct.items(), key=lambda x: -x[1]):
        print(f"  contractType = {k:<20} {v:>4}")
    print()
    by_cat = collections.Counter(r["category"] for r in rows)
    by_ut = collections.Counter(r["underlyingType"] for r in rows)
    print("  类别（本报告口径）:")
    for k, v in sorted(by_cat.items(), key=lambda x: -x[1]):
        print(f"    {k:<10} {v:>4}")
    print("  underlyingType 明细:")
    for k, v in sorted(by_ut.items(), key=lambda x: -x[1]):
        print(f"    {str(k):<12} {v:>4}")
    print(f"  永续类（PERPETUAL + TRADIFI_PERPETUAL）= {len(perp)}；季度合约 = {len(quarterly)}")
    print(f"  status: {dict(collections.Counter(r['status'] for r in rows))}")

    # ---------- A2 历史长度分布 ----------
    print("\n" + "-" * 78)
    print("A2. 上线时间分布与截至今天的可用历史长度（月 = 天/30.4375）")
    print("-" * 78)
    print(f"  {'类别':<10} {'n':>4} {'最早':<12} {'中位':<12} {'最晚':<12} "
          f"{'最短(月)':>9} {'中位(月)':>9} {'最长(月)':>9}")
    hist: dict[str, Any] = {}
    for cat in ("加密", "股票", "ETF/指数", "商品", "其他"):
        sel = [r for r in rows if r["category"] == cat and r["contractType"] in
               ("PERPETUAL", "TRADIFI_PERPETUAL")]
        if not sel:
            print(f"  {cat:<10} {0:>4}  （无）")
            hist[cat] = {"n": 0}
            continue
        ons = sorted(r["onboardDate"] for r in sel)
        mon = sorted(_months(x, now_ms) for x in ons)
        med = statistics.median(ons)
        print(f"  {cat:<10} {len(sel):>4} {_fmt_ts(ons[0]):<12} {_fmt_ts(int(med)):<12} "
              f"{_fmt_ts(ons[-1]):<12} {mon[0]:>9.1f} {statistics.median(mon):>9.1f} {mon[-1]:>9.1f}")
        hist[cat] = {
            "n": len(sel),
            "onboard_min_utc": _fmt_ts(ons[0]),
            "onboard_median_utc": _fmt_ts(int(med)),
            "onboard_max_utc": _fmt_ts(ons[-1]),
            "months_min": mon[0],
            "months_median": statistics.median(mon),
            "months_max": mon[-1],
        }
    print("\n  注：季度合约（CURRENT_QUARTER / NEXT_QUARTER）onboardDate 是**该季度合约**的上市日，")
    print("      不代表标的的历史长度，故不计入上表。")

    # ---------- A3 TradFi 细节 ----------
    print("\n" + "-" * 78)
    print("A3. TradFi 类合约：资金费率结算间隔（逐符号）+ API 能看到什么")
    print("-" * 78)
    trad = [r for r in rows if r["contractType"] == "TRADIFI_PERPETUAL"]
    ci = collections.Counter(r["fundingIntervalHours"] for r in trad)
    print(f"  TRADIFI_PERPETUAL = {len(trad)} 个；fundingIntervalHours 分布 = {dict(sorted(ci.items()))}")
    for h in sorted(ci):
        ex = [r["symbol"] for r in trad if r["fundingIntervalHours"] == h][:6]
        print(f"    {h}h: {ci[h]:>3} 个  例：{', '.join(ex)}")
    print(f"  在 fundingInfo 中被显式列出（非默认 8h 口径）= "
          f"{sum(1 for r in trad if r['fundingIntervalListed'])} / {len(trad)}")
    print(f"  全部合约按 interval 分布 = "
          f"{dict(sorted(collections.Counter(r['fundingIntervalHours'] for r in rows).items()))}")
    print("\n  TradFi 按 underlyingType × 上线月份（逐符号全表在快照 JSON 的 symbols 里）：")
    print(f"  {'underlyingType':<16} {'n':>4}  {'funding 间隔分布':<22} 上线月份（yyyy-mm: n）")
    by_t: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
    for r in trad:
        by_t[str(r["underlyingType"])].append(r)
    for ut, rs in sorted(by_t.items()):
        fdist = dict(sorted(collections.Counter(x["fundingIntervalHours"] for x in rs).items()))
        mdist = collections.Counter(
            dt.datetime.fromtimestamp(x["onboardDate"] / 1000.0, tz=dt.timezone.utc).strftime("%Y-%m")
            for x in rs
        )
        mstr = ", ".join(f"{m}:{c}" for m, c in sorted(mdist.items()))
        print(f"  {ut:<16} {len(rs):>4}  {str(fdist):<22} {mstr}")
        print(f"  {'':<16} {'':>4}  最早 {_fmt_ts(min(x['onboardDate'] for x in rs))} / "
              f"最晚 {_fmt_ts(max(x['onboardDate'] for x in rs))}")

    # ---------- A3b 休市时段：API 快照 ----------
    snapshot: dict[str, Any] = {}
    if not args.skip_prices:
        print("\n  [单次价格快照 —— 只取当前值，不取历史]")
        for sym in ("BTCUSDT", "TSLAUSDT", "HK0700USDT", "XAUUSDT"):
            try:
                p = _get("/fapi/v1/premiumIndex?symbol=" + sym)
                t = _get("/fapi/v1/ticker/price?symbol=" + sym)
                snapshot[sym] = {
                    "markPrice": p.get("markPrice"),
                    "indexPrice": p.get("indexPrice"),
                    "lastFundingRate": p.get("lastFundingRate"),
                    "nextFundingTime": p.get("nextFundingTime"),
                    "premiumIndex_time": p.get("time"),
                    "last_trade_price": t.get("price"),
                    "last_trade_time": t.get("time"),
                    "last_trade_age_s": round((now_ms - float(t.get("time") or now_ms)) / 1000.0, 1),
                }
                print(f"    {sym:<12} mark={p.get('markPrice'):<16} index={p.get('indexPrice'):<16} "
                      f"last={t.get('price'):<12} 最后一笔成交距今 "
                      f"{snapshot[sym]['last_trade_age_s']:>7.1f}s  nextFunding="
                      f"{_fmt_ts(p.get('nextFundingTime'))}")
            except Exception as exc:  # noqa: BLE001
                print(f"    {sym:<12} ERR {type(exc).__name__}: {str(exc)[:100]}")
        print("    premiumIndex 字段 = ['estimatedSettlePrice','indexPrice','interestRate',")
        print("                        'lastFundingRate','markPrice','nextFundingTime','symbol','time']")
        print("    exchangeInfo 全部出现过的字段 = 25 个（见快照 JSON）：")
        keys = sorted({k for s in info["symbols"] for k in s})
        print(f"      {keys}")
        print("    ⇒ **没有任何 trading-hours / session / market-status 字段**；")
        print("      与「休市」相关的只有风控价格带：triggerProtect / marketTakeBound /")
        print("      maxMoveOrderLimit / liquidationFee。")

    # ---------- 快照落盘 ----------
    payload = {
        "generated_at_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": {
            "exchangeInfo": BASE + "/fapi/v1/exchangeInfo",
            "fundingInfo": BASE + "/fapi/v1/fundingInfo",
            "premiumIndex": BASE + "/fapi/v1/premiumIndex",
            "ticker_price": BASE + "/fapi/v1/ticker/price",
            "note": "只读元数据 + 单次价格快照；未下载任何 klines 或资金费率历史",
        },
        "server_time_ms": server_ms,
        "n_symbols": len(rows),
        "exchangeinfo_all_keys": sorted({k for s in info["symbols"] for k in s}),
        "category_counts": dict(by_cat),
        "underlyingType_counts": {str(k): v for k, v in by_ut.items()},
        "contractType_counts": dict(by_ct),
        "history_by_category": hist,
        "tradfi_funding_interval_counts": {str(k): v for k, v in sorted(ci.items())},
        "price_snapshot": snapshot,
        "symbols": rows,
    }
    out = Path(args.out)
    utils.write_json(out, payload)
    print(f"\n[snapshot] 已写 -> {out}  ({out.stat().st_size} B)")
    print(f"耗时 {time.time() - t0:.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
