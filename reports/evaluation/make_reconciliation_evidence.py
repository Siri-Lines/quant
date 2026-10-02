"""生成 canonical 引擎 vs VectorBT 的**对账证据**（Phase 1.5 / P0-2）。

产出：``reports/evaluation/phase15_vbt_reconciliation.json``

对账契约（授权 §P0-2）
----------------------
* ``total_return`` / ``sharpe`` / ``max_drawdown``：|Δ| ≤ 1e-12（atol=rtol=1e-12）
* ``trade_count`` / ``win_rate``：**精确相等**

为什么会有 1e-12 级差异（必须在证据里写清楚，否则会被当成「没对齐」）
--------------------------------------------------------------------
P0-2 之前数值就是 ``float(pf.sharpe_ratio())``，因此可以逐位相等。
迁移到 canonical 引擎后，**同一个数学量以不同求和顺序**计算 ——
浮点加法不满足结合律，末位必然分叉。因此对账的目标不是「逐位相等」，
而是「差异处于浮点噪声量级且可被独立复核」。

同时**如实记录**两个口径的分歧（不含糊其辞）
--------------------------------------------
VectorBT ``pf.trades`` 把**未平仓**持仓也计入 trade records（``Status="Open"``，
其 PnL 是末根 bar 的未实现盈亏）。因此：

    pf.trades.count()      == 全部 records（含 Open）
    pf.trades.win_rate()   == 以全部 records 为分母

而引擎的 **closed** 口径只统计已平仓。样本末仍有持仓时两者必然不同
（本证据会打印实际差了几笔）。生产链路显式选用 **positions** 口径
以保持已发布数值语义；**closed** 仍是引擎默认口径。

用法::

    python reports/evaluation/make_reconciliation_evidence.py
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

import vectorbt as vbt  # noqa: E402

from quantlab import access, utils  # noqa: E402
from quantlab.evaluation import (  # noqa: E402
    SUPPORTING_METRICS,
    TRADE_BASIS_CLOSED,
    TRADE_BASIS_POSITIONS,
    Segment,
    adapters,
    metrics,
)

OUT = ROOT / "reports" / "evaluation" / "phase15_vbt_reconciliation.json"

ATOL = 1e-12
RTOL = 1e-12
SEEDS = (3, 7, 42)
TIMEFRAMES = ("1h", "4h", "1d")


def _portfolio(seed: int, timeframe: str, n: int = 2000, fees: float = 0.001,
               slippage: float = 0.0005, init_cash: float = 10000.0,
               close: pd.Series | None = None):
    if close is None:
        rng = np.random.default_rng(seed)
        # pandas 4 起 'd' 已弃用 -> 建索引时用 'D'；引擎侧仍用项目词元 '1d'
        pandas_freq = {"1d": "1D", "1D": "1D"}.get(timeframe, timeframe)
        idx = pd.date_range("2024-01-01", periods=n, freq=pandas_freq, tz="UTC")
        close = pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.0015, n))), index=idx)
    idx = close.index
    fast = close.rolling(12, min_periods=12).mean()
    slow = close.rolling(26, min_periods=26).mean()
    e = ((fast > slow) & (fast.shift(1) <= slow.shift(1))).shift(1).fillna(False).astype(bool)
    x = ((fast < slow) & (fast.shift(1) >= slow.shift(1))).shift(1).fillna(False).astype(bool)
    pf = vbt.Portfolio.from_signals(
        close=close, entries=e, exits=x, fees=fees, slippage=slippage,
        init_cash=init_cash, freq=timeframe, direction="longonly",
    )
    return pf, close


def _cmp(a: float | None, b: float | None) -> dict:
    if a is None or b is None:
        return {"canonical": a, "vectorbt": b, "abs_dev": None, "rel_dev": None, "within_contract": None}
    ad = abs(float(a) - float(b))
    rd = ad / max(abs(float(b)), 1e-300)
    return {
        "canonical": float(a),
        "vectorbt": float(b),
        "abs_dev": ad,
        "rel_dev": rd,
        "within_contract": bool(ad <= ATOL + RTOL * abs(float(b))),
    }


def reconcile(close: pd.Series, timeframe: str, *, label: str, seed: int | None) -> dict:
    pf, close = _portfolio(seed or 0, timeframe, close=close)
    inp = adapters.from_portfolio(
        pf, segment=Segment.FULL_SAMPLE, starting_capital=10000.0,
        timeframe=timeframe, fees_rate=0.001, slippage_rate=0.0005,
    )
    af = inp.annualization()

    out = {
        "label": label,
        "seed": seed,
        "timeframe": timeframe,
        "n_bars": int(len(close)),
        "annualization_factor": af.factor,
        "metrics": {},
        "exact_fields": {},
        "trade_basis_divergence": {},
    }

    out["metrics"]["total_return"] = _cmp(metrics.total_return(inp)["value"], float(pf.total_return()))
    out["metrics"]["sharpe"] = _cmp(metrics.sharpe(inp, af)["value"], float(pf.sharpe_ratio()))
    out["metrics"]["max_drawdown"] = _cmp(metrics.max_drawdown(inp)["value"], float(pf.max_drawdown()))

    # 逐笔计数：positions 口径必须与 VBT **精确**相等
    c_pos = metrics.trade_count(inp, basis=TRADE_BASIS_POSITIONS)["value"]
    out["exact_fields"]["trade_count_positions_equals_vbt"] = bool(c_pos == float(pf.trades.count()))
    out["exact_fields"]["trade_count_positions"] = c_pos
    out["exact_fields"]["trade_count_vectorbt"] = int(pf.trades.count())

    w_pos = metrics.win_rate(inp, basis=TRADE_BASIS_POSITIONS)["value"]
    out["exact_fields"]["win_rate_positions_equals_vbt"] = bool(w_pos == float(pf.trades.win_rate()))
    out["exact_fields"]["win_rate_positions"] = w_pos
    out["exact_fields"]["win_rate_vectorbt"] = float(pf.trades.win_rate())

    # 口径分歧必须被**显式记录**（不是隐藏）
    c_closed = metrics.trade_count(inp, basis=TRADE_BASIS_CLOSED)["value"]
    trades_tbl = pf.trades.records_readable
    n_open = 0
    if trades_tbl is not None and len(trades_tbl) and "Status" in trades_tbl.columns:
        n_open = int((trades_tbl["Status"].astype(str).str.lower() == "open").sum())
    out["trade_basis_divergence"] = {
        "trade_count_closed": c_closed,
        "trade_count_positions": c_pos,
        "difference": (None if (c_closed is None or c_pos is None) else c_pos - c_closed),
        "open_positions_at_sample_end": n_open,
        "expected_difference": n_open,
        "consistent": (c_pos is not None and c_closed is not None and c_pos - c_closed == n_open),
        "note": (
            "positions 口径 = closed + 样本末未平仓；差异应恰等于 Open 记录数。"
            "生产链路用 positions 以保持已发布数值语义。"
        ),
    }
    return out


def main() -> int:
    # 脚本内显式声明相位：本对账只读 IS_Train / 合成数据，不做参数选择
    access.declare_process_phase(
        access.RESEARCH,
        reason="canonical vs VectorBT 对账（只读 IS_Train；不选参数、不碰 OOS）",
    )

    cases: list[dict] = []
    for tf in TIMEFRAMES:
        for seed in SEEDS:
            cases.append(reconcile(None, tf, label=f"synthetic_{tf}_seed{seed}", seed=seed))

    # 真实数据一例（只读 IS_Train，经受治理的读原语）
    real_note = "SKIPPED"
    try:
        config = utils.load_config(None)
        with access.phase_scope(access.RESEARCH):
            close_real, rng = utils.load_segment("BTC/USDT:USDT", "1h", config, "IS_Train")
        cases.append(reconcile(close_real, "1h", label="real_IS_Train_BTC_USDT_USDT_1h", seed=None))
        real_note = f"INCLUDED ({len(close_real)} bars, {rng})"
    except Exception as exc:  # pragma: no cover - 仅在数据缺失时
        real_note = f"SKIPPED: {type(exc).__name__}: {exc}"

    def _max(field: str) -> float:
        vals = [
            c["metrics"][field]["abs_dev"]
            for c in cases
            if c["metrics"][field]["abs_dev"] is not None
        ]
        return max(vals) if vals else 0.0

    all_within = all(
        c["metrics"][m]["within_contract"]
        for c in cases
        for m in ("total_return", "sharpe", "max_drawdown")
        if c["metrics"][m]["within_contract"] is not None
    )
    exact_ok = all(
        c["exact_fields"]["trade_count_positions_equals_vbt"]
        and c["exact_fields"]["win_rate_positions_equals_vbt"]
        for c in cases
    )
    basis_ok = all(c["trade_basis_divergence"]["consistent"] for c in cases)

    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "phase": "PHASE_1.5_INFRASTRUCTURE_CLOSURE",
        "purpose": "重建 canonical 指标引擎 vs VectorBT 的对账证据（P0-2）",
        "contract": {
            "numeric_atol": ATOL,
            "numeric_rtol": RTOL,
            "exact_fields": ["trade_count(positions)", "win_rate(positions)"],
        },
        "vectorbt_role": "reconciliation_baseline_only（不是权威实现）",
        "real_data": real_note,
        "n_cases": len(cases),
        "max_abs_deviation": {
            "total_return": _max("total_return"),
            "sharpe": _max("sharpe"),
            "max_drawdown": _max("max_drawdown"),
        },
        "all_numeric_within_contract": all_within,
        "all_exact_fields_equal": exact_ok,
        "trade_basis_divergence_consistent": basis_ok,
        "verdict": "PASS" if (all_within and exact_ok and basis_ok) else "FAIL",
        "cases": cases,
    }

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print("=" * 78)
    print(f"对账证据: {OUT.relative_to(ROOT)}")
    print("=" * 78)
    print(f"  用例数            : {len(cases)}（真实数据 {real_note}）")
    for k, v in report["max_abs_deviation"].items():
        print(f"  最大绝对偏差 {k:14s}: {v:.3e}")
    print(f"  数值均在 1e-12 内 : {all_within}")
    print(f"  精确字段全等      : {exact_ok}")
    print(f"  口径分歧自洽      : {basis_ok}")
    print(f"  结论              : {report['verdict']}")
    return 0 if report["verdict"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
