"""DSR Trial Count 测试（DSR-DESIGN §3.5/§5.3；授权 §6 —— 最重要原则）。

**2026-09-25 更新（D3 接线）**：N 的定义收紧为协议 §3.1 ——

    dsr_n = COUNT(unique trial_id WHERE counts_toward_dsr_n == true)

计数单位是**唯一 trial_id**（不是行数），哪些操作计入由 §2.4 矩阵裁定。
此前本文件测的是「``executed_trials`` = 已尝试总数」，那是**行级**语义；
D3 之后「已尝试总数」是 ``execution_count``，而 **N 是 trial 级去重**。
两者在「一行 = 一次执行 = 一个 trial」时数值相同，但语义不同 —— 本文件
因此同时锚定两条口径，防止两者被重新合并（§2.3 三计数必须独立）。

唯一权威来源 = ``experiments/trial_ledger.tsv``；无可信 N ⇒
``NOT_PERFORMED + TRIAL_COUNT_NOT_CREDIBLE``，**绝不猜测、绝不默认 N=1**。
"""

from __future__ import annotations

import pytest

from quantlab.evaluation import (
    DSRInput,
    MetricStatus,
    ReasonCode,
    deflated_sharpe_ratio,
    make_field,
    trial_count_from_ledger,
)
from quantlab.trials import TrialLedger, TrialRecord

pytestmark = pytest.mark.unit

EXP = "EXP-20260923-01-dsr"


def _inp(n=100, **over):
    base = dict(
        observed_sharpe=make_field(0.1, "x", frequency="per_bar"),
        trial_count=make_field(n, "ledger"),
        sample_size=make_field(2000, "x"),
        skewness=make_field(0.0, "x", estimator="population"),
        kurtosis=make_field(3.0, "x", estimator="population"),
        return_frequency=make_field("1h", "c"),
    )
    base.update(over)
    return DSRInput(**base)


def _write_ledger(tmp_path, rows):
    path = tmp_path / "trial_ledger.tsv"
    ledger = TrialLedger(path)
    if rows:
        ledger.append(rows)
    return str(path)


def _row(status="COMPLETED", exp=EXP, trial_id="t", trial_kind="T-01"):
    """一行 trial 记录。

    D3 之后必须带 ``trial_kind`` + ``counts_toward_dsr_n``：N 由 §2.4 矩阵
    派生，缺这两个字段的行**不计入** N（会走 ``no_counting_trials`` 失败路径）。
    ``trial_id`` 需唯一，否则会被 §3.1 去重掉。
    """
    from quantlab.trials import trial_kind_spec

    spec = trial_kind_spec(trial_kind)
    return TrialRecord(
        experiment_id=exp,
        run_id="r1",
        trial_id=trial_id,
        status=status,
        window_id="W1",
        method="rolling",
        trial_kind=spec.kind,
        counts_toward_dsr_n=spec.counts_toward_dsr_n,
        selection_opportunity=spec.is_selection_opportunity,
    )


def _rows(n, *, status="COMPLETED", exp=EXP, trial_kind="T-01"):
    """n 条**唯一 trial_id** 的 T-01 行（编号保证去重后仍是 n）。"""
    from quantlab.trials import trial_kind_spec

    spec = trial_kind_spec(trial_kind)
    return [
        TrialRecord(
            experiment_id=exp,
            run_id="r1",
            trial_id=f"t{i:05d}",
            status=status,
            window_id="W1",
            method="rolling",
            trial_kind=spec.kind,
            counts_toward_dsr_n=spec.counts_toward_dsr_n,
            selection_opportunity=spec.is_selection_opportunity,
        )
        for i in range(n)
    ]


# ------------------------------------------------------------------
# 权威来源读取
# ------------------------------------------------------------------


def test_missing_ledger_is_not_performed_never_guessed(tmp_path):
    f = trial_count_from_ledger(str(tmp_path / "nope.tsv"), EXP)
    assert f.value is None
    assert f.status == MetricStatus.NOT_PERFORMED.value
    assert f.reason == ReasonCode.TRIAL_COUNT_NOT_CREDIBLE.value
    assert "missing" in f.source


def test_empty_ledger_is_not_performed(tmp_path):
    path = _write_ledger(tmp_path, [])
    f = trial_count_from_ledger(path, EXP)
    assert f.reason == ReasonCode.TRIAL_COUNT_NOT_CREDIBLE.value


def test_experiment_without_rows_is_not_performed(tmp_path):
    path = _write_ledger(tmp_path, [_row(exp="OTHER-EXP")])
    f = trial_count_from_ledger(path, EXP)
    assert f.reason == ReasonCode.TRIAL_COUNT_NOT_CREDIBLE.value


