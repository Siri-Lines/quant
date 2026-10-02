"""Point-in-time（时点正确）横截面 universe 解析器（只读、确定性）。

背景 —— 为什么需要本脚本（UD-17 / LA-1）
----------------------------------------
`configs/universe.yaml` 由 `scripts/resolve_universe.py` 生成，它用**当前**的
``/fapi/v1/exchangeInfo``（``status=="TRADING"``）与 ``/fapi/v1/ticker/24hr``
（``quoteVolume24h``）构造 basket，其 ``snapshot_utc`` = **2026-09-25**，
**晚于整个评估窗口的终点 2026-09-01**。

⇒ 这等于「用评估终点之后才知道的信息去构造 2024 年初的篮子」，是标准的
look-ahead（P15 look-ahead 审计的 P0 结论：
``reports/phase2-p15-lookahead-audit.md``）。实测 40 个标的中 15 个（37.5%）
在窗口起点其实**不在** top-40，被漏掉的 15 个窗口内收益中位数 −85.8%。

本脚本做的是 **point-in-time（PIT）** 重建：
**只用「评估窗口起始时刻 T0 能获取到的信息」判定 TRADING 状态与 24h 成交额排名。**

方法（可复用 —— 这是本脚本存在的主要理由之一）
-----------------------------------------------
**不**使用 ``exchangeInfo``（它只给「现在的」合约列表与 onboarding 元数据），
**不**使用 ``/fapi/v1/ticker/24hr``（它只给「现在的」24h 成交额）。改用
**历史 K 线**（``/fapi/v1/klines``）作为唯一的历史时点数据源，理由：

1. **历史 K 线是带时点的事实**：每根 kline 有 ``openTime``。一个合约在 T0
   是否**可交易**，可用「它是否存在 ``openTime <= T0`` 的 kline」判定 ——
   这是「当时真实在交易」的直接证据，而不是「现在还在交易」的回溯推断。
2. **kline 自带 ``quoteVol``（k[7]）**：即该 bar 的**计价资产成交额**。
   在 ``[T0-24h, T0)`` 这 24 根 1h kline 上求和，即得「T0 时刻的 24h quoteVolume」
   —— 正是 ranking 规则要的量，且**不含任何 T0 之后的信息**。
3. **onboardDate 用首根 kline 的 openTime 近似**：合约标的等价于「其价格序列的起点」。
   要求 ``首根 kline openTime <= 2024-01-01`` ⇒ 该合约在窗口起点前已上线。
   （这是对 ``exchangeInfo.onboardDate`` 的时点安全替代；后者是当前快照的元数据。）

候选合约列表从哪来（关键工程问题）
----------------------------------
PIT 要求的候选集 = 「T0 时刻在交易的 USDT 永续合约」，而当前 ``exchangeInfo``
只给「现在在交易」的超集（含 T0 之后才上线的）。因此：
- 取当前 exchangeInfo 的 **PERPETUAL + USDT** 合约作为**超集**（SYMBOL 名字集合），
  这是「历史上曾上线过的候选池」的上界；
- 对每个候选拉 ``[T0-24h, T0)`` 的 1h kline：
  - **有 24 根完整 kline** ⇒ T0 时刻在交易（否则当时尚未上线/已下线）；
  - 用 k[7] 求和得 24h quoteVolume，降序取 top_n。
- **已知局限**：若某合约「在 T0 时在交易、但在 T0 之后被下架（delisted）」，
  它 vẫn 在 exchangeInfo 里则会被正确纳入；若已被 exchangeInfo 完全移除，
  则本脚本**看不到**它 —— 见 ``LIMITATIONS``。本样本实测 15 个被漏标的中
  0 个已 delist（全部仍 TRADING，见审计 §5.4），故未触发该局限。

输出
----
``configs/universe-pit.yaml``（**不覆盖** ``configs/universe.yaml``）——
原 P15 universe 作为「偏差存在」的历史证据必须保留。

用法::

    ./vbt/.venv/Scripts/python.exe scripts/resolve_universe_pit.py            # 只打印
    ./vbt/.venv/Scripts/python.exe scripts/resolve_universe_pit.py --write     # 落盘
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FAPI_BASE = "https://fapi.binance.com"

#: 评估窗口起点（IS_Train 起点）。PIT universe 以该时刻为「决策时点 T0」。
PIT_AS_OF_UTC = "2024-01-01T00:00:00Z"

#: 成交量回看窗口（天）。默认 **30 天**：
#:   - 严格 ≤ T0（零未来信息）；
#:   - 比单日 24h 稳健 —— 2024-01-01 是元旦，当日成交量被假期系统性压低
#:     （实测连 BTC 当日 quoteVolume 都只有次日 43%），单日窗口排名噪声大；
#:   - 与 P15 审计的「Jan-2024 月均」直觉一致，但**向前回看**而非**向后平均**，
#:     因此不含任何 T0 之后的观测（审计法含 1/2–1/31 共 30 天 T0 后数据）。
#: 用 ``--lookback-days`` 覆盖；``--lookback-days 1`` 即退化为严格 24h@T0。
DEFAULT_LOOKBACK_DAYS = 30

#: 1h kline 的 bar 数 = 回看天数 × 24。
TIMEFRAME = "1h"
_INTERVAL_MS = {"1h": 3_600_000}
_BARS_PER_DAY = 24

PROXY_VARS = (
    "http_proxy", "https_proxy", "all_proxy",
    "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY",
)

#: 本方法的**已知局限**（写进产物，供未来复用者判断适用性）。
LIMITATIONS = [
    "候选池上界来自『当前』exchangeInfo 的 PERPETUAL+USDT 合约；若某合约在 T0 时"
    "在交易、但在 T0 之后被交易所完全下架（从 exchangeInfo 移除），本脚本看不到它，"
    "会低估候选集（经典 delisting survivorship）。本样本 15 个被漏标的中 0 个已下架。",
    "onboardDate 用首根 kline openTime 近似；Binance 合约标的没有独立历史 onboard 端点。",
    "quoteVolume 用 k[7]（计价成交额）在 [T0-Nd, T0) 求和再折算日均；与 ticker/24hr 的"
    "滚动窗口口径在边界上可能有 ±几分钟差异（可忽略，不引入未来信息）。",
    "underlyingType==COIN 的过滤使用当前 exchangeInfo 元数据（该属性不随时点变化，"
    "TradFi 合约要么一直是 TradFi，要么不存在；不构成时点风险）。",
]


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
    return contract.get("quoteAsset") or contract.get("marginAsset") or ""


KLINE_LIMIT = 1500


class InvalidSymbolError(RuntimeError):
    """合约名本身不被 API 接受（HTTP 400 Invalid symbol / 非 ASCII 名）。

    这**不是**「当时不在交易」，而是「根本不是有效合约」—— 调用方应**跳过并记录**，
    而**不是** fail-closed 终止。当前 exchangeInfo 里存在若干这样的测试/垃圾 symbol
    （如 ``币安人生USDT`` / ``GAIBUSDT``），它们不可能是评估窗口内的真实 USDT 永续合约。
    """


def fetch_window_klines(symbol_api: str, start_ms: int, end_ms: int,
                        retries: int = 5) -> list[list]:
    """抓取 ``[start_ms, end_ms)`` 的 1h kline（单页足够：24 根 << limit 1500）。

    对 429/418（限流）做指数退避重试；重试耗尽仍失败则 **抛出**（调用方决定
    fail-closed 策略 —— 绝不把「取数失败」当成「当时不在交易」）。
    对 HTTP 400（无效 symbol）抛 :class:`InvalidSymbolError`（不重试）。
    """
    if not symbol_api.isascii():
        raise InvalidSymbolError(f"non-ascii symbol name: {symbol_api!r}")
    url = (
        f"{FAPI_BASE}/fapi/v1/klines?symbol={urllib.parse.quote(symbol_api, safe='')}"
        f"&interval={TIMEFRAME}&startTime={start_ms}&limit={KLINE_LIMIT}"
    )
    last = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(
                url, headers={"User-Agent": "quant-lab/1.0", "Accept": "application/json"}
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                batch = json.loads(resp.read())
            out = []
            for k in batch:
                t = int(k[0])
                if start_ms <= t < end_ms:
                    out.append(k)
            return out
        except urllib.error.HTTPError as exc:
            last = exc
            code = exc.code
            if code == 400:
                raise InvalidSymbolError(f"HTTP 400 for {symbol_api!r}") from exc
            if code in (418, 429):
                # 限流：退避（418 通常需要更长冷却）
                time.sleep(min(2.0 * attempt if code == 429 else 5.0 * attempt, 30.0))
            else:
                time.sleep(2.0 * attempt)
        except InvalidSymbolError:
            raise
        except Exception as exc:  # noqa: BLE001
            last = exc
            time.sleep(2.0 * attempt)
    raise RuntimeError(f"kline fetch exhausted retries for {symbol_api}: {last}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Point-in-time universe resolver (read-only)")
    ap.add_argument("--top", type=int, default=40)
    ap.add_argument("--as-of", default=PIT_AS_OF_UTC, help="决策时点 T0（ISO8601 UTC）")
    ap.add_argument("--lookback-days", type=int, default=DEFAULT_LOOKBACK_DAYS,
                    help=f"成交量回看天数（严格 ≤ T0）；默认 {DEFAULT_LOOKBACK_DAYS}，"
                         f"1 = 退化为严格 24h@T0")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--out", default=str(ROOT / "configs" / "universe-pit.yaml"))
    args = ap.parse_args(argv)

    strip_proxy_env()

    t0 = dt.datetime.fromisoformat(args.as_of.replace("Z", "+00:00"))
    t0_ms = int(t0.timestamp() * 1000)
    lookback_bars = args.lookback_days * _BARS_PER_DAY
    start_ms = t0_ms - lookback_bars * _INTERVAL_MS[TIMEFRAME]  # [T0-Nd, T0)
    win_start = dt.datetime.fromtimestamp(start_ms / 1000, dt.timezone.utc)

    print(f"PIT as-of T0 = {t0.isoformat()}")
    print(f"lookback     = {args.lookback_days} 天（{lookback_bars} 根 1h kline）"
          f" 窗口 = [{win_start.isoformat()}, {t0.isoformat()})")

    # ---- 候选池上界：当前 exchangeInfo 的 PERPETUAL + USDT（SYMBOL 名字集合） ----
    print("\nFetching exchangeInfo (candidate superset only) ...")
    info = get_json(f"{FAPI_BASE}/fapi/v1/exchangeInfo")
    candidates: list[dict] = []
    for c in info["symbols"]:
        if c.get("contractType") != "PERPETUAL":
            continue
        if quote_asset_of(c) != "USDT":
            continue
        if c.get("underlyingType") != "COIN":
            continue
        candidates.append(c)
    print(f"  perpetual/usdt/coin candidates (superset) = {len(candidates)}")

    # ---- 对每个候选，用 [T0-Nd, T0) 的 kline 判定「当时在交易」+ 日均 quoteVolume ----
    # 并发抓取（候选池 500+）但**保守并发 + 节流**以避开 Binance 限流（429/418）。
    # ⚠️ fail-closed：取数失败**绝不**当作「当时不在交易」—— 失败者进 failures 名单，
    #    若非空则终止（不产出可能缺标的的 universe）。
    MAX_WORKERS = 2
    THROTTLE_S = 0.6  # 每请求后的最小间隔（保守，避开 Binance 限流 429/418）
    print(f"\nFetching 1h klines [{lookback_bars} bars] for each candidate "
          f"(concurrency={MAX_WORKERS}) ...", flush=True)

    def _probe(c: dict) -> tuple[dict | None, str | None, str | None]:
        """返回 ``(row, transient_error, invalid_symbol)``。"""
        sym = c["symbol"]
        try:
            ks = fetch_window_klines(sym, start_ms, t0_ms)
        except InvalidSymbolError as exc:
            return None, None, f"{sym}: {exc}"
        except Exception as exc:  # noqa: BLE001
            return None, f"{sym}: {exc}", None
        finally:
            time.sleep(THROTTLE_S)
        # 「T0 时刻在交易」的判据：窗口内有足够 kline。
        # 对 30 天窗口，苛求全部 720 根不现实（早段可能缺），故判据 = 覆盖窗口起点附近
        # 至少 90% 的 bar。1 天窗口时等价于「24 根必须齐」。
        min_bars = int(lookback_bars * 0.9)
        if len(ks) < min_bars:
            return None, None, None  # 确定：T0 时刻尚未上线（窗口内 kline 严重不足）
        first_open = int(ks[0][0])
        qvol_sum = sum(float(k[7]) for k in ks)
        qvol_per24h = qvol_sum / len(ks) * _BARS_PER_DAY  # 折算 24h 日均
        return {
            "symbol": sym,
            "baseAsset": c.get("baseAsset"),
            "quantlab_symbol": f"{c.get('baseAsset')}/USDT:USDT",
            "first_kline_openTime": first_open,
            "n_bars_in_window": len(ks),
            "onboard_approx": dt.datetime.fromtimestamp(
                first_open / 1000, dt.timezone.utc
            ).strftime("%Y-%m-%d"),
            "quote_volume_24h_pit": qvol_per24h,
        }, None, None

    rows: list[dict] = []
    failures: list[str] = []
    invalid: list[str] = []
    done = 0
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futs = {pool.submit(_probe, c): c for c in candidates}
        for fut in as_completed(futs):
            done += 1
            r, err, bad = fut.result()
            if err is not None:
                failures.append(err)
            elif bad is not None:
                invalid.append(bad)
            elif r is not None:
                rows.append(r)
            if done % 50 == 0:
                print(f"    ...{done}/{len(candidates)}  (trading@T0 so far = {len(rows)}, "
                      f"transient_failures = {len(failures)}, invalid_symbols = {len(invalid)})",
                      flush=True)

    if invalid:
        print(f"\n[INFO] {len(invalid)} 个候选名本身无效（非 ASCII / HTTP 400），已跳过并记录：",
              flush=True)
        for f in invalid:
            print(f"    {f}", flush=True)

    if failures:
        print(f"\n[FATAL] {len(failures)} 个候选取数失败（fail-closed，拒绝产出可能缺标的的 "
              f"universe）：", file=sys.stderr, flush=True)
        for f in failures[:20]:
            print(f"    {f}", file=sys.stderr, flush=True)
        return 3

    n_trading_t0 = len(rows)

    # ---- 规则过滤：onboardDate <= 2024-01-01（用首根 kline openTime 近似） ----
    cutoff_ms = t0_ms  # T0 == 2024-01-01T00:00Z；要求首根 kline <= T0
    eligible = [r for r in rows if r["first_kline_openTime"] <= cutoff_ms]

    eligible.sort(key=lambda r: r["quote_volume_24h_pit"], reverse=True)
    top = eligible[: args.top]

    print("\n--- PIT 规则过滤统计 ---")
    print(f"  candidate_superset        : {len(candidates)}")
    print(f"  trading_at_T0             : {n_trading_t0}")
    print(f"  onboarded_before_cutoff   : {len(eligible)}")
    print(f"  selected_top              : {len(top)}")

    print(f"\n--- PIT universe top-{args.top}（按 {win_start.date()}–{t0.date()} 窗口日均折算 24h quoteVolume）---")
    for i, r in enumerate(top, 1):
        print(f"  {i:>2}. {r['quantlab_symbol']:<18s} onboard≈{r['onboard_approx']} "
              f"vol24h_avg={r['quote_volume_24h_pit']:>18,.0f}")

    if not args.write:
        print("\n(未写文件；加 --write 写入 configs/universe-pit.yaml)")
        return 0

    lines: list[str] = []
    lines.append("# ============================================================")
    lines.append("# Point-in-time（时点正确）横截面 universe 定义")
    lines.append("# ============================================================")
    lines.append("# 本文件由 scripts/resolve_universe_pit.py 生成。**不覆盖**原")
    lines.append("# configs/universe.yaml（后者作为 look-ahead 偏差的历史证据保留）。")
    lines.append("#")
    lines.append("# 与 configs/universe.yaml 的**唯一差别**：判定『TRADING 状态』与")
    lines.append("# 『成交额排名』只用 T0 = 评估窗口起点当时可获得的信息（历史 K 线），")
    lines.append("# 不使用任何晚于 T0 的数据。规则本身完全相同。")
    lines.append("#")
    lines.append("# 成交量窗口 = 向前回看 N 天（严格 <= T0），再折算为 24h 日均。")
    lines.append("# 选 N=30 而非单日 24h：2024-01-01 是元旦，当日成交量被假期系统性压低")
    lines.append("# （连 BTC 当日都只有次日 43%），单日窗口排名噪声大；向前回看既零未来信息")
    lines.append("# 又更稳健。与 P15 审计的『Jan-2024 月均』直觉一致，但审计法用的是 1/2–1/31")
    lines.append("# 的**向后**平均（含 30 天 T0 后数据），本脚本是**向前**回看（不含）。")
    lines.append("#")
    lines.append(f"# 复现：python scripts/resolve_universe_pit.py --write --lookback-days {args.lookback_days}")
    lines.append("")
    lines.append('universe_id: "universe-top40-quotevol-coins-perp-pit"')
    lines.append('universe_version: "UV-1.0.0-pit"')
    lines.append("")
    lines.append("source:")
    lines.append('  exchange: "binance"')
    lines.append('  market_type: "futures"')
    lines.append('  api_base: "https://fapi.binance.com"')
    lines.append('  endpoints:')
    lines.append('    - "/fapi/v1/exchangeInfo"        # 仅用于候选池上界（SYMBOL 集合）')
    lines.append('    - "/fapi/v1/klines"              # 时点事实来源（openTime + quoteVol）')
    lines.append(f'pit_as_of_utc: "{t0.strftime("%Y-%m-%dT%H:%M:%SZ")}"')
    lines.append(f"pit_as_of_ms: {t0_ms}")
    lines.append(f"quote_volume_lookback_days: {args.lookback_days}")
    lines.append(f'quote_volume_window_utc: "[{win_start.strftime("%Y-%m-%dT%H:%M:%SZ")}, '
                 f'{t0.strftime("%Y-%m-%dT%H:%M:%SZ")})"')
    lines.append("")
    lines.append("rule:")
    lines.append('  quoteAsset: "USDT"')
    lines.append('  contractType: "PERPETUAL"')
    lines.append('  status: "TRADING"            # PIT：以 T0 时刻窗口内有 kline 判定，非当前快照')
    lines.append('  underlyingType: "COIN"')
    lines.append('  onboardDate_max: "2024-01-01"   # <= 该日（含），用首根 kline openTime 近似')
    lines.append('  ranking_metric: "quoteVolume24h"  # PIT：窗口内 k[7] 求和折算 24h 日均')
    lines.append('  ranking_order: "desc"')
    lines.append(f"  top_n: {args.top}")
    lines.append("")
    lines.append("data:")
    lines.append('  timeframe: "1h"')
    lines.append('  download_start: "2024-01-01"')
    lines.append('  download_end: null')
    lines.append("")
    lines.append("resolution_stats:")
    lines.append(f"  candidate_superset_at_now: {len(candidates)}")
    lines.append(f"  invalid_symbol_names_skipped: {len(invalid)}")
    lines.append(f"  trading_at_pit_as_of: {n_trading_t0}")
    lines.append(f"  onboarded_before_cutoff: {len(eligible)}")
    lines.append(f"  selected: {len(top)}")
    lines.append("")
    lines.append("method_notes:")
    lines.append(f'  - "TRADING 在 T0：该合约在 [T0-{args.lookback_days}d, T0) 有 >= 90% 的 1h kline。"')
    lines.append(f'  - "quoteVolume：该窗口内 k[7]（计价成交额）求和 / bar 数 * 24（折算 24h 日均）。"')
    lines.append('  - "onboardDate：该合约首根已知 kline 的 openTime（近似）。"')
    lines.append('  - "不含任何 T0 之后的交易所状态或成交额（向前回看，非向后平均）。"')
    lines.append("")
    lines.append("limitations:")
    for lim in LIMITATIONS:
        lines.append(f'  - "{lim}"')
    lines.append("")
    lines.append("symbols:")
    for i, r in enumerate(top, 1):
        lines.append(f"  - rank: {i}")
        lines.append(f'    quantlab_symbol: "{r["quantlab_symbol"]}"')
        lines.append(f'    api_symbol: "{r["symbol"]}"')
        lines.append(f'    base_asset: "{r["baseAsset"]}"')
        lines.append(f'    quote_asset: "USDT"')
        lines.append(f'    onboard_date_approx: "{r["onboard_approx"]}"')
        lines.append(f'    quote_volume_24h_pit: {r["quote_volume_24h_pit"]:.2f}')
    lines.append("")

    out = Path(args.out)
    from quantlab import frozen_preflight as _fp

    # 写盘**经由已接线原语** ``guarded_write_text``（内部先过 frozen-path 门）。
    # P18 接线：此前是 ``assert_writable`` + 裸 ``write_text`` —— 门虽过，但
    # 裸写盘点不被「写盘脚本覆盖」AST 检查识别为「经已接线原语写盘」。
    _fp.guarded_write_text(out, "\n".join(lines), intent="MUST_BE_FROZEN")
    print(f"\n[OK] 写入 {out} ({len(top)} symbols)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
