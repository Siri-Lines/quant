"""P11-D1 —— **收益序列与真实权益不一致**（真缺陷；P11 首次被真实数据暴露，
P11-D1 修复轮已修复并翻转断言，2026-09-25）。

缺陷（修复前）
--------------
``evaluate_true_oos`` / ``run_is_validate`` 接受 ``equity=`` 注入真实策略权益，
但**内部仍从 close 重算 returns**：

.. code-block:: python

    # scripts/quantlab/evaluation/oos.py（修复前）
    returns = close.pct_change().fillna(0.0)          # <-- 永远 = 买入并持有
    equity  = _resolve_equity(equity, close, cap, ...)  # <-- 调用方注入的真实权益

于是 ``EvaluationInput`` 的两个字段**描述两件不同的事**：
``equity`` = 真实策略权益（在场内跟随价格、不在场内持平），
``returns`` = 标的买入并持有。

而 P1 指标**分工消费**这两个字段（``metrics.py`` 实测确认）：

- 消费 ``equity``：``total_return`` / ``cagr`` / ``max_drawdown`` /
  ``calmar`` / 全部回撤族 / ``turnover`` / ``exposure``；
- 消费 ``returns``：``sharpe`` / ``sortino`` / ``volatility`` /
  ``downside_deviation`` / 全部矩族（``skewness``/``kurtosis``）/ 极值收益。

⇒ 同一份产出里，收益类指标是「策略的」，风险调整类指标是「买入并持有的」。

修复（P11-D1，2026-09-25，patch 级）
-----------------------------------
新增 ``contracts.derive_returns_from_equity(equity, close)``：

- ``equity is None`` → ``close.pct_change().fillna(0.0)``（**逐位保持原行为**）；
- ``equity`` 给出 → ``equity.pct_change().fillna(0.0)``（与注入权益同源）。

两个端点均改为调用它，且把 ``returns`` 的赋值**移到 ``_resolve_equity`` 之后**
（顺序是语义的一部分：必须先有 equity 才能推 returns）。

本测试的作用
------------
把「引擎必须自洽」变成可执行断言。**修复前是 ``xfail(strict=True)``**
（缺陷在 ⇒ 绿；修好 ⇒ strict XPASS 变 FAIL，强制翻转）；
**本文件现为修复后的翻转版**：断言全部为正，且新增不变量测试
（见 ``test_sharpe_from_derived_returns_matches_equity_rolling_returns``）。

性质裁定（写入交付报告，避免歧义）
----------------------------------
本修复属**后处理修正**：权益曲线本身未变、TRUE_OOS 该做的评估动作已合法发生
一次。因此重算**不算**新查看 OOS 数据、**不算**新选择机会；
**不注册**新 trial、**不增加** ``dsr_n``、**不重跑** IS_Validate / PARAMETER_FROZEN。
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(_ROOT / "scripts"))

from quantlab.evaluation import (  # noqa: E402
    Segment,
    build_input_from_arrays,
    derive_returns_from_equity,
    resolve_annualization,
)
from quantlab.evaluation import metrics as M  # noqa: E402


def _fixture(n: int = 600) -> tuple[pd.Series, pd.Series]:
    """构造一条**与标的明显不同**的策略权益 + 其真实的逐 bar 收益。

    策略只在场内 1/3 时间跟随价格，其余时间持平 ⇒ 其收益序列的波动
    **远小于**标的买入并持有。这样任何「用标的 returns 冒充策略 returns」
    的行为都会被数量级差异暴露，不会被巧合掩盖。
    """
    rng = np.random.default_rng(20260925)
    idx = pd.date_range("2025-07-01", periods=n, freq="1h", tz="UTC")
    close = pd.Series(
        100.0 * np.exp(np.cumsum(rng.normal(0.0, 0.004, n))), index=idx, name="close"
    )
    tgt = pd.Series(
        np.where(
            (np.arange(n) // 50) % 3 == 0, 1.0,
            np.where((np.arange(n) // 50) % 3 == 1, 0.0, -1.0),
        ),
        index=idx,
    )
    pos = tgt.shift(1).fillna(0.0)
    rets = close.pct_change().fillna(0.0)
    pnl = pos * rets
    equity = (1.0 + pnl).cumprod() * 10000.0
    return equity, pnl.rename("strategy_bar_return")


def _inp(equity: pd.Series, returns: pd.Series):
    return build_input_from_arrays(
        equity=equity,
        returns=returns,
        starting_capital=10000.0,
        segment=Segment.IS_TRAIN,
        timeframe="1h",
    )


# ======================================================================
# 0. 修复的直接单元：``derive_returns_from_equity`` 语义
# ======================================================================


def test_derive_returns_none_equity_preserves_legacy_buy_and_hold_bit_for_bit():
    """``equity is None`` ⇒ **逐位**等于 ``close.pct_change().fillna(0.0)``。

    这是修复的**向后兼容契约**：868+ 个既有测试全部走 ``equity=None`` 路径，
    任何偏差都会让它们静默改变数值。用 ``.equals``（含 dtype 与索引）而非
    ``approx`` 断言，因为要求是「逐位」。
    """
    rng = np.random.default_rng(7)
    idx = pd.date_range("2025-07-01", periods=80, freq="1h", tz="UTC")
    close = pd.Series(100.0 * np.exp(np.cumsum(rng.normal(0, 0.01, 80))), index=idx)

    got = derive_returns_from_equity(None, close)
    want = close.pct_change().fillna(0.0)
    assert got.equals(want)
    assert (got - want).abs().max() == 0.0
    assert list(got.index) == list(close.index)


def test_derive_returns_from_injected_equity_tracks_equity_not_close():
    """注入 equity ⇒ 结果由 **equity** 决定，与 close 的走势无关。"""
    rng = np.random.default_rng(11)
    idx = pd.date_range("2025-07-01", periods=80, freq="1h", tz="UTC")
    close = pd.Series(100.0 * np.exp(np.cumsum(rng.normal(0, 0.01, 80))), index=idx)

    # 策略：一半仓位、只在偶数 bar 在场 ⇒ 权益路径与 close 明显不同
    pos = pd.Series(np.where(np.arange(80) % 2 == 0, 0.5, 0.0), index=idx)
    equity = (1.0 + pos.shift(1).fillna(0.0) * close.pct_change().fillna(0.0)).cumprod() * 10000.0

    got = derive_returns_from_equity(equity, close)
    want = equity.pct_change().fillna(0.0)
    buy_hold = close.pct_change().fillna(0.0)

    assert got.equals(want), "注入 equity 时 returns 必须由 equity 反推"
    assert not got.equals(buy_hold), "修复后不得再等于买入并持有"
    assert list(got.index) == list(equity.index), "索引必须与 equity 逐位一致"


def test_derive_returns_first_bar_is_zero_from_lack_of_prior_value():
    """首 bar 记 ``0.0`` —— 与既有 ``close.pct_change()`` 语义一致（无前值）。"""
    idx = pd.date_range("2025-07-01", periods=5, freq="1h", tz="UTC")
    equity = pd.Series([10000.0, 10100.0, 10050.0, 10200.0, 10150.0], index=idx)
    got = derive_returns_from_equity(equity, pd.Series(equity.values, index=idx))
    assert float(got.iloc[0]) == 0.0
    assert float(got.iloc[1]) == pytest.approx(0.01, rel=1e-12)


# ======================================================================
# 1. 引擎自洽性：**端点**必须把 returns 与 equity 绑定（静态断言）
# ======================================================================


def _returns_assignments_from_endpoint_source(file_rel: str) -> list[str]:
    """从端点源码中抽出所有 **``returns = <expr>`` 赋值**（静态断言）。

    这是本测试的**核心手法**：不断言「函数返回值」，而断言**赋值来源**。
    理由是缺陷形态为「返回值没错、来源错了」—— 只有当 returns 的来源是
    传入的 ``equity``（或调用方显式给出的同源序列）时，两者才必然一致。

    只扫描**去 docstring 后的代码体**（docstring 里举例说明 ``returns`` 属
    正常文档，不构成违规）。规范化空白以免格式化差异造成假阴性。

    抽取规则（P11-D1 修复轮修正）：只认**赋值语句** ``returns = ...``；
    必须排除 ``build_input_from_arrays(returns=returns, ...)`` 这类**关键字实参**
    ——它形如 ``returns=returns,`` 却不是赋值。旧版用
    ``startswith("returns=")`` 一并吞掉，导致「修复后仍误报违规」。
    """
    src = (_ROOT / file_rel).read_text(encoding="utf-8")
    lines = src.splitlines()
    out: list[str] = []
    in_doc = False
    for ln in lines:
        stripped = ln.strip()
        if stripped.count('"""') == 1:
            in_doc = not in_doc
            continue
        if in_doc or stripped.startswith("#"):
            continue
        out.append(ln)

    assigns: list[str] = []
    for ln in out:
        s = ln.strip()
        # 赋值：``returns = <expr>``（排除 ``returns=<expr>,`` 关键字实参）
        if s.startswith("returns = ") or s.startswith("returns="):
            if s.startswith("returns="):
                continue  # 关键字实参，非赋值
            assigns.append(" ".join(ln.split()))
    return assigns


