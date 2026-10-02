"""ReasonCode 覆盖审计：受控词汇表 vs **实际可达性**（Phase 1.5 补齐）。

为什么需要这个文件
------------------
审计发现：36 个 ``ReasonCode`` 中有 **11 个在测试里从未出现**。
但「测试里没出现」有两种完全不同的原因，必须分开处理：

  A. **可达但没测** —— 实现里确实能产生它，只是没人写过触发用例。
     这类必须补**行为测试**（不是把名字抄进测试文件就算覆盖）。
  B. **声明了但不可达** —— 词汇表登记了，但实现中**没有任何代码路径**会产生它。
     这类是「**死词汇**」：它让读者以为该失败模式已被处理，实际没有。
     处置：**不删**（词汇表是已批准契约的一部分，删除会破坏历史可比性），
     但必须**显式登记为不可达**，使「词汇表 ≠ 已实现覆盖」这件事无处隐藏。

本文件做两件事：
  1. 为 A 类（7 个）写真实触发用例；
  2. 用一张**显式白名单**钉住 B 类（4 个），并断言「不可达集合恰好等于白名单」
     —— 任何新出现的死词汇、或任何被悄悄移除的触发点，都会让测试失败。
"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from quantlab.evaluation import (
    ReasonCode,
    build_input_from_arrays,
    metrics,
    schema,
    segment_declared_range,
)
from quantlab.evaluation import legacy
from quantlab import utils

pytestmark = pytest.mark.unit


#: B 类：词汇表已登记、但实现中**不可达**的理由码（显式登记，禁止静默增减）。
#:
#: 判定方法：在 ``scripts/quantlab/`` 全量搜索该名字（排除 ``status.py`` 的定义处），
#: 若没有任何产生点，即归入此集合。**共 4 个**，每个都必须写明为什么现在不可达。
UNREACHABLE_REASON_CODES: frozenset[str] = frozenset(
    {
        # 逐笔表整表缺失当前由 win_rate/trade_count 的 NO_TRADES 统一承担，
        # 没有区分「表缺失」与「表为空」的代码路径。
        ReasonCode.MISSING_TRADES_TABLE.value,
        # 「成交数不足」当前由调用方（WFO 的 min_trades_is）判定，指标层不重复判定。
        ReasonCode.INSUFFICIENT_TRADES.value,
        # 历史视图当前只区分「键未登记」(ignored) 与「键已登记但值为 null」
        # (NOT_RECORDED_AT_TIME_OF_RUN)，没有第三种「已登记但产物未含」的独立路径。
        ReasonCode.METRIC_NOT_AVAILABLE_IN_LEGACY_ARTIFACT.value,
        # Phase 1 是基础设施阶段：没有任何「Phase 2 专属功能被调用」的守卫点，
        # 因此该码尚未被任何代码产生（保留给 Phase 2 启用时的显式拒绝）。
        ReasonCode.PHASE_2_SCOPE.value,
    }
)


# ======================================================================
# A 类：可达 —— 每个都必须是**真实触发**，而不是只写个名字
# ======================================================================


def _mk(vals, *, start: str = "2024-01-01", freq: str = "1h"):
    idx = pd.date_range(start, periods=len(vals), freq=freq, tz="UTC")
    r = pd.Series(list(vals), index=idx, dtype="float64")
    eq = (1.0 + r).cumprod() * 10000.0
    return build_input_from_arrays(
        equity=eq, returns=r, starting_capital=10000.0, segment="IS_Train", timeframe=freq
    )


def test_reachable_non_positive_duration():
    """单观测 -> 评估区间长度为 0 -> cagr 降级为 INSUFFICIENT_DATA/NON_POSITIVE_DURATION。"""
    m = metrics.cagr(_mk([0.01]))
    assert m["status"] == "INSUFFICIENT_DATA"
    assert m["reason"] == ReasonCode.NON_POSITIVE_DURATION.value
    assert m["duration_years"] == 0.0


def test_reachable_non_positive_equity():
    """期末权益 ≤ 0 -> cagr 为 NOT_APPLICABLE/NON_POSITIVE_EQUITY（不是 NaN，也不是 0）。"""
    idx = pd.date_range("2024-01-01", periods=5, freq="1h", tz="UTC")
    eq = pd.Series([10000.0, 5000.0, 100.0, 1.0, 0.0], index=idx)
    inp = build_input_from_arrays(
        equity=eq,
        returns=eq.pct_change().fillna(0.0),
        starting_capital=10000.0,
        segment="IS_Train",
        timeframe="1h",
    )
    m = metrics.cagr(inp)
    assert m["status"] == "NOT_APPLICABLE"
    assert m["reason"] == ReasonCode.NON_POSITIVE_EQUITY.value
    assert m["ending_capital"] == 0.0


def test_reachable_not_implemented_in_phase_1():
    """未登记的指标名 -> NOT_PERFORMED/NOT_IMPLEMENTED_IN_PHASE_1（形状仍完整）。"""
    out = metrics.evaluate_all_metrics(_mk([0.001, -0.002, 0.003]), ("definitely_not_a_metric",))
    m = out["definitely_not_a_metric"]
    assert m["status"] == "NOT_PERFORMED"
    assert m["reason"] == ReasonCode.NOT_IMPLEMENTED_IN_PHASE_1.value
    assert m["value"] is None


def test_reachable_segment_not_in_split_config():
    """请求切分配置里不存在的段 -> EvaluationInputError（消息含受控理由码）。"""
    from quantlab.evaluation import EvaluationInputError

    with pytest.raises(EvaluationInputError) as ei:
        segment_declared_range("Not_A_Real_Segment")
    assert ReasonCode.SEGMENT_NOT_IN_SPLIT_CONFIG.value in str(ei.value)


def test_reachable_freeze_declaration_required():
    """FROZEN_EVALUATION 相消费 OOS 但未提供冻结声明 -> FreezeError。

    **注意**：这是真读真实 RAW 数据的路径；本用例断言门在**打开数据之前**就拒绝，
    因此不会泄漏任何 OOS 数据。
    """
    from quantlab.evaluation import FreezeError, ResearchPhase, load_segment_series

    config = utils.load_config(None)
    with pytest.raises(FreezeError) as ei:
        load_segment_series(
            "BTC/USDT:USDT", "1h", config, "OOS",
            phase=ResearchPhase.FROZEN_EVALUATION, freeze=None,
        )
    assert ReasonCode.FREEZE_DECLARATION_REQUIRED.value in str(ei.value)


def test_reachable_not_recorded_at_time_of_run():
    """历史视图：键已登记但值为 null -> NOT_PERFORMED/NOT_RECORDED_AT_TIME_OF_RUN。"""
    view = legacy.legacy_view_from_metric_dict({"sharpe": None})
    m = view["metrics"]["sharpe"]
    assert m["value"] is None
    assert m["status"] == "NOT_PERFORMED"
    assert m["reason"] == "NOT_RECORDED_AT_TIME_OF_RUN"
    assert m["provenance"] == "ABSENT_IN_ARTIFACT"


def test_reachable_backtest_failed_is_an_accepted_failed_reason():
    """``BACKTEST_FAILED`` 必须是 schema 允许的 FAILED 理由码（受控失败码白名单）。

    用「相同形状 + 受控码」与「相同形状 + 自由文本」两个用例对照，
    证明校验器**确实在判定**，而不是字段名恰好不同而通过。
    """
    # 取一个**引擎真实产出**的 FAILED 指标作为形状模板（避免手写漏字段）
    from quantlab.evaluation import resolve_annualization

    template = metrics.downside_deviation(
        _mk([0.01, float("inf"), -0.02]), resolve_annualization("1h")
    )
    assert template["status"] == "FAILED"

    def _metric_result(reason: str) -> dict:
        m = dict(template)
        m["reason"] = reason
        return m

    ok_errs = schema.validate_metric_result(
        "sharpe", _metric_result(ReasonCode.BACKTEST_FAILED.value), "$.sharpe"
    )
    assert ok_errs == [], ok_errs

    bad_errs = schema.validate_metric_result(
        "sharpe", _metric_result("SOMETHING_WENT_WRONG"), "$.sharpe"
    )
    assert any("受控失败码" in e for e in bad_errs), bad_errs


# ======================================================================
# B 类 + 总体：注册表 × 可达性 的双向闭合
# ======================================================================


def test_unreachable_set_is_exactly_the_declared_whitelist():
    """实现在用到的理由码 ∪ 登记为不可达的 = 全部 39 个，且两集合**不相交**。

    这条断言把「词汇表」与「实现覆盖」的差距变成**可执行记录**：
      - 新增一个没人用的理由码 -> 失败（必须显式登记）
      - 某天实现了原本不可达的码（白名单未更新）-> 失败（必须更新登记）

    历次变动登记：
      - 36（Phase 1）
      - **38**（2026-09-23，DSR 前置新增 ``TRIAL_COUNT_NOT_CREDIBLE`` /
        ``DSR_SMALL_SAMPLE``，产生点 ``evaluation/dsr.py``，DSR-DESIGN-1.0.0 §6.2）
      - **39**（2026-09-23，Phase 2 P4 授权 C2 裁定新增
        ``OOS_BOUNDARY_VIOLATION``，产生点 ``evaluation/wfa.py``（``classify_window``），
        语义 = 证据资格违规而非指标失败）
      - 不可达白名单 5 -> **4**：``ZERO_DENOMINATOR`` 被 P4 的单窗 WFE 分类
        （``evaluation/wfa.py:window_wfe``，分母 = IS Sharpe 低于阈值）变为**可达**；
        通用零分母码在此处语义正确（比值型指标的分母退化），故移出白名单而非另造新码。
    """
    used = _reason_codes_used_in_implementation()
    all_codes = {rc.value for rc in ReasonCode}

    assert UNREACHABLE_REASON_CODES <= all_codes, "白名单含未登记的理由码"
    reachable = all_codes - UNREACHABLE_REASON_CODES
    assert used == reachable, (
        "实现使用的理由码与「全表 - 不可达白名单」不一致：\n"
        f"  实现用到但被判不可达 : {sorted(used & UNREACHABLE_REASON_CODES)}\n"
        f"  判为可达但实现未用到 : {sorted(reachable - used)}"
    )
    assert len(all_codes) == 39, "理由码总数变化，请复核本文件的分类"
    assert len(UNREACHABLE_REASON_CODES) == 4


def test_reachable_reason_codes_are_triggered_somewhere_in_the_suite():
    """A 类的 7 个理由码必须在测试集中**出现**（防止未来把触发用例删掉）。"""
    import pathlib
    import re

    tests_text = "\n".join(
        p.read_text(encoding="utf-8") for p in (pathlib.Path(__file__).parent.parent).rglob("test_*.py")
    )
    for rc in sorted({rc.value for rc in ReasonCode} - UNREACHABLE_REASON_CODES):
        assert re.search(rf"\b{rc}\b", tests_text), f"未在任何测试中触发/引用：{rc}"


def _reason_codes_used_in_implementation() -> set[str]:
    """扫描实现源码，返回**确实被引用**的理由码值集合。

    实现里既可能写 ``ReasonCode.X.value``，也可能写字符串字面量
    （``legacy.py`` 的 ``"NOT_RECORDED_AT_TIME_OF_RUN"``）——两者都算已使用。
    """
    import pathlib
    import re

    pkg = pathlib.Path(__file__).resolve().parents[2] / "scripts" / "quantlab"
    used: set[str] = set()
    for p in pkg.rglob("*.py"):
        if p.name == "status.py":  # 定义处不算使用
            continue
        text = p.read_text(encoding="utf-8")
        for rc in ReasonCode:
            if re.search(rf"\b{rc.name}\b", text) or f'"{rc.value}"' in text:
                used.add(rc.value)
    return used


def test_reason_code_serialisation_is_stable():
    """理由码是**受控词汇**：值必须等于名字（改值 = 破坏历史可比性）。"""
    for rc in ReasonCode:
        assert rc.value == rc.name
        assert json.dumps(rc.value)  # 可 JSON 序列化
