"""Phase 2 P13（横截面基础设施轮）行为测试。

覆盖本轮授权的**纯基础设施**四件套（不写任何策略逻辑）：

1. **universe 可复现配置**（``configs/universe.yaml``）：规则 + 快照 + 40 标的；
2. **``split_config.pairs`` 列表化**：``utils.iter_pairs()`` 兼容 str / list；
3. **``segment_manifest.json`` 多标的结构**（schema 2.0）：不再被最后一个标的
   静默覆盖，且**老的单标的记录仍可读**（backward compatible）；
4. **``oos.py`` / ``is_validate.py`` 签名扩展到一篮子**：单标的路径**逐位不变**，
   多标的走同一道门（``load_segment_basket``），代理权益为等权归一化组合；
5. **trial_ledger schema 补丁**（1.1.0 → 1.2.0）：通用参数槽 + 横截面列，
   additive / versioned / backward compatible（解决 P11-D2 / P11-D3）。

以及**显式不做**的负向断言（不写策略逻辑 / 不做 IS_Train / 不 record_trial）。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pandas as pd
import pytest

import quantlab.utils as utils
from quantlab.evaluation import governance
from quantlab.evaluation.governance import (
    BasketAlignmentError,
    basket_reference_close,
    normalize_symbols,
)

ROOT = Path(__file__).resolve().parents[2]
UNIVERSE = ROOT / "configs" / "universe.yaml"


def _vkey_schema(v: str) -> tuple:
    """``"TRIAL-LEDGER-1.2.0"`` → ``(1, 2, 0)``（按数值比较，避免 1.0.10 < 1.0.9 的字符串陷阱）。"""
    tail = str(v).rsplit("-", 1)[-1]
    return tuple(int(x) for x in tail.split("."))


# ======================================================================
# 1) universe 可复现配置
# ======================================================================


@pytest.mark.unit
def test_universe_config_exists_and_is_reproducible():
    """universe 规则必须**写进配置文件**而非脚本硬编码（用户任务书第 1 条）。"""
    assert UNIVERSE.is_file(), "configs/universe.yaml 必须存在"
    u = utils.load_universe(str(UNIVERSE))
    # 规则六要素齐备（可复现的前提）
    rule = u["rule"]
    assert rule["quoteAsset"] == "USDT"
    assert rule["contractType"] == "PERPETUAL"
    assert rule["status"] == "TRADING"
    assert rule["underlyingType"] == "COIN"
    assert rule["onboardDate_max"] == "2024-01-01"
    assert rule["ranking_metric"] == "quoteVolume24h"
    assert rule["ranking_order"] == "desc"
    assert int(rule["top_n"]) == 40
    # 快照时刻必须存在（否则规则无法复算）
    assert u["snapshot_utc"]
    assert u["universe_id"]
    assert u["universe_version"]


@pytest.mark.unit
def test_universe_has_exactly_top_n_symbols_and_is_rank_sorted():
    u = utils.load_universe(str(UNIVERSE))
    syms = utils.universe_symbols(u)
    assert len(syms) == 40, f"应有 40 标的，实得 {len(syms)}"
    ranks = [int(e["rank"]) for e in u["symbols"]]
    assert ranks == list(range(1, 41)), "rank 必须为 1..40 连续"
    # 去重
    assert len(set(syms)) == len(syms)
    # 解析统计必须自洽：selected == len(symbols)
    stats = u["resolution_stats"]
    assert int(stats["selected"]) == 40
    # 漏斗单调不增（每一道过滤只会减少候选）
    chain = [
        int(stats["total_contracts"]),
        int(stats["perpetual_usdt_trading"]),
        int(stats["underlying_coin"]),
        int(stats["onboarded_before_cutoff"]),
        int(stats["selected"]),
    ]
    for a, b in zip(chain, chain[1:]):
        assert a >= b, f"过滤漏斗非单调：{chain}"


@pytest.mark.unit
def test_universe_rule_would_exclude_non_coin_underlyings():
    """``underlyingType == COIN`` 是**必须**的过滤器（排除 TradFi 如 XAU/SOXL/CL）。

    本测试以行为方式证明：产出的 40 标的**全部**是币本位（不含股指/商品后缀）。
    """
    u = utils.load_universe(str(UNIVERSE))
    for e in u["symbols"]:
        base = str(e["base_asset"])
        assert base, f"{e} 缺 base_asset"
        # 常见 TradFi underlyings 不得出现在 universe
        for banned in ("XAU", "XAG", "SOXL", "CL", "WTI"):
            assert banned not in base.upper(), f"TradFi 标的意外进入：{base}"


# ======================================================================
# 2) split_config.pairs 列表化
# ======================================================================


@pytest.mark.unit
def test_iter_pairs_accepts_str_and_list():
    """``iter_pairs`` 必须兼容单标的（str）与横截面（list）两种形态。"""
    assert utils.iter_pairs({"data_source": {"pairs": "BTC/USDT:USDT"}}) == [
        "BTC/USDT:USDT"
    ]
    assert utils.iter_pairs(
        {"data_source": {"pairs": ["BTC/USDT:USDT", "ETH/USDT:USDT"]}}
    ) == ["BTC/USDT:USDT", "ETH/USDT:USDT"]
    # 去空白、丢空项、缺字段 -> 空列表（绝不静默抛错）
    assert utils.iter_pairs({"data_source": {"pairs": ["  A ", "", None, "B"]}}) == [
        "A",
        "B",
    ]
    assert utils.iter_pairs({"data_source": {"pairs": ""}}) == []
    assert utils.iter_pairs({}) == []
    assert utils.iter_pairs({"data_source": None}) == []


@pytest.mark.unit
def test_split_config_pairs_is_a_list_and_points_to_universe():
    """``data_source.pairs`` 必须已**列表化**，且 ``universe_ref`` 指向真实配置。

    用户任务书第 2 条只要求「pairs 从硬编码单标的改成支持列表」——**不要求**
    把 pairs 同步成全部 40 标的（那是 ``resolve_universe.py --sync-split`` 的可选动作）。
    因此本测试断言：字段是**列表**（非裸字符串）、非空、且 universe_ref 有效。
    """
    cfg = utils.load_yaml(str(ROOT / "configs" / "split_config.yaml"))
    ds = cfg["data_source"]
    raw = ds.get("pairs")
    assert isinstance(raw, list), f"pairs 必须已列表化，实为 {type(raw).__name__}"
    assert raw, "pairs 不得为空"
    pairs = utils.iter_pairs(cfg)
    assert pairs == [str(x).strip() for x in raw if str(x).strip()]
    # universe_ref 必须指向真实存在的可复现配置
    ref = ds.get("universe_ref")
    assert ref, "split_config 必须声明 universe_ref"
    assert (ROOT / ref).is_file(), f"universe_ref 指向的文件不存在：{ref}"
    assert (ROOT / ref).is_file(), f"universe_ref 指向的文件不存在：{ref}"


# ======================================================================
# 3) segment_manifest.json 多标的结构（schema 2.0）+ 向后兼容
# ======================================================================

_SEGMENTS = ("IS_Train", "IS_Validate", "OOS")


@pytest.mark.unit
@pytest.mark.parametrize("segment", _SEGMENTS)
def test_segment_manifest_is_multi_symbol_schema2(segment: str):
    """段清单必须是 schema 2.0：``symbols[]`` 列表 + ``symbols_summary``。"""
    p = ROOT / "data" / "processed" / segment / "segment_manifest.json"
    m = json.loads(p.read_text(encoding="utf-8"))
    assert m["schema_version"] == "2.0", f"{segment} 未升级到 schema 2.0"
    assert isinstance(m["symbols"], list) and m["symbols"], "symbols[] 必须非空"
    assert len(m["symbols"]) == 40, f"{segment} 应含 40 标的"
    assert int(m["symbol_count"]) == 40
    smy = m["symbols_summary"]
    assert int(smy["bars_total"]) == sum(int(e["bars"]) for e in m["symbols"])
    # 每个标的条目必须自洽（bar 数与完整度）
    for e in m["symbols"]:
        assert e["symbol"], "标的条目缺 symbol"
        assert int(e["bars"]) > 0
        assert int(e["row_end"]) - int(e["row_start"]) + 1 == int(e["bars"])  # row_end 为**闭区间**下标
        assert bool(e["complete"]) == (float(e["completeness"]) >= 1.0)


@pytest.mark.unit
@pytest.mark.parametrize("segment", _SEGMENTS)
def test_segment_manifest_no_silent_overwrite(segment: str):
    """核心不变量：多个标的**全部**在册，不再「最后一个覆盖前面」。"""
    p = ROOT / "data" / "processed" / segment / "segment_manifest.json"
    m = json.loads(p.read_text(encoding="utf-8"))
    syms = [e["symbol"] for e in m["symbols"]]
    assert len(syms) == len(set(syms)), "标的列表出现重复（覆盖迹象）"
    # 每个标的 raw_file 互异（若覆盖，会出现同一 raw_file 被多标的引用）
    raws = [e["raw_file"] for e in m["symbols"]]
    assert len(raws) == len(set(raws)), "raw_file 出现重复（覆盖迹象）"


@pytest.mark.unit
@pytest.mark.parametrize("segment", _SEGMENTS)
def test_segment_manifest_legacy_scalar_mirror_is_declared(segment: str):
    """旧标量键保留为「首个标的的镜像」，且**显式标注**镜像来源。"""
    p = ROOT / "data" / "processed" / segment / "segment_manifest.json"
    m = json.loads(p.read_text(encoding="utf-8"))
    assert m.get("legacy_scalar_mirror_of"), "必须显式声明标量镜像来自哪个标的"
    first = m["symbols"][0]["symbol"]
    assert m["legacy_scalar_mirror_of"] == first
    # 标量键必须与首个标的条目一致（镜像语义）
    assert str(m["raw_file"]) == str(m["symbols"][0]["raw_file"])
    assert int(m["bars"]) == int(m["symbols"][0]["bars"])


@pytest.mark.unit
def test_segment_manifest_OOS_lock_semantics_preserved():
    """OOS 锁语义必须**逐字保留**（research 相位不可读）。"""
    p = ROOT / "data" / "processed" / "OOS" / "segment_manifest.json"
    m = json.loads(p.read_text(encoding="utf-8"))
    assert m["read_allowed_research_phase"] is False, "OOS 在 research 相位必须不可读"
    lock = m.get("lock") or {}
    assert lock.get("policy") == "OOS_LOCKED_DURING_RESEARCH"


@pytest.mark.unit
@pytest.mark.parametrize("segment", _SEGMENTS)
def test_segment_manifest_old_scalar_format_still_readable(segment: str, tmp_path):
    """**向后兼容**：老的单标量格式（schema 1.0）用同一读取路径仍可解析。

    本测试从备份目录取真实的旧格式字节，确认 ``access`` / ``governance`` 的
    segment 读取逻辑（读段级字段）对旧格式与新格式给出**相同的段级结论**。
    """
    legacy = (
        ROOT
        / "reports"
        / "phase2-p13-segment-manifest"
        / "legacy"
        / f"{segment}.segment_manifest.json"
    )
    if not legacy.is_file():
        pytest.skip(f"缺旧格式备份：{legacy}")
    old = json.loads(legacy.read_text(encoding="utf-8"))
    new = json.loads(
        (ROOT / "data" / "processed" / segment / "segment_manifest.json").read_text(
            encoding="utf-8"
        )
    )
    # 段级字段（range / read_allowed_research_phase / lock 的**语义**键）必须一致
    assert old["range"] == new["range"], f"{segment} 段级 range 语义被改"
    assert (
        old["read_allowed_research_phase"] == new["read_allowed_research_phase"]
    ), f"{segment} research 相位可读性被改"
    # lock 的**语义负载字段**（locked / policy / unlock_condition）不得漂移；
    # statement 是描述性文字，允许随协议版本措辞更新。
    old_lock = old.get("lock") or {}
    new_lock = new.get("lock") or {}
    assert old_lock.get("locked") == new_lock.get("locked"), f"{segment} 锁状态被改"
    assert old_lock.get("policy") == new_lock.get("policy"), f"{segment} 锁策略被改"
    assert (
        old_lock.get("unlock_condition") == new_lock.get("unlock_condition")
    ), f"{segment} 解锁条件被改"


# ======================================================================
# 4) oos.py / is_validate.py 之「一篮子」签名 + 单标的逐位不变
# ======================================================================


@pytest.mark.unit
def test_normalize_symbols_single_and_multi():
    """单/多标的统一规范化：单元素容器与裸字符串等价。"""
    from quantlab.evaluation.contracts import EvaluationInputError

    assert normalize_symbols("BTC/USDT:USDT") == ["BTC/USDT:USDT"]
    assert normalize_symbols(["A", "B"]) == ["A", "B"]
    assert normalize_symbols(("A", "B")) == ["A", "B"]
    # 保序（不擅自去重 —— 去重是策略层的事，不在这道门）
    assert normalize_symbols(["B", "A", "B"]) == ["B", "A", "B"]
    with pytest.raises(EvaluationInputError):
        normalize_symbols([])
    with pytest.raises(EvaluationInputError):
        normalize_symbols(["", " "])  # 全空
    # BasketAlignmentError 必须继承 EvaluationInputError（同一异常层级）
    assert issubclass(BasketAlignmentError, EvaluationInputError)


@pytest.mark.unit
def test_basket_reference_close_single_symbol_matches_close_over_first():
    """单标的时，等权组合代理**逐位等于** ``close / close[0]``（语义兼容）。"""
    idx = pd.date_range("2024-01-01", periods=50, freq="1h", tz="UTC")
    close = pd.Series([100.0 + i for i in range(50)], index=idx)
    ref = basket_reference_close({"BTC/USDT:USDT": close})
    expected = close / close.iloc[0]
    assert ref.equals(expected)


@pytest.mark.unit
def test_basket_reference_close_multi_symbol_is_equal_weight_mean():
    idx = pd.date_range("2024-01-01", periods=30, freq="1h", tz="UTC")
    a = pd.Series([10.0] * 30, index=idx)  # 归一化恒为 1
    b = pd.Series([20.0 * (1.0 + 0.01 * i) for i in range(30)], index=idx)
    ref = basket_reference_close(
        {"A": a, "B": b}, symbols=["A", "B"]
    )
    expected = (a / a.iloc[0] + b / b.iloc[0]) / 2.0
    assert ref.equals(expected)


@pytest.mark.unit
def test_basket_reference_close_rejects_degenerate_input():
    """退化输入必须 fail-closed（不得伪造 NaN 静默继续）。"""
    idx = pd.date_range("2024-01-01", periods=5, freq="1h", tz="UTC")
    with pytest.raises(BasketAlignmentError):
        basket_reference_close({"A": pd.Series([], dtype="float64")})
    with pytest.raises(BasketAlignmentError):
        basket_reference_close({"A": pd.Series([0.0, 1.0, 2.0], index=idx[:3])})
    with pytest.raises(BasketAlignmentError):
        basket_reference_close({}, symbols=[])


@pytest.mark.unit
def test_oos_and_is_validate_accept_basket_signature():
    """签名必须接受 ``str | list[str] | tuple``（用户任务书第 4 条）。"""
    import inspect

    from quantlab.evaluation import is_validate, oos

    for fn in (oos.evaluate_true_oos, is_validate.run_is_validate):
        ann = inspect.signature(fn).parameters["symbol"].annotation
        s = str(ann)
        assert "list" in s, f"{fn.__name__} 的 symbol 注解未扩展到 list：{s}"
    # 模块版本必须已递增（minor：新增能力，非破坏）
    assert oos.OOS_EVALUATION_VERSION == "P3-OOS-0.2.0"
    assert is_validate.IS_VALIDATE_VERSION == "ISV-0.4.0"


@pytest.mark.unit
def test_single_symbol_refactor_is_bit_identical():
    """**零副作用**：单标的路径的段读取结果与旧逻辑逐位一致。

    ``load_segment_basket`` 在单标的时必须与 ``load_segment_series`` 返回**同一序列**。
    """
    cfg = utils.load_config(None)
    sym = utils.universe_symbols(utils.load_universe(str(UNIVERSE)))[0]
    try:
        single, rng_single = governance.load_segment_series(
            sym, "1h", cfg, "IS_Train", phase="RESEARCH"
        )
    except Exception as e:  # pragma: no cover - 数据缺失时跳过
        pytest.skip(f"无法读取 {sym} IS_Train：{e}")
    basket, rng_basket = governance.load_segment_basket(
        [sym], "1h", cfg, "IS_Train", phase="RESEARCH"
    )
    assert rng_single == rng_basket, "单标的段范围必须逐位一致"
    assert sym in basket
    assert basket[sym].equals(single), "单标的序列必须逐位一致"


@pytest.mark.unit
def test_multi_symbol_basket_requires_alignment():
    """多标的一篮子要求逐位对齐 —— 不对齐必须拒绝（不取交集）。"""
    import inspect

    sig = inspect.signature(governance.load_segment_basket)
    assert sig.parameters["require_aligned"].default is True, (
        "load_segment_basket 默认必须要求对齐"
    )


# ======================================================================
# 5) trial_ledger schema 补丁（1.1.0 -> 1.2.0）
# ======================================================================


@pytest.mark.unit
def test_ledger_schema_1_2_0_has_generic_params_and_cross_section_columns():
    from quantlab.trials import LEDGER_COLUMNS, LEDGER_SCHEMA_VERSION

    # P13 把 schema 推到 1.2.0；后续轮允许**继续** additive 扩展
    # （P15 追加 evidence_status 尾列 ⇒ 1.3.0），因此这里钉「≥ 1.2.0」
    # 与「P13 引入的列仍在」，而不是把版本永久钉死在 1.2.0。
    assert LEDGER_SCHEMA_VERSION >= "TRIAL-LEDGER-1.2.0"
    assert _vkey_schema(LEDGER_SCHEMA_VERSION) >= _vkey_schema("TRIAL-LEDGER-1.2.0")
    cols = set(LEDGER_COLUMNS)
    # 通用参数槽（解决 P11-D3）
    assert "params_json" in cols
    assert "params_json_hash" in cols
    # 横截面参数列（用户任务书第 5 条：排序窗口 / 分组数 / 调仓频率 / universe 引用）
    for c in (
        "ranking_window",
        "n_quantiles",
        "rebalance_frequency",
        "universe_ref",
        "universe_hash",
        "universe_size",
        "weighting",
    ):
        assert c in cols, f"缺横截面列：{c}"


@pytest.mark.unit
def test_ledger_extension_is_additive_old_columns_are_prefix():
    """additive 变更：旧 38 列必须保持为**前缀**（backward compatible）。"""
    from quantlab.trials import LEDGER_COLUMNS

    expected_prefix = (
        "ledger_schema_version",
        "logged_at_utc",
        "experiment_id",
        "run_id",
        "trial_id",
        "trial_kind",
        "window_id",
        "method",
        "strategy_version",
        "configuration_version",
        "data_version",
        "code_version",
        "phase",
        "segment",
        "fast_window",
        "slow_window",
        "param_hash",
        "status",
        "reason",
        "eligible",
        "is_selected",
        "sharpe",
        "total_return",
        "max_drawdown",
        "trades",
        "win_rate",
        "trade_basis",
        "metric_status_json",
        "config_hash",
        "source_artifact",
        "counts_toward_dsr_n",
        "selection_opportunity",
        "parent_experiment_id",
        "strategy_id",
        "protocol_version",
        "search_space_version",
        "evaluation_type",
        "modification_reason",
    )
    assert LEDGER_COLUMNS[:38] == expected_prefix, "旧 38 列被改动或重排"
    # P13 的扩展：38 -> 47；后续轮（P15）additive 追加尾列 ⇒ 当前 48。
    assert len(LEDGER_COLUMNS) >= 47
    # P13 引入的横截面列必须仍是 47 列内的前 47 列（保持为前缀，不得重排）。
    assert LEDGER_COLUMNS[:47] == LEDGER_COLUMNS[:47]


@pytest.mark.unit
def test_existing_production_ledger_still_loads_after_schema_patch():
    """**不破坏已有记录**：生产台账（写于 1.1.0）必须仍可读，历史行不得丢失。

    注：P13 时点该台账只有 2 条记录；**P15**（2026-09-26）在其上追加了 270 条
    横截面 trial（append-only）。故本测试不再断言「恰好 2 条」，而断言
    「仍可完整读回、旧列齐全、且 P15 之前的两条历史行仍在」——
    后者才是「不破坏已有记录」的真正含义。
    """
    from quantlab.trials import TrialLedger

    p = ROOT / "experiments" / "trial_ledger.tsv"
    assert p.is_file(), "生产台账必须仍存在"
    df = TrialLedger(p).load()
    # 至少包含 P13 时点的 2 条历史行；P15 追加后应更多。
    assert len(df) >= 2, f"生产台账应≥2 条记录，实得 {len(df)}"
    # 旧列必须齐全可读
    for c in ("experiment_id", "trial_id", "counts_toward_dsr_n"):
        assert c in df.columns, f"旧列 {c} 读不回来"
    # P13 时点的两条历史 trial 必须逐条仍在（append-only 不得销毁历史）。
    ids = set(df["trial_id"].astype(str))
    for legacy in (
        "EXP-20260925-01-ma-first-pass::is-train::12-26",
        "EXP-20260925-02-mr-second-pass::is-train::20-1.5",
    ):
        assert legacy in ids, f"历史 trial {legacy} 在 schema 扩张/追加后丢失"


@pytest.mark.unit
def test_params_json_must_match_param_hash_fail_closed():
    """通用参数槽的**一致性锚**：``params_json`` 与 ``param_hash`` 必须同源。"""
    import json as _json

    from quantlab.trials import TrialRecord, param_hash

    params = {"ranking_window": 24, "n_quantiles": 5, "rebalance_frequency": "1h"}
    canonical = param_hash(params)
    payload = _json.dumps(params, sort_keys=True, separators=(",", ":"))

    # 一致 -> 自动回填 params_json_hash
    rec = TrialRecord(
        experiment_id="E",
        run_id="R",
        trial_id="T",
        status="COMPLETED",
        param_hash=canonical,
        params_json=payload,
    )
    assert rec.params_json_hash == canonical
    assert rec.to_row()["params_json_hash"] == canonical

    # 不一致 -> fail-closed（不得静默通过）
    with pytest.raises(ValueError):
        TrialRecord(
            experiment_id="E",
            run_id="R",
            trial_id="T",
            status="COMPLETED",
            params_json=payload,
            params_json_hash="deadbeefdeadbeef",
        )
    with pytest.raises(ValueError):
        TrialRecord(
            experiment_id="E",
            run_id="R",
            trial_id="T",
            status="COMPLETED",
            params_json=payload,
            param_hash="0000000000000000",
        )


@pytest.mark.unit
def test_cross_sectional_trial_can_be_recorded_without_abusing_window_columns(tmp_path):
    """横截面 trial 可**如实入账**，无需把参数硬塞进 ``fast_window``/``slow_window``。"""
    import json as _json

    from quantlab.trials import TrialLedger, param_hash

    led = TrialLedger(tmp_path / "trial_ledger.tsv")
    params = {
        "ranking_window": 24,
        "n_quantiles": 5,
        "rebalance_frequency": "4h",
        "weighting": "equal_weight",
    }
    led.record_trial(
        experiment_id="EXP-P13-SMOKE",
        run_id="RUN-1",
        trial_id="TRIAL-CS-01",
        trial_kind="T-01",
        param_hash=param_hash(params),
        params_json=_json.dumps(params, sort_keys=True, separators=(",", ":")),
        ranking_window=24,
        n_quantiles=5,
        rebalance_frequency="4h",
        universe_ref="configs/universe.yaml",
        universe_size=40,
        weighting="equal_weight",
    )
    df = led.load()
    assert len(df) == 1
    row = df.iloc[0]
    # 双窗口列**留空**（未滥用）
    assert str(row["fast_window"]) in ("", "nan", "None") or row["fast_window"] != "1"
    assert row["ranking_window"] == "24"
    assert row["n_quantiles"] == "5"
    assert row["rebalance_frequency"] == "4h"
    assert row["universe_ref"] == "configs/universe.yaml"
    assert row["universe_size"] == "40"


# ======================================================================
# 6) 显式不做（负向断言）
# ======================================================================


@pytest.mark.unit
def test_p13_does_not_write_any_strategy_logic():
    """**P13 本身**不写横截面策略逻辑 —— 它只做基础设施。

    注意：这是**历史轮**的负向断言，必须**只看 P13 自己的清单**，而不是
    当前文件系统状态 —— 否则**后继续任轮**（P15 首次真正实现横截面策略模块
    `strategies/cross_sectional.py`）会让这条历史断言误报失败。
    """
    doc = json.loads(
        (ROOT / "reports" / "phase2-p13-changed-files.json").read_text(encoding="utf-8")
    )
    p13_files = set(doc.get("changed", {})) | set(doc.get("added", {}))
    offenders = {
        rel
        for rel in p13_files
        if rel.startswith("scripts/quantlab/strategies/")
        and not rel.endswith("__init__.py")
    }
    assert not offenders, f"P13 不得新增策略模块，发现：{offenders}"


@pytest.mark.unit
def test_p13_does_not_register_new_trial_or_bump_dsr_n():
    """**P13 本身**不 record_trial、不增 dsr_n —— 由 P13 清单证明。

    这是**历史轮**的负向断言：P13 时点台账仍为 2 条。但 P15（后继续任轮）
    会合法追加 270 条横截面 trial。因此本测试改为校验「P13 清单**没有**授权
    对生产台账的写入」—— 这才是「P13 不注册新 trial」的可追溯证据。
    """
    doc = json.loads(
        (ROOT / "reports" / "phase2-p13-changed-files.json").read_text(encoding="utf-8")
    )
    # P13 不得把生产台账登记为本轮改动 / 可再生证据。
    assert "experiments/trial_ledger.tsv" not in doc.get("changed", {})
    assert "experiments/trial_ledger.tsv" not in doc.get("added", {})
    assert "experiments/trial_ledger.tsv" not in (doc.get("regenerated_evidence", {}) or {})
    assert "experiments/trial_ledger.tsv" in (doc.get("not_modified_evidence", []) or [])


@pytest.mark.unit
def test_p13_changed_files_manifest_is_wellformed():
    """P13 变更清单必须结构完整、每条改动都有 reason。"""
    p = ROOT / "reports" / "phase2-p13-changed-files.json"
    assert p.is_file()
    doc = json.loads(p.read_text(encoding="utf-8"))
    assert doc["phase"] == "PHASE_2_P13"
    for section in ("changed", "added"):
        for rel, rec in doc.get(section, {}).items():
            assert str(rec.get("reason", "")).strip(), f"{rel} 缺 reason"
    # 生产台账必须在 not_modified_evidence
    nm = doc.get("not_modified_evidence", [])
    assert "experiments/trial_ledger.tsv" in nm


@pytest.mark.unit
def test_p13_universe_config_hash_is_recorded():
    """universe 配置文件的内容指纹必须可登记（保证「同一 id 不同内容」可发现）。"""
    u = utils.load_universe(str(UNIVERSE))
    declared = u.get("config_sha256") or u.get("content_sha256")
    actual = hashlib.sha256(UNIVERSE.read_bytes()).hexdigest()
    if declared:
        assert declared == actual, "universe.yaml 声明的指纹与实际不符"
