"""DSR N / Multiple Testing 接线的边界测试（2026-09-25）。

用户任务书（DSR / Multiple Testing 接线）明确要求覆盖两个边界场景：

  1. **同一策略换参数重算算不算新 trial？**
     —— 算。参数搜索**不**递增 ``strategy_version``（D15 §12.7），而是产生
     新的 **trial**（新 ``trial_id`` + 新 ``param_hash``）。这正是
     Multiple Testing 要防的「测很多组合然后挑最好的」的计数基础。
     反例：同一 ``trial_id`` 的重复行**不得**让 N 变大（§3.1 去重）。

  2. **Monte Carlo 模拟不应被算作 trial**
     —— §2.4 ``T-06`` 的 ``counts_toward_dsr_n = false``：
     重采样是对**同一**策略的分布刻画，不产生新假设。若计入会把 N 抬到
     10^4 量级而失真（§2.5 强制禁令）。

另覆盖：T-01/T-02/T-07 计入、T-03/T-11 不计入、T-13 = UNKNOWN、
五计数分离（§3.2）、以及「不得用 len(df) 代替 N」（§3.3）。
"""

from __future__ import annotations

import pytest

from quantlab.trials import (
    DSR_N_DEFINITION,
    LEDGER_COLUMNS,
    TRIAL_KIND_MATRIX,
    TrialLedger,
    TrialStatus,
    classify_operation,
    dsr_n_from_ledger,
    five_counts,
    trial_kind_spec,
)

pytestmark = pytest.mark.unit

EXP = "EXP-DSR-N-TEST"
EXP2 = "EXP-DSR-N-TEST-2"


def _ledger(tmp_path) -> TrialLedger:
    return TrialLedger(tmp_path / "trial_ledger.tsv")


# ======================================================================
# 边界 1：同一策略换参数重算 = 新 trial
# ======================================================================


def test_same_strategy_different_params_counts_as_new_trial(tmp_path):
    """**边界场景 ①**：同一策略换参数重算 → 新 trial → N +1。

    参数搜索不递增 ``strategy_version``（D15 §12.7），而是产生新的 trial。
    这正是 Multiple Testing 要防的情形：测 N 组参数、挑最好的那组，
    选择偏差必须按 N 校正 —— 若把「同一策略」当成一个 trial，N 会被
    严重低估。
    """
    led = _ledger(tmp_path)
    # 同一 strategy_id / strategy_version，三组不同参数 ⇒ 三次 T-01 trial。
    for i, (f, s) in enumerate([(12, 26), (10, 30), (5, 20)], start=1):
        led.record_trial(
            experiment_id=EXP,
            run_id="R1",
            trial_id=f"{EXP}::grid::{f}-{s}",
            trial_kind="T-01",
            strategy_id="ma_crossover",
            strategy_version="ma_crossover-0.1.0",  # 三行相同！
            fast_window=f,
            slow_window=s,
            param_hash=f"ma_crossover:{{{f},{s}}}",
        )

    r = dsr_n_from_ledger(led)
    assert r["dsr_n"] == 3, "同策略三组参数必须计为 3 个 trial（不是 1）"
    assert r["unique_parameter_count"] == 3
    assert r["trial_count"] == 3
    # strategy_version 三行相同 —— 证明「换参数」不靠版本号区分，靠 trial_id
    df = led.load()
    assert len(set(df["strategy_version"])) == 1