@pytest.mark.parametrize(
    "file_rel",
    [
        "scripts/quantlab/evaluation/oos.py",
        "scripts/quantlab/evaluation/is_validate.py",
    ],
)
def test_endpoint_binds_returns_to_injected_equity(file_rel: str):
    """端点内 ``returns`` 的赋值来源必须**引用 equity**，不得只来自 close。

    修复前违规形态：``returns = close.pct_change().fillna(0.0)``
    —— ``equity`` 在**下一行**才被解析，``returns`` 与它没有任何关系。
    """
    assigns = _returns_assignments_from_endpoint_source(file_rel)
    assert assigns, f"{file_rel}: 未找到 returns 赋值（结构已变，需更新本测试）"
    for a in assigns:
        assert "equity" in a, (
            f"{file_rel}: returns 赋值未引用 equity ⇒ 注入的权益与收益序列断链。\n"
            f"  实际赋值: {a}"
        )


@pytest.mark.parametrize(
    "file_rel",
    [
        "scripts/quantlab/evaluation/oos.py",
        "scripts/quantlab/evaluation/is_validate.py",
    ],
)
def test_endpoint_resolves_equity_before_deriving_returns(file_rel: str):
    """顺序也是语义的一部分：``returns`` 的赋值必须在 ``_resolve_equity`` **之后**。

    理由：``_resolve_equity`` 是「真实权益 or 代理权益」的唯一分叉点。
    returns 若在它之前赋值，就必然只能看到 ``close``（缺陷形态）；
    反之才可能引用到最终生效的 equity。这条断言把「顺序」钉住，
    防止未来重构把赋值挪回去而静态断言仍通过。
    """
    src = (_ROOT / file_rel).read_text(encoding="utf-8")
    lines = src.splitlines()
    body: list[str] = []
    in_doc = False
    for ln in lines:
        st = ln.strip()
        if st.count('"""') == 1:
            in_doc = not in_doc
            continue
        if in_doc:
            continue
        body.append(ln)

    def _first_index(pred) -> int | None:
        for i, ln in enumerate(body):
            if pred(ln.strip()):
                return i
        return None

    i_resolve = _first_index(lambda s: "= _resolve_equity(" in s or s.startswith("equity = _resolve_equity"))
    i_returns = _first_index(
        lambda s: s.startswith("returns = ") and s != "returns="
    )
    assert i_resolve is not None, f"{file_rel}: 未找到 _resolve_equity 赋值"
    assert i_returns is not None, f"{file_rel}: 未找到 returns 赋值"
    assert i_resolve < i_returns, (
        f"{file_rel}: returns 赋值（第 {i_returns + 1} 行代码）出现在 "
        f"_resolve_equity（第 {i_resolve + 1} 行代码）**之前** ⇒ "
        "它不可能看到注入的权益。"
    )


