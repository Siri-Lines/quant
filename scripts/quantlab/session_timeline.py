#!/usr/bin/env python
"""会话计时/工具调用计数器（只读）。

从 WorkBuddy 的会话 transcript（``~/.workbuddy/projects/<proj>/<session>.jsonl``）
里按**系统时钟**读取每条「用户指令」的时间戳与 tool-call 次数，输出可粘贴到
工作日志的表格。**不使用任何手填值**。

用法::

    python scripts/quantlab/session_timeline.py            # 本会话全量
    python scripts/quantlab/session_timeline.py --last 3   # 最近 3 条指令
    python scripts/quantlab/session_timeline.py --markdown # 输出 markdown 表

判据
----
* 指令边界 = 一条 ``role=user`` 的 ``message``，其文本**不是**系统注入
  （``<task-notification>`` / ``<conversation_history_summary>`` / 含
  ``system-reminder``），且**不是**续跑提示（"Please continue..."）。
* 每条指令的**开始** = 该 user 消息时间戳；**结束** = 该指令之后、
  下一条指令之前**最后**一条记录的时间戳。
* 工具调用数 = 区间内 ``type == "function_call"`` 的记录条数
  （可再用 ``--split-subagents`` 把 ``subagents/*.jsonl`` 计入/排除）。
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import pathlib
import sys
from typing import Any, Iterable

#: 系统注入、不算「用户指令」的 user 消息前缀/标记。
_INJECTED_MARKERS = (
    "<task-notification>",
    "<conversation_history_summary>",
    "<system-reminder",
    "<user-prompt-submit-hook",
)
#: 续跑提示（由框架发出，不算新指令）。
_CONTINUE_PREFIXES = (
    "Please continue with the conversation",
    "Output token limit hit. Resume directly",
    "Your task is to create a detailed and highly structured summary",
)


def _session_jsonl(explicit: str | None = None) -> pathlib.Path:
    if explicit:
        p = pathlib.Path(explicit).expanduser()
        if not p.is_file():
            raise SystemExit(f"transcript 不存在：{p}")
        return p
    sid = os.environ.get("CODEBUDDY_SESSION_ID")
    proj = os.environ.get("CODEBUDDY_PROJECT_DIR", os.getcwd())
    # 归一为 WorkBuddy 的 slug：``D:\Project\quant`` / ``/d/Project/quant``
    # / ``D:/Project/quant``  →  ``d-Project-quant``
    s = str(proj).replace("\\", "/").strip()
    if len(s) > 1 and s[1] == ":":          # 去掉盘符冒号
        s = s[0] + s[2:]
    s = s.lstrip("/")
    slug = s.replace(":", "").replace("/", "-")
    slug = slug[0].lower() + slug[1:] if slug else slug
    base = pathlib.Path(os.path.expanduser("~/.workbuddy/projects")) / slug
    if explicit is None and sid:
        cand = base / f"{sid}.jsonl"
        if cand.is_file():
            return cand
    # 兜底：取该目录下最新的 .jsonl
    cands = sorted(base.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not cands:
        raise SystemExit(f"未找到 transcript：{base}")
    return cands[0]


def _load(path: pathlib.Path) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    out.sort(key=lambda r: int(r.get("timestamp") or 0))
    return out


def _text_of(rec: dict[str, Any]) -> str:
    """取消息正文。

    transcript 里 ``content`` 的形态不统一：可能是
      * ``list[{type, text}]``
      * ``'[{"type": "input_text", "text": "..."}]'``（**JSON 字符串**，
        用双引号；早期记录里用 Python repr 的单引号形式）
      * 裸字符串
    这里统一成纯文本。
    """
    c = rec.get("content")
    if c is None:
        return ""

    def _join(items: Any) -> str | None:
        if isinstance(items, list):
            parts = []
            for it in items:
                if isinstance(it, dict):
                    parts.append(str(it.get("text", "")))
                else:
                    parts.append(str(it))
            return "\n".join(parts)
        return None

    if isinstance(c, list):
        got = _join(c)
        return got if got is not None else ""

    if isinstance(c, str):
        s = c.strip()
        if s.startswith("["):
            # 先按标准 JSON 解析；失败再退回 Python 字面量（单引号）
            for loader in (json.loads, _ast_literal):
                try:
                    got = _join(loader(s))
                except Exception:
                    continue
                if got is not None:
                    return got
        return c

    return str(c)


def _ast_literal(s: str) -> Any:
    import ast

    return ast.literal_eval(s)


def _instruction_body(txt: str) -> str:
    """从 user 消息正文里取出**真正的指令文本**（剥掉框架注入的标签）。"""
    t = txt.strip()
    for tag in ("user_query", "cb_summary"):
        open_t, close_t = f"<{tag}>", f"</{tag}>"
        if open_t in t:
            return t[t.index(open_t) + len(open_t) : t.index(close_t) if close_t in t else len(t)]
    return t


def _is_instruction(rec: dict[str, Any]) -> bool:
    if rec.get("role") != "user" or rec.get("type") != "message":
        return False
    txt = _text_of(rec).lstrip()
    if not txt:
        return False
    for m in _INJECTED_MARKERS:
        if txt.startswith(m) or m in txt[:200]:
            return False
    for p in _CONTINUE_PREFIXES:
        if txt.startswith(p):
            return False
    # ``<cb_summary>`` 是压缩摘要，属框架产物，不算新指令。
    if txt.startswith("<cb_summary>"):
        return False
    return True


def _summarize(txt: str, width: int = 64) -> str:
    body = " ".join(_instruction_body(txt).split())
    return body[:width] + ("…" if len(body) > width else "")


def build(records: Iterable[dict[str, Any]], extra_calls: int = 0) -> list[dict[str, Any]]:
    rows = list(records)
    idx = [i for i, r in enumerate(rows) if _is_instruction(r)]
    stamps = [int(rows[i].get("timestamp") or 0) for i in idx]
    end_stamps = (stamps[1:] + [int(rows[-1].get("timestamp") or 0)]) if stamps else []
    out = []
    for n, (i, start, end) in enumerate(zip(idx, stamps, end_stamps), start=1):
        seg = rows[i : (idx[n] if n < len(idx) else len(rows))]
        calls = sum(1 for r in seg if r.get("type") == "function_call")
        out.append(
            {
                "seq": n,
                "start_ms": start,
                "end_ms": end,
                "start": _dt.datetime.fromtimestamp(start / 1000),
                "end": _dt.datetime.fromtimestamp(end / 1000),
                "duration_s": (end - start) / 1000.0,
                "tool_calls": calls,
                "text": _summarize(_text_of(rows[i])),
            }
        )
    if extra_calls and out:
        out[-1]["tool_calls"] += extra_calls
        out[-1]["tool_calls_note"] = "含 subagent 调用"
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="会话计时/工具调用计数器（只读）")
    ap.add_argument("--transcript", default=None, help="显式指定 .jsonl 路径")
    ap.add_argument("--last", type=int, default=0, help="只看最近 N 条指令（0=全部）")
    ap.add_argument("--markdown", action="store_true", help="输出 markdown 表格")
    ap.add_argument("--split-subagents", action="store_true",
                    help="把 subagents/*.jsonl 的 function_call 单独计数")
    args = ap.parse_args(argv)

    path = _session_jsonl(args.transcript)
    recs = _load(path)
    sub_calls = 0
    if args.split_subagents:
        for sp in path.parent.joinpath(path.stem, "subagents").glob("*.jsonl"):
            sub_calls += sum(
                1 for r in _load(sp) if r.get("type") == "function_call"
            )
    rows = build(recs, extra_calls=0)
    if args.last:
        rows = rows[-args.last :]

    print(f"# transcript: {path}")
    print(f"# 记录数: {len(recs)}   指令数: {len(rows)}")
    if args.split_subagents:
        print(f"# subagent function_call 合计: {sub_calls}")
    print()
    if args.markdown:
        print("| # | 开始 | 结束 | 耗时 | 工具调用 | 指令（摘要） |")
        print("|---|---|---|---|---|---|")
        for r in rows:
            print(
                f"| {r['seq']} | {r['start']:%H:%M:%S} | {r['end']:%H:%M:%S} | "
                f"{r['duration_s']:.0f}s | {r['tool_calls']} | {r['text']} |"
            )
    else:
        for r in rows:
            print(
                f"[{r['seq']:>2}] {r['start']:%Y-%m-%d %H:%M:%S} -> {r['end']:%H:%M:%S} "
                f"({r['duration_s']:>7.0f}s)  calls={r['tool_calls']:>4}  {r['text']}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
