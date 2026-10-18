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
   **刷新动作绝不新增条目** —— 清单里没有的文件，刷新不会替你加（§0.4）。
   新增条目是**另一个显式命令** ``--add``（见下），必须点名路径 + 理由，
   **不可能是刷新的副作用**。
2. **默认只动最新一期**：``--phase P18`` 或 ``--latest``（默认）。
   处理历史期必须**显式** ``--phase P4 --allow-historical`` —— 双开关，
   防误刷。
3. **自指文件豁免**：``test_wfo_regression.py`` 等自描述文件按既有模式
   ``sha256_after=null``，不刷（不动点问题，见守卫的 ``_is_self_referential``）。
4. **字节稳定（沿用原行尾）**：写盘**先过 frozen-path 门**（``assert_writable``），
   再**沿用该文件既有行尾**自己写（``newline=""`` + 手工落 EOL）。
   **必须沿用既有行尾** —— 既不得强制改成 LF，也不得让 Windows 把 ``\\n`` 翻成
   ``\\r\\n``：本项目 ``.gitattributes`` 明令「**一律不做换行转换**」，且磁盘行尾
   本就**混用**（实测：P6 / P11 / P14 / P15 清单为 CRLF，其余为 LF）。
   把「统一 EOL」夹带进一次哈希刷新 = 该项目禁止的「顺手重塑现状」
   （统一 EOL 属**独立的哈希迁移轮**）。
   ⚠️ 本脚本**首版**强制 LF，实测把一份 CRLF 清单**整体改写**（285 行 = 285 字节），
   即此类副作用 —— 已改为**保留原行尾**。
5. **dry-run 默认**：不加 ``--apply`` 只报告将改动什么（不写盘）。

``--add``（**显式新增条目**：`changed` / `added` 两条路线）
------------------------------------------------------------
``--add PATH --reason TEXT`` 在**当期**（最新一期）清单**新增**一条 ``PATH`` 的登记。
**路线由该文件是否存在「上期端点」自动决定**（不新增任何开关）：

* **有上期端点** ⇒ ``changed`` 块：``sha256_before`` = **上期端点**（程序化解析，
  见下）、``sha256_after`` = 磁盘当前哈希、``change = MODIFIED``。
  **语义与引入 ``added`` 路线之前逐项一致**。
* **无上期端点**（**首次纳入守卫**，§17）⇒ ``added`` 块：``sha256`` = 磁盘当前哈希、
  ``covered_by_hash_guard = false``、``change = ADDED`` —— 只是「登记在案」，
  **下一轮**才正式纳入哈希守卫的参数化列表。

两条路线共同约束：

* **``--reason`` 必填**：理由不得为空（否则退出码 1）。理由就是「这个文件为什么在
  本轮被改 / 被纳入」的可审计记录；不写理由 = 无授权证据。
* **``sha256_before`` 程序化解析**（仅 ``changed`` 路线）：取该文件在**早于本期**的
  最近一期清单中声明的「变更后」值（``changed`` 的 ``sha256_after``，或 ``added`` 的
  ``sha256_after``/``sha256``），语义与守卫 ``_prev_endpoint_hash`` **一致**。
  **禁止手抄 before** —— 手抄错一个字符就断链。
* **已在清单中的路径** ⇒ **拒绝**（幂等保护；已列条目的哈希刷新请走
  ``--apply``，不要重复新增）。
* **打印新增条目**（区块标签 + 哈希摘要 + 理由），``--apply`` 才写盘；写盘经
  ``assert_writable(intent="AUTHORIZED_CURRENT_ROUND")`` 且**沿用原文件行尾**。
* 同样受「只动最新一期」保护：对历史期 ``--add`` 需显式 ``--allow-historical``。
* **此后禁止用一次性脚本或手工编辑清单来新增条目** —— 唯一通道是本命令。

模式
----
``--check``   只报告该期哪些条目陈旧（退出码 0=一致；3=有陈旧）。
``--apply``   实际刷新（写盘）。
``--phase P18``  指定期（默认取**最新**一期）。
``--all``     扫描全部期并报告（**只报告，拒绝 apply**，用于体检）。

安全
----
* **刷新**（``--apply``）只改 ``sha256_after`` / ``sha256`` 两个键；其余字段
  （``reason`` / ``change`` / ``baseline_note`` …）**逐字节不动**。
* **刷新不新增、不删除条目、不改块结构**；新增条目只能由 ``--add`` **显式**完成
  （点名路径 + 理由；有上期端点 ⇒ ``changed``，无 ⇒ ``added`` + `covered_by_hash_guard:false`）。
