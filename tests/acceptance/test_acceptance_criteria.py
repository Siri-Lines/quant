"""验收测试：逐条对应授权 §20 的验收清单。

每一条都是一个**可执行断言**，而不是文字声明。
若某条无法自动验证，测试会 ``pytest.skip`` 并说明原因（不假装通过）。
"""

from __future__ import annotations

import inspect
import json
import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

pytestmark = pytest.mark.acceptance

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"
PKG = SCRIPTS / "quantlab" / "evaluation"


def test_A01_core_metrics_have_one_canonical_implementation():
    """核心指标只能有一份实现：指标函数只在 metrics.py 定义。"""
    codefiles = [
        "contracts.py", "engine.py", "adapters.py", "governance.py",
        "wfe.py", "wfa.py", "legacy.py", "wfo_adapter.py", "schema.py", "status.py",
    ]
    metric_names = [
        "total_return", "cagr", "annualized_return", "volatility", "sharpe", "sortino",
        "max_drawdown", "max_drawdown_duration", "recovery_time", "calmar",
        "profit_factor", "win_rate", "average_win", "average_loss", "trade_count",
        "turnover", "transaction_costs",
    ]
    for f in codefiles:
        src = (PKG / f).read_text(encoding="utf-8")
        for name in metric_names:
            # 不允许在别处**定义**指标函数
            assert f"def {name}(" not in src, f"{f} 重复定义了指标 {name}"


def test_A02_metric_calculation_is_independent_of_vectorbt():
    import subprocess
    import sys

    code = (
        "import sys; sys.path.insert(0, 'scripts');"
        "import quantlab.evaluation.metrics;"
        "import quantlab.evaluation.engine;"
        "assert 'vectorbt' not in sys.modules; print('OK')"
    )
    p = subprocess.run([sys.executable, "-c", code], cwd=str(ROOT), capture_output=True, text=True)
    assert p.returncode == 0 and "OK" in p.stdout, p.stderr


def test_A03_starting_capital_is_explicit(base_input):
    from quantlab.evaluation import EvaluationInput

    assert "starting_capital" in {f for f in EvaluationInput.__dataclass_fields__}
    # 不是 Optional -> 必填
    ann = EvaluationInput.__dataclass_fields__["starting_capital"]
    assert ann.type is float or "float" in str(ann.type)
    assert base_input.starting_capital == 10000.0

    # 适配器在拿不到 init_cash 时**拒绝**而不是用 equity[0]。
    # 静态断言必须针对「可执行代码」：库内 docstring 只负责**声明**禁令（含 `equity[0]`），
    # 真正要禁的是任何首根 bar 取值（`iloc[0]`）—— 那才是把 equity[0] 当分母的写法。
    src = (PKG / "adapters.py").read_text(encoding="utf-8")
    assert "iloc[0]" not in src, "适配器不得索引首根 bar（禁止从 equity[0] 反推初始资金）"
    assert "禁止从 equity[0] 反推" in src, "适配器必须显式声明该禁令"
    assert "ReasonCode.MISSING_STARTING_CAPITAL" in src, "缺失初始资金必须显式拒绝"


def test_A04_no_metric_silently_persists_nan():
    """序列化层硬闸门：NaN 一定炸掉，不会落盘。"""
    from quantlab.evaluation import NonFiniteValueError, dumps_strict

    for bad in (float("nan"), float("inf"), float("-inf"), np.float64("nan")):
        with pytest.raises(NonFiniteValueError):
            dumps_strict({"v": bad})

    src = (PKG / "schema.py").read_text(encoding="utf-8")
    assert "allow_nan=False" in src


def test_A05_failed_metrics_return_null_status_reason(base_input):
    from dataclasses import replace

    from quantlab.evaluation import metrics

    inp = replace(base_input, trades=None)
    m = metrics.profit_factor(inp)
    assert m["value"] is None
    assert m["status"] == "INSUFFICIENT_DATA"
    assert m["reason"] == "NO_TRADES"

    m2 = metrics.total_return(replace(inp, starting_capital=0.0))
    assert m2["value"] is None and m2["status"] == "FAILED" and m2["reason"]