def test_duplicate_trial_id_rows_do_not_inflate_n(tmp_path):
    """**去重方向**：同一 ``trial_id`` 的重复行**不得**让 N 变大（§3.1）。

    这是「同一策略换参数＝新 trial」的**反向约束**：换参数产生新
    ``trial_id`` ⇒ 计入；**不换参数**的重跑复用同一 ``trial_id`` ⇒ 不计入。
    若按 ``len(df)`` 计数，重跑会把 N 虚假抬高（把复现当成新假设）。
    """
    led = _ledger(tmp_path)
    for _ in range(5):  # 同一 trial_id 写 5 次（例如复现重跑）
        led.record_trial(
            experiment_id=EXP,
            run_id="R1",
            trial_id=f"{EXP}::single",
            trial_kind="T-01",
            param_hash="h",
        )
    led.record_trial(
        experiment_id=EXP, run_id="R1", trial_id=f"{EXP}::other", trial_kind="T-01"
    )

    r = dsr_n_from_ledger(led)
    assert r["execution_count"] == 6, "行数是 6（execution count）"
    assert r["dsr_n"] == 2, "N 必须按唯一 trial_id 去重（不是 len(df)=6）"
    assert r["counts_toward_dsr_n_true_rows"] == 6, "行级真值计数仍为 6（供审计对照）"


def test_same_params_same_trial_id_is_not_a_new_selection_opportunity(tmp_path):
    """复现跑复用同一 ``trial_id`` ⇒ 同一选择机会，不重复计入。"""
    led = _ledger(tmp_path)
    led.record_trial(
        experiment_id=EXP,
        run_id="R1",
        trial_id=f"{EXP}::12-26",
        trial_kind="T-01",
        param_hash="ma:12-26",
    )
    led.record_trial(
        experiment_id=EXP,
        run_id="R2",  # 不同 run_id
        trial_id=f"{EXP}::12-26",  # 同一 trial_id
        trial_kind="T-01",
        param_hash="ma:12-26",
    )
    r = dsr_n_from_ledger(led)
    assert r["dsr_n"] == 1


# ======================================================================
# 边界 2：Monte Carlo 不得算作 trial
# ======================================================================


def test_monte_carlo_is_not_a_trial(tmp_path):
    """**边界场景 ②**：Monte Carlo 重采样**不**计入 N（§2.4 T-06 / §2.5）。

    若把 1000 次重采样各算一个 trial，N 会被抬到 10^3–10^4 量级，
    从而把 SR* 推到荒谬的高度、让 DSR 恒为 0 —— 这是典型的「把
    分布刻画误当假设生成」缺陷。
    """
    led = _ledger(tmp_path)
    # 1 个真实 trial（计入）
    led.record_trial(
        experiment_id=EXP, run_id="R1", trial_id=f"{EXP}::t01", trial_kind="T-01"
    )
    # 1000 次 Monte Carlo 重采样（**不**计入）
    for i in range(1000):
        led.record_trial(
            experiment_id=EXP,
            run_id="R1",
            trial_id=f"{EXP}::mc::{i}",
            trial_kind="T-06",  # Monte Carlo
        )

    r = dsr_n_from_ledger(led)
    assert r["dsr_n"] == 1, "Monte Carlo 不得计入 N（否则 N 失真到 1001）"
    assert r["execution_count"] == 1001, "执行次数仍应如实记录为 1001"
    assert r["trial_count"] == 1, "T-06 的 is_trial=false（§2.4）⇒ 不计入 trial_count"
    assert r["selection_opportunity_count"] == 1


def test_monte_carlo_kind_spec_says_false():
    """§2.4 矩阵对 T-06 的裁定：``is_trial=false`` / ``counts_toward_dsr_n=false``。"""
    spec = trial_kind_spec("T-06")
    assert spec.is_execution is True
    assert spec.is_trial is False
    assert spec.is_selection_opportunity is False
    assert spec.counts_toward_dsr_n is False


def test_bootstrap_and_stress_and_windows_are_not_trials(tmp_path):
    """§2.5 强制禁令：Monte Carlo / bootstrap / stress / window 不得自动等同 trial。"""
    led = _ledger(tmp_path)
    led.record_trial(experiment_id=EXP, run_id="R", trial_id="t-real", trial_kind="T-01")
    for kind, tid in (
        ("T-03", "win"),      # walk-forward window
        ("T-06", "boot"),     # bootstrap / monte carlo
        ("T-09", "stress"),   # stress scenario
        ("T-11", "oos"),      # OOS evaluation
        ("T-04", "mtest"),    # multiple testing test
        ("T-05", "dsrcalc"),  # DSR computation
    ):
        led.record_trial(experiment_id=EXP, run_id="R", trial_id=tid, trial_kind=kind)
    assert dsr_n_from_ledger(led)["dsr_n"] == 1


