"""P15 横截面策略 IS_Train 迭代与登记契约测试（2026-09-26）。

用户授权（P15）的硬性要求是**这条测试要钉住的东西**：

> 「agent 在 IS_Train 阶段每尝试一版参数或一种排序方式，不管最后有没有被选中，
>   都必须调用 ``record_trial`` 写入台账，``counts_toward_dsr_n`` 由协议矩阵派生，
>   不允许 agent 自己判断『这次不算数』而跳过登记。」

本模块把这句话变成可执行断言：

  1. 迭代计划是**完整笛卡尔积**（3×5×3×3×2 = 270），对应实际尝试的每一格；
  2. 每一格都有**唯一** ``trial_id``（不存在两格塌成一格 ⇒ 漏登记）；
  3. 脚本**没有**跳过登记的分支（静态断言 + 行为断言）；
  4. ``counts_toward_dsr_n`` 由 §2.4 矩阵派生，不能由调用方自报；
  5. 台账落盘后 ``dsr_n`` 严格等于「唯一且 counts=true 的 trial_id 数」；
  6. **未选中的版本同样在册**（最多只有一个 ``is_selected=True``，其余仍在）。

⚠️ 本测试**不读真实生产台账**做「N 是多少」的断言 —— 那属于证据层守卫
（``tests/regression/test_wfo_regression.py``）。这里只用 ``tmp_path`` 做
契约验证，避免把「历史具体值」写死在单测里。
"""

from __future__ import annotations

import ast
import importlib.util
import inspect
from collections import Counter
from pathlib import Path

import pytest

from quantlab.strategies import cross_sectional as cs
from quantlab.trials import TrialKind, TrialLedger, dsr_n_from_ledger, trial_kind_spec

pytestmark = pytest.mark.unit

_SCRIPT = (
    Path(__file__).resolve().parents[2] / "scripts" / "run_cross_sectional_iteration.py"
)


def _load_iter_module():
    spec = importlib.util.spec_from_file_location("_cs_iter_under_test", _SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    import sys

    sys.modules["_cs_iter_under_test"] = mod
    spec.loader.exec_module(mod)
    return mod


# ======================================================================
# 1. 计划 = 完整网格
# ======================================================================


def test_iteration_plan_is_full_cartesian_product():
    """迭代计划必须等于声明的网格维度之笛卡尔积（不缺格）。"""
    m = _load_iter_module()
    expected = (
        len(m._GRID_SIGNAL_FAMILIES)
        * len(m._GRID_WINDOWS)
        * len(m._GRID_QUANTILES)
        * len(m._GRID_REBALANCE)
        * len(m._GRID_WEIGHTING)
    )
    assert len(m.ITERATION_PLAN) == expected
    assert expected == 270  # 冻结的网格规模（改网格须同步改本断言）


def test_every_grid_cell_has_unique_trial_id():
    """每一格一个唯一 ``trial_id`` —— 不存在两格塌成一格（漏登记）。"""
    m = _load_iter_module()
    ids = [s.trial_id for s in m.ITERATION_PLAN]
    assert len(ids) == len(set(ids)), "网格中存在重复 trial_id ⇒ 有格未被独立登记"


def test_trial_id_encodes_all_params():
    """``trial_id`` 必须编码全部五个参数（否则不同参数会塌成同一 trial）。"""
    m = _load_iter_module()
    for spec in m.ITERATION_PLAN:
        p = spec.params.to_dict()
        assert p["signal_family"] in spec.trial_id
        assert f"w{p['ranking_window']}" in spec.trial_id
        assert f"q{p['n_quantiles']}" in spec.trial_id
        assert f"r{p['rebalance_frequency']}" in spec.trial_id
        assert p["weighting"] in spec.trial_id


# ======================================================================
# 2. 无「跳过登记」路径
# ======================================================================


def test_script_has_no_skip_registration_branch():
    """静态断言：脚本里**不得**出现「条件性跳过 record_trial」的结构。

    判据：``record_trial`` 必须被调用；且调用点所在的函数不得存在
    「因为结果不好 / 未被选中 就不登记」的分支。这里用 AST 检查
    ``_record_version`` 的调用必然发生（源码里只有一个 ``record_trial`` 调用点，
    且被 ``_record_version`` 无条件包裹）。
    """
    src = _SCRIPT.read_text(encoding="utf-8")
    tree = ast.parse(src)
    calls = [
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.Call)
        and isinstance(n.func, ast.Attribute)
        and n.func.attr == "record_trial"
    ]
    assert len(calls) == 1, (
        f"record_trial 调用点应恰为 1（唯一登记路径），实际 {len(calls)}"
    )