def test_A06_json_output_uses_allow_nan_false():
    from quantlab.evaluation import build_evaluation_payload, dumps_strict

    src_schema = (PKG / "schema.py").read_text(encoding="utf-8")
    assert "allow_nan=False" in src_schema
    src_utils = (SCRIPTS / "quantlab" / "utils.py").read_text(encoding="utf-8")
    assert "def write_json_strict" in src_utils
    m = re.search(r"def write_json_strict.*?return p", src_utils, re.S)
    assert "allow_nan=False" in m.group(0)


@pytest.mark.parametrize("segment", ["IS_Train", "IS_Validate", "OOS"])
def test_A07_to_A09_each_segment_evaluates(segment, context):
    from quantlab.evaluation import build_input_from_arrays, evaluate_segment

    idx = pd.date_range("2025-01-01", periods=150, freq="1h", tz="UTC")
    eq = pd.Series(np.linspace(10000.0, 10800.0, 150), index=idx)
    inp = build_input_from_arrays(
        equity=eq, returns=eq.pct_change(), starting_capital=10000.0,
        segment=segment, timeframe="1h",
    )
    seg = evaluate_segment(inp, context)
    assert seg["segment"] == segment
    assert seg["metrics"]["sharpe"]["status"] == "COMPLETED"


def test_A10_oos_cannot_influence_research():
    """OOS 不得进入研究相位 —— **行为断言**（Phase 1.5 重写）。

    改写理由（审计 CG-1）：旧版本由「函数会抛异常 + 源码含字符串 ``load_close``」
    两条**文本/局部**断言构成，**全部通过**，而真实 OOS 读取路径全程无门控
    （见 ``reports/evaluation-engine-phase1-final-audit.md`` §10.2b）。
    它不携带任何关于**真实保护力**的信息，且会被无害改写击穿。

    现在断言的是**真实数据路径的行为**：``utils.slice_range`` 是唯一时间过滤入口，
    它必须按相位放行/拒绝。这才是「OOS 不能影响研究」的可执行含义。
    """
    from quantlab import access, utils
    from quantlab.evaluation import RESEARCH_PHASE, governance

    # (0) 声明式门仍然存在（保留，但不再是唯一证据）
    with pytest.raises(governance.OOSAccessDenied):
        governance.assert_segment_readable("OOS", RESEARCH_PHASE)

    # (1) 真实数据路径：切 OOS 必须被拒
    oos_r = utils.declared_segment_range("OOS")
    is_train_r = utils.declared_segment_range("IS_Train")
    is_val_r = utils.declared_segment_range("IS_Validate")
    idx = pd.date_range(oos_r.start, periods=5, freq="1h", tz="UTC")
    ser = pd.Series(1.0, index=idx)

    with access.research_phase(), pytest.raises(governance.OOSAccessDenied):
        utils.slice_range(ser, oos_r)

    # (1b) 未声明相位同样必须被拒（未声明 ≠ 放行）
    with access.phase_scope(None), pytest.raises(governance.OOSAccessDenied):
        utils.slice_range(ser, oos_r)

    # (2) IS_Train / IS_Validate 在两相位都必须放行
    for rng in (is_train_r, is_val_r):
        s = pd.Series(1.0, index=pd.date_range(rng.start, periods=5, freq="1h", tz="UTC"))
        with access.research_phase():
            assert len(utils.slice_range(s, rng)) == 5
        with access.frozen_evaluation_phase():
            assert len(utils.slice_range(s, rng)) == 5

    # (3) FROZEN_EVALUATION 相必须放行 OOS（且切片真的返回该段的 bar）
    with access.frozen_evaluation_phase():
        assert len(utils.slice_range(ser, oos_r)) == 5

    # (4) 架构不变式（静态检查在此**是恰当的**：它描述的是分层结构，不是行为）：
    #     评估层不得具备取数能力。
    engine_src = _executable_source(PKG / "engine.py")
    for forbidden in ("load_close", "load_raw", "read_parquet", "slice_range", "load_segment"):
        assert forbidden not in engine_src, f"engine 不应具备取数能力: {forbidden}"