# ======================================================================
# §2.4 矩阵完整性（不得被实现层悄悄改）
# ======================================================================


def test_matrix_has_13_kinds_and_only_t01_t02_t07_count():
    """§2.4 裁定：13 类操作，只有 T-01 / T-02 / T-07 计入 N。"""
    assert len(TRIAL_KIND_MATRIX) == 13
    counting = sorted(k for k, s in TRIAL_KIND_MATRIX.items() if s.counts_toward_dsr_n is True)
    assert counting == ["T-01", "T-02", "T-07"]
    unknown = sorted(k for k, s in TRIAL_KIND_MATRIX.items() if s.counts_toward_dsr_n is None)
    assert unknown == ["T-13"], "T-13 必须是 None（UNKNOWN），不得折叠为 False"


def test_t13_unknown_never_silently_becomes_false(tmp_path):
    """§3.4：历史不可恢复项 = UNKNOWN。**不得**被当成「不算」。"""
    led = _ledger(tmp_path)
    led.record_trial(experiment_id=EXP, run_id="R", trial_id="t1", trial_kind="T-01")
    led.record_trial(experiment_id=EXP, run_id="R", trial_id="hist", trial_kind="T-13")
    r = dsr_n_from_ledger(led)
    assert r["dsr_n"] == 1, "T-13 不得计入 N"
    assert r["counts_toward_dsr_n_unknown_rows"] == 1
    assert r["history_has_unknown_rows"] is True
    assert r["historical_dsr_n"] == "UNKNOWN", "历史部分必须显式标 UNKNOWN"
    assert r["dsr_n_status"] == "COMPUTED"


def test_unregistered_trial_kind_fails_closed():
    """§2.5：未登记操作不得由实现者推断归类 —— fail-closed。"""
    with pytest.raises(KeyError):
        classify_operation("T-99")


def test_record_trial_rejects_caller_supplied_counts_flag(tmp_path):
    """「是否计入 N」不得由调用方自报 —— 只能由 §2.4 矩阵派生。"""
    led = _ledger(tmp_path)
    with pytest.raises(TypeError):
        led.record_trial(
            experiment_id=EXP,
            run_id="R",
            trial_id="x",
            trial_kind="T-01",
            counts_toward_dsr_n=True,  # 不允许
        )


# ======================================================================
# §3.2 五计数分离 / §3.3 禁止 N 来源 / §20 账本 schema
# ======================================================================


def test_five_counts_are_independent(tmp_path):
    """§2.3/§3.2：execution / trial / unique_param / selection_opportunity / dsr_n 独立。"""
    led = _ledger(tmp_path)
    # 2 个计入 trial（不同 trial_id，但**同一参数**）
    led.record_trial(experiment_id=EXP, run_id="R", trial_id="a", trial_kind="T-01", param_hash="P")
    led.record_trial(experiment_id=EXP, run_id="R", trial_id="b", trial_kind="T-02", param_hash="P")
    # 1 个不计入（Monte Carlo）
    led.record_trial(experiment_id=EXP, run_id="R", trial_id="mc", trial_kind="T-06", param_hash="P")
    # 1 个窗口（无 trial 资格）
    led.record_trial(experiment_id=EXP, run_id="R", trial_id="w", trial_kind="T-03")

    r = five_counts(led)
    assert r["execution_count"] == 4
    assert r["trial_count"] == 2  # §2.4：T-01/T-02 是 trial；T-06/T-03 不是
    assert r["unique_parameter_count"] == 1  # 四行同参数
    assert r["selection_opportunity_count"] == 2  # T-01 / T-02
    assert r["dsr_n"] == 2
    # §2.3：execution / trial / dsr_n 必须能独立计算 ⇒ 本例三个数不全相等
    assert len({r["execution_count"], r["trial_count"], r["dsr_n"]}) >= 2
    assert r["execution_count"] != r["trial_count"]


