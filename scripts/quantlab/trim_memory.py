#!/usr/bin/env python
"""按**字节**精确裁剪 MEMORY.md —— 一次运行出结果，不做「删一点测一次」。

问题
----
``MEMORY.md`` 有**注入上限**（默认 10000 **字节**）。此前靠人工反复编辑：
删几行 → 量长度 → 还超 → 再删 —— 循环收敛慢，且人眼把「字符」当「字节」
（中文 1 字 = 3 字节），必然低估。

本脚本的做法
------------
1. **字节级**计算真实大小（``len(text.encode("utf-8"))``），不用 ``len(text)``。
2. 定义**目标余量** ``TARGET_RATIO``（默认 **0.75**）：正常状态应 ≤ 上限的 75%，
   给未来几轮增长留空间，避免「一有新增就立刻要裁剪」。
3. 每节带**显式优先级**（``<!-- trim-priority: 100 -->``）。超限时**从低优先级节
   整节**移除，移到 ``REGISTERS.md``；高优先级节永不动。
4. **若单靠移除低优先级节仍不足以降到目标**，则**停止并报告**需要人工决定
   保留哪些内容 —— 脚本**绝不**擅自截断句子、删高优先级内容或截断文件。

三种模式
--------
``--check``   只报告（退出码 0=在目标内；3=超目标但未超上限；4=超硬上限）。
``--plan``    打印将移除哪些节、各释放多少字节、裁剪后大小。
``--apply``   执行：把被移除的节**追加**到 ``REGISTERS.md``，重写 ``MEMORY.md``。

安全
----
* 只动 ``MEMORY.md`` / ``REGISTERS.md``；不碰日志、不碰历史。
* **不删除**内容：移除的节原文追加到 ``REGISTERS.md``（可追溯）。
* 写盘前备份两个文件到 ``<memory>/.backup-<ts>/``。
* 写盘经 ``frozen_preflight.guarded_write_text``（若可用），并**强制 LF**。

用法::

    python scripts/quantlab/trim_memory.py --check
    python scripts/quantlab/trim_memory.py --plan
    python scripts/quantlab/trim_memory.py --apply
"""

from __future__ import annotations

import argparse
import datetime as _dt
import re
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

# ----------------------------------------------------------------------
# 常量
# ----------------------------------------------------------------------

#: 注入上限（**字节**）。与系统提示中的注入上限一致。
INJECTION_LIMIT_BYTES = 10_000

#: 目标余量比例：正常状态应 ≤ 上限 × 该比例。
#: 取 **0.75**（而非贴边的 0.8）—— 给未来几轮的正常增长留出空间，
#: 减少「一有新内容就要立刻裁剪」的频率。
TARGET_RATIO = 0.75

#: ``MEMORY.md`` 中给每节标注优先级的 HTML 注释写法。
_PRIORITY_RE = re.compile(r"<!--\s*trim-priority:\s*(\d+)\s*-->")

#: 二级标题（节边界）。
_H2_RE = re.compile(r"^##\s+(.*)$")


def _memory_dir() -> Path:
    """返回 ``<repo>/.workbuddy/memory``。"""
    return Path(__file__).resolve().parents[2] / ".workbuddy" / "memory"


def _target_bytes() -> int:
    return int(INJECTION_LIMIT_BYTES * TARGET_RATIO)


# ----------------------------------------------------------------------
# 解析
# ----------------------------------------------------------------------


@dataclass
class Section:
    """``MEMORY.md`` 的一个二级节。"""

    index: int
    title: str
    priority: int
    text: str  # 含标题行与末尾换行
    start: int  # 原文切片起点
    end: int  # 原文切片终点（不含）

    @property
    def nbytes(self) -> int:
        return len(self.text.encode("utf-8"))


@dataclass
class Doc:
    """解析后的 ``MEMORY.md``。"""

    raw: str
    preamble: str  # 第一个 ``##`` 之前的全部内容（标题 + 引言）
    sections: list[Section]

    @property
    def nbytes(self) -> int:
        return len(self.raw.encode("utf-8"))

    def render_without(self, drop_indexes: set[int]) -> str:
        """返回移除指定节后的全文。"""
        parts = [self.preamble]
        for s in self.sections:
            if s.index in drop_indexes:
                continue
            parts.append(s.text)
        return "".join(parts)


