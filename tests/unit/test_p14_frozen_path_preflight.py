"""P14 单元测试：写入前防护（frozen-path preflight，协议 §21ter）。

本轮（2026-09-26）由 **P13-D1 资产损失事件**确立通用写入前防护义务：
任何写入类脚本在**写盘之前**必须检查目标路径是否命中已登记冻结/受保护
路径；命中即 `FrozenPathWriteError`（fail-closed）。

**关键：本文件不拿真实 locked OOS 文件做测试对象** —— 用模拟的冻结路径
（``extra_frozen`` 注入 + tmp_path），避免测试本身触碰受保护资产。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from quantlab import frozen_preflight as fp

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]


# ======================================================================
# 1) 核心门语义
# ======================================================================


def test_non_frozen_path_is_always_writable_regardless_of_intent(tmp_path):
    """**未命中**冻结清单的路径 ⇒ 无论 intent 都放行。

    这是核心不变式：否则「写新文件 / 写仓库外输出目录」的正常行为会被误伤。
    """
    target = tmp_path / "brand_new_output.json"
    for intent in ("MUST_BE_FROZEN", "AUTHORIZED_CURRENT_ROUND", "REGENERABLE"):
        got = fp.assert_writable(target, intent=intent, extra_frozen=["some/other/path"])
        assert got is not None
    assert not target.exists(), "assert_writable 必须是纯判定，不得产生副作用"


def test_frozen_path_rejected_before_write_with_mock(tmp_path):
    """**命中**冻结清单 ⇒ 默认 intent（MUST_BE_FROZEN）必须**写入前**拒绝。

    用模拟冻结路径（``root=tmp_path`` + extra_frozen 相对路径），
    不碰任何真实受保护文件。
    """
    target = tmp_path / "mock_frozen_artifact.json"
    guard = "mock_frozen_artifact.json"  # 相对 tmp_path 根
    with pytest.raises(fp.FrozenPathWriteError) as ei:
        fp.assert_writable(target, root=tmp_path, extra_frozen=[guard])
    msg = str(ei.value)
    assert "§21ter" in msg or "冻结" in msg
    assert not target.exists(), "拒绝必须发生在写盘之前 —— 文件不得被创建"


def test_frozen_path_authorized_but_unregistered_is_still_rejected(tmp_path):
    """声称 AUTHORIZED 但**当前轮清单未登记** ⇒ 仍拒（可声明的状态不是状态）。"""
    target = tmp_path / "mock2.json"
    guard = "mock2.json"
    with pytest.raises(fp.FrozenPathWriteError):
        fp.assert_writable(
            target,
            intent="AUTHORIZED_CURRENT_ROUND",
            root=tmp_path,
            extra_frozen=[guard],
        )
    assert not target.exists()


def test_frozen_path_authorized_and_registered_is_allowed(tmp_path, monkeypatch):
    """若**当前轮清单**登记了该路径 ⇒ 放行。

    用临时 repo 根 + 临时「当前轮清单」注入，完全不碰真实 reports/。
    """
    # **必须显式钉死当前轮清单**：本测试构造的是**模拟仓库**（root=tmp_path），
    # 其「当前轮」清单只能是该模拟仓库自己的 ``phase2-p14-changed-files.json``。
    # 生产环境里 ``current_round_manifest()`` 会**自动发现真实仓库中最新一期**
    # （Step 2 起：P18），那会指向 tmp_path 里**不存在**的清单 ⇒ 谓词退化为
    # 「永不授权」而误判。此前本测试依赖 ``_DEFAULT_CURRENT_ROUND_MANIFEST``
    # 被硬编码为 P15（在 tmp_path 里同样不存在 ⇒ 恰好走到 fail-closed 分支而
    # 「通过」）—— 那是**依赖一个陈旧常量**的假通过。Step 2 把该常量改成自动
    # 发现后暴露出来，故这里改为**显式注入**，让测试意图（「本临时仓库的当前轮
    # 登记了就放行」）不依赖任何全局默认值。
    monkeypatch.setenv("QUANT_CURRENT_ROUND_MANIFEST", "phase2-p14-changed-files.json")

    fake_root = tmp_path / "fake_repo"
    (fake_root / "reports").mkdir(parents=True)
    rel = "data/manifests/some_frozen.json"
    manifest = {
        "changed": {
            rel: {
                "sha256_before": "a" * 64,
                "sha256_after": "b" * 64,
                "changed": True,
                "reason": "mock authorized change",
            }
        }
    }
    (fake_root / "reports" / "phase2-p14-changed-files.json").write_text(
        json.dumps(manifest), encoding="utf-8"
    )
    target = fake_root / rel
    got = fp.assert_writable(
        target, intent="AUTHORIZED_CURRENT_ROUND", root=fake_root
    )
    assert got == target


def test_current_round_manifest_is_configurable(monkeypatch):
    monkeypatch.setenv("QUANT_CURRENT_ROUND_MANIFEST", "phase2-p99-changed-files.json")
    assert fp.current_round_manifest() == "phase2-p99-changed-files.json"


def test_historical_round_does_not_authorize_current_round(tmp_path):
    """**关键安全性质**：历史轮的登记**不构成**对当前轮写入的授权。

    否则任何曾被改动过的路径都会永久失去冻结保护（P13-D1 的教训）。
    """
    fake_root = tmp_path / "fake_repo2"
    (fake_root / "reports").mkdir(parents=True)
    rel = "data/manifests/frozen_thing.json"
    # P13 登记过（历史轮），但「当前轮」清单不存在
    (fake_root / "reports" / "phase2-p13-changed-files.json").write_text(
        json.dumps({"changed": {rel: {"changed": True, "reason": "historical"}}}),
        encoding="utf-8",
    )
    with pytest.raises(fp.FrozenPathWriteError):
        fp.assert_writable(
            fake_root / rel, intent="AUTHORIZED_CURRENT_ROUND", root=fake_root
        )


# ======================================================================
# 2) 冻结路径集合的构成
# ======================================================================


def test_frozen_set_includes_phase_manifest_paths():
    """冻结集必须包含各期 phase 清单登记过的路径。"""
    frozen = fp.collect_frozen_paths(ROOT)
    assert "data/manifests/manifest.json" in frozen
    # phase1 基线里的路径（如 splits 配置）
    assert any(p.startswith("configs/") for p in frozen)
    # 至少覆盖多期
    srcs = fp.phase_manifest_paths(ROOT)
    assert len(srcs) >= 5, f"phase 清单来源过少：{sorted(srcs)}"


def test_frozen_set_includes_locked_oos_paths():
    """locked TRUE_OOS 相关路径必须在冻结集中（协议 §14）。"""
    frozen = fp.collect_frozen_paths(ROOT)
    oos = fp.locked_oos_paths(ROOT)
    assert oos <= frozen
    assert fp.is_frozen("data/processed/OOS", root=ROOT)
    assert fp.is_frozen("data/processed/OOS/segment_manifest.json", root=ROOT)


def test_raw_data_is_not_frozen():
    """RAW parquet 是 download_data.py 的**独占写入**领域 ⇒ 不冻结。"""
    assert not fp.is_frozen(
        "data/raw/binance/futures/BTC_USDT_USDT-1h-futures.parquet", root=ROOT
    )


def test_directory_prefix_protection():
    """目录前缀保护：``data/processed/OOS`` 下的任意文件都必须命中。"""
    assert fp.is_frozen("data/processed/OOS/anything/at/all.json", root=ROOT)


# ======================================================================
# 3) 受门保护的写入原语
# ======================================================================


def test_guarded_write_text_rejects_frozen_before_creating_file(tmp_path):
    target = tmp_path / "guarded_frozen.txt"
    guard = "guarded_frozen.txt"
    with pytest.raises(fp.FrozenPathWriteError):
        fp.guarded_write_text(target, "hello", root=tmp_path, extra_frozen=[guard])
    assert not target.exists(), "写盘前拒绝 —— 文件必须完全未创建"


def test_guarded_write_text_allows_normal_path(tmp_path):
    target = tmp_path / "ok_normal.txt"
    out = fp.guarded_write_text(
        target, "hello", root=tmp_path, extra_frozen=["somewhere_else.txt"]
    )
    assert out.read_text(encoding="utf-8") == "hello"


def test_guarded_write_json_rejects_frozen(tmp_path):
    target = tmp_path / "guarded.json"
    guard = "guarded.json"
    with pytest.raises(fp.FrozenPathWriteError):
        fp.guarded_write_json(target, {"a": 1}, root=tmp_path, extra_frozen=[guard])
    assert not target.exists()


# ======================================================================
# 4) 与 utils.write_json / write_json_strict 的接线
# ======================================================================


def test_utils_write_json_blocks_frozen_path_by_default(tmp_path, monkeypatch):
    """``utils.write_json`` 默认开启 preflight：命中冻结即拒。"""
    import sys

    sys.path.insert(0, str(ROOT / "scripts"))
    from quantlab import utils

    target = tmp_path / "utils_frozen.json"
    # 注入一个 tmp 路径为「冻结」—— 通过 monkeypatch 冻结集来源。
    monkeypatch.setattr(
        fp, "collect_frozen_paths", lambda *a, **k: {fp._rel(ROOT, target)}
    )
    with pytest.raises(fp.FrozenPathWriteError):
        utils.write_json(target, {"x": 1})
    assert not target.exists()


def test_utils_write_json_still_writes_normal_path(tmp_path):
    """``utils.write_json`` 对未冻结路径行为**逐位不变**（不误伤）。"""
    import sys

    sys.path.insert(0, str(ROOT / "scripts"))
    from quantlab import utils

    target = tmp_path / "normal_utils.json"
    p = utils.write_json(target, {"x": 1})
    assert json.loads(p.read_text(encoding="utf-8")) == {"x": 1}


def test_utils_write_json_preflight_can_be_disabled_for_authorized_write(tmp_path):
    """显式 ``preflight=False`` 允许调用方在**自行完成门检查后**写入。"""
    import sys

    sys.path.insert(0, str(ROOT / "scripts"))
    from quantlab import utils

    target = tmp_path / "authorized_by_caller.json"
    p = utils.write_json(target, {"y": 2}, preflight=False)
    assert json.loads(p.read_text(encoding="utf-8")) == {"y": 2}


# ======================================================================
# 5) 构建脚本必须接入前置检查（静态断言）
# ======================================================================


_WRITE_SCRIPTS = [
    "scripts/build_manifest.py",
    "scripts/audit_data.py",
    "scripts/download_data.py",
    "scripts/resolve_universe.py",
    "scripts/build_segment_manifests.py",
    "scripts/walk_forward.py",
    "scripts/recompute_p11d1_metrics.py",
    "scripts/run_dsr_wiring.py",
    "scripts/run_ma_crossover_first_pass.py",
    "scripts/run_mean_reversion_second_pass.py",
    "scripts/smoke_vbt_backtest.py",
    "scripts/run_freqtrade_smoke.py",
]


@pytest.mark.parametrize("rel", _WRITE_SCRIPTS)
def test_write_scripts_reference_the_preflight(rel):
    """每个写入类脚本都必须**实际引用** frozen-preflight（协议 §21ter 义务）。

    允许两种接入方式：
      (a) 直接调用 ``frozen_preflight`` / ``assert_writable``；或
      (b) 只经 ``utils.write_json`` / ``utils.write_json_strict`` —— 它们默认
          已内置 preflight。
    """
    txt = (ROOT / rel).read_text(encoding="utf-8")
    code = _strip_docstrings(txt)
    direct = "frozen_preflight" in code or "assert_writable" in code
    via_utils = "utils.write_json" in code or "utils.write_json_strict" in code
    assert direct or via_utils, (
        f"{rel} 未接入写入前防护（§21ter）：既未直接调用 frozen_preflight，"
        f"也未走内置 preflight 的 utils.write_json*"
    )


def test_build_manifest_refuses_frozen_manifest_before_write():
    """**P13-D1 的直接教训**：``build_manifest.py`` 默认目标 manifest.json 被拒。

    静态断言：该脚本必须对输出路径显式执行 assert_writable（而非依赖默认）。
    """
    txt = (ROOT / "scripts/build_manifest.py").read_text(encoding="utf-8")
    code = _strip_docstrings(txt)
    assert "assert_writable" in code, (
        "build_manifest.py 必须在写盘前显式调用 assert_writable —— "
        "这是 P13-D1 事故的直接防护点"
    )
    assert "manifest.json" in code


def _strip_docstrings(src: str) -> str:
    """剥离模块/函数 docstring，避免「文档里提到 X」被误判为「源码使用 X」。

    （项目一贯做法：测「源码不含 X」须先剥离 docstring。）
    """
    import ast

    try:
        tree = ast.parse(src)
    except SyntaxError:  # pragma: no cover
        return src
    lines = src.splitlines()
    drop: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(
            node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
        ):
            body = getattr(node, "body", None)
            if not body:
                continue
            first = body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                if isinstance(first.value.value, str):
                    for ln in range(first.lineno, (first.end_lineno or first.lineno) + 1):
                        drop.add(ln)
    return "\n".join(l for i, l in enumerate(lines, 1) if i not in drop)
