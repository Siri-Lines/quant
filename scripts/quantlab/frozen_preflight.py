"""写入前防护：frozen-path preflight（协议 §21ter）。

背景（**真实资产损失，不是假设**）
--------------------------------
Phase 2 P13 轮，``scripts/build_manifest.py --universe`` 在首次运行时
**原地覆盖**了 ``data/manifests/manifest.json``，使其 Phase-1 原始字节
**永久丢失**（详见 ``knowledge/phase2-canonical-protocol.md`` §21bis）。
当时的防护方式只有「哈希守卫在测试阶段事后发现」—— 而那意味着
**损坏已经发生、字节已经改变**。

本模块把防护前移到**写盘之前**：任何脚本在写入任何文件之前，先检查
目标路径是否命中「已登记冻结/受保护路径」；命中即**拒绝写入**
（fail-closed），报 ``FrozenPathWriteError``。

判据（与 §5.4 / IR-10 / IR-7 同一原则）
---------------------------------------
**可声明的状态不是状态**：是否允许写入，必须由**系统可读的登记**
（phase 清单里实际登记过的路径）决定，**不得**由调用方自报的布尔值决定。
因此 :func:`assert_writable` 的 ``intent`` 只能是「是否声明为被授权的当期
改动」这一**受控枚举**，且仍需与登记比对。

冻结路径来源（全部为**文件系统上的既成事实**）
--------------------------------------------
1. 所有 phase 清单中出现过的、作为 ``sha256_before`` / ``sha256_after``
   登记过的**路径**（`reports/*-changed-files.json`、`phase15_changed_files.json`、
   `phase1_baseline.json`、`phase2-p4-baseline.json`）；
2. ``locked TRUE_OOS`` 相关路径（``data/processed/OOS/**`` 等协议 §14 产物）；
3. 运行时可注入的额外冻结路径（供测试与未来扩展）。

例外（必须显式声明，不得静默）
------------------------------
* ``intent="AUTHORIZED_CURRENT_ROUND"``：调用方声明「该路径是本轮清单**已授权**
  的改动对象」。**仍需**由清单登记佐证 —— 未登记即拒。
* ``intent="REGENERABLE"``：该路径是**可再生状态**且已被清单显式登记为
  「重新生成」（语义断言替代字节断言，如 §21bis.2）。
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any, Iterable, Literal

__all__ = [
    "FrozenPathWriteError",
    "WriteIntent",
    "repo_root",
    "current_round_manifest",
    "phase_manifest_paths",
    "collect_frozen_paths",
    "locked_oos_paths",
    "is_frozen",
    "assert_writable",
    "guarded_write_text",
    "guarded_write_json",
    "module_version",
]

module_version = "FROZEN-PREFLIGHT-0.1.0"

WriteIntent = Literal["AUTHORIZED_CURRENT_ROUND", "REGENERABLE", "MUST_BE_FROZEN"]


class FrozenPathWriteError(PermissionError):
    """试图写入一个**已登记冻结/受保护**的路径。

    继承 ``PermissionError`` —— 这不是「参数错误」，而是**权限拒绝**：
    该路径受协议保护，写入被 fail-closed 拦下（在 **写盘之前**）。
    """


# ----------------------------------------------------------------------
# 仓储定位
# ----------------------------------------------------------------------


def repo_root() -> Path:
    """返回仓储根（本文件位于 ``<root>/scripts/quantlab/frozen_preflight.py``）。"""
    return Path(__file__).resolve().parents[2]


def _rel(root: Path, path: str | os.PathLike[str]) -> str:
    """把路径规范化为**仓储相对** POSIX 字符串（用于与清单键比对）。

    清单里的键一律是仓储相对 POSIX 路径（如 ``data/manifests/manifest.json``）。
    绝对路径 / 反斜杠 / ``./`` 前缀都要先归一，否则会**漏判**。
    """
    p = Path(path)
    if not p.is_absolute():
        p = root / p
    try:
        rel = p.resolve().relative_to(root.resolve())
    except ValueError:
        # 仓储外路径：frozen 清单不可能登记它，原样返回 POSIX 形态。
        return p.as_posix()
    return rel.as_posix()


# ----------------------------------------------------------------------
# phase 清单 → 冻结路径集合
# ----------------------------------------------------------------------

#: phase 清单文件名（相对 ``reports/``）。
_PHASE_MANIFEST_FILES: tuple[str, ...] = (
    "phase2-p13-changed-files.json",
    "phase2-p12-changed-files.json",
    "phase2-p11-changed-files.json",
    "phase2-p10-changed-files.json",
    "phase2-p9-changed-files.json",
    "phase2-p8-changed-files.json",
    "phase2-p7-changed-files.json",
    "phase2-p6-changed-files.json",
    "phase2-p5-changed-files.json",
    "phase2-p4-changed-files.json",
    "phase15_changed_files.json",
)


def _load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def phase_manifest_paths(root: Path | None = None) -> dict[str, set[str]]:
    """收集「phase 清单登记过的路径」→ {来源清单: {rel, ...}}。

    覆盖：
      * ``changed`` 区块的**键**（= 被登记改动的路径）；
      * ``added`` 区块的**键**；
      * ``regenerated_evidence`` / ``not_modified_evidence`` 中出现的路径字符串
        （两种形态：扁平 str 列表、或 dict 键）；
      * ``phase1_baseline.json`` 的**键**（非 ``missing`` 者）；
      * ``phase2-p4-baseline.json#production_code`` 的**键**。
    """
    root = root or repo_root()
    reports = root / "reports"
    out: dict[str, set[str]] = {}

    def _add(src: str, rel: str) -> None:
        rel = rel.strip().replace("\\", "/")
        if rel:
            out.setdefault(src, set()).add(rel)

    # 1) 各期 changed/added 清单
    for fname in _PHASE_MANIFEST_FILES:
        p = reports / fname
        if not p.is_file():
            continue
        doc = _load_json(p)
        if not isinstance(doc, dict):
            continue
        for block in ("changed", "added"):
            sub = doc.get(block)
            if isinstance(sub, dict):
                for k in sub:
                    _add(fname, k)
        # regenerated / not_modified 证据（可能是扁平 str 列表或 dict 键）
        for block in ("regenerated_evidence", "not_modified_evidence"):
            sub = doc.get(block)
            if isinstance(sub, dict):
                for k in sub:
                    _add(fname, k)
            elif isinstance(sub, list):
                for item in sub:
                    if isinstance(item, str):
                        _add(fname, item)
                    elif isinstance(item, dict):
                        for key in ("path", "rel", "file"):
                            if isinstance(item.get(key), str):
                                _add(fname, item[key])

    # 2) phase1 基线（非 missing 的键）
    p1 = reports / "evaluation" / "phase1_baseline.json"
    if p1.is_file():
        doc = _load_json(p1)
        if isinstance(doc, dict):
            for k, v in doc.items():
                if isinstance(v, dict) and not v.get("missing"):
                    _add("phase1_baseline.json", k)

    # 3) P4 开工前快照
    p4 = reports / "phase2-p4-baseline.json"
    if p4.is_file():
        doc = _load_json(p4)
        if isinstance(doc, dict):
            prod = doc.get("production_code")
            if isinstance(prod, dict):
                for k in prod:
                    _add("phase2-p4-baseline.json", k)

    return out


def locked_oos_paths(root: Path | None = None) -> set[str]:
    """``locked TRUE_OOS`` 相关路径（协议 §14）。

    以 ``data/processed/OOS/**`` 为**目录前缀**保护（该段产物一律不得被
    普通写入脚本改动），外加协议 §22 点名的检查清单文件。
    """
    del root  # 目前为固定前缀集；保留形参以便未来按 manifest 动态扩展
    return {
        "data/processed/OOS",
        "data/processed/OOS/segment_manifest.json",
        # 协议 §22 明确禁止访问/重跑 locked OOS 的相关产物
        "experiments/true_oos_evaluation.json",
        "experiments/oos_ledger.json",
    }


def collect_frozen_paths(
    root: Path | None = None,
    *,
    extra: Iterable[str] | None = None,
) -> set[str]:
    """汇总全部冻结/受保护路径（仓储相对 POSIX）。

    ``extra``：运行时注入的额外冻结路径（测试 / 未来扩展）。
    """
    root = root or repo_root()
    frozen: set[str] = set()
    for paths in phase_manifest_paths(root).values():
        frozen |= paths
    frozen |= locked_oos_paths(root)
    if extra:
        for e in extra:
            frozen.add(_rel(root, e))
    return frozen


# ----------------------------------------------------------------------
# 判定与门
# ----------------------------------------------------------------------


def is_frozen(path: str | os.PathLike[str], *, root: Path | None = None) -> bool:
    """路径是否命中冻结/受保护清单。

    命中规则：
      * **精确**匹配某个冻结 rel；
      * 或路径落在某个**目录型**冻结前缀之下（``data/processed/OOS/**``）。
    """
    root = root or repo_root()
    rel = _rel(root, path)
    frozen = collect_frozen_paths(root)
    if rel in frozen:
        return True
    for f in frozen:
        # 目录前缀保护：f 为目录时，rel 以 "f/" 开头即命中
        if rel.startswith(f.rstrip("/") + "/"):
            return True
    return False


#: 「当前轮」清单文件名。写入前防护默认只认**这一份**清单作为
#: ``AUTHORIZED_CURRENT_ROUND`` 的授权来源 —— 历史轮次的登记**不构成**
#: 对「本轮可以覆盖」的授权（否则任何曾被改过的路径都会永久失去保护）。
#: 需要改变当前轮时，用 :func:`set_current_round_manifest` 显式设置，
#: 或通过 ``CURRENT_ROUND_MANIFEST`` 环境变量指定。
_DEFAULT_CURRENT_ROUND_MANIFEST = "phase2-p15-changed-files.json"


def current_round_manifest() -> str:
    """返回「当前轮」清单文件名（可被环境变量覆盖，供测试注入）。"""
    return os.environ.get(
        "QUANT_CURRENT_ROUND_MANIFEST", _DEFAULT_CURRENT_ROUND_MANIFEST
    )


def _authorized_by_current_round(path: str | os.PathLike[str], *, root: Path) -> bool:
    """路径是否被**当前轮**清单登记为「本轮改动/新增」（``changed`` / ``added``）。

    与 ``_registered_as_regenerable`` 不同：这里**只**看当前轮那一份清单的
    ``changed`` / ``added`` 两块，不看历史轮，也**不看 ``regenerated_evidence``**
    （那是 **REGENERABLE** 的谓词，属另一个 intent）。理由：历史轮的 ``changed``
    记录的是「当时改过它」，不是「以后可以随便改它」；把历史登记也当授权 ⇒
    冻结保护形同虚设。而 ``regenerated_evidence`` 表达的是「它是可再生状态」——
    这是**长期属性**，由 :func:`_registered_as_regenerable` 跨轮扫描，
    **不得**在这里被当作「本轮授权」的证据（否则两个谓词又粘连了）。
    """
    rel = _rel(root, path)
    reports = root / "reports"
    fname = current_round_manifest()
    p = reports / fname
    if not p.is_file():
        return False
    doc = _load_json(p)
    if not isinstance(doc, dict):
        return False
    for block in ("changed", "added"):
        if isinstance(doc.get(block), dict) and rel in doc[block]:
            rec = doc[block][rel]
            return not (isinstance(rec, dict) and rec.get("changed") is False)
    return False


def _registered_as_regenerable(path: str | os.PathLike[str], *, root: Path) -> bool:
    """路径是否在 **任一** phase 清单中被登记为 ``regenerated_evidence``。

    与 :func:`_authorized_by_current_round` **谓词不同**（这是 §21ter.3(b) 的落点）：

      * ``AUTHORIZED_CURRENT_ROUND`` 问的是「**本轮**是否授权改它」—— 授权是
        **一次性**的（改完即失效），故只认当前轮清单；
      * ``REGENERABLE`` 问的是「它是否是**可再生状态**」—— 这是文件的**长期属性**，
        登记一次即长期有效，故跨**所有** phase 清单扫描。

    若把两者混为一谈（都只认当前轮），会得到一个荒谬结果：一个在 P13 被登记为
    「可重新生成」的产物，在 P14 之后**永远无法再被重新生成**。这是实现层对
    §21ter.3(b) 的**误读**，P14 实测发现并修正。
    """
    rel = _rel(root, path)
    reports = root / "reports"
    if not reports.is_dir():
        return False
    for p in sorted(reports.glob("*.json")):
        if "changed-files" not in p.name and "changed_files" not in p.name:
            continue
        doc = _load_json(p)
        if not isinstance(doc, dict):
            continue
        regen = doc.get("regenerated_evidence")
        regen_paths: set[str] = set()
        if isinstance(regen, dict):
            regen_paths = set(regen.keys())
        elif isinstance(regen, list):
            for it in regen:
                if isinstance(it, str):
                    regen_paths.add(it)
                elif isinstance(it, dict):
                    for key in ("path", "rel", "file"):
                        if isinstance(it.get(key), str):
                            regen_paths.add(it[key])
        if rel in {r.replace("\\", "/") for r in regen_paths}:
            return True
    return False


def assert_writable(
    path: str | os.PathLike[str],
    *,
    intent: WriteIntent = "MUST_BE_FROZEN",
    root: Path | None = None,
    extra_frozen: Iterable[str] | None = None,
) -> Path:
    """**写入前门**：断言 ``path`` 可写，否则抛 ``FrozenPathWriteError``。

    语义（**核心不变式**）：
      * 路径**未命中**冻结清单 ⇒ 一律允许（与 ``intent`` 无关）。
        这保护了「写新文件 / 写仓库外输出目录」的常规行为。
      * 路径**命中**冻结清单 ⇒ 必须由 ``intent`` 举证：
          - ``MUST_BE_FROZEN``（默认）：期望不冻结 ⇒ 命中即拒。**最严姿态**，
            普通写入脚本应使用它。
          - ``AUTHORIZED_CURRENT_ROUND``：调用方声明该路径是**当前轮清单**
            已授权的改动对象。若当前轮清单未登记该路径 ⇒ 拒。
          - ``REGENERABLE``：调用方声明该路径是**可再生状态**。**只**要求它在
            **任一** phase 清单中被登记为 ``regenerated_evidence``（长期属性），
            不要求在当前轮 changed/added 中 —— 但仍要求调用方自行完成语义断言
            （如 §21bis.2 的 ``data_version``）。

    「当前轮清单」由 :func:`current_round_manifest` 决定（默认
    ``phase2-p14-changed-files.json``，可被 ``QUANT_CURRENT_ROUND_MANIFEST``
    环境变量覆盖）。**历史轮次的 ``changed`` 登记不构成对本轮写入的授权**
    （否则任何曾被改过的路径都会永久失去保护 —— 这正是 P13-D1 的教训）；
    但历史轮次的 ``regenerated_evidence`` 登记**构成** ``REGENERABLE`` 的长期授权。

    返回解析后的绝对 ``Path``（便于链式使用），**不产生任何副作用**。
    """
    root = root or repo_root()
    rel = _rel(root, path)
    frozen = collect_frozen_paths(root, extra=extra_frozen)
    hits = rel in frozen or any(
        rel.startswith(f.rstrip("/") + "/") for f in frozen
    )

    # **核心不变式**：未命中冻结清单的路径 ⇒ 一律允许写入，与 intent 无关。
    # （intent 只在「命中冻结」时才承担授权举证责任 —— 否则会把每一次
    #  对「新文件 / 仓库外输出」的正常写入都误伤。）
    if not hits:
        return Path(path) if Path(path).is_absolute() else root / path

    if intent == "MUST_BE_FROZEN":
        raise FrozenPathWriteError(
            f"拒绝写入：{rel} 命中「已登记冻结/受保护路径」清单"
            f"（协议 §21ter）。写入前防护在 flush 之前触发 —— "
            f"不允许静默覆盖，也不允许「先写完再让哈希守卫事后发现」。"
            f"若确需改动，请在当期 phase 清单中**显式登记**该路径并改用意式 "
            f"intent='AUTHORIZED_CURRENT_ROUND'。"
        )

    # 命中冻结 + 声称授权/可再生：必须有清单登记佐证。
    # **两个 intent 是两个不同的谓词**（不得合并 —— 见 §21ter.3(a)/(b)）：
    if intent == "REGENERABLE":
        if not _registered_as_regenerable(path, root=root):
            raise FrozenPathWriteError(
                f"拒绝写入：{rel} 命中冻结清单，且声明 intent=REGENERABLE，但**未在"
                f"任何一期 phase 清单中被登记为 regenerated_evidence**"
                f"（协议 §21ter.3(b)：可再生状态的重新生成必须来自系统可读的登记，"
                f"不得自称）。可声明的状态不是状态。"
            )
        return Path(path) if Path(path).is_absolute() else root / path

    # intent == "AUTHORIZED_CURRENT_ROUND"：只认**当前轮**清单（授权一次性）
    if not _authorized_by_current_round(path, root=root):
        raise FrozenPathWriteError(
            f"拒绝写入：{rel} 命中冻结清单，且声明 intent={intent}，但**未在当前轮"
            f" phase 清单（{current_round_manifest()}）中登记**"
            f"（协议 §21ter.3(a)：例外必须来自系统可读的登记，不得自称；"
            f"且历史轮次的登记**不**授权本轮写入 —— 否则任何曾改过的路径将永久"
            f"失去保护）。可声明的状态不是状态。"
        )
    return Path(path) if Path(path).is_absolute() else root / path


# ----------------------------------------------------------------------
# 受门保护的写入原语（脚本应优先使用它们）
# ----------------------------------------------------------------------


def guarded_write_text(
    path: str | os.PathLike[str],
    text: str,
    *,
    intent: WriteIntent = "MUST_BE_FROZEN",
    encoding: str = "utf-8",
    root: Path | None = None,
    extra_frozen: Iterable[str] | None = None,
) -> Path:
    """写文本，但**先**过 frozen-path 门。"""
    target = assert_writable(
        path, intent=intent, root=root, extra_frozen=extra_frozen
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding=encoding)
    return target


def guarded_write_json(
    path: str | os.PathLike[str],
    payload: Any,
    *,
    intent: WriteIntent = "MUST_BE_FROZEN",
    indent: int = 2,
    root: Path | None = None,
    extra_frozen: Iterable[str] | None = None,
) -> Path:
    """写 JSON（UTF-8，indent 2，末尾换行），**先**过 frozen-path 门。"""
    body = json.dumps(payload, indent=indent, ensure_ascii=False) + "\n"
    return guarded_write_text(
        path, body, intent=intent, root=root, extra_frozen=extra_frozen
    )


def sha256_text(text: str) -> str:  # pragma: no cover - 便捷转发
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