def test_dsr_n_is_not_len_df(tmp_path):
    """§3.3：N 不得等于 ``len(df)``（构造一个明显不等的例子）。"""
    led = _ledger(tmp_path)
    led.record_trial(experiment_id=EXP, run_id="R", trial_id="keep", trial_kind="T-01")
    for i in range(50):
        led.record_trial(
            experiment_id=EXP, run_id="R", trial_id=f"mc{i}", trial_kind="T-06"
        )
    r = dsr_n_from_ledger(led)
    assert r["execution_count"] == 51
    assert r["dsr_n"] == 1
    assert r["dsr_n"] != r["execution_count"]
    assert "forbidden_n_sources_note" in r
    assert "len(df)" in r["forbidden_n_sources_note"]


def test_missing_ledger_is_not_performed_and_never_defaults_to_one(tmp_path):
    """账本缺失 ⇒ NOT_PERFORMED（**绝不默认 N=1**）。"""
    r = dsr_n_from_ledger(tmp_path / "nope.tsv")
    assert r["dsr_n"] is None
    assert r["dsr_n_status"] == "NOT_PERFORMED"
    assert r["historical_dsr_n"] == "UNKNOWN"


def test_definition_is_echoed_with_value():
    """§3.5：``dsr_n`` 必须与定义/来源一同呈现（让人看懂怎么来的）。"""
    assert "COUNT(unique trial_id" in DSR_N_DEFINITION
    assert "counts_toward_dsr_n == true" in DSR_N_DEFINITION


def test_ledger_columns_include_ir6_eight_columns():
    """§20.2 / IR-6：账本必须含 ``counts_toward_dsr_n`` / ``selection_opportunity`` 等 8 列。"""
    for col in (
        "counts_toward_dsr_n",
        "selection_opportunity",
        "parent_experiment_id",
        "strategy_id",
        "protocol_version",
        "search_space_version",
        "evaluation_type",
        "modification_reason",
    ):
        assert col in LEDGER_COLUMNS, f"IR-6 列缺失：{col}"


def test_ledger_is_append_only_and_tsv(tmp_path):
    """§20.1：Append-only TSV（**不建 JSON Trial Ledger**）。"""
    led = _ledger(tmp_path)
    led.record_trial(experiment_id=EXP, run_id="R", trial_id="a", trial_kind="T-01")
    led.record_trial(experiment_id=EXP, run_id="R", trial_id="b", trial_kind="T-01")
    assert led.load().shape[0] == 2
    assert led.path.suffix == ".tsv"


def test_history_is_never_fabricated(tmp_path):
    """§3.4：不得从执行数/参数数/窗口数推断历史 N。"""
    from quantlab.trials import historical_assessment

    h = historical_assessment(str(tmp_path))
    assert h["status"] in ("UNKNOWN", "PARTIAL")
    assert "禁止补造" in h["rule"]


def test_legacy_v1_ledger_without_new_columns_is_readable(tmp_path):
    """additive 兼容：1.0.0（30 列）旧账本仍可读，N 取不到时诚实标 0/UNKNOWN。"""
    p = tmp_path / "trial_ledger.tsv"
    legacy_header = "\t".join(
        c
        for c in LEDGER_COLUMNS
        if c not in (
            "counts_toward_dsr_n",
            "selection_opportunity",
            "parent_experiment_id",
            "strategy_id",
            "protocol_version",
            "search_space_version",
            "evaluation_type",
            "modification_reason",
        )
    )
    p.write_text(
        legacy_header
        + "\n"
        + "\t".join(
            "x" for _ in legacy_header.split("\t")
        )
        + "\n",
        encoding="utf-8",
    )
    led = TrialLedger(p)
    df = led.load()
    assert df.shape[0] == 1
    # 缺 counts_toward_dsr_n 列 ⇒ 不得猜测「算」或「不算」
    r = dsr_n_from_ledger(led)
    assert r["dsr_n"] == 0
    assert r["counts_toward_dsr_n_unknown_rows"] >= 1


