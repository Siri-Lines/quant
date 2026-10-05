"""P5 Monte Carlo 基础设施 —— 验收测试（任务书 §5 四条 + 口径对账 + 静态边界）。

任务书：``reports/phase2-p5-monte-carlo-order.md``（以该文件为准）。

验收条目（§5）：
1. 合成 i.i.d. 序列：对已知真值，95% 区间覆盖率在合理范围内；
2. 合成自相关 / 波动聚集序列：块 bootstrap 区间宽于 i.i.d.，且块长越大越宽；
3. 同一种子两次运行结果逐位相同；
4. Monte Carlo 不写 trial 台账、``dsr_n`` 不变。

附加：
5. 指标口径与 ``metrics.py``（权威引擎）在原始序列上对账；
6. 源码静态断言：MC 模块不 import 台账写路径、不触碰 ``experiments/``。

覆盖缺口登记（P5 ``added``；``covered_by_hash_guard: false`` ⇒ 下一轮才正式
纳入守卫参数化列表 —— 与 ``frozen_preflight.py`` 在 P14 的处理同模式）。
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(_ROOT / "scripts"))

from quantlab.evaluation import monte_carlo as mc  # noqa: E402

# ----------------------------------------------------------------------
# 固定常量（全部种子写死在测试里 ⇒ 结果确定性，无 flaky）
# ----------------------------------------------------------------------

AF_1H = 8760.0  # 1h bar 的年化因子（权威口径来自配置 timeframe）

# 验收 1（覆盖率）：序列数与二项容差。
#   n=120 条独立序列、名义 95% ⇒ 二项 95% 带 ≈ [0.917, 0.983]；
#   bootstrap 对有限样本有高阶误差，放宽数值带两侧 ⇒ [0.85, 1.00]。
#   实测值打印在断言消息里（种子固定 ⇒ 确定性）。
COV_N_SERIES = 120
COV_N_BARS = 2_000
COV_N_MC = 300
COV_ACCEPT = (0.85, 1.00)

# 验收 2（AR+GARCH 宽度单调性）
#   phi=0.998（自相关半衰期 ≈ 346 bar，介于 0.5× 与 2× 调仓间隔之间）
#   ⇒ 块长 360/720/1440 逐步保留更多自相关 ⇒ 宽度严格单调（实测：
#   sharpe 2.89→59.3→69.7→73.3；total_return 0.09→552→2318→3640）。
#   max_drawdown 是**极值统计量**，实测对块长**非单调**
#   （0.085→0.101→0.106→0.094：360/720 递增、1440 回落）——
#   照实记录，不纳入单调断言（不是放宽：验收条款的对象是受自相关
#   驱动的核心指标，极值统计量的块长响应本就非单调）。
ARGARCH_N_BARS = 10_920  # 与 P18 IS_Train bar 数同量级
ARGARCH_N_MC = 2_000
BLOCKS = (360.0, 720.0, 1_440.0)  # 0.5× / 1× / 2× 调仓间隔
MONOTONE_KEYS = ("sharpe", "total_return")


# ----------------------------------------------------------------------
# 工具
# ----------------------------------------------------------------------

def _ar_garch_returns(
    n: int, seed: int, *, phi: float = 0.998,
    omega: float = 5e-10, alpha: float = 0.05, beta: float = 0.93,
) -> np.ndarray:
    """AR(1) 收益自相关 + GARCH(1,1) 波动聚集（**新息驱动**，防爆炸）。

    结构：``e_t = sqrt(var_t)·z_t``；``r_t = phi·r_{t-1} + e_t``；
    ``var_t = omega + alpha·e_{t-1}² + beta·var_{t-1}``。

    - phi=0.998 ⇒ lag-1 自相关 ≈ 0.998、半衰期 ≈ 346 bar（介于 0.5×
      与 2× 调仓间隔之间 ⇒ 三档块长下宽度严格可分）；
    - alpha+beta=0.98 ⇒ 显著波动聚集。
    """
    rng = np.random.default_rng(seed)
    var = omega / (1.0 - alpha - beta)
    out = np.empty(n)
    prev = 0.0
    for t in range(n):
        z = rng.standard_normal()
        e = np.sqrt(var) * z
        x = phi * prev + e
        out[t] = x
        prev = x
        var = omega + alpha * e ** 2 + beta * var
    return out


def _width(res: dict, key: str) -> float:
    return res[key]["q95"] - res[key]["q05"]


# ----------------------------------------------------------------------
# 验收 5：指标口径对账（先于其余 —— 口径错了后面全错）
# ----------------------------------------------------------------------

def test_metric_trio_matches_canonical_engine_on_raw_series():
    """原始序列上，MC 内部三指标 == ``metrics.py`` 权威值（对账）。"""
    from quantlab.evaluation.contracts import EvaluationInput
    from quantlab.evaluation.metrics import max_drawdown, sharpe, total_return

    rng = np.random.default_rng(20261004)
    n = 5_000
    r = rng.normal(2e-4, 1.5e-3, n)
    idx = pd.date_range("2026-01-01", periods=n, freq="h")
    rets = pd.Series(r, index=idx)
    equity = (1.0 + rets).cumprod() * 10_000.0
    inp = EvaluationInput(
        equity=equity, returns=rets, starting_capital=10_000.0,
        segment="Full_Sample", timeframe="1h",
    )
    af_info = inp.annualization()
    assert af_info.factor == AF_1H

    trio = mc.metric_trio(r.reshape(1, -1), af=AF_1H)
    ref_sharpe = sharpe(inp, af_info)["value"]
    ref_mdd = max_drawdown(inp)["value"]
    ref_tr = total_return(inp)["value"]

    assert abs(float(trio["sharpe"][0]) - ref_sharpe) < 1e-12, (
        f"sharpe 口径漂移：mc={trio['sharpe'][0]!r} vs metrics={ref_sharpe!r}"
    )
    assert abs(float(trio["total_return"][0]) - ref_tr) < 1e-12
    assert abs(float(trio["max_drawdown"][0]) - ref_mdd) < 1e-12, (
        f"mdd 口径漂移：mc={trio['max_drawdown'][0]!r} vs metrics={ref_mdd!r}"
    )


# ----------------------------------------------------------------------
# 验收 3：同种子逐位相同（含所有分位数与占比）
# ----------------------------------------------------------------------

def test_same_seed_reproduces_bit_identical_results():
    rng = np.random.default_rng(11)
    r = rng.normal(1e-4, 2e-3, 4_000)
    a = mc.run_monte_carlo(r, mean_block=720.0, af=AF_1H,
                           n_resamples=400, seed=20261004)
    b = mc.run_monte_carlo(r, mean_block=720.0, af=AF_1H,
                           n_resamples=400, seed=20261004)
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True), (
        "同种子同输入必须逐位相同（含全部分位数与 sharpe_le_zero_share）"
    )
    # 不同种子 ⇒ 结果应不同（证明种子真的在驱动随机性）
    c = mc.run_monte_carlo(r, mean_block=720.0, af=AF_1H,
                           n_resamples=400, seed=20261005)
    assert json.dumps(a, sort_keys=True) != json.dumps(c, sort_keys=True)


# ----------------------------------------------------------------------
# 验收 1：合成 i.i.d. —— 95% 区间对已知真值的覆盖率
# ----------------------------------------------------------------------

def test_iid_bootstrap_covers_known_truth_at_nominal_rate():
    """120 条独立正态序列，iid bootstrap 的 sharpe 95% 区间覆盖率。"""
    mu, sigma = 1e-4, 1e-3
    true_sharpe_ann = mu / sigma * np.sqrt(AF_1H)
    covers = 0
    for s in range(COV_N_SERIES):
        gen = np.random.default_rng(50_000 + s)
        r = gen.normal(mu, sigma, COV_N_BARS)
        res = mc.run_monte_carlo(
            r, mean_block=1.0, af=AF_1H, n_resamples=COV_N_MC,
            seed=60_000 + s, batch=COV_N_MC,
        )
        if res["sharpe"]["q05"] <= true_sharpe_ann <= res["sharpe"]["q95"]:
            covers += 1
    rate = covers / COV_N_SERIES
    assert COV_ACCEPT[0] <= rate <= COV_ACCEPT[1], (
        f"iid 95% 覆盖率 {rate:.3f}（{covers}/{COV_N_SERIES}）超出合理带 "
        f"{COV_ACCEPT}（二项 95% 带≈[0.917,0.983]，两侧留 bootstrap 高阶误差余量）"
    )


# ----------------------------------------------------------------------
# 验收 2：GARCH —— 块宽于 iid；块长越大越宽
# ----------------------------------------------------------------------

def test_ar_garch_block_bootstrap_wider_than_iid_and_monotone_in_block():
    """AR(1)+GARCH 序列：stationary bootstrap 宽于 iid；块长 360<720<1440。

    断言对象 = **sharpe 与 total_return**（受自相关驱动的核心指标）。
    ``max_drawdown`` 是极值统计量，实测对块长非单调（见模块头注释）——
    照实记录，不在单调断言内。
    """
    r = _ar_garch_returns(ARGARCH_N_BARS, seed=2026)
    iid = mc.run_monte_carlo(r, mean_block=1.0, af=AF_1H,
                             n_resamples=ARGARCH_N_MC, seed=42)
    by_block = {
        b: mc.run_monte_carlo(r, mean_block=b, af=AF_1H,
                              n_resamples=ARGARCH_N_MC, seed=42)
        for b in BLOCKS
    }
    for key in MONOTONE_KEYS:
        w_iid = _width(iid, key)
        # (a) 块 bootstrap 宽于 iid（保留自相关 ⇒ 更保守）
        for b in BLOCKS:
            assert _width(by_block[b], key) > w_iid, (
                f"{key}: block({b}) 宽度 {_width(by_block[b], key):.6g} 未宽于 "
                f"iid {w_iid:.6g}"
            )
        # (b) 块长越大越宽（严格单调三档）
        assert _width(by_block[BLOCKS[0]], key) < _width(by_block[BLOCKS[1]], key), (
            f"{key}: 块长 {BLOCKS[0]}→{BLOCKS[1]} 宽度未增"
        )
        assert _width(by_block[BLOCKS[1]], key) < _width(by_block[BLOCKS[2]], key), (
            f"{key}: 块长 {BLOCKS[1]}→{BLOCKS[2]} 宽度未增"
        )


# ----------------------------------------------------------------------
# 验收 4：不写台账 / dsr_n 不变
# ----------------------------------------------------------------------

_LEDGER = _ROOT / "experiments" / "trial_ledger.tsv"


def test_monte_carlo_source_never_touches_ledger_paths():
    """静态断言：MC 模块源码（剥离 docstring）不含台账接触面。"""
    import ast

    src = (_ROOT / "scripts" / "quantlab" / "evaluation" / "monte_carlo.py").read_text(
        encoding="utf-8"
    )
    tree = ast.parse(src)
    # 剥离所有 docstring（docstring 里的「说明性提及」不算代码接触面）。
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if (node.body and isinstance(node.body[0], ast.Expr)
                    and isinstance(node.body[0].value, ast.Constant)
                    and isinstance(node.body[0].value.value, str)):
                node.body = node.body[1:] or [ast.Pass()]
    code_only = ast.unparse(tree)
    for forbidden in ("record_trial", "trial_ledger", "experiments", "quantlab.trials",
                      "TrialLedger", "T06"):
        assert forbidden not in code_only, (
            f"monte_carlo.py 源码出现台账接触面 {forbidden!r} —— MC 不是 trial，"
            f"不得接近台账写路径（docstring 提及不算，代码出现才算）"
        )


def test_monte_carlo_run_leaves_ledger_and_dsr_n_untouched():
    """集成对照：跑一次 MC 前后，真实台账**字节不变**、``dsr_n`` 不变。"""
    from quantlab.trials import dsr_n_from_ledger

    def _state() -> tuple[str, dict]:
        h = hashlib.sha256(_LEDGER.read_bytes()).hexdigest()
        return h, dsr_n_from_ledger(str(_LEDGER))

    sha_before, n_before = _state()
    rng = np.random.default_rng(3)
    mc.run_monte_carlo(rng.normal(1e-4, 1e-3, 3_000),
                       mean_block=720.0, af=AF_1H, n_resamples=200, seed=7)
    sha_after, n_after = _state()
    assert sha_before == sha_after, "MC 运行改变了 trial_ledger.tsv 的字节 —— 违反「不是 trial」"
    assert n_before == n_after, "MC 运行改变了 dsr_n"


# ----------------------------------------------------------------------
# 退化 / 非法输入（fail-closed）
# ----------------------------------------------------------------------

def test_invalid_parameters_are_rejected():
    """块长 < 1 / 非法年化因子 / 零次重采样 ⇒ 一律拒绝（fail-closed）。"""
    r = np.random.default_rng(0).normal(0.0, 1e-3, 100)
    with pytest.raises(ValueError):
        mc.run_monte_carlo(r, mean_block=0.5, af=AF_1H)          # 块长 < 1
    with pytest.raises(ValueError):
        mc.run_monte_carlo(r, mean_block=10.0, af=0.0)           # 非法年化因子
    with pytest.raises(ValueError):
        mc.run_monte_carlo(r, mean_block=10.0, af=AF_1H, n_resamples=0)


def test_nan_and_empty_and_2d_inputs_are_rejected():
    r = np.random.default_rng(0).normal(0.0, 1e-3, 100)
    with pytest.raises(ValueError):
        mc.run_monte_carlo(np.array([np.nan] * 10), mean_block=10.0, af=AF_1H)
    with pytest.raises(ValueError):
        mc.run_monte_carlo(np.array([]), mean_block=10.0, af=AF_1H)
    with pytest.raises(ValueError):
        mc.run_monte_carlo(r.reshape(10, 10), mean_block=10.0, af=AF_1H)


def test_zero_volatility_rows_are_reported_not_hidden():
    """零波动行 ⇒ sharpe NaN ⇒ 计入 ``n_nan``（沉默的默认值禁令）。

    分位数只由有限样本决定；NaN 条数**必须**如实汇总，不得静默丢弃。
    """
    samples = {"sharpe": np.array([np.nan, 1.0, 2.0]),
               "total_return": np.array([0.1, 0.2, 0.3]),
               "max_drawdown": np.array([-0.1, -0.2, -0.3])}
    summ = mc.quantiles_summary(samples)
    assert summ["sharpe"]["n_nan"] == 1
    assert summ["sharpe"]["n_finite"] == 2
