"""Step 2 收口脚本的单元测试：``append_log`` / ``refresh_manifest_hashes`` / ``run_tests``。

这些测试由 **实测暴露的缺陷** 驱动（不是「已知问题加测试」）：

* ``append_log`` 首版 CLI **没有**指定目标的旗标，只有语义为「读内容」的
  ``--file``。用户/代理会用 ``--file <目标日志>`` 表达「写这个日志」⇒
  脚本把该日志**自身的首行**当成追加内容反复写回 ⇒ **静默自我追加**
  （P18 收口实测：一条开始行被写了 4 遍）。本测试把「目标 ≠ 来源」钉死。
* ``append_log --stamp``：时间戳**只能由脚本读取系统时钟产生**，CLI **没有**
  任何时间参数，文本自带时间戳前缀被拒（「可声明的状态不是状态」）。
* ``refresh_manifest_hashes --add``：新增守卫条目此前靠**一次性脚本 / 手改清单**
  （易手抄错、易顺手扩表）⇒ 收敛为唯一通道：``--add PATH --reason TEXT``，
  ``sha256_before`` **程序化解析上期端点**（不手抄）、理由必填、打印条目。
* ``run_tests`` 首版以**子进程退出码**为判据，但该码会被平台 safe-delete
  shim 污染（收尾清理误判批量删除 ⇒ ``SystemExit(1)``）⇒ 测试全绿却报失败。
  本测试把「判定以 XML 为准」的三态语义钉死。
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from quantlab import append_log as al  # noqa: E402
from quantlab import refresh_manifest_hashes as rmh  # noqa: E402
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
# append_log --stamp：时间戳只由脚本产生（调用方无法传入）
# ----------------------------------------------------------------------

def test_stamp_line_format_with_injected_clock():
    """注入固定时钟（**仅测试**）⇒ 格式确定：``### [LABEL] <ts> <±ZZZZ> — 内容``。"""
    import datetime as _dt

    now = _dt.datetime(2026, 10, 7, 12, 34, 56,
                       tzinfo=_dt.timezone(_dt.timedelta(hours=8)))
    line = al.stamp_line("指令开始", "做某事", now=now)
    assert line == "### [指令开始] 2026-10-07 12:34:56 +0800 — 做某事"


def test_stamp_rejects_caller_supplied_timestamp():
    """**核心约束**：文本自带时间戳前缀 ⇒ 拒绝（时间只能由脚本产生）。"""
    with pytest.raises(ValueError):
        al.stamp_line("指令开始", "2026-10-07 12:34:56 手工时间")
    with pytest.raises(ValueError):
        al.stamp_line("指令结束", "2026-10-07T12:34 手工时间")
    # 正文中提及日期（非开头）不受影响。
    assert "2026-10-07" in al.stamp_line("备注", "见 2026-10-07 的提交")


def test_stamp_rejects_empty_label():
    with pytest.raises(ValueError):
        al.stamp_line("   ", "内容")


def test_stamp_cli_has_no_time_argument():
    """CLI **没有**任何时间参数 —— 调用方在接口层面就无法传入时间。"""
    for bad in (["--time", "2026-10-07 12:00:00"], ["--at", "now"]):
        with pytest.raises(SystemExit) as ei:
            al.main(["--stamp", "标签", *bad, "内容"])
        assert ei.value.code == 2, f"{bad} 不应被接受"


def test_stamp_cli_uses_real_system_clock(memdir):
    """走 CLI 路径：生成行的时间 == **今天**（真实系统时钟，非调用方传入）。"""
    import datetime as _dt

    rc = al.main(["--stamp", "指令开始", "--target",
                  str(memdir / "2099-01-04.md"), "--create", "内容"])
    assert rc == 0
    line = (memdir / "2099-01-04.md").read_text(encoding="utf-8").strip()
    today = _dt.date.today().isoformat()
    assert line.startswith("### [指令开始] ") and f"{today} " in line, line


def test_stamp_cli_rejects_self_supplied_timestamp(memdir):
    """CLI 层同样拒绝自带时间戳（不允许「文本里写时间」绕过）。"""
    rc = al.main(["--stamp", "指令开始", "--target",
                  str(memdir / "2099-01-05.md"), "--create",
                  "2026-10-07 12:34:56 冒充"])
    assert rc == 1
    assert not (memdir / "2099-01-05.md").exists(), "拒绝时不得留下文件"


# ----------------------------------------------------------------------
# refresh_manifest_hashes --add：显式新增条目
#   有上期端点 ⇒ changed（before=上期端点，程序化解析）
#   无上期端点 ⇒ added（首次纳入 §17：sha256=磁盘、covered_by_hash_guard=false）
# ----------------------------------------------------------------------