# ======================================================================
# P11：N 从 1 涨到 2 ⇒ 折扣**真实生效**（可验证）
# ======================================================================


def test_n_two_produces_nonzero_e_max_z_and_actual_deflation():
    """**P11 的核心断言**：N=2 时 ``E[max Z_2] > 0`` ⇒ DSR 严格低于未折扣 PSR。

    为什么必须写这条测试：``N=1`` 时 ``E[max Z_1] = 0``，DSR 在数值上**退化成**
    未折扣的 PSR —— 「折扣机制已接线」这句话在 N=1 下**不可验证**。
    只有 N≥2 才让 ``E[max Z_N] > 0``，折扣成为可观测事实。

    本测试**不读生产账本**（会随真实实验增减而抖动），而是显式构造 N=1 / N=2
    两个输入，断言三件事：
      ① ``E[max Z_1] == 0.0``（精确特判，不是近似）；
      ② ``E[max Z_2] > 0``（闭式非零）；
      ③ 同一 ``SR_obs`` / ``T`` / ``γ3`` / ``γ4`` 下，``DSR(N=2) < PSR(N=1)``，
         且差值**恰好**由 ``E[max Z_2]·σ(SR)/σ(SR) = E[max Z_2]`` 决定
         （即 z 分数整体平移了一个 ``E[max Z_2]``）。
    """
    from quantlab.evaluation import (
        DSRInput,
        deflated_sharpe_ratio,
        expected_max_z,
        make_field,
    )

    assert expected_max_z(1) == 0.0
    e2 = expected_max_z(2)
    assert e2 > 0.0

    sr_bar = -0.009513543753470632
    n_obs = 10920
    g3 = 0.044970109361690894
    g4 = 21.812586402255885

    def _eval(n: int) -> dict:
        return deflated_sharpe_ratio(
            DSRInput(
                observed_sharpe=make_field(sr_bar, "test", frequency="per_bar"),
                trial_count=make_field(n, "test"),
                sample_size=make_field(n_obs, "test"),
                skewness=make_field(g3, "test", estimator="population"),
                kurtosis=make_field(g4, "test", estimator="population"),
                return_frequency=make_field("1h", "test"),
            )
        )

    at1 = _eval(1)
    at2 = _eval(2)

    # ①+② 折扣项本身
    assert at1["intermediate"]["e_max_z"] == 0.0
    assert at2["intermediate"]["e_max_z"] == e2

    # ③ 折扣真实生效：DSR 严格低于 N=1 的（即未折扣 PSR）
    assert at2["value"] < at1["value"]
    # N=1 时 z 分数就是 SR/SE；N=2 时整体平移 -E[max Z_2]
    se = at1["intermediate"]["se_sharpe_per_bar"]
    assert at1["intermediate"]["z_score"] == pytest.approx(sr_bar / se, rel=1e-12)
    assert at2["intermediate"]["z_score"] == pytest.approx(
        at1["intermediate"]["z_score"] - e2, rel=1e-12
    )
    # σ(SR) 与 N 无关（同一序列）⇒ 折扣量可解析核对
    assert at2["intermediate"]["se_sharpe_per_bar"] == se
    assert at2["intermediate"]["expected_max_sharpe_per_bar"] == pytest.approx(e2 * se)