def _executable_source(path) -> str:
    """去除注释与字符串字面量后的源码。

    用途：断言某个**记号**不出现在可执行代码里。直接对全文做子串匹配会把
    docstring 中「**不得**使用 365.25」这类**禁令说明**误判为违规 —— 那是
    文档在禁止该值，恰恰说明它没被使用。
    """
    import io
    import tokenize

    skip = {tokenize.COMMENT, tokenize.STRING}
    for _n in ("FSTRING_MIDDLE",):
        _t = getattr(tokenize, _n, None)
        if _t is not None:
            skip.add(_t)

    src = path.read_text(encoding="utf-8")
    out: list[str] = []
    try:
        for tok in tokenize.generate_tokens(io.StringIO(src).readline):
            if tok.type in skip:
                continue
            out.append(tok.string)
    except (tokenize.TokenError, IndentationError):
        return src
    return " ".join(out)


def test_A11_annualization_is_explicitly_365_days():
    from quantlab.evaluation import YEAR_DAYS, resolve_annualization
    from quantlab.evaluation.contracts import MetricStatus  # noqa: F401

    assert YEAR_DAYS == 365
    assert resolve_annualization("1D").factor == 365.0
    src = (PKG / "contracts.py").read_text(encoding="utf-8")
    assert "YEAR_DAYS: int = 365" in src
    # 只在**可执行代码**中禁止 365.25；docstring/注释中的禁令说明不算违规。
    assert "365.25" not in _executable_source(PKG / "contracts.py")
    assert "365.25" not in _executable_source(PKG / "metrics.py")


def test_A12_sortino_mar_zero_and_unratified(base_input):
    from quantlab.evaluation import DEFAULT_SORTINO_MAR, SORTINO_MAR_STATUS, metrics, resolve_annualization

    assert DEFAULT_SORTINO_MAR == 0.0
    assert SORTINO_MAR_STATUS == "UNRATIFIED"
    r = pd.Series([0.001, -0.002, 0.003, -0.001, 0.002], index=base_input.equity.index[:5])
    eq = pd.Series(np.cumprod(1 + r) * 10000.0, index=r.index)
    from dataclasses import replace

    inp = replace(base_input, equity=eq, returns=r)
    m = metrics.sortino(inp, resolve_annualization("1h"))
    assert m["target_mar"] == 0.0
    assert m["target_mar_status"] == "UNRATIFIED"
    assert m["ratification"] == "UNRATIFIED"
    assert m["value"] is not None  # WARNING 保留数值


def test_A13_turnover_remains_unratified(base_input):
    from dataclasses import replace

    from quantlab.evaluation import metrics

    tr = pd.DataFrame({
        "Size": [1.0], "Avg Entry Price": [100.0], "Avg Exit Price": [101.0],
        "PnL": [5.0], "Status": ["Closed"],
    })
    m = metrics.turnover(replace(base_input, trades=tr))
    assert m["turnover_status"] == "UNRATIFIED"
    assert m["ratification"] == "UNRATIFIED"


def test_A14_A15_code_version_is_content_addressed_and_scoped():
    from quantlab import versioning

    m = versioning.code_version_manifest()
    assert len(m["code_version"]) == 64
    assert m["code_version_algorithm"].startswith("quantlab-code-version")
    assert m["n_scope_files"] == len(m["scope_files"])
    assert m["scope_exclude"]
    assert "reports/" in m["scope_excluded_roots"]
    # 明确文档化了排除项
    for r in ("reports/", "logs/", "cache/", "experiments/", "data/"):
        assert r in m["scope_excluded_roots"]


@pytest.mark.parametrize("rel", ["results.tsv"])
def test_A16_A17_historical_ledger_unchanged(rel):
    base = json.loads(
        (ROOT / "reports" / "evaluation" / "phase1_baseline.json").read_text(encoding="utf-8")
    )
    import hashlib

    h = hashlib.sha256((ROOT / rel).read_bytes()).hexdigest()
    assert h == base[rel]["sha256"]