# ======================================================================
# 2. 不变量：**相同持仓下**，由 equity 反推的收益算出的 Sharpe
#    必须与直接用 equity 算出的滚动收益一致（user 要求的防复发不变量）
# ======================================================================


def test_sharpe_from_derived_returns_matches_equity_rolling_returns():
    """**user 明确要求的不变量**（授权范围第 5 项）。

    「相同持仓下，用修复后的收益率计算 Sharpe，结果应该和用权益曲线直接算的
    滚动收益率一致」—— 逐字对应本断言：

    1. 由 ``derive_returns_from_equity(equity, close)`` 得到端点实际会用的 returns；
    2. 直接对 equity 取 ``pct_change()`` 得到「权益曲线滚动收益率」；
    3. 两者的 ``sharpe`` **必须完全相同**（同一引擎、同一输入）。

    这同时钉住两件事：端点用的是 equity 反推（而非 close），
    以及反推公式与「权益滚动收益」在数值上无偏差。
    """
    equity, own = _fixture()
    rng = np.random.default_rng(3)
    idx = equity.index
    close = pd.Series(
        100.0 * np.exp(np.cumsum(rng.normal(0, 0.005, len(idx)))), index=idx
    )
    af = resolve_annualization("1h")

    # 1. 端点口径：由注入的 equity 反推
    derived = derive_returns_from_equity(equity, close)
    # 2. 对照口径：直接取权益曲线的滚动收益率
    rolling = equity.pct_change().fillna(0.0)

    assert derived.equals(rolling), "反推结果必须逐位等于权益曲线滚动收益"

    s_derived = M.sharpe(_inp(equity, derived), af)
    s_rolling = M.sharpe(_inp(equity, rolling), af)
    assert s_derived["status"] == "COMPLETED"
    assert s_derived["value"] == pytest.approx(s_rolling["value"], rel=1e-15), (
        "相同持仓下，用修复后的收益率算出的 Sharpe 必须与用权益曲线"
        "直接算的滚动收益率一致"
    )