* **禁止**在未显式 ``--allow-historical`` 时刷历史期。
* 写盘经 ``assert_writable(intent=AUTHORIZED_CURRENT_ROUND)`` 过门后**沿用原文件
  行尾**写（``newline=""`` + 手工落 EOL）—— **既不**强制 LF，**也不**让 Windows
  把 ``\\n`` 翻成 ``\\r\\n``（两者都会改动未预期行的字节）。

退出码
------
``0``   一致（或 --apply 成功 / --add 成功）
``1``   错误（清单缺失/解析失败/参数非法/--add 缺理由/--add 目标文件不存在）
``2``   拒绝危险操作（未确认刷历史期 / 对 --all 做 apply / --add 与 --all 同用）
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

#: 变更前哈希的候选键（本脚本 ``--add`` 写入 ``sha256_before``）。
BEFORE_KEY = "sha256_before"

#: Phase 1.5 清单文件名（**独立链尾**，早于 P4；不在期次登记表内）。
PHASE_1_5_MANIFEST = "phase15_changed_files.json"

#: 链条终点兜底一：P4 开工前快照（``phase2-p4-baseline.json`` 的 ``production_code``）。
P4_BASELINE_MANIFEST = "phase2-p4-baseline.json"

#: 链条终点兜底二：Phase 1 基线。
PHASE1_BASELINE_MANIFEST = "evaluation/phase1_baseline.json"


def _sha256_of(rel: str) -> str:
    return hashlib.sha256((ROOT / rel).read_bytes()).hexdigest()


def _read_manifest(filename: str) -> dict:
    """读 ``ROOT/reports/<filename>``；缺失/解析失败返回 ``{}``。"""
    p = ROOT / "reports" / filename
    if not p.is_file():
        return {}
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return doc if isinstance(doc, dict) else {}


def _phase_registry() -> list[tuple[str, str]]:
    """期次登记表（旧→新）：``[(phase_name, manifest_filename), ...]``。

    **单一来源**是 ``quantlab.frozen_preflight._PHASE_REGISTRY``（见 REGISTERS
    「哈希守卫链（规则）」）—— 本脚本**不另抄一份**，避免「同一事实两处维护」。
    """
    sys.path.insert(0, str(ROOT / "scripts"))
    from quantlab.frozen_preflight import _PHASE_REGISTRY  # type: ignore

    return [(name, fn) for name, fn, _p2 in _PHASE_REGISTRY]


def _phase_of_manifest(filename: str) -> str | None:
    """由清单文件名反查期名（如 ``phase2-p18-changed-files.json`` → ``PHASE_2_P18``）。"""
    for name, fn in _phase_registry():
        if fn == filename:
            return name
    if filename == PHASE_1_5_MANIFEST:
        return "PHASE_1_5"
    return None


def _endpoint_in(doc: dict, rel: str) -> tuple[str | None, str]:
    """从单份清单取 ``rel`` 的「变更后」端点值，返回 ``(hash, 来源标签)``。"""
    rec = (doc.get("changed") or {}).get(rel)
    if isinstance(rec, dict):
        h = str(rec.get("sha256_after", "") or "").strip()
        if h:
            return h, "changed"
    a = (doc.get("added") or {}).get(rel)
    if isinstance(a, dict):
        for key in AFTER_KEYS:
            h = str(a.get(key, "") or "").strip()
            if h:
                return h, f"added:{key}"
    return None, ""


def prev_endpoint(rel: str, *, before_filename: str) -> tuple[str | None, str]:
    """``rel`` 在 ``before_filename`` **之前**最近一期的「变更后」端点（上期端点）。

    **语义与守卫** ``test_wfo_regression._prev_endpoint_hash`` **一致**（P14-D2 的
    教训：必须把 ``before`` 及其**之后**的期全部排除，否则「上期端点」会误取到
    **更晚**的期）：

    1. 沿期次登记表**从新到旧**遍历，仅取**严格早于** ``before_filename`` 的期；
    2. ``changed`` 取 ``sha256_after``，``added`` 取 ``sha256_after``/``sha256``；
    3. 均无 ⇒ Phase 1.5 链尾 ⇒ P4 开工前快照 ⇒ Phase 1 基线；
    4. 仍无 ⇒ ``(None, "MISS")``（调用方据此判定「首次纳入」并拒绝）。

    返回 ``(hash, 来源标签)``；来源标签形如 ``PHASE_2_P17:changed``，便于打印。
    """
    reg = _phase_registry()
    idx = next((i for i, (_n, fn) in enumerate(reg) if fn == before_filename), None)
    # reg 是旧→新；取严格早于 before 的部分再逆序（新→旧）。
    older = list(reversed(reg[:idx])) if idx is not None else list(reversed(reg))
    # 明确早于 before 的候选（含 Phase 1.5 链尾，它最早）。
    older.append(("PHASE_1_5", PHASE_1_5_MANIFEST))
    for name, fn in older:
        h, src = _endpoint_in(_read_manifest(fn), rel)
        if h:
            return h, f"{name}:{src}"
    # 兜底一：P4 开工前快照（production_code 区块）。
    snap = (_read_manifest(P4_BASELINE_MANIFEST).get("production_code") or {}).get(rel)
    if isinstance(snap, dict):
        h = str(snap.get("sha256", "") or "").strip()
        if h:
            return h, "P4_PRECHECK"
    # 兜底二：Phase 1 基线。
    ent = _read_manifest(PHASE1_BASELINE_MANIFEST).get(rel)
    if isinstance(ent, dict) and not ent.get("missing"):
        h = str(ent.get("sha256", "") or "").strip()
        if h:
            return h, "PHASE1_BASELINE"
    return None, "MISS"


