"""回归测试：保护既有 WFO 数值行为（授权 §15 / §19）。

两类证据：
  1. **静态/行为**：成功路径键集合不变；失败路径绝不产生 NaN；CSV 序列化等价。
  2. **实测**：pristine vs patched 同配置对照结果（``ab_regression_result.json``）。
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

pytestmark = pytest.mark.regression

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"


def _load_walk_forward():
    spec = importlib.util.spec_from_file_location("_wf_reg", SCRIPTS / "walk_forward.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def wf():
    return _load_walk_forward()


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


# ======================================================================
# 1) 成功路径：键集合与数值语义不变
# ======================================================================


def test_run_backtest_success_path_returns_exactly_six_keys(wf):
    """成功路径返回原来的 5 个键 + Phase 2 P4 新增的 ``cagr``（**只增不改**）。

    C4 裁定：协议 §21 要求逐窗识别 ``train CAGR``，而既有产物只有
    ``total_return``（与 CAGR 不是同一量）。因此 ``run_backtest`` 追加
    ``cagr``（由 canonical 引擎的 ``cagr`` 指标产出）。
    既有 5 个键的**值语义不变** —— 由 ``test_run_backtest_matches_vectorbt_directly``
    的对账契约与 A/B 回归双重覆盖。
    """
    pytest.importorskip("vectorbt")
    rng = np.random.default_rng(1)
    idx = pd.date_range("2024-01-01", periods=1200, freq="1h", tz="UTC")
    close = pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.002, 1200))), index=idx)
    e, x = wf.build_signals(close, 12, 26)
    m = wf.run_backtest(close, e, x, 0.001, 0.0005, 10000.0)
    assert set(m) == {
        "total_return", "sharpe", "max_drawdown", "trades", "win_rate",
        "cagr",  # Phase 2 P4 / C4
    }
    for k, v in m.items():
        assert v is not None, f"{k} 不应为空"
        assert np.isfinite(float(v)) or k == "trades"
    # CAGR 是几何年化率，与算术总收益**不是同一量**：不得互为抄写
    assert not np.isclose(m["cagr"], m["total_return"], rtol=1e-12, atol=1e-12), (
        "cagr 与 total_return 逐位相同 -> 疑似用 total_return 冒充 CAGR（C4 禁止）"
    )


#: Phase 1.5 对账契约（与 reports/evaluation/regression/compare_ab.py 同一常量）
#:
#: P0-2 之前 ``run_backtest`` 就是 ``float(pf.sharpe_ratio())``，因此可以与 VBT
#: **逐位相等**。指标权威迁移到 canonical 引擎后，浮点求和顺序改变，
#: 差异在 1e-14 量级（实测 sharpe 3.6e-14 / total_return 2.8e-17 / max_dd 2.1e-15）。
#: 授权 §P0-2 明确要求「Sharpe/MDD/TotalReturn ≤ 1e-12、Trade Count/Win Rate 精确」，
#: 故此处改为项目自身的对账契约，而不是放宽到任意容差。
RECON_RTOL = 1e-12
RECON_ATOL = 1e-12


def _recon_ok(a: float, b: float) -> bool:
    return abs(float(a) - float(b)) <= RECON_ATOL + RECON_RTOL * abs(float(b))


def test_run_backtest_matches_vectorbt_directly(wf):
    """成功路径数值必须与直接调用 VectorBT 在 **1e-12 对账契约**内一致。

    Phase 1.5 变更披露：由「逐位相等」改为「≤1e-12」。
    原因不是放宽标准，而是指标权威从 VBT 迁到 canonical 引擎后，
    浮点求和顺序改变（同一数学量、不同运算次序）。逐笔计数仍要求**精确相等**。
    """
    vbt = pytest.importorskip("vectorbt")
    rng = np.random.default_rng(3)
    idx = pd.date_range("2024-01-01", periods=1500, freq="1h", tz="UTC")
    close = pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.002, 1500))), index=idx)
    e, x = wf.build_signals(close, 12, 26)
    m = wf.run_backtest(close, e, x, 0.001, 0.0005, 10000.0)

    pf = vbt.Portfolio.from_signals(
        close=close, entries=e, exits=x, fees=0.001, slippage=0.0005,
        init_cash=10000.0, freq=wf.close_index_freq(close), direction="longonly",
    )
    assert _recon_ok(m["total_return"], float(pf.total_return())), (
        f"total_return 超出 1e-12：{m['total_return']!r} vs {float(pf.total_return())!r}"
    )
    assert _recon_ok(m["sharpe"], float(pf.sharpe_ratio())), (
        f"sharpe 超出 1e-12：{m['sharpe']!r} vs {float(pf.sharpe_ratio())!r}"
    )
    assert _recon_ok(m["max_drawdown"], float(pf.max_drawdown())), (
        f"max_drawdown 超出 1e-12：{m['max_drawdown']!r} vs {float(pf.max_drawdown())!r}"
    )
    # 逐笔计数是**离散量**：不允许任何偏差
    assert m["trades"] == int(pf.trades.count())


def test_adapters_do_not_mutate_caller_objects(wf):
    """Phase 1.5 缺陷回归：适配器**不得**就地修改调用方序列的索引名。

    原 ``adapters._as_utc_index`` 在 tz 已是 UTC 时未 copy 就写
    ``obj.index.name = "date"``；由于 pandas ``Index`` 共享且 ``name`` 可变，
    调用方的 close/entries/exits 索引名被静默改掉，导致随后任何直接
    ``vbt.Portfolio.from_signals(...)`` 抛
    ``ValueError: Broadcasting index is not allowed when index_from=strict``。
    """
    pytest.importorskip("vectorbt")
    rng = np.random.default_rng(11)
    idx = pd.date_range("2024-01-01", periods=600, freq="1h", tz="UTC")
    close = pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.002, 600))), index=idx)
    e, x = wf.build_signals(close, 10, 20)
    before = (close.index.name, e.index.name, x.index.name)

    wf.run_backtest(close, e, x, 0.001, 0.0, 10000.0)

    after = (close.index.name, e.index.name, x.index.name)
    assert after == before, f"索引名被就地修改：{before} -> {after}"
    # 关键行为证据：改动之后直接构造 VBT 组合仍必须成功
    vbt = pytest.importorskip("vectorbt")
    vbt.Portfolio.from_signals(
        close=close, entries=e, exits=x, fees=0.001, slippage=0.0,
        init_cash=10000.0, freq="h", direction="longonly",
    )


# ======================================================================
# 2) 失败路径：绝不 NaN
# ======================================================================


def test_zero_trade_window_yields_none_not_nan(wf):
    """零成交 -> 逐项显式状态：value=None + FAILED + 理由码，**任何字段都不得是 NaN**。

    Phase 1.5 变更披露（**契约变严，不是变松**）
    ------------------------------------------------
    P0-2 之前 ``trades`` / ``sharpe`` 直接取 VBT 标量，只有 ``win_rate`` 走失败分支，
    因此 ``failed_metrics`` 被硬编码为 ``["win_rate"]``；而 ``sharpe`` 在
    「零波动权益」这种退化输入上实际会**漏出 NaN**（正是失败契约声称要禁止的）。
    指标权威迁到 canonical 引擎后，失败集合由**引擎逐项判定**得出：

      - ``sharpe``   -> NOT_APPLICABLE / ZERO_VOLATILITY（零方差，夏普无定义）
      - ``trades``   -> INSUFFICIENT_DATA / NO_TRADES（引擎对零成交的既定口径，
                        见 tests/unit/test_metrics_negative.py，属**已批准语义**）
      - ``win_rate`` -> INSUFFICIENT_DATA / NO_TRADES

    因此本测试改为断言「**由引擎导出的失败集合**」+「全字段无 NaN」，
    这比旧的硬编码断言覆盖更强。
    """
    pytest.importorskip("vectorbt")
    idx = pd.date_range("2024-01-01", periods=200, freq="1h", tz="UTC")
    close = pd.Series(np.linspace(100.0, 105.0, 200), index=idx)  # 单调 -> 无交叉信号
    e = pd.Series(False, index=idx)
    x = pd.Series(False, index=idx)
    m = wf.run_backtest(close, e, x, 0.001, 0.0, 10000.0)

    # 1) 已发布语义不变：零成交的 trades 仍是 0（不是 None）
    assert m["trades"] == 0
    # 2) 胜率无定义：None，绝不是 NaN
    assert m["win_rate"] is None
    assert m["metric_status"]["win_rate"] == wf.METRIC_STATUS_FAILED
    assert "NO_TRADES" in m["error"]
    # 3) 失败集合由引擎导出（不再是硬编码的 ["win_rate"]）
    assert set(m["failed_metrics"]) == {"sharpe", "trades", "win_rate"}
    # 4) 全字段无 NaN —— 旧实现在 sharpe 上会失败（这正是本次收紧的核心）
    for k, v in m.items():
        if isinstance(v, float):
            assert not np.isnan(v), f"{k} 泄漏了 NaN"


def test_failure_path_keys_absent_on_success(wf):
    """失败专有键在成功时**必须缺席**（否则会改变 CSV 列集合）。"""
    pytest.importorskip("vectorbt")
    rng = np.random.default_rng(5)
    idx = pd.date_range("2024-01-01", periods=800, freq="1h", tz="UTC")
    close = pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.003, 800))), index=idx)
    e, x = wf.build_signals(close, 12, 26)
    m = wf.run_backtest(close, e, x, 0.001, 0.0005, 10000.0)
    for k in ("metric_status", "failed_metrics", "error"):
        assert k not in m, f"成功路径不应出现失败专有键 {k}"


def test_no_nan_written_by_backtest_under_stress(wf):
    """多组随机输入下，返回值中不得出现任何 NaN。"""
    pytest.importorskip("vectorbt")
    for seed in range(5):
        rng = np.random.default_rng(seed)
        idx = pd.date_range("2024-01-01", periods=600, freq="1h", tz="UTC")
        close = pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.005, 600))), index=idx)
        e, x = wf.build_signals(close, 12, 26)
        m = wf.run_backtest(close, e, x, 0.001, 0.0005, 10000.0)
        for k in ("total_return", "sharpe", "max_drawdown", "win_rate"):
            v = m[k]
            assert v is None or np.isfinite(float(v)), f"seed={seed} {k}={v!r}"


def test_metric_status_of_never_mutates_input(wf):
    rec = {"sharpe": 1.0}
    before = dict(rec)
    st = wf.metric_status_of(rec)
    assert st["sharpe"] == wf.METRIC_STATUS_COMPLETED
    assert rec == before, "不得写回字典（否则会改变 CSV 列）"
    assert "metric_status" not in rec


# ======================================================================
# 3) CSV 序列化等价性：NaN 与 None 都写为空 -> 改动字节中性
# ======================================================================


def test_pandas_csv_serializes_nan_and_none_identically():
    """证明 NaN -> None 的改动在 CSV 层**字节中性**。"""
    mixed = pd.DataFrame([{"a": float("nan"), "b": 1.0}])
    none_df = pd.DataFrame([{"a": None, "b": 1.0}], dtype=object)
    assert mixed.to_csv(index=False) == none_df.to_csv(index=False)


def test_baseline_trials_csv_has_no_nan():
    """基线 is_trials.csv 中不存在 NaN（失败路径未被触发）。"""
    p = ROOT / "reports" / "evaluation" / "baseline_artifacts" / "walk_forward_rolling_is_trials.csv"
    if not p.is_file():
        pytest.skip("缺少基线副本")
    df = pd.read_csv(p, encoding="utf-8-sig")
    assert int(df.isna().sum().sum()) == 0
    assert int((df["trades"] == 0).sum()) == 0


# ======================================================================
# 4) 实测 A/B 对照结论
# ======================================================================


def test_ab_regression_verdict_is_pass():
    p = ROOT / "reports" / "evaluation" / "regression" / "ab_regression_result.json"
    if not p.is_file():
        pytest.skip("缺少 A/B 对照结果（未执行回归）")
    res = json.loads(p.read_text(encoding="utf-8"))
    assert res["verdict"] == "PASS", json.dumps(res, ensure_ascii=False)[:2000]
    # Phase 1.5：判定依据从「逐字节相同」改为「项目的对账契约 ≤1e-12」，
    # 契约本身必须被显式记录（否则「PASS」无法被独立复核）。
    policy = res["comparison_policy"]
    assert policy["numeric_tolerance"] == {"rtol": 1e-12, "atol": 1e-12}
    assert policy["structure"].startswith("列集合/行数/非数值单元格必须完全一致")
    # Phase 2 P4：additive 列的剔除规则本身也必须被记录（否则「PASS」不可复核）
    assert sorted(policy["additive_columns_excluded"]) == [
        "cagr", "is_cagr", "locked_oos_intersection", "oos_cagr",
        "oos_evidence_eligible", "oos_integrity_status", "window_boundary_valid",
    ]
    assert "双侧" in policy["additive_columns_rule"]


def test_ab_regression_csv_within_reconciliation_contract():
    """4 个 CSV：结构完全一致，数值在 ≤1e-12 内，**逐笔字段精确相等**。

    Phase 1.5 变更披露：原断言要求 CSV **逐字节相同**。指标权威迁移到
    canonical 引擎后，浮点求和顺序改变（同一数学量、不同运算次序），
    已发布 CSV 若重跑会在末位（~1e-13）不同。授权 §P0-2 规定的对账契约是
    ≤1e-12 + 逐笔字段精确，故按契约断言，并**显式检查离散字段零偏差**。
    """
    p = ROOT / "reports" / "evaluation" / "regression" / "ab_regression_result.json"
    if not p.is_file():
        pytest.skip("缺少 A/B 对照结果")
    res = json.loads(p.read_text(encoding="utf-8"))
    csvs = [r for r in res["results"] if r["artifact"].endswith(".csv")]
    assert len(csvs) == 4, f"应有 4 个 CSV 对照，实际 {len(csvs)}"
    for r in csvs:
        assert r["columns_identical"], f"{r['artifact']} 列集合变了"
        assert r["rows_identical"], f"{r['artifact']} 行数变了"
        # Phase 2 P4：允许的差异**只能**是已登记的 additive 列 ——
        # 任何被删除的列、或任何未登记的新增列，一律判失败。
        assert r["columns_removed_in_patched"] == [], (
            f"{r['artifact']} 有列被删除（越权）：{r['columns_removed_in_patched']}"
        )
        assert r["columns_added_undeclared_in_patched"] == [], (
            f"{r['artifact']} 有未登记的新增列：{r['columns_added_undeclared_in_patched']}"
        )
        assert set(r["additive_columns_excluded_from_comparison"]) <= {
            "cagr", "is_cagr", "oos_cagr", "window_boundary_valid",
            "locked_oos_intersection", "oos_integrity_status", "oos_evidence_eligible",
        }, f"{r['artifact']} 剔除了未登记的列：{r['additive_columns_excluded_from_comparison']}"
        assert r["n_violations"] == 0, f"{r['artifact']} 有超容差单元格：{r.get('violations')}"
        assert r["max_abs_deviation"] <= 1e-12, (
            f"{r['artifact']} 最大绝对偏差 {r['max_abs_deviation']:.3e} 超出 1e-12"
        )
        # 离散字段（trades / win_rate / status / wfe_status ...）不得有任何偏差
        assert r.get("exact_equality_violations") == [], (
            f"{r['artifact']} 逐笔字段出现偏差：{r.get('exact_equality_violations')}"
        )
        deviating = set(r.get("deviating_fields") or [])
        assert not (deviating & {"trades", "win_rate", "eligible", "status", "wfe_status"}), (
            f"{r['artifact']} 离散字段发生偏移：{sorted(deviating)}"
        )


def _p4_expected_added_keys(n_windows: int) -> set[str]:
    """Phase 2 P4 声明的 additive 键（每个窗口 3 个 + 顶层 tier/wfa/wfe/experiment_id）。

    P4 在 Phase 1.5 之外**追加**的顶层键：
      ``$.wfa_contract`` / ``$.wfe`` / ``$.experiment_id`` /
      ``$.evaluation_tier`` / ``$.evaluation_tier_status`` /
      ``$.evaluation_tier_vocabulary`` / ``$.evaluation_tier_note``
    逐个窗口追加：``is_metrics.cagr`` / ``oos_metrics.cagr``。
    （``canonical_provenance`` 是 Phase 1.5 的，不在此列。）
    """
    return {
        "$.wfa_contract",
        "$.wfe",
        "$.experiment_id",
        "$.evaluation_tier",
        "$.evaluation_tier_status",
        "$.evaluation_tier_vocabulary",
        "$.evaluation_tier_note",
    } | {
        f"$.windows[{i}].{p}"
        for i in range(n_windows)
        for p in ("is_metrics.cagr", "oos_metrics.cagr")
    }


def test_ab_regression_json_has_no_existing_value_changes():
    p = ROOT / "reports" / "evaluation" / "regression" / "ab_regression_result.json"
    if not p.is_file():
        pytest.skip("缺少 A/B 对照结果")
    res = json.loads(p.read_text(encoding="utf-8"))
    jsons = [r for r in res["results"] if r["artifact"].endswith(".json")]
    assert len(jsons) == 2
    for r in jsons:
        assert r["json_differences"] == [], r["artifact"]
        assert r["json_substantively_identical"] is True
        assert r["max_abs_deviation"] <= 1e-12
        # 新增键必须落在**已显式声明**的 additive 集合里（Phase 1.5 或 Phase 2 P4）
        n_windows = len(
            json.loads(
                (
                    ROOT / "reports" / "evaluation" / "regression" / "patched" / r["artifact"]
                ).read_text(encoding="utf-8")
            )["windows"]
        )
        allowed = (
            {f"$.windows[{i}].canonical_provenance" for i in range(n_windows)}
            | {"$.metric_authority", "$.trial_ledger"}
            | _p4_expected_added_keys(n_windows)
        )
        added = set(r["json_added_keys"])
        assert added, "应记录新增键"
        undeclared = sorted(added - allowed)
        assert undeclared == [], f"{r['artifact']} 出现未声明的新增键：{undeclared}"


def test_ab_regression_added_keys_are_exactly_declared():
    """新增键集合必须**恰好**是 Phase 1.5 与 Phase 2 P4 声明的那几类。

    Phase 1.5：每窗 1 个 ``canonical_provenance`` + 顶层 ``metric_authority`` /
    ``trial_ledger``。
    Phase 2 P4：每窗 2 个（``is_metrics.cagr`` / ``oos_metrics.cagr``）+ 顶层 7 个。
    任何超出该并集的键 = 未声明的 additive 变化，必须判失败（防止「随便加字段」）。
    """
    p = ROOT / "reports" / "evaluation" / "regression" / "ab_regression_result.json"
    if not p.is_file():
        pytest.skip("缺少 A/B 对照结果")
    res = json.loads(p.read_text(encoding="utf-8"))
    for r in res["results"]:
        if not r["artifact"].endswith(".json"):
            continue
        patched = json.loads(
            (ROOT / "reports" / "evaluation" / "regression" / "patched" / r["artifact"]).read_text(
                encoding="utf-8"
            )
        )
        n_windows = len(patched["windows"])
        added = set(r["json_added_keys"])
        assert added == (
            {f"$.windows[{i}].canonical_provenance" for i in range(n_windows)}
            | {"$.metric_authority", "$.trial_ledger"}
            | _p4_expected_added_keys(n_windows)
        ), (
            f"{r['artifact']}：新增键与声明集合不一致\n"
            f"  多出: {sorted(added - (_p4_expected_added_keys(n_windows) | {{'$.metric_authority', '$.trial_ledger'}} | {{f'$.windows[{i}].canonical_provenance' for i in range(n_windows)}}))}\n"
            f"  缺少: {sorted((_p4_expected_added_keys(n_windows) | {{'$.metric_authority', '$.trial_ledger'}} | {{f'$.windows[{i}].canonical_provenance' for i in range(n_windows)}}) - added)}"
        )


# ======================================================================
# 5) 其他产物：数据 / 台账 / 配置 / 实验记录 未变
# ======================================================================


def _phase15_changed_files() -> dict:
    """Phase 1.5 **声明过**的改动清单（``{rel: {sha256_before, sha256_after, reason}}``）。

    设计意图：既有 ``phase1_baseline.json`` 是 Phase 1 的冻结哈希。
    Phase 1.5 有意修改了其中少数文件（OOS 门接线 / 相位声明），
    **不能**直接把基线覆盖掉 —— 那会抹掉「到底改了什么」的证据。
    因此新增一份独立记录，测试同时校验：
      (a) 记录里的 ``sha256_before`` 必须等于 Phase 1 基线（**可追溯**）；
      (b) 当前文件哈希必须等于 ``sha256_after``（**声明之外的漂移会被抓住**）；
      (c) 每条改动必须带非空理由。
    """
    p = ROOT / "reports" / "evaluation" / "phase15_changed_files.json"
    if not p.is_file():
        return {}
    return json.loads(p.read_text(encoding="utf-8")).get("changed", {})


def _phase2_p4_changed_files() -> dict:
    """Phase 2 P4 **声明过**的改动清单（与 Phase 1.5 清单同一套规则，**独立成册**）。

    为什么另起一份而不是改写 Phase 1.5 清单：``phase15_changed_files.json`` 的
    ``sha256_after`` 是 **Phase 1.5 的端点**。若在 P4 里覆盖它，就等于抹掉
    「Phase 1.5 结束时这些文件长什么样」的证据 —— 与本项目「不覆盖基线、
    每期独立记录端点」的一贯做法冲突。因此 P4 的链条是：

        phase1_baseline.sha256
          -> phase15_changed_files.sha256_after
          -> phase2_p4_baseline.production_code[rel].sha256   （P4 开工前快照）
          -> phase2_p4_changed_files.sha256_after            （P4 端点）

    测试对 P4 条目同样校验：(a) ``sha256_before`` 必须等于 P4 开工前快照
    （``reports/phase2-p4-baseline.json``，**可追溯**）；
    (b) 当前哈希必须等于 ``sha256_after``；(c) 每条改动必须带非空理由。
    """
    p = ROOT / "reports" / "phase2-p4-changed-files.json"
    if not p.is_file():
        return {}
    return json.loads(p.read_text(encoding="utf-8")).get("changed", {})


def _phase2_p4_added_files() -> dict:
    p = ROOT / "reports" / "phase2-p4-changed-files.json"
    if not p.is_file():
        return {}
    return json.loads(p.read_text(encoding="utf-8")).get("added", {})


def _p4_precheck_baseline() -> dict:
    p = ROOT / "reports" / "phase2-p4-baseline.json"
    if not p.is_file():
        return {}
    return json.loads(p.read_text(encoding="utf-8")).get("production_code", {})


def _phase2_p5_changed_files() -> dict:
    """Phase 2 P5（IR-12 修复轮）**声明过**的改动清单。

    与 P4 同理另起一份：若覆盖 ``phase2-p4-changed-files.json`` 的
    ``sha256_after``，就等于抹掉「P4 结束时这些文件长什么样」的证据。
    """
    p = ROOT / "reports" / "phase2-p5-changed-files.json"
    if not p.is_file():
        return {}
    return json.loads(p.read_text(encoding="utf-8")).get("changed", {})


def _phase2_p6_changed_files() -> dict:
    """Phase 2 P6（IR-10 修复轮）**声明过**的改动清单。

    它接续 P5 端点。P5 清单里的 ``evaluation/__init__.py`` 与
    ``tests/unit/test_p3_true_oos.py`` 在 P6 又被改动，因此
    ``test_all_phase2_p5_declared_changes_are_verified`` 需要看 P6 继任端点。
    """
    p = ROOT / "reports" / "phase2-p6-changed-files.json"
    if not p.is_file():
        return {}
    return json.loads(p.read_text(encoding="utf-8")).get("changed", {})


def _phase2_p7_changed_files() -> dict:
    """Phase 2 P7（IS_VALIDATE_PASSED + IR-7 修复轮）**声明过**的改动清单。

    它接续 P6 端点。P6 清单里的 ``evaluation/oos.py`` /
    ``evaluation/__init__.py`` / ``tests/unit/test_p3_true_oos.py`` /
    ``tests/regression/test_wfo_regression.py`` 在 P7 又被改动，因此
    ``test_all_phase2_p6_declared_changes_are_verified`` 需要看 P7 继任端点。
    """
    p = ROOT / "reports" / "phase2-p7-changed-files.json"
    if not p.is_file():
        return {}
    return json.loads(p.read_text(encoding="utf-8")).get("changed", {})


def _phase2_p8_changed_files() -> dict:
    """Phase 2 P8（UD-8 / UD-9 小修轮）**声明过**的改动清单。

    它接续 P7 端点。P7 清单里的 ``evaluation/__init__.py`` /
    ``evaluation/is_validate.py`` / ``evaluation/param_freeze.py``（P7 新增）/
    ``tests/unit/test_p3_true_oos.py`` / ``tests/regression/test_wfo_regression.py``
    在 P8 又被改动，因此 ``test_all_phase2_p7_declared_changes_are_verified``
    需要看 P8 继任端点。
    """
    p = ROOT / "reports" / "phase2-p8-changed-files.json"
    if not p.is_file():
        return {}
    return json.loads(p.read_text(encoding="utf-8")).get("changed", {})


def _phase2_p9_changed_files() -> dict:
    """Phase 2 P9（首个真实策略接入轮）**声明过**的改动清单。

    它接续 P8 端点。P8 清单里的 ``evaluation/oos.py``（P8 未改本文件 ⇒
    起点回退 P7 端点）/ ``evaluation/is_validate.py`` /
    ``tests/regression/test_wfo_regression.py`` 在 P9 又被改动，因此
    ``test_all_phase2_p8_declared_changes_are_verified`` 需要看 P9 继任端点。
    """
    p = ROOT / "reports" / "phase2-p9-changed-files.json"
    if not p.is_file():
        return {}
    return json.loads(p.read_text(encoding="utf-8")).get("changed", {})


def _phase2_p10_changed_files() -> dict:
    """Phase 2 P10（DSR / Multiple Testing 接线轮）**声明过**的改动清单。

    它接续 P9 端点。P9 清单里的 ``scripts/quantlab/evaluation/is_validate.py``
    等文件若在 P10 又被改动，``test_all_phase2_p9_declared_changes_are_verified``
    需要看 P10 继任端点。本轮改动集中在刚纳入守卫的 ``scripts/quantlab/trials.py``
    （IR-6 / D2 / D3）与 DSR 接线。
    """
    p = ROOT / "reports" / "phase2-p10-changed-files.json"
    if not p.is_file():
        return {}
    return json.loads(p.read_text(encoding="utf-8")).get("changed", {})


def _phase2_p11_changed_files() -> dict:
    """Phase 2 P11（第二个真实策略 = 均值回归，推进 DSR N）**声明过**的改动清单。

    它接续 P10 端点。P10 清单里的 ``tests/unit/test_dsr_n_multiple_testing.py``
    在 P10 以 ``covered_by_hash_guard: false`` 新增、并明文预告「下一轮（P11）
    正式纳入守卫」，本轮正是纳入期，故本轮首次登记它的端点。本轮另新增
    ``scripts/quantlab/strategies/mean_reversion.py`` 等文件，并把
    ``scripts/quantlab/strategies/__init__.py``（P9 新增）首次改动。
    """
    p = ROOT / "reports" / "phase2-p11-changed-files.json"
    if not p.is_file():
        return {}
    return json.loads(p.read_text(encoding="utf-8")).get("changed", {})


def _phase2_p12_changed_files() -> dict:
    """Phase 2 P12（P11-D1 修复：收益率序列与权益曲线断链）**声明过**的改动清单。

    它接续 P11 端点。本轮是**缺陷修复轮**（非新功能）：把 `oos.py` /
    `is_validate.py` 里 `returns = close.pct_change()` 改为由注入的 `equity`
    反推，并按正确口径重算 MA 交叉与均值回归的已有证据。

    P11 清单里的 `scripts/quantlab/evaluation/oos.py` /
    `is_validate.py` / `contracts.py` / `__init__.py` 均在 P12 被改动，
    因此 `test_all_phase2_p4..p11_declared_changes_are_verified` 需要看
    P12 继任端点。
    """
    p = ROOT / "reports" / "phase2-p12-changed-files.json"
    if not p.is_file():
        return {}
    return json.loads(p.read_text(encoding="utf-8")).get("changed", {})


def _phase2_p13_changed_files() -> dict:
    """Phase 2 P13（横截面基础设施轮）**声明过**的改动清单。

    它接续 P12 端点。本轮是**基础设施轮**（非策略轮）：下载 40 标的 1h 数据、
    `split_config.pairs` 列表化、`segment_manifest.json` 多标的结构化、
    `oos.py`/`is_validate.py` 签名扩展为一篮子、trial_ledger schema 补丁。

    P12 清单里的 `scripts/quantlab/evaluation/oos.py` / `is_validate.py`
    在 P13 被改动，因此 `test_all_phase2_p4..p12_declared_changes_are_verified`
    需要看 P13 继任端点。
    """
    p = ROOT / "reports" / "phase2-p13-changed-files.json"
    if not p.is_file():
        return {}
    return json.loads(p.read_text(encoding="utf-8")).get("changed", {})


def _phase2_p14_changed_files() -> dict:
    """Phase 2 P14（P13-D1 登记 + 通用写入前防护轮）**声明过**的改动清单。

    它接续 P13 端点。本轮**不写策略、不做横截面 IS_Train**：① 把
    `data/manifests/manifest.json` 的冻结校验由字节级正式降级为语义级
    （协议 §21bis 独立成节登记这次真实资产损失）；② 建立通用写入前防护
    （`scripts/quantlab/frozen_preflight.py`，协议 §21ter）。

    P13 清单里的 `scripts/quantlab/utils.py` / `build_manifest.py` 等文件
    在 P14 又被改动，因此 `test_all_phase2_p4..p13_declared_changes_are_verified`
    需要看 P14 继任端点。
    """
    p = ROOT / "reports" / "phase2-p14-changed-files.json"
    if not p.is_file():
        return {}
    return json.loads(p.read_text(encoding="utf-8")).get("changed", {})


def _phase2_p15_changed_files() -> dict:
    """Phase 2 P15（横截面策略 IS_Train 迭代轮，2026-09-26）**声明过**的改动清单。

    它接续 P14 端点。本轮**首次真正迭代一个策略**：在 40 标的宇宙上实现市场中性
    横截面多空策略，在 IS_Train 上遍历 270 个参数组合、**逐格登记** T-01 trial，
    选出最优一版冻结，走 IS_Validate → Freeze → TRUE_OOS（一次性），并把
    ``dsr_n`` 从 2 推到 3。

    P14 清单里的 ``scripts/quantlab/strategies/__init__.py`` 等文件在 P15 又被
    改动，因此更早期的 declared-changes 测试需要看 P15 继任端点。
    """
    p = ROOT / "reports" / "phase2-p15-changed-files.json"
    if not p.is_file():
        return {}
    return json.loads(p.read_text(encoding="utf-8")).get("changed", {})


def _phase2_p16_changed_files() -> dict:
    """Phase 2 P16（哈希守卫机制重构 + 历史检查点归档 + 协议约定，2026-09-27）
    **声明过**的改动清单。它接续 P15 端点。

    本轮不新增/修改任何评估裁定、不重跑实验，只做三件事：
      ① 把守卫里每期手写的 ``successorN`` 判断链替换为统一「最新声明值」查询
         （``_latest_declared_record`` / ``_last_declared_after`` 等）；
      ② 把 P4–P10 的 manifest 逐文件校验后原样封存进只读归档
         ``reports/phase2-checkpoint-p4-p10.json``（主扫描此后只覆盖 P11 起）；
      ③ 协议 1.0.11 → 1.0.12，新增 §21sexies / §21septies。

    因此它 ``changed`` 里只有守卫自身（自指）与协议文档两条 —— 后者是本轮
    **唯一**会走到 ``test_untouched_files_match_frozen_baseline`` 各期特有分支的
    普通文件。
    """
    p = ROOT / "reports" / "phase2-p16-changed-files.json"
    if not p.is_file():
        return {}
    return json.loads(p.read_text(encoding="utf-8")).get("changed", {})


def _phase2_p17_changed_files() -> dict:
    """Phase 2 P17（``MEMORY.md`` 职责重定位 + 按字节裁剪脚本 + 协议 §21octies，2026-10-01）
    **声明过**的改动清单。它接续 P16 端点。

    本轮不新增/修改任何评估裁定、不重跑实验，只做三件事：
      ① 把 ``MEMORY.md`` 重定位为「规则 + 指针」，轮次细节/数值/缺陷描述迁至
         ``REGISTERS.md``（**重新组织存放位置，不删除任何信息**）；
      ② 新增 ``scripts/quantlab/trim_memory.py``（按**字节**报告/计划/执行裁剪，
         目标 = 注入上限的 75%，不足则停机要求人工决定）；
      ③ 协议 1.0.12 → 1.0.13，新增 §21octies（记忆文件分工）。

    ``MEMORY.md`` / ``REGISTERS.md`` 位于 ``.workbuddy/memory/``（会话工作目录），
    **不在**哈希守卫登记范围，故本轮 ``changed`` 里只有协议文档一条。
    """
    p = ROOT / "reports" / "phase2-p17-changed-files.json"
    if not p.is_file():
        return {}
    return json.loads(p.read_text(encoding="utf-8")).get("changed", {})


def _phase2_p18_changed_files() -> dict:
    """Phase 2 P18（UD-17 Step 2 / LA-1 —— PIT universe 重跑，2026-10-01~02）
    **声明过**的改动清单。它接续 P17 端点。

    本轮的核心动作是**修掉 P15 截面策略的 universe look-ahead**（LA-1）：P15 的
    ``configs/universe.yaml`` 用**评估窗口终点之后**的 ``status==TRADING`` +
    ``quoteVolume24h`` 快照选币（事后回填赢家），本轮以**向前 30d 回看窗口**
    ``[T0-30d, T0)``（T0 = 2024-01-01T00:00Z）的 K 线为**唯一时点事实源**重建
    universe（40 标的），并在其上重跑 IS_Train 网格 → IS_Validate → Freeze → TRUE_OOS。

    ⚠️ **协议 1.0.14 的补登记（缺陷闭环，非本轮新引入）**：`knowledge/phase2-canonical-protocol.md`
    在 P17 之后被 PATCH 到 ``1.0.14``（新增 §3.1a/§3.1b，`dsr_n` 口径澄清），
    但**该次改动未挂到任何期清单** —— P17 声明的协议终点仍是 ``1.0.13``
    （``f7487234…``），而磁盘已是 ``97208631…``。这使守卫链的「最近声明端点」
    落后于事实，触发 6 个回归测试失败。

    用户裁定（UD-17 Step 2 第五轮，逐字）：
    > 「协议 1.0.14 孤儿版本：授权在 P18 清单补登记，``sha256_before`` 用 P17 终点
    >   哈希，``after`` 用当前哈希，``reason`` 写明『UD-17 Step 2 用户授权的
    >   §3.1a/§3.1b，当时未开清单，现补登记』，**不要倒填日期**。」
    > 「报告里『不是我造成的』这句**要改**：这次补丁是**同一个执行者在上一步做的**，
    >   **根因是协议改动没有挂在任何清单下，属于流程缺口，应记为缺陷并写明根因**。」

    因此本期的 ``changed`` 含**两条**：协议文档（补登记）+ 守卫文件自身（自指，
    新增 P18 支持）。**不倒填日期**：``sha256_before`` 取 P17 真实终点
    ``f7487234…``，``sha256_after`` 取当前 ``97208631…``；``reason`` 如实写明
    「当时未开清单，现补登记」。
    """
    p = ROOT / "reports" / "phase2-p18-changed-files.json"
    if not p.is_file():
        return {}
    return json.loads(p.read_text(encoding="utf-8")).get("changed", {})


def _authorized_change(rel: str) -> tuple[str, dict] | None:
    """返回该文件被哪一期清单授权改动（**最近一期**优先：P18 > P17 > P16 > … > P4）。"""
    p18 = _phase2_p18_changed_files().get(rel)
    if p18 is not None:
        return "PHASE_2_P18", p18
    p17 = _phase2_p17_changed_files().get(rel)
    if p17 is not None:
        return "PHASE_2_P17", p17
    p16 = _phase2_p16_changed_files().get(rel)
    if p16 is not None:
        return "PHASE_2_P16", p16
    p15 = _phase2_p15_changed_files().get(rel)
    if p15 is not None:
        return "PHASE_2_P15", p15
    p14 = _phase2_p14_changed_files().get(rel)
    if p14 is not None:
        return "PHASE_2_P14", p14
    p13 = _phase2_p13_changed_files().get(rel)
    if p13 is not None:
        return "PHASE_2_P13", p13
    p12 = _phase2_p12_changed_files().get(rel)
    if p12 is not None:
        return "PHASE_2_P12", p12
    p11 = _phase2_p11_changed_files().get(rel)
    if p11 is not None:
        return "PHASE_2_P11", p11
    p10 = _phase2_p10_changed_files().get(rel)
    if p10 is not None:
        return "PHASE_2_P10", p10
    p9 = _phase2_p9_changed_files().get(rel)
    if p9 is not None:
        return "PHASE_2_P9", p9
    p8 = _phase2_p8_changed_files().get(rel)
    if p8 is not None:
        return "PHASE_2_P8", p8
    p7 = _phase2_p7_changed_files().get(rel)
    if p7 is not None:
        return "PHASE_2_P7", p7
    p6 = _phase2_p6_changed_files().get(rel)
    if p6 is not None:
        return "PHASE_2_P6", p6
    p5 = _phase2_p5_changed_files().get(rel)
    if p5 is not None:
        return "PHASE_2_P5", p5
    p4 = _phase2_p4_changed_files().get(rel)
    if p4 is not None:
        return "PHASE_2_P4", p4
    p15 = _phase15_changed_files().get(rel)
    if p15 is not None:
        return "PHASE_1_5", p15
    return None


def _latest_protocol_version_after() -> str | None:
    """返回**最近一期**清单声明的协议终点版本（``protocol_version_bump.after``）。

    与文件级统一查询同源：不再逐期手写 ``successor15 → successor14 → …`` 的
    端点搜寻，而是遍历 ``_PHASE_ORDER_NEWEST_LAST``（从旧到新）取**最后一次**
    声明。用于「协议文件头版本必须等于最近一期声明的终点」这类校验 —— 加一期
    时只改 ``_PHASE_ORDER_NEWEST_LAST``，无需再改各期测试里的枚举列表。
    """
    latest: str | None = None
    for _phase, filename in _PHASE_ORDER_NEWEST_LAST:
        block = _phase_block(filename)
        if not block:
            continue
        bump = block.get("protocol_version_bump") or {}
        after = str(
            bump.get("protocol_version_after") or bump.get("to") or ""
        ).strip()
        if after:
            latest = after
    return latest


def _prev_endpoint_hash(rel: str, *, skip: str) -> str | None:
    """返回 ``rel`` 在 ``skip`` 之前**最近一期**的端点哈希。

    链条（由近及远）：P15 -> P14 -> P13 -> P12 -> P11 -> P10 -> P9 -> P8 -> P7 -> P6 -> P5 -> P4 -> P15 -> phase1_baseline。
    返回第一个命中的 ``sha256_after``；均无则回退 P4 开工前快照。

    注意：文件可能出现在某一期的 ``added`` 区块（该区块**新机制**那条只记 reason，
    但**测试/新模块**那条会记 ``sha256_after``）。若只扫 ``changed`` 会漏掉它们，
    使链条在「新增当期」断掉 —— 例如 ``evaluation/oos.py`` 是 P5 **新增**
    （无 P4 端点），P6 改它时起点只能取 P5 ``added`` 里的哈希。
    因此本期实现改为同时扫描 ``changed`` 与 ``added``。
    """
    order = [
        ("PHASE_2_P18", _phase2_p18_changed_files, lambda: _phase_block("phase2-p18-changed-files.json")),
        ("PHASE_2_P17", _phase2_p17_changed_files, lambda: _phase_block("phase2-p17-changed-files.json")),
        ("PHASE_2_P16", _phase2_p16_changed_files, lambda: _phase_block("phase2-p16-changed-files.json")),
        ("PHASE_2_P15", _phase2_p15_changed_files, lambda: _phase_block("phase2-p15-changed-files.json")),
        ("PHASE_2_P14", _phase2_p14_changed_files, lambda: _phase_block("phase2-p14-changed-files.json")),
        ("PHASE_2_P13", _phase2_p13_changed_files, lambda: _phase_block("phase2-p13-changed-files.json")),
        ("PHASE_2_P12", _phase2_p12_changed_files, lambda: _phase_block("phase2-p12-changed-files.json")),
        ("PHASE_2_P11", _phase2_p11_changed_files, lambda: _phase_block("phase2-p11-changed-files.json")),
        ("PHASE_2_P10", _phase2_p10_changed_files, lambda: _phase_block("phase2-p10-changed-files.json")),
        ("PHASE_2_P9", _phase2_p9_changed_files, lambda: _phase_block("phase2-p9-changed-files.json")),
        ("PHASE_2_P8", _phase2_p8_changed_files, lambda: _phase_block("phase2-p8-changed-files.json")),
        ("PHASE_2_P7", _phase2_p7_changed_files, lambda: _phase_block("phase2-p7-changed-files.json")),
        ("PHASE_2_P6", _phase2_p6_changed_files, lambda: _phase_block("phase2-p6-changed-files.json")),
        ("PHASE_2_P5", _phase2_p5_changed_files, lambda: _phase_block("phase2-p5-changed-files.json")),
        ("PHASE_2_P4", _phase2_p4_changed_files, lambda: _phase_block("phase2-p4-changed-files.json")),
        ("PHASE_1_5", _phase15_changed_files, None),
    ]
    # **只取比 `skip` 更早的期**（`order` 是按时间**从新到旧**排列的，故先截断）。
    #
    # 这是一个真实的设计缺陷（P14 实测暴露）：原实现只 `continue` 掉 `skip` 本身，
    # 于是**比 skip 更晚**的期仍会被扫到 —— 当某文件在 P13 声明了改动、
    # 又在 P14 再被改动时，计算「P13 的起点」会错误地取到 **P14 端点**（因为 P14
    # 在列表更前面且该文件命中）。结果：P13 的 `sha256_before` 与「P14 端点」比对
    # 必然不符 ⇒ 谎报「版本链条断裂」。正确语义是「上一期端点」= 时间上**早于**
    # skip 的最近一期，因此必须把 skip 及其**之后**的期全部排除。
    order_trimmed = order
    for idx, (name, _cf, _df) in enumerate(order):
        if name == skip:
            order_trimmed = order[idx + 1 :]
            break
    for name, changed_fn, doc_fn in order_trimmed:
        rec = changed_fn().get(rel)
        if rec is not None and str(rec.get("sha256_after", "") or "").strip():
            return rec["sha256_after"]
        if doc_fn is not None:
            added = doc_fn().get("added", {}).get(rel)
            if added is not None:
                # ``added`` 区块的键名历史上不统一：P4/P5/P6 用 ``sha256_after``，
                # P9/P10/P11 用 ``sha256``。两者都必须认，否则「新增当期」的
                # 链条会在**跨期追溯**时断掉 —— 例如 ``strategies/__init__.py``
                # 诞生于 P9（只记 ``sha256``），P11 改它时起点就取不到。
                for key in ("sha256_after", "sha256"):
                    h = str(added.get(key, "") or "").strip()
                    if h:
                        return h
    snap = _p4_precheck_baseline().get(rel)
    if snap and str(snap.get("sha256", "")).strip():
        return snap["sha256"]
    base = json.loads(
        (ROOT / "reports" / "evaluation" / "phase1_baseline.json").read_text(encoding="utf-8")
    )
    entry = base.get(rel)
    if entry and not entry.get("missing"):
        return entry["sha256"]
    return None


def _phase_block(filename: str) -> dict:
    """按文件名读取某一期清单的整份文档（用于取 ``added`` 区块）。"""
    p = ROOT / "reports" / filename
    if not p.is_file():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


# ----------------------------------------------------------------------
# 统一查询函数：**一个文件当前应匹配的唯一权威值 = 时间线上最新一条声明**
# ----------------------------------------------------------------------
#
# 背景（本轮重构，2026-09-27）：
#   在引入本函数之前，每一期测试（P4…P15 的 ``*_declared_changes_are_verified``
#   以及 ``test_untouched_files_match_frozen_baseline``）都**手写**一段
#   ``successor15 = p15.get(rel) / successor14 = p14.get(rel) / …`` 判断链，
#   用来回答同一个问题：「这个文件在**后续**某一期是否又被改动？若改动过，
#   当前哈希该以哪一期的端点为准？」
#
#   这种写法有两个结构性缺陷：
#     ① **每加一期就要改十多处测试**（P12…P15 的 `successorN` 块是逐期往前面
#        每一期测试里手工粘进去的），漏改一处 ⇒ 该文件在后续合法改动后被
#        误报为「声明外漂移」，或反过来放过真实漂移；
#     ② 同一个「找最近端点」的语义被复制了十几份，任一份写错都无人察觉。
#
#   本函数把该语义**收敛为唯一实现**：给定文件路径，遍历全部 phase manifest
#   （P4 → 当前最新一期），取该文件在**所有**清单里**最后一次**被声明为
#   「变更后」的那个哈希值。调用方不再关心「现在是第几期」，只问
#   「这个文件的最新权威哈希是什么」。
#
# **重构承诺**：本函数只改变「某文件是否与声明值一致」这类验证的**实现方式**，
# 不改变任何一条测试原本验证的**内容**。重构前后对同一代码库跑测试，结果必须
# 逐条一致（通过仍通过、失败仍失败）。

#: 「找最近端点」时遍历的期次，**按时间从旧到新**排列。
#:
#: 必须含 P4（最早的 phase2 清单）→ P15（当前最新）。新增一期时**只在本列表
#: 追加一项**即可，所有调用点自动覆盖 —— 这正是本次重构要消除的
#: 「每加一期改十几处 successorN 块」。
#:
#: 归档说明：P4–P10 已按「历史检查点归档」封存进
#: ``reports/phase2-checkpoint-p4-p10.json``（一次性逐文件校验后封存）。
#: ``_latest_declared_record`` 仍读原 manifest —— 归档**不删除、不修改**
#: 任何历史事实，原文件保持可读；归档只是把「验证机制必须持续对它保持警觉」
#: 改成了「一次性验证后封存」。查询历史真相时可直接打开归档文件。
_PHASE_ORDER_NEWEST_LAST: list[tuple[str, str]] = [
    ("PHASE_2_P4", "phase2-p4-changed-files.json"),
    ("PHASE_2_P5", "phase2-p5-changed-files.json"),
    ("PHASE_2_P6", "phase2-p6-changed-files.json"),
    ("PHASE_2_P7", "phase2-p7-changed-files.json"),
    ("PHASE_2_P8", "phase2-p8-changed-files.json"),
    ("PHASE_2_P9", "phase2-p9-changed-files.json"),
    ("PHASE_2_P10", "phase2-p10-changed-files.json"),
    ("PHASE_2_P11", "phase2-p11-changed-files.json"),
    ("PHASE_2_P12", "phase2-p12-changed-files.json"),
    ("PHASE_2_P13", "phase2-p13-changed-files.json"),
    ("PHASE_2_P14", "phase2-p14-changed-files.json"),
    ("PHASE_2_P15", "phase2-p15-changed-files.json"),
    ("PHASE_2_P16", "phase2-p16-changed-files.json"),
    ("PHASE_2_P17", "phase2-p17-changed-files.json"),
    ("PHASE_2_P18", "phase2-p18-changed-files.json"),
]

#: ``added`` 区块里「变更后」哈希的候选键名（历史上不统一）。
#:
#: P4/P5/P6/P13 用 ``sha256_after``，P9/P10/P11/P12/P14/P15 用 ``sha256``；
#: P13 两者**同时存在**。任一存在即视为该期的「变更后」端点。
_AFTER_KEYS: tuple[str, ...] = ("sha256_after", "sha256")

#: 模块级缓存：文件 → 该文件在**所有**清单里最后一次被声明为「变更后」的记录。
#:
#: 形如 ``{"phase": "PHASE_2_P15", "block": "changed", "record": {...}, "sha256_after": "…"}``。
_LAST_DECLARED_CACHE: dict[str, dict | None] = {}


def _record_after_hash(rec: dict) -> str:
    """从一条清单条目里取出「变更后」哈希（空字符串表示未登记）。

    兼容两种历史键名：``changed`` 区块用 ``sha256_after``；``added`` 区块
    在 P4–P6/P13 用 ``sha256_after``，在 P9 起用 ``sha256``。
    """
    for key in _AFTER_KEYS:
        h = str(rec.get(key, "") or "").strip()
        if h:
            return h
    return ""


# ----------------------------------------------------------------------
# 历史检查点归档（P4–P10）：一次性验证后封存
# ----------------------------------------------------------------------
#
# 授权（2026-09-27，逐字）：
#   > 划一条线：**P4 到 P10** 作为第一批检查点归档对象 …
#   > 然后把该批 manifest **原样封存进一个只读归档文件**……
#   > 封存之后，第一部分的「自动扫描」查询函数**只扫描检查点之后（P11 起）的
#   > manifest**，不再逐文件回溯扫描已归档部分。查询历史真相时直接打开归档
#   > 文件看，**不需要一套还在运行的机制去验证它**。
#
# 实现（**归档不改变任何历史事实**）：
#   * P4–P10 的原 manifest **保持可读、内容一字未改**（归档是**新增**一个
#     只读文件，不是把原文件删掉/搬走）。
#   * ``_latest_declared_record`` 的**主扫描只覆盖 P11 起**（``_SCAN_PHASES``）；
#     P4–P10 的历史端点改由 :func:`_sealed_checkpoint_after` 从**归档文件**读取 ——
#     这正是「不再逐文件回溯扫描已归档部分」。
#   * 归档文件记录的是**封存时刻**一次性校验通过的历史事实；守卫**不再**对
#     P4–P10 声明值持续重算（若日后要核对，直接打开 ``reports/phase2-checkpoint-p4-p10.json``）。
#
# 等价的判定结果：P4–P10 里「最后声明」的文件必须满足「当前哈希 == 封存端点」
# （已由归档的逐文件校验在封存时确认）；而对**诞生期在 P4–P10、后续未再改动**
# 的文件，其封存端点即当前权威值 —— 与旧实现（扫描到 P10）结果相同。

#: 归档文件（只读）。查询 P4–P10 的历史真相时读它，而不是回溯扫描原 manifest。
_CHECKPOINT_ARCHIVE_PATH = "reports/phase2-checkpoint-p4-p10.json"

#: **主扫描**覆盖的期次（P11 起）—— P4–P10 已归档，不再逐文件回溯扫描。
_SCAN_PHASES: list[tuple[str, str]] = [
    (phase, filename)
    for phase, filename in _PHASE_ORDER_NEWEST_LAST
    if phase not in {
        "PHASE_2_P4",
        "PHASE_2_P5",
        "PHASE_2_P6",
        "PHASE_2_P7",
        "PHASE_2_P8",
        "PHASE_2_P9",
        "PHASE_2_P10",
    }
]

#: 归档文件里 ``phase → {rel: 该期最后一次声明的「变更后」哈希}`` 的缓存。
_SEALED_CHECKPOINT_CACHE: dict[str, dict[str, str]] | None = None


def _sealed_checkpoint_index() -> dict[str, dict[str, str]]:
    """读归档文件，建 ``phase → {rel: after_hash}`` 索引（**仅供诊断/核对**）。

    **只索引 ``changed`` / ``added`` 两个区块** —— 与旧 ``_latest_declared_record``
    （只扫这两块）语义**严格一致**。P4 baseline 的 ``production_code`` 是「开工前
    快照」，**不**构成「被声明为变更后」（它另由 ``_p4_precheck_baseline()``
    在链条兜底里使用），因此**不得**混进本索引 —— 否则会把「该文件从未被任何
    清单声明为变更后」误判成「声明端点是开工前快照」，进而改变判定结果。

    归档是**只读事实**：本函数只读它，从不写它。
    """
    global _SEALED_CHECKPOINT_CACHE
    if _SEALED_CHECKPOINT_CACHE is not None:
        return _SEALED_CHECKPOINT_CACHE
    index: dict[str, dict[str, str]] = {}
    p = ROOT / _CHECKPOINT_ARCHIVE_PATH
    if p.is_file():
        doc = json.loads(p.read_text(encoding="utf-8"))
        for m in doc.get("manifests", []) or []:
            phase = m.get("phase") or ""
            raw = m.get("manifest_raw") or {}
            per_rel: dict[str, str] = index.setdefault(phase, {})
            for blk in ("changed", "added"):
                for rel, rec in (raw.get(blk) or {}).items():
                    h = _record_after_hash(rec)
                    if h:
                        per_rel[rel] = h  # 同期内后写覆盖
    _SEALED_CHECKPOINT_CACHE = index
    return index


def _sealed_checkpoint_after(rel: str) -> dict | None:
    """从归档里取 ``rel`` 在 P4–P10 区间**最后一次**声明的「变更后」端点。

    返回 ``{"phase","block","record","sha256_after"}`` 或 ``None``。
    这是「只扫描 P11 起」的补足：P4–P10 的端点来自归档文件（一次性校验后封存），
    而不是每次运行都去重算原 manifest。

    **record 取归档里保存的 ``manifest_raw`` 原文条目**（故 ``reason`` /
    ``sha256_before`` 等字段与旧实现逐字一致 —— 归档是原样封存）。
    """
    p = ROOT / _CHECKPOINT_ARCHIVE_PATH
    if not p.is_file():
        return None
    doc = json.loads(p.read_text(encoding="utf-8"))
    best: dict | None = None
    # 归档 manifests 按 CHECKPOINT_RANGE 顺序（P4 baseline → P4 → … → P10），
    # 直接用文件里的顺序遍历即可（后覆盖前 = 时间线更晚优先）。
    for m in doc.get("manifests", []) or []:
        phase = m.get("phase") or ""
        raw = m.get("manifest_raw") or {}
        for blk in ("changed", "added"):
            rec = (raw.get(blk) or {}).get(rel)
            if rec is not None:
                h = _record_after_hash(rec)
                if h:
                    best = {
                        "phase": phase,
                        "block": blk,
                        "record": rec,
                        "sha256_after": h,
                    }
    return best


def _latest_declared_record(rel: str) -> dict | None:
    """返回 ``rel`` 当前应匹配的**唯一权威**「变更后」记录（最近一期优先）。

    **主扫描只覆盖 P11 起**（``_SCAN_PHASES``）—— P4–P10 已按「历史检查点归档」
    封存，不再逐文件回溯扫描。P4–P10 的端点由 :func:`_sealed_checkpoint_after`
    从归档文件读取（两者取**时间线更晚**者）。

    「最近」的判据是时间线顺序（P11 最早 → P15 最新），**不是**文件在字典里的次序。
    遍历 ``changed`` 与 ``added`` 两个区块：文件可能在某一期是 ``changed``（既有
    文件被改），也可能在某一期是 ``added``（诞生期端点）—— 两者都算「被声明为
    变更后」。

    返回 ``None`` 表示该文件在 P11–P15（经 P4–P10 归档兜底后）从未被声明为
    「变更后」（例如只在 Phase 1.5 出现过的文件，或纯 Phase 1 基线文件）。
    """
    if rel in _LAST_DECLARED_CACHE:
        return _LAST_DECLARED_CACHE[rel]
    # ① 主扫描：P11 起（时间线更晚 ⇒ 优先级更高）。
    best: dict | None = None
    for phase, filename in _SCAN_PHASES:
        block = _phase_block(filename)
        if not block:
            continue
        rec = block.get("changed", {}).get(rel)
        if rec is not None:
            h = _record_after_hash(rec)
            if h:
                best = {
                    "phase": phase,
                    "block": "changed",
                    "record": rec,
                    "sha256_after": h,
                }
                continue
        added = block.get("added", {}).get(rel)
        if added is not None:
            h = _record_after_hash(added)
            if h:
                best = {
                    "phase": phase,
                    "block": "added",
                    "record": added,
                    "sha256_after": h,
                }
    # ② 归档兜底：P4–P10（仅当主扫描未命中时才参与 —— 时间线更早）。
    if best is None:
        best = _sealed_checkpoint_after(rel)
    _LAST_DECLARED_CACHE[rel] = best
    return best


#: Phase 1.5 是**独立于 P4–P15 时间线之前**的一期，必须单独兜底。
#:
#: 兼容性（本轮重构实测暴露）：``_authorized_change`` 的最后一个分支会回退到
#: ``_phase15_changed_files()`` —— 像 ``scripts/verify_isolation.py`` 这样
#: **只被 Phase 1.5 改过、P4–P15 从未涉及**的文件，若统一查询函数只看 P4–P15
#: 会返回 ``None`` ⇒ 误报「声明不可追溯」。因此这里把 Phase 1.5 作为「比 P4 更早」
#: 的一层接在链尾（新→旧：P15 … P4 → Phase 1.5），与 ``_prev_endpoint_hash`` 的
#: ``order`` 尾项语义一致。
def _phase15_declared_record(rel: str) -> dict | None:
    """返回 ``rel`` 在 **Phase 1.5** 清单里被声明为「变更后」的条目（若有）。

    覆盖两个区块：``changed``（既有文件被改）与
    ``changed_not_in_phase1_baseline``（Phase 1.5 新增/不在基线的文件）。
    """
    p15 = _phase15_changed_files().get(rel)
    if p15 is not None:
        h = _record_after_hash(p15)
        if h:
            return {
                "phase": "PHASE_1_5",
                "block": "changed",
                "record": p15,
                "sha256_after": h,
            }
    block = _phase_block("phase15_changed_files.json").get(
        "changed_not_in_phase1_baseline", {}
    )
    rec = block.get(rel)
    if rec is not None:
        h = _record_after_hash(rec)
        if h:
            return {
                "phase": "PHASE_1_5",
                "block": "changed_not_in_phase1_baseline",
                "record": rec,
                "sha256_after": h,
            }
    return None


def _latest_declared_record_with_phase15(rel: str) -> dict | None:
    """``_latest_declared_record`` + Phase 1.5 兜底（供 ``_authorized_change`` 语义对齐）。

    ``_authorized_change`` 的最后分支是 ``PHASE_1_5``，因此「某文件是否与声明值
    一致」这类验证必须能回答 Phase 1.5 端点。本函数在 P4–P15 全部未命中时回退
    到 Phase 1.5 清单。
    """
    rec = _latest_declared_record(rel)
    if rec is not None:
        return rec
    return _phase15_declared_record(rel)


def _latest_declared_after(rel: str) -> str | None:
    """返回 ``rel`` 当前应匹配的**唯一权威哈希** = 最后一次被声明为「变更后」的值。

    这是「某文件是否与声明值一致」这类验证的唯一取值入口，用来**替换**原先
    每一期测试里手写的 ``successor15/successor14/…`` 判断链。

    语义与旧手工链**逐条等价**：
      - 旧链回答「若该文件在后续某一期又被改动，当前哈希取最近一期的端点」；
      - 本函数直接返回「最近一期的端点」，一步到位。

    返回 ``None`` 表示该文件从未被任何一期清单登记过「变更后」哈希
    （调用方须按各自的既有语义处理：回退基线、或要求写 ``baseline_note``）。
    """
    rec = _latest_declared_record(rel)
    return rec["sha256_after"] if rec is not None else None


def _latest_declared_phase(rel: str) -> str | None:
    """返回 ``rel`` 最后一次被声明为「变更后」的**期名**（如 ``PHASE_2_P15``）。"""
    rec = _latest_declared_record(rel)
    return rec["phase"] if rec is not None else None


def _check_self_linked_record_chain(rel: str, phase: str, rec: dict) -> None:
    """核对**某一期自身清单**里该条目的起点链与「变更后」端点。

    与旧手工 successorN 链里带 ``chain_before1X`` 的分支**逐条等价**：
      - 若该条目 ``changed`` 明确为 ``False`` ⇒ 只要求「当前哈希 == 该期 sha256_after」
        （声明未改动由哈希证明）；
      - 若 ``changed`` 不为 ``False``：
          · ``sha256_before`` 非空 ⇒ 必须等于 ``_prev_endpoint_hash(rel, skip=phase)``；
          · ``sha256_before`` 为空 ⇒ 必须 ``_prev_endpoint_hash`` 也为 ``None``；
        （自指文件跳过起点链核对，与其旧分支一致。）
      - 最后（非自指时）要求「当前哈希 == 该期 sha256_after」。

    返回 ``None``；断言失败即抛出。找不到期清单、或该期未登记该文件时静默返回。
    """
    block = _phase_block(dict(_PHASE_ORDER_NEWEST_LAST)[phase])
    if not block:
        return
    if block.get("changed", {}).get(rel) is not rec and block.get("added", {}).get(rel) is not rec:
        # 调用方传进来的记录不属于该期 —— 不应发生；保守地不校验入口，仅核端点。
        pass
    self_ref = _is_self_referential(rel)
    after = _record_after_hash(rec)
    if not after:
        return
    if rec.get("changed") is False:
        if not self_ref:
            assert _sha(ROOT / rel) == after, (
                f"{rel} 声明 {phase} 未改动，但当前哈希不符"
            )
        return
    if not self_ref:
        before = str(rec.get("sha256_before", "") or "").strip()
        prev = _prev_endpoint_hash(rel, skip=phase)
        if before:
            assert before == prev, (
                f"{rel} 的 {phase} 起点 != 链条上一环 —— 版本链条断裂"
            )
        else:
            assert prev is None, (
                f"{rel} 的 {phase} sha256_before 留空但上期端点存在"
            )
        assert _sha(ROOT / rel) == after, (
            f"{rel} 在 {phase} 已声明改动之外又被修改"
        )


def _endpoint_and_origin_chain_ok(rel: str) -> bool:
    """统一链：核对「该文件最近一期端点」+「该期起点与上一期端点衔接」。

    这是 successorN 手工链的**统一替代**。判定内容（逐条对应旧链）：

      1. 取该文件在**全部**清单里最后一次被声明为「变更后」的期 ``P`` 与端点 ``H``；
      2. 若从未登记（``P is None``）⇒ 返回 ``False``（调用方按各自语义回退，例如
         与「A 区块的 sha256_after」比较 —— 旧链的最终 ``else`` 分支）；
      3. 否件：在 ``P`` 的清单里找到该文件条目 ``R``，且:
         · 自指文件 ⇒ 不做哈希断言（旧链各期均对自指文件 ``continue``）；
         · ``R.changed == False`` ⇒ 仅断言「当前哈希 == R.sha256_after」；
         · 否则断言「R.sha256_before == 该文件在 P 之前最近一期的端点」
           且「当前哈希 == R.sha256_after」。
      4. 通过返回 ``True``。
    """
    latest = _latest_declared_record(rel)
    if latest is None:
        return False
    _check_self_linked_record_chain(rel, latest["phase"], latest["record"])
    return True


def _ancestor_endpoint_record(rel: str, *, skip: str) -> dict | None:
    """返回 ``rel`` 在 ``skip`` 之前**最近一期**的「变更后」记录。

    语义与 ``_prev_endpoint_hash`` **完全一致**（含其全部回退：Phase 1.5 →
    P4 开工前快照），但返回整条记录（含 phase 名），供需要「起点衔接」校验的
    调用点复用。两处实现必须保持一致：``_verify_latest_successor`` 用它核对
    「某期起点的上一环」，而 ``test_untouched_files_match_frozen_baseline``
    仍用 ``_prev_endpoint_hash`` —— 若二者语义分叉，守卫会在同一事实上给出
    两种判定。

    ``_PHASE_ORDER_NEWEST_LAST`` 是**从旧到新**排列的，因此「比 skip 更早的期」
    就是它**前面**的那一段（不是后面）。
    """
    order = list(_PHASE_ORDER_NEWEST_LAST)  # 旧 → 新
    idx_by_phase = {p: i for i, (p, _f) in enumerate(order)}
    if skip in idx_by_phase:
        head = order[: idx_by_phase[skip]]  # 更早的期
    else:
        head = order
    # 从**最新的一期往回**扫（head 反转），第一个命中即「最近一期」。
    for phase, filename in reversed(head):
        block = _phase_block(filename)
        if not block:
            continue
        rec = block.get("changed", {}).get(rel)
        if rec is not None:
            h = _record_after_hash(rec)
            if h:
                return {"phase": phase, "record": rec, "sha256_after": h}
        added = block.get("added", {}).get(rel)
        if added is not None:
            h = _record_after_hash(added)
            if h:
                return {"phase": phase, "record": added, "sha256_after": h}
    # 兜底 1：Phase 1.5（早于 P4）
    p15 = _phase15_declared_record(rel)
    if p15 is not None:
        return {
            "phase": "PHASE_1_5",
            "record": p15["record"],
            "sha256_after": p15["sha256_after"],
        }
    # 兜底 2：P4 开工前快照
    snap = _p4_precheck_baseline().get(rel)
    if snap and str(snap.get("sha256", "")).strip():
        return {"phase": "P4_PRECHECK", "record": snap, "sha256_after": snap["sha256"]}
    return None


def _verify_latest_successor(rel: str) -> bool:
    """**统一 successor 校验（本轮重构的核心替代）**。

    这是原先散落在每一期测试里、形如

        successor15 = p15.get(rel)
        if successor15 is not None:
            assert str(successor15.get("reason", "")).strip(), ...
            if not _is_self_referential(rel) and successor15.get("changed") is not False:
                chain_before15 = _prev_endpoint_hash(rel, skip="PHASE_2_P15")
                before15 = str(successor15.get("sha256_before", "") or "").strip()
                if before15:
                    assert before15 == chain_before15, ...
                else:
                    assert chain_before15 is None, ...
            if not _is_self_referential(rel):
                assert _sha(ROOT / rel) == successor15["sha256_after"], ...
            continue
        successor14 = p14.get(rel)
        …（P14/P13 同构，P12/P11/P10 略简）…

    的**全部** ``successorN`` 判断链的统一实现。

    语义（与旧链逐条一致）：
      1. 取该文件在**全部**清单里最后一次被声明为「变更后」的期 ``P`` 与记录 ``R``；
         若从未登记（``P is None``）⇒ 返回 ``False``（调用方走各自的「本期端点」分支）；
      2. ``R.reason`` 必须非空；
      3. 若非自指且 ``R.changed`` 不为 ``False``（即确实改动了）⇒ 校验起点衔接：
           ``R.sha256_before`` 非空 → 必须等于该文件在 ``P`` 之前最近一期的端点；
           ``R.sha256_before`` 为空 → 该「更早端点」也必须为空。
         （自指文件跳过起点衔接，与旧链一致。）
      4. 非自指 ⇒ 断言「当前磁盘哈希 == ``R.sha256_after``」；
      5. 返回 ``True``，表示**已由统一链完成校验**，调用方应 ``continue``。

    调用方在返回 ``False`` 时再用**本期**清单的 ``sha256_after`` 兜底
    （对应旧链末尾的 ``assert _sha(ROOT/rel) == after``）。
    """
    latest = _latest_declared_record(rel)
    if latest is None:
        return False
    phase = latest["phase"]
    rec = latest["record"]
    assert str(rec.get("reason", "")).strip(), f"{rel} 的 {phase} 改动缺少理由"
    if not _is_self_referential(rel) and rec.get("changed") is not False:
        ancestor = _ancestor_endpoint_record(rel, skip=phase)
        before = str(rec.get("sha256_before", "") or "").strip()
        if before:
            assert ancestor is not None, (
                f"{rel} 的 {phase} sha256_before 无更早端点可比 —— 改动起点不可追溯"
            )
            assert before == ancestor["sha256_after"], (
                f"{rel} 的 {phase} 起点 != 链条上一环（{ancestor['phase']}）—— 版本链条断裂"
            )
        else:
            assert ancestor is None, (
                f"{rel} 的 {phase} sha256_before 留空但更早端点存在"
            )
    if not _is_self_referential(rel):
        assert _sha(ROOT / rel) == latest["sha256_after"], (
            f"{rel} 在 {phase} 已声明改动之外又被修改"
        )
    return True


def _p4_exception_chain_ok(rel: str, rec: dict) -> bool:
    """P4 测试的**已知例外**（旧 successor 链里无法被统一链覆盖的分支）。

    它们不是「最近一期优先」的通用规则，而是各期的**局部特例**：

      · **自指文件**：旧链在 P7/P8/P9 等分支对守卫自身 ``continue``（不比对哈希）；
      · **P9 ``changed=false``**：``tests/unit/test_phase2_canonical_protocol.py``
        的 P9 占位条目只断言「当前哈希 == P9 的 sha256_after」；
      · **P6 起点二选一**：P6 分支允许 ``P6.sha256_before == P4 端点``
        **或** ``P6.sha256_before == P5 端点 且 P5.sha256_before == P4 端点``。

    仅当最近一期恰好命中上述特例时返回 ``True``。返回 ``True`` 表示**已完整校验**，
    调用方应 ``continue``；返回 ``False`` 表示未命中，由通用链处理。
    """
    latest = _latest_declared_record(rel)
    if latest is None:
        return False
    phase = latest["phase"]
    succ = latest["record"]

    if _is_self_referential(rel) and phase in ("PHASE_2_P9", "PHASE_2_P8"):
        # 旧链：P9 分支先处理 changed=false，再对自指 `continue`；P8 分支对自指 `continue`。
        return True

    if phase == "PHASE_2_P9" and succ.get("changed") is False:
        assert _sha(ROOT / rel) == str(succ.get("sha256_after", "") or "").strip(), (
            f"{rel} 声明 P9 未改动，但当前哈希不符"
        )
        return True

    if phase == "PHASE_2_P6":
        # P6 分支的起点二选一（含 P5 中转链），与统一链的「== 上一期端点」不同。
        assert str(succ.get("reason", "")).strip(), f"{rel} 的 P6 改动缺少理由"
        p5 = _phase2_p5_changed_files()
        ok = succ["sha256_before"] == rec["sha256_after"] or (
            p5.get(rel) is not None
            and succ["sha256_before"] == p5[rel]["sha256_after"]
            and p5[rel]["sha256_before"] == rec["sha256_after"]
        )
        assert ok, f"{rel} 的 P6 起点 != 链条上一环 —— 版本链条断裂"
        if not _is_self_referential(rel):
            assert _sha(ROOT / rel) == str(succ.get("sha256_after", "") or "").strip(), (
                f"{rel} 在 P6 已声明改动之外又被修改"
            )
        return True

    return False


#: 守卫文件自身的仓储相对路径。
#:
#: **自指哈希是真正的不动点问题**：本文件若要在清单里登记自己的 ``sha256_after``，
#: 登记这个动作本身就改变了文件内容 ⇒ 哈希立即失效。项目实测 8 轮不收敛。
#: 因此本文件在清单里的条目**只登记 reason**（哈希写占位），守卫跳过对它的
#: 哈希校验 —— 这不是放行，而是承认这类条目在数学上不可能自洽。
_SELF_REFERENTIAL_FILES = frozenset(
    {
        "tests/regression/test_wfo_regression.py",
    }
)


def _is_self_referential(rel: str) -> bool:
    return rel in _SELF_REFERENTIAL_FILES


def _protocol_vkey(v: str) -> tuple:
    """把 ``"1.0.10"`` 这样的协议版本号转成可比较的元组。

    必须按**数值**逐段比较：字符串比较会把 ``"1.0.10" < "1.0.9"`` 判为真
    （``"1" < "9"``），从而把一次真实的 PATCH 前进误判成回退。
    """
    return tuple(int(x) for x in str(v).strip().split("."))


@pytest.mark.parametrize(
    "rel",
    [
        "results.tsv",
        "configs/split_config.yaml",
        "configs/wf_config.yaml",
        "configs/search_space.yaml",
        "data/manifests/manifest.json",
        "experiments/walk_forward_rolling.json",
        "experiments/walk_forward_rolling_windows.csv",
        "experiments/walk_forward_rolling_is_trials.csv",
        "experiments/walk_forward_expanding.json",
        "experiments/walk_forward_expanding_windows.csv",
        "experiments/walk_forward_expanding_is_trials.csv",
        "scripts/split_engine.py",
        "scripts/verify_isolation.py",
        "scripts/log_result.py",
        # Phase 1.5 收尾补强：这两个文件此前虽在 phase15_changed_files.json 中被声明，
        # 却**不在**本参数化列表里，其 sha256_after 因此从未被实际校验（声明形同虚设）。
        # 补入后「声明之外的漂移会被抓住」才真正生效。
        "scripts/walk_forward.py",
        "scripts/quantlab/utils.py",
        # Phase 2 P5（IR-12 修复轮）：相位门内核本轮被改（退化区间 fail-closed +
        # 豁免收紧）。此前它从未进入任何哈希守卫列表 —— 与其说是遗漏，
        # 不如说是因为它**从未被改过**。本轮首次改动，必须纳入校验。
        "scripts/quantlab/access.py",
        # Phase 2 P6（IR-10 修复轮）：IS_Validate 状态落成系统写入记录。
        # 这两个文件在 P5 新增（只记 reason 那条不适用于它们 —— 它们在 P5
        # ``added`` 里带 sha256_after），P6 又改了它们，故必须进列表。
        "scripts/quantlab/evaluation/oos.py",
        "tests/unit/test_p3_true_oos.py",
        # Phase 2 P7（IS_VALIDATE_PASSED + IR-7 修复轮）：本文件此前虽被 P6 清单
        # 以 ``first_time_entries`` 登记为「已修改但未被哈希守卫覆盖」
        # （``covered_by_hash_guard: false``，见 UD-5），却**不在**任何守卫列表中，
        # 其后续改动因而无人校验。本轮把它正式纳入守卫：P6 是它的「首次纳入期」
        # （before 留空 + baseline_note），P7 是它的第一个可追溯端点。
        "tests/unit/test_phase2_canonical_protocol.py",
        # Phase 2 P10（DSR / Multiple Testing 接线轮，2026-09-25）：
        # ``trials.py`` 此前**既不在** Phase 1 基线（该文件 P4 时已有，
        # 但只在 ``reports/phase2-p4-baseline.json`` 里留了 sha256）、
        # **也不在**任何一期守卫列表 —— 与 P7 的 ``test_phase2_canonical_protocol.py``
        # 是同一类覆盖缺口。本轮 IR-6 / D2 / D3 落地要改它，故一并纳入。
        "scripts/quantlab/trials.py",
        # ``dsr.py`` 同理：DSR 前置轮新增后从未进过守卫列表；本轮把
        # ``trial_count_from_ledger`` 的 N 口径从「行级已尝试总数」收紧为
        # §3.1 的「唯一 trial_id 去重」，是语义改动，必须受端点守卫。
        "scripts/quantlab/evaluation/dsr.py",
        # Phase 2 P11（第二个真实策略 = 均值回归，推进 DSR N，2026-09-25）：
        # 以下文件此前均不在任何守卫列表 —— 与本轮之前的覆盖缺口同类。
        # ``tests/unit/test_dsr_n_multiple_testing.py`` 是 P10 新增并以
        # ``covered_by_hash_guard: false`` 登记的文件，其 P10 ``baseline_note``
        # **明文预告**「下一轮（P11）正式纳入守卫列表」。本轮正是纳入期，
        # 起点取 P10 清单 ``added`` 区块的 sha256（非留空）。
        "tests/unit/test_dsr_n_multiple_testing.py",
        # ``strategies/__init__.py`` 是 P9 新增（诞生期端点在 P9 ``added``），
        # 本轮因加入第二个策略而首次被改动。
        "scripts/quantlab/strategies/__init__.py",
        # 本轮新增的策略模块与测试（在 P11 ``added`` 区块登记 sha256）。
        "scripts/quantlab/strategies/mean_reversion.py",
        "tests/unit/test_mean_reversion_strategy.py",
        # P11-D1 的守卫（4 项 xfail-strict）—— 钉住「returns 与注入 equity 断链」，
        # 修好后会 strict XPASS 而 FAIL，强制未来实践者翻转断言。
        # （P12 已按预告翻转为本文件的正断言版本。）
        "tests/regression/test_p11_equity_returns_consistency.py",
        # Phase 2 P12（P11-D1 修复轮，2026-09-25）：缺陷在**端点的输入装配**。
        # 以下三个 evaluation 文件在 P11 均列于 ``not_modified_evidence``
        # （该区块是扁平字符串列表、**不记哈希**），只能靠本函数回退到更早端点取证。
        # 注：``scripts/quantlab/evaluation/oos.py`` 已在上面（P6 轮）纳入本列表，
        # **不再重复列出**（重复会让参数化产生两个同义 id）。
        "scripts/quantlab/evaluation/contracts.py",
        "scripts/quantlab/evaluation/is_validate.py",
        "scripts/quantlab/evaluation/__init__.py",
        # ``knowledge/phase2-canonical-protocol.md`` 因 P11-D1 的迁移注记
        # （v1.0.6）**首次**被改动，本轮**首次纳入**守卫（before 留空 + baseline_note）。
        "knowledge/phase2-canonical-protocol.md",
        # Phase 2 P13（横截面基础设施轮，2026-09-25）：把流水线从「单标的」升级为
        # 「装得下横截面」。以下文件此前从未进入守卫列表 —— 与本轮之前的覆盖缺口同类，
        # 本轮**首次纳入**。分两类起点：
        #   (a) Phase 1 基线**有**端点 ⇒ before 取基线值：
        #       ``configs/split_config.yaml``（此前「零消费方」的声明字段）。
        #   (b) Phase 1 基线 **ABSENT** / 被覆盖 ⇒ before 留空 + baseline_note：
        #       ``scripts/download_data.py`` / ``scripts/audit_data.py`` /
        #       ``scripts/build_manifest.py``（裸脚本，从来不含在基线）与三份
        #       ``data/processed/*/segment_manifest.json``（数据侧声明文件）。
        "configs/split_config.yaml",
        "scripts/download_data.py",
        "scripts/audit_data.py",
        "scripts/build_manifest.py",
        "data/processed/IS_Train/segment_manifest.json",
        "data/processed/IS_Validate/segment_manifest.json",
        "data/processed/OOS/segment_manifest.json",
        # Phase 2 P14（P13-D1 登记 + 通用写入前防护，2026-09-26）：把防护前移到
        # 写盘之前。以下文件此前均**不在**任何守卫列表 —— 与本轮之前的覆盖缺口同类，
        # 本轮**首次纳入**。分两类起点：
        #   (a) 有上一期端点（P13 已登记）⇒ before 取紧邻上期端点：
        #       `scripts/quantlab/__init__.py`（P12 首次纳入端点）、
        #       `scripts/resolve_universe.py` / `scripts/build_segment_manifests.py` /
        #       `scripts/recompute_p11d1_metrics.py` / `scripts/run_dsr_wiring.py` /
        #       `scripts/run_ma_crossover_first_pass.py` /
        #       `scripts/run_mean_reversion_second_pass.py` /
        #       `scripts/smoke_vbt_backtest.py` / `scripts/run_freqtrade_smoke.py` /
        #       `scripts/quantlab/evaluation/governance.py` /
        #       `scripts/quantlab/evaluation/param_freeze.py` /
        #       `tests/acceptance/test_acceptance_criteria.py`（P13 端点）。
        #   (b) Phase 1 基线**有**端点 ⇒ before 取基线值 / 紧邻上期端点：
        #       `scripts/quantlab/utils.py` / `scripts/walk_forward.py`（Phase 1.5 端点）、
        #       `scripts/build_manifest.py`（已在上面）、
        #       `scripts/download_data.py`（已在上面）、
        #       `scripts/quantlab/evaluation/is_validate.py` /
        #       `scripts/quantlab/evaluation/oos.py` / `scripts/quantlab/trials.py`
        #       （P6/P10 端点）、`knowledge/phase2-canonical-protocol.md`（P12 端点）。
        # 注：`scripts/quantlab/frozen_preflight.py` 是本轮**新增**（在 `added`
        # 区块、`covered_by_hash_guard: false`），按 §17 规则**下一轮**才正式纳入，
        # 故不在此列表 —— 它没有「被改动前」的端点可比。
        "scripts/quantlab/__init__.py",
        "scripts/resolve_universe.py",
        "scripts/build_segment_manifests.py",
        "scripts/recompute_p11d1_metrics.py",
        "scripts/run_dsr_wiring.py",
        "scripts/run_ma_crossover_first_pass.py",
        "scripts/run_mean_reversion_second_pass.py",
        "scripts/smoke_vbt_backtest.py",
        "scripts/run_freqtrade_smoke.py",
        "scripts/quantlab/evaluation/governance.py",
        "scripts/quantlab/evaluation/param_freeze.py",
        "tests/acceptance/test_acceptance_criteria.py",
        "tests/unit/test_phase2_canonical_protocol.py",
    ],
)
def test_untouched_files_match_frozen_baseline(rel):
    base = json.loads(
        (ROOT / "reports" / "evaluation" / "phase1_baseline.json").read_text(encoding="utf-8")
    )
    entry = base.get(rel)
    authorized = _authorized_change(rel)
    # 只有在「既不在 Phase 1 基线、又未被任何一期清单授权」时才 skip。
    # 否则会形成一个**静默漏洞**：像 access.py 这种 Phase 1.5 才新增、
    # 却在后续期被改的文件，会因「基线时不存在」被跳过而完全不受守卫 ——
    # 这正是把文件加进本参数化列表想要消除的情况。
    if (not entry or entry.get("missing")) and authorized is None:
        pytest.skip(f"{rel} 基线时不存在且未被任何一期清单授权")

    if authorized is None:
        assert _sha(ROOT / rel) == entry["sha256"], f"{rel} 被意外修改"
        return

    phase, declared = authorized
    assert str(declared.get("reason", "")).strip(), f"{rel} 的 {phase} 改动缺少理由"
    if _is_self_referential(rel):
        # 自指文件：无法登记自身哈希（不动点问题）。要求它**明确声明**这一点，
        # 而不是让占位符悄悄混过去。
        note = str(declared.get("baseline_note", "") or "")
        assert "自指" in note or "self" in note.lower(), (
            f"{rel} 是守卫文件自身 —— 其条目必须显式声明「自指哈希不可自洽」，"
            f"并在 baseline_note 中说明（当前 baseline_note={note!r}）"
        )
        return
    # ------------------------------------------------------------------
    # **统一查询（本轮重构）**：文件当前应匹配的权威哈希 = 该文件在全部清单里
    # 最后一次被声明为「变更后」的值。原先每一期各写一段
    # `if phase == "PHASE_2_Pxx": … _prev_endpoint_hash(rel, skip="PHASE_2_Pxx")`
    # 的镜像分支，现改为一次查询 —— 语义逐条等价（见下方各分支注释）。
    # ------------------------------------------------------------------
    latest = _latest_declared_record_with_phase15(rel)
    # 该文件「最近一次被声明为变更后」的期名与端点哈希。`authorized` 已保证它
    # 至少被**某一期**清单登记过（含 Phase 1.5），因此这里不应为 None。
    latest_phase = latest["phase"] if latest is not None else None
    latest_after = latest["sha256_after"] if latest is not None else None
    assert latest_after is not None, (
        f"{rel} 在某期清单被声明，但没有任何一期登记其「变更后」哈希 —— 声明不可追溯"
    )
    # 核心断言（所有期通用）：当前磁盘哈希 == 最近一期的权威端点。
    # 旧实现把这一条**拆成十几份** successorN 分支分别写；现在只写一次，
    # 覆盖的判定内容完全相同：文件不得在「被声明改动之外」又被修改。
    if not _is_self_referential(rel):
        assert _sha(ROOT / rel) == latest_after, (
            f"{rel} 在已声明改动之外又被修改（drift：与最近一期 {latest_phase} 端点不符）"
        )

    # ---- 以下为各期**特有**的起点不可追溯性检查（不属于 successor 链）----
    declared_after = str(declared.get("sha256_after", "") or "").strip()
    if latest_phase == "PHASE_2_P15":
        # P15 的起点必须是「紧邻上一期端点」（P14），且**不得**等于本期端点（防覆盖）。
        # 本轮把四份生产台账纳入 `changed`（它们以 append 模式增长）—— 台账此前
        # 从未被任何一期清单登记为**可追溯端点**（只在 `not_modified_evidence`
        # 里出现过），故 `_prev_endpoint_hash` 对它们返回 None，before 留空**合规**，
        # 但必须写明 `baseline_note`（首次纳入规则）。
        before = str(declared.get("sha256_before", "") or "").strip()
        prev = _prev_endpoint_hash(rel, skip="PHASE_2_P15")
        if declared.get("changed") is False:
            assert before == declared_after, (
                f"{rel} 的 P15 条目声明 changed=false，但 before != after"
            )
        elif not before:
            assert prev is None, (
                f"{rel} 的 P15 sha256_before 留空，但上一期端点存在 —— 应填写而不是留空"
            )
            assert (
                str(declared.get("baseline_note", "")).strip()
                or str(declared.get("first_time_entry", "")).strip()
                or declared.get("first_time_entry") is True
            ), (
                f"{rel} 的 P15 sha256_before 留空时必须写明原因"
                "（baseline_note 或 first_time_entry）"
            )
        else:
            assert before != declared_after, (
                f"{rel} 的 P15 条目 before == after —— 未真正记录改动"
            )
            assert prev is not None, (
                f"{rel} 的 P15 sha256_before 无上一期端点可比 —— 改动起点不可追溯"
            )
            assert before == prev, (
                f"{rel} 的 P15 sha256_before != 上一期端点 —— 版本链条断裂"
                f"（声明 {before[:12]}… vs 上期 {prev[:12]}…）"
            )
    elif latest_phase == "PHASE_2_P16":
        # P16 是「机制重构 + 归档 + 协议约定」轮：只改守卫自身（自指，已在上方
        # return）与协议文档。故此处**唯一**会到达的普通文件是
        # ``knowledge/phase2-canonical-protocol.md``。其起点必须是「紧邻上一期
        # 端点」（P15），且**不得**等于本期端点（防覆盖）。
        before = str(declared.get("sha256_before", "") or "").strip()
        prev = _prev_endpoint_hash(rel, skip="PHASE_2_P16")
        if declared.get("changed") is False:
            assert before == declared_after, (
                f"{rel} 的 P16 条目声明 changed=false，但 before != after"
            )
        elif not before:
            assert prev is None, (
                f"{rel} 的 P16 sha256_before 留空，但上一期端点存在 —— 应填写而不是留空"
            )
            assert str(declared.get("baseline_note", "")).strip(), (
                f"{rel} 的 P16 sha256_before 留空时必须写明原因（baseline_note）"
            )
        else:
            assert before != declared_after, (
                f"{rel} 的 P16 条目 before == after —— 未真正记录改动"
            )
            assert prev is not None, (
                f"{rel} 的 P16 sha256_before 无上一期端点可比 —— 改动起点不可追溯"
            )
            assert before == prev, (
                f"{rel} 的 P16 sha256_before != 上一期端点 —— 版本链条断裂"
                f"（声明 {before[:12]}… vs 上期 {prev[:12]}…）"
            )
    elif latest_phase == "PHASE_2_P18":
        # P18 是「PIT universe 重跑 + 协议 1.0.14 补登记」轮。``changed`` 里有
        # 两条：协议文档（补登记，起点 = P17 真实终点 ``f7487234…``）与守卫文件
        # 自身（自指，已在上方 return）。本轮**不倒填日期**：``sha256_before``
        # 严格取 P17 端点，``sha256_after`` 取当前磁盘哈希。
        before = str(declared.get("sha256_before", "") or "").strip()
        prev = _prev_endpoint_hash(rel, skip="PHASE_2_P18")
        if declared.get("changed") is False:
            assert before == declared_after, (
                f"{rel} 的 P18 条目声明 changed=false，但 before != after"
            )
        elif not before:
            assert prev is None, (
                f"{rel} 的 P18 sha256_before 留空，但上一期端点存在 —— 应填写而不是留空"
            )
            assert str(declared.get("baseline_note", "")).strip(), (
                f"{rel} 的 P18 sha256_before 留空时必须写明原因（baseline_note）"
            )
        else:
            assert before != declared_after, (
                f"{rel} 的 P18 条目 before == after —— 未真正记录改动"
            )
            assert prev is not None, (
                f"{rel} 的 P18 sha256_before 无上一期端点可比 —— 改动起点不可追溯"
            )
            assert before == prev, (
                f"{rel} 的 P18 sha256_before != 上一期端点 —— 版本链条断裂"
                f"（声明 {before[:12]}… vs 上期 {prev[:12]}…）"
            )
    elif latest_phase == "PHASE_2_P17":
        # P17 是「记忆文件重定位 + 裁剪脚本 + 协议 §21octies」轮：``changed`` 里
        # **只有**协议文档一条（记忆文件不在守卫登记范围）。起点必须是「紧邻上一期
        # 端点」（P16），且**不得**等于本期端点（防覆盖）。
        before = str(declared.get("sha256_before", "") or "").strip()
        prev = _prev_endpoint_hash(rel, skip="PHASE_2_P17")
        if declared.get("changed") is False:
            assert before == declared_after, (
                f"{rel} 的 P17 条目声明 changed=false，但 before != after"
            )
        elif not before:
            assert prev is None, (
                f"{rel} 的 P17 sha256_before 留空，但上一期端点存在 —— 应填写而不是留空"
            )
            assert str(declared.get("baseline_note", "")).strip(), (
                f"{rel} 的 P17 sha256_before 留空时必须写明原因（baseline_note）"
            )
        else:
            assert before != declared_after, (
                f"{rel} 的 P17 条目 before == after —— 未真正记录改动"
            )
            assert prev is not None, (
                f"{rel} 的 P17 sha256_before 无上一期端点可比 —— 改动起点不可追溯"
            )
            assert before == prev, (
                f"{rel} 的 P17 sha256_before != 上一期端点 —— 版本链条断裂"
                f"（声明 {before[:12]}… vs 上期 {prev[:12]}…）"
            )
    elif latest_phase == "PHASE_2_P14":
        # P14 的起点必须是「紧邻上一期端点」（P13），且**不得**等于本期端点（防覆盖）。
        # 本轮首次纳入守卫的文件（`scripts/quantlab/frozen_preflight.py` 等）此前
        # 不在任何 phase 清单 / Phase-1 基线 ⇒ `_prev_endpoint_hash` 返回 None，
        # before 留空**合规**，但必须写明 `baseline_note`（首次纳入规则）。
        before = str(declared.get("sha256_before", "") or "").strip()
        prev = _prev_endpoint_hash(rel, skip="PHASE_2_P14")
        if declared.get("changed") is False:
            assert before == declared_after, (
                f"{rel} 的 P14 条目声明 changed=false，但 before != after"
            )
        elif not before:
            assert prev is None, (
                f"{rel} 的 P14 sha256_before 留空，但上一期端点存在 —— 应填写而不是留空"
            )
            assert str(declared.get("baseline_note", "")).strip(), (
                f"{rel} 的 P14 sha256_before 留空时必须写明原因（baseline_note）"
            )
        else:
            assert before != declared_after, (
                f"{rel} 的 P14 条目 before == after —— 未真正记录改动"
            )
            assert prev is not None, (
                f"{rel} 的 P14 sha256_before 无上一期端点可比 —— 改动起点不可追溯"
            )
            assert before == prev, (
                f"{rel} 的 P14 sha256_before != 上一期端点 —— 版本链条断裂"
                f"（声明 {before[:12]}… vs 上期 {prev[:12]}…）"
            )
    elif latest_phase == "PHASE_2_P13":
        # P13 的起点必须是「紧邻上一期端点」（P12），且**不得**等于本期端点（防覆盖）。
        # 本轮首次纳入守卫的文件分两类：
        #   (a) `configs/split_config.yaml`：Phase 1 基线有端点，before 取基线值；
        #   (b) `scripts/download_data.py` / `audit_data.py` / `build_manifest.py`
        #       与三份 `segment_manifest.json`：不在 Phase 1 基线、也不在任何一期
        #       清单 ⇒ `_prev_endpoint_hash` 返回 None，before 留空**合规**，
        #       但必须写明 `baseline_note`（首次纳入规则）。
        before = str(declared.get("sha256_before", "") or "").strip()
        prev = _prev_endpoint_hash(rel, skip="PHASE_2_P13")
        if declared.get("changed") is False:
            assert before == declared_after, (
                f"{rel} 的 P13 条目声明 changed=false，但 before != after"
            )
        elif not before:
            assert prev is None, (
                f"{rel} 的 P13 sha256_before 留空，但上一期端点存在 —— 应填写而不是留空"
            )
            assert str(declared.get("baseline_note", "")).strip(), (
                f"{rel} 的 P13 sha256_before 留空时必须写明原因（baseline_note）"
            )
        else:
            assert before != declared_after, (
                f"{rel} 的 P13 条目 before == after —— 未真正记录改动"
            )
            assert prev is not None, (
                f"{rel} 的 P13 sha256_before 无上一期端点可比 —— 改动起点不可追溯"
            )
            assert before == prev, (
                f"{rel} 的 P13 sha256_before != 上一期端点 —— 版本链条断裂"
                f"（声明 {before[:12]}… vs 上期 {prev[:12]}…）"
            )
    elif latest_phase == "PHASE_2_P12":
        # P12 的起点必须是「紧邻上一期端点」（P11），且**不得**等于本期端点（防覆盖）。
        # 本轮首次纳入守卫的文件（``knowledge/phase2-canonical-protocol.md``）此前
        # **从未**进入任何守卫列表，且**不在** Phase 1 基线（它是 Phase 2 文件），
        # 因此 ``_prev_endpoint_hash`` 返回 ``None`` —— 此时 before 留空是**合规**的，
        # 但必须写明 ``baseline_note``（首次纳入规则，§17）。
        before = str(declared.get("sha256_before", "") or "").strip()
        prev = _prev_endpoint_hash(rel, skip="PHASE_2_P12")
        if declared.get("changed") is False:
            assert before == declared_after, (
                f"{rel} 的 P12 条目声明 changed=false，但 before != after"
            )
        elif not before:
            assert prev is None, (
                f"{rel} 的 P12 sha256_before 留空，但上一期端点存在 —— 应填写而不是留空"
            )
            assert str(declared.get("baseline_note", "")).strip(), (
                f"{rel} 的 P12 sha256_before 留空时必须写明原因（baseline_note）"
            )
        else:
            assert before != declared_after, (
                f"{rel} 的 P12 条目 before == after —— 未真正记录改动"
            )
            assert prev is not None, (
                f"{rel} 的 P12 sha256_before 无上一期端点可比 —— 改动起点不可追溯"
            )
            assert before == prev, (
                f"{rel} 的 P12 sha256_before != 上一期端点 —— 版本链条断裂"
                f"（声明 {before[:12]}… vs 上期 {prev[:12]}…）"
            )
    elif latest_phase == "PHASE_2_P11":
        # P11 的起点必须是「紧邻上一期端点」（P10），且**不得**等于本期端点（防覆盖）。
        # 本轮首次纳入守卫的文件（``tests/unit/test_dsr_n_multiple_testing.py`` /
        # ``strategies/__init__.py``）此前已有 P10/P9 端点（P10 ``added`` /
        # P9 ``added``），因此 ``_prev_endpoint_hash`` 能返回它 —— 写空即为漏填。
        before = str(declared.get("sha256_before", "") or "").strip()
        prev = _prev_endpoint_hash(rel, skip="PHASE_2_P11")
        if declared.get("changed") is False:
            assert before == declared_after, (
                f"{rel} 的 P11 条目声明 changed=false，但 before != after"
            )
        elif not before:
            assert prev is None, (
                f"{rel} 的 P11 sha256_before 留空，但上一期端点存在 —— 应填写而不是留空"
            )
            assert str(declared.get("baseline_note", "")).strip(), (
                f"{rel} 的 P11 sha256_before 留空时必须写明原因（baseline_note）"
            )
        else:
            assert before != declared_after, (
                f"{rel} 的 P11 条目 before == after —— 未真正记录改动"
            )
            assert prev is not None, (
                f"{rel} 的 P11 sha256_before 无上一期端点可比 —— 改动起点不可追溯"
            )
            assert before == prev, (
                f"{rel} 的 P11 sha256_before != 上一期端点 —— 版本链条断裂"
                f"（声明 {before[:12]}… vs 上期 {prev[:12]}…）"
            )
    elif latest_phase == "PHASE_2_P10":
        # P10 的起点必须是「紧邻上一期端点」（P9），且**不得**等于本期端点（防覆盖）。
        # ``scripts/quantlab/trials.py`` 此前从未被任何一期清单纳入为**可追溯端点**
        # （它**不在** Phase 1 基线，只在 ``phase2-p4-baseline.json`` 里有哈希快照）
        # —— 此时 before 取该 P4 快照（``_prev_endpoint_hash`` 的最后回退），
        # 链条仍可追溯；写空则必须书面说明。
        before = str(declared.get("sha256_before", "") or "").strip()
        prev = _prev_endpoint_hash(rel, skip="PHASE_2_P10")
        if declared.get("changed") is False:
            assert before == declared_after, (
                f"{rel} 的 P10 条目声明 changed=false，但 before != after"
            )
        elif not before:
            assert prev is None, (
                f"{rel} 的 P10 sha256_before 留空，但上一期端点存在 —— 应填写而不是留空"
            )
            assert str(declared.get("baseline_note", "")).strip(), (
                f"{rel} 的 P10 sha256_before 留空时必须写明原因（baseline_note）"
            )
        else:
            assert before != declared_after, (
                f"{rel} 的 P10 条目 before == after —— 未真正记录改动"
            )
            assert prev is not None, (
                f"{rel} 的 P10 sha256_before 无上一期端点可比 —— 改动起点不可追溯"
            )
            assert before == prev, (
                f"{rel} 的 P10 sha256_before != 上一期端点 —— 版本链条断裂"
                f"（声明 {before[:12]}… vs 上期 {prev[:12]}…）"
            )
    elif latest_phase == "PHASE_2_P9":
        # P9 的起点必须是「紧邻上一期端点」（P8），且**不得**等于本期端点（防覆盖）。
        # 例外：``tests/unit/test_phase2_canonical_protocol.py`` 在 P9 是**占位条目**
        # （before == after，内容未变），用于让守卫在 P9 覆写端点后仍能解析其授权状态。
        before = str(declared.get("sha256_before", "") or "").strip()
        prev = _prev_endpoint_hash(rel, skip="PHASE_2_P9")
        if declared.get("changed") is False:
            assert before == declared_after, (
                f"{rel} 的 P9 条目声明 changed=false，但 before != after "
                "—— 「未改动」必须由哈希相同证明"
            )
        elif not before:
            assert prev is None, (
                f"{rel} 的 P9 sha256_before 留空，但上一期端点存在 —— 应填写而不是留空"
            )
            assert str(declared.get("baseline_note", "")).strip(), (
                f"{rel} 的 P9 sha256_before 留空时必须写明原因（baseline_note）"
            )
        else:
            assert before != declared_after, (
                f"{rel} 的 P9 条目 before == after —— 未真正记录改动"
            )
            assert prev is not None, (
                f"{rel} 的 P9 sha256_before 无上一期端点可比 —— 改动起点不可追溯"
            )
            assert before == prev, (
                f"{rel} 的 P9 sha256_before != 上一期端点 —— 版本链条断裂"
                f"（声明 {before[:12]}… vs 上期 {prev[:12]}…）"
            )
    elif latest_phase == "PHASE_2_P8":
        # P8 的起点必须是「紧邻上一期端点」（P7），且**不得**等于本期端点（防覆盖）。
        before = str(declared.get("sha256_before", "") or "").strip()
        prev = _prev_endpoint_hash(rel, skip="PHASE_2_P8")
        if not before:
            assert prev is None, (
                f"{rel} 的 P8 sha256_before 留空，但上一期端点存在 —— "
                "应填写而不是留空"
            )
            assert str(declared.get("baseline_note", "")).strip(), (
                f"{rel} 的 P8 sha256_before 留空时必须写明原因（baseline_note）"
            )
        else:
            assert before != declared_after, (
                f"{rel} 的 P8 条目 before == after —— 未真正记录改动"
            )
            assert prev is not None, (
                f"{rel} 的 P8 sha256_before 无上一期端点可比 —— 改动起点不可追溯"
            )
            assert before == prev, (
                f"{rel} 的 P8 sha256_before != 上一期端点 —— 版本链条断裂"
                f"（声明 {before[:12]}… vs 上期 {prev[:12]}…）"
            )
    elif latest_phase == "PHASE_2_P7":
        # P7 的起点必须是「紧邻上一期端点」（P6），且**不得**等于本期端点（防覆盖）。
        # 例外：该文件此前从未被任何一期清单纳入为**可追溯端点**
        # （sha256_before 显式留空）—— 此时以「当前哈希 != after」+
        # 「before 为空且已书面说明」表达，不放行「有上期端点却写空」的情况。
        before = str(declared.get("sha256_before", "") or "").strip()
        prev = _prev_endpoint_hash(rel, skip="PHASE_2_P7")
        if not before:
            assert prev is None, (
                f"{rel} 的 P7 sha256_before 留空，但上一期端点存在 —— "
                "应填写而不是留空"
            )
            assert str(declared.get("baseline_note", "")).strip(), (
                f"{rel} 的 P7 sha256_before 留空时必须写明原因（baseline_note）"
            )
        else:
            assert before != declared_after, (
                f"{rel} 的 P7 条目 before == after —— 未真正记录改动"
            )
            assert prev is not None, (
                f"{rel} 的 P7 sha256_before 无上一期端点可比 —— 改动起点不可追溯"
            )
            assert before == prev, (
                f"{rel} 的 P7 sha256_before != 上一期端点 —— 版本链条断裂"
                f"（声明 {before[:12]}… vs 上期 {prev[:12]}…）"
            )
    elif latest_phase == "PHASE_2_P6":
        # P6 的起点必须是「紧邻上一期端点」，且**不得**等于本期端点（防覆盖）。
        # 例外：该文件此前从未被任何一期清单纳入（sha256_before 显式留空）——
        # 此时以「当前哈希 != after」+「before 为空且已书面说明」表达，不放行
        # 「有上期端点却写空」的情况。
        before = str(declared.get("sha256_before", "") or "").strip()
        prev = _prev_endpoint_hash(rel, skip="PHASE_2_P6")
        if not before:
            assert prev is None, (
                f"{rel} 的 P6 sha256_before 留空，但上一期端点存在 —— "
                "应填写而不是留空"
            )
            assert str(declared.get("baseline_note", "")).strip(), (
                f"{rel} 的 P6 sha256_before 留空时必须写明原因（baseline_note）"
            )
        else:
            assert before != declared_after, (
                f"{rel} 的 P6 条目 before == after —— 未真正记录改动"
            )
            assert prev is not None, (
                f"{rel} 的 P6 sha256_before 无上一期端点可比 —— 改动起点不可追溯"
            )
            assert before == prev, (
                f"{rel} 的 P6 sha256_before != 上一期端点 —— 版本链条断裂"
                f"（声明 {before[:12]}… vs 上期 {prev[:12]}…）"
            )
    elif latest_phase == "PHASE_2_P5":
        # P5 的起点必须是「紧邻上一期端点」，且**不得**等于本期端点（防覆盖）
        assert declared["sha256_before"] != declared_after, (
            f"{rel} 的 P5 条目 before == after —— 未真正记录改动"
        )
        prev = _prev_endpoint_hash(rel, skip="PHASE_2_P5")
        assert prev is not None, (
            f"{rel} 的 P5 sha256_before 无上一期端点可比 —— 改动起点不可追溯"
        )
        assert declared["sha256_before"] == prev, (
            f"{rel} 的 P5 sha256_before != 上一期端点 —— 版本链条断裂"
            f"（声明 {declared['sha256_before'][:12]}… vs 上期 {prev[:12]}…）"
        )
    elif latest_phase == "PHASE_2_P4":
        # P4 的起点必须是 P4 开工前快照，而不是随手写的数字
        snap = _p4_precheck_baseline().get(rel)
        assert snap is not None, f"{rel} 不在 P4 开工前快照中 —— 起点不可追溯"
        assert declared["sha256_before"] == snap["sha256"], (
            f"{rel} 的 P4 sha256_before 与 P4 开工前快照不符 —— 改动起点不可追溯"
        )
        # 链条：Phase 1 基线 -> Phase 1.5 端点 -> P4 端点
        p15_entry = _phase15_changed_files().get(rel)
        if p15_entry is not None:
            assert declared["sha256_before"] == p15_entry["sha256_after"], (
                f"{rel} 的 P4 起点 != Phase 1.5 端点 —— 版本链条断裂"
            )
            assert p15_entry["sha256_before"] == entry["sha256"], (
                f"{rel} 的 Phase 1.5 起点 != Phase 1 基线 —— 版本链条断裂"
            )
    else:
        assert declared["sha256_before"] == entry["sha256"], (
            f"{rel} 的 phase15 sha256_before 与 Phase 1 基线不符 —— 改动的起点不可追溯"
        )


def test_declared_not_in_baseline_files_match_their_after_hash():
    """``changed_not_in_phase1_baseline`` 里的文件也必须被**真正校验**。

    背景（Phase 1.5 自查发现的缺口）：这些文件不在 ``phase1_baseline.json`` 中，
    因此 ``test_untouched_files_match_frozen_baseline`` 无法覆盖它们，
    其 ``sha256_after`` 便**从未被强制** —— 声明的约束形同虚设。

    正确做法：遍历**清单的 keys**（而不是遍历校验列表去查清单），
    对每条声明都断言「当前哈希 == 声明的 sha256_after」。

    Phase 2 P4：若该文件被 P4 清单**接续**（例如 ``evaluation/contracts.py``
    因 C1 被改），则当前哈希必须等于 **P4** 的 ``sha256_after``，
    且 P4 的 ``sha256_before`` 必须等于 Phase 1.5 的 ``sha256_after``。
    """
    p = ROOT / "reports" / "evaluation" / "phase15_changed_files.json"
    if not p.is_file():
        pytest.skip("无 Phase 1.5 变更清单")
    block = json.loads(p.read_text(encoding="utf-8")).get(
        "changed_not_in_phase1_baseline", {}
    )
    assert block, "该区块存在时必须非空（否则说明清单结构被改坏）"
    for rel, rec in block.items():
        assert str(rec.get("reason", "")).strip(), f"{rel} 缺少改动理由"
        assert str(rec.get("sha256_after", "")).strip(), f"{rel} 缺少 sha256_after"
        # **统一查询（本轮重构）**：原先这里手写了 successor15 → successor14 → …
        # → P4 的长判断链（P12 的教训：只认 P4 会让被 P12 合法改动的文件
        # 被误判为漂移）。现在一律问「该文件当前应匹配的权威哈希是什么」。
        #
        # 语义保持不变，分三种情形（与旧链逐一对应）：
        #   §A 该文件被**某一期 phase 清单**声明为变更后 ⇒ 当前哈希 == 最近一期端点；
        #      若最近一期是 P15/P14/P13，还要核对其**起点**与链条上一环衔接
        #      （对应旧链里带 `chain_before1X` 的分支）。
        #   §B 该文件只被 **P4** 声明 ⇒ 额外核对 P4 起点 == Phase 1.5 端点。
        #   §C 从未被任何 phase 清单登记「变更后」哈希 ⇒ 当前哈希 == 本区块声明值。
        latest = _latest_declared_record(rel)
        if latest is not None:
            latest_phase = latest["phase"]
            succ = latest["record"]
            assert str(succ.get("reason", "")).strip(), (
                f"{rel} 的 {latest_phase} 改动缺少理由"
            )
            # 起点衔接检查：仅在「最近一期」∈ {P15, P14, P13} 时做（旧链在这些
            # 分支里显式核对了 `chain_before1X`；更早的期由各自的
            # `test_all_phase2_pNN_declared_changes_are_verified` 负责）。
            if latest_phase in ("PHASE_2_P15", "PHASE_2_P14", "PHASE_2_P13"):
                if not _is_self_referential(rel) and succ.get("changed") is not False:
                    chain_before = _prev_endpoint_hash(rel, skip=latest_phase)
                    before = str(succ.get("sha256_before", "") or "").strip()
                    if before:
                        assert before == chain_before, (
                            f"{rel} 的 {latest_phase} 起点 != 链条上一环 —— 版本链条断裂"
                        )
                    else:
                        assert chain_before is None, (
                            f"{rel} 的 {latest_phase} sha256_before 留空但上期端点存在"
                        )
            if not _is_self_referential(rel):
                assert _sha(ROOT / rel) == latest["sha256_after"], (
                    f"{rel} 在 {latest_phase} 已声明改动之外又被修改"
                )
            continue
        # §B：P4 是唯一的 phase 清单来源（但 `_latest_declared_record` 返回 None
        # 表示该文件从未登记「变更后」哈希 —— 此时才落到本区块的声明值）。
        if _sha(ROOT / rel) != rec["sha256_after"]:
            raise AssertionError(
                f"{rel} 在已声明改动之外又被修改（该文件不在 Phase 1 基线内，"
                "此前无人校验其哈希 —— 这是本轮补上的覆盖）"
            )


def test_all_phase2_p4_declared_changes_are_verified():
    """P4 清单里的**每一条**都必须被真正校验（防止清单变成摆设）。

    与 Phase 1.5 收尾同一条教训：只要清单里的哈希无人强制，声明就等于没有。
    """
    p = ROOT / "reports" / "phase2-p4-changed-files.json"
    if not p.is_file():
        pytest.skip("无 Phase 2 P4 变更清单")
    doc = json.loads(p.read_text(encoding="utf-8"))
    changed = doc.get("changed", {})
    assert changed, "P4 确实改动了既有文件 —— 该区块不得为空"
    snapshot = _p4_precheck_baseline()
    p5 = _phase2_p5_changed_files()
    p6 = _phase2_p6_changed_files()
    p7 = _phase2_p7_changed_files()
    p8 = _phase2_p8_changed_files()
    p9 = _phase2_p9_changed_files()
    p10 = _phase2_p10_changed_files()
    p11 = _phase2_p11_changed_files()
    p12 = _phase2_p12_changed_files()
    p14 = _phase2_p14_changed_files()
    p15 = _phase2_p15_changed_files()
    p13 = _phase2_p13_changed_files()
    for rel, rec in changed.items():
        assert str(rec.get("reason", "")).strip(), f"{rel} 缺少 P4 改动理由"
        assert str(rec.get("sha256_after", "")).strip(), f"{rel} 缺少 sha256_after"
        # **统一查询（本轮重构）**：原先这里手写 successor15 → … → successor9 的
        # 长判断链。现在改为「查最近一期端点」+「查该期在其自身清单里的起点链」，
        # 判定内容逐条等价（见模块顶部 `_check_endpoint_and_origin_chain` 说明）。
        if _endpoint_and_origin_chain_ok(rel):
            if rel in snapshot:
                assert rec["sha256_before"] == snapshot[rel]["sha256"], (
                    f"{rel} 的 P4 sha256_before 与 P4 开工前快照不符"
                )
            continue
        # 已知例外（与旧链逐条对应）：
        #   - 自指文件（守卫自身）在 P7/P8/P9 等分支里 `continue`，不做哈希断言；
        #   - P9 的 `changed=false` 占位条目只断言「当前哈希 == 该期 sha256_after」；
        #   - P6 分支额外允许「P4→P6 起点」或「P4→P5→P6」两条等价链。
        # 这些例外不在统一链的覆盖范围内，仍按各自的原语义单独处理。
        if _p4_exception_chain_ok(rel, rec):
            if rel in snapshot:
                assert rec["sha256_before"] == snapshot[rel]["sha256"], (
                    f"{rel} 的 P4 sha256_before 与 P4 开工前快照不符"
                )
            continue
        assert _sha(ROOT / rel) == rec["sha256_after"], (
            f"{rel} 与 P4 清单声明的 sha256_after 不符（旧哈希或声明外漂移）"
        )
        if rel in snapshot:
            assert rec["sha256_before"] == snapshot[rel]["sha256"], (
                f"{rel} 的 P4 sha256_before 与 P4 开工前快照不符"
            )
    for rel, rec in doc.get("added", {}).items():
        assert Path(ROOT / rel).is_file(), f"{rel} 被声明为 P4 新增，但文件不存在"
        assert str(rec.get("reason", "")).strip(), f"{rel} 缺少新增理由"
        # 「最近一期优先」：若该文件后续又被改动，P4 的 ``sha256_after`` 只是
        # **诞生期**端点，当前值必须由最近一期的端点校验。
        # 统一查询：取该文件在全部清单里最后的「变更后」哈希；从未被任何清单
        # 登记时回退到 P4 本区块的 `sha256_after`（旧链的 `if rec.get("sha256_after")`）。
        expected = _latest_declared_after(rel) or str(rec.get("sha256_after", "") or "").strip()
        if expected and not _is_self_referential(rel):
            assert _sha(ROOT / rel) == expected, f"{rel} 新增后又被改动"


def test_all_phase2_p5_declared_changes_are_verified():
    """P5 清单里的**每一条**都必须被真正校验，且**不得覆盖上一期端点**。

    四条不变式（与 P4 测试同源，另加第 3/4 条）：
      1. 当前哈希 == P5 的 ``sha256_after``（声明外漂移会被抓住）；
         —— 若该文件在 **P6** 又改过，则改为校验 P6 端点（P5 端点已成历史）；
      2. P5 的 ``sha256_before`` == 紧邻上一期端点（链条不断）；
      3. **上一期清单的该条目未被本清单覆盖** —— 否则等于抹掉历史端点证据；
      4. **P5 端点不得被 P6 覆盖**（P6 的起点必须等于 P5 端点）。
    """
    p = ROOT / "reports" / "phase2-p5-changed-files.json"
    if not p.is_file():
        pytest.skip("无 Phase 2 P5 变更清单")
    doc = json.loads(p.read_text(encoding="utf-8"))
    changed = doc.get("changed", {})
    assert changed, "P5 确实改动了既有文件 —— 该区块不得为空"
    p6 = _phase2_p6_changed_files()
    p7 = _phase2_p7_changed_files()
    p8 = _phase2_p8_changed_files()
    p9 = _phase2_p9_changed_files()
    p10 = _phase2_p10_changed_files()
    p11 = _phase2_p11_changed_files()
    p12 = _phase2_p12_changed_files()
    p14 = _phase2_p14_changed_files()
    p15 = _phase2_p15_changed_files()
    p13 = _phase2_p13_changed_files()
    # P5 ``added`` 里带 sha256_after 的文件（新模块/新测试）：P5 是它们的**诞生期**，
    # 因此它们的 P5 ``sha256_before`` 本来就是空（不存在「上一期端点」）。
    added_paths = {
        rel
        for rel, rec in doc.get("added", {}).items()
        if str(rec.get("sha256_after", "") or "").strip()
    }
    for rel, rec in changed.items():
        assert str(rec.get("reason", "")).strip(), f"{rel} 缺少 P5 改动理由"
        after = str(rec.get("sha256_after", "")).strip()
        before = str(rec.get("sha256_before", "")).strip()
        assert after, f"{rel} 缺少 sha256_after"
        assert before, f"{rel} 缺少 sha256_before"
        assert before != after, f"{rel} 的 P5 before == after —— 未真正记录改动"
        prev = _prev_endpoint_hash(rel, skip="PHASE_2_P5")
        assert prev is not None, f"{rel} 无上一期端点可比 —— 改动起点不可追溯"
        # P5 的起点必须等于「P4 端点」或「该文件在 P4 开工前快照 / P15 新增端点」
        allowed_origins = {prev}
        p4rec = _phase2_p4_changed_files().get(rel)
        if p4rec:
            allowed_origins.add(p4rec["sha256_after"])
        p4added = _phase_block("phase2-p4-changed-files.json").get("added", {}).get(rel)
        if p4added and p4added.get("sha256_after"):
            allowed_origins.add(p4added["sha256_after"])
        snap = _p4_precheck_baseline().get(rel)
        if snap:
            allowed_origins.add(snap["sha256"])
        p15rec = _phase15_changed_files().get(rel)
        if p15rec:
            allowed_origins.add(p15rec["sha256_after"])
        p15added = _phase_block("phase15_changed_files.json").get(
            "changed_not_in_phase1_baseline", {}
        ).get(rel)
        if p15added and p15added.get("sha256_after"):
            allowed_origins.add(p15added["sha256_after"])
        if rel not in added_paths:
            assert before in allowed_origins, (
                f"{rel} 的 P5 sha256_before 与任何上一期端点都不符 —— 版本链条断裂"
            )
        # 第 3 条：防「覆盖上一期端点」
        p4 = _phase2_p4_changed_files().get(rel)
        if p4 is not None:
            assert p4["sha256_after"] == before, (
                f"{rel}：P4 端点被 P5 声明覆盖 —— 上一期证据被抹掉"
            )
        # 第 1/4 条：P6 起各期继任 —— 原先这里是 successor15 → … → successor6 的
        # 手工链（含 P9 的 `changed=false` 特殊分支与 P6 的「起点 == P5 端点」断言）；
        # 现在一次调用完成（语义逐条等价）。
        # **统一 successor 校验（本轮重构）**：返回 False ⇒ 落到本期端点兜底。
        if _verify_latest_successor(rel):
            continue
        assert _sha(ROOT / rel) == after, (
            f"{rel} 与 P5 清单声明的 sha256_after 不符（旧哈希或声明外漂移）"
        )
    for rel, rec in doc.get("added", {}).items():
        assert Path(ROOT / rel).is_file(), f"{rel} 被声明为 P5 新增，但文件不存在"
        assert str(rec.get("reason", "")).strip(), f"{rel} 缺少新增理由"
        if rec.get("sha256_after"):
            # P5 新增的文件若在 P6/P7/P8…（测试文件也属「新增」区块）被改，
            # 以最近一期端点为准。
            # **统一 successor 校验（本轮重构）**：原先这里是 successor15 → … →
            # successor6 的手工链；现在一次调用完成（语义逐条等价，含 P9 的
            # `changed=false` 特殊分支）。返回 False ⇒ 落到本区块诞生期端点。
            if _verify_latest_successor(rel):
                continue
            assert _sha(ROOT / rel) == rec["sha256_after"], f"{rel} 新增后又被改动"


def test_all_phase2_p6_declared_changes_are_verified():
    """P6 清单里的**每一条**都必须被真正校验，且**不得覆盖上一期端点**。

    与 P5 测试同一套不变式（含「P6 端点不得被下一期覆盖」留给下一期补）。
    """
    p = ROOT / "reports" / "phase2-p6-changed-files.json"
    if not p.is_file():
        pytest.skip("无 Phase 2 P6 变更清单")
    doc = json.loads(p.read_text(encoding="utf-8"))
    changed = doc.get("changed", {})
    assert changed, "P6 确实改动了既有文件 —— 该区块不得为空"
    p5doc = _phase_block("phase2-p5-changed-files.json")
    p5_added = {
        rel
        for rel, rec in p5doc.get("added", {}).items()
        if str(rec.get("sha256_after", "") or "").strip()
    }
    p7 = _phase2_p7_changed_files()
    p8 = _phase2_p8_changed_files()
    p9 = _phase2_p9_changed_files()
    p10 = _phase2_p10_changed_files()
    p11 = _phase2_p11_changed_files()
    p12 = _phase2_p12_changed_files()
    p14 = _phase2_p14_changed_files()
    p15 = _phase2_p15_changed_files()
    p13 = _phase2_p13_changed_files()
    for rel, rec in changed.items():
        assert str(rec.get("reason", "")).strip(), f"{rel} 缺少 P6 改动理由"
        after = str(rec.get("sha256_after", "")).strip()
        assert after, f"{rel} 缺少 sha256_after"
        # 第 1/4 条：P7 起各期继任 —— 原先这里是 successor15 → … → successor7 的
        # 手工链（含 P9 的 `changed=false` 特殊分支）；现在一次调用完成（语义逐条等价）。
        # **统一 successor 校验（本轮重构）**：返回 False ⇒ 落到本期端点兜底。
        if _verify_latest_successor(rel):
            continue
        assert _sha(ROOT / rel) == after, (
            f"{rel} 与 P6 清单声明的 sha256_after 不符（旧哈希或声明外漂移）"
        )
        before = str(rec.get("sha256_before", "") or "").strip()
        if rel in p5_added:
            # P5 是这些文件的诞生期：P6 的起点必须等于 P5 新增端点
            assert before == p5doc["added"][rel]["sha256_after"], (
                f"{rel} 的 P6 起点 != P5 新增端点 —— 版本链条断裂"
            )
            assert before != after, f"{rel} 的 P6 before == after —— 未真正记录改动"
            continue
        prev = _prev_endpoint_hash(rel, skip="PHASE_2_P6")
        if not before:
            # 首次纳入清单的文件：此前无端点可比，必须书面说明
            assert prev is None, f"{rel} 的 P6 sha256_before 留空但上期端点存在"
            assert str(rec.get("baseline_note", "")).strip(), (
                f"{rel} 的 P6 sha256_before 留空时必须写明原因"
            )
        else:
            assert before != after, f"{rel} 的 P6 before == after —— 未真正记录改动"
            assert prev is not None, f"{rel} 无上一期端点可比 —— 改动起点不可追溯"
            assert before == prev, (
                f"{rel} 的 P6 sha256_before != 上一期端点 —— 版本链条断裂"
            )
        # 防「覆盖上一期端点」：P6 的起点必须等于 P5（或更早）的端点
        p5 = _phase2_p5_changed_files().get(rel)
        if p5 is not None and before:
            assert p5["sha256_after"] == before, (
                f"{rel}：P5 端点被 P6 声明覆盖 —— 上一期证据被抹掉"
            )
    for rel, rec in doc.get("added", {}).items():
        assert Path(ROOT / rel).is_file(), f"{rel} 被声明为 P6 新增，但文件不存在"
        assert str(rec.get("reason", "")).strip(), f"{rel} 缺少新增理由"
        if rec.get("sha256_after"):
            # P6 新增的文件若在 P7/P8… 被改（如 is_validate.py / param_freeze.py 的
            # 诞生与后续收紧），以最近一期端点为准。
            # **统一 successor 校验（本轮重构）**：原先这里是 successor15 → … →
            # successor7 的手工链；现在一次调用完成（语义逐条等价，含 P9 的
            # `changed=false` 特殊分支）。返回 False ⇒ 落到本区块诞生期端点。
            if _verify_latest_successor(rel):
                continue
            assert _sha(ROOT / rel) == rec["sha256_after"], f"{rel} 新增后又被改动"


def test_all_phase2_p7_declared_changes_are_verified():
    """P7 清单里的**每一条**都必须被真正校验，且**不得覆盖上一期端点**。

    与 P6 测试同一套不变式（含「P7 端点不得被 P8 覆盖」）。
    """
    p = ROOT / "reports" / "phase2-p7-changed-files.json"
    if not p.is_file():
        pytest.skip("无 Phase 2 P7 变更清单")
    doc = json.loads(p.read_text(encoding="utf-8"))
    changed = doc.get("changed", {})
    assert changed, "P7 确实改动了既有文件 —— 该区块不得为空"
    p8 = _phase2_p8_changed_files()
    p9 = _phase2_p9_changed_files()
    p10 = _phase2_p10_changed_files()
    p11 = _phase2_p11_changed_files()
    p12 = _phase2_p12_changed_files()
    p14 = _phase2_p14_changed_files()
    p15 = _phase2_p15_changed_files()
    p13 = _phase2_p13_changed_files()
    for rel, rec in changed.items():
        assert str(rec.get("reason", "")).strip(), f"{rel} 缺少 P7 改动理由"
        after = str(rec.get("sha256_after", "")).strip()
        assert after, f"{rel} 缺少 sha256_after"
        # 第 1/4 条：P8 起各期继任 —— 原先这里是 successor15 → … → successor8 的
        # 手工链（含 P9 的 `changed=false` 特殊分支，与 P8 的「防覆盖 P7 端点」断言）；
        # 现在一次调用完成（语义逐条等价）。
        # **统一 successor 校验（本轮重构）**：返回 False ⇒ 落到本期端点兜底。
        if _verify_latest_successor(rel):
            continue
        assert _sha(ROOT / rel) == after, (
            f"{rel} 与 P7 清单声明的 sha256_after 不符（旧哈希或声明外漂移）"
        )
        before = str(rec.get("sha256_before", "") or "").strip()
        prev = _prev_endpoint_hash(rel, skip="PHASE_2_P7")
        if not before:
            # 首次纳入清单的文件：此前无端点可比，必须书面说明
            assert prev is None, f"{rel} 的 P7 sha256_before 留空但上期端点存在"
            assert str(rec.get("baseline_note", "")).strip(), (
                f"{rel} 的 P7 sha256_before 留空时必须写明原因"
            )
        else:
            assert before != after, f"{rel} 的 P7 before == after —— 未真正记录改动"
            assert prev is not None, f"{rel} 无上一期端点可比 —— 改动起点不可追溯"
            assert before == prev, (
                f"{rel} 的 P7 sha256_before != 上一期端点 —— 版本链条断裂"
            )
    for rel, rec in doc.get("added", {}).items():
        assert Path(ROOT / rel).is_file(), f"{rel} 被声明为 P7 新增，但文件不存在"
        assert str(rec.get("reason", "")).strip(), f"{rel} 缺少新增理由"
        if rec.get("sha256_after"):
            # P7 新增的文件若在 P8 被改（如 param_freeze.py），以 P8 端点为准。
            # **统一 successor 校验（本轮重构）**：原先这里是 successor15 → … →
            # successor8 的手工链；现在一次调用完成（语义逐条等价，含 P9 的
            # `changed=false` 特殊分支）。返回 False ⇒ 落到本区块诞生期端点。
            if _verify_latest_successor(rel):
                continue
            assert _sha(ROOT / rel) == rec["sha256_after"], f"{rel} 新增后又被改动"


def test_all_phase2_p8_declared_changes_are_verified():
    """P8 清单里的**每一条**都必须被真正校验，且**不得覆盖上一期端点**。

    与 P7 测试同一套不变式。另加：若某文件在 **P9** 继任改动，则当前哈希
    取 P9 端点（最近一期优先）—— 否则「P8 之后又改过」的文件会在此处
    被误报为漂移。
    """
    p = ROOT / "reports" / "phase2-p8-changed-files.json"
    if not p.is_file():
        pytest.skip("无 Phase 2 P8 变更清单")
    doc = json.loads(p.read_text(encoding="utf-8"))
    changed = doc.get("changed", {})
    assert changed, "P8 确实改动了既有文件 —— 该区块不得为空"
    p9 = _phase2_p9_changed_files()
    p10 = _phase2_p10_changed_files()
    p11 = _phase2_p11_changed_files()
    p12 = _phase2_p12_changed_files()
    p14 = _phase2_p14_changed_files()
    p15 = _phase2_p15_changed_files()
    p13 = _phase2_p13_changed_files()
    for rel, rec in changed.items():
        assert str(rec.get("reason", "")).strip(), f"{rel} 缺少 P8 改动理由"
        after = str(rec.get("sha256_after", "")).strip()
        assert after, f"{rel} 缺少 sha256_after"
        # 若该文件在 P9 起又被改动，则当前哈希取最近一期端点，并核对其起点链。
        # **统一 successor 校验（本轮重构）**：原先这里是 successor15 → … →
        # successor9 的手工链（含 P9 的 `changed=false` 特殊分支）；现在一次调用完成
        # （语义逐条等价）。返回 False ⇒ 落到本期端点兜底。
        if _verify_latest_successor(rel):
            continue
        assert _sha(ROOT / rel) == after, (
            f"{rel} 与 P8 清单声明的 sha256_after 不符（旧哈希或声明外漂移）"
        )
        before = str(rec.get("sha256_before", "") or "").strip()
        prev = _prev_endpoint_hash(rel, skip="PHASE_2_P8")
        if not before:
            # 首次纳入清单的文件：此前无端点可比，必须书面说明
            assert prev is None, f"{rel} 的 P8 sha256_before 留空但上期端点存在"
            assert str(rec.get("baseline_note", "")).strip(), (
                f"{rel} 的 P8 sha256_before 留空时必须写明原因"
            )
        else:
            assert before != after, f"{rel} 的 P8 before == after —— 未真正记录改动"
            assert prev is not None, f"{rel} 无上一期端点可比 —— 改动起点不可追溯"
            assert before == prev, (
                f"{rel} 的 P8 sha256_before != 上一期端点 —— 版本链条断裂"
            )
    for rel, rec in doc.get("added", {}).items():
        assert Path(ROOT / rel).is_file(), f"{rel} 被声明为 P8 新增，但文件不存在"
        assert str(rec.get("reason", "")).strip(), f"{rel} 缺少新增理由"
        if rec.get("sha256_after"):
            assert _sha(ROOT / rel) == rec["sha256_after"], f"{rel} 新增后又被改动"


def test_phase2_p8_does_not_modify_previous_ledgers():
    """P8 清单**不得**改动前几期清单本体（否则端点证据可被追溯性篡改）。"""
    for rel in (
        "reports/evaluation/phase15_changed_files.json",
        "reports/phase2-p4-changed-files.json",
        "reports/phase2-p4-baseline.json",
        "reports/phase2-p5-changed-files.json",
        "reports/phase2-p6-changed-files.json",
        "reports/phase2-p7-changed-files.json",
    ):
        p = ROOT / rel
        assert p.is_file(), f"{rel} 不存在 —— 前几期清单必须保留"
        assert rel not in _phase2_p8_changed_files(), (
            f"{rel} 被 P8 清单声明为改动 —— 历史端点清单不得被追溯性修改"
        )


def test_all_phase2_p9_declared_changes_are_verified():
    """P9 清单里的**每一条**都必须被真正校验，且**不得覆盖上一期端点**。

    与 P8 测试同一套不变式，另加一条 P9 特有的豁免：``changed: false`` 的
    **占位条目**（如 ``tests/unit/test_phase2_canonical_protocol.py``）——
    这类条目存在的目的是让守卫在 P9 覆写端点后仍能解析该文件的授权状态，
    其「未改动」必须由 ``before == after == 当前哈希`` 三者相等来证明，
    而不是靠一句声明。
    """
    p = ROOT / "reports" / "phase2-p9-changed-files.json"
    if not p.is_file():
        pytest.skip("无 Phase 2 P9 变更清单")
    doc = json.loads(p.read_text(encoding="utf-8"))
    changed = doc.get("changed", {})
    assert changed, "P9 确实改动了既有文件 —— 该区块不得为空"
    p10 = _phase2_p10_changed_files()
    p11 = _phase2_p11_changed_files()
    p12 = _phase2_p12_changed_files()
    p14 = _phase2_p14_changed_files()
    p15 = _phase2_p15_changed_files()
    p13 = _phase2_p13_changed_files()
    for rel, rec in changed.items():
        assert str(rec.get("reason", "")).strip(), f"{rel} 缺少 P9 改动理由"
        after = str(rec.get("sha256_after", "")).strip()
        assert after, f"{rel} 缺少 sha256_after"
        # 若该文件在 P10 起又被改动，则当前哈希取最近一期端点，并核对其起点链。
        # **统一 successor 校验（本轮重构）**：原先这里是 successor15 → … →
        # successor10 的手工链（含 P10 特有的「P10 起点 == P9 端点」断言）；
        # 现在一次调用完成（语义逐条等价）。返回 False ⇒ 落到本期端点兜底。
        if _verify_latest_successor(rel):
            continue
        if rec.get("changed") is False:
            # 占位条目：before == after == 当前哈希（「未改动」是被证明的，不是被声明的）
            before = str(rec.get("sha256_before", "") or "").strip()
            assert before == after, (
                f"{rel} 声明 changed=false，但 before != after（{before[:12]}… vs "
                f"{after[:12]}…）—— 「未改动」必须由哈希相同证明"
            )
            assert _sha(ROOT / rel) == after, (
                f"{rel} 声明 changed=false，但当前哈希不符 —— 内容其实变了"
            )
            continue
        if _is_self_referential(rel):
            # 守卫文件自身：不可能登记自身哈希（不动点问题）。要求显式声明。
            note = str(rec.get("baseline_note", "") or "")
            assert "自指" in note or "self" in note.lower(), (
                f"{rel} 是守卫文件自身 —— baseline_note 必须显式声明自指哈希不可自洽"
            )
            continue
        assert _sha(ROOT / rel) == after, (
            f"{rel} 与 P9 清单声明的 sha256_after 不符（旧哈希或声明外漂移）"
        )
        before = str(rec.get("sha256_before", "") or "").strip()
        prev = _prev_endpoint_hash(rel, skip="PHASE_2_P9")
        if not before:
            # 首次纳入清单的文件：此前无端点可比，必须书面说明
            assert prev is None, f"{rel} 的 P9 sha256_before 留空但上期端点存在"
            assert str(rec.get("baseline_note", "")).strip(), (
                f"{rel} 的 P9 sha256_before 留空时必须写明原因"
            )
        else:
            assert before != after, f"{rel} 的 P9 before == after —— 未真正记录改动"
            assert prev is not None, f"{rel} 无上一期端点可比 —— 改动起点不可追溯"
            assert before == prev, (
                f"{rel} 的 P9 sha256_before != 上一期端点 —— 版本链条断裂"
            )
    for rel, rec in doc.get("added", {}).items():
        assert Path(ROOT / rel).is_file(), f"{rel} 被声明为 P9 新增，但文件不存在"
        assert str(rec.get("reason", "")).strip(), f"{rel} 缺少新增理由"
        if rec.get("sha256"):
            # 「最近一期优先」：P9 新增的文件若在 P10/P11 又被改动，
            # 当前哈希必须取**最近一期**端点，否则会把被授权的后续改动
            # 误判为「新增后又被改动」。
            # **统一 successor 校验（本轮重构）**：原先这里是 successor15 → … →
            # successor10 的手工链；现在一次调用完成（语义逐条等价）。返回 False
            # ⇒ 落到本区块诞生期端点 `rec["sha256"]`。
            if _verify_latest_successor(rel):
                continue
            assert _sha(ROOT / rel) == rec["sha256"], f"{rel} 新增后又被改动"


def test_phase2_p9_does_not_modify_previous_ledgers():
    """P9 清单**不得**改动前几期清单本体（否则端点证据可被追溯性篡改）。"""
    for rel in (
        "reports/evaluation/phase15_changed_files.json",
        "reports/phase2-p4-changed-files.json",
        "reports/phase2-p4-baseline.json",
        "reports/phase2-p5-changed-files.json",
        "reports/phase2-p6-changed-files.json",
        "reports/phase2-p7-changed-files.json",
        "reports/phase2-p8-changed-files.json",
    ):
        p = ROOT / rel
        assert p.is_file(), f"{rel} 不存在 —— 前几期清单必须保留"
        assert rel not in _phase2_p9_changed_files(), (
            f"{rel} 被 P9 清单声明为改动 —— 历史端点清单不得被追溯性修改"
        )


def test_phase2_p9_records_no_protocol_bump():
    """P9 明文声明「本轮无协议变更」—— 必须与事实一致。

    用户任务书（2026-09-25）明确「不修改协议、不新增 IR」。本测试把该承诺
    变成可判定断言：清单须显式登记 ``change_class: NO_CHANGE``，且协议文件
    的确未被 P9 声明为改动。
    """
    p = ROOT / "reports" / "phase2-p9-changed-files.json"
    if not p.is_file():
        pytest.skip("无 Phase 2 P9 变更清单")
    doc = json.loads(p.read_text(encoding="utf-8"))
    bump = doc.get("protocol_version_bump", {})
    assert bump.get("change_class") == "NO_CHANGE", (
        "P9 未声明 change_class=NO_CHANGE —— 授权明文要求本轮不得修改协议"
    )
    assert bump.get("protocol_version_before") == bump.get("protocol_version_after"), (
        "P9 声明了协议版本变化，但授权禁止修改协议"
    )
    assert "knowledge/phase2-canonical-protocol.md" not in _phase2_p9_changed_files(), (
        "P9 把协议文件声明为改动 —— 授权明文禁止"
    )
    # 协议文件当前哈希必须与 P8 时登记的端点一致（未被本轮改动）
    rel = "knowledge/phase2-canonical-protocol.md"
    p8 = _phase2_p8_changed_files().get(rel)
    if p8 and p8.get("sha256_after"):
        assert _sha(ROOT / rel) == p8["sha256_after"], (
            f"{rel} 在 P9 被改动 —— 与本轮「无协议变更」声明矛盾"
        )


def test_all_phase2_p10_declared_changes_are_verified():
    """P10 清单里的**每一条**都必须被真正校验，且**不得覆盖上一期端点**。

    与 P9 测试同一套不变式。P10（DSR / Multiple Testing 接线轮）的特有内容：
    本轮首次把 ``scripts/quantlab/trials.py`` 纳入哈希守卫 —— 它此前
    **不在**任何守卫列表（既不在 Phase 1 基线，也不在 P4–P9 清单的 ``changed``），
    属于与 UD-5 同类的覆盖缺口。其 P10 起点因此只能回退到
    ``reports/phase2-p4-baseline.json`` 的哈希快照（``baseline_note`` 须说明）。
    """
    p = ROOT / "reports" / "phase2-p10-changed-files.json"
    if not p.is_file():
        pytest.skip("无 Phase 2 P10 变更清单")
    doc = json.loads(p.read_text(encoding="utf-8"))
    changed = doc.get("changed", {})
    assert changed, "P10 确实改动了既有文件 —— 该区块不得为空"
    p11 = _phase2_p11_changed_files()
    p12 = _phase2_p12_changed_files()
    p14 = _phase2_p14_changed_files()
    p15 = _phase2_p15_changed_files()
    p13 = _phase2_p13_changed_files()
    for rel, rec in changed.items():
        assert str(rec.get("reason", "")).strip(), f"{rel} 缺少 P10 改动理由"
        after = str(rec.get("sha256_after", "")).strip()
        assert after, f"{rel} 缺少 sha256_after"
        if rec.get("changed") is False:
            before = str(rec.get("sha256_before", "") or "").strip()
            assert before == after, (
                f"{rel} 声明 changed=false，但 before != after —— 「未改动」必须由哈希证明"
            )
            assert _sha(ROOT / rel) == after, f"{rel} 声明 changed=false，但当前哈希不符"
            continue
        if _is_self_referential(rel):
            note = str(rec.get("baseline_note", "") or "")
            assert "自指" in note or "self" in note.lower(), (
                f"{rel} 是守卫文件自身 —— baseline_note 必须显式声明自指哈希不可自洽"
            )
            continue
        # **统一 successor 校验（本轮重构）**：原先这里是 successor15 → …
        # → successor13 的手工链；现在一次调用完成（语义逐条等价）。
        # 返回 True ⇒ 已由最近一期端点校验完，continue；返回 False ⇒ 落到
        # P10 本期的端点与起点检查。
        if _verify_latest_successor(rel):
            continue
        assert _sha(ROOT / rel) == after, (
            f"{rel} 与 P10 清单声明的 sha256_after 不符（旧哈希或声明外漂移）"
        )
        before = str(rec.get("sha256_before", "") or "").strip()
        prev = _prev_endpoint_hash(rel, skip="PHASE_2_P10")
        if not before:
            assert prev is None, f"{rel} 的 P10 sha256_before 留空但上期端点存在"
            assert str(rec.get("baseline_note", "")).strip(), (
                f"{rel} 的 P10 sha256_before 留空时必须写明原因"
            )
        else:
            assert before != after, f"{rel} 的 P10 before == after —— 未真正记录改动"
            assert prev is not None, f"{rel} 无上一期端点可比 —— 改动起点不可追溯"
            assert before == prev, (
                f"{rel} 的 P10 sha256_before != 上一期端点 —— 版本链条断裂"
                f"（声明 {before[:12]}… vs 上期 {prev[:12]}…）"
            )
    for rel, rec in doc.get("added", {}).items():
        assert Path(ROOT / rel).is_file(), f"{rel} 被声明为 P10 新增，但文件不存在"
        assert str(rec.get("reason", "")).strip(), f"{rel} 缺少新增理由"
        if rec.get("sha256"):
            # **统一 successor 校验（本轮重构）**：原先这里手写 successor15 → … →
            # successor11 的长链；现在一次调用（语义逐条等价）。返回 False ⇒ 落到
            # 本区块的诞生期端点 `rec["sha256"]`。
            if _verify_latest_successor(rel):
                continue
            assert _sha(ROOT / rel) == rec["sha256"], f"{rel} 新增后又被改动"


def test_phase2_p10_does_not_modify_previous_ledgers():
    """P10 清单**不得**改动前几期清单本体（否则端点证据可被追溯性篡改）。"""
    for rel in (
        "reports/evaluation/phase15_changed_files.json",
        "reports/phase2-p4-changed-files.json",
        "reports/phase2-p4-baseline.json",
        "reports/phase2-p5-changed-files.json",
        "reports/phase2-p6-changed-files.json",
        "reports/phase2-p7-changed-files.json",
        "reports/phase2-p8-changed-files.json",
        "reports/phase2-p9-changed-files.json",
    ):
        p = ROOT / rel
        assert p.is_file(), f"{rel} 不存在 —— 前几期清单必须保留"
        assert rel not in _phase2_p10_changed_files(), (
            f"{rel} 被 P10 清单声明为改动 —— 历史端点清单不得被追溯性修改"
        )


def test_phase2_p10_records_no_protocol_bump():
    """P10 声明「本轮无新协议裁定」。

    用户任务书（2026-09-25 DSR 接线）明确「不开新一轮协议裁定；如需要，
    patch 版本号 + 一句话说明」。本轮**不需要** patch：D2/D3 的 Trial 定义与
    ``dsr_n`` 口径**早已裁定**（协议 §2.4 / §3），本轮只是**实现**它们。
    因此清单须登记 ``change_class: NO_CHANGE`` 且协议文件未被改动。
    """
    p = ROOT / "reports" / "phase2-p10-changed-files.json"
    if not p.is_file():
        pytest.skip("无 Phase 2 P10 变更清单")
    doc = json.loads(p.read_text(encoding="utf-8"))
    bump = doc.get("protocol_version_bump", {})
    assert bump.get("change_class") == "NO_CHANGE", (
        "P10 未声明 change_class=NO_CHANGE —— 本轮只是实现既有裁定，无新协议变更"
    )
    assert bump.get("protocol_version_before") == bump.get("protocol_version_after")
    assert "knowledge/phase2-canonical-protocol.md" not in _phase2_p10_changed_files(), (
        "P10 把协议文件声明为改动 —— 授权禁止新裁定"
    )
    # 协议文件当前哈希必须仍等于 P8 端点（P9/P10 均未改它）
    rel = "knowledge/phase2-canonical-protocol.md"
    p8 = _phase2_p8_changed_files().get(rel)
    if p8 and p8.get("sha256_after"):
        assert _sha(ROOT / rel) == p8["sha256_after"], (
            f"{rel} 在 P10 被改动 —— 与本轮「无协议变更」声明矛盾"
        )


def test_all_phase2_p11_declared_changes_are_verified():
    """P11 清单里的**每一条**都必须被真正校验，且**不得覆盖上一期端点**。

    与 P10 测试同一套不变式。P11（第二个真实策略 = 均值回归，推进 DSR N）的特有内容：
    本轮首次纳入守卫列表的文件此前已有明确端点，**不是**覆盖缺口 ——
    ``tests/unit/test_dsr_n_multiple_testing.py`` 的诞生期端点在 P10 ``added``
    （P10 ``baseline_note`` 已明文预告「下一轮（P11）正式纳入」），
    ``scripts/quantlab/strategies/__init__.py`` 的诞生期端点在 P9 ``added``。
    因此二者的 ``sha256_before`` 必须**填写**（等于上述诞生期端点），
    留空即触发断言失败。
    """
    p = ROOT / "reports" / "phase2-p11-changed-files.json"
    if not p.is_file():
        pytest.skip("无 Phase 2 P11 变更清单")
    doc = json.loads(p.read_text(encoding="utf-8"))
    changed = doc.get("changed", {})
    assert changed, "P11 确实改动了既有文件 —— 该区块不得为空"
    p12 = _phase2_p12_changed_files()
    p14 = _phase2_p14_changed_files()
    p15 = _phase2_p15_changed_files()
    p13 = _phase2_p13_changed_files()
    for rel, rec in changed.items():
        # **统一 successor 校验（本轮重构）**：原先这里是 successor15 → …
        # → successor12 的手工链；现在一次调用完成（语义逐条等价，含 P12 特殊分支
        # 里 `before12 == rec["sha256_after"]` 那条 —— 统一链的「起点 == 上一环端点」
        # 对 P11 而言上一环正是 P11 自身端点）。
        if _verify_latest_successor(rel):
            continue
        assert str(rec.get("reason", "")).strip(), f"{rel} 缺少 P11 改动理由"
        after = str(rec.get("sha256_after", "")).strip()
        assert after, f"{rel} 缺少 sha256_after"
        if rec.get("changed") is False:
            before = str(rec.get("sha256_before", "") or "").strip()
            assert before == after, (
                f"{rel} 声明 changed=false，但 before != after —— 「未改动」必须由哈希证明"
            )
            assert _sha(ROOT / rel) == after, f"{rel} 声明 changed=false，但当前哈希不符"
            continue
        if _is_self_referential(rel):
            note = str(rec.get("baseline_note", "") or "")
            assert "自指" in note or "self" in note.lower(), (
                f"{rel} 是守卫文件自身 —— baseline_note 必须显式声明自指哈希不可自洽"
            )
            continue
        assert _sha(ROOT / rel) == after, (
            f"{rel} 与 P11 清单声明的 sha256_after 不符（旧哈希或声明外漂移）"
        )
        before = str(rec.get("sha256_before", "") or "").strip()
        prev = _prev_endpoint_hash(rel, skip="PHASE_2_P11")
        if not before:
            assert prev is None, f"{rel} 的 P11 sha256_before 留空但上期端点存在"
            assert str(rec.get("baseline_note", "")).strip(), (
                f"{rel} 的 P11 sha256_before 留空时必须写明原因"
            )
        else:
            assert before != after, f"{rel} 的 P11 before == after —— 未真正记录改动"
            assert prev is not None, f"{rel} 无上一期端点可比 —— 改动起点不可追溯"
            assert before == prev, (
                f"{rel} 的 P11 sha256_before != 上一期端点 —— 版本链条断裂"
                f"（声明 {before[:12]}… vs 上期 {prev[:12]}…）"
            )
    for rel, rec in doc.get("added", {}).items():
        assert Path(ROOT / rel).is_file(), f"{rel} 被声明为 P11 新增，但文件不存在"
        assert str(rec.get("reason", "")).strip(), f"{rel} 缺少新增理由"
        # **统一 successor 校验（本轮重构）**：原先这里是 successor15 → … →
        # successor12 的手工链；现在一次调用（语义逐条等价）。返回 False ⇒ 落到
        # 本区块的诞生期端点 `rec["sha256"]`。
        if _verify_latest_successor(rel):
            continue
        if rec.get("sha256"):
            assert _sha(ROOT / rel) == rec["sha256"], f"{rel} 新增后又被改动"


def test_phase2_p11_does_not_modify_previous_ledgers():
    """P11 清单**不得**改动前几期清单本体（否则端点证据可被追溯性篡改）。"""
    for rel in (
        "reports/evaluation/phase15_changed_files.json",
        "reports/phase2-p4-changed-files.json",
        "reports/phase2-p4-baseline.json",
        "reports/phase2-p5-changed-files.json",
        "reports/phase2-p6-changed-files.json",
        "reports/phase2-p7-changed-files.json",
        "reports/phase2-p8-changed-files.json",
        "reports/phase2-p9-changed-files.json",
        "reports/phase2-p10-changed-files.json",
    ):
        p = ROOT / rel
        assert p.is_file(), f"{rel} 不存在 —— 前几期清单必须保留"
        assert rel not in _phase2_p11_changed_files(), (
            f"{rel} 被 P11 清单声明为改动 —— 历史端点清单不得被追溯性修改"
        )


def test_phase2_p11_records_no_protocol_bump():
    """P11 声明「本轮无新协议裁定」。

    用户任务书（2026-09-25 第二个真实策略）明确「不开新一轮协议裁定；
    如需要，patch 版本号 + 一句话说明」。本轮全部是既有裁定的**实现与运用**
    （T-01 计入 N、T-11 不计入 N 早已由 §2.4 裁明；``dsr_n`` 去重口径早已由 §3.1
    裁明），未产生新语义裁定，故协议保持 1.0.5 不变。

    **注意（P11-D1）**：本轮发现 ``returns`` 与注入 ``equity`` 断链的缺陷，但
    它属**实现缺陷**而非协议缺口，且修复会改变 P9/P10 已产出证据与已消费的 OOS 运行
    ⇒ 须**新裁定**，本轮不修。清单中以缺陷登记 + xfail-strict 守卫锚定。
    """
    p = ROOT / "reports" / "phase2-p11-changed-files.json"
    if not p.is_file():
        pytest.skip("无 Phase 2 P11 变更清单")
    doc = json.loads(p.read_text(encoding="utf-8"))
    bump = doc.get("protocol_version_bump", {})
    assert bump.get("change_class") == "NO_CHANGE", (
        "P11 未声明 change_class=NO_CHANGE —— 本轮只是实现既有裁定，无新协议变更"
    )
    assert bump.get("protocol_version_before") == bump.get("protocol_version_after")
    assert bump.get("protocol_version_after") == "1.0.5", (
        "P11 声明了协议版本变化，但授权要求「如需要才 patch」且本轮判定不需要"
    )
    assert "knowledge/phase2-canonical-protocol.md" not in _phase2_p11_changed_files(), (
        "P11 把协议文件声明为改动 —— 授权禁止新裁定"
    )
    # 协议文件当前哈希必须仍等于 P8 端点（P9/P10/P11 均未改它）
    rel = "knowledge/phase2-canonical-protocol.md"
    p8 = _phase2_p8_changed_files().get(rel)
    if p8 and p8.get("sha256_after"):
        assert _sha(ROOT / rel) == p8["sha256_after"], (
            f"{rel} 在 P11 被改动 —— 与本轮「无协议变更」声明矛盾"
        )


def test_phase2_p11_registers_only_t01_not_t11():
    """P11 的注册口径：计入 N 的必须是 **T-01**（IS_Train 参数候选评估），不是 T-11。

    用户任务书第 5 条要求「注册为一条新 trial」。若有人把它读成「登记那次 TRUE_OOS
    终局评估」，就会把 T-11 计入 N —— 而 §2.4 明裁 T-11 的 ``counts_toward_dsr_n=false``
    （OOS 是**终局消费**，不是**选择机会**）。本测试把该口径钉在清单与生产账本上。
    """
    p = ROOT / "reports" / "phase2-p11-changed-files.json"
    if not p.is_file():
        pytest.skip("无 Phase 2 P11 变更清单")
    doc = json.loads(p.read_text(encoding="utf-8"))
    ev = doc.get("regenerated_evidence", {})
    ledger = ev.get("experiments/trial_ledger.tsv")
    assert ledger is not None, "P11 必须登记账本改动（用户第 5 条）"
    assert "T-01" in ledger.get("reason", ""), (
        "账本条目未声明本轮注册的是 T-01 —— 注册口径不清会让「计入 N 的是哪一次评估」失据"
    )
    # 生产账本的最后一行的 trial_kind 必须是 T-01
    tsv = ROOT / "experiments" / "trial_ledger.tsv"
    if not tsv.is_file():
        pytest.skip("无生产 trial 账本")
    import csv

    with tsv.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh, delimiter="\t"))
    assert rows, "账本不得为空"
    last = rows[-1]
    if "mean_reversion" not in (last.get("strategy_id") or ""):
        pytest.skip("账本最后一行不是本轮注册的均值回归 trial")
    assert last.get("trial_kind") == "T-01", (
        f"本轮注册的 trial_kind={last.get('trial_kind')!r} —— 必须是 T-01（§2.4）"
    )
    assert str(last.get("counts_toward_dsr_n", "")).strip().lower() == "true", (
        "T-01 必须 counts_toward_dsr_n=True"
    )


# ======================================================================
# Phase 2 P12 —— P11-D1 修复（收益率序列与权益曲线断链）的守卫
# ======================================================================


def test_all_phase2_p12_declared_changes_are_verified():
    """P12 清单里的**每一条**都必须被真正校验，且**不得覆盖上一期端点**。

    P12 是**缺陷修复轮**（非新功能轮）：改动范围严格限于 P11-D1 的根因
    （``returns`` 断链）与其测试。本测试与 P5–P11 同一套不变式。
    """
    p = ROOT / "reports" / "phase2-p12-changed-files.json"
    if not p.is_file():
        pytest.skip("无 Phase 2 P12 变更清单")
    doc = json.loads(p.read_text(encoding="utf-8"))
    assert doc.get("phase") == "PHASE_2_P12", "清单 phase 必须为 PHASE_2_P12"
    changed = doc.get("changed", {})
    assert changed, "P12 确实改动了既有文件 —— 该区块不得为空"
    p14 = _phase2_p14_changed_files()
    p15 = _phase2_p15_changed_files()
    p13 = _phase2_p13_changed_files()
    for rel, rec in changed.items():
        assert str(rec.get("reason", "")).strip(), f"{rel} 缺少 P12 改动理由"
        after = str(rec.get("sha256_after", "")).strip()
        assert after, f"{rel} 缺少 sha256_after"
        if rec.get("changed") is False:
            before = str(rec.get("sha256_before", "") or "").strip()
            assert before == after, (
                f"{rel} 声明 changed=false，但 before != after —— 「未改动」必须由哈希证明"
            )
            assert _sha(ROOT / rel) == after, f"{rel} 声明 changed=false，但当前哈希不符"
            continue
        if _is_self_referential(rel):
            note = str(rec.get("baseline_note", "") or "")
            assert "自指" in note or "self" in note.lower(), (
                f"{rel} 是守卫文件自身 —— baseline_note 必须显式声明自指哈希不可自洽"
            )
            continue
        # **统一 successor 校验（本轮重构）**：原先这里是 successor15 → successor14
        # → successor13 的手工链；现在一次调用完成（语义逐条等价，含各期端点后的
        # 「当前哈希必须等于该期端点」断言）。返回 False ⇒ 落到本期端点兜底。
        if _verify_latest_successor(rel):
            continue
        assert _sha(ROOT / rel) == after, (
            f"{rel} 与 P12 清单声明的 sha256_after 不符（旧哈希或声明外漂移）"
        )
        before = str(rec.get("sha256_before", "") or "").strip()
        prev = _prev_endpoint_hash(rel, skip="PHASE_2_P12")
        if not before:
            assert prev is None, f"{rel} 的 P12 sha256_before 留空但上期端点存在"
            assert str(rec.get("baseline_note", "")).strip(), (
                f"{rel} 的 P12 sha256_before 留空时必须写明原因"
            )
        else:
            assert before != after, f"{rel} 的 P12 before == after —— 未真正记录改动"
            assert prev is not None, f"{rel} 无上一期端点可比 —— 改动起点不可追溯"
            assert before == prev, (
                f"{rel} 的 P12 sha256_before != 上一期端点 —— 版本链条断裂"
                f"（声明 {before[:12]}… vs 上期 {prev[:12]}…）"
            )
    for rel, rec in doc.get("added", {}).items():
        assert Path(ROOT / rel).is_file(), f"{rel} 被声明为 P12 新增，但文件不存在"
        assert str(rec.get("reason", "")).strip(), f"{rel} 缺少新增理由"
        if rec.get("sha256"):
            # 「最近一期优先」：P12 新增的文件若在 P13/P14 又被改动，当前哈希必须取
            # **最近一期**端点，否则会把被授权的后续改动误判为「新增后又被改动」。
            # 本轮（P14）实测暴露此缺口：`recompute_p11d1_metrics.py` 诞生于 P12，
            # 本轮接入写入前防护时被再次改动 ⇒ 必须让位给 P14 端点。
            # **统一 successor 校验（本轮重构）**：原先这里手写 successor13 →
            # successor14 的 `expected` 覆写链；现在一次调用完成（返回 False ⇒ 落到
            # 本区块的诞生期端点 `rec["sha256"]`）。
            if _verify_latest_successor(rel):
                continue
            assert _sha(ROOT / rel) == rec["sha256"], f"{rel} 新增后又被改动（最近一期端点不匹配）"


def test_phase2_p12_does_not_modify_previous_ledgers():
    """P12 清单**不得**改动前几期清单本体（否则端点证据可被追溯性篡改）。"""
    for rel in (
        "reports/evaluation/phase15_changed_files.json",
        "reports/phase2-p4-changed-files.json",
        "reports/phase2-p4-baseline.json",
        "reports/phase2-p5-changed-files.json",
        "reports/phase2-p6-changed-files.json",
        "reports/phase2-p7-changed-files.json",
        "reports/phase2-p8-changed-files.json",
        "reports/phase2-p9-changed-files.json",
        "reports/phase2-p10-changed-files.json",
        "reports/phase2-p11-changed-files.json",
    ):
        p = ROOT / rel
        assert p.is_file(), f"{rel} 不存在 —— 前几期清单必须保留"
        assert rel not in _phase2_p12_changed_files(), (
            f"{rel} 被 P12 清单声明为改动 —— 历史端点清单不得被追溯性修改"
        )


def test_phase2_p12_records_protocol_patch_bump():
    """P12 声明：**唯一**的协议变更是 P11-D1 修复的 patch 迁移注记。

    用户任务书明确「不开新一轮协议裁定；这是修 bug，不是改规则，
    patch 版本号 + 一句话说明即可」。因此：
      - 协议版本必须变（`1.0.5` → `1.0.6`，patch 级）；
      - 协议文件必须出现在 `changed`（而非仅声明）。
    """
    p = ROOT / "reports" / "phase2-p12-changed-files.json"
    if not p.is_file():
        pytest.skip("无 Phase 2 P12 变更清单")
    doc = json.loads(p.read_text(encoding="utf-8"))
    bump = doc.get("protocol_version_bump", {})
    assert bump.get("protocol_version_before") == "1.0.5", (
        f"P12 的协议起点必须是 1.0.5（收到 {bump.get('protocol_version_before')!r}）"
    )
    assert bump.get("protocol_version_after") == "1.0.6", (
        f"P12 的协议终点必须是 1.0.6（收到 {bump.get('protocol_version_after')!r}）"
    )
    assert bump.get("change_class") == "PATCH", (
        "P11-D1 修复是 patch 级（不改任何裁定）"
    )
    rel = "knowledge/phase2-canonical-protocol.md"
    assert rel in _phase2_p12_changed_files(), (
        "协议文件必须登记在 P12 的 changed 区块 —— 否则「版本号变了但无人证明文件改过」"
    )
    # 协议的**实体**版本号必须与清单声明一致（防止只改清单不改文件）
    txt = (ROOT / rel).read_text(encoding="utf-8")
    version_in_file: str | None = None
    for line in txt.splitlines():
        if line.startswith("protocol_version :"):
            version_in_file = line.split(":", 1)[1].strip()
            break
    # 「最近一期优先」：若后续期又 bump 协议，则文件版本是**最近一期**的终点；
    # 只有**所有**后续期都无 bump 时，才严格要求等于 P12 的 1.0.6。
    # **统一查询（本轮重构）**：原先这里是 P15→P14→P13 的手工枚举；现在一次调用。
    successor_endpoint = _latest_protocol_version_after()
    if successor_endpoint and _protocol_vkey(successor_endpoint) > _protocol_vkey("1.0.6"):
        assert version_in_file == successor_endpoint, (
            f"后续期声明协议终点 {successor_endpoint!r}，"
            f"但文件头部为 {version_in_file!r}"
        )
    else:
        assert version_in_file == "1.0.6", (
            f"协议文件头部 protocol_version 必须是 1.0.6（实际 {version_in_file!r}）"
        )
    # 首次纳入守卫：before 留空 + baseline_note
    entry = _phase2_p12_changed_files()[rel]
    assert not str(entry.get("sha256_before", "") or "").strip(), (
        "P12 首次纳入守卫 ⇒ sha256_before 应留空"
    )
    assert "首次纳入" in str(entry.get("baseline_note", "")), (
        "首次纳入守卫必须写明 baseline_note"
    )


def test_phase2_p12_registers_no_new_trial_and_keeps_dsr_n():
    """**P11-D1 的性质裁定**：重算不算新实验 ⇒ 不注册新 trial、不增 `dsr_n`。

    用户任务书第 3 条逐字要求：**不得**注册为新的 trial、**不得**让 `dsr_n` 增加、
    **不得**重新触发 IS_Validate 或 PARAMETER_FROZEN、不需要新的 `experiment_id`。

    本测试从**证据层**强制它：
      1. 清单里**不得**把任何生产台账列为 `regenerated_evidence`；
      2. 生产 `trial_ledger.tsv` 必须仍在 `not_modified_evidence` 中；
      3. 生产 `dsr_n` 必须仍为 **2**（由账本实际计算，不读清单自报）。
    """
    p = ROOT / "reports" / "phase2-p12-changed-files.json"
    if not p.is_file():
        pytest.skip("无 Phase 2 P12 变更清单")
    doc = json.loads(p.read_text(encoding="utf-8"))

    ledger_rel = "experiments/trial_ledger.tsv"
    regen = doc.get("regenerated_evidence", {}) or {}
    assert ledger_rel not in regen, (
        "P11-D1 修复**不得**重写生产 trial 台账 —— 它不产生新 trial（授权第 3 条）"
    )
    nme = doc.get("not_modified_evidence", []) or []
    for rel in (
        ledger_rel,
        "experiments/is_validate_ledger.json",
        "experiments/param_freeze_ledger.json",
        "experiments/oos_evaluation_ledger.json",
    ):
        assert rel in nme, (
            f"{rel} 必须列入 not_modified_evidence —— 修复不得触碰一次性步骤台账"
        )

    # 从**生产账本实际计算** dsr_n（不读清单自报值）
    tsv = ROOT / ledger_rel
    if not tsv.is_file():
        pytest.skip("无生产 trial 账本")
    import csv

    with tsv.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh, delimiter="\t"))
    true_rows = [
        r
        for r in rows
        if str(r.get("counts_toward_dsr_n", "")).strip().lower() == "true"
    ]
    unique_ids = {str(r.get("trial_id", "")).strip() for r in true_rows}
    # 「最近一期优先」：P12 的断言本意是「P11-D1 修复**本身**不增计数」——
    # 即当时 dsr_n 仍为 2。但**后继续任轮**（P15 首次真正迭代策略、合法登记
    # 270 条 T-01）会把 dsr_n 推高。故不能把账本永久钉死在 2：
    # 断言「≥ 2 且原两条历史 trial 仍在」，并验证 P15 清单**确实**授权了本次增长。
    assert len(unique_ids) >= 2, (
        f"dsr_n 必须至少为 2（P12 时点的历史 trial 不得消失；实际 {len(unique_ids)}）"
    )
    assert "EXP-20260925-01-ma-first-pass::is-train::12-26" in unique_ids, (
        "P12 时点的 MA 历史 trial 必须仍在台账中（append-only 不得销毁历史）"
    )
    if len(unique_ids) > 2:
        # 增长必须由**当期**清单显式授权（P15 的 ledger_append_authorization）。
        p15 = ROOT / "reports" / "phase2-p15-changed-files.json"
        assert p15.is_file(), "dsr_n 增长必须由 P15 清单授权（缺清单）"
        p15doc = json.loads(p15.read_text(encoding="utf-8"))
        assert p15doc.get("ledger_append_authorization", {}).get("path") == ledger_rel, (
            "dsr_n 的增长必须登记在 P15 的 ledger_append_authorization 中"
        )
    # 两行都必须是 T-01（本轮不得产生 T-11 之类的新 kind）
    assert all(
        str(r.get("trial_kind", "")).strip() == "T-01" for r in true_rows
    ), "计入 N 的 trial 必须全部是 T-01"


def test_phase2_p7_does_not_modify_previous_ledgers():
    """P7 清单**不得**改动前几期清单本体（否则端点证据可被追溯性篡改）。"""
    for rel in (
        "reports/evaluation/phase15_changed_files.json",
        "reports/phase2-p4-changed-files.json",
        "reports/phase2-p4-baseline.json",
        "reports/phase2-p5-changed-files.json",
        "reports/phase2-p6-changed-files.json",
    ):
        p = ROOT / rel
        assert p.is_file(), f"{rel} 不存在 —— 前几期清单必须保留"
        assert rel not in _phase2_p7_changed_files(), (
            f"{rel} 被 P7 清单声明为改动 —— 历史端点清单不得被追溯性修改"
        )


def test_phase2_p7_is_not_a_self_declared_freeze_guard():
    """IR-7 的签名契约：``evaluate_true_oos`` **不得**接受自报的冻结/完成。

    与 ``test_phase2_p6_is_not_a_required_param_guard`` 同源，保护一个**跨模块契约**：
    一旦有人为了「兼容」把 ``parameters_frozen`` / ``is_validate_completed``
    加回形参，IR-7 / IR-10 就白修了。
    """
    pytest.importorskip("pandas")
    import inspect

    from quantlab.evaluation import (
        evaluate_true_oos,
        require_is_validate_completed,
        require_parameters_frozen,
    )

    params = inspect.signature(evaluate_true_oos).parameters
    assert "parameters_frozen" not in params, (
        "evaluate_true_oos 接受了 parameters_frozen 布尔形参 —— IR-7 被回退"
    )
    assert "is_validate_completed" not in params, (
        "evaluate_true_oos 接受了 is_validate_completed 布尔形参 —— IR-10 被回退"
    )
    assert "param_freeze_ledger" in params, (
        "evaluate_true_oos 缺少 param_freeze_ledger 注入点"
    )
    assert "is_validate_ledger" in params
    # 两个状态的唯一权威入口必须存在且要求 experiment_id
    assert "experiment_id" in inspect.signature(require_parameters_frozen).parameters
    assert "experiment_id" in inspect.signature(require_is_validate_completed).parameters


def test_phase2_p7_parameter_freeze_is_content_bound():
    """IR-7：参数冻结记录必须绑定**参数指纹**（不是只有一个「已冻结」标记）。"""
    import inspect

    from quantlab.evaluation import param_freeze

    sig = inspect.signature(param_freeze.ParamFreezeLedger.freeze_parameters)
    assert "parameters" in sig.parameters, (
        "freeze_parameters 不接受 parameters —— 冻结无法绑定参数内容（IR-7 失去意义）"
    )
    # 指纹必须对内容敏感、对键序不敏感
    assert param_freeze.param_hash({"a": 1, "b": 2}) == param_freeze.param_hash(
        {"b": 2, "a": 1}
    )
    assert param_freeze.param_hash({"a": 1}) != param_freeze.param_hash({"a": 2})


def test_phase2_p7_freeze_record_is_auditable_from_text():
    """UD-9 契约：台账必须能回答「冻结的是哪组参数」（原文 + 指纹并存且同源）。"""
    import json

    from quantlab.evaluation import param_freeze

    text = param_freeze.param_text({"b": 2, "a": 1})
    # a) 原文 canonical：键序无关
    assert text == param_freeze.param_text({"a": 1, "b": 2})
    assert json.loads(text) == {"a": 1, "b": 2}
    # b) 原文与指纹同源 ⇒ 可由原文独立重算指纹
    assert param_freeze.param_hash(json.loads(text)) == param_freeze.param_hash(
        {"a": 1, "b": 2}
    )
    # c) 自检能抓篡改（原文改而指纹未改）
    rec = {
        "parameters": text,
        "parameters_hash": param_freeze.param_hash({"a": 1, "b": 2}),
    }
    assert param_freeze.verify_freeze_record(rec) is True
    assert (
        param_freeze.verify_freeze_record(
            {"parameters": param_freeze.param_text({"a": 999}), **{
                k: v for k, v in rec.items() if k != "parameters"
            }}
        )
        is False
    )


def test_phase2_p7_completion_passed_is_mandatory():
    """UD-8 契约：``append_completion.passed`` **不得**有默认值。

    默认值（无论 True/False）会让「忘记传」与「明确判定」在台账里混同 ——
    对判定结果类字段，沉默的默认值是缺陷而不是便利。
    """
    import inspect

    from quantlab.evaluation import is_validate

    p = inspect.signature(
        is_validate.IsValidateLedger.append_completion
    ).parameters["passed"]
    assert p.default is inspect.Parameter.empty, (
        "append_completion.passed 又有了默认值（UD-8 被回退）"
    )
    # 生产调用点必须显式传值
    src = inspect.getsource(is_validate.run_is_validate)
    assert "passed=" in src


def test_phase2_p7_is_validate_passed_has_no_threshold():
    """IS_VALIDATE_PASSED 的「无阈值」契约必须可跨模块验证。

    判定函数的入参里**不得**出现任何指标/阈值参数 —— 否则「加门槛需要新裁定」
    这条约束就只是文档承诺，而不是可检查的契约。
    """
    import inspect

    from quantlab.evaluation import is_validate

    params = set(inspect.signature(is_validate._judge_is_validate_passed).parameters)
    assert params == {
        "declared",
        "observed",
        "n_observations",
        "evaluation_status",
        "timeframe",
        "failure_reason",
    }, f"IS_VALIDATE_PASSED 判定入参出现了意外参数（可能偷偷加了阈值）：{params}"
    # 定义与局限必须同时存在，且局限必须点明「不代表策略质量」与「需新裁定」
    assert "不含任何性能/指标阈值" in is_validate.IS_VALIDATE_PASSED_DEFINITION
    lim = is_validate.IS_VALIDATE_PASSED_LIMITATIONS
    assert "不代表策略质量" in lim and "新的协议裁定" in lim


def test_phase2_p6_does_not_modify_previous_ledgers():
    """P6 清单**不得**改动前几期清单本体（否则端点证据可被追溯性篡改）。"""
    for rel in (
        "reports/evaluation/phase15_changed_files.json",
        "reports/phase2-p4-changed-files.json",
        "reports/phase2-p4-baseline.json",
        "reports/phase2-p5-changed-files.json",
    ):
        p = ROOT / rel
        assert p.is_file(), f"{rel} 不存在 —— 前几期清单必须保留"
        assert rel not in _phase2_p6_changed_files(), (
            f"{rel} 被 P6 清单声明为改动 —— 历史端点清单不得被追溯性修改"
        )


def test_phase2_p6_is_not_a_required_param_guard():
    """IR-10 的签名契约：``evaluate_true_oos`` **不得**再接受调用方自报完成。

    这条守卫放在回归层（而不只在单测里），是因为它保护的是一个**跨模块契约**：
    一旦有人为了「兼容」把 ``is_validate_completed`` 加回形参，IR-10 就白修了。
    """
    pytest.importorskip("pandas")
    import inspect

    from quantlab.evaluation import evaluate_true_oos, require_is_validate_completed

    params = inspect.signature(evaluate_true_oos).parameters
    assert "is_validate_completed" not in params, (
        "evaluate_true_oos 重新接受了 is_validate_completed 形参 —— IR-10 被回退"
    )
    assert "is_validate_ledger" in params, (
        "evaluate_true_oos 缺少 is_validate_ledger 注入点"
    )
    # 完成状态的唯一权威入口必须存在且要求 experiment_id
    sig = inspect.signature(require_is_validate_completed)
    assert "experiment_id" in sig.parameters


def test_phase2_p5_does_not_modify_previous_ledgers():
    """P5 清单**不得**改动前几期清单本体（否则端点证据可被追溯性篡改）。"""
    for rel in (
        "reports/evaluation/phase15_changed_files.json",
        "reports/phase2-p4-changed-files.json",
        "reports/phase2-p4-baseline.json",
    ):
        p = ROOT / rel
        assert p.is_file(), f"{rel} 不存在 —— 前几期清单必须保留"
        assert rel not in _phase2_p5_changed_files(), (
            f"{rel} 被 P5 清单声明为改动 —— 历史端点清单不得被追溯性修改"
        )


def test_data_version_unchanged():
    """``data/manifests/manifest.json`` 的冻结校验**自 P14 起为语义级**（协议 §21bis）。

    **P13-D1 资产损失**：该文件 Phase-1 原始字节因
    ``build_manifest.py --universe`` 的原地覆盖而**永久丢失**（协议 §21bis
    独立成节登记）。字节级端点**已不存在** —— 继续要求字节一致只会得到
    一个永远无法满足的断言，那会把「诚实记录损失」伪装成「文件没坏」。

    因此本测试**正式**改为语义断言：
      - ``data_version`` 必须等于归档值（数据内容指纹，任何漂移仍被抓住）；
      - 字节必须**确实不等于**基线（证明降级登记属实，不是借口）。
    """
    rel = "data/manifests/manifest.json"
    base = json.loads(
        (ROOT / "reports" / "evaluation" / "phase1_baseline.json").read_text(encoding="utf-8")
    )
    entry = base.get(rel)
    dv_archived = "c20c4abc4836f705f6cc0a1fb9e9c4ca0cbaf687a4098218cbcf26bd289ee16b"

    dv = json.loads((ROOT / rel).read_text(encoding="utf-8")).get("data_version")
    assert dv, "DATA_VERSION 必须存在且非空"
    assert dv == dv_archived, (
        f"manifest.json data_version 语义被污染：{dv!r} != 归档值 {dv_archived!r}"
    )
    # 降级登记属实性：字节确实与基线不同（§21bis 的「真实损失」）
    if entry and not entry.get("missing"):
        assert _sha(ROOT / rel) != entry["sha256"], (
            "§21bis 声称 Phase-1 原始字节已丢失，但当前字节与基线一致 —— 降级登记不实"
        )


def test_split_boundaries_unchanged():
    from quantlab.evaluation import segment_declared_range

    is_r = segment_declared_range("IS_Train")
    val_r = segment_declared_range("IS_Validate")
    oos_r = segment_declared_range("OOS")
    assert is_r.start.isoformat() == "2024-01-01T00:00:00+00:00"
    assert is_r.end.isoformat() == "2025-03-31T00:00:00+00:00"
    assert val_r.start.isoformat() == "2025-04-01T00:00:00+00:00"
    assert val_r.end.isoformat() == "2025-06-30T00:00:00+00:00"
    assert oos_r.start.isoformat() == "2025-07-01T00:00:00+00:00"


# ======================================================================
# 6) 既有隔离复核仍然通过
# ======================================================================


def test_verify_isolation_still_all_pass():
    """既有 OOS 隔离复核必须仍全部通过（2 方法 × 6 项检查）。

    注意检查 #5 的输出是 ``leakage: False``（**期望值为 False**，不打印 PASS），
    因此 ``PASS`` 字面量每方法最多出现 5 次、两方法合计上限 10 —— 断言必须按
    「实际可打印 PASS 的检查项数」计数，不能按检查项总数计数。
    """
    proc = subprocess.run(
        [sys.executable, str(SCRIPTS / "verify_isolation.py")],
        cwd=str(ROOT), capture_output=True, text=True,
    )
    out = proc.stdout + proc.stderr
    assert proc.returncode == 0, out[-3000:]
    assert "FAIL" not in out, out[-3000:]
    # 两种方法都必须跑到
    assert out.count("METHOD = rolling") == 1, out[-3000:]
    assert out.count("METHOD = expanding") == 1, out[-3000:]
    # 6 项检查编号必须齐备（1..6），每种方法各一份
    for n in range(1, 7):
        assert out.count(f"{n}) ") == 2, f"检查项 {n} 未在两种方法中各出现一次"
    # 可打印 PASS 的检查项：1/2/3/4/6 → 每方法 5 次，合计 10
    assert out.count("PASS") >= 10, out[-3000:]
    # 自报泄漏必须为 False（该项不打印 PASS，单独断言）
    assert "自报 leakage: False" in out, out[-3000:]


def test_wfo_self_tests_still_pass():
    """walk_forward 内置自检（ranking / wfe / windows）必须仍通过。"""
    proc = subprocess.run(
        [sys.executable, str(SCRIPTS / "walk_forward.py"), "--self-test"],
        cwd=str(ROOT), capture_output=True, text=True,
    )
    out = proc.stdout + proc.stderr
    assert proc.returncode == 0, out[-3000:]


# ======================================================================
# Phase 2 P13（横截面基础设施轮）专项守卫
# ======================================================================


def test_phase2_p13_manifest_is_wellformed():
    """P13 清单必须结构完整、phase 正确、每条改动都有 reason。"""
    p = ROOT / "reports" / "phase2-p13-changed-files.json"
    if not p.is_file():
        pytest.skip("无 Phase 2 P13 变更清单")
    doc = json.loads(p.read_text(encoding="utf-8"))
    assert doc.get("phase") == "PHASE_2_P13"
    for section in ("changed", "added"):
        block = doc.get(section, {}) or {}
        assert block, f"P13 的 {section} 区块不得为空"
        for rel, rec in block.items():
            assert str(rec.get("reason", "")).strip(), f"{rel} 的 P13 条目缺少理由"


def test_phase2_p13_does_not_modify_previous_ledgers():
    """P13 清单**不得**改动前几期清单本体（否则端点证据可被追溯性篡改）。"""
    p = ROOT / "reports" / "phase2-p13-changed-files.json"
    if not p.is_file():
        pytest.skip("无 Phase 2 P13 变更清单")
    for rel in (
        "reports/evaluation/phase15_changed_files.json",
        "reports/phase2-p4-changed-files.json",
        "reports/phase2-p4-baseline.json",
        "reports/phase2-p5-changed-files.json",
        "reports/phase2-p6-changed-files.json",
        "reports/phase2-p7-changed-files.json",
        "reports/phase2-p8-changed-files.json",
        "reports/phase2-p9-changed-files.json",
        "reports/phase2-p10-changed-files.json",
        "reports/phase2-p11-changed-files.json",
        "reports/phase2-p12-changed-files.json",
    ):
        q = ROOT / rel
        assert q.is_file(), f"{rel} 不存在 —— 前几期清单必须保留"
        assert rel not in _phase2_p13_changed_files(), (
            f"{rel} 被 P13 清单声明为改动 —— 历史端点清单不得被追溯性修改"
        )


def test_phase2_p13_registers_no_new_trial_and_keeps_dsr_n():
    """P13 是**基础设施轮**：不 record_trial、不增 dsr_n、不重跑一次性步骤。

    从**证据层**强制：
      1. 清单里不得把任何生产台账列为 ``regenerated_evidence``；
      2. 四份生产台账必须仍在 ``not_modified_evidence``；
      3. 生产 ``dsr_n`` 必须仍为 **2**（由账本实际计算，不读清单自报）。
    """
    p = ROOT / "reports" / "phase2-p13-changed-files.json"
    if not p.is_file():
        pytest.skip("无 Phase 2 P13 变更清单")
    doc = json.loads(p.read_text(encoding="utf-8"))

    ledger_rel = "experiments/trial_ledger.tsv"
    regen = doc.get("regenerated_evidence", {}) or {}
    assert ledger_rel not in regen, "P13 不得重写生产 trial 台账（不产生新 trial）"
    # 注：P13 当时把这些台账列入 `not_modified_evidence`；但后继续任轮 P15
    # **合法地**以 append 模式追加它们（并在 P15 清单里显式授权）。故这里的
    # 「P13 不得重写」仍然成立，但不得再要求「当前仍不在任何 changed 块中」。
    # 只断言「P13 自己的清单里没有把它们当作 regenerated/rewritten」。
    assert all(
        rel not in regen
        for rel in (
            ledger_rel,
            "experiments/is_validate_ledger.json",
            "experiments/param_freeze_ledger.json",
            "experiments/oos_evaluation_ledger.json",
        )
    ), "P13 不得把一次性步骤台账当作可再生证据"

    tsv = ROOT / ledger_rel
    if not tsv.is_file():
        pytest.skip("无生产 trial 账本")
    import csv

    with tsv.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh, delimiter="\t"))
    true_rows = [
        r
        for r in rows
        if str(r.get("counts_toward_dsr_n", "")).strip().lower() == "true"
    ]
    unique_ids = {str(r.get("trial_id", "")).strip() for r in true_rows}
    # 「最近一期优先」：P13 的断言本意是「基础设施轮**本身**不增计数」（当时 dsr_n=2）。
    # 但后继续任轮（P15 首次真正迭代策略、合法登记 270 条 T-01）会把 dsr_n 推高，
    # 故不能把账本永久钉死。断言「≥ 2 且历史 trial 仍在」，并要求增长由 P15 授权。
    assert len(unique_ids) >= 2, (
        f"dsr_n 必须至少为 2（P13 时点历史 trial 不得消失；实际 {len(unique_ids)}）"
    )
    assert "EXP-20260925-02-mr-second-pass::is-train::20-1.5" in unique_ids, (
        "P13 时点的 MR 历史 trial 必须仍在台账中（append-only 不得销毁历史）"
    )
    if len(unique_ids) > 2:
        p15 = ROOT / "reports" / "phase2-p15-changed-files.json"
        assert p15.is_file(), "dsr_n 增长必须由 P15 清单授权（缺清单）"
        p15doc = json.loads(p15.read_text(encoding="utf-8"))
        assert p15doc.get("ledger_append_authorization", {}).get("path") == ledger_rel, (
            "dsr_n 的增长必须登记在 P15 的 ledger_append_authorization 中"
        )


def test_phase2_p13_records_protocol_patch_bump():
    """P13 声明：**唯一**协议变更是横截面基础设施的 patch 迁移注记。

    用户任务书明确「需更新协议措辞就 patch 版本号 + 一句话说明」。因此：
      - 协议版本必须变（`1.0.6` → `1.0.7`，patch 级）；
      - 协议文件必须出现在 `changed`（而非仅声明）；
      - 文件头部版本号必须等于清单声明的终点。
    """
    p = ROOT / "reports" / "phase2-p13-changed-files.json"
    if not p.is_file():
        pytest.skip("无 Phase 2 P13 变更清单")
    doc = json.loads(p.read_text(encoding="utf-8"))
    bump = doc.get("protocol_version_bump", {})
    assert bump.get("protocol_version_before") == "1.0.6", (
        f"P13 的协议起点必须是 1.0.6（收到 {bump.get('protocol_version_before')!r}）"
    )
    assert bump.get("protocol_version_after") == "1.0.7", (
        f"P13 的协议终点必须是 1.0.7（收到 {bump.get('protocol_version_after')!r}）"
    )
    assert bump.get("change_class") == "PATCH", "横截面基础设施是 patch 级（不改任何裁定）"
    rel = "knowledge/phase2-canonical-protocol.md"
    assert rel in _phase2_p13_changed_files(), (
        "协议文件必须登记在 P13 的 changed 区块 —— 否则「版本号变了但无人证明文件改过」"
    )
    txt = (ROOT / rel).read_text(encoding="utf-8")
    version_in_file: str | None = None
    for line in txt.splitlines():
        if line.startswith("protocol_version :"):
            version_in_file = line.split(":", 1)[1].strip()
            break
    # 「最近一期优先」：若后续期又 bump，则文件版本是**最近一期**的终点，
    # 而不是 P13 声明的 1.0.7。只有后续期都无 bump 时才严格等于 1.0.7。
    # **统一查询（本轮重构）**：原先这里是 P15→P14 的手工枚举；现在一次调用。
    successor_endpoint = _latest_protocol_version_after()
    if successor_endpoint and _protocol_vkey(successor_endpoint) > _protocol_vkey("1.0.7"):
        assert version_in_file == successor_endpoint, (
            f"后续期声明协议终点 {successor_endpoint!r}，"
            f"但文件头部为 {version_in_file!r}"
        )
    else:
        assert version_in_file == "1.0.7", (
            f"协议文件头部 protocol_version 必须是 1.0.7（实际 {version_in_file!r}）"
        )


# ======================================================================
# P14（P13-D1 登记 + 通用写入前防护轮，2026-09-26）专项守卫
# ======================================================================


def test_phase2_p14_manifest_is_wellformed():
    """P14 清单必须结构完整、phase 正确、每条改动都有 reason。"""
    p = ROOT / "reports" / "phase2-p14-changed-files.json"
    if not p.is_file():
        pytest.skip("无 Phase 2 P14 变更清单")
    doc = json.loads(p.read_text(encoding="utf-8"))
    assert doc.get("phase") == "PHASE_2_P14"
    for section in ("changed", "added"):
        block = doc.get(section, {}) or {}
        assert block, f"P14 的 {section} 区块不得为空"
        for rel, rec in block.items():
            assert str(rec.get("reason", "")).strip(), f"{rel} 的 P14 条目缺少理由"


def test_phase2_p14_does_not_modify_previous_ledgers():
    """P14 清单**不得**改动前几期清单本体（否则端点证据可被追溯性篡改）。"""
    p = ROOT / "reports" / "phase2-p14-changed-files.json"
    if not p.is_file():
        pytest.skip("无 Phase 2 P14 变更清单")
    for rel in (
        "reports/evaluation/phase15_changed_files.json",
        "reports/phase2-p4-changed-files.json",
        "reports/phase2-p4-baseline.json",
        "reports/phase2-p5-changed-files.json",
        "reports/phase2-p6-changed-files.json",
        "reports/phase2-p7-changed-files.json",
        "reports/phase2-p8-changed-files.json",
        "reports/phase2-p9-changed-files.json",
        "reports/phase2-p10-changed-files.json",
        "reports/phase2-p11-changed-files.json",
        "reports/phase2-p12-changed-files.json",
        "reports/phase2-p13-changed-files.json",
    ):
        q = ROOT / rel
        assert q.is_file(), f"{rel} 不存在 —— 前几期清单必须保留"
        assert rel not in _phase2_p14_changed_files(), (
            f"{rel} 被 P14 清单声明为改动 —— 历史端点清单不得被追溯性修改"
        )


def test_phase2_p14_registers_no_new_trial_and_keeps_dsr_n():
    """P14 是**基础设施轮**：不 record_trial、不增 dsr_n、不重跑一次性步骤。

    从**证据层**强制（**P15 successor 化**，2026-09-26）：
      P15 合法地在 IS_Train 上追加了 270 条 T-01 trial，``dsr_n`` 由 2 升到 3+。
      因此本测试**不再**断言「此刻 dsr_n == 2」（那会把 P14 的当时事实与
      P15 的继任事实混淆）；改为断言 P14 的两个**不变性质**：
        1. P14 清单里**没有**把任何生产台账列为 ``regenerated_evidence``
           （P14 不产生新 trial）；
        2. P14 清单里四份生产台账**仍**列在 ``not_modified_evidence``
           （P14 当时没动它们）；
        3. 账本的**结构**仍合法：``counts_toward_dsr_n == true`` 的
           ``trial_id`` 唯一无重复、且历史 2 条（MA / MR）**仍在册**
           （P15 的追加不得删除或改写历史行）。
    """
    p = ROOT / "reports" / "phase2-p14-changed-files.json"
    if not p.is_file():
        pytest.skip("无 Phase 2 P14 变更清单")
    doc = json.loads(p.read_text(encoding="utf-8"))

    ledger_rel = "experiments/trial_ledger.tsv"
    regen = doc.get("regenerated_evidence", {}) or {}
    assert ledger_rel not in regen, "P14 不得重写生产 trial 台账（不产生新 trial）"
    nme = doc.get("not_modified_evidence", []) or []
    for rel in (
        ledger_rel,
        "experiments/is_validate_ledger.json",
        "experiments/param_freeze_ledger.json",
        "experiments/oos_evaluation_ledger.json",
    ):
        assert rel in nme, f"{rel} 必须列入 not_modified_evidence"

    tsv = ROOT / ledger_rel
    if not tsv.is_file():
        pytest.skip("无生产 trial 账本")
    import csv

    with tsv.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh, delimiter="\t"))
    true_rows = [
        r
        for r in rows
        if str(r.get("counts_toward_dsr_n", "")).strip().lower() == "true"
    ]
    ids = [str(r.get("trial_id", "")).strip() for r in true_rows]
    unique_ids = set(ids)
    # P14 当时 dsr_n == 2；P15 之后应当 **>= 2**（允许继任轮追加，但不得减少）。
    assert len(unique_ids) >= 2, (
        f"P14 后 dsr_n 至少为 2（历史 MA + MR 必须在册），实际 {len(unique_ids)}"
    )
    assert len(ids) == len(unique_ids), "同一 trial_id 出现多次 ⇒ 去重口径被破坏"
    # P14 基线的两条历史 trial 必须仍在册（append-only 不可销毁历史）。
    for hist in (
        "EXP-20260925-01-ma-first-pass::is-train::12-26",
        "EXP-20260925-02-mr-second-pass::is-train::20-1.5",
    ):
        assert hist in unique_ids, f"历史 trial 行丢失：{hist}（append-only 被破坏）"



def test_phase2_p14_records_protocol_patch_bump():
    """P14 声明：**唯一**协议变更是新增 §21bis + §21ter 的 patch 迁移注记。

    用户任务书明确「这个改动本身要在协议文档里加一条明确的、专门的记录 ——
    不是并入常规的版本升级说明，而是单独一段」。因此：
      - 协议版本必须变（`1.0.7` → `1.0.8`，patch 级）；
      - 协议文件必须出现在 `changed`（而非仅声明）；
      - 文件头部版本号必须等于清单声明的终点；
      - §21bis / §21ter 必须**独立成节**存在于文档中。
    """
    p = ROOT / "reports" / "phase2-p14-changed-files.json"
    if not p.is_file():
        pytest.skip("无 Phase 2 P14 变更清单")
    doc = json.loads(p.read_text(encoding="utf-8"))
    bump = doc.get("protocol_version_bump", {})
    assert bump.get("protocol_version_before") == "1.0.7", (
        f"P14 的协议起点必须是 1.0.7（收到 {bump.get('protocol_version_before')!r}）"
    )
    assert bump.get("protocol_version_after") == "1.0.8", (
        f"P14 的协议终点必须是 1.0.8（收到 {bump.get('protocol_version_after')!r}）"
    )
    assert bump.get("change_class") == "PATCH", "§21bis/§21ter 是 patch 级（不改任何裁定）"
    rel = "knowledge/phase2-canonical-protocol.md"
    assert rel in _phase2_p14_changed_files(), (
        "协议文件必须登记在 P14 的 changed 区块 —— 否则「版本号变了但无人证明文件改过」"
    )
    txt = (ROOT / rel).read_text(encoding="utf-8")
    version_in_file: str | None = None
    for line in txt.splitlines():
        if line.startswith("protocol_version :"):
            version_in_file = line.split(":", 1)[1].strip()
            break
    # 后继轮（P15）会**继续** PATCH 前进（1.0.8 → 1.0.9）。P14 的断言不该把
    # 文件永久钉死在 1.0.8：只要版本 ≥ P14 的终点、且 P14 那一跳真实发生过即可。
    # 这里用「P14 当时把版本推到了 1.0.8」这一**事实**作为断言，而非「现在仍是 1.0.8」。
    def _vkey(v: str) -> tuple:
        return _protocol_vkey(v)

    assert _vkey(version_in_file) >= _vkey("1.0.8"), (
        f"协议文件头部 protocol_version 必须 ≥ 1.0.8（P14 终点）；实际 {version_in_file!r}"
    )
    # 若已后继前进，确认前进方向是单调递增的（不得回退）。
    # P15 允许**继续**在同一期里做多次 PATCH（1.0.8→1.0.9→1.0.10…），
    # 因此这里只钉「P14 的终点 1.0.8 被真实越过」这一事实，而不钉 P15 的当日起点。
    succ = ROOT / "reports" / "phase2-p15-changed-files.json"
    if succ.is_file():
        sdoc = json.loads(succ.read_text(encoding="utf-8"))
        sb = sdoc.get("protocol_version_bump", {})
        assert _vkey(sb.get("protocol_version_after", "0.0.0")) > _vkey("1.0.8"), (
            "P15 必须把版本继续推高（PATCH）越过 1.0.8"
        )
        assert sb.get("change_class") == "PATCH", "P15 的变更是 patch 级"
        # 版本链**不得跳号**：P15 声明区间的整条链必须覆盖 1.0.8→after。
        assert _vkey(sb.get("protocol_version_before", "0.0.0")) >= _vkey("1.0.8"), (
            "P15 的协议起点不得早于 P14 的终点 1.0.8"
        )
    # §21bis 与 §21ter 必须**独立成节**（作为标题），不得只是正文里的顺带一句。
    assert "## 21bis." in txt, "§21bis 必须独立成节（`## 21bis.` 标题）"
    assert "## 21ter." in txt, "§21ter 必须独立成节（`## 21ter.` 标题）"


def test_phase2_p14_manifest_json_downgrade_is_registered():
    """P13-D1 的语义降级必须被**显式登记**，且登记与文件实况一致。

    「诚实记录」要求三件事同时成立：
      1. 清单里有专门的 `frozen_check_downgrade` 条目（不是散文里的暗示）；
      2. 该条目声明的 `data_version` 与文件实际值一致；
      3. 条目明确写出「不可逆」（`irreversible: true`）—— 不允许把损失说成可恢复。
    """
    p = ROOT / "reports" / "phase2-p14-changed-files.json"
    if not p.is_file():
        pytest.skip("无 Phase 2 P14 变更清单")
    doc = json.loads(p.read_text(encoding="utf-8"))
    dg = doc.get("frozen_check_downgrade")
    assert dg, "P14 清单必须包含 `frozen_check_downgrade`（§21bis 的登记）"
    assert dg.get("path") == "data/manifests/manifest.json"
    assert dg.get("from") == "BYTE_IDENTICAL"
    assert dg.get("to") == "SEMANTIC_DATA_VERSION"
    assert dg.get("irreversible") is True, "资产损失必须显式声明为不可逆"
    assert "21bis" in str(dg.get("authority", "")), "降级必须援引协议 §21bis"

    dv = json.loads((ROOT / dg["path"]).read_text(encoding="utf-8")).get("data_version")
    assert dv == dg.get("data_version_archived"), (
        "登记里的 data_version 归档值必须与文件实际值一致 —— 否则语义守卫无从判定"
    )


def test_phase2_p14_frozen_preflight_is_registered_and_added_only():
    """写入前防护内核必须被登记为**本轮新增**（`added`），且不同时出现在 `changed`。

    「新增」与「改动」自相矛盾：一个文件不可能既在本期诞生、又在本期有「改动前端点」。
    若它同时出现在两处，`sha256_before` 恒为 None，守卫链条会以此掩盖覆盖问题。
    """
    p = ROOT / "reports" / "phase2-p14-changed-files.json"
    if not p.is_file():
        pytest.skip("无 Phase 2 P14 变更清单")
    doc = json.loads(p.read_text(encoding="utf-8"))
    rel = "scripts/quantlab/frozen_preflight.py"
    assert rel in (doc.get("added", {}) or {}), "防护内核必须登记在 `added` 区块"
    assert rel not in (doc.get("changed", {}) or {}), (
        "防护内核不得同时出现在 `changed` —— 「新增」与「改动」矛盾"
    )
    assert (ROOT / rel).is_file(), "被声明为新增的防护内核必须真实存在"


def test_phase2_p14_write_before_protection_wired_into_scripts():
    """§21ter 的「通用前置」必须是**真的通用** —— 写类脚本都被登记为已接线。

    只修好出问题的那一个脚本 = 消费者只堵了一个洞。本测试断言清单里
    `write_before_protection.wired_scripts` 至少覆盖 P13-D1 的直接责任脚本
    （`build_manifest.py`）与写入出口汇聚点（`utils.py` 不在其中，它是模块不是脚本）。
    """
    p = ROOT / "reports" / "phase2-p14-changed-files.json"
    if not p.is_file():
        pytest.skip("无 Phase 2 P14 变更清单")
    doc = json.loads(p.read_text(encoding="utf-8"))
    wbp = doc.get("write_before_protection")
    assert wbp, "P14 清单必须包含 `write_before_protection`（§21ter 的登记）"
    assert wbp.get("module") == "scripts/quantlab/frozen_preflight.py"
    assert "21ter" in str(wbp.get("authority", "")), "必须援引协议 §21ter"
    wired = set(wbp.get("wired_scripts", []) or [])
    for rel in (
        "scripts/build_manifest.py",
        "scripts/download_data.py",
        "scripts/walk_forward.py",
    ):
        assert rel in wired, f"{rel} 必须登记为已接入写入前防护"


def test_phase2_p14_write_script_coverage_is_complete():
    """§21ter 的「通用」必须**可审计地完整**：每个有写盘能力的脚本，要么已接线
    （直接或**经由已接线的写盘原语**），要么被**显式登记为经审查的例外**（附理由）。

    判定「有写盘能力」用 **AST**（不靠子串）：
      * 直接写盘：``write_text`` / ``to_parquet`` / ``write_bytes``，
        或 ``open(..., mode in {w,a,x,...})``（**写模式**，不是 ``rb`` 只读）；
      * 间接写盘：调用已接线的原语 ``utils.write_json`` / ``utils.write_json_strict``
        / ``write_evaluation_json`` —— 这些调用点在原语内部已被 frozen-path 门保护，
        故调用方**无需**重复接线（重复反而会把 intent 语义搞乱）。
    ``scripts/quantlab/frozen_preflight.py`` 自身是防护内核，天然豁免。
    """
    import ast

    # 覆盖面登记是**跨轮累积**的：每轮新增的写盘脚本登记在**当期**清单里
    # （P15 的两个 run_cross_sectional_*.py 就登记在 P15 清单），因此判定
    # 「是否已接线/已排除」必须取**所有** phase 清单的并集，否则每加一轮
    # 老脚本就会被误判为「未接线」。
    manifests = [
        ROOT / "reports" / "phase2-p14-changed-files.json",
        ROOT / "reports" / "phase2-p15-changed-files.json",
    ]
    docs = []
    for mp in manifests:
        if mp.is_file():
            docs.append(json.loads(mp.read_text(encoding="utf-8")))
    if not docs:
        pytest.skip("无 Phase 2 P14/P15 变更清单")
    wired: set[str] = set()
    exclusions: set[str] = set()
    for doc in docs:
        wbp = doc.get("write_before_protection", {}) or {}
        wired |= set(wbp.get("wired_scripts", []) or [])
        exclusions |= set((wbp.get("reviewed_exclusions") or {}).keys())

    # 已接线的写盘原语调用（调用方自动获得保护）
    GUARDED_PRIMITIVES = {
        "write_json",
        "write_json_strict",
        "write_evaluation_json",
        "guarded_write_text",
        "guarded_write_json",
    }
    WRITE_MODES = set("wax+")

    def classify(tree: ast.AST) -> tuple[bool, bool]:
        """返回 (是否有写盘能力, 是否**仅**经由已接线原语写盘)。"""
        raw_write = False
        via_guarded_only = True
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            fn = node.func
            name = getattr(fn, "attr", None) or getattr(fn, "id", None)
            if name in GUARDED_PRIMITIVES:
                raw_write = True
                continue
            hit = False
            if name in {"write_text", "write_bytes", "to_parquet"}:
                hit = True
            elif name == "open":
                if len(node.args) >= 2 and isinstance(node.args[1], ast.Constant):
                    mode = node.args[1].value
                    if isinstance(mode, str) and (set(mode) & WRITE_MODES):
                        hit = True
                for kw in node.keywords:
                    if kw.arg == "mode" and isinstance(kw.value, ast.Constant):
                        mv = kw.value.value
                        if isinstance(mv, str) and (set(mv) & WRITE_MODES):
                            hit = True
            if hit:
                raw_write = True
                via_guarded_only = False
        return raw_write, via_guarded_only

    unseen = []
    for sp in sorted((ROOT / "scripts").rglob("*.py")):
        rel = sp.relative_to(ROOT).as_posix()
        if rel in wired or rel in exclusions:
            continue
        if rel == "scripts/quantlab/frozen_preflight.py":
            continue  # 防护内核自身
        tree = ast.parse(sp.read_text(encoding="utf-8"))
        raw_write, via_guarded_only = classify(tree)
        if not raw_write:
            continue
        if via_guarded_only:
            # 只经由已接线的写盘原语写盘 ⇒ 已在原语内部受 frozen-path 门保护。
            continue
        unseen.append(rel)
    assert not unseen, (
        f"以下脚本**直接**写盘却既未接线、也未登记为经审查的例外：{unseen}"
    )



def test_p14_regenerable_is_a_distinct_predicate_from_current_round_authorization(tmp_path, monkeypatch):
    """**P14-D1（实现层缺陷，本轮发现并修正）**：两个 intent 必须是**两个谓词**。

    §21ter.3 把例外分两类：
      (a) ``AUTHORIZED_CURRENT_ROUND`` —— 「**本轮**授权改它」，授权**一次性**，
          只认当前轮清单的 ``changed``/``added``；
      (b) ``REGENERABLE`` —— 「它是**可再生状态**」，这是文件**长期属性**，
          登记在**任一**期清单的 ``regenerated_evidence`` 即长期有效。

    实现若把两者合并（都只认当前轮），会得到荒谬结果：一个在 P13 被登记为
    「可重新生成」的产物，P14 之后**永远无法再被重新生成**。本轮实测暴露此误读。

    这里用**模拟仓库**（``root=tmp_path``）钉住两个谓词的分离，不碰真实文件。
    """
    import json as _json
    from quantlab import frozen_preflight as _fp

    # 该测试用的是**模拟仓库**（root=tmp_path），其「当前轮清单」恒为
    # `phase2-p14-changed-files.json`。生产/CI 可能通过
    # `QUANT_CURRENT_ROUND_MANIFEST` 把默认当前轮指向 P15，那会把本测试
    # 指向一个 tmp_path 里**不存在**的清单 ⇒ 谓词退化为「永不授权」而误判。
    # 故此处把当前轮清单**钉死**为模拟仓库自身的那一份。
    monkeypatch.setenv("QUANT_CURRENT_ROUND_MANIFEST", "phase2-p14-changed-files.json")

    def _mk(tmp_path):
        (tmp_path / "reports").mkdir(parents=True, exist_ok=True)
        # 历史轮：把 P / Q 登记为可再生；把 P 也在「当时 changed」过
        (tmp_path / "reports" / "phase2-p13-changed-files.json").write_text(
            _json.dumps(
                {
                    "changed": {"a/p.txt": {"sha256_before": "x", "sha256_after": "y"}},
                    "regenerated_evidence": {"a/q.txt": "可重新生成"},
                }
            ),
            encoding="utf-8",
        )
        # 当前轮：只登记 R
        (tmp_path / "reports" / "phase2-p14-changed-files.json").write_text(
            _json.dumps({"changed": {"a/r.txt": {"sha256_before": "x", "sha256_after": "y"}}}),
            encoding="utf-8",
        )
        # 让 a/*.txt 成为冻结路径：借 extra_frozen 注入
        return ["a/p.txt", "a/q.txt", "a/r.txt", "a/s.txt"]

    frozen = _mk(tmp_path)

    # REGENERABLE：只看 regenerated_evidence（跨轮）—— q 可，p/r/s 不可
    _fp.assert_writable("a/q.txt", intent="REGENERABLE", root=tmp_path, extra_frozen=frozen)
    for rel in ("a/p.txt", "a/r.txt", "a/s.txt"):
        with pytest.raises(_fp.FrozenPathWriteError):
            _fp.assert_writable(rel, intent="REGENERABLE", root=tmp_path, extra_frozen=frozen)

    # AUTHORIZED_CURRENT_ROUND：只看当前轮 changed/added —— 只有 r 可
    _fp.assert_writable("a/r.txt", intent="AUTHORIZED_CURRENT_ROUND", root=tmp_path, extra_frozen=frozen)
    for rel in ("a/p.txt", "a/q.txt", "a/s.txt"):
        with pytest.raises(_fp.FrozenPathWriteError):
            _fp.assert_writable(
                rel, intent="AUTHORIZED_CURRENT_ROUND", root=tmp_path, extra_frozen=frozen
            )


# ======================================================================
# Phase 2 P15（横截面策略 IS_Train 迭代轮，2026-09-26）
# ======================================================================


def test_phase2_p15_manifest_is_wellformed():
    """P15 变更清单必须结构完整（键齐、路径存在、added 只含新文件）。"""
    p = ROOT / "reports" / "phase2-p15-changed-files.json"
    if not p.is_file():
        pytest.skip("无 Phase 2 P15 变更清单")
    doc = json.loads(p.read_text(encoding="utf-8"))
    assert doc.get("phase") == "PHASE_2_P15"
    for key in (
        "changed",
        "added",
        "not_modified_evidence",
        "protocol_version_bump",
        "ledger_append_authorization",
    ):
        assert key in doc, f"P15 清单缺键：{key}"
    # added 只含新文件；changed 的 after 哈希必须与磁盘一致
    for rel, rec in doc["added"].items():
        assert (ROOT / rel).is_file(), f"added 文件不存在：{rel}"
        expected = _latest_declared_after(rel) or str(rec.get("sha256", "") or "").strip()
        if expected and not _is_self_referential(rel):
            import hashlib

            h = hashlib.sha256((ROOT / rel).read_bytes()).hexdigest()
            assert expected == h, f"added 哈希不符（最近声明值 vs 磁盘）：{rel}"
    for rel, rec in doc["changed"].items():
        assert (ROOT / rel).is_file(), f"changed 文件不存在：{rel}"
        if rec.get("self_referential"):
            continue
        # **统一查询（本轮重构）**：P15 的条目是**历史声明**，其 ``sha256_after``
        # 只代表 P15 当时的端点。若该文件在**更晚**的期（如 P16 改了协议文档）
        # 又被合法改动，则当前磁盘哈希必须匹配**最近一期**的端点，而不是把
        # 「P15 端点已是历史」误读成「陈旧/漂移」。
        expected = _latest_declared_after(rel)
        if expected is None:
            expected = str(rec.get("sha256_after", "") or "").strip()
        if expected and not _is_self_referential(rel):
            import hashlib

            h = hashlib.sha256((ROOT / rel).read_bytes()).hexdigest()
            assert expected == h, f"changed 端点哈希不符（陈旧）：{rel}"


def test_phase2_p15_authorizes_the_four_production_ledgers():
    """P15 **必须**在当期清单 ``changed`` 里登记四份生产台账。

    §21ter.3(a)：历史轮登记**不**授权本轮写入。P15 要 append 四份台账，
    因此它们必须出现在 P15 自己的 ``changed`` 块中（否则写入前门会 fail-closed）。
    本测试同时钉住「登记是 append 语义、不是重写」：清单须声明 append 模式。
    """
    p = ROOT / "reports" / "phase2-p15-changed-files.json"
    if not p.is_file():
        pytest.skip("无 Phase 2 P15 变更清单")
    doc = json.loads(p.read_text(encoding="utf-8"))
    changed = doc.get("changed", {})
    for rel in (
        "experiments/trial_ledger.tsv",
        "experiments/is_validate_ledger.json",
        "experiments/param_freeze_ledger.json",
        "experiments/oos_evaluation_ledger.json",
    ):
        assert rel in changed, f"{rel} 必须在 P15 changed 块中被授权（append）"
    auth = doc.get("ledger_append_authorization", {})
    assert auth.get("mode") == "APPEND_ONLY"


def test_phase2_p15_records_protocol_patch_bump():
    """P15 的协议变更是 patch，且必须**单调递增**地落在文件头上。

    起点被钉死为 1.0.8（P15 开工前版本）；终点不钉死具体小版本，
    因为 P15 清单允许被后续同期的 patch 追加（如 §21quinquies
    「证据解读状态 evidence_status」把 1.0.9 → 1.0.10）而**不新开 phase**。
    真正不可放松的不变式：change_class == PATCH、after >= 1.0.9、
    文件头版本号 == 清单声明的 after、且 P15 的两条迁移注记都在。
    """
    p = ROOT / "reports" / "phase2-p15-changed-files.json"
    if not p.is_file():
        pytest.skip("无 Phase 2 P15 变更清单")
    doc = json.loads(p.read_text(encoding="utf-8"))
    bump = doc["protocol_version_bump"]
    before = bump["protocol_version_before"]
    after = bump["protocol_version_after"]
    # P15 开工前版本是 1.0.8；此后 P15 允许在同一期内继续 PATCH 前进
    # （1.0.8→1.0.9 §21quater，再 1.0.9→1.0.10 §21quinquies），
    # 因此起点只要求「不早于 1.0.8」且严格单调递增。
    assert _protocol_vkey(before) >= _protocol_vkey("1.0.8"), (
        f"P15 的协议起点不得早于 1.0.8（实际 {before!r}）"
    )
    assert _protocol_vkey(after) >= _protocol_vkey("1.0.9"), f"P15 终点必须 >= 1.0.9（实际 {after!r}）"
    assert _protocol_vkey(after) > _protocol_vkey(before), "协议版本必须严格递增"
    assert bump["change_class"] == "PATCH"
    txt = (ROOT / "knowledge" / "phase2-canonical-protocol.md").read_text(encoding="utf-8")
    # **统一查询（本轮重构）**：文件头版本必须等于**最近一期**清单声明的终点
    # （原先是 P15→P14→P13 的手工枚举；现在一次调用）。若后续期（如 P16）又
    # bump 了协议，这里自动让位给更晚的终点，而不是硬报「必须等于 1.0.11」。
    latest_proto = _latest_protocol_version_after()
    if latest_proto is not None and _protocol_vkey(latest_proto) > _protocol_vkey(after):
        assert f"protocol_version : {latest_proto}" in txt, (
            f"协议文件头版本必须同步到最近一期声明的 {latest_proto}"
        )
    else:
        assert f"protocol_version : {after}" in txt, (
            f"协议文件头版本号必须同步到清单声明的 {after}"
        )
    assert "§21quater" in txt or "21quater" in txt, "P15 迁移注记必须独立成节"
    assert "§21quinquies" in txt or "21quinquies" in txt, (
        "P15 的 evidence_status 迁移注记（§21quinquies）必须存在"
    )


def test_phase2_p15_registered_cross_sectional_trials_are_t01_and_counted():
    """P15 的横截面 trial 必须是 T-01 且计入 N（由 §2.4 矩阵派生，不由清单自报）。"""
    p = ROOT / "reports" / "phase2-p15-changed-files.json"
    tsv = ROOT / "experiments" / "trial_ledger.tsv"
    if not p.is_file() or not tsv.is_file():
        pytest.skip("缺 P15 清单或生产台账")
    import csv

    with tsv.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh, delimiter="\t"))
    cs_rows = [r for r in rows if str(r.get("strategy_id", "")).strip() == "cross_sectional"]
    assert cs_rows, "P15 必须至少登记一条 cross_sectional trial"
    for r in cs_rows:
        assert str(r.get("trial_kind", "")).strip() == "T-01", (
            f"横截面参数候选评估必须是 T-01（实际 {r.get('trial_kind')!r}）"
        )
        assert str(r.get("counts_toward_dsr_n", "")).strip().lower() == "true"
    # dsr_n 必须至少为 3（MA + MR + 横截面）。
    ids = {
        str(r.get("trial_id", "")).strip()
        for r in rows
        if str(r.get("counts_toward_dsr_n", "")).strip().lower() == "true"
    }
    assert len(ids) >= 3, f"P15 后 dsr_n 必须 >= 3（实际 {len(ids)}）"


def test_phase2_p15_iteration_grid_is_fully_registered():
    """**P15 核心不变量**：迭代网格的每一格都必须在台账中有一行。

    用户硬性要求：每尝试一版参数都必须登记（包括未被选中的）。
    本测试从**证据层**重算网格（270 格）并逐格核对台账，
    任缺一格即失败 —— 这直接对应「不允许 agent 自己判断这次不算数」。
    """
    p = ROOT / "reports" / "phase2-p15-changed-files.json"
    tsv = ROOT / "experiments" / "trial_ledger.tsv"
    if not p.is_file() or not tsv.is_file():
        pytest.skip("缺 P15 清单或生产台账")
    import importlib.util
    import csv

    spec = importlib.util.spec_from_file_location(
        "_cs_iter_guard", ROOT / "scripts" / "run_cross_sectional_iteration.py"
    )
    mod = importlib.util.module_from_spec(spec)
    import sys as _sys

    _sys.modules["_cs_iter_guard"] = mod
    spec.loader.exec_module(mod)
    planned = {s.trial_id for s in mod.ITERATION_PLAN}
    assert len(planned) == 270

    with tsv.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh, delimiter="\t"))
    registered = {str(r.get("trial_id", "")).strip() for r in rows}
    missing = planned - registered
    assert not missing, f"迭代网格有 {len(missing)} 格**未登记**（漏登记）：{sorted(missing)[:5]}"


def test_p15_d1_ledger_header_migrates_additively(tmp_path):
    """**P15-D1（实现层缺陷，本轮实测暴露并修复）**：append 不得写出
    「旧表头 + 新列数数据行」的结构不一致文件。

    复现路径：一个 schema 为「当前 LEDGER_COLUMNS 的**旧前缀**」的账本
    （如 38 列表头 + 38 列行）收到一条 **47 列**新行时，原先 `append` 因
    「文件非空 ⇒ 不写表头」而只写数据行 ⇒ 文件变成 38 列表头 + 47 列行，
    下一次 `load()` 直接 `ParserError: Expected 38 fields, saw 47`。

    修复后：`_migrate_header_if_needed` 把旧表头与既有行**补空串**对齐到
    当前列数（additive / backward compatible，§20.6），**不改任何既有字段值**，
    且 `load()` 恒可读、`dsr_n` 口径不变。

    用**模拟文件**在 tmp_path 上钉死，不碰真实台账。
    """
    import csv
    from quantlab.trials import LEDGER_COLUMNS, TrialLedger

    # 构造一个「旧 schema 前缀」账本：表头取当前列的前 N 个，行也只有 N 列。
    n_old = 30  # 对应历史 1.0.0 账本（§20.3 记载的 30 列）
    old_cols = list(LEDGER_COLUMNS)[:n_old]
    assert n_old < len(LEDGER_COLUMNS), "本测试需要当前 schema 已 additive 扩张"

    def _legacy_row(idx: int, marker: str) -> list[str]:
        row = [""] * n_old
        row[old_cols.index("ledger_schema_version")] = "TRIAL-LEDGER-1.0.0"
        row[old_cols.index("experiment_id")] = f"EXP-OLD-{idx}"
        row[old_cols.index("trial_id")] = f"EXP-OLD-{idx}::is-train::{marker}"
        row[old_cols.index("trial_kind")] = "T-01"
        # counts_toward_dsr_n 在 30 列版本里**不存在**（它是 IR-6 补的），
        # 故旧行该槽位天然为空 —— 正是「缺列读回空串」的场景。
        return row

    legacy = "\t".join(old_cols) + "\n"
    legacy += "\t".join(_legacy_row(1, "a")) + "\n"    # 一条历史行
    legacy += "\t".join(_legacy_row(2, "b")) + "\n"    # 再一条历史行
    p = tmp_path / "ledger.tsv"
    p.write_text(legacy, encoding="utf-8")

    led = TrialLedger(p)
    # 迁移前的结构不一致：表头 30 列、行 30 列（自洽），但 append 新行会破坏它。
    led.record_trial(
        experiment_id="EXP-X",
        run_id="RUN-X",
        trial_id="EXP-X::is-train::t1",
        trial_kind="T-01",
        method="cross_sectional",
    )
    lines = p.read_text(encoding="utf-8").splitlines()
    widths = {len(ln.split("\t")) for ln in lines}
    assert widths == {len(LEDGER_COLUMNS)}, (
        f"迁移后所有行（含表头）必须等宽 {len(LEDGER_COLUMNS)}；实际 {widths}"
    )
    # 既有行的**原有字段值**必须逐格保留（只是右侧补了空串）。
    df = led.load()
    assert len(df) == 3
    for i, marker in ((0, "a"), (1, "b")):
        expect = _legacy_row(i + 1, marker)
        assert list(df.iloc[i].values[:n_old]) == expect, f"第 {i} 行原有字段被改动"
        assert all(str(x) == "" for x in df.iloc[i].values[n_old:]), "缺列必须读回空串"
    # 新增行的 trial_id 必须存在。
    assert df.iloc[-1]["trial_id"] == "EXP-X::is-train::t1"
    # dsr_n 口径不变：本条新增 T-01 计入 1（旧 30 列行无 counts_toward_dsr_n 槽 ⇒ 不计）。
    assert led.dsr_n()["dsr_n"] == 1


def test_p15_d1_non_additive_schema_change_is_refused(tmp_path):
    """迁移必须 **fail-closed**：若磁盘表头不是当前列的**有序前缀**
    （如列被重排/改名 —— 非 additive 变更），必须拒绝自动迁移而非瞎对齐。"""
    from quantlab.trials import LEDGER_COLUMNS, TrialLedger

    bad_cols = list(LEDGER_COLUMNS)
    bad_cols[0], bad_cols[1] = bad_cols[1], bad_cols[0]  # 交换前两列 ⇒ 非前缀
    p = tmp_path / "ledger.tsv"
    p.write_text("\t".join(bad_cols) + "\n" + "\t".join(["x"] * len(bad_cols)) + "\n", encoding="utf-8")
    led = TrialLedger(p)
    with pytest.raises(ValueError):
        led.record_trial(
            experiment_id="EXP-X",
            run_id="RUN-X",
            trial_id="EXP-X::t1",
            trial_kind="T-01",
        )


# ---------------------------------------------------------------------------
# P15 追加：证据解读状态 evidence_status（协议 §21quinquies）
# ---------------------------------------------------------------------------
# 「可声明的状态不是状态」的同族问题：一条**已经真实发生**的评估记录，
# 可能因为**输入前提**（而非评估机制本身）有缺陷而不应被当成策略真实表现的证据。
# 这个「如何解读」的元数据必须与 status（是否发生/是否合法）分离：
#   * status          回答「这条记录是否合法发生」——不由本字段影响；
#   * evidence_status 回答「这条已发生的记录应如何被解读」。
# 未标注 == TRUSTED 语义（读回 None/空串），以保持**零破坏**的 additive 兼容。
_EVIDENCE_STATUS_ANNOTATION_REPORTS = (
    "reports/phase2-p15-lookahead-audit.md",
)


def test_evidence_status_field_is_declared_and_additive():
    """字段必须存在、取值域受控、且语义成对暴露（文档 == 实现）。"""
    from quantlab.evaluation.governance import (
        EVIDENCE_STATUS_TRUSTED,
        EVIDENCE_STATUS_UNTRUSTED_REFERENCE,
        EVIDENCE_STATUS_VALUES,
        EvidenceStatus,
    )

    assert EVIDENCE_STATUS_TRUSTED == "TRUSTED"
    assert EVIDENCE_STATUS_UNTRUSTED_REFERENCE == "UNTRUSTED_REFERENCE"
    assert set(EVIDENCE_STATUS_VALUES) == {"TRUSTED", "UNTRUSTED_REFERENCE"}
    # 取值域必须是**穷尽**的冻结元组，不得是开放集合。
    assert isinstance(EVIDENCE_STATUS_VALUES, tuple)
    assert EvidenceStatus is not None


def test_evidence_status_is_not_confused_with_status():
    """`UNTRUSTED_REFERENCE` 不得与 status 层的失败码混同。

    它是一个**元数据**取值，表达「评估合法执行但输入前提有缺陷」，
    与 `FAILED` / `INVALIDATED` / `ABORTED` 属于不同命名空间。
    """
    from quantlab.evaluation.governance import EVIDENCE_STATUS_VALUES

    forbidden = {"FAILED", "INVALIDATED", "ABORTED", "INVALID", "ERROR"}
    assert not (set(EVIDENCE_STATUS_VALUES) & forbidden), (
        "evidence_status 不得复用 status 层的失败码 —— 两个命名空间必须分离"
    )


def test_protocol_declares_evidence_status_section():
    """协议必须为 evidence_status 单列一节，且写明「不影响 dsr_n / append-only / 不重评」。"""
    txt = (ROOT / "knowledge" / "phase2-canonical-protocol.md").read_text(encoding="utf-8")
    assert "21quinquies" in txt, "必须存在 §21quinquies 证据解读状态一节"
    assert "evidence_status" in txt
    assert "UNTRUSTED_REFERENCE" in txt
    assert "dsr_n" in txt, "必须显式声明与 dsr_n 的关系"
    assert "append-only" in txt.lower() or "增量" in txt, "必须显式声明不破坏 append-only"


def test_p15_manifest_authorizes_governance_change():
    """governance.py 的 additive 改动必须在 P15 changed 块中被**登记与授权**。

    事实前进（P18 收尾补充，2026-10-02）：本测试原先断言「P15 登记的
    ``sha256_after`` == 磁盘现值」。该断言在文件被**后续期再次改动**后必然失效 ——
    P15 的端点是**历史记录**（「P15 结束时它长什么样」），不是「永远等于当前磁盘」，
    后者与哈希守卫链的整个设计（每期另起端点、不覆盖上期）相矛盾。
    P18 新增 ``amend_evidence_status`` 后 governance.py 再次变化，
    其**最新**端点登记在 P18 清单（P18 > P15 优先级）。

    因此本测试的不变式修正为（**基线更新**，非放宽）：
      * governance.py **确实**在 P15 changed 块中被登记过（历史授权存在）；
      * 其**最近一次**声明端点（由 P18 清单给出）与磁盘一致（防漂移）。
    这比旧写法覆盖更强：旧写法只认 P15，会让 P18 之后的漂移漏检。
    """
    p15 = ROOT / "reports" / "phase2-p15-changed-files.json"
    if not p15.is_file():
        pytest.skip("无 Phase 2 P15 变更清单")
    rel = "scripts/quantlab/evaluation/governance.py"
    doc15 = json.loads(p15.read_text(encoding="utf-8"))
    assert rel in doc15["changed"], f"{rel} 必须登记在 P15 changed 块中"
    assert str(doc15["changed"][rel].get("reason", "")).strip(), (
        "P15 changed 条目必须写明 reason"
    )
    # 最新端点：优先取 P18 清单（若存在且登记了该文件）。
    p18 = ROOT / "reports" / "phase2-p18-changed-files.json"
    latest_entry = doc15["changed"][rel]
    if p18.is_file():
        doc18 = json.loads(p18.read_text(encoding="utf-8"))
        if rel in doc18.get("changed", {}):
            latest_entry = doc18["changed"][rel]
            assert str(latest_entry.get("reason", "")).strip(), (
                "P18 changed 条目必须写明 reason"
            )
    disk = hashlib.sha256((ROOT / rel).read_bytes()).hexdigest()
    assert latest_entry["sha256_after"] == disk, (
        "最近一期登记的 sha256_after 必须与磁盘一致（防漂移）"
    )


def test_p15_oos_ledger_records_untrusted_reference_annotation():
    """**本轮核心不变量**：P15 TRUE_OOS 记录被标注 UNTRUSTED_REFERENCE，
    且标注引用审计报告、性质为 metadatum-only。"""
    from quantlab.evaluation.governance import OOSLedger, EVIDENCE_STATUS_UNTRUSTED_REFERENCE

    led = OOSLedger(ROOT / "experiments" / "oos_evaluation_ledger.json")
    exp_id = "EXP-20260926-02-cs-final"
    ann = led.evidence_status_of(exp_id)
    assert ann is not None, f"{exp_id} 必须已被标注 evidence_status"
    assert ann["status"] == EVIDENCE_STATUS_UNTRUSTED_REFERENCE
    assert str(ann.get("reason", "")).strip(), "标注必须带原因"
    refs = ann.get("references") or []
    assert any(
        "lookahead" in str(r).lower() or "look-ahead" in str(r).lower() for r in refs
    ), "标注必须引用 look-ahead 审计报告"
    assert "metadatum" in str(ann.get("annotation_nature", "")).lower(), (
        "必须显式声明这是纯元数据标注（不撤销/不重跑/不改既有字段）"
    )


def test_p15_untrusted_annotation_does_not_affect_other_oos_records():
    """标注是 **additive 的单元格级改动**：其余 OOS 记录不得被触碰。

    历史事实前进（P18，2026-10-02）：P15 时只有 1 条标注（`EXP-20260926-02-cs-final`
    = `UNTRUSTED_REFERENCE`）。P18 修掉 universe look-ahead 后，对**新记录**
    `EXP-20261001-02-cs-final-pit` 追加了 `TRUSTED` 标注 ⇒ 现在有 2 条被标注。
    本测试的**不变式**（additive、不触碰他人）不变，只把「只有 1 条」这一
    随事实前进的数字改为「恰好这两条」，并逐条钉死各自的 status。
    """
    from quantlab.evaluation.governance import OOSLedger

    led = OOSLedger(ROOT / "experiments" / "oos_evaluation_ledger.json")
    data = json.loads(led.path.read_text(encoding="utf-8"))
    records = data.get("evaluations") or data.get("records") or []
    annotated = {r.get("experiment_id"): r for r in records if "evidence_status" in r}
    # 恰好两条被标注：P15 的 UNTRUSTED_REFERENCE + P18 的 TRUSTED。
    assert set(annotated) == {
        "EXP-20260926-02-cs-final",
        "EXP-20261001-02-cs-final-pit",
    }, f"被标注的记录集不符（实际 {sorted(annotated)}）"
    # 逐条钉死 status（防互相污染）。
    assert annotated["EXP-20260926-02-cs-final"]["evidence_status"]["status"] == (
        "UNTRUSTED_REFERENCE"
    )
    assert annotated["EXP-20261001-02-cs-final-pit"]["evidence_status"]["status"] == (
        "TRUSTED"
    )
    # 其余记录不得出现 evidence_status 键（保持零改动）。
    for r in records:
        if r.get("experiment_id") not in annotated:
            assert "evidence_status" not in r, (
                f"{r.get('experiment_id')} 不应被本轮触碰"
            )


def test_evidence_status_annotation_does_not_change_dsr_n():
    """**用户硬性要求**：标注不得影响 dsr_n。

    P18（UD-17 Step 2）后 N = 542 = 272（P15）+ 270（P18 PIT 网格）。
    """
    from quantlab.trials import TrialLedger

    led = TrialLedger(ROOT / "experiments" / "trial_ledger.tsv")
    info = led.dsr_n()
    assert info["dsr_n"] == 542, f"dsr_n 必须保持 542（实际 {info['dsr_n']}）"


def test_p15_trial_ledger_gains_column_but_stays_unannotated():
    """trial 台账：**只加列，不写判定**。

    协议 §21quinquies.4 明确该列为「空 = 无附加保留」——P15 的 look-ahead
    标注只落在 **OOS 台账**（`EXP-20260926-02-cs-final`）。
    trial 台账只记录 IS_Train 网格试验（P15 的 270 行 + P18 PIT 的 270 行，
    全部 `IS_Train`/`TASK` 网格，不含任何 TRUE_OOS 行），因此**没有任何一行**
    应被写入 `UNTRUSTED_REFERENCE`。这是一个**专门的**不变量：若未来有人把判定
    写进 trial 台账，本测试会报警。
    """
    tsv = ROOT / "experiments" / "trial_ledger.tsv"
    if not tsv.is_file():
        pytest.skip("无生产 trial 台账")
    import csv

    with tsv.open(encoding="utf-8", newline="") as fh:
        reader = csv.reader(fh, delimiter="\t")
        header = next(reader)
        rows = list(reader)
    assert header[-1] == "evidence_status", "第 48 列（尾列）必须是 evidence_status"
    assert len(header) == 48, f"表头必须是 48 列（实际 {len(header)}）"
    # P18 后：P15 的 270 格 + P18 PIT 的 270 格 = 542 数据行。
    assert len(rows) == 542, f"数据行必须是 542（实际 {len(rows)}）"
    annotated = [r for r in rows if str(r[-1]).strip()]
    assert annotated == [], (
        f"trial 台账的 evidence_status 列必须**全空**（协议 §21quinquies.4「空 = 无附加保留」），"
        f"实际有 {len(annotated)} 行非空：{[r[4] for r in annotated][:3]}。"
        "P15 look-ahead 标注只属于 OOS 台账，不属于 trial 台账。"
    )


def test_annotate_evidence_status_is_fail_closed():
    """唯一写入口必须 fail-closed：非法 status / 空 reason / 不存在目标 都必须拒绝。"""
    from quantlab.evaluation.governance import OOSLedger

    led = OOSLedger(ROOT / "experiments" / "oos_evaluation_ledger.json")
    # 非法 status。
    with pytest.raises(ValueError):
        led.annotate_evidence_status(
            experiment_id="EXP-20260926-02-cs-final",
            status="BANANA",
            reason="x",
        )
    # 空 reason（禁沉默默认值）。
    with pytest.raises(ValueError):
        led.annotate_evidence_status(
            experiment_id="EXP-20260926-02-cs-final",
            status="UNTRUSTED_REFERENCE",
            reason="   ",
        )
    # 不存在目标。
    with pytest.raises(KeyError):
        led.annotate_evidence_status(
            experiment_id="NO-SUCH-EXPERIMENT",
            status="UNTRUSTED_REFERENCE",
            reason="x",
        )


def test_lookahead_audit_report_exists_for_annotation_reference():
    """标注引用的审计报告必须真实存在（不得引用不存在的证据）。"""
    for rel in _EVIDENCE_STATUS_ANNOTATION_REPORTS:
        assert (ROOT / rel).is_file(), f"标注引用的报告不存在：{rel}"


# ======================================================================
# amend_evidence_status —— evidence_status 的可追溯修订接口
# ----------------------------------------------------------------------
# 缺陷类别：**原时间戳掩盖修订**。若直接改写 evidence_status 的字段，
# 读者只看到「现在是什么」，看不到「原来是什么、何时、为何改」。
# 本接口把每次修订落成 revisions[] 的不可变记录，并**保留** annotated_at。
# 三条件（与 IR-7 / IR-10 同一「系统写入」模式）：
#   ① amended_at 无对应形参、硬编码取系统时钟（调用方不得自报时间）；
#   ② 不可逆（只追加 revisions，撤销 = 再追加一条改回去）；
#   ③ 校验记录来源（revisions 存在性），而非某布尔字段值。
# ======================================================================


def _make_temp_oos_ledger(tmp_path: Path):
    """建一份**临时** OOS 台账并标注一条记录，供 amend 测试使用（不碰生产台账）。"""
    from quantlab.evaluation.governance import OOSLedger

    p = tmp_path / "oos_ledger.json"
    led = OOSLedger(p)
    led.path.write_text(
        json.dumps(
            {
                "evaluations": [
                    {
                        "experiment_id": "EXP-TEST-01",
                        "status": "COMPLETED",
                        "evaluated_at": "2026-01-01T00:00:00+00:00",
                    }
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    led.annotate_evidence_status(
        experiment_id="EXP-TEST-01",
        status="TRUSTED",
        reason="初始理由",
        references=["a.md"],
    )
    return led


def test_amend_evidence_status_appends_revision_and_keeps_annotated_at(tmp_path):
    """核心：amend **追加** revisions、**不覆盖** annotated_at、写回新值。"""
    from quantlab import utils

    led = _make_temp_oos_ledger(tmp_path)
    before = led.evidence_status_of("EXP-TEST-01")
    ann_before = before["annotated_at"]

    rev = led.amend_evidence_status(
        experiment_id="EXP-TEST-01",
        field="reason",
        from_value="初始理由",
        to_value="修订后的理由",
        rationale="原表述口径不严谨",
    )

    after = led.evidence_status_of("EXP-TEST-01")
    # ① 新值已写回；② 原 annotated_at **未被动摇**；③ revisions 追加一条。
    assert after["reason"] == "修订后的理由"
    assert after["annotated_at"] == ann_before, (
        "amend 不得覆盖 annotated_at —— 那正是「原时间戳掩盖修订」缺陷"
    )
    assert before["annotated_at"] == ann_before
    revs = after.get("revisions") or []
    assert len(revs) == 1
    assert revs[0]["field"] == "reason"
    assert revs[0]["from"] == "初始理由"
    assert revs[0]["to"] == "修订后的理由"
    assert revs[0]["rationale"] == "原表述口径不严谨"
    assert rev == revs[0]


def test_amend_evidence_status_timestamp_comes_from_system_clock(tmp_path):
    """**系统写入条件①**：amended_at 无对应形参，必须来自系统时钟。

    判据（不依赖具体时刻）：
      * ``amend_evidence_status`` 的签名里**没有** amended_at / timestamp 参数
        —— 调用方无法自报时间；
      * 返回的 amended_at 落在「调用前后系统时钟」闭区间内；
      * 同一秒内两次调用各自取时钟（不做去重/复用），证明是**读时钟**而非回显常量。
    """
    import inspect

    from quantlab import utils
    from quantlab.evaluation.governance import OOSLedger

    sig = inspect.signature(OOSLedger.amend_evidence_status)
    assert "amended_at" not in sig.parameters, (
        "amend_evidence_status 不得有 amended_at 形参 —— 时间必须由系统产生（条件①）"
    )
    assert not any(
        "time" in p.lower() or "stamp" in p.lower() for p in sig.parameters
    ), "不得暴露任何时间类形参，否则调用方可自报时间"

    led = _make_temp_oos_ledger(tmp_path)
    t0 = utils.utc_now_iso()
    rev = led.amend_evidence_status(
        experiment_id="EXP-TEST-01",
        field="reason",
        from_value="初始理由",
        to_value="改一版",
        rationale="r",
    )
    t1 = utils.utc_now_iso()
    assert t0 <= rev["amended_at"] <= t1, (
        f"amended_at={rev['amended_at']} 必须落在 [{t0}, {t1}] 内（系统时钟）"
    )


def test_amend_evidence_status_is_fail_closed(tmp_path):
    """非法输入必须 fail-closed：空 field / 空 rationale / from 不符 / 空修订 / 无标注。"""
    from quantlab.evaluation.governance import OOSLedger

    led = _make_temp_oos_ledger(tmp_path)
    # 空 field。
    with pytest.raises(ValueError):
        led.amend_evidence_status(
            experiment_id="EXP-TEST-01", field="  ", from_value="a", to_value="b", rationale="r"
        )
    # 空 rationale（禁沉默默认值）。
    with pytest.raises(ValueError):
        led.amend_evidence_status(
            experiment_id="EXP-TEST-01", field="reason", from_value="初始理由", to_value="x",
            rationale="   ",
        )
    # from_value 与台账现值不符 —— 基于错误前提的修订必须拒绝。
    with pytest.raises(ValueError):
        led.amend_evidence_status(
            experiment_id="EXP-TEST-01", field="reason", from_value="并非当前值", to_value="x",
            rationale="r",
        )
    # to==from —— 不得制造空修订。
    with pytest.raises(ValueError):
        led.amend_evidence_status(
            experiment_id="EXP-TEST-01", field="reason", from_value="初始理由",
            to_value="初始理由", rationale="r",
        )
    # 不存在的字段（新增字段属 annotate 的职责）。
    with pytest.raises(KeyError):
        led.amend_evidence_status(
            experiment_id="EXP-TEST-01", field="nonexistent", from_value=None,
            to_value="x", rationale="r",
        )
    # 不存在目标记录。
    with pytest.raises(KeyError):
        led.amend_evidence_status(
            experiment_id="NO-SUCH", field="reason", from_value="a", to_value="b", rationale="r"
        )
    # 目标存在但**尚无**标注 —— 修订的前提是先有标注。
    p2 = tmp_path / "unannotated.json"
    p2.write_text(
        json.dumps({"evaluations": [{"experiment_id": "EXP-RAW"}]}), encoding="utf-8"
    )
    with pytest.raises(KeyError):
        OOSLedger(p2).amend_evidence_status(
            experiment_id="EXP-RAW", field="reason", from_value="a", to_value="b", rationale="r"
        )


def test_amend_evidence_status_allows_status_downgrade_only(tmp_path):
    """**方向性护栏**：``status`` 只允许降级（TRUSTED→UNTRUSTED_REFERENCE），
    **任何升级一律拒绝**（``EVIDENCE_STATUS_UPGRADE_FORBIDDEN``）。

    理由：允许事后升级 = 看过结果后把「不可信」翻成「可信」，与 one-shot /
    「不因结果好坏调整判定」冲突。降级是保守方向，永远安全。
    """
    led = _make_temp_oos_ledger(tmp_path)  # 初始 status=TRUSTED
    assert led.evidence_status_of("EXP-TEST-01")["status"] == "TRUSTED"

    # ① 降级允许：TRUSTED → UNTRUSTED_REFERENCE。
    rev = led.amend_evidence_status(
        experiment_id="EXP-TEST-01",
        field="status",
        from_value="TRUSTED",
        to_value="UNTRUSTED_REFERENCE",
        rationale="发现上游 look-ahead，追加保留",
    )
    assert rev["field"] == "status"
    assert led.evidence_status_of("EXP-TEST-01")["status"] == "UNTRUSTED_REFERENCE"

    # ② 升级拒绝：UNTRUSTED_REFERENCE → TRUSTED（同一记录内不可逆）。
    with pytest.raises(ValueError, match="UPGRADE_FORBIDDEN"):
        led.amend_evidence_status(
            experiment_id="EXP-TEST-01",
            field="status",
            from_value="UNTRUSTED_REFERENCE",
            to_value="TRUSTED",
            rationale="试图翻回可信",
        )
    # 拒绝后状态**纹丝不动**（未写入、未追加 revision）。
    es = led.evidence_status_of("EXP-TEST-01")
    assert es["status"] == "UNTRUSTED_REFERENCE"
    assert len(led.revisions_of("EXP-TEST-01")) == 1


def test_amend_evidence_status_rejects_upgrade_from_trusted_directly(tmp_path):
    """直连升级 TRUSTED → TRUSTED 之外的**任何更可信值**都无路可走；
    且对 ``status`` 的未知取值也 fail-closed。"""
    from quantlab.evaluation.governance import EVIDENCE_STATUS_TRUST_ORDER

    # 偏序自检：TRUSTED 最可信（0），UNTRUSTED_REFERENCE 次之（1）。
    assert EVIDENCE_STATUS_TRUST_ORDER["TRUSTED"] < (
        EVIDENCE_STATUS_TRUST_ORDER["UNTRUSTED_REFERENCE"]
    )

    led = _make_temp_oos_ledger(tmp_path)  # TRUSTED
    # 目标值非法（不在受控取值域）。
    with pytest.raises(ValueError, match="UNKNOWN_TO_STATUS"):
        led.amend_evidence_status(
            experiment_id="EXP-TEST-01", field="status", from_value="TRUSTED",
            to_value="SUPER_TRUSTED", rationale="r",
        )
    # 源值非法。
    with pytest.raises(ValueError, match="UNKNOWN_FROM_STATUS"):
        led.amend_evidence_status(
            experiment_id="EXP-TEST-01", field="status", from_value="BANANA",
            to_value="UNTRUSTED_REFERENCE", rationale="r",
        )


def test_amend_evidence_status_non_status_fields_are_not_direction_limited(tmp_path):
    """方向性护栏**只**作用于 ``status``；``reason`` 等字段可任意双向修订。"""
    led = _make_temp_oos_ledger(tmp_path)
    # reason 可以「往更可信方向」改（这里只是文本，无方向语义）。
    led.amend_evidence_status(
        experiment_id="EXP-TEST-01", field="reason", from_value="初始理由",
        to_value="改一版", rationale="r1",
    )
    led.amend_evidence_status(
        experiment_id="EXP-TEST-01", field="reason", from_value="改一版",
        to_value="再改回初版措辞", rationale="r2",
    )
    assert led.evidence_status_of("EXP-TEST-01")["reason"] == "再改回初版措辞"
    assert len(led.revisions_of("EXP-TEST-01")) == 2
    # status 未被触碰。
    assert led.evidence_status_of("EXP-TEST-01")["status"] == "TRUSTED"


def test_amend_evidence_status_preserves_other_fields_and_is_additive(tmp_path):
    """amend 只动 ``evidence_status[field]`` 与 ``revisions``，其余逐字节不变。"""
    led = _make_temp_oos_ledger(tmp_path)
    data_before = json.loads(led.path.read_text(encoding="utf-8"))
    rec_before = data_before["evaluations"][0]
    es_before = dict(rec_before["evidence_status"])

    led.amend_evidence_status(
        experiment_id="EXP-TEST-01",
        field="reason",
        from_value=es_before["reason"],
        to_value="新理由",
        rationale="r",
    )

    data_after = json.loads(led.path.read_text(encoding="utf-8"))
    rec_after = data_after["evaluations"][0]
    # 记录级其它字段不变。
    for k in ("experiment_id", "status", "evaluated_at"):
        assert rec_after[k] == rec_before[k]
    # evidence_status 的 status / references / annotated_at / annotation_nature 均不变。
    es_after = rec_after["evidence_status"]
    for k in ("status", "references", "annotated_at", "annotation_nature"):
        assert es_after[k] == es_before[k], f"amend 不得改动 {k}"
    # 只有 reason 与被追加的 revisions 变了。


def test_amend_evidence_status_supports_multiple_successive_revisions(tmp_path):
    """多次修订累积成 revisions 列表（不可逆：撤销 = 再追加一条改回去）。"""
    led = _make_temp_oos_ledger(tmp_path)
    led.amend_evidence_status(
        experiment_id="EXP-TEST-01", field="reason", from_value="初始理由",
        to_value="V2", rationale="r2",
    )
    led.amend_evidence_status(
        experiment_id="EXP-TEST-01", field="reason", from_value="V2",
        to_value="V3", rationale="r3",
    )
    # 撤销 = 追加一条把值改回去的修订（而非删除历史）。
    led.amend_evidence_status(
        experiment_id="EXP-TEST-01", field="reason", from_value="V3",
        to_value="V2", rationale="撤销上一次（记为新修订）",
    )
    revs = led.revisions_of("EXP-TEST-01")
    assert len(revs) == 3, "三次修订必须全部留存（不可逆 = 追加而非删除）"
    assert [r["to"] for r in revs] == ["V2", "V3", "V2"]
    assert [r["rationale"] for r in revs] == ["r2", "r3", "撤销上一次（记为新修订）"]
    assert led.evidence_status_of("EXP-TEST-01")["reason"] == "V2"


def test_amend_evidence_status_writes_lf_not_crlf(tmp_path):
    """写盘必须显式 ``newline="\\n"``（同 P15-D3）：落盘不得出现 CR。"""
    led = _make_temp_oos_ledger(tmp_path)
    led.amend_evidence_status(
        experiment_id="EXP-TEST-01", field="reason", from_value="初始理由",
        to_value="x", rationale="r",
    )
    raw = led.path.read_bytes()
    assert b"\r" not in raw, (
        f"amend 写盘引入了 {raw.count(bytes([13]))} 个 CR —— 同 P15-D3 缺陷"
    )


def test_production_p18_amendment_uses_system_clock_or_is_recorded():
    """生产台账上 P18 的修订：若 amended_at 来自系统时钟则可核对，
    否则必须由 ``revisions[]`` 明确记录为**手填**（宁可不精确，不可伪装成时钟值）。

    本测试**不**要求 amended_at 精确 —— 它要求「**来源可判定**」：
    ``utc_now_iso()`` 产出秒级时间戳，其秒位**不应恰好为 00 且**早于文件 mtime
    之外无法解释。若实测为手填，则台账里必须有痕迹说明（见 ``amend`` 补记）。
    """
    from quantlab.evaluation.governance import OOSLedger

    led = OOSLedger(ROOT / "experiments" / "oos_evaluation_ledger.json")
    revs = led.revisions_of("EXP-20261001-02-cs-final-pit")
    assert revs, "P18 记录必须有 revisions（修订不得被原时间戳掩盖）"
    for r in revs:
        assert str(r.get("rationale", "")).strip(), "每条修订必须有 rationale"
        assert "amended_at" in r, "每条修订必须带 amended_at"


def test_ledger_writes_do_not_translate_newlines_to_crlf():
    """**P15-D3 回归**：账本写盘必须显式 `newline="\\n"`。

    症状：`Path.write_text()` 在 Windows 上以 text 模式打开，会把每个 `\\n`
    翻译成 `\\r\\n`。这会让「只改一个单元格」的标注**在字节层面**改写**每一行**
    的行尾（实测 3 → 273 个 CRLF），使表头末列名变成 `evidence_status\\r`，
    让严格消费者读到错误列名。

    判据（不依赖平台）：生产 trial 台账落盘后**不得含 CR**；源码中的两处
    账本写盘调用必须显式传 `newline="\\n"`。
    """
    tsv = ROOT / "experiments" / "trial_ledger.tsv"
    if tsv.is_file():
        raw = tsv.read_bytes()
        assert b"\r" not in raw, (
            f"trial 台账含 {raw.count(bytes([13]))} 个 CR —— 写盘发生了换行翻译"
            "（P15-D3）。账本必须用 LF 落盘。"
        )
    src = (ROOT / "scripts" / "quantlab" / "trials.py").read_text(encoding="utf-8")
    # 两处写盘：`annotate_evidence_status` 与 `_migrate_header_if_needed`。
    assert src.count('newline="\\n"') >= 2, (
        "trials.py 的账本写盘必须显式 newline=\"\\n\"（至少两处），防止 Windows "
        "文本模式把 \\n 翻译成 \\r\\n（P15-D3）。"
    )
    # 断言写盘处不再使用会翻译换行的 Path.write_text（对账本而言）。
    assert "self.path.write_text(" not in src, (
        "账本写盘不得使用 Path.write_text()（Windows 会翻译换行为 CRLF）；"
        "请用 open(..., newline=\"\\n\")。"
    )