def test_sharpe_from_equity_returns_is_not_the_buy_and_hold_sharpe():
    """同一份 equity：用**权益反推**的收益 vs 用**标的**收益，Sharpe 必须不同。

    这条是缺陷的**负向复现**（修复前两者会相等，因为端点两种情况下都塞 close
    的收益）。它保证「两个口径不同」这一事实被固化，防止未来又把 returns
    退回 close。

    **改名留痕（P12）**：本测试原名为
    ``test_sharpe_reflects_strategy_returns_not_buy_and_hold``（P11 版）。
    改名原因：原名描述的是「Sharpe 反映策略收益」（修复**后**才成立的目标），
    而本测试实际断言的是「两口径**不同**」——这是**更弱但更稳**的必要条件
    （修复前的失败形态、也是防复发形态）。为免误导，改名为现在这个。
    **改名不是删除**：原断言（`from_strategy == approx(from_other)`，即
    「returns 参数不影响结果」）在修复后**不再成立也不应成立** ——
    它描述的是「端点忽略调用方传入的 returns」这一**缺陷行为**；
    修复后端点**必须**使用自身从 equity 反推的 returns（见
    ``test_sharpe_from_derived_returns_matches_equity_rolling_returns``），
    故该断言被**替换**而非弱化。替换后的断言集合严格更强：
    新增了「两口径必须不同」+「各自等于其自身口径的直接计算」。
    """
    equity, _own = _fixture()
    rng = np.random.default_rng(5)
    idx = equity.index
    close = pd.Series(
        100.0 * np.exp(np.cumsum(rng.normal(0, 0.005, len(idx)))), index=idx
    )
    af = resolve_annualization("1h")

    from_equity = M.sharpe(_inp(equity, derive_returns_from_equity(equity, close)), af)["value"]
    from_close = M.sharpe(_inp(equity, close.pct_change().fillna(0.0)), af)["value"]

    assert from_equity != pytest.approx(from_close, rel=1e-9), (
        "用权益反推的 Sharpe 与用标的收益的 Sharpe 竟然相同 ⇒ 断链可能复发"
    )


