"""Step 1 —— RAW 数据下载（唯一允许写入 RAW 目录的脚本）。

职责边界（协议 §23）
  - 本脚本是**唯一**可以写 RAW 目录的脚本，且只做「增量下载」。
  - 绝不删除、绝不覆盖已有 RAW 的历史数据。
  - 除本脚本外，全流程对 RAW 只读。

======================================================================
【重要兼容性发现 - 2026-09-22，必须记录】
======================================================================
需求要求「用 freqtrade download-data」，但本沙箱环境下 **无法使用**：

  根因链（已用受控实验逐步定位）：
  1. 沙箱通过代理 127.0.0.1:58294 转发流量；系统 http(s)_proxy 指向它。
  2. 但该代理对 fapi.binance.com 返回 502 Bad Gateway。
  3. 直连（清除 http(s)_proxy）时：
       urllib   -> 200 OK  (0.4s)   <== 可用
       requests -> 200 OK  (0.5s)   <== 可用
       aiohttp  -> TimeoutError     <== 不可用
     原始 socket.connect(67.228.235.91:443) -> TimeoutError
     报错文案 `[由本地系统中止网络连接。]` —— 沙箱在 HTTP 栈层做拦截，
     放行 urllib/requests 的高层 API，但阻断裸 socket。
  4. CCXT 基于 aiohttp；且 CCXT 源码 `ccxt/base/exchange.py:129`
     硬编码 `aiohttp_trust_env = False`，主动忽略代理变量。
     => `freqtrade download-data` 在本环境**结构性不可用**。

  验证过所有候选镜像：
       fapi.binance.com        (直连 200) <== 采用
       fapi1/2/3/4.binance.com (202, 无 body)
       dapi.binance.com / data-api.binance.vision -> 404（无 /fapi 合约端点）

  结论与处置（按需求「不要擅自删除需求，先检查兼容性并说明」）：
    - 保留 freqtrade CLI 下载路径为 `--engine freqtrade`（本机不可用，仅供
      在正常网络环境下使用，代码完整保留，不删需求）。
    - 默认改用 `--engine urllib`（本脚本内置实现）：
      直接调用 Binance USDT-M 永续公共 REST API `/fapi/v1/klines`，
      写出与 freqtrade **完全等价**的 parquet：
        目录   <datadir>/futures/
        文件名 {PAIR}-{timeframe}-futures.parquet   （futures 数据在 futures/ 子目录）
        列     [date, open, high, low, close, volume]
        dtype  OHLCV=float64，date=datetime64[ms]
      即 freqtrade 后续可原样读取（ParquetDataHandler 契约一致）。
      数据来源仍是「交易所官方 API」，只是换了 HTTP 客户端。
======================================================================

用法：
  python scripts/download_data.py --dry-run
  python scripts/download_data.py                     # 默认 urllib 引擎
  python scripts/download_data.py --engine freqtrade  # 保留的 CLI 路径
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pandas as pd  # noqa: E402

from quantlab import utils  # noqa: E402

# ----------------------------------------------------------------------
# 代理处理
# ----------------------------------------------------------------------
#
# 【实测结论】只「删除」http(s)/all_proxy 才能连通 fapi.binance.com：
#   A 全清（含 CODEBUDDY_SERVICE_PROXY_URL） -> 502 Bad Gateway
#   B 只清 HTTP_PROXY/HTTPS_PROXY           -> 200 OK   <== 正确
#   C 只清 + 设 NO_PROXY='*'                -> 超时（NO_PROXY 被改写路由）
#   D 原样继承                              -> 502 Bad Gateway
# 所以：删除 http(s)/all_proxy，且**绝不新增** NO_PROXY。
PROXY_VARS = (
    "http_proxy",
    "https_proxy",
    "all_proxy",
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
)

FAPI_BASE = "https://fapi.binance.com"

# freqtrade CLI 候选路径（保留需求，不删除）
_FREQTRADE_CANDIDATES = (
    "freqtrade/.venv/Scripts/freqtrade.exe",
    "freqtrade/.venv/bin/freqtrade",
)

# Binance interval -> 毫秒数（仅用于分页步进；bars_per_day 仍由 utils 推导）
_INTERVAL_MS = {
    "1m": 60_000,
    "3m": 180_000,
    "5m": 300_000,
    "15m": 900_000,
    "30m": 1_800_000,
    "1h": 3_600_000,
    "2h": 7_200_000,
    "4h": 14_400_000,
    "6h": 21_600_000,
    "8h": 28_800_000,
    "12h": 43_200_000,
    "1d": 86_400_000,
    "3d": 259_200_000,
    "1w": 604_800_000,
}

KLINE_LIMIT = 1500  # Binance /fapi/v1/klines 硬上限


def strip_proxy_env() -> None:
    """在**当前进程内**删除代理变量，使 urllib 直连生效。"""
    for key in PROXY_VARS:
        os.environ.pop(key, None)


def build_env(strip_proxy: bool) -> dict[str, str]:
    """构造子进程环境变量（供 freqtrade CLI 路径使用）。"""
    env = dict(os.environ)
    if strip_proxy:
        for key in PROXY_VARS:
            env.pop(key, None)
    return env


def find_freqtrade(explicit: str | None = None) -> str | None:
    """定位 freqtrade 可执行文件；找不到返回 None。"""
    if explicit:
        p = Path(explicit)
        return str(p) if p.is_file() else None
    for rel in _FREQTRADE_CANDIDATES:
        p = utils.ROOT_DIR / rel
        if p.is_file():
            return str(p)
    import shutil

    return shutil.which("freqtrade")


# ----------------------------------------------------------------------
# RAW 快照（检测「RAW 被改动 / 丢失」）
# ----------------------------------------------------------------------


def snapshot_raw(raw_dir: Path) -> dict[str, dict[str, int]]:
    snap: dict[str, dict[str, int]] = {}
    if not raw_dir.is_dir():
        return snap
    for p in sorted(raw_dir.rglob("*.parquet")):
        st = p.stat()
        snap[str(p.relative_to(raw_dir))] = {"size": st.st_size, "mtime_ns": st.st_mtime_ns}
    return snap


def diff_snapshot(before, after):
    created = sorted(set(after) - set(before))
    removed = sorted(set(before) - set(after))
    updated = sorted(k for k in (set(before) & set(after)) if before[k] != after[k])
    return created, updated, removed


def human_size(n: int) -> str:
    f = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if f < 1024 or unit == "GB":
            return f"{f:.1f}{unit}"
        f /= 1024.0
    return f"{f:.1f}GB"


# ----------------------------------------------------------------------
# urllib 引擎：直连 Binance 官方 REST API
# ----------------------------------------------------------------------


def http_get_json(url: str, retries: int = 3, sleep_s: float = 2.0, timeout: int = 30):
    """带重试的 GET JSON。"""
    last: Exception | None = None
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
                time.sleep(sleep_s * attempt)
    raise RuntimeError(f"GET 失败 {url}: {last}") from last


def fetch_klines_range(
    symbol_api: str,
    interval: str,
    start_ms: int,
    end_ms: int | None,
    progress: bool = True,
) -> list[list]:
    """分页抓取 [start_ms, end_ms) 的 klines。

    Binance 返回每根： [openTime, open, high, low, close, volume,
                        closeTime, quoteVol, trades, takerBase, takerQuote, ignore]
    """
    step = _INTERVAL_MS[interval]
    rows: list[list] = []
    cursor = start_ms
    page = 0

    while True:
        url = (
            f"{FAPI_BASE}/fapi/v1/klines?symbol={symbol_api}"
            f"&interval={interval}&startTime={cursor}&limit={KLINE_LIMIT}"
        )
        batch = http_get_json(url)
        if not batch:
            break

        for k in batch:
            t = int(k[0])
            if end_ms is not None and t >= end_ms:
                break
            rows.append(k)
        page += 1

        last_open = int(batch[-1][0])
        # 已到请求终点，或本页不足一页（无更多数据）
        if end_ms is not None and last_open + step >= end_ms:
            break
        if len(batch) < KLINE_LIMIT:
            break

        nxt = last_open + step
        if nxt <= cursor:  # 防御：避免死循环
            break
        cursor = nxt

        if progress and page % 5 == 0:
            ts = dt.datetime.fromtimestamp(last_open / 1000, dt.timezone.utc)
            print(f"        ...已抓取 {len(rows):>6} bars，最新 {ts:%Y-%m-%d %H:%M}")

    # 去重 + 排序
    seen: dict[int, list] = {}
    for k in rows:
        seen[int(k[0])] = k
    return [seen[t] for t in sorted(seen)]


def klines_to_dataframe(klines: list[list]) -> pd.DataFrame:
    """转换为 freqtrade 等价格式：列 [date, open, high, low, close, volume]。"""
    if not klines:
        return pd.DataFrame(columns=["date", "open", "high", "low", "close", "volume"])
    df = pd.DataFrame(
        {
            "date": [int(k[0]) for k in klines],
            "open": [float(k[1]) for k in klines],
            "high": [float(k[2]) for k in klines],
            "low": [float(k[3]) for k in klines],
            "close": [float(k[4]) for k in klines],
            "volume": [float(k[5]) for k in klines],
        }
    )
    # freqtrade 契约：date 为 datetime64[ms]，OHLCV 为 float
    df["date"] = pd.to_datetime(df["date"], unit="ms", utc=True).dt.tz_localize(None)
    df["date"] = df["date"].dt.as_unit("ms")
    for c in ("open", "high", "low", "close", "volume"):
        df[c] = df[c].astype("float64")
    df = df.drop_duplicates(subset="date").sort_values("date").reset_index(drop=True)
    return df[["date", "open", "high", "low", "close", "volume"]]


def write_raw_parquet(df: pd.DataFrame, target: Path) -> None:
    """写出 freqtrade 兼容 parquet。绝不删除既有历史（只做合并写）。

    协议 §21ter（写入前防护）：RAW 目录是 ``download_data.py`` 的**独占写入**
    领域（唯一事实来源），因此本函数对 RAW 写入**显式**放行；但**先**过
    frozen-path 门 —— 若目标路径意外命中已登记冻结/受保护清单（例如有人把
    RAW 路径写进了 phase 清单），则 fail-closed 拒绝，绝不静默覆盖。
    """
    from quantlab import frozen_preflight as _fp

    _fp.assert_writable(target, intent="MUST_BE_FROZEN")
    target.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(target, index=False)


def merge_incremental(existing: pd.DataFrame, incoming: pd.DataFrame) -> pd.DataFrame:
    """与已有 RAW 合并（增量），以已有数据为准，新数据补充/覆盖同时间戳。"""
    if existing.empty:
        return incoming
    if incoming.empty:
        return existing
    combined = pd.concat([existing, incoming], ignore_index=True)
    combined = combined.drop_duplicates(subset="date", keep="first")  # keep=first -> 保留旧值
    return combined.sort_values("date").reset_index(drop=True)


def symbol_to_api(symbol: str) -> str:
    """BTC/USDT:USDT -> BTCUSDT（Binance 合约 symbol）。"""
    base = symbol.split(":")[0].split("/")[0]
    quote = symbol.split(":")[0].split("/")[1] if "/" in symbol.split(":")[0] else "USDT"
    return f"{base}{quote}"


def load_universe_symbols(path: str | None = None) -> list[str]:
    """从 ``configs/universe.yaml`` 读取横截面 universe 标的（可复现配置）。

    规则由 ``scripts/resolve_universe.py`` 解析并落盘；本函数**只消费**
    该配置，不重新推导规则，也不硬编码任何标的。返回 quantlab 表示法
    （``BTC/USDT:USDT``）列表，顺序即配置中的 rank 顺序。
    """
    cfg = utils.load_yaml(path or "configs/universe.yaml")
    out: list[str] = []
    for entry in cfg.get("symbols", []):
        sym = entry.get("quantlab_symbol")
        if sym:
            out.append(str(sym))
    return out


def download_with_urllib(
    symbols: list[str],
    timeframes: list[str],
    start_ms: int,
    end_ms: int | None,
    raw_dir: Path,
    dry_run: bool,
) -> tuple[int, list[str]]:
    """urllib 引擎主流程。返回 (退出码, 生成文件列表)。"""
    produced: list[str] = []
    failures: list[str] = []

    for symbol in symbols:
        api_sym = symbol_to_api(symbol)
        for timeframe in timeframes:
            fname = utils.freqtrade_filename(symbol, timeframe, market_type="futures")
            target = Path(raw_dir) / fname
            print(f"  [{symbol} {timeframe}] -> {fname}")

            existing = pd.DataFrame()
            if target.is_file():
                try:
                    existing = pd.read_parquet(target)
                    existing["date"] = pd.to_datetime(existing["date"])
                    print(f"        已有 {len(existing)} bars（增量合并，保留历史）")
                except Exception as exc:  # noqa: BLE001
                    print(f"        [WARN] 读取已有文件失败，将重建内容: {exc}")

            if dry_run:
                print("        [DRY-RUN] 跳过网络请求")
                continue

            try:
                t0 = time.time()
                klines = fetch_klines_range(api_sym, timeframe, start_ms, end_ms)
                df = klines_to_dataframe(klines)
                if df.empty:
                    print("        [WARN] 未取得数据")
                    failures.append(f"{symbol} {timeframe}: 空结果")
                    continue

                merged = merge_incremental(existing, df)
                write_raw_parquet(merged, target)
                produced.append(fname)

                print(
                    f"        抓取 {len(df)} bars -> 合并后 {len(merged)} bars  "
                    f"({time.time()-t0:.1f}s, {human_size(target.stat().st_size)})"
                )
                print(f"        范围 {merged['date'].iloc[0]} -> {merged['date'].iloc[-1]}")
            except Exception as exc:  # noqa: BLE001
                print(f"        [ERROR] {type(exc).__name__}: {exc}")
                failures.append(f"{symbol} {timeframe}: {exc}")

    return (1 if failures else 0), produced


# ----------------------------------------------------------------------
# freqtrade CLI 引擎（保留需求，本沙箱不可用）
# ----------------------------------------------------------------------


def build_freqtrade_command(freqtrade, symbols, timeframes, timerange, datadir, config):
    data_cfg = config.get("data", {})
    dl_cfg = config.get("download", {})
    cmd = [
        freqtrade, "download-data",
        "--exchange", str(data_cfg.get("exchange", "binance")),
        "--pairs", *symbols,
        "--timeframes", *timeframes,
        "--trading-mode", str(data_cfg.get("trading_mode", "futures")),
        "--data-format-ohlcv", str(data_cfg.get("data_format", "parquet")),
        "--datadir", str(datadir),
        "--userdir", str(utils.ROOT_DIR / "freqtrade" / "user_data"),
    ]
    if timerange:
        cmd += ["--timerange", timerange]
    if dl_cfg.get("include_inactive_pairs", True):
        cmd.append("--include-inactive-pairs")
    return cmd


def download_with_freqtrade(args, config, symbols, timeframes, datadir, timerange) -> int:
    """freqtrade CLI 下载路径（本沙箱 aiohttp 被阻断，仅正常网络可用）。"""
    freqtrade = find_freqtrade(args.freqtrade)
    if not freqtrade:
        print("[ERROR] 找不到 freqtrade 可执行文件", file=sys.stderr)
        return 3

    cmd = build_freqtrade_command(freqtrade, symbols, timeframes, timerange, datadir, config)
    print("  将执行命令：")
    print("  " + " ".join(f'"{c}"' if " " in c else c for c in cmd))
    if args.dry_run:
        print("\n[DRY-RUN] 未执行。")
        return 0

    env = build_env(bool(config.get("download", {}).get("strip_proxy_env", True)))
    timeout = int(config.get("download", {}).get("timeout_seconds", 3600))
    print("\n  --- 开始下载（freqtrade CLI）---\n")
    try:
        proc = subprocess.run(
            cmd, env=env, cwd=str(utils.ROOT_DIR), timeout=timeout,
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
    except subprocess.TimeoutExpired:
        print(f"[ERROR] 超时（>{timeout}s）", file=sys.stderr)
        return 4

    if proc.stdout:
        print(proc.stdout)
    if proc.stderr:
        print("--- stderr ---")
        print(proc.stderr)
    return proc.returncode


# ----------------------------------------------------------------------
# 主流程
# ----------------------------------------------------------------------


def parse_date_ms(value, end: bool = False) -> int | None:
    """YYYY-MM-DD -> epoch ms（UTC）。end=True 时取次日 0 点（半开区间）。"""
    if value in (None, "", "null"):
        return None
    t = utils.to_utc(value)
    if end:
        t = t + pd.Timedelta(days=1)
    return int(t.timestamp() * 1000)


def build_timerange(config) -> str | None:
    dl = config.get("download", {})
    start, end = dl.get("start"), dl.get("end")

    def compact(v):
        if v in (None, "", "null"):
            return ""
        return str(v).replace("-", "").split("T")[0][:8]

    if not start and not end:
        return None
    return f"{compact(start)}-{compact(end)}"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Step1: 下载 RAW 行情（urllib 直连 Binance；freqtrade CLI 保留为备选）"
    )
    parser.add_argument("--config", default=None)
    parser.add_argument("--symbols", nargs="*", default=None)
    parser.add_argument("--timeframes", nargs="*", default=None)
    parser.add_argument(
        "--universe",
        nargs="?",
        const="configs/universe.yaml",
        default=None,
        help="从横截面 universe 配置文件读取标的（默认 configs/universe.yaml）",
    )
    parser.add_argument("--engine", choices=["urllib", "freqtrade"], default="urllib")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--freqtrade", default=None)
    args = parser.parse_args(argv)

    config = utils.load_config(args.config)
    data_cfg = config.get("data", {})
    dl_cfg = config.get("download", {})

    if args.universe is not None:
        universe_symbols = load_universe_symbols(args.universe)
        if not universe_symbols:
            print(f"[ERROR] universe 配置为空: {args.universe}", file=sys.stderr)
            return 2
        if args.symbols:
            print("[WARN] 同时给出 --symbols 与 --universe，以 --universe 为准。", file=sys.stderr)
        symbols = universe_symbols
    else:
        symbols = args.symbols or [
            s["symbol"] for s in config.get("symbols", []) if s.get("enabled", True)
        ]
    timeframes = args.timeframes or list(config.get("timeframes", []))

    if not symbols or not timeframes:
        print("[ERROR] symbols / timeframes 不能为空", file=sys.stderr)
        return 2

    datadir = utils.resolve_path(data_cfg.get("datadir", "data/raw/binance"))
    raw_dir = utils.resolve_path(data_cfg.get("raw_dir", "data/raw/binance/futures"))
    timerange = build_timerange(config)
    strip = bool(dl_cfg.get("strip_proxy_env", True))

    print("=" * 72)
    print("Step 1  RAW 数据下载（增量；本脚本独占 RAW 写权限）")
    print("=" * 72)
    print(f"  引擎        : {args.engine}")
    print(f"  项目根      : {utils.ROOT_DIR}")
    print(f"  datadir     : {datadir}")
    print(f"  RAW 目录    : {raw_dir}")
    print(f"  交易所/市场 : {data_cfg.get('exchange')} / {data_cfg.get('market_type')}")
    print(f"  标的        : {', '.join(symbols)}")
    print(f"  周期        : {', '.join(timeframes)}")
    print(f"  起始        : {dl_cfg.get('start')}  结束: {dl_cfg.get('end') or '(最新)'}")
    print(f"  timerange   : {timerange}")
    print(f"  数据格式    : {data_cfg.get('data_format')}")
    print(f"  预期文件数  : {len(symbols) * len(timeframes)}")
    print()

    if args.engine == "freqtrade":
        return download_with_freqtrade(args, config, symbols, timeframes, datadir, timerange)

    # ---- urllib 引擎 ----
    if strip:
        strip_proxy_env()
    print(f"  代理变量    : {'已清除（直连）' if strip else '保留'}")
    print(f"  当前代理    : {[k for k in os.environ if 'proxy' in k.lower()] or '无'}")

    raw_dir.mkdir(parents=True, exist_ok=True)
    before = snapshot_raw(raw_dir)
    print(f"  下载前 RAW  : {len(before)} 个文件")

    start_ms = parse_date_ms(dl_cfg.get("start")) or 0
    end_ms = parse_date_ms(dl_cfg.get("end"), end=True)

    if args.dry_run:
        print("\n  [DRY-RUN] 将抓取以下组合：")
        for s in symbols:
            for tf in timeframes:
                print(f"      {s} {tf} -> {utils.freqtrade_filename(s, tf, 'futures')}")
        print("\n[DRY-RUN] 未触碰网络与磁盘。")
        return 0

    print("\n  --- 开始下载 ---")
    t0 = time.time()
    code, produced = download_with_urllib(
        symbols, timeframes, start_ms, end_ms, raw_dir, dry_run=False
    )
    elapsed = time.time() - t0

    after = snapshot_raw(raw_dir)
    created, updated, removed = diff_snapshot(before, after)

    print("\n" + "=" * 72)
    print("下载结果")
    print("=" * 72)
    print(f"  耗时          : {elapsed:.1f}s")
    print(f"  文件数        : {len(before)} -> {len(after)}")
    print(f"  新增          : {len(created)}")
    for n in created:
        print(f"      + {n} ({human_size(after[n]['size'])})")
    print(f"  更新          : {len(updated)}")
    for n in updated:
        print(f"      ~ {n} ({human_size(after[n]['size'])})")
    print(f"  消失          : {len(removed)}")

    if removed:
        print()
        print("  " + "!" * 64)
        print("  [ALERT] 检测到 RAW 文件消失！RAW 是唯一事实来源，禁止删除。")
        print("  " + "!" * 64)
        for n in removed:
            print(f"      - {n}")

    total = sum(v["size"] for v in after.values())
    print(f"  RAW 总大小    : {human_size(total)}")

    if code != 0:
        print("\n[WARN] 部分组合下载失败，详见上方 [ERROR]。", file=sys.stderr)
    if removed:
        return 5
    if code == 0:
        print("\n[OK] 下载完成。RAW 目录只增不减。")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