def test_dsr_n_counts_all_attempted_trials_not_only_success(tmp_path):
    """授权 §6：搜索 001..500 选中 500 ⇒ N = 500（**含** FAILED/REJECTED/...）。

    D3 之后 N 是**唯一 trial_id 去重计数**；本测试的 500 行各有唯一 trial_id，
    故 N = 500 与「已尝试总数」一致 —— 这正是「失败也要计入」的口径：
    一次失败的尝试**仍然是**一次参数候选评估，仍然构成选择机会。
    """
    rows = [_row(status=s, trial_id=f"init{i}")
            for i, s in enumerate(
                ("COMPLETED", "COMPLETED", "FAILED", "REJECTED", "INVALID", "ABORTED"))]
    rows += _rows(494)
    path = _write_ledger(tmp_path, rows)
    f = trial_count_from_ledger(path, EXP)
    assert f.value == 500
    assert f.status == MetricStatus.COMPLETED.value
    assert "dsr_n=500" in f.source
    assert f.meta["execution_count"] == 500
    assert "COUNT(unique trial_id" in f.meta["definition"]
    assert "len(df)" in f.meta["forbidden_n_sources"]


def test_dsr_n_dedups_by_trial_id_not_by_row(tmp_path):
    """§3.1：N 按**唯一 trial_id** 去重 —— 行数多于 N 时不得虚高。"""
    rows = [_row(trial_id="same") for _ in range(10)]  # 同一 trial_id 10 行
    rows += _rows(3)  # 3 个唯一 trial_id
    path = _write_ledger(tmp_path, rows)
    f = trial_count_from_ledger(path, EXP)
    assert f.meta["execution_count"] == 13
    assert f.value == 4, "N = 唯一 trial_id 数（1 + 3），不是 13"


def test_zero_trials_contradicts_observed_sr():
    """有 SR_obs 却记录零次尝试 = 矛盾输入 → fail-closed（E16）；而
    账本「无该实验行」→ 诚实 NOT_PERFORMED（不猜）。"""
    r = deflated_sharpe_ratio(_inp(n=0))
    assert r["value"] is None and r["status"] == "FAILED"
    assert r["reason"] == ReasonCode.INVALID_INPUT.value


def test_read_error_is_honest_failure(tmp_path):
    """路径是目录 → 读取异常 → 诚实失败（不猜 0、不猜 1）。"""
    f = trial_count_from_ledger(str(tmp_path), EXP)
    assert f.value is None
    assert f.reason == ReasonCode.TRIAL_COUNT_NOT_CREDIBLE.value


def test_n_from_ledger_flows_into_expected_max_sharpe(tmp_path):
    path = _write_ledger(tmp_path, _rows(50))
    f = trial_count_from_ledger(path, EXP)
    r = deflated_sharpe_ratio(_inp(trial_count=f))
    assert r["status"] == "COMPLETED"
    assert r["inputs"]["trial_count"]["value"] == 50
    # E[max Z_50] 必须真实进入计算
    from quantlab.evaluation import expected_max_z
    assert r["intermediate"]["e_max_z"] == pytest.approx(expected_max_z(50), rel=1e-15)


def test_monte_carlo_rows_do_not_count_toward_n(tmp_path):
    """§2.4 T-06：Monte Carlo 是 execution 但**不是** trial —— 不进 N。"""
    rows = _rows(3)  # 3 个真实选择机会
    rows += [_row(trial_id=f"mc{i}", trial_kind="T-06") for i in range(100)]
    path = _write_ledger(tmp_path, rows)
    f = trial_count_from_ledger(path, EXP)
    assert f.value == 3, "100 次 Monte Carlo 重采样不得计入 N"
    assert f.meta["execution_count"] == 103


def test_propagation_of_not_credible_blocks_computation(tmp_path):
    bad = trial_count_from_ledger(str(tmp_path / "missing.tsv"), EXP)
    r = deflated_sharpe_ratio(_inp(trial_count=bad))
    assert r["value"] is None
    assert r["status"] == MetricStatus.NOT_PERFORMED.value
    assert r["reason"] == ReasonCode.TRIAL_COUNT_NOT_CREDIBLE.value
    assert r["intermediate"] is None  # 未计算任何中间量
    assert r["failed_input"] == "trial_count"


def test_historical_unknown_is_never_guessed():
    """历史计数永久 UNKNOWN（trials.historical_assessment 立场）——
    DSR 层的表达就是 NOT_PERFORMED：没有可信 N 就没有资格谈多重检验校正。
    """
    from quantlab.trials import HISTORICAL_COUNT_UNKNOWN, historical_assessment
    assert HISTORICAL_COUNT_UNKNOWN == "UNKNOWN"
    # 空目录 → UNKNOWN（不生成任何 trial_id）
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        h = historical_assessment(d)
    assert h["status"] == "UNKNOWN"
    assert "禁止补造" in h["rule"]
