"""从 Binance USDT-M 永续 public API 解析横截面 universe（只读、确定性）。

输出 `configs/universe.yaml`（可复现配置），规则来自用户授权的横截面基础设施任务：
  quoteAsset=="USDT" AND contractType=="PERPETUAL" AND status=="TRADING"
  AND underlyingType=="COIN" AND onboardDate<=2024-01-01
  AND 按 24h quoteVolume 降序取前 40

本脚本是**规则解析器**，不硬编码标的列表；规则本身写在 configs/universe.yaml 中。

用法：
  python scripts/resolve_universe.py [--top 40] [--write]
  python scripts/resolve_universe.py            # 只打印，不写文件
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FAPI_BASE = "https://fapi.binance.com"

PROXY_VARS = (
    "http_proxy", "https_proxy", "all_proxy",
    "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY",
)


def strip_proxy_env() -> None:
    for key in PROXY_VARS:
        os.environ.pop(key, None)


def get_json(url: str, retries: int = 3, timeout: int = 30):
    last = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(
                url, headers={"User-Agent": "quant-lab/1.0", "Accept": "application/json"}
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read())
        except Exception as exc:  # noqa: BLE001
            last = exc
            if attempt < retries:
                time.sleep(2.0 * attempt)
    raise RuntimeError(f"GET failed {url}: {last}")


def quote_asset_of(contract: dict) -> str:
    """从 symbol 后缀推断计价资产（合约无 quoteAsset 字段时的回退）。"""
    return contract.get("quoteAsset") or contract.get("marginAsset") or ""


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Resolve cross-sectional universe (read-only)")
    ap.add_argument("--top", type=int, default=40)
    ap.add_argument("--write", action="store_true", help="写入 configs/universe.yaml")
    ap.add_argument("--out", default=str(ROOT / "configs" / "universe.yaml"))
    args = ap.parse_args(argv)

    strip_proxy_env()

    print("Fetching exchangeInfo ...")
    info = get_json(f"{FAPI_BASE}/fapi/v1/exchangeInfo")
    print(f"  serverTime={info.get('serverTime')}  symbols={len(info.get('symbols', []))}")

    print("Fetching 24hr ticker (quoteVolume) ...")
    tickers = get_json(f"{FAPI_BASE}/fapi/v1/ticker/24hr")
    qvol = {t["symbol"]: float(t.get("quoteVolume", 0.0)) for t in tickers}
    print(f"  tickers={len(qvol)}")

    cutoff_ms = int(dt.datetime(2024, 1, 1, tzinfo=dt.timezone.utc).timestamp() * 1000)

    # ---- 规则过滤（逐条统计，便于审计） ----
    stats = {
        "total_contracts": len(info["symbols"]),
        "perpetual_usdt_trading": 0,
        "underlying_coin": 0,
        "onboarded_before_cutoff": 0,
        "with_quote_volume": 0,
    }
    perp: list[dict] = []
    for c in info["symbols"]:
        if c.get("contractType") != "PERPETUAL":
            continue
        if c.get("status") != "TRADING":
            continue
        if quote_asset_of(c) != "USDT":
            continue
        stats["perpetual_usdt_trading"] += 1
        if c.get("underlyingType") != "COIN":
            continue
        stats["underlying_coin"] += 1
        onboard = c.get("onboardDate")
        if onboard is None or int(onboard) > cutoff_ms:
            continue
        stats["onboarded_before_cutoff"] += 1
        if qvol.get(c["symbol"], 0.0) <= 0:
            continue
        stats["with_quote_volume"] += 1
        perp.append(
            {
                "symbol": c["symbol"],           # e.g. BTCUSDT
                "pair": c.get("pair"),           # e.g. BTCUSDT
                "baseAsset": c.get("baseAsset"),
                "quoteAsset": quote_asset_of(c),
                "contractType": c["contractType"],
                "underlyingType": c.get("underlyingType"),
                "onboardDate": dt.datetime.fromtimestamp(
                    int(onboard) / 1000, dt.timezone.utc
                ).strftime("%Y-%m-%d"),
                "onboardDate_ms": int(onboard),
                "quoteVolume24h": qvol[c["symbol"]],
            }
        )

    perp.sort(key=lambda r: r["quoteVolume24h"], reverse=True)
    top = perp[: args.top]

    # quantlab 内部标的表示法：BTCUSDT -> BTC/USDT:USDT
    for r in top:
        r["quantlab_symbol"] = f"{r['baseAsset']}/USDT:USDT"

    snapshot_ms = info.get("serverTime") or int(time.time() * 1000)
    snapshot_iso = dt.datetime.fromtimestamp(
        snapshot_ms / 1000, dt.timezone.utc
    ).strftime("%Y-%m-%dT%H:%M:%SZ")

    print("\n--- 规则过滤统计 ---")
    for k, v in stats.items():
        print(f"  {k:26s}: {v}")
    print(f"  eligible_after_filter    : {len(perp)}")
    print(f"  selected_top             : {len(top)}")

    print("\n--- 选定 universe（按 24h quoteVolume 降序）---")
    for i, r in enumerate(top, 1):
        print(
            f"  {i:>2}. {r['quantlab_symbol']:<18s} onboard={r['onboardDate']} "
            f"vol24h={r['quoteVolume24h']:>16,.0f}"
        )

    if not args.write:
        print("\n(未写文件；加 --write 写入 configs/universe.yaml)")
        return 0

    lines = []
    lines.append("# ============================================================")
    lines.append("# 横截面 universe 定义（可复现配置，非脚本硬编码）")
    lines.append("# ============================================================")
    lines.append("# 本文件由 scripts/resolve_universe.py 依据下方 rule 从 Binance")
    lines.append("# USDT-M 永续 public API 解析生成。规则本身即权威；symbols 是")
    lines.append("# 在 snapshot_utc 时点按规则的**确定性产物**。")
    lines.append("#")
    lines.append("# 复现：python scripts/resolve_universe.py --write")
    lines.append("")
    lines.append('universe_id: "universe-top40-quotevol-coins-perp"')
    lines.append('universe_version: "UV-1.0.0"')
    lines.append("")
    lines.append("source:")
    lines.append('  exchange: "binance"')
    lines.append('  market_type: "futures"')
    lines.append('  api_base: "https://fapi.binance.com"')
    lines.append('  endpoints:')
    lines.append('    - "/fapi/v1/exchangeInfo"')
    lines.append('    - "/fapi/v1/ticker/24hr"')
    lines.append(f'snapshot_utc: "{snapshot_iso}"')
    lines.append(f"snapshot_server_time_ms: {snapshot_ms}")
    lines.append("")
    lines.append("rule:")
    lines.append('  quoteAsset: "USDT"')
    lines.append('  contractType: "PERPETUAL"')
    lines.append('  status: "TRADING"')
    lines.append('  underlyingType: "COIN"   # 排除黄金/原油/股票 ETF 等 TradFi 合约')
    lines.append('  onboardDate_max: "2024-01-01"   # <= 该日（含）')
    lines.append('  ranking_metric: "quoteVolume24h"')
    lines.append('  ranking_order: "desc"')
    lines.append(f"  top_n: {args.top}")
    lines.append("")
    lines.append("data:")
    lines.append('  timeframe: "1h"')
    lines.append('  download_start: "2024-01-01"')
    lines.append('  download_end: null   # null = 至最新')
    lines.append("")
    lines.append("resolution_stats:")
    for k, v in stats.items():
        lines.append(f"  {k}: {v}")
    lines.append(f"  eligible_after_filter: {len(perp)}")
    lines.append(f"  selected: {len(top)}")
    lines.append("")
    lines.append("symbols:")
    for i, r in enumerate(top, 1):
        lines.append(f'  - rank: {i}')
        lines.append(f'    quantlab_symbol: "{r["quantlab_symbol"]}"')
        lines.append(f'    api_symbol: "{r["symbol"]}"')
        lines.append(f'    base_asset: "{r["baseAsset"]}"')
        lines.append(f'    quote_asset: "{r["quoteAsset"]}"')
        lines.append(f'    onboard_date: "{r["onboardDate"]}"')
        lines.append(f'    quote_volume_24h: {r["quoteVolume24h"]:.2f}')
    lines.append("")

    out = Path(args.out)
    # 协议 §21ter：写盘之前先过 frozen-path 门。universe 配置是「可复现产物」，
    # 若其路径已被登记冻结（例如某人把它写进了 phase 清单），则拒绝覆盖。
    from quantlab import frozen_preflight as _fp

    _fp.assert_writable(out, intent="MUST_BE_FROZEN")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines), encoding="utf-8")
    print(f"\n[OK] 写入 {out} ({len(top)} symbols)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
