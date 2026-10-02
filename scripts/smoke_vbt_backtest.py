"""Pipeline Smoke Test - VectorBT leg (Step 3 / 方案 A 成本对齐诊断)。

用途：在 IS_Train 上跑固定参数双均线策略，输出与 Freqtrade 可对比的四项指标。
本脚本把 slippage 参数化，供「成本模型对齐诊断」用 slippage=0 复跑。

协议约束（knowledge/quant-protocol.md §0.1）：
  - 入场/出场信号必须 .shift(1)，防前视
  - 必须显式传 fees 与 slippage

强制约束：
  - 只读 IS_Train。IS_Validate / OOS 绝不读取。
  - 固定参数 fast=12 / slow=26，不做任何优化。
"""

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import vectorbt as vbt

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from quantlab import access, utils  # noqa: E402

# Phase 1.5：显式声明相位。本脚本按文档只读 IS_Train；
# 若有人误把它改成读 OOS，utils.slice_range 会在 RESEARCH 相直接拒绝。
access.declare_process_phase(
    access.RESEARCH, reason="冒烟脚本按文档只读 IS_Train（固定参数、不优化）"
)

FAST = 12
SLOW = 26
SYMBOL = "BTC/USDT:USDT"
TIMEFRAME = "1h"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fees", type=float, default=0.001)
    ap.add_argument("--slippage", type=float, default=0.0005)
    ap.add_argument("--init-cash", type=float, default=10000.0)
    ap.add_argument("--out", type=str, required=True)
    ap.add_argument("--label", type=str, default="")
    ap.add_argument(
        "--skip-warmup",
        type=int,
        default=0,
        help="丢弃区间开头 N 根 bar，用于对齐 Freqtrade 的 startup_candle_count 预热。",
    )
    args = ap.parse_args()

    # ---- 只读 IS_Train（不触碰 IS_Validate / OOS）----
    split, spath, ssrc = utils.load_split_config_with_source()
    segments, _ = utils.parse_split_segments(split)
    is_train = segments["is_train"]
    print(f"切分配置来源 : {ssrc} -> {spath}")
    print(f"IS_Train     : [{is_train.start} , {is_train.end})")

    config = utils.load_config()
    close_full = utils.load_close(SYMBOL, TIMEFRAME, config)
    close = utils.slice_range(close_full, is_train)
    print(f"bars         : {len(close)}  ({close.index[0]} -> {close.index[-1]})")

    # 对齐 Freqtrade 的预热剔除：FT 会"Moving start-date by 30 candles"，
    # 即区间开头 30 根只用于指标预热，不参与撮合。这里同样剔除，使两引擎
    # 的交易区间一致（否则 VBT 多做了开头 30 根的行情）。
    skip = int(args.skip_warmup)
    if skip > 0:
        print(f"skip_warmup  : 丢弃前 {skip} 根 bar 以对齐 FT 预热")
        close = close.iloc[skip:]
        print(f"bars(aligned): {len(close)}  ({close.index[0]} -> {close.index[-1]})")

    # ---- 指标（EMA 等价于 Freqtrade 的 ewm(adjust=False)）----
    ema_fast = close.ewm(span=FAST, adjust=False).mean()
    ema_slow = close.ewm(span=SLOW, adjust=False).mean()

    # ---- 信号：与 DoubleMAStrategy.py 逐字对应 ----
    #   entry: EMA12 上穿 EMA26
    #   exit : EMA12 下穿 EMA26
    # 协议：必须 shift(1) 防前视；shift 会把 bool 升成 object，
    #       必须 .fillna(False).astype(bool)，否则 numba 拒收。
    cross_up = (ema_fast > ema_slow) & (ema_fast.shift(1) <= ema_slow.shift(1))
    cross_down = (ema_fast < ema_slow) & (ema_fast.shift(1) >= ema_slow.shift(1))

    entries = cross_up.shift(1).fillna(False).astype(bool)
    exits = cross_down.shift(1).fillna(False).astype(bool)

    print(f"entries(shift1)= {int(entries.sum())}  exits(shift1)= {int(exits.sum())}")

    pf = vbt.Portfolio.from_signals(
        close,
        entries,
        exits,
        init_cash=args.init_cash,
        fees=args.fees,
        slippage=args.slippage,
        freq=TIMEFRAME,
        direction="longonly",
    )

    result = {
        "engine": "vectorbt",
        "version": vbt.__version__,
        "label": args.label,
        "symbol": SYMBOL,
        "timeframe": TIMEFRAME,
        "is_train": {
            "start": str(pd.Timestamp(is_train.start).tz_convert("UTC").isoformat()),
            "end": str(pd.Timestamp(is_train.end).tz_convert("UTC").isoformat()),
        },
        "bars": int(len(close)),
        "fast": FAST,
        "slow": SLOW,
        "fees": args.fees,
        "slippage": args.slippage,
        "init_cash": args.init_cash,
        "direction": "longonly",
        "trades": int(pf.trades.count()),
        "total_return": float(pf.total_return()),
        "sharpe": float(pf.sharpe_ratio()),
        "max_drawdown": float(pf.max_drawdown()),
        "final_value": float(pf.value().iloc[-1]),
        "entries_signal": int(entries.sum()),
        "exits_signal": int(exits.sum()),
    }

    out = Path(args.out)
    # 协议 §21ter：冒烟产物也可能被登记冻结 ⇒ 声明性重跑走 AUTHORIZED_CURRENT_ROUND。
    from quantlab import frozen_preflight as _fp

    _fp.assert_writable(out, intent="AUTHORIZED_CURRENT_ROUND")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print("---- RESULT ----")
    print(f"trades       : {result['trades']}")
    print(f"sharpe       : {result['sharpe']:.6f}")
    print(f"max_drawdown : {result['max_drawdown']:.6f} ({result['max_drawdown']*100:.2f}%)")
    print(f"total_return : {result['total_return']:.6f} ({result['total_return']*100:.4f}%)")
    print(f"final_value  : {result['final_value']:.2f}")
    print(f"written      : {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