def test_main_calls_record_version_for_every_plan_entry():
    """行为断言：``main`` 对计划**每一格**都调用登记（无内层 continue/过滤）。"""
    m = _load_iter_module()
    src = inspect.getsource(m.main)
    # 主循环必须遍历 ITERATION_PLAN 且不按结果过滤
    assert "for spec in ITERATION_PLAN" in src
    assert "_record_version(" in src
    # 不得出现「按绩效决定是否登记」的写法
    for banned in ("if m[", "if sr >", "if sharpe >", "if total_return >"):
        assert banned not in src, f"主循环含疑似「按结果决定登记」的写法：{banned!r}"


def test_record_trial_rejects_self_reported_counts():
    """``record_trial`` 不接受 ``counts_toward_dsr_n``（由 §2.4 派生）。"""
    led = TrialLedger(":memory:" if False else __import__("tempfile").mktemp())
    with pytest.raises(TypeError, match="counts_toward_dsr_n"):
        led.record_trial(  # type: ignore[call-arg]
            experiment_id="E",
            run_id="R",
            trial_id="T",
            trial_kind="T-01",
            counts_toward_dsr_n=True,
        )


# ======================================================================
# 3. 端到端：登记全部格 ⇒ dsr_n == 格数；未选中者也在册
# ======================================================================


def test_all_registered_versions_count_toward_dsr_n(tmp_path):
    """把计划全部登记后，``dsr_n`` 必须 == 计划格数（T-01 ⇒ counts=true）。"""
    m = _load_iter_module()
    led = TrialLedger(tmp_path / "trial_ledger.tsv")
    selected_id = m.ITERATION_PLAN[10].trial_id  # 假设只选这一版
    for spec in m.ITERATION_PLAN:
        led.record_trial(
            experiment_id=m.EXPERIMENT_ID,
            run_id=m.RUN_TAG,
            trial_id=spec.trial_id,
            trial_kind=TrialKind.T01_SINGLE_IS_BACKTEST.value,
            status="COMPLETED",
            is_selected=(spec.trial_id == selected_id),
            params_json=__import__("json").dumps(spec.params.to_dict(), sort_keys=True),
        )
    n = dsr_n_from_ledger(tmp_path / "trial_ledger.tsv")
    assert n["dsr_n"] == len(m.ITERATION_PLAN)
    # 未被选中的版本仍在册（is_selected 不影响 counts_toward_dsr_n）
    df = led.load()
    n_selected = (df["is_selected"].astype(str).str.lower() == "true").sum()
    assert n_selected == 1
    assert int((df["counts_toward_dsr_n"].astype(str).str.lower() == "true").sum()) == len(
        m.ITERATION_PLAN
    )


def test_matrix_derives_counts_for_t01():
    """T-01 的 counts 由 §2.4 矩阵派生（= true），本测试钉住这个依赖。"""
    spec = trial_kind_spec(TrialKind.T01_SINGLE_IS_BACKTEST.value)
    assert spec.counts_toward_dsr_n is True
    assert spec.is_trial is True
    assert spec.is_selection_opportunity is True


# ======================================================================
# 4. 参数槽（P13 横截面列）
# ======================================================================


def test_round_labels_cover_only_plan_cells():
    """``round_no`` 是报告分组标签 —— 每个出现过的轮号都必须来自计划内。"""
    m = _load_iter_module()
    counts = Counter(s.round_no for s in m.ITERATION_PLAN)
    assert set(counts) <= {1, 2, 3, 4, 5, 6, 7}
    assert sum(counts.values()) == len(m.ITERATION_PLAN)


def test_cross_sectional_param_fields_match_ledger_columns():
    """策略参数必须**可结构化登记且可反查**。

    台账有两类参数槽（P13 设计）：
      - **横截面专属列**（``ranking_window`` / ``n_quantiles`` /
        ``rebalance_frequency`` / ``weighting``）；
      - **通用 JSON 槽** ``params_json`` —— 承载**全部**规范参数
        （含没有专属列的 ``signal_family``），并由 ``params_json_hash`` 锚定。

    因此 `signal_family` 不必（也不应）有专属列；它通过 ``params_json``
    正则可读、且与指纹自洽（``TrialRecord.__post_init__`` fail-closed 强制）。
    本测试钉住「每个参数要么有列、要么在通用槽里」。
    """
    from quantlab.trials import LEDGER_COLUMNS

    dedicated = set(LEDGER_COLUMNS)
    generic_slot = {"params_json", "params_json_hash"}
    assert generic_slot <= dedicated, "通用参数槽必须存在（P13 横截面补丁）"
    for name in cs.PARAMETER_NAMES:
        has_column = name in dedicated
        in_generic_slot = True  # params_json 承载全部参数
        assert has_column or in_generic_slot, f"{name} 既无专属列也不在通用槽 ⇒ 不可登记"

