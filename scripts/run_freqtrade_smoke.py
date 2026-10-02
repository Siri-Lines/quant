"""在代理窗口开启的瞬间运行 Freqtrade 回测。

背景：本沙箱代理对 Binance 大响应体（api.binance.com 17.6MB / fapi 1.12MB）
存在**随机截断**，导致 CCXT 的 load_markets 间歇失败。
本脚本先用 urllib 重试到「窗口开启」，再立刻交给 Freqtrade，提高成功率。

不修改任何 Freqtrade 代码 / 策略 / config；只调度执行时机。
"""

import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FT_EXE = ROOT / "freqtrade" / ".venv" / "Scripts" / "freqtrade.exe"
OUT = ROOT / "reports" / "smoke_v2" / "ft_stdout_rerun.txt"

# 三个端点都必须「读完整」，CCXT 的 load_markets 才算成功
PROBES = [
    "https://api.binance.com/api/v3/exchangeInfo",
    "https://fapi.binance.com/fapi/v1/exchangeInfo",
    "https://dapi.binance.com/dapi/v1/exchangeInfo",
]


def probe_once(url: str, timeout: int = 30) -> int | None:
    last = ""
    # 单次探测内部重试：截断是概率性的，连续几次里通常有一次完整
    for _ in range(6):
        try:
            with urllib.request.urlopen(url, timeout=timeout) as r:
                return len(r.read())
        except Exception as exc:
            last = str(exc)[:60]
    print(f"    probe failed: {url.split('//')[1][:36]} :: {last}", flush=True)
    return None


def window_open() -> bool:
    """所有端点都能完整读取 = 窗口开启。"""
    sizes = []
    for u in PROBES:
        n = probe_once(u)
        if n is None:
            return False
        sizes.append(n)
    print(f"    window OPEN (sizes={sizes})", flush=True)
    return True


def main() -> int:
    env = dict(os.environ)
    for k in ("http_proxy", "https_proxy", "all_proxy",
              "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        env.pop(k, None)

    cmd = [
        str(FT_EXE),
        "backtesting",
        "--strategy", "DoubleMAStrategy",
        "--timerange", "20240101-20250331",
        "--fee", "0.001",
    ]

    max_outer = 40
    for outer in range(1, max_outer + 1):
        print(f"[outer {outer}/{max_outer}] waiting for proxy window...", flush=True)
        if not window_open():
            time.sleep(2)
            continue

        print("    -> launching freqtrade immediately", flush=True)
        proc = subprocess.run(cmd, cwd=str(ROOT / "freqtrade"), env=env,
                              capture_output=True, text=True, timeout=900)
        txt = (proc.stdout or "") + (proc.stderr or "")
        # 协议 §21ter：写盘前过 frozen-path 门（本路径非冻结，但统一走同一前置检查）。
        from quantlab import frozen_preflight as _fp

        _fp.assert_writable(OUT, intent="MUST_BE_FROZEN")
        OUT.write_text(txt, encoding="utf-8", errors="replace")

        if "Could not load markets" not in txt and "Traceback" not in txt:
            print(f"    SUCCESS on outer attempt {outer} (rc={proc.returncode})", flush=True)
            return 0
        print(f"    failed rc={proc.returncode}, retrying...", flush=True)
        time.sleep(2)

    print("exhausted attempts", flush=True)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