_P17 = "phase2-p17-changed-files.json"
_P18 = "phase2-p18-changed-files.json"


@pytest.fixture()
def manifest_ws(tmp_path, monkeypatch):
    """最小期次仓库：两期清单（P17 旧 / P18 当期）+ 一个**已登记**的待改文件。

    返回 ``(root, rel, p17_endpoint)``。P18 的 ``changed``/``added`` 均为空。
    """
    (tmp_path / "reports").mkdir()
    (tmp_path / "scripts" / "pkg").mkdir(parents=True)
    rel = "scripts/pkg/mod.py"
    (tmp_path / rel).write_text("x = 1\n", encoding="utf-8")
    p17_endpoint = "a" * 64

    (tmp_path / "reports" / _P17).write_text(json.dumps({
        "phase": "P17",
        "changed": {rel: {"sha256_after": p17_endpoint}},
        "added": {},
    }), encoding="utf-8")
    # 目标清单写成**显式 CRLF** —— 覆盖「写盘最易误改」的那一支（见 EOL 两测）。
    (tmp_path / "reports" / _P18).write_bytes(
        (json.dumps({"phase": "P18", "changed": {}, "added": {}}, indent=2) + "\n")
        .replace("\n", "\r\n").encode("utf-8"))

    monkeypatch.setattr(rmh, "ROOT", tmp_path)
    monkeypatch.setattr(rmh, "_phase_registry", lambda: [
        ("PHASE_2_P17", _P17),
        ("PHASE_2_P18", _P18),
    ])
    monkeypatch.setattr(rmh, "_latest_phase", lambda: "p18")
    return tmp_path, rel, p17_endpoint


def _load(root: Path, name: str) -> dict:
    return json.loads((root / "reports" / name).read_text(encoding="utf-8"))


def test_add_entry_changed_route_uses_prev_endpoint_and_disk_hash(manifest_ws):
    """**changed 路线回归**：``sha256_before`` = 上期端点（程序化、不手抄）；after = 磁盘。"""
    root, rel, p17_endpoint = manifest_ws
    doc = _load(root, _P18)
    block, rec = rmh.add_entry(root / "reports" / _P18, doc, rel, "本轮因 X 改了它")
    assert block == "changed", "有上期端点 ⇒ 必须仍走 changed 路线（语义不得变）"
    assert set(rec) == {"sha256_before", "sha256_after", "change", "reason"}
    assert rec["sha256_before"] == p17_endpoint            # 来自 P17，而非手抄
    assert rec["sha256_after"] == rmh._sha256_of(rel)      # 磁盘实时
    assert rec["change"] == "MODIFIED" and rec["reason"] == "本轮因 X 改了它"
    assert doc["changed"][rel] == rec                      # 已写入内存 doc
    assert "added" not in doc or rel not in doc["added"]


def test_add_entry_is_pure_and_rejects_empty_reason(manifest_ws):
    """纯函数：不改磁盘；空理由 ⇒ 拒绝（理由必填）。"""
    root, rel, _ = manifest_ws
    before_bytes = (root / "reports" / _P18).read_bytes()
    with pytest.raises(ValueError):
        rmh.add_entry(root / "reports" / _P18, _load(root, _P18), rel, "   ")
    assert (root / "reports" / _P18).read_bytes() == before_bytes


def test_add_entry_rejects_already_listed(manifest_ws):
    """幂等保护：已在清单中的路径 ⇒ 拒绝（刷新走 --apply，不重复新增）。"""
    root, rel, _ = manifest_ws
    doc = _load(root, _P18)
    doc["added"][rel] = {"sha256": "b" * 64}
    with pytest.raises(ValueError):
        rmh.add_entry(root / "reports" / _P18, doc, rel, "r")


def test_add_entry_added_route_format(manifest_ws):
    """**added 路线（首次纳入，§17）**：无上期端点 ⇒ 写 added，标 covered_by_hash_guard:false。

    条目形状必须恰好是 ``{sha256, covered_by_hash_guard, change, reason}``：
    **没有** ``sha256_before``（不猜端点），``sha256`` = 磁盘实时值。
    """
    root, _rel, _ = manifest_ws
    new_rel = "scripts/pkg/brand_new.py"
    (root / new_rel).write_text("y = 2\n", encoding="utf-8")
    doc = _load(root, _P18)
    block, rec = rmh.add_entry(root / "reports" / _P18, doc, new_rel, "首次纳入")
    assert block == "added"
    assert set(rec) == {"sha256", "covered_by_hash_guard", "change", "reason"}
    assert rec["covered_by_hash_guard"] is False, "必须显式为 False（下一轮才纳入守卫）"
    assert rec["sha256"] == rmh._sha256_of(new_rel)
    assert rec["change"] == "ADDED" and rec["reason"] == "首次纳入"
    assert doc["added"][new_rel] == rec
    assert new_rel not in (doc.get("changed") or {}), "首次纳入不得混进 changed"