def add_entry(path: Path, doc: dict, rel: str, reason: str) -> tuple[str, dict]:
    """在 ``doc``（目标清单）**新增**一条 ``rel`` 的登记，返回 ``(区块名, 条目)``。

    路线由**是否存在上期端点**自动决定（不新增任何开关）：

    * **有上期端点** ⇒ ``changed`` 块：
      ``sha256_before`` = 上期端点（:func:`prev_endpoint`，程序化解析、不手抄）、
      ``sha256_after`` = 磁盘当前哈希、``change = "MODIFIED"``。
      **与引入 ``added`` 路线之前的语义逐项一致。**
    * **无上期端点**（**首次纳入守卫**，§17）⇒ ``added`` 块：
      ``sha256`` = 磁盘当前哈希、``covered_by_hash_guard = False``、
      ``change = "ADDED"`` —— 「登记在案」，**下一轮**才正式纳入守卫的参数化列表。

    两条路线都要求 ``reason`` 非空。**只改内存中的 ``doc``，不写盘**。

    失败抛异常（调用方转退出码）：
      * ``FileNotFoundError``：``rel`` 不在磁盘上；
      * ``ValueError``：``reason`` 为空，或 ``rel`` 已在 ``changed``/``added`` 中
        （幂等保护）。
    """
    if not reason or not reason.strip():
        raise ValueError("--reason 理由不得为空")
    f = ROOT / rel
    if not f.is_file():
        raise FileNotFoundError(f"待登记文件不存在：{rel}")
    for block in ("changed", "added"):
        if rel in (doc.get(block) or {}):
            raise ValueError(
                f"{rel} 已在该清单的 {block} 块中（幂等保护）—— "
                f"已列条目的哈希刷新请用 --apply（不要重复新增）"
            )
    disk = _sha256_of(rel)
    before, _src = prev_endpoint(rel, before_filename=path.name)
    if before:
        rec = {
            BEFORE_KEY: before,
            "sha256_after": disk,
            "change": "MODIFIED",
            "reason": reason.strip(),
        }
        doc.setdefault("changed", {})[rel] = rec
        return "changed", rec
    # 无上期端点 ⇒ 首次纳入（§17）：只登记，不当轮纳入守卫参数化列表。
    rec = {
        "sha256": disk,
        "covered_by_hash_guard": False,
        "change": "ADDED",
        "reason": reason.strip(),
    }
    doc.setdefault("added", {})[rel] = rec
    return "added", rec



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


def _detect_eol(raw: bytes) -> str:
    """检测原文件的主流行尾（CRLF 占多 ⇒ CRLF，否则 LF）；空文件用 LF。"""
    crlf = raw.count(b"\r\n")
    lf = raw.count(b"\n") - crlf
    return "\r\n" if crlf > lf else "\n"


