"""A/B 回归 pristine 副本（**自动生成，禁止手改**）。

生成者：reports/evaluation/regression/make_pristine.py
语义：除 ``run_backtest`` 回退到 Phase 1（VBT 直算）外，其余与当前脚本完全一致。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, r"D:\Project\quant\scripts")
sys.path.insert(0, str(Path(__file__).resolve().parent))

import walk_forward as _cur  # noqa: E402

ADDITIVE_PAYLOAD_KEYS = ['metric_authority', 'trial_ledger']
ADDITIVE_RECORD_KEYS = ['canonical_provenance']
P4_ADDITIVE_PAYLOAD_KEYS = ['wfa_contract', 'wfe', 'experiment_id', 'evaluation_tier', 'evaluation_tier_status', 'evaluation_tier_vocabulary', 'evaluation_tier_note']
P4_ADDITIVE_RECORD_PATHS = ['is_metrics.cagr', 'oos_metrics.cagr']


def _phase1_run_backtest(close, entries, exits, fees, slippage, init_cash, **kwargs):
    """Phase 1 实现的逐字复刻：VectorBT 直算 + 失败路径契约（NaN -> None）。"""
    import vectorbt as vbt

    pf = vbt.Portfolio.from_signals(
        close=close,
        entries=entries,
        exits=exits,
        fees=float(fees),
        slippage=float(slippage),
        init_cash=float(init_cash),
        freq=_cur.close_index_freq(close),
        direction="longonly",
    )

    total_return = float(pf.total_return())
    trades = pf.trades
    n_trades = int(trades.count())

    metric_status = {k: _cur.METRIC_STATUS_COMPLETED for k in _cur.METRIC_KEYS}
    errors = []

    try:
        sharpe = float(pf.sharpe_ratio())
    except Exception as exc:
        sharpe = None
        metric_status["sharpe"] = _cur.METRIC_STATUS_FAILED
        errors.append(
            f"sharpe: {_cur.FAILURE_REASON_COMPUTATION}: {type(exc).__name__}: {exc}"
        )

    try:
        max_dd = float(pf.max_drawdown())
    except Exception as exc:
        max_dd = None
        metric_status["max_drawdown"] = _cur.METRIC_STATUS_FAILED
        errors.append(
            f"max_drawdown: {_cur.FAILURE_REASON_COMPUTATION}: {type(exc).__name__}: {exc}"
        )

    if n_trades:
        try:
            win_rate = float(trades.win_rate())
        except Exception as exc:
            win_rate = None
            metric_status["win_rate"] = _cur.METRIC_STATUS_FAILED
            errors.append(
                f"win_rate: {_cur.FAILURE_REASON_COMPUTATION}: {type(exc).__name__}: {exc}"
            )
    else:
        win_rate = None
        metric_status["win_rate"] = _cur.METRIC_STATUS_FAILED
        errors.append(
            f"win_rate: {_cur.FAILURE_REASON_NO_TRADES}: 本窗口无成交，胜率无定义"
        )

    result = {
        "total_return": total_return,
        "sharpe": sharpe,
        "max_drawdown": max_dd,
        "trades": n_trades,
        "win_rate": win_rate,
    }
    if errors:
        result["metric_status"] = metric_status
        result["failed_metrics"] = sorted({e.split(":", 1)[0] for e in errors})
        result["error"] = "; ".join(errors)
    return result


# 唯一自变量：指标由 VBT 直算，而不是 canonical 引擎
_cur.run_backtest = _phase1_run_backtest


def _pop_path(doc: dict, path: str) -> None:
    """按点号路径删除键（父级缺失即静默跳过 —— 剥离是**幂等**的）。"""
    parts = path.split(".")
    node = doc
    for p in parts[:-1]:
        node = node.get(p) if isinstance(node, dict) else None
        if not isinstance(node, dict):
            return
    if isinstance(node, dict):
        node.pop(parts[-1], None)


def _strip_phase15_keys(outdir: Path) -> None:
    """剥掉 Phase 1.5 / Phase 2 P4 的 additive 键，使 pristine 产物与改动前同构。"""
    for method in ("rolling", "expanding"):
        p = outdir / f"walk_forward_{method}.json"
        if not p.is_file():
            continue
        doc = json.loads(p.read_text(encoding="utf-8"))
        for k in ADDITIVE_PAYLOAD_KEYS:
            doc.pop(k, None)
        for k in P4_ADDITIVE_PAYLOAD_KEYS:
            doc.pop(k, None)
        for w in doc.get("windows", []):
            for k in ADDITIVE_RECORD_KEYS:
                w.pop(k, None)
            for path in P4_ADDITIVE_RECORD_PATHS:
                _pop_path(w, path)
        p.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    outdir = None
    for i, a in enumerate(argv):
        if a == "--outdir" and i + 1 < len(argv):
            outdir = Path(argv[i + 1])
        elif a.startswith("--outdir="):
            outdir = Path(a.split("=", 1)[1])
    rc = _cur.main(argv)
    if outdir is not None:
        _strip_phase15_keys(outdir)
    else:
        print("[warn] pristine：未提供 --outdir，未剥离 additive 键", file=sys.stderr)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