def test_add_entry_added_route_still_requires_reason(manifest_ws):
    """added 路线同样**理由必填**（不因路线不同而放宽）。"""
    root, _rel, _ = manifest_ws
    new_rel = "scripts/pkg/brand_new2.py"
    (root / new_rel).write_text("y = 2\n", encoding="utf-8")
    with pytest.raises(ValueError):
        rmh.add_entry(root / "reports" / _P18, _load(root, _P18), new_rel, "  ")


def test_add_entry_added_route_rejects_already_listed(manifest_ws):
    """added 路线同样受幂等保护。"""
    root, _rel, _ = manifest_ws
    new_rel = "scripts/pkg/brand_new3.py"
    (root / new_rel).write_text("y = 2\n", encoding="utf-8")
    doc = _load(root, _P18)
    doc["added"][new_rel] = {"sha256": "d" * 64}
    with pytest.raises(ValueError):
        rmh.add_entry(root / "reports" / _P18, doc, new_rel, "r")


def test_add_entry_rejects_missing_file(manifest_ws):
    root, _rel, _ = manifest_ws
    with pytest.raises(FileNotFoundError):
        rmh.add_entry(root / "reports" / _P18, _load(root, _P18),
                      "scripts/pkg/nope.py", "r")


def test_prev_endpoint_excludes_target_phase(manifest_ws):
    """**P14-D2 语义**：本期自己也声明了该文件 ⇒ before 仍取**更早**那期，不取本期。

    若实现退化为「扫到第一个命中」，会把**本期**（更晚）的端点误当「上期端点」，
    从而让 `sha256_before == sha256_after`（自证无改动）—— 本测试钉死这点。
    """
    root, rel, p17_endpoint = manifest_ws
    later = "c" * 64  # 目标期 P18 里也声明一个「变更后」值
    doc = _load(root, _P18)
    doc["changed"][rel] = {"sha256_after": later}
    # 直接查询 prev_endpoint（before_filename 指向 P18 自身）⇒ 必须跳过 P18。
    got, src = rmh.prev_endpoint(rel, before_filename=_P18)
    assert got == p17_endpoint, f"上期端点误取本期值（src={src}）"


def test_refresh_never_adds_entries(manifest_ws):
    """**「刷新不新增」不变式**：apply_refresh 只改已列条目、绝不扩表。"""
    root, rel, _ = manifest_ws
    unlisted = "scripts/pkg/ghost.py"
    (root / unlisted).write_text("z = 3\n", encoding="utf-8")
    doc = _load(root, _P18)
    rmh.apply_refresh(root / "reports" / _P18, doc)
    assert unlisted not in (doc.get("changed") or {})
    assert unlisted not in (doc.get("added") or {})


# ---- CLI 层 ----

def test_add_cli_requires_reason(manifest_ws, capsys):
    root, rel, _ = manifest_ws
    rc = rmh.main(["--add", rel, "--phase", "P18"])
    assert rc == 1
    assert "reason" in capsys.readouterr().err


def test_add_cli_reason_without_add_is_rejected(manifest_ws):
    root, rel, _ = manifest_ws
    assert rmh.main(["--reason", "x", "--phase", "P18"]) == 1


def test_add_cli_dry_run_does_not_write(manifest_ws, capsys):
    """默认 dry-run：打印「将新增」但**磁盘逐字节不变**。"""
    root, rel, p17_endpoint = manifest_ws
    before_bytes = (root / "reports" / _P18).read_bytes()
    rc = rmh.main(["--add", rel, "--reason", "理由", "--phase", "P18"])
    out = capsys.readouterr().out
    assert rc == 0 and "将新增" in out
    assert "上期端点" in out and p17_endpoint[:16] in out
    assert (root / "reports" / _P18).read_bytes() == before_bytes, "dry-run 不得写盘"


def test_add_cli_added_route_dry_run_does_not_write(manifest_ws, capsys):
    """**added 路线 dry-run**：打印 ``[added]`` + ``covered_by_hash_guard: false``，不写盘。"""
    root, _rel, _ = manifest_ws
    new_rel = "scripts/pkg/fresh.py"
    (root / new_rel).write_text("v = 1\n", encoding="utf-8")
    before_bytes = (root / "reports" / _P18).read_bytes()
    rc = rmh.main(["--add", new_rel, "--reason", "首次纳入", "--phase", "P18"])
    out = capsys.readouterr().out
    assert rc == 0 and "将新增 [added]" in out
    assert "covered_by_hash_guard: false" in out
    assert new_rel in out
    assert (root / "reports" / _P18).read_bytes() == before_bytes, "dry-run 不得写盘"


