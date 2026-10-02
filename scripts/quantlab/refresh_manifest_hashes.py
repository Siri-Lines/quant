#!/usr/bin/env python
"""期次清单哈希统一刷新 —— **只刷已列条目**，不扫目录扩表。

问题
----
每期「changed-files」清单登记的 ``sha256_after`` 是**当期的字节快照**
（「该期结束时这个文件长什么样」）。文件在后续期被再次改动后，**早期清单的值
必然陈旧** —— 这是**设计如此**，不是缺陷：哈希守卫链的规则是「每期另起端点、
不覆盖上期」，守卫只要求「**最近一期**声明的值 == 磁盘」

⚠️ **因此本脚本最重要的约束是：不得批量刷新历史清单。**
把 P4 的端点刷成今天的值 = **抹掉历史快照** = 摧毁哈希守卫链的证据链。
本脚本默认**只处理最新一期**（`--phase` 可显式指定），且**必须显式点名**。

此前靠人工编辑 JSON：找条目 → 算哈希 → 粘贴 —— 手抄错一个字符就断链，
且容易「顺手」把没登记的条目也加进去（**扩表** = 悄悄放宽守卫）。

本脚本的做法
------------
1. **只刷已列条目**：遍历**指定期**清单 ``changed`` / ``added`` 块中**已经存在**的
   条目，把其 ``sha256_after``（或 ``sha256``）更新为当前磁盘哈希。
   **绝不新增条目** —— 清单里没有的文件，脚本不会替你加（§0.4）。
2. **默认只动最新一期**：``--phase P18`` 或 ``--latest``（默认）。
   处理历史期必须**显式** ``--phase P4 --allow-historical`` —— 双开关，
   防误刷。
3. **自指文件豁免**：``test_wfo_regression.py`` 等自描述文件按既有模式
   ``sha256_after=null``，不刷（不动点问题，见守卫的 ``_is_self_referential``）。
4. **保持 LF**：写盘**先过 frozen-path 门**（``assert_writable``），
   再**自己用 ``newline="\\n"`` 写** —— **不能**直接用 ``guarded_write_text``，
   因为它底层是裸 ``write_text``，Windows 下会把 ``\\n`` 转 ``\\r\\n``，
   **改变字节** ⇒ 反而破坏它想维护的哈希。（本脚本首版即踩此坑，实测 CRLF=14。）
5. **dry-run 默认**：不加 ``--apply`` 只报告将改动什么（不写盘）。

模式
----
``--check``   只报告该期哪些条目陈旧（退出码 0=一致；3=有陈旧）。
``--apply``   实际刷新（写盘）。
``--phase P18``  指定期（默认取**最新**一期）。
``--all``     扫描全部期并报告（**只报告，拒绝 apply**，用于体检）。

安全
----
* 只改 ``sha256_after`` / ``sha256`` 两个键；其余字段（``reason`` / ``change`` /
  ``baseline_note`` …）**逐字节不动**。
* 不新增、不删除条目；不改块结构。
* **禁止**在未显式 ``--allow-historical`` 时刷历史期。
* 写盘经 ``frozen_preflight.guarded_write_text``（intent=AUTHORIZED_CURRENT_ROUND）。

退出码
------
``0``   一致（或 --apply 成功）
``1``   错误（清单缺失/解析失败/参数非法）
``2``   拒绝危险操作（未确认刷历史期 / 对 --all 做 apply）
``3``   --check 发现陈旧条目
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

#: 变更后哈希的候选键（P4–P8 用 sha256_after；P9/P10 的 added 用 sha256）。
AFTER_KEYS: tuple[str, ...] = ("sha256_after", "sha256")


def _sha256_of(rel: str) -> str:
    return hashlib.sha256((ROOT / rel).read_bytes()).hexdigest()


def _is_self_referential(rel: str) -> bool:
    """自描述文件（守卫自身）：哈希留空，不刷。"""
    return rel.replace("\\", "/").endswith("tests/regression/test_wfo_regression.py")


def _after_key(rec: dict) -> str | None:
    for k in AFTER_KEYS:
        if k in rec:
            return k
    return None


def _manifest_paths(cli: list[str]) -> list[Path]:
    if cli:
        return [Path(p) if Path(p).is_absolute() else ROOT / p for p in cli]
    return sorted((ROOT / "reports").glob("phase2-p*-changed-files.json"))


def _phase_manifest(phase: str) -> Path:
    """把 ``P18`` 映射到 ``reports/phase2-p18-changed-files.json``。"""
    return ROOT / "reports" / f"phase2-{phase.lower()}-changed-files.json"


def _latest_phase() -> str:
    """从磁盘上的清单文件推断**最新**期（按数字最大）。"""
    best: tuple[int, str] | None = None
    for p in (ROOT / "reports").glob("phase2-p*-changed-files.json"):
        stem = p.stem  # phase2-p18-changed-files
        mid = stem.split("-")[1]  # p18
        num = "".join(ch for ch in mid if ch.isdigit())
        if num:
            n = int(num)
            if best is None or n > best[0]:
                best = (n, mid)
    return best[1] if best else ""


def scan(path: Path) -> tuple[dict, list[dict]]:
    """读清单，返回 (doc, 陈旧条目列表)。**不写盘**。"""
    doc = json.loads(path.read_text(encoding="utf-8"))
    stale: list[dict] = []
    for block in ("changed", "added"):
        entries = doc.get(block)
        if not isinstance(entries, dict):
            continue
        for rel, rec in entries.items():
            if not isinstance(rec, dict):
                continue
            key = _after_key(rec)
            if key is None:
                continue
            if _is_self_referential(rel):
                continue
            f = ROOT / rel
            if not f.is_file():
                stale.append({"block": block, "rel": rel, "key": key,
                              "old": rec.get(key), "new": None,
                              "note": "文件不存在"})
                continue
            disk = _sha256_of(rel)
            if rec.get(key) != disk:
                stale.append({"block": block, "rel": rel, "key": key,
                              "old": rec.get(key), "new": disk})
    return doc, stale


def apply_refresh(path: Path, doc: dict) -> int:
    """把陈旧条目的哈希就地刷新为磁盘值。**只动 AFTER_KEYS 的键**。"""
    n = 0
    for block in ("changed", "added"):
        entries = doc.get(block)
        if not isinstance(entries, dict):
            continue
        for rel, rec in entries.items():
            if not isinstance(rec, dict):
                continue
            key = _after_key(rec)
            if key is None or _is_self_referential(rel):
                continue
            f = ROOT / rel
            if not f.is_file():
                continue
            disk = _sha256_of(rel)
            if rec.get(key) != disk:
                rec[key] = disk
                n += 1
    if n:
        # **先过 frozen-path 门**（未命中冻结清单即允许），再**自己写盘并强制 LF**。
        # 注意：不能直接用 ``guarded_write_text`` —— 它底层是裸 ``write_text``，
        # Windows 下会把 ``\n`` 转 ``\r\n``，**改变字节** ⇒ 反而破坏它要维护的哈希。
        sys.path.insert(0, str(ROOT / "scripts"))
        from quantlab.frozen_preflight import assert_writable  # type: ignore

        rel = path.relative_to(ROOT).as_posix()
        target = assert_writable(rel, intent="AUTHORIZED_CURRENT_ROUND", root=ROOT)
        body = json.dumps(doc, indent=2, ensure_ascii=False) + "\n"
        with open(target, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(body)
    return n


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="期次清单哈希刷新（只刷已列条目；默认只动最新一期）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--check", action="store_true", help="只报告（默认）")
    g.add_argument("--apply", action="store_true", help="实际刷新并写盘")
    ap.add_argument("--phase", default=None,
                    help="指定期（如 P18）；默认取最新一期")
    ap.add_argument("--all", action="store_true",
                    help="扫描全部期并报告（**只报告，拒绝 apply**）")
    ap.add_argument("--allow-historical", action="store_true",
                    help="显式确认刷新**历史期**（危险：抹掉历史快照）")
    ap.add_argument("--manifest", action="append", default=[],
                    help="直接指定清单路径（可重复；覆盖 --phase）")
    args = ap.parse_args(argv)

    # ---- 安全检查：--all + --apply = 拒绝 ----
    if args.all and args.apply:
        sys.stderr.write(
            "[refresh] 拒绝：--all 与 --apply 不能同时使用。\n"
            "  批量刷新历史清单会**抹掉每期的字节快照**（= 摧毁守卫链证据）。\n"
            "  如需体检，用 --all --check；如需刷新，用 --phase <P> --apply。\n"
        )
        return 2

    # ---- 安全检查：刷历史期需显式确认 ----
    if args.manifest:
        paths = _manifest_paths(args.manifest)
        phase_label = "DIRECT"
    elif args.all:
        paths = _manifest_paths([])
        phase_label = "ALL"
    else:
        phase = args.phase or _latest_phase()
        if not phase:
            sys.stderr.write("[refresh] 无法推断最新期；请用 --phase 指定\n")
            return 1
        paths = [_phase_manifest(phase)]
        phase_label = phase

    latest = _latest_phase()
    if (args.apply and phase_label not in ("ALL", "DIRECT")
            and phase_label != latest and not args.allow_historical):
        sys.stderr.write(
            f"[refresh] 拒绝：{phase_label} 不是最新期（最新 = {latest}）。\n"
            f"  刷新历史期会抹掉其字节快照。若确需，请加 --allow-historical。\n"
        )
        return 2

    total_stale = 0
    missing_manifests: list[str] = []

    for p in paths:
        if not p.is_file():
            missing_manifests.append(str(p))
            continue
        try:
            doc, stale = scan(p)
        except Exception as exc:
            sys.stderr.write(f"[refresh] 解析失败 {p}: {exc}\n")
            return 1
        rel_manifest = (p.relative_to(ROOT).as_posix()
                        if p.is_relative_to(ROOT) else str(p))
        if not stale:
            print(f"[refresh] {rel_manifest}: 一致")
            continue
        total_stale += len(stale)
        if args.apply:
            n = apply_refresh(p, doc)
            print(f"[refresh] {rel_manifest}: 已刷新 {n} 条")
        else:
            print(f"[refresh] {rel_manifest}: 陈旧 {len(stale)} 条"
                  + ("（历史期 —— 陈旧属**预期**，守卫只认最新期）"
                     if args.all or (phase_label != latest and phase_label != "DIRECT")
                     else ""))
            for s in stale:
                old = (s["old"] or "")[:16]
                new = (s["new"] or "MISSING")[:16]
                print(f"    [{s['block']}] {s['rel']}")
                print(f"        {s['key']}: {old}… -> {new}…   {s.get('note','')}")

    for m in missing_manifests:
        print(f"[refresh] 清单不存在（跳过）: {m}")
    if not args.apply:
        print(f"[refresh] 合计陈旧条目: {total_stale}（期={phase_label}，最新={latest}）")
        return 0 if total_stale == 0 else 3
    print("[refresh] 完成")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