def test_two_equities_with_same_index_produce_different_sharpe_when_returns_track_equity():
    """两个**不同**策略在同一观测段上必须得到不同的 ``sharpe``。

    缺陷复现（修复前）：只要 ``returns`` 传的是同一个标的序列，两者 ``sharpe``
    完全相同（即使 ``total_return`` 不同）。修复后端点各自由自己的 equity 推
    returns ⇒ 两者必然不同。
    """
    equity_a, _rets_a = _fixture()
    idx = equity_a.index
    rng = np.random.default_rng(9)
    close = pd.Series(
        100.0 * np.exp(np.cumsum(rng.normal(0, 0.004, len(idx)))), index=idx
    )
    rets = close.pct_change().fillna(0.0)

    # 策略 B：反向/空仓交替 ⇒ 权益曲线与 A 明显不同
    pos_b = pd.Series(
        np.where((np.arange(len(idx)) // 40) % 2 == 0, -1.0, 0.0), index=idx
    ).shift(1).fillna(0.0)
    rets_b = pos_b * rets
    equity_b = (1.0 + rets_b).cumprod() * 10000.0

    af = resolve_annualization("1h")
    s_a = M.sharpe(_inp(equity_a, derive_returns_from_equity(equity_a, close)), af)["value"]
    s_b = M.sharpe(_inp(equity_b, derive_returns_from_equity(equity_b, close)), af)["value"]
    assert s_a != pytest.approx(s_b, rel=1e-9)

    # 反证：若两者都塞 close 的收益，则 Sharpe 相同 —— 说明「不同」确实来自
    # 各自 equity，而非随机噪声。
    s_a_bug = M.sharpe(_inp(equity_a, rets), af)["value"]
    s_b_bug = M.sharpe(_inp(equity_b, rets), af)["value"]
    assert s_a_bug == pytest.approx(s_b_bug, rel=1e-12)


# ======================================================================
# 3. 端到端：真实端点产出必须反映注入权益（不止静态断言）
# ======================================================================


def test_is_validate_real_endpoint_sharpe_follows_injected_equity(tmp_path):
    """用真实端点跑两次（同一 close，两条注入权益），``sharpe`` 必须不同。

    构造方式：临时 config + 临时 split，让 ``load_segment_series`` 能取到
    **本地合成**的 IS_Validate 段。为避免触碰生产台账，使用指向 tmp 的
    ``IsValidateLedger`` 与独立 ``experiment_id``。
    """
    payloads = []
    for tag, pos_pattern in enumerate(["follow", "inverse"]):
        n = 240
        idx = pd.date_range("2025-04-01", periods=n, freq="1h", tz="UTC")
        rng = np.random.default_rng(100 + tag)
        close = pd.Series(
            100.0 * np.exp(np.cumsum(rng.normal(0, 0.003, n))), index=idx, name="close"
        )
        if pos_pattern == "follow":
            pos = pd.Series(np.where((np.arange(n) // 30) % 2 == 0, 1.0, 0.0), index=idx)
        else:
            pos = pd.Series(np.where((np.arange(n) // 30) % 2 == 0, -1.0, 0.0), index=idx)
        pos = pos.shift(1).fillna(0.0)
        equity = (1.0 + pos * close.pct_change().fillna(0.0)).cumprod() * 10000.0

        built = _run_is_validate_on_synthetic_series(
            tmp_path, tag=tag, close=close, equity=equity
        )
        payloads.append(built)

    sh_a = payloads[0]["evaluation"]["metrics"]["sharpe"]["value"]
    sh_b = payloads[1]["evaluation"]["metrics"]["sharpe"]["value"]
    assert sh_a != pytest.approx(sh_b, rel=1e-9), (
        "同段 close + 两条不同注入权益 ⇒ sharpe 必须不同（修复前会相同）"
    )

    # 且各自 sharpe 必须等于「用其权益反推的收益」算出的值
    for p in payloads:
        eq_series = pd.Series(p["_equity_used"], index=pd.to_datetime(p["_index"]))
        from quantlab.evaluation import resolve_annualization as _ra

        af = _ra("1h")
        expect = M.sharpe(_inp(eq_series, eq_series.pct_change().fillna(0.0)), af)["value"]
        assert p["evaluation"]["metrics"]["sharpe"]["value"] == pytest.approx(
            expect, rel=1e-12
        )


def _run_is_validate_on_synthetic_series(tmp_path, *, tag: int, close, equity):
    """在**本地合成**的 IS_Validate 段上跑一次真实 ``run_is_validate``。

    通过 monkeypatch 替换 ``load_segment_series``，从而不依赖仓库内真实
    parquet/manifest —— 本测试关心的是「端点如何把 equity 转成 returns」，
    不是取数链路（取数链路另有 G1–G7 测试覆盖）。
    """
    from quantlab.evaluation import (
        EvaluationContext,
        IsValidateLedger,
        run_is_validate,
    )
    from quantlab.evaluation import is_validate as iv_mod
    from quantlab.evaluation.governance import ResearchPhase
    from quantlab import utils as _utils

    declared = _utils.TimeRange(
        start=close.index[0].to_pydatetime(), end=close.index[-1].to_pydatetime()
    )

    orig = iv_mod.load_segment_series

    def _fake(*a, **kw):
        return close, declared

    iv_mod.load_segment_series = _fake
    try:
        ctx = EvaluationContext(
            timeframe="1h",
            symbol="SYNTH/USDT:USDT",
            data_version="SYNTH",
            configuration_version="SYNTH",
            code_version="SYNTH",
            phase=ResearchPhase.RESEARCH,
            experiment_id=f"EXP-SYNTH-{tag}",
            strategy_version="synthetic-0.0.1",
        )
        led = IsValidateLedger(tmp_path / f"iv_{tag}.json")
        res = run_is_validate(
            "SYNTH/USDT:USDT", "1h", {}, ctx,
            ledger=led, equity=equity, starting_capital=10000.0,
        )
    finally:
        iv_mod.load_segment_series = orig

    payload = dict(res.payload)
    payload["_equity_used"] = [float(x) for x in equity.values]
    payload["_index"] = [t.isoformat() for t in equity.index]
    return payload


# ======================================================================
# 4. 改名留痕：测试名变化必须有据可查（**改名 ≠ 静默删除**）
# ======================================================================

#: P11 → P12 的测试名变更台账（旧名 -> 新名 + 理由）。
#:
#: 项目铁律：「验证『无测试消失』必须比对 ``(classname, name)`` **集合差**」
#: —— 改名会表现为「一项消失 + 一项新增」，若不显式登记，就与「静默删除」
#: 无法区分。本台账把每一次改名与其**理由**固化，并由下面的测试强制其自洽。
_RENAMED_TESTS: dict[str, tuple[str, str]] = {
    # 旧名: (新名, 理由)
    "test_sharpe_reflects_strategy_returns_not_buy_and_hold": (
        "test_sharpe_from_equity_returns_is_not_the_buy_and_hold_sharpe",
        "原名描述的是修复**后**的目标（Sharpe 反映策略收益），而本测试实际断言"
        "『两口径不同』这一必要条件；改名以免误导。断言集合被**替换为更强版本**"
        "（新增『两口径必须不同』），非弱化。",
    ),
}


def test_renamed_tests_are_documented_and_not_silently_deleted():
    """改名必须登记理由；且**新名必须真实存在**（防止「改名」变成删除的借口）。

    这条测试是 P12 引入的：本轮把 P11 的一项测试改名，按项目铁律，
    「改名 = 静默删除」必须被排除 —— 做法是把改名登记进 ``_RENAMED_TESTS``
    并断言新名在本文件中**确实存在**。
    """
    import inspect

    module = sys.modules[__name__]
    existing = {
        name
        for name, obj in vars(module).items()
        if name.startswith("test_") and callable(obj)
    }
    for old, (new, reason) in _RENAMED_TESTS.items():
        assert str(reason).strip(), f"{old} 的改名缺少理由"
        assert new in existing, (
            f"{old} 被声明改名为 {new}，但 {new} 不存在 ⇒ 这是**静默删除**而非改名"
        )
        assert old not in existing, (
            f"{old} 仍在 —— 改名后旧名应已消失（否则是重复而非改名）"
        )


def test_no_xfail_strict_pins_remain_after_p11d1_fix():
    """修复后**不得**残留 P11-D1 的 ``xfail(strict=True)`` 钉子。

    授权第 5 条要求「补充测试」防止同类断链复发；而项目铁律要求
    「已知但未修的缺陷用 ``xfail(strict=True)`` 钉住，修好 ⇒ strict XPASS 变 FAIL，
    强制翻转断言」。P11-D1 已修复 ⇒ 钉子必须**全部翻转**，不得残留
    （残留会让「修复已完成」与「缺陷仍在」在测试输出上无法区分）。
    """
    # 用拼接构造搜寻词：本测试函数名本身含该子串（自指），
    # 直接写字面量会让「本行的函数名」被自己扫中（P11-D6 同类自指陷阱）。
    needle = "xf" + "ail"
    src = Path(__file__).read_text(encoding="utf-8")
    # 只扫**代码体**（剥离 docstring 与注释），避免被文档中的说明文字骗过。
    lines = src.splitlines()
    body: list[str] = []
    in_doc = False
    for ln in lines:
        st = ln.strip()
        if st.count('"""') == 1:
            in_doc = not in_doc
            continue
        if in_doc or st.startswith("#"):
            continue
        # 排除本测试自身的 def 行（其函数名含搜寻词，属自指，非残留钉子）。
        if st.startswith("def test_no_x") and needle in st:
            continue
        body.append(ln)
    code = "\n".join(body)
    assert needle not in code, (
        "P11-D1 已修复 ⇒ 本文件不得残留 xfail 标记（钉子必须全部翻转为正断言）"
    )