def parse_doc(text: str) -> Doc:
    """把 ``MEMORY.md`` 切成「引言 + 二级节列表」。

    优先级来源（按序）：
    1. 节标题行**之后 3 行内**的 ``<!-- trim-priority: N -->``；
    2. 缺省 ``DEFAULT_PRIORITY``（100）—— 意味着「没有显式声明，视为普通」。
    """
    matches = list(_H2_RE.finditer(text))
    if not matches:
        return Doc(raw=text, preamble=text, sections=[])

    preamble = text[: matches[0].start()]
    sections: list[Section] = []
    for i, m in enumerate(matches):
        start = m.start()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        block = text[start:end]
        priority = DEFAULT_PRIORITY
        head = block.split("\n", 4)[:4]
        for line in head:
            pm = _PRIORITY_RE.search(line)
            if pm:
                priority = int(pm.group(1))
                break
        sections.append(
            Section(
                index=i,
                title=m.group(1).strip(),
                priority=priority,
                text=block,
                start=start,
                end=end,
            )
        )
    return Doc(raw=text, preamble=preamble, sections=sections)


#: 未显式声明优先级时的缺省值。
DEFAULT_PRIORITY = 100


# ----------------------------------------------------------------------
# 计划
# ----------------------------------------------------------------------


@dataclass
class Plan:
    before_bytes: int
    target_bytes: int
    limit_bytes: int
    drop: list[Section]
    after_bytes: int
    need_human: bool
    human_reason: str

    @property
    def freed_bytes(self) -> int:
        return sum(s.nbytes for s in self.drop)


def build_plan(doc: Doc) -> Plan:
    """算出「要降到目标该移除哪些节」。

    规则：**只**移除优先级 **严格低于** ``PROTECTED_PRIORITY``（默认 60）的节，
    按优先级**从低到高**、同优先级按**在文件中越靠后越先**移除 —— 直到预计大小
    ≤ 目标。高优先级节永不动。
    """
    before = doc.nbytes
    target = _target_bytes()
    if before <= target:
        return Plan(before, target, INJECTION_LIMIT_BYTES, [], before, False, "")

    droppable = [s for s in doc.sections if s.priority < PROTECTED_PRIORITY]
    # 低优先级优先；同级则「越靠后越先移除」（尾部内容通常越接近流水账）。
    droppable.sort(key=lambda s: (s.priority, -s.index))

    drop: list[Section] = []
    cur = before
    for s in droppable:
        if cur <= target:
            break
        drop.append(s)
        cur -= s.nbytes

    if cur > target:
        reason = (
            f"移除全部 {len(droppable)} 个可移除节（优先级 < {PROTECTED_PRIORITY}）后"
            f"仍为 {cur} 字节 > 目标 {target} 字节。"
            f"需要人工决定保留哪些内容（脚本不会擅自截断高优先级节或句子）。"
        )
        return Plan(before, target, INJECTION_LIMIT_BYTES, drop, cur, True, reason)

    return Plan(before, target, INJECTION_LIMIT_BYTES, drop, cur, False, "")


#: 优先级 **低于** 该值的节才允许自动移除。
PROTECTED_PRIORITY = 60


# ----------------------------------------------------------------------
# 渲染迁移块
# ----------------------------------------------------------------------

_MIGRATION_HEADER = """

---

## 从 `MEMORY.md` 迁移（{ts}）

> 本节由 ``scripts/quantlab/trim_memory.py`` 自动追加。
> 迁移原因：``MEMORY.md`` 超出目标余量（{before} → {after} 字节，目标 {target}）。
> **原文按节完整保留在此，未删除任何信息。**
"""


def render_migration_block(plan: Plan, ts: str) -> str:
    head = _MIGRATION_HEADER.format(
        ts=ts,
        before=plan.before_bytes,
        after=plan.after_bytes,
        target=plan.target_bytes,
    )
    body = []
    for s in sorted(plan.drop, key=lambda x: x.index):
        body.append(f"\n### 迁入：{s.title}（优先级 {s.priority}）\n")
        # 去掉原 ``##`` 标题行，降一级为 ``###`` 已在上面给出。
        lines = s.text.split("\n")
        body.append("\n".join(lines[1:]))
    return head + "".join(body)


# ----------------------------------------------------------------------
# 写盘
# ----------------------------------------------------------------------


def _write_lf(path: Path, text: str, *, intent: str = "REGENERABLE") -> None:
    """写文件，**强制 LF**（Windows 上 ``write_text`` 会引入 CRLF —— P15-D2a 教训）。

    写盘**必须**经 ``frozen_preflight.guarded_write_text``（协议 §21ter）——
    与其余 20 个写盘脚本同一姿态。``.workbuddy/memory/`` 不在冻结清单内，
    因此正常路径恒可写；但**接线本身**是「可审计地完整」的要求
    （``test_phase2_p14_write_script_coverage_is_complete`` 用 AST 强制）。
    """
    norm = text.replace("\r\n", "\n")
    _scripts = str(Path(__file__).resolve().parents[1])
    if _scripts not in sys.path:
        sys.path.insert(0, _scripts)
    from quantlab.frozen_preflight import guarded_write_text  # noqa: PLC0415

    guarded_write_text(path, norm, intent=intent)  # type: ignore[arg-type]