def test_dsr_n_two_is_reachable_from_ledger_dedup(tmp_path):
    """两个**不同**实验各登记一条 T-01 ⇒ ``dsr_n == 2``（去重后）。"""
    led = _ledger(tmp_path)
    for i in (1, 2):
        led.record_trial(
            experiment_id=f"EXP-{i}",
            run_id="R",
            trial_id=f"EXP-{i}::is-train::sig",
            trial_kind="T-01",
            strategy_id="ma_crossover" if i == 1 else "mean_reversion",
        )
    info = dsr_n_from_ledger(led.path)
    assert info["dsr_n"] == 2
    assert info["counts_toward_dsr_n_true_rows"] == 2
    assert info["counts_toward_dsr_n_unknown_rows"] == 0


# ======================================================================


def test_n_two_produces_nonzero_e_max_z_and_actual_deflation():
    """**P11 的核心断言**：N=2 时 ``E[max Z_2] > 0`` ⇒ DSR 严格低于未折扣 PSR。

    为什么必须写这条测试：``N=1`` 时 ``E[max Z_1] = 0``，DSR 在数值上**退化成**
    未折扣的 PSR —— 「折扣机制已接线」这句话在 N=1 下**不可验证**。
    只有 N≥2 才让 ``E[max Z_N] > 0``，折扣成为可观测事实。

    本测试**不读生产账本**（会随真实实验增减而抖动），而是显式构造 N=1 / N=2
    两个输入，断言三件事：
      ① ``E[max Z_1] == 0.0``（精确特判，不是近似）；
      ② ``E[max Z_2] > 0``（闭式非零）；
      ③ 同一 ``SR_obs`` / ``T`` / ``γ3`` / ``γ4`` 下，``DSR(N=2) < PSR(N=1)``，
         且差值**恰好**由 ``E[max Z_2]·σ(SR)/σ(SR) = E[max Z_2]`` 决定
         （即 z 分数整体平移了一个 ``E[max Z_2]``）。
    """
    from quantlab.evaluation import (
        DSRInput,
        deflated_sharpe_ratio,
        expected_max_z,
        make_field,
    )

    assert expected_max_z(1) == 0.0
    e2 = expected_max_z(2)
    assert e2 > 0.0

    sr_bar = -0.009513543753470632
    n_obs = 10920
    g3 = 0.044970109361690894
    g4 = 21.812586402255885

    def _eval(n: int) -> dict:
        return deflated_sharpe_ratio(
            DSRInput(
                observed_sharpe=make_field(sr_bar, "test", frequency="per_bar"),
                trial_count=make_field(n, "test"),
                sample_size=make_field(n_obs, "test"),
                skewness=make_field(g3, "test", estimator="population"),
                kurtosis=make_field(g4, "test", estimator="population"),
                return_frequency=make_field("1h", "test"),
            )
        )

    at1 = _eval(1)
    at2 = _eval(2)

    # ①+② 折扣项本身
    assert at1["intermediate"]["e_max_z"] == 0.0
    assert at2["intermediate"]["e_max_z"] == e2

    # ③ 折扣真实生效：DSR 严格低于 N=1 的（即未折扣 PSR）
    assert at2["value"] < at1["value"]
    # N=1 时 z 分数就是 SR/SE；N=2 时整体平移 -E[max Z_2]
    se = at1["intermediate"]["se_sharpe_per_bar"]
    assert at1["intermediate"]["z_score"] == pytest.approx(sr_bar / se, rel=1e-12)
    assert at2["intermediate"]["z_score"] == pytest.approx(
        at1["intermediate"]["z_score"] - e2, rel=1e-12
    )
    # σ(SR) 与 N 无关（同一序列）⇒ 折扣量可解析核对
    assert at2["intermediate"]["se_sharpe_per_bar"] == se
    assert at2["intermediate"]["expected_max_sharpe_per_bar"] == pytest.approx(e2 * se)


