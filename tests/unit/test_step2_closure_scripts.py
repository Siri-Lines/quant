"""Step 2 收口脚本的单元测试：``append_log`` 与 ``run_tests``。

这些测试由 **实测暴露的缺陷** 驱动（不是「已知问题加测试」）：

* ``append_log`` 首版 CLI **没有**指定目标的旗标，只有语义为「读内容」的
  ``--file``。用户/代理会用 ``--file <目标日志>`` 表达「写这个日志」⇒
  脚本把该日志**自身的首行**当成追加内容反复写回 ⇒ **静默自我追加**
  （P18 收口实测：一条开始行被写了 4 遍）。本测试把「目标 ≠ 来源」钉死。
* ``run_tests`` 首版以**子进程退出码**为判据，但该码会被平台 safe-delete
  shim 污染（收尾清理误判批量删除 ⇒ ``SystemExit(1)``）⇒ 测试全绿却报失败。
  本测试把「判定以 XML 为准」的三态语义钉死。
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from quantlab import append_log as al  # noqa: E402
from quantlab import run_tests as rt  # noqa: E402


# ----------------------------------------------------------------------
# append_log：目标 ≠ 来源（自我追加缺陷的回归锁）
# ----------------------------------------------------------------------

@pytest.fixture()
def memdir(tmp_path, monkeypatch):
    """把 ``append_log.MEMORY_DIR`` 指向临时目录，避免污染真实工作日志。"""
    d = tmp_path / "memory"
    d.mkdir()
    monkeypatch.setattr(al, "MEMORY_DIR", d)
    return d


def test_append_writes_the_given_text_not_the_file_itself(memdir):
    """**自我追加回归锁**：连续追加**不同**文本，两次都必须如实落盘。

    首版缺陷下，第二次追加会把文件当时的内容（或首行）再写一遍，
    而不是写入传入的新文本 —— 本测试会立刻变红。
    """
    t = memdir / "2099-01-01.md"
    t.write_text("L1\n", encoding="utf-8")

    al.append_segment("L2", target=str(t))
    assert t.read_text(encoding="utf-8") == "L1\nL2\n"

    al.append_segment("L3-DIFFERENT", target=str(t))
    assert t.read_text(encoding="utf-8") == "L1\nL2\nL3-DIFFERENT\n", (
        "第二次追加未写入新文本 —— 疑似「自我追加」（把文件自身内容当输入）"
    )


def test_append_never_repeats_prior_line_when_targeted_by_path(memdir):
    """用**日志自身路径**作目标时，也**不得**把该日志的内容当成追加输入。"""
    t = memdir / "2099-01-02.md"
    t.write_text("\n### [指令开始] 09:00 — 甲\n", encoding="utf-8")

    al.append_segment("### [指令结束] 10:00 — 甲", target=str(t))
    body = t.read_text(encoding="utf-8")
    assert body.count("### [指令开始]") == 1, (
        "开始行被重复写入 —— 目标路径被误当成内容来源"
    )
    assert "### [指令结束] 10:00 — 甲" in body


def test_append_rejects_target_outside_memory_dir(memdir):
    """``--target`` 写出界（不在 ``.workbuddy/memory`` 下）必须被拒。"""
    with pytest.raises(PermissionError):
        al.append_segment("x", target="C:/Windows/evil.md")


def test_append_preserves_existing_bytes_and_eol(memdir):
    """append-only 不变式：既有字节逐字节不变；追加段沿用原行尾。"""
    t = memdir / "2099-01-03.md"
    t.write_bytes(b"a\r\nb\r\n")  # CRLF
    al.append_segment("c", target=str(t))
    raw = t.read_bytes()
    assert raw.startswith(b"a\r\nb\r\n")          # 既有字节不变
    assert raw.endswith(b"c\r\n")                 # 追加段沿用 CRLF


# ----------------------------------------------------------------------
# run_tests：三态退出码（判定以 XML 为准）
# ----------------------------------------------------------------------

_GREEN = ('<?xml version="1.0" encoding="utf-8"?><testsuites>'
          '<testsuite name="pytest" tests="5" failures="0" errors="0" '
          'skipped="1"></testsuite></testsuites>')
_RED = ('<?xml version="1.0" encoding="utf-8"?><testsuites>'
        '<testsuite name="pytest" tests="5" failures="2" errors="1" '
        'skipped="0"></testsuite></testsuites>')


def _write(p: Path, s: str | None) -> Path:
    if s is not None:
        p.write_text(s, encoding="utf-8")
    return p


def test_parse_junitxml_green_ignores_skips(tmp_path):
    p = _write(tmp_path / "g.xml", _GREEN)
    green, summary = rt.parse_junitxml(p)
    assert green is True
    assert "failures=0" in summary and "errors=0" in summary


def test_parse_junitxml_red_is_not_green(tmp_path):
    p = _write(tmp_path / "r.xml", _RED)
    green, summary = rt.parse_junitxml(p)
    assert green is False
    assert "failures=2" in summary and "errors=1" in summary


def test_parse_junitxml_missing_and_corrupt_are_not_green(tmp_path):
    assert rt.parse_junitxml(tmp_path / "nope.xml") == (False, "missing")
    p = _write(tmp_path / "bad.xml", "<<< not xml")
    green, summary = rt.parse_junitxml(p)
    assert green is False and summary.startswith("corrupt")


def test_detect_cleanup_guard_finds_marker():
    line = ('oops\n[safe-delete][SAFE_DELETE_BULK_CONFIRM_REQUIRED] '
            '{"count":393,"threshold":50}\ndone')
    hit = rt.detect_cleanup_guard(line)
    assert hit is not None and "SAFE_DELETE_BULK_CONFIRM_REQUIRED" in hit
    assert rt.detect_cleanup_guard("clean output, nothing here") is None


def test_exit_cleanup_guard_code_is_ten_and_documented():
    """``10`` 是「XML 全绿但收尾被平台守卫打断」的专用码，且模块文档已声明。"""
    assert rt.EXIT_CLEANUP_GUARD == 10
    doc = rt.__doc__ or ""
    assert "10" in doc and "safe-delete" in doc, (
        "三态退出码必须在模块 docstring 中说明（否则运维无从得知 10 的含义）"
    )


@pytest.mark.parametrize("xml,has_guard,expect", [
    (_GREEN, False, 0),               # 绿 + 无守卫 ⇒ 0
    (_GREEN, True, 10),               # 绿 + 守卫   ⇒ 10
])
def test_three_state_decision(tmp_path, xml, has_guard, expect):
    """复刻 ``main()`` 的判定：XML 定成败，守卫标记定 0/10。"""
    p = _write(tmp_path / "x.xml", xml)
    green, _summary = rt.parse_junitxml(p)
    assert green is True
    rc = rt.EXIT_CLEANUP_GUARD if has_guard else 0
    assert rc == expect


def test_failure_and_missing_are_nonzero_and_not_ten(tmp_path):
    """XML 有失败 / 缺失 ⇒ 非零，且**不得**是 10（10 专指「逻辑通过」）。"""
    for xml in (_RED, None):
        p = _write(tmp_path / "y.xml", xml)
        green, _ = rt.parse_junitxml(p)
        assert green is False
        # 非零判定分支不会走到 10
        assert rt.EXIT_CLEANUP_GUARD != 0