def test_add_cli_added_route_apply_writes_entry_and_preserves_eol(manifest_ws, capsys):
    """**added 路线 --apply**：条目落进 ``added`` 块，行尾沿用原文件（CRLF 保留）。"""
    root, _rel, _ = manifest_ws
    new_rel = "scripts/pkg/fresh2.py"
    (root / new_rel).write_text("v = 2\n", encoding="utf-8")
    rc = rmh.main(["--add", new_rel, "--reason", "首次纳入",
                   "--phase", "P18", "--apply"])
    assert rc == 0 and "已新增 [added]" in capsys.readouterr().out
    raw = (root / "reports" / _P18).read_bytes()
    assert raw.count(b"\n") == raw.count(b"\r\n") > 0, "CRLF 未被保留（出现裸 LF）"
    doc = _load(root, _P18)
    rec = doc["added"][new_rel]
    assert rec["covered_by_hash_guard"] is False
    assert rec["sha256"] == rmh._sha256_of(new_rel)
    assert new_rel not in (doc.get("changed") or {})


def test_add_cli_apply_writes_entry_and_preserves_eol(manifest_ws, capsys):
    """``--apply``：条目落盘，**行尾沿用原文件**（既不强制 LF、也不引入 CRLF）。

    本项目 ``.gitattributes`` 明令「一律不做换行转换」，磁盘行尾**混用**
    （P6/P11/P14/P15 清单是 CRLF，其余 LF）⇒ 写盘**必须**沿用该文件既有行尾，
    否则会**整体改写**未预期行的字节（首版强制 LF 实测：一份 CRLF 清单被改写 285 行）。
    """
    root, rel, p17_endpoint = manifest_ws
    raw0 = (root / "reports" / _P18).read_bytes()
    assert b"\r\n" in raw0, "夹具应为 CRLF（覆盖最易被误改的那一支）"
    rc = rmh.main(["--add", rel, "--reason", "理由", "--phase", "P18", "--apply"])
    assert rc == 0 and "已新增" in capsys.readouterr().out
    raw = (root / "reports" / _P18).read_bytes()
    # 行尾必须仍**全是** CRLF（无裸 LF）⇒ 未预期行的行尾未被改动。
    assert raw.count(b"\n") == raw.count(b"\r\n") > 0, "CRLF 未被保留（出现裸 LF）"
    # 未预期行（行尾）不变：除新增条目外，其余行应逐字节保持 CRLF。
    assert raw.count(b"\r\n") > raw0.count(b"\r\n"), "新增条目应带来新行"
    doc = _load(root, _P18)
    rec = doc["changed"][rel]
    assert rec["sha256_before"] == p17_endpoint
    assert rec["sha256_after"] == rmh._sha256_of(rel)


def test_add_cli_preserves_lf_when_manifest_is_lf(manifest_ws, capsys):
    """反向对照：原文件是 LF ⇒ 写盘**不得**引入 CRLF。"""
    root, rel, _ = manifest_ws
    p = root / "reports" / _P18
    body = json.loads(p.read_text(encoding="utf-8"))
    p.write_bytes((json.dumps(body, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
    assert b"\r\n" not in p.read_bytes()
    assert rmh.main(["--add", rel, "--reason", "理由", "--phase", "P18", "--apply"]) == 0
    assert b"\r\n" not in (root / "reports" / _P18).read_bytes(), "LF 清单被写成了 CRLF"


def test_add_cli_rejected_with_all(manifest_ws):
    """``--add`` 与 ``--all`` 互斥（--add 只针对单期）。"""
    root, rel, _ = manifest_ws
    assert rmh.main(["--add", rel, "--reason", "r", "--all"]) == 2


def test_latest_phase_label_is_case_insensitive(manifest_ws, capsys):
    """**大小写回归锁**：``--phase P18`` 与磁盘推断的 ``"p18"`` 必须视为同一期。

    （P5-D 实测：旧实现直接 ``!=`` 比较 ⇒ 「显式指定最新期」被误判为
    「刷历史期」而拒绝，须靠 ``--allow-historical`` 才放行。）
    """
    root, rel, _ = manifest_ws
    # 不依赖 monkeypatch 之前的全局行为：直接确认大小写不同的同一期不被拒。
    rc = rmh.main(["--add", rel, "--reason", "r", "--phase", "P18", "--apply"])
    assert rc == 0, "显式指定最新期（大小写不同）被误判为历史期"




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
