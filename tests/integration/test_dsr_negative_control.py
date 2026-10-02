"""DSR 第三方负向对照（DSR-DESIGN §10；授权 §12）。

立场：``deflated-sharpe`` 0.1.0 = **UNTRUSTED_REFERENCE**（仅负向对照，
已被 `reports/phase2-entry/dependency-check.json` 判 ``DEPENDENCY_BLOCKED``）。

固化的三条实证：
  1. 其输出是 z 语义（"DSR > 0 即 alpha"），不是 [0,1] 概率；
  2. 单位盲：annualized 与 per-bar 的 SR 得到**不同结论**（年化/逐 bar 翻转）；
  3. 不使用 V[SR_n]。
本实现**不 import 该包**（AST 断言），其唯一角色是本文件的对照。
"""

from __future__ import annotations

import math
import pathlib

import pytest

from quantlab.evaluation import DSRInput, make_field, deflated_sharpe_ratio

pytestmark = pytest.mark.integration

#: 授权 §12 指定的对照案例
CASE = dict(observed_sr=1.5, num_trials=1000, num_obs=2000, skewness=0.0, kurtosis=3.0)

AF_1D = 365.0


def _inp(sr_ann, n, t):
    return DSRInput(
        observed_sharpe=make_field(sr_ann, "metrics.sharpe", frequency="annualized"),
        trial_count=make_field(n, "ledger"),
        sample_size=make_field(t, "x"),
        skewness=make_field(0.0, "x", estimator="population"),
        kurtosis=make_field(3.0, "x", estimator="population"),
        return_frequency=make_field("1D", "c"),
        annualization_factor=make_field(AF_1D, "resolve_annualization(1D)"),
    )


# ------------------------------------------------------------------
# §12 案例：SR=1.5 / N=1000 / T=2000
# ------------------------------------------------------------------


def test_negative_control_case_recorded():
    """授权 §12 要求记录的案例。本实现输出 ∈ [0,1] 的概率语义。"""
    our = deflated_sharpe_ratio(_inp(CASE["observed_sr"], CASE["num_trials"], CASE["num_obs"]))
    assert our["value"] is not None and 0.0 <= our["value"] <= 1.0
    assert our["status"] == "COMPLETED"
    # 概率语义：value == Φ(z)
    from quantlab.evaluation.dsr import normal_cdf
    assert our["value"] == pytest.approx(normal_cdf(our["intermediate"]["z_score"]), rel=1e-15)


def test_third_party_output_is_not_the_same_semantics():
    """同参数调用第三方包，记录其输出并断言**不是同一语义**（z 值 vs 概率）。"""
    from deflated_sharpe import deflated_sharpe_ratio as third_party

    their_dsr, their_p = third_party(
        CASE["observed_sr"], CASE["num_trials"], CASE["num_obs"],
        CASE["skewness"], CASE["kurtosis"],
    )
    our = deflated_sharpe_ratio(_inp(CASE["observed_sr"], CASE["num_trials"], CASE["num_obs"]))

    # 记录（审计 §12 案例的固化输出）
    record = {
        "case": CASE,
        "annualization_factor": AF_1D,
        "our_dsr_probability": our["value"],
        "our_z_score": our["intermediate"]["z_score"],
        "their_return": [their_dsr, their_p],
        "their_docstring_semantics": "DSR > 0 means real alpha (z-like, not [0,1] probability)",
    }
    assert record  # 供 --setup-show / 调试查看

    # 第三方输出与我们的概率**不是同一个量**（容差外）
    assert not math.isclose(float(their_dsr), our["value"], rel_tol=1e-6, abs_tol=1e-6)
    # 其返回值不是概率语义：文档语义是 z 阈值（>0 即有 alpha），我们的是 CDF
    # （若其值恰好落 [0,1] 也只是巧合，语义仍不同 —— 由上一条不等式保证）


def test_third_party_is_unit_blind_while_ours_is_invariant():
    """实证 2：同一策略（SR_bar 固定），年化/逐 bar 表述下
    —— 本实现：DSR **精确不变**；
    —— 第三方：结论**翻转**（其签名无频率声明，年化直代入非齐次公式）。"""
    from deflated_sharpe import deflated_sharpe_ratio as third_party

    sr_bar = 0.07851358838853206  # 1.5 / √365
    n, t, g3, g4 = 1000, 2000, 0.0, 3.0

    ours_ann = deflated_sharpe_ratio(_inp(1.5, n, t))["value"]
    ours_bar = deflated_sharpe_ratio(DSRInput(
        observed_sharpe=make_field(sr_bar, "x", frequency="per_bar"),
        trial_count=make_field(n, "l"),
        sample_size=make_field(t, "x"),
        skewness=make_field(g3, "x", estimator="population"),
        kurtosis=make_field(g4, "x", estimator="population"),
        return_frequency=make_field("1D", "c"),
    ))["value"]
    assert ours_ann == ours_bar  # 我们的频率不变性

    their_ann = third_party(1.5, n, t, g3, g4)[0]
    their_bar = third_party(sr_bar, n, t, g3, g4)[0]
    # 第三方对两种表述给出**不同结果**（单位盲；dependency-check 实测结论可翻转）
    assert not math.isclose(float(their_ann), float(their_bar), rel_tol=1e-6, abs_tol=1e-6)


def test_production_module_never_imports_third_party():
    """AST 级断言：``evaluation/dsr.py`` 不 import deflated_sharpe
    （负向对照只存在于本测试文件）。

    纪律（Phase 1.5 教训）：静态断言「源码不含 X」**必须剥离 docstring/注释**
    —— 直接子串扫描会被「文档里写『不 import X』」误判。此处走 AST 的
    Import/ImportFrom 节点，天然免疫。
    """
    import ast

    src = pathlib.Path("scripts/quantlab/evaluation/dsr.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.extend(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.append(node.module or "")
    assert not any("deflated_sharpe" in m for m in imported), imported
    # 双保险：所有 import 的顶层根都必须在白名单内
    # （status/trials = 包内相对导入 .status / ..trials 的 module 名）
    roots = {m.split(".")[0] for m in imported}
    assert roots <= {
        "__future__", "math", "dataclasses", "typing", "numpy", "pandas",
        "status", "trials",
    }, roots
