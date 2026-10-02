"""Q5 —— 「静默 NaN」契约：失败必须显式，且不得被写盘。

授权 §15 / 用户裁定 Q5 的硬约束
--------------------------------
1. 任何指标失败**不得** ``float("nan")`` 之后静默写入正式结果；
   必须 ``value = null`` + ``status`` + ``reason``。
2. 正式结果 JSON 必须 ``allow_nan=False``。
3. **成功路径数值逐位兼容**；只有失败路径允许行为改变。

本文件覆盖三类证据：
  A. 静态：生产代码里不存在 NaN 字面量构造；正式 JSON 走 ``write_json_strict``。
  B. 单元：``_finite_values`` 过滤 + **计数**（不许静默）；``write_json_strict`` fail-closed。
  C. 行为：真实 ``--smoke`` 运行的正式 JSON 里没有任何 NaN 令牌（用
     ``parse_constant`` 严格解析，而不是靠字符串搜索）。
"""

from __future__ import annotations

import ast
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"
PKG = SCRIPTS / "quantlab"


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def wf():
    return _load(SCRIPTS / "walk_forward.py", "_wf_q5")


@pytest.fixture(scope="module")
def utils_mod():
    sys.path.insert(0, str(SCRIPTS))
    import quantlab.utils as u

    return u


# ======================================================================
# A) 静态：生产代码不得构造 NaN
# ======================================================================


def _production_functions(tree: ast.Module, path: Path):
    """产出 (函数名, 函数节点)；跳过 ``_selftest_*`` 自检夹具。

    自检夹具**故意**构造 NaN 来验证「NaN 在排序中排最后」，它不是生产代码，
    也不是指标失败。按项目既有纪律：静态扫描只扫生产段。
    """
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name.startswith("_selftest_"):
                continue
            yield node.name, node


def _nan_constructors_in(path: Path) -> list[tuple[str, str, int]]:
    """返回 [(func_name, 形式, lineno)] —— 生产函数里构造 NaN 的位置。"""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    skip: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith(
            "_selftest_"
        ):
            for sub in ast.walk(node):
                skip.add(id(sub))

    hits: list[tuple[str, str, int]] = []
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if fn.name.startswith("_selftest_"):
            continue
        for node in ast.walk(fn):
            # float("nan") / float('nan')
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "float"
                and len(node.args) == 1
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
                and node.args[0].value.strip().lower() in {"nan", "+nan", "-nan"}
            ):
                hits.append((fn.name, 'float("nan")', node.lineno))
            # np.nan / numpy.nan 作为**值**（非方法调用）
            if isinstance(node, ast.Attribute) and node.attr == "nan":
                base = node.value
                if isinstance(base, ast.Name) and base.id in {"np", "numpy"}:
                    hits.append((fn.name, f"{base.id}.nan", node.lineno))
    return hits


def test_A_no_nan_literal_in_production_scripts():
    """``scripts/`` 生产代码里不得出现 NaN 字面量构造。"""
    offenders: list[str] = []
    for p in sorted(SCRIPTS.rglob("*.py")):
        if "__pycache__" in p.parts:
            continue
        for fn_name, form, lineno in _nan_constructors_in(p):
            offenders.append(f"{p.relative_to(ROOT)}:{lineno} 在 {fn_name}() 里用 {form}")
    assert not offenders, "生产代码构造 NaN（违反 Q5）：\n" + "\n".join(offenders)


def test_B_formal_result_json_uses_strict_writer():
    """正式结果 JSON 必须经 ``write_json_strict``（allow_nan=False）。"""
    src = (SCRIPTS / "walk_forward.py").read_text(encoding="utf-8")
    assert "utils.write_json_strict(" in src, "正式结果未使用严格写出"
    # 不得再对正式结果调用非严格写出
    tree = ast.parse(src)
    bad: list[int] = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "write_json"
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "utils"
        ):
            bad.append(node.lineno)
    assert not bad, f"仍在使用非严格 utils.write_json（行 {bad}）"


# ======================================================================
# B) 单元：过滤要「计数」而不是「静默」
# ======================================================================


def test_C_finite_values_filters_and_counts(wf):
    fin, excluded = wf._finite_values([1.0, None, float("nan"), 3.0, float("inf"), "x"])
    assert fin == [1.0, 3.0]
    assert excluded == 4, "被排除的数量必须被报告，而不是静默丢弃"


def test_D_finite_values_bitwise_compatible_with_nanmean(wf):
    """成功路径证明：全有限输入下，新聚合与旧 nan* 聚合**逐位相同**。"""
    rng = np.random.default_rng(20260923)
    for n in (1, 2, 3, 5, 8, 13, 25, 64, 129, 257):
        x = rng.normal(size=n) * 3.7
        fin, excluded = wf._finite_values(list(x))
        assert excluded == 0
        for new, old in (
            (float(np.mean(fin)), float(np.nanmean(x))),
            (float(np.median(fin)), float(np.nanmedian(x))),
            (float(np.min(fin)), float(np.nanmin(x))),
            (float(np.max(fin)), float(np.nanmax(x))),
        ):
            assert np.float64(new).tobytes() == np.float64(old).tobytes(), (
                f"n={n} 聚合值不再逐位兼容：{new!r} vs {old!r}"
            )


