"""Surgically add P13 (PHASE_2_P13) successor checks to the guard test.

Strategy:
  * For every line matching ``<indent>successor12 = p12.get(rel)`` insert a
    matching-indent P13 block **before** it.  The P13 block mirrors the P12
    block exactly (same control flow: check reason, chain before, current hash,
    then ``continue``).
  * For the P12 test (which uses a *different* style without successor blocks)
    insert one P13 pre-check right before the final
    ``assert _sha(ROOT / rel) == after`` so that files further modified by P13
    are validated against the P13 endpoint and skipped.

Run with a Python interpreter and pass --write to mutate, otherwise dry-run.
"""
import re
import sys

PATH = "tests/regression/test_wfo_regression.py"

P13_BLOCK_TMPL = (
    "{i}successor13 = p13.get(rel)\n"
    "{i}if successor13 is not None:\n"
    '{i}    assert str(successor13.get("reason", "")).strip(), f"{{rel}} 的 P13 改动缺少理由"\n'
    '{i}    if not _is_self_referential(rel) and successor13.get("changed") is not False:\n'
    '{i}        chain_before13 = _prev_endpoint_hash(rel, skip="PHASE_2_P13")\n'
    '{i}        before13 = str(successor13.get("sha256_before", "") or "").strip()\n'
    "{i}        if before13:\n"
    "{i}            assert before13 == chain_before13, (\n"
    '{i}                f"{{rel}} 的 P13 起点 != 链条上一环 —— 版本链条断裂"\n'
    "{i}            )\n"
    "{i}        else:\n"
    "{i}            assert chain_before13 is None, (\n"
    '{i}                f"{{rel}} 的 P13 sha256_before 留空但上期端点存在"\n'
    "{i}            )\n"
    "{i}    if not _is_self_referential(rel):\n"
    '{i}        assert _sha(ROOT / rel) == successor13["sha256_after"], (\n'
    '{i}            f"{{rel}} 在 P13 已声明改动之外又被修改"\n'
    "{i}        )\n"
    "{i}    continue\n"
)


def main() -> None:
    src = open(PATH, encoding="utf-8").read()
    lines = src.split("\n")
    out = []
    n_anchor = 0
    for line in lines:
        m = re.match(r"^(\s*)successor12 = p12\.get\(rel\)\s*$", line)
        if m:
            indent = m.group(1)
            out.append(P13_BLOCK_TMPL.format(i=indent).rstrip("\n"))
            n_anchor += 1
        out.append(line)
    new = "\n".join(out)

    # --- P12 test: add a P13 pre-check before the final P12 after-assert -----
    p12_anchor = (
        '        assert _sha(ROOT / rel) == after, (\n'
        '            f"{rel} 与 P12 清单声明的 sha256_after 不符（旧哈希或声明外漂移）"\n'
        "        )\n"
    )
    p13_precheck = (
        "        # 若该文件在 P13 又被改动，则当前哈希必须等于 **P13** 端点\n"
        "        # （最近一期优先）—— 否则会被误判为「与 P12 端点不符」。\n"
        "        successor13 = p13.get(rel)\n"
        "        if successor13 is not None:\n"
        '            assert str(successor13.get("reason", "")).strip(), f"{rel} 的 P13 改动缺少理由"\n'
        '            if not _is_self_referential(rel) and successor13.get("changed") is not False:\n'
        '                chain_before13 = _prev_endpoint_hash(rel, skip="PHASE_2_P13")\n'
        '                before13 = str(successor13.get("sha256_before", "") or "").strip()\n'
        "                if before13:\n"
        "                    assert before13 == chain_before13, (\n"
        '                        f"{rel} 的 P13 起点 != 链条上一环 —— 版本链条断裂"\n'
        "                    )\n"
        "                else:\n"
        "                    assert chain_before13 is None, (\n"
        '                        f"{rel} 的 P13 sha256_before 留空但上期端点存在"\n'
        "                    )\n"
        "            if not _is_self_referential(rel):\n"
        '                assert _sha(ROOT / rel) == successor13["sha256_after"], (\n'
        '                    f"{rel} 在 P13 已声明改动之外又被修改"\n'
        "                )\n"
        "            continue\n"
    )
    cnt_pre = new.count(p12_anchor)
    if cnt_pre != 1:
        print(f"WARN: P12 anchor count = {cnt_pre} (expected 1)")
    new = new.replace(p12_anchor, p13_precheck + p12_anchor)

    # --- P12 test needs `p13 = _phase2_p13_changed_files()` bound -------------
    p12_bind_old = (
        '    doc = json.loads(p.read_text(encoding="utf-8"))\n'
        '    assert doc.get("phase") == "PHASE_2_P12", "清单 phase 必须为 PHASE_2_P12"\n'
        '    changed = doc.get("changed", {})\n'
        '    assert changed, "P12 确实改动了既有文件 —— 该区块不得为空"\n'
        "    for rel, rec in changed.items():\n"
    )
    p12_bind_new = (
        '    doc = json.loads(p.read_text(encoding="utf-8"))\n'
        '    assert doc.get("phase") == "PHASE_2_P12", "清单 phase 必须为 PHASE_2_P12"\n'
        '    changed = doc.get("changed", {})\n'
        '    assert changed, "P12 确实改动了既有文件 —— 该区块不得为空"\n'
        "    p13 = _phase2_p13_changed_files()\n"
        "    for rel, rec in changed.items():\n"
    )
    cnt_bind = new.count(p12_bind_old)
    if cnt_bind != 1:
        print(f"WARN: P12 bind anchor count = {cnt_bind} (expected 1)")
    new = new.replace(p12_bind_old, p12_bind_new)

    # --- ensure `p13 = _phase2_p13_changed_files()` is bound in every test
    # that now references it (all tests that had a successor12 anchor).
    # The canonical binding line is ``    p12 = _phase2_p12_changed_files()``;
    # append the p13 binding right after **every** occurrence, then dedupe
    # per function by collapsing accidental doubles.
    old_bind12 = "    p12 = _phase2_p12_changed_files()\n"
    new_bind12 = (
        "    p12 = _phase2_p12_changed_files()\n"
        "    p13 = _phase2_p13_changed_files()\n"
    )
    n_bind = new.count(old_bind12)
    new = new.replace(old_bind12, new_bind12)
    print(f"p13 binding inserted after {n_bind} `p12 = ...` lines")

    # collapse duplicated consecutive p13 bindings (defensive)
    dup = (
        "    p13 = _phase2_p13_changed_files()\n"
        "    p13 = _phase2_p13_changed_files()\n"
    )
    while dup in new:
        new = new.replace(dup, "    p13 = _phase2_p13_changed_files()\n")

    print(f"inserted P13 blocks at {n_anchor} successor12 anchors")
    print(f"P12 precheck insertions: {cnt_pre}; P12 p13 binding: {cnt_bind}")

    import ast

    ast.parse(new)
    print("SYNTAX OK")

    if "--write" in sys.argv:
        open(PATH, "w", encoding="utf-8", newline="\n").write(new)
        print("WRITTEN")
    else:
        print("DRY RUN (pass --write to persist)")


if __name__ == "__main__":
    main()