def _write_manifest(path: Path, doc: dict) -> None:
    """把清单 ``doc`` 写回磁盘：**先过 frozen-path 门**，再**按原文件行尾**写。

    ⚠️ **必须沿用该文件既有行尾** —— 既**不得**强制改成 LF，也**不得**让 Windows
    把 ``\\n`` 翻成 ``\\r\\n``：两者都会改动**未预期行**的字节。

    本项目 ``.gitattributes`` 明令「**一律不做换行转换**」，且磁盘行尾本就是**混用**的
    （实测：P6 / P11 / P14 / P15 清单为 CRLF，其余为 LF）。把「统一到 LF」夹带进一次
    哈希刷新，就是该项目明令禁止的那种「顺手重塑现状」（统一 EOL 属**独立的哈希迁移轮**）。
    正确做法 = 以 ``newline=""`` 关闭平台转换、手工落该文件的 EOL，
    使「除被刷新的 sha 值外**逐字节不变**」。
    """
    sys.path.insert(0, str(ROOT / "scripts"))
    from quantlab.frozen_preflight import assert_writable  # type: ignore

    rel = path.relative_to(ROOT).as_posix()
    target = assert_writable(rel, intent="AUTHORIZED_CURRENT_ROUND", root=ROOT)
    eol = _detect_eol(path.read_bytes()) if path.is_file() else "\n"
    body = json.dumps(doc, indent=2, ensure_ascii=False) + "\n"
    data = body.replace("\n", eol).encode("utf-8")
    # ``newline=""`` ⇒ 不做任何平台转换，字节完全由我们决定。
    with open(target, "wb") as fh:
        fh.write(data)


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
        _write_manifest(path, doc)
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
    ap.add_argument("--add", action="append", default=[], metavar="PATH",
                    help="在**当期权**清单**新增**条目（可重复）。路线自动：有上期端点 ⇒ "
                         "changed（before=上期端点、after=磁盘）；无 ⇒ added"
                         "（sha256=磁盘、covered_by_hash_guard=false）。"
                         "必须同时给出 --reason。默认 dry-run，--apply 才写盘。")
    ap.add_argument("--reason", default=None,
                    help="--add 的**理由**（必填，写入条目；缺则拒绝）。")
    args = ap.parse_args(argv)

    # ---- 安全检查：--all + --apply = 拒绝 ----
    if args.all and args.apply:
        sys.stderr.write(
            "[refresh] 拒绝：--all 与 --apply 不能同时使用。\n"
            "  批量刷新历史清单会**抹掉每期的字节快照**（= 摧毁守卫链证据）。\n"
            "  如需体检，用 --all --check；如需刷新，用 --phase <P> --apply。\n"
        )
        return 2

    # ---- --add / --reason 的接口约束（先于任何 IO 校验）----
    if args.add:
        if args.all:
            sys.stderr.write("[refresh] 拒绝：--add 与 --all 不能同用（--add 只针对单期）\n")
            return 2
        if not (args.reason and args.reason.strip()):
            sys.stderr.write(
                "[refresh] 拒绝：--add 必须同时给出 --reason（理由必填）。\n"
                "  理由 = 「这个已登记文件为什么在本轮被改」的可审计记录；"
                "空理由 = 无授权证据。\n"
            )
            return 1
    elif args.reason is not None:
        sys.stderr.write("[refresh] 拒绝：--reason 只在配合 --add 时使用\n")
        return 1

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
    # 期名大小写不敏感比较（--phase P18 vs 磁盘推断的 "p18"）—— 否则
    # 「显式指定最新期」会被误判为「历史期」而拒绝（P5-D 实测暴露）。
    is_latest = str(phase_label).lower() == str(latest).lower()
    if (args.apply and phase_label not in ("ALL", "DIRECT")
            and not is_latest and not args.allow_historical):
        sys.stderr.write(
            f"[refresh] 拒绝：{phase_label} 不是最新期（最新 = {latest}）。\n"
            f"  刷新历史期会抹掉其字节快照。若确需，请加 --allow-historical。\n"
        )
        return 2

    # ---- --add：在当期清单新增条目（路线由「有无上期端点」自动决定）----
    if args.add:
        if len(paths) != 1:
            sys.stderr.write("[refresh] 拒绝：--add 需恰好一个目标清单（用 --phase 指定）\n")
            return 2
        p = paths[0]
        if not p.is_file():
            sys.stderr.write(f"[refresh] 清单不存在：{p}\n")
            return 1
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
        except Exception as exc:
            sys.stderr.write(f"[refresh] 解析失败 {p}: {exc}\n")
            return 1
        try:
            entries = []
            for rel in args.add:
                rel_norm = rel.replace("\\", "/")
                block, rec = add_entry(p, doc, rel_norm, args.reason)
                entries.append((block, rel_norm, rec))
        except (ValueError, FileNotFoundError) as exc:
            sys.stderr.write(f"[refresh] --add 失败：{exc}\n")
            return 1
        tag = "已新增" if args.apply else "将新增"
        for block, rel_norm, rec in entries:
            print(f"[refresh] {tag} [{block}] {rel_norm}")
            if block == "changed":
                print(f"        sha256_before: {rec[BEFORE_KEY][:16]}…  (上期端点)")
                print(f"        sha256_after : {rec['sha256_after'][:16]}…  (磁盘)")
            else:
                print(f"        sha256       : {rec['sha256'][:16]}…  (磁盘)")
                print("        covered_by_hash_guard: false  (首次纳入；下一轮才正式纳入守卫)")
            print(f"        reason: {rec['reason']}")
        if not args.apply:
            print("[refresh] dry-run：未写盘（加 --apply 生效）")
            return 0
        _write_manifest(p, doc)
        print(f"[refresh] 已写盘 -> {p.relative_to(ROOT).as_posix()}")
        return 0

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
                     if args.all or (not is_latest and phase_label != "DIRECT")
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