def test_A18_svgresults_tsv_does_not_exist():
    """授权 §8 要求 svgresults.tsv 不变 —— 事实上它在本仓库**不存在**。

    这是需要上报的事实，不是可以默认忽略的项。
    """
    hits = [p for p in ROOT.rglob("*svgresults*") if ".venv" not in p.parts]
    assert hits == [], f"意外发现 svgresults 文件: {hits}"
    # phase1_baseline.json 已记录其缺失状态
    base = json.loads(
        (ROOT / "reports" / "evaluation" / "phase1_baseline.json").read_text(encoding="utf-8")
    )
    assert base["svgresults.tsv"].get("missing") is True


def test_A19_configs_unchanged():
    """Phase 1 基线里的三份配置**默认**冻结 —— 除非被后续期清单**显式授权**改动。

    P13（横截面基础设施轮）**授权**改动了 ``configs/split_config.yaml``
    （``data_source.pairs`` 列表化 + 新增 ``universe_ref``），因此对该文件
    改为「必须等于 P13 清单声明的 sha256_after」，其余两份仍走严格字节断言。
    """
    base = json.loads(
        (ROOT / "reports" / "evaluation" / "phase1_baseline.json").read_text(encoding="utf-8")
    )
    import hashlib

    # P13 授权改动（见 reports/phase2-p13-changed-files.json 的 changed 区块）
    p13 = {}
    p13_path = ROOT / "reports" / "phase2-p13-changed-files.json"
    if p13_path.is_file():
        p13 = json.loads(p13_path.read_text(encoding="utf-8")).get("changed", {})

    for rel in ("configs/split_config.yaml", "configs/wf_config.yaml", "configs/search_space.yaml"):
        h = hashlib.sha256((ROOT / rel).read_bytes()).hexdigest()
        authorized = p13.get(rel)
        if authorized is not None and authorized.get("changed") is not False:
            assert h == authorized["sha256_after"], (
                f"{rel} 被 P13 授权改动，但当前哈希 != 清单声明的 sha256_after"
            )
        else:
            assert h == base[rel]["sha256"], f"{rel} 被修改"


