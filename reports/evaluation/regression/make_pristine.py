"""构造 pristine（Phase 1 指标语义）版 walk_forward，用于 A/B 回归对照。

为什么改成「语义反向」而不是「文本反向」（Phase 1.5 修订）
--------------------------------------------------------
原实现从**已改动**的 ``scripts/walk_forward.py`` 里逐段用字符串锚点反向替换，
还原出改动前版本。P0-2 把 ``run_backtest`` 的**主体整体重写**成
「adapters -> projection -> canonical 指标引擎」后，旧锚点（整段旧函数体）
在文件中不再存在，文本反向已不可行；如果为了让它继续工作而放宽锚点匹配，
就会从「精确反向」退化成「猜着改」——那正是项目纪律禁止的。

新方法（**更严格，不是更宽松**）::

    生成一个 shim 文件：导入**当前** walk_forward 模块，
    只把 ``run_backtest`` 换成 **Phase 1 的原始实现**（VBT 直算 + 失败契约），
    并剥掉 Phase 1.5 新增的 additive 键。

于是 A/B 的**唯一自变量**就是「指标由谁算」：

    pristine : run_backtest = VBT 直算（Phase 1 语义）
    patched  : run_backtest = canonical 指标引擎（Phase 1.5 语义）

其余一切（相位门、Trial Ledger、窗口生成、聚合、CSV 写出）在两侧**完全相同**，
因此比对结果不可能被其它改动污染 —— 这正是单变量对照想要的性质。

用法::

    python reports/evaluation/regression/make_pristine.py
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "scripts" / "walk_forward.py"
OUTDIR = ROOT / "reports" / "evaluation" / "regression"
OUT = OUTDIR / "_pristine_walk_forward.py"

#: Phase 1.5 新增的 additive 键（pristine 中必须缺席，否则会被误判为「值变了」）
PHASE15_ADDITIVE_PAYLOAD_KEYS = ("metric_authority", "trial_ledger")
PHASE15_ADDITIVE_RECORD_KEYS = ("canonical_provenance",)

#: Phase 2 P4 新增的 additive 键。**必须显式列举**（授权 §19⑧：新增字段仅 additive）。
#:
#: 为什么必须剥离：pristine 与 patched **共用**除 ``run_backtest`` 以外的全部代码，
#: 因此 P4 新增的契约字段在两侧都会出现；但**依赖指标的那部分**（``is_metrics.cagr``）
#: 在 pristine 侧为 ``None``（Phase 1 的 VBT 直算不产出 cagr），
#: 若不剥离就会被判成「既有值变了」——那是**误判**，不是回归。
PHASE2_P4_ADDITIVE_PAYLOAD_KEYS = (
    "wfa_contract",
    "wfe",
    "experiment_id",
    "evaluation_tier",
    "evaluation_tier_status",
    "evaluation_tier_vocabulary",
    "evaluation_tier_note",
)
#: 逐窗记录内的追加键。支持点号路径（如 ``is_metrics.cagr``）。
#:
#: 两侧都要登记：Phase 1 的 ``run_backtest`` 不产出 cagr，因此 pristine 侧
#: ``is_metrics.cagr`` 为 ``None``（``run_window`` 用 ``.get`` 取），
#: ``oos_metrics`` 则由 P4 的 ``wfa.window_contract`` 补齐为 ``None``。
#: 二者都是「P4 新字段在旧语义下没有值」，必须成对剥离，只剥一侧会让
#: ``None != 0.xxxx`` 被误判成「既有值变了」。
PHASE2_P4_ADDITIVE_RECORD_PATHS = ("is_metrics.cagr", "oos_metrics.cagr")


#: Phase 1 **原始** run_backtest 实现（逐字取自 Phase 1 版本语义）。
#: 注意：多接 ``**kwargs`` 以兼容 Phase 1.5 新增的 ``timeframe`` / ``provenance_sink``
#: 关键字（pristine 忽略它们 —— Phase 1 本就没有数值来源声明）。
PHASE1_RUN_BACKTEST = '''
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
'''

SHIM_TEMPLATE = '''"""A/B 回归 pristine 副本（**自动生成，禁止手改**）。

生成者：reports/evaluation/regression/make_pristine.py
语义：除 ``run_backtest`` 回退到 Phase 1（VBT 直算）外，其余与当前脚本完全一致。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, r"{scripts_dir}")
sys.path.insert(0, str(Path(__file__).resolve().parent))

import walk_forward as _cur  # noqa: E402

ADDITIVE_PAYLOAD_KEYS = {payload_keys!r}
ADDITIVE_RECORD_KEYS = {record_keys!r}
P4_ADDITIVE_PAYLOAD_KEYS = {p4_payload_keys!r}
P4_ADDITIVE_RECORD_PATHS = {p4_record_paths!r}

{phase1_impl}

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
        p = outdir / f"walk_forward_{{method}}.json"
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
        p.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")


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
'''


def main() -> int:
    if not SRC.is_file():
        print(f"[FAIL] 找不到 {SRC}")
        return 2

    shim = SHIM_TEMPLATE.format(
        scripts_dir=str(SRC.parent),
        payload_keys=list(PHASE15_ADDITIVE_PAYLOAD_KEYS),
        record_keys=list(PHASE15_ADDITIVE_RECORD_KEYS),
        p4_payload_keys=list(PHASE2_P4_ADDITIVE_PAYLOAD_KEYS),
        p4_record_paths=list(PHASE2_P4_ADDITIVE_RECORD_PATHS),
        phase1_impl=PHASE1_RUN_BACKTEST,
    )

    OUTDIR.mkdir(parents=True, exist_ok=True)
    OUT.write_text(shim, encoding="utf-8")
    subprocess.run([sys.executable, "-m", "py_compile", str(OUT)], check=True)

    meta = {
        "purpose": "A/B 回归对照：pristine（Phase 1 指标语义）vs patched（Phase 1.5 canonical 引擎）",
        "source": str(SRC.relative_to(ROOT)).replace("\\", "/"),
        "pristine_output": str(OUT.relative_to(ROOT)).replace("\\", "/"),
        "method": (
            "语义反向：导入当前脚本，仅将 run_backtest 换成 Phase 1 实现"
            "（VBT 直算 + 失败契约），并剥离 Phase 1.5 additive 键。"
            "单一自变量 = 指标由谁计算。"
        ),
        "single_variable": "metric_authority (vectorbt_direct -> canonical_engine)",
        "phase15_additive_payload_keys": list(PHASE15_ADDITIVE_PAYLOAD_KEYS),
        "phase15_additive_record_keys": list(PHASE15_ADDITIVE_RECORD_KEYS),
        "phase2_p4_additive_payload_keys": list(PHASE2_P4_ADDITIVE_PAYLOAD_KEYS),
        "phase2_p4_additive_record_paths": list(PHASE2_P4_ADDITIVE_RECORD_PATHS),
        "history": (
            "Phase 1 使用「文本锚点反向替换」；Phase 1.5 因 run_backtest 主体被整体重写"
            "而改为语义反向（旧锚点已不存在，放宽匹配等于猜着改）。"
        ),
    }
    (OUTDIR / "_pristine_meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    print("[OK] pristine 版本已重建（语义反向）:", OUT.relative_to(ROOT))
    print("     单一自变量: run_backtest = Phase 1 VBT 直算")
    print("[OK] 语法校验通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
