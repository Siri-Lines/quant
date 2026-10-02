"""验收层行为测试（Phase 1.5 追加）。

背景（审计 CG-2）
-----------------
验收层的旧断言里「读源码文本 / 正则匹配实现结构」占比过高。这类断言
**不携带行为信息**：函数改名或注释调整就能让它失真，而真正的语义被改坏时
它未必失败 —— ``test_A10`` 的旧版就是活例（两条静态断言全绿，而真实 OOS
读取路径当时全程无门控）。

本节每条都**驱动真实代码路径**并断言可观测结果：
A28 Trial Ledger 只追加与计数语义
A29 历史 trial 计数不得伪造
A30 真实 WFO 运行把 trial 写入账本（二次运行只增不减）
A31 指标权威 = canonical 引擎（且数值仍在 VBT 对账契约内）
A32 起始资金必须显式，禁止从 equity[0] 反推
A33 年化权威 = 配置 timeframe（索引仅用于暴露分歧）
A34 退化输入下失败契约仍然成立（null + status + reason）
A35 元测试：把「源码自省型断言占比」钉住，使比例只能下降
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

pytestmark = pytest.mark.acceptance

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"
ACCEPTANCE_DIR = Path(__file__).resolve().parent


# ======================================================================
# 夹具
# ======================================================================


def _load_wf_module():
    spec = importlib.util.spec_from_file_location("_wf_acc15", SCRIPTS / "walk_forward.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _signals(close: pd.Series, fast: int = 12, slow: int = 26):
    f = close.rolling(fast, min_periods=fast).mean()
    s = close.rolling(slow, min_periods=slow).mean()
    e = ((f > s) & (f.shift(1) <= s.shift(1))).shift(1).fillna(False).astype(bool)
    x = ((f < s) & (f.shift(1) >= s.shift(1))).shift(1).fillna(False).astype(bool)
    return e, x


def _vbt_portfolio(close: pd.Series, *, fees=0.001, slippage=0.0, init_cash=10000.0):
    import vectorbt as vbt

    e, x = _signals(close)
    pf = vbt.Portfolio.from_signals(
        close=close, entries=e, exits=x, fees=fees, slippage=slippage,
        init_cash=init_cash, freq="1h", direction="longonly",
    )
    return pf, e, x


def _close(n: int = 1200, seed: int = 7) -> pd.Series:
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2024-01-01", periods=n, freq="1h", tz="UTC")
    return pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.002, n))), index=idx)


# ======================================================================
# A28 —— Trial Ledger 只追加 + 计数语义
# ======================================================================


def test_A28_trial_ledger_is_append_only_and_counts_every_attempt(tmp_path):
    """Trial Count = **全部尝试**（含 REJECTED/FAILED/INVALID/ABORTED），不是只数选中者。"""
    from quantlab import trials

    led = trials.TrialLedger(tmp_path / "ledger.tsv")

    def rec(i: int, status: str, selected: bool = False) -> "trials.TrialRecord":
        return trials.TrialRecord(
            experiment_id="EXP-ACC-28",
            run_id="RUN-1",
            trial_id=f"RUN-1/WF_01/{i}",
            status=status,
            fast_window=i,
            slow_window=i + 20,
            is_selected=selected,
            eligible=status == "COMPLETED",
            param_hash=trials.param_hash({"fast_window": i, "slow_window": i + 20}),
        )

    assert led.append([rec(1, "COMPLETED", True), rec(2, "REJECTED"), rec(3, "FAILED")]) == 3
    first_rows = led.load().to_dict("records")

    # 第二次追加：旧行必须**原样存在**（「只追加」的可检验形式）
    assert led.append([rec(4, "INVALID"), rec(5, "ABORTED")]) == 2
    df = led.load()
    assert len(df) == 5
    assert df.head(3).to_dict("records") == first_rows, "追加时覆盖/改写了历史行"
    assert list(df.columns) == list(trials.LEDGER_COLUMNS), "header 只能写一次，列集合不得变"

    c = led.counts("EXP-ACC-28")
    assert c["total_trials"] == 5, "Trial Count 必须统计全部尝试"
    assert c["by_status"] == {
        "COMPLETED": 1, "REJECTED": 1, "FAILED": 1, "INVALID": 1, "ABORTED": 1,
    }
    assert c["selected_trials"] == 1
    assert c["valid_trials"] == 1
    assert c["n_param_hashes"] == 5


def test_A29_historical_trial_count_is_never_fabricated():
    """账本建立**之前**的历史 trial 计数只能标 UNKNOWN/PARTIAL，绝不猜造。"""
    from quantlab import trials

    a = trials.historical_assessment(ROOT / "experiments", ROOT / "results.tsv")
    assert a["status"] in (trials.HISTORICAL_COUNT_UNKNOWN, trials.HISTORICAL_COUNT_PARTIAL)
    assert a["per_experiment_trial_count"] == trials.HISTORICAL_COUNT_UNKNOWN
    assert a["rows_attributable_to_experiment_id"] == 0, "无 experiment_id 列时不得声称可归属"
    assert a["unrecoverable"], "必须写明为何不可恢复"
    assert "禁止补造" in a["rule"]
    assert not any(k.startswith("trial_id") for k in a), "不得凭空产出 trial 级标识"


def test_A30_wfo_run_records_trials_without_touching_production_ledger(tmp_path):
    """真实 WFO 冒烟运行：trial 必须落入账本，二次运行**只增不减**，可显式关闭。"""
    from quantlab import trials

    outdir = tmp_path / "out"
    ledger = tmp_path / "ledger.tsv"
    exp = "EXP-ACC-30"
    base = [
        sys.executable, str(SCRIPTS / "walk_forward.py"),
        "--smoke", "--method", "rolling",
        "--outdir", str(outdir),
        "--trial-ledger", str(ledger),
        "--experiment-id", exp,
    ]

    p1 = subprocess.run(base, cwd=str(ROOT), capture_output=True, text=True)
    assert p1.returncode == 0, (p1.stdout[-2000:], p1.stderr[-2000:])
    led = trials.TrialLedger(ledger)
    df1 = led.load()
    assert len(df1) > 0, "冒烟运行没有写入任何 trial"

    # 每个窗口恰好一个「选中」trial
    for wid, grp in df1.groupby("window_id"):
        assert int((grp["is_selected"].astype(str).str.lower() == "true").sum()) == 1, (
            f"{wid} 的选中 trial 数不为 1"
        )
    assert (df1["experiment_id"] == exp).all()
    # 每个 trial 都必须可归属且带版本锚（这是账本存在的意义）
    for col in (
        "run_id", "trial_id", "strategy_version", "configuration_version",
        "data_version", "code_version", "phase", "segment", "status",
        "trade_basis", "config_hash", "source_artifact", "logged_at_utc",
    ):
        assert (df1[col].str.len() > 0).all(), f"账本列 {col} 存在空值"
    assert set(df1["status"]) <= {"COMPLETED", "REJECTED", "FAILED", "INVALID", "ABORTED"}

    # 第二次运行：只增不减（且历史行逐字节保持）
    p2 = subprocess.run(base, cwd=str(ROOT), capture_output=True, text=True)
    assert p2.returncode == 0, p2.stderr[-2000:]
    df2 = led.load()
    assert len(df2) == 2 * len(df1), "第二次运行未按只追加语义累积"
    assert df2.head(len(df1)).to_dict("records") == df1.to_dict("records")

    # 显式关闭必须真的不写（否则「可关闭」是假的）
    p3 = subprocess.run(base + ["--no-trial-ledger"], cwd=str(ROOT), capture_output=True, text=True)
    assert p3.returncode == 0, p3.stderr[-2000:]
    assert len(led.load()) == len(df2), "--no-trial-ledger 仍然写入了账本"

    # 生产账本不得被本验收用例污染
    prod = ROOT / "experiments" / "trial_ledger.tsv"
    if prod.is_file():
        assert exp not in prod.read_text(encoding="utf-8")


# ======================================================================
# A31 —— 指标权威
# ======================================================================


def test_A31_canonical_engine_is_the_metric_authority_for_wfo():
    """WFO 指标由 canonical 引擎产出（可核对声明），且数值仍在 VBT 对账契约内。"""
    from quantlab.evaluation import metrics

    wf = _load_wf_module()
    close = _close()
    e, x = wf.build_signals(close, 12, 26)

    sink: list = []
    m = wf.run_backtest(
        close, e, x, 0.001, 0.0005, 10000.0, timeframe="1h", provenance_sink=sink
    )

    assert sink, "未产出数值来源声明"
    prov = sink[0]
    assert prov["engine"] == "quantlab.evaluation.metrics"
    assert prov["metric_values_source"] == "canonical_engine"
    assert prov["vectorbt_role"] == "portfolio_simulation_and_reconciliation_only"

    # 换权威 ≠ 换数值
    pf, _e, _x = _vbt_portfolio(close, fees=0.001, slippage=0.0005)
    tol = 1e-12
    for got, want in (
        (m["total_return"], float(pf.total_return())),
        (m["sharpe"], float(pf.sharpe_ratio())),
        (m["max_drawdown"], float(pf.max_drawdown())),
    ):
        assert abs(got - want) <= tol + tol * abs(want), (got, want)
    assert m["trades"] == int(pf.trades.count())

    # 已发布口径（positions，含未平仓）必须写进声明
    assert prov["trade_basis"] == metrics.TRADE_BASIS_POSITIONS
    assert prov["default_trade_basis_when_unspecified"] == metrics.TRADE_BASIS_CLOSED


# ======================================================================
# A32 —— 起始资金
# ======================================================================


def test_A32_starting_capital_cannot_be_inferred_from_equity():
    """起始资金必须显式：缺失时**拒绝**，绝不用 equity[0] 顶替。"""
    from quantlab.evaluation import Segment, adapters

    close = _close(300, seed=9)
    pf, _e, _x = _vbt_portfolio(close)

    inp = adapters.from_portfolio(
        pf, segment=Segment.IS_TRAIN, starting_capital=12345.0, timeframe="1h"
    )
    assert inp.starting_capital == 12345.0
    # 夹具必须能区分「显式值」与「equity[0] 反推」，否则本断言没有鉴别力
    assert float(pf.value().iloc[0]) != 12345.0

    class _NoInitCash:
        """有 value()/returns()，但**没有** init_cash 的产物替身。"""

        def __init__(self, src):
            self._src = src

        def value(self):
            return self._src.value()

        def returns(self):
            return self._src.returns()

        @property
        def trades(self):
            return self._src.trades

    with pytest.raises(adapters.PortfolioExtractionError) as ei:
        adapters.from_portfolio(_NoInitCash(pf), segment=Segment.IS_TRAIN, timeframe="1h")
    assert "MISSING_STARTING_CAPITAL" in str(ei.value)
    assert "equity[0]" in str(ei.value)


# ======================================================================
# A33 —— 年化权威
# ======================================================================


def test_A33_annualization_authority_is_config_timeframe_not_index():
    """年化权威 = 配置 timeframe；索引仅用于暴露分歧（ANNUALIZATION_MISMATCH）。"""
    from quantlab.evaluation import (
        RESEARCH_PHASE,
        EvaluationContext,
        build_input_from_arrays,
        evaluate_segment,
        resolve_annualization,
    )

    # 配置 1h（AF=8760），索引实际 4h 间距（观测因子 2190）-> 必须判为不一致
    idx = pd.date_range("2024-01-01", periods=400, freq="4h", tz="UTC")
    r = pd.Series(0.0005, index=idx)
    eq = (1 + r).cumprod() * 10000.0
    inp = build_input_from_arrays(
        equity=eq, returns=r, starting_capital=10000.0, segment="IS_Train", timeframe="1h"
    )
    af = resolve_annualization("1h", idx)
    assert af.factor == 8760.0, "权威因子必须来自配置 timeframe"
    assert af.observed_factor == pytest.approx(2190.0), af.observed_factor
    assert af.agreement is False, "分歧必须被暴露，而不是被静默采用"

    ctx = EvaluationContext(
        timeframe="1h", symbol="X", data_version="D", configuration_version="C",
        code_version="K", phase=RESEARCH_PHASE,
    )
    seg = evaluate_segment(inp, ctx)
    assert any("ANNUALIZATION_MISMATCH" in w for w in seg["warnings"]), seg["warnings"]


# ======================================================================
# A34 —— 失败契约（退化输入走完整引擎）
# ======================================================================


def test_A34_metric_failure_contract_holds_on_degenerate_input():
    """零成交 + 零方差：失败必须 null + status + reason，且整体可严格序列化。"""
    from quantlab.evaluation import (
        PHASE1_METRICS,
        RESEARCH_PHASE,
        SUPPORTING_METRICS,
        EvaluationContext,
        build_input_from_arrays,
        evaluate_segment,
        schema,
    )

    idx = pd.date_range("2024-01-01", periods=200, freq="1h", tz="UTC")
    flat = pd.Series(10000.0, index=idx)
    r = flat.pct_change().fillna(0.0)
    inp = build_input_from_arrays(
        equity=flat, returns=r, starting_capital=10000.0, segment="IS_Train",
        timeframe="1h", trades=None,
    )
    ctx = EvaluationContext(
        timeframe="1h", symbol="X", data_version="D", configuration_version="C",
        code_version="K", phase=RESEARCH_PHASE,
    )
    seg = evaluate_segment(inp, ctx, PHASE1_METRICS + SUPPORTING_METRICS)

    problems: list[str] = []
    for name, m in seg["metrics"].items():
        problems += schema.validate_metric_result(name, m, f"$.{name}")
    assert problems == [], "\n".join(problems)

    failed = [n for n, m in seg["metrics"].items() if m["status"] not in ("COMPLETED", "WARNING")]
    assert failed, "零成交 + 零方差下不可能所有指标都算得出来"
    for n in failed:
        assert seg["metrics"][n]["value"] is None
        assert seg["metrics"][n]["reason"]
    assert seg["metrics"]["sharpe"]["reason"] == "ZERO_VOLATILITY"
    assert seg["metrics"]["win_rate"]["reason"] == "NO_TRADES"
    schema.dumps_strict(seg)  # allow_nan=False：任何非有限值都会在此炸掉


# ======================================================================
# A35 —— 元测试：静态自省占比上界
# ======================================================================


def test_A35_static_introspection_share_is_bounded():
    """验收层「读**模块源码文本**」的断言占比必须受限，且只能下降。

    分类口径（刻意写清楚，避免自我美化）
    ------------------------------------
    计入分子 = 该用例读取了 ``scripts/`` 下的 **Python 源码文本**
    （``getsource`` / ``read_bytes`` / 对 ``SCRIPTS``·``PKG`` 路径或 ``*.py`` 字面量的 ``read_text``）。

    **不计入**的情况：
      - 对产物/配置/数据做身份核对（哈希、存在性）——那是文件完整性证据；
      - 读取 CSV/JSON/TSV 产物内容（例如账本行）——那是行为结果，不是实现结构；
      - 本测试自身（元测试必须读测试源码才能度量，它不约束实现结构）。

    因此这里的百分比是「对**实现结构**下断言」的占比，而不是「出现过 read_text」的占比。
    """
    import ast

    def _reads_module_source(fn: ast.FunctionDef) -> bool:
        if fn.name == "test_A35_static_introspection_share_is_bounded":
            return False  # 元测试自身不计入（它度量别人，不约束实现）
        for node in ast.walk(fn):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                continue
            if node.func.attr in ("getsource", "read_bytes"):
                return True
            if node.func.attr != "read_text":
                continue
            # read_text：只有当目标表达式涉及 SCRIPTS/PKG 或 *.py 字面量时才算源码自省
            for sub in ast.walk(node):
                if isinstance(sub, ast.Name) and sub.id in ("SCRIPTS", "PKG"):
                    return True
                if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                    if sub.value.endswith(".py") or "scripts" in sub.value.replace("\\", "/"):
                        return True
        return False

    total = 0
    introspection: list[str] = []
    for path in sorted(ACCEPTANCE_DIR.glob("test_*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for fn in [
            n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")
        ]:
            total += 1
            if _reads_module_source(fn):
                introspection.append(f"{path.name}::{fn.name}")

    assert total >= 30, f"验收用例数量异常减少（{total}）"
    share = len(introspection) / total
    assert share <= 0.40, (
        f"模块源码自省型验收断言占比 {share:.0%}（{len(introspection)}/{total}）超过上限 40%：\n"
        + "\n".join(f"  - {n}" for n in introspection)
        + "\n请改写成行为断言，而不是放宽本阈值。"
    )