def test_A20_strategy_code_unchanged():
    """策略代码（freqtrade 侧 + 本项目信号构造）未变。"""
    base = json.loads(
        (ROOT / "reports" / "evaluation" / "phase1_baseline.json").read_text(encoding="utf-8")
    )
    import hashlib

    # walk_forward.py 的 build_signals / sma 未变 —— 用行为断言
    import importlib.util

    spec = importlib.util.spec_from_file_location("_wf_acc", SCRIPTS / "walk_forward.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    idx = pd.date_range("2024-01-01", periods=100, freq="1h", tz="UTC")
    close = pd.Series(np.linspace(100.0, 130.0, 100), index=idx)
    assert mod.sma(close, 12).iloc[-1] == close.rolling(12).mean().iloc[-1]
    e, x = mod.build_signals(close, 12, 26)
    assert e.dtype == bool and x.dtype == bool
    # freqtrade 策略文件未在本次改动范围
    strat = ROOT / "freqtrade" / "user_data" / "strategies" / "DoubleMAStrategy.py"
    if strat.is_file():
        txt = strat.read_text(encoding="utf-8")
        assert "FAST_PERIOD = 12" in txt and "SLOW_PERIOD = 26" in txt


def test_A21_wfo_successful_path_numerically_unchanged():
    p = ROOT / "reports" / "evaluation" / "regression" / "ab_regression_result.json"
    if not p.is_file():
        pytest.skip("未执行 A/B 回归")
    res = json.loads(p.read_text(encoding="utf-8"))
    assert res["verdict"] == "PASS"
    for r in res["results"]:
        if r["artifact"].endswith(".json"):
            assert r["json_differences"] == []


def test_A22_existing_boundary_checks_unchanged():
    import subprocess
    import sys

    p = subprocess.run(
        [sys.executable, str(SCRIPTS / "verify_isolation.py")],
        cwd=str(ROOT), capture_output=True, text=True,
    )
    assert p.returncode == 0
    assert "FAIL" not in (p.stdout + p.stderr)


def test_A23_A25_all_test_tiers_exist_and_are_runnable():
    for tier in ("unit", "integration", "acceptance"):
        assert (ROOT / "tests" / tier).is_dir(), f"缺少 tests/{tier}"
    assert (ROOT / "pytest.ini").is_file()
    # 至少 20 个测试用例
    n = 0
    for f in (ROOT / "tests").rglob("test_*.py"):
        n += len(re.findall(r"^def test_", f.read_text(encoding="utf-8"), re.M))
    assert n >= 20, f"测试数量偏少: {n}"
    files = sorted(p.name for p in (ROOT / "tests").rglob("test_*.py"))
    assert len(files) >= 5


def test_A26_data_hashes_unchanged():
    """``manifest.json`` 冻结校验 —— **自 P14 起为语义级**（协议 §21bis）。

    P13-D1 资产损失：该文件 Phase-1 原始字节因 `build_manifest.py --universe`
    的原地覆盖而**永久丢失**（协议 §21bis 独立登记）。字节级端点**已不存在**，
    因此对该文件的冻结校验**正式降级为语义级**：

      * 主断言：``data_version`` == 归档值（语义不变，任何数据漂移仍被抓住）；
      * 辅助断言：字节**确实不等于**基线（证明「损失」是真的，登记属实）。

    其余 Phase-1 基线数据哈希仍走**严格字节断言**（本测试只对 manifest.json
    降级，不外溢到别的文件）。
    """
    base = json.loads(
        (ROOT / "reports" / "evaluation" / "phase1_baseline.json").read_text(encoding="utf-8")
    )
    import hashlib

    rel = "data/manifests/manifest.json"
    h = hashlib.sha256((ROOT / rel).read_bytes()).hexdigest()

    # —— 语义级（§21bis）：data_version 必须等于归档值 ——
    dv_archived = "c20c4abc4836f705f6cc0a1fb9e9c4ca0cbaf687a4098218cbcf26bd289ee16b"
    dv = json.loads((ROOT / rel).read_text(encoding="utf-8")).get("data_version")
    assert dv == dv_archived, (
        f"manifest.json 的 data_version 语义被污染：{dv!r} != 归档值 {dv_archived!r}"
    )
    # —— 字节确实不同于基线（P13-D1 损失是真实的，登记属实）——
    assert h != base[rel]["sha256"], (
        "§21bis 声称 Phase-1 原始字节已丢失（字节级降级），但当前字节与基线一致 —— "
        "降级登记不实"
    )


def test_A26b_other_data_hashes_still_strict():
    """除 manifest.json 外，Phase-1 基线里的其它文件仍走**严格字节断言**。

    防止「§21bis 的语义级降级」被**泛化滥用**到所有数据资产。

    **例外（不得与 §21bis 混为一谈）**：被任一期 phase 清单**显式授权改动**的文件，
    其当前字节**理应**不同于 Phase-1 基线 —— 这是「被登记的正常演进」，
    不是「§21bis 式的字节丢失」。对本测试而言必须排除它们，否则会把
    契约内的合法改动误报成「降级泛化」。降级（§21bis）与授权改动（§17）
    是**两件不同的事**，本测试只断言后者之外的部分仍严格。
    """
    base = json.loads(
        (ROOT / "reports" / "evaluation" / "phase1_baseline.json").read_text(encoding="utf-8")
    )
    import hashlib

    # 需要排除的两类：
    #   (a) §21bis 明确降级为语义级的文件（本测试不管它，由 A26 专测语义）；
    #   (b) 被任一期 phase 清单授权改动的文件（正常演进，非降级泛化）。
    exempt = {"data/manifests/manifest.json", "svgresults.tsv", "results.tsv"}
    authorized: set[str] = set()
    for fname in (
        "evaluation/phase15_changed_files.json",
        "phase2-p4-changed-files.json",
        "phase2-p5-changed-files.json",
        "phase2-p6-changed-files.json",
        "phase2-p7-changed-files.json",
        "phase2-p8-changed-files.json",
        "phase2-p9-changed-files.json",
        "phase2-p10-changed-files.json",
        "phase2-p11-changed-files.json",
        "phase2-p12-changed-files.json",
        "phase2-p13-changed-files.json",
        "phase2-p14-changed-files.json",
    ):
        q = ROOT / "reports" / fname
        if q.is_file():
            authorized |= set(json.loads(q.read_text(encoding="utf-8")).get("changed", {}) or {})
            authorized |= set(json.loads(q.read_text(encoding="utf-8")).get("added", {}) or {})

    checked = 0
    for rel, meta in base.items():
        if rel in exempt or rel in authorized:
            continue
        if not isinstance(meta, dict) or meta.get("missing"):
            continue
        p = ROOT / rel
        if not p.is_file():
            continue
        h = hashlib.sha256(p.read_bytes()).hexdigest()
        assert h == meta["sha256"], f"{rel} 字节漂移（§21bis 降级不得泛化到本文件）"
        checked += 1
    assert checked >= 1, "没有可校验的 Phase-1 数据资产？基线可能损坏"


def test_A27_data_version_unchanged():
    dv = json.loads((ROOT / "data/manifests/manifest.json").read_text(encoding="utf-8"))[
        "data_version"
    ]
    assert dv == "c20c4abc4836f705f6cc0a1fb9e9c4ca0cbaf687a4098218cbcf26bd289ee16b"


def test_no_phase2_features_were_implemented():
    """授权 §11：Phase 2 项不得被实现（连部分实现也不行）。

    修订登记（2026-09-23）：《Phase 2 DSR Prerequisite Authorization》显式授权
    **自研 DSR** 作为 ``DSR_PREREQUISITE`` ⇒ ``dsr`` 从禁止文件名清单移除
    （产出 ``evaluation/dsr.py``）。

    修订登记（2026-10-04）：任务书 ``reports/phase2-p5-monte-carlo-order.md``
    显式授权 **Monte Carlo 基础设施**（稳健性诊断；不是 trial、不写台账、
    不碰 OOS、不设通过门槛）⇒ ``monte_carlo`` 从禁止文件名清单移除
    （产出 ``evaluation/monte_carlo.py``）；其余组件（参数稳定性 / Regime /
    Stress / Concentration / Risk of Ruin）**仍然禁止**。

    import 检查同步改为 **AST 扫描**：子串扫描会被 docstring 中的禁令陈述
    （如 dsr.py 的「不 import deflated_sharpe」）误判 —— Phase 1.5 教训
    （「静态断言源码不含 X 必须剥离 docstring/注释」）的再次验证。
    """
    for f in ("parameter_stability", "deflated_sharpe",
              "regime", "stress", "concentration", "risk_of_ruin"):
        hits = list(PKG.glob(f"*{f}*.py"))
        assert hits == [], f"发现 Phase 2 模块 {hits}"

    import ast

    for p in PKG.glob("*.py"):
        tree = ast.parse(p.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            mods: list[str] = []
            if isinstance(node, ast.Import):
                mods = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                mods = [node.module or ""]
            for m in mods:
                assert "deflated_sharpe" not in m, (p, m)
                assert "statsmodels" not in m, (p, m)


def test_walk_forward_changes_are_confined_to_failure_path():
    """静态核对：改动只涉及失败路径 + 纯附加字段（授权 §15）。"""
    src = (SCRIPTS / "walk_forward.py").read_text(encoding="utf-8")
    # 自检函数（_selftest_*）内部 deliberately 构造 NaN 输入来验证「NaN 不参与排序」，
    # 那是**测试夹具**而非生产赋值。断言必须只针对生产代码段，否则自检夹具会假阳性。
    prod = src.split("def _selftest_ranking")[0]
    assert "def _selftest_ranking" in src, "自检函数缺失，说明文件结构变了；请复核本断言"
    # 生产代码不得再出现任何 float("nan") 赋值
    assert 'float("nan")' not in prod, "失败路径仍有 NaN 赋值"
    # 允许出现的 NaN *判断*（只读比较）
    assert "np.isnan(" in prod
    # 失败路径改为返回 None + 显式状态
    assert "METRIC_STATUS_FAILED" in prod
    assert "metric_status_of" in prod
    # 排序逻辑未变
    assert 'DEFAULT_RANK_FIELDS: tuple[str, ...] = ("sharpe", "total_return", "max_drawdown")' in src
    # 边界策略默认值未变
    assert 'DEFAULT_BOUNDARY_POLICY' in src