def test_E_strict_writer_is_fail_closed(tmp_path, utils_mod):
    """``write_json_strict`` 遇 NaN 必须**炸掉且不落盘**；``write_json`` 保持旧行为。"""
    p_strict = tmp_path / "strict.json"
    with pytest.raises(utils_mod.NonFiniteJSONError):
        utils_mod.write_json_strict(p_strict, {"sharpe": float("nan")})
    assert not p_strict.exists(), "fail-closed：异常路径不得留下文件"

    p_loose = tmp_path / "loose.json"
    utils_mod.write_json(p_loose, {"sharpe": float("nan")})  # 旧行为，允许
    assert p_loose.exists()


def test_F_validate_input_has_no_nan_sentinel():
    """NR-8：``validate_input`` 不得再用 NaN 作控制流哨兵，且不得重复报错。"""
    sys.path.insert(0, str(SCRIPTS))
    from quantlab.evaluation import contracts

    class _Bad:
        starting_capital = "not-a-number"
        segment = "IS_Train"
        equity = None
        returns = None

    errs = contracts.validate_input(_Bad())  # type: ignore[arg-type]
    sc_errs = [e for e in errs if "MISSING_STARTING_CAPITAL" in e]
    assert len(sc_errs) == 1, f"非数值起始资金应恰好报 1 次错，实际 {sc_errs}"

    src = Path(contracts.__file__).read_text(encoding="utf-8")
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "validate_input":
            for sub in ast.walk(node):
                if isinstance(sub, ast.Constant) and sub.value == "nan":
                    raise AssertionError("validate_input 里仍有 \"nan\" 字面量哨兵")


# ======================================================================
# C) 行为：真实运行的正式 JSON 里零 NaN 令牌
# ======================================================================


def _no_constant(name: str):
    raise AssertionError(f"正式 JSON 出现非有限令牌 {name!r}（违反 allow_nan=False）")


@pytest.mark.parametrize("method", ["rolling", "expanding"])
def test_G_smoke_formal_json_has_zero_nan_tokens(tmp_path, method):
    outdir = tmp_path / "out"
    cmd = [
        sys.executable,
        str(SCRIPTS / "walk_forward.py"),
        "--smoke",
        "--method",
        method,
        "--outdir",
        str(outdir),
        "--no-trial-ledger",
    ]
    r = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True)
    assert r.returncode == 0, (r.stdout[-2000:], r.stderr[-2000:])

    jp = outdir / f"walk_forward_{method}.json"
    assert jp.is_file()
    text = jp.read_text(encoding="utf-8")

    # 1) 严格解析：任何 NaN / Infinity 都会触发 parse_constant
    payload = json.loads(text, parse_constant=_no_constant)
    # 2) 文本层再确认没有 Python json 的非有限令牌写法
    for tok in (": NaN", ": Infinity", ": -Infinity", ":NaN", ":[NaN"):
        assert tok not in text, f"正式 JSON 含非有限令牌 {tok!r}"

    # 3) 失败的窗口必须用 null + status，而不是 NaN
    for w in payload.get("windows", []):
        for key in ("wfe",):
            v = w.get(key)
            assert v is None or np.isfinite(float(v)), f"{w.get('window_id')} {key}={v!r}"
        for mk in ("is_metrics", "oos_metrics"):
            m = w.get(mk)
            if not isinstance(m, dict):
                continue
            for num_key in ("sharpe", "total_return", "max_drawdown", "win_rate"):
                if num_key in m:
                    v = m[num_key]
                    assert v is None or np.isfinite(float(v)), f"{mk}.{num_key}={v!r}"


def test_H_q5_success_path_compat_evidence_is_pass():
    """Q5 的成功路径兼容性证据必须存在且为 PASS（防止证据腐烂）。

    证据由 ``reports/evaluation/regression/refresh_q5_compat.py`` 生成：
    pre（改动前快照）vs post（当前代码）逐叶子路径比 float64 位模式。
    """
    p = ROOT / "reports" / "evaluation" / "regression" / "q5" / "q5_success_path_compat.json"
    assert p.is_file(), f"缺少 Q5 兼容性证据：{p}"
    ev = json.loads(p.read_text(encoding="utf-8"))
    assert ev["verdict"] == "PASS", f"Q5 成功路径兼容性证据非 PASS：{ev['verdict']}"
    assert ev["csv_all_byte_identical"] is True
    assert ev["json_all_leaf_values_identical_except_timestamps"] is True
    for item in ev["json"]:
        assert item["added_keys"] == [], f"{item['file']} 多出了键"
        assert item["removed_keys"] == [], f"{item['file']} 丢了键"
        assert item["value_changes_excluding_timestamps"] == 0