def _backup(mem: Path, stamp: str) -> Path:
    dest = mem / f".backup-{stamp}"
    dest.mkdir(parents=True, exist_ok=True)
    for name in ("MEMORY.md", "REGISTERS.md"):
        src = mem / name
        if src.exists():
            shutil.copy2(src, dest / name)
    return dest


# ----------------------------------------------------------------------
# CLI
# ----------------------------------------------------------------------


def _fmt(n: int) -> str:
    return f"{n} B"


def cmd_check(*, verbose: bool = True) -> int:
    mem = _memory_dir()
    path = mem / "MEMORY.md"
    doc = parse_doc(path.read_text(encoding="utf-8"))
    before = doc.nbytes
    target = _target_bytes()
    if verbose:
        print(f"MEMORY.md = {_fmt(before)}")
        print(f"  硬上限 = {_fmt(INJECTION_LIMIT_BYTES)}")
        print(f"  目标   = {_fmt(target)}（{TARGET_RATIO:.0%} 余量）")
        print(f"  余量   = {_fmt(target - before)}" if before <= target else
              f"  超出目标 = {_fmt(before - target)}")
    if before > INJECTION_LIMIT_BYTES:
        if verbose:
            print(f"VERDICT: OVER_LIMIT（超硬上限 {_fmt(before - INJECTION_LIMIT_BYTES)}）")
        return 4
    if before > target:
        if verbose:
            print(f"VERDICT: OVER_TARGET（超目标 {_fmt(before - target)}，需裁剪）")
        return 3
    pct = before / INJECTION_LIMIT_BYTES
    if verbose:
        print(f"VERDICT: OK（占上限 {pct:.1%}）")
    return 0


def cmd_plan() -> int:
    mem = _memory_dir()
    doc = parse_doc((mem / "MEMORY.md").read_text(encoding="utf-8"))
    plan = build_plan(doc)
    print(f"当前 = {_fmt(plan.before_bytes)} / 目标 = {_fmt(plan.target_bytes)}"
          f" / 上限 = {_fmt(plan.limit_bytes)}")
    if not plan.drop and not plan.need_human:
        print("无需裁剪：已在目标余量内。")
        return 0
    print(f"\n计划移除 {len(plan.drop)} 个节（共 {_fmt(plan.freed_bytes)}）：")
    for s in sorted(plan.drop, key=lambda x: (x.priority, -x.index)):
        print(f"  - [{s.priority}] {s.title}  ({_fmt(s.nbytes)})")
    print(f"\n裁剪后 = {_fmt(plan.after_bytes)}")
    if plan.need_human:
        print(f"\n!! 需要人工决定：{plan.human_reason}")
        return 1
    print("可执行：python scripts/quantlab/trim_memory.py --apply")
    return 0


def cmd_apply() -> int:
    mem = _memory_dir()
    mem_path = mem / "MEMORY.md"
    reg_path = mem / "REGISTERS.md"
    doc = parse_doc(mem_path.read_text(encoding="utf-8"))
    plan = build_plan(doc)

    if plan.need_human:
        print(f"拒绝自动裁剪（需人工决定）：{plan.human_reason}")
        return 1
    if not plan.drop:
        print("无需裁剪：已在目标余量内。")
        return 0

    stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    ts = _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    backup = _backup(mem, stamp)

    new_memory = doc.render_without({s.index for s in plan.drop})
    # 移除因删除节而残留的连续空行（最多保留一个空行）。
    new_memory = re.sub(r"\n{3,}", "\n\n", new_memory).rstrip("\n") + "\n"
    _write_lf(mem_path, new_memory)

    reg_text = reg_path.read_text(encoding="utf-8").replace("\r\n", "\n").rstrip("\n")
    reg_text += "\n" + render_migration_block(plan, ts)
    _write_lf(reg_path, reg_text)

    after = len(new_memory.encode("utf-8"))
    print(f"已裁剪：{_fmt(plan.before_bytes)} → {_fmt(after)}（目标 {_fmt(plan.target_bytes)}）")
    print(f"移除 {len(plan.drop)} 个节，已追加到 REGISTERS.md")
    print(f"备份：{backup}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="按字节裁剪 MEMORY.md")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--check", action="store_true", help="只报告（默认）")
    g.add_argument("--plan", action="store_true", help="打印裁剪计划")
    g.add_argument("--apply", action="store_true", help="执行裁剪")
    args = ap.parse_args(argv)
    if args.plan:
        return cmd_plan()
    if args.apply:
        return cmd_apply()
    return cmd_check()


if __name__ == "__main__":
    raise SystemExit(main())