def test_dsr_n_two_is_reachable_from_ledger_dedup(tmp_path):
    """两个**不同**实验各登记一条 T-01 ⇒ ``dsr_n == 2``（去重后）。"""
    led = _ledger(tmp_path)
    for i in (1, 2):
        led.record_trial(
            experiment_id=f"EXP-{i}",
            run_id="R",
            trial_id=f"EXP-{i}::is-train::sig",
            trial_kind="T-01",
            strategy_id="ma_crossover" if i == 1 else "mean_reversion",
        )
    info = dsr_n_from_ledger(led.path)
    assert info["dsr_n"] == 2
    assert info["counts_toward_dsr_n_true_rows"] == 2
    assert info["counts_toward_dsr_n_unknown_rows"] == 0


def test_two_different_strategy_families_both_count():
    """趋势跟随与均值回归**都必须**计入 N（不同类型的策略 = 两次真实选择）。"""
    assert trial_kind_spec("T-01").counts_toward_dsr_n is True
    # 二次确认：T-01 的裁定是「计入 N」，策略类型不影响该裁定
    spec = classify_operation("T-01")
    assert spec["counts_toward_dsr_n"] is True
    assert spec["is_selection_opportunity"] is True


def test_live_ledger_now_has_two_counting_trials():
    """**生产事实断言**：真实账本的 ``dsr_n`` 必须与最近一期已登记的实验一致。

    这条测试会随真实实验增减而**主动失败** —— 这是**有意**的：``dsr_n`` 一旦
    变化，DSR 的语义（是否已折扣）随之改变，必须有人显式确认。

    历史沿革：
      * P11 达成 ``dsr_n == 2``（MA + MR 两个真实策略）；
      * **P15**（横截面策略 IS_Train 迭代轮，2026-09-26）首次真正迭代策略，
        在 IS_Train 上遍历 270 个参数组合、**逐格登记** T-01 trial
        ⇒ ``dsr_n`` 升至 **272**（2 历史 + 270 横截面网格）；
      * **P18**（UD-17 Step 2 / LA-1，2026-10-02）在**时点正确（PIT）**的
        universe 上重跑同一 270 格网格（`EXP-20261001-01-cs-is-iter-pit`），
        逐格登记 T-01 trial ⇒ ``dsr_n`` 升至 **542**（272 + 270）。
        用户裁定（UD-17 Step 2 第五轮）：dry-run 评估过的 270 格**已是被看过的
        尝试**，无论后面用哪组参数都必须登记 ⇒ **N 必须包含这两组 270 格**。
    计数单位是 **unique ``trial_id``**，不是「策略族个数」——故 270 个网格各自计 1。
    """
    from pathlib import Path as _P

    ledger = (
        _P(__file__).resolve().parent.parent.parent / "experiments" / "trial_ledger.tsv"
    )
    if not ledger.is_file():
        pytest.skip("生产账本不存在（尚未跑过真实策略流程）")
    info = dsr_n_from_ledger(ledger)
    # P18 后的事实：2 历史（MA/MR）+ 270 P15 横截面网格 + 270 P18 PIT 网格 = 542。
    assert info["dsr_n"] == 542, (
        f"生产 dsr_n 已变为 {info['dsr_n']}（期望 542）—— "
        "请确认这是有意的真实实验（P15 的 270 格 + P18 PIT 的 270 格迭代），"
        "并同步交付报告与 DSR 语义说明。"
    )
    assert info["counts_toward_dsr_n_unknown_rows"] == 0
    # 计入 N 的策略数：MA + MR + 横截面 = 3 个不同策略。
    df = TrialLedger(ledger).load()
    counting = df[df["counts_toward_dsr_n"].astype(str).str.lower().isin(("true", "1"))]
    strategies = set(counting["strategy_id"].astype(str))
    assert len(strategies) == 3, f"计入 N 的策略应为 3 个不同策略，实际 {strategies}"
    assert {"ma_crossover", "mean_reversion", "cross_sectional"} <= strategies
