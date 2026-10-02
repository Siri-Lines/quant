"""一次性：把 P15 继任分支插入 test_wfo_regression.py 的各 declared-changes 守卫。"""
import ast
import io
import re

p = "tests/regression/test_wfo_regression.py"
src = io.open(p, encoding="utf-8").read()

# 1) p15 = _phase2_p15_changed_files() 紧跟在每个 p14 = ... 之后
lines = src.split("\n")
out = []
n1 = 0
for ln in lines:
    out.append(ln)
    m = re.match(r"^(\s*)p14 = _phase2_p14_changed_files\(\)\s*$", ln)
    if m:
        out.append(m.group(1) + "p15 = _phase2_p15_changed_files()")
        n1 += 1
src = "\n".join(out)
print("inserted p15 defs:", n1)

# 2) successor15 块插在每个 successor14 = p14.get(rel) 之前，缩进对齐
BLOCK_TEMPLATE = (
    "{b}successor15 = p15.get(rel)\n"
    "{b}if successor15 is not None:\n"
    '{b}    assert str(successor15.get("reason", "")).strip(), f"{{rel}} 的 P15 改动缺少理由"\n'
    '{b}    if not _is_self_referential(rel) and successor15.get("changed") is not False:\n'
    '{b}        chain_before15 = _prev_endpoint_hash(rel, skip="PHASE_2_P15")\n'
    '{b}        before15 = str(successor15.get("sha256_before", "") or "").strip()\n'
    "{b}        if before15:\n"
    "{b}            assert before15 == chain_before15, (\n"
    '{b}                f"{{rel}} 的 P15 起点 != 链条上一环 —— 版本链条断裂"\n'
    "{b}            )\n"
    "{b}        else:\n"
    "{b}            assert chain_before15 is None, (\n"
    '{b}                f"{{rel}} 的 P15 sha256_before 留空但上期端点存在"\n'
    "{b}            )\n"
    "{b}    if not _is_self_referential(rel):\n"
    '{b}        assert _sha(ROOT / rel) == successor15["sha256_after"], (\n'
    '{b}            f"{{rel}} 在 P15 已声明改动之外又被修改"\n'
    "{b}        )\n"
    "{b}    continue\n"
)

lines = src.split("\n")
out = []
n2 = 0
for ln in lines:
    m = re.match(r"^(\s*)successor14 = p14\.get\(rel\)\s*$", ln)
    if m:
        block = BLOCK_TEMPLATE.format(b=m.group(1))
        out.append(block.rstrip("\n"))
        n2 += 1
    out.append(ln)
src = "\n".join(out)
print("inserted successor15 blocks:", n2)

io.open(p, "w", encoding="utf-8", newline="\n").write(src)
ast.parse(src)
print("syntax OK, lines:", len(src.splitlines()))
