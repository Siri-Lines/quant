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
#:
#: **必须覆盖到最新一期**。此前本列表停在 ``P13``，导致 P14 起引入的
#: ``write_before_protection``（§21ter 覆盖登记）**从未被读入** ⇒
#: （a）那些脚本既不在 frozen 集合里，写前门认不出它们；
#: （b）P14 清单里 ``wired_scripts``/``reviewed_exclusions`` 的登记形同虚设。
#: Step 2 修复：补齐 P14–P18。（这是「登记写了但没人读」类静默失效，
#: 与 IR-3「读不存在的列」同源。）
#:
#: **本元组由 :data:`_PHASE_REGISTRY` 派生**（Step 2 收口，2026-10-02）——
#: 见下方登记表。此处保留元组形态只是为了既有调用点少改。
_PHASE_MANIFEST_FILES: tuple[str, ...] = (
    "phase2-p18-changed-files.json",
    "phase2-p17-changed-files.json",
    "phase2-p16-changed-files.json",
    "phase2-p15-changed-files.json",
    "phase2-p14-changed-files.json",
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


# ---------------------------------------------------------------------------
# 期次登记表 —— **全项目唯一来源**
# ---------------------------------------------------------------------------
#: ``(期名, 清单文件名, 是否 Phase 2)``，**从旧到新**排列（与
#: ``tests/regression/test_wfo_regression.py::_PHASE_REGISTRY`` 同构）。
#:
#: ⚠️ **加一期只改这里**（加一行）。下列全部由它派生：
#:   * :func:`latest_phase_manifest`（「当前轮」清单 = **本表最后一项**）；
#:   * 守卫测试的 ``_PHASE_ORDER_NEWEST_LAST`` / ``_authorized_change`` /
#:     ``_prev_endpoint_hash`` / 覆盖集扫描。
#:
#: **不含 Phase 1.5** —— 它与 P4–P18 不是同一条链（在 P4 之前，且其清单
#: 无 ``added`` 区块、条目结构不同）。加入会让 ``_SCAN_PHASES`` 扫到字符串
#: 条目而崩（实测）。
_PHASE_REGISTRY: tuple[tuple[str, str, bool], ...] = (
    ("PHASE_2_P4", "phase2-p4-changed-files.json", True),
    ("PHASE_2_P5", "phase2-p5-changed-files.json", True),
    ("PHASE_2_P6", "phase2-p6-changed-files.json", True),
    ("PHASE_2_P7", "phase2-p7-changed-files.json", True),
    ("PHASE_2_P8", "phase2-p8-changed-files.json", True),
    ("PHASE_2_P9", "phase2-p9-changed-files.json", True),
    ("PHASE_2_P10", "phase2-p10-changed-files.json", True),
    ("PHASE_2_P11", "phase2-p11-changed-files.json", True),
    ("PHASE_2_P12", "phase2-p12-changed-files.json", True),
    ("PHASE_2_P13", "phase2-p13-changed-files.json", True),
    ("PHASE_2_P14", "phase2-p14-changed-files.json", True),
    ("PHASE_2_P15", "phase2-p15-changed-files.json", True),
    ("PHASE_2_P16", "phase2-p16-changed-files.json", True),
    ("PHASE_2_P17", "phase2-p17-changed-files.json", True),
    ("PHASE_2_P18", "phase2-p18-changed-files.json", True),
)

#: Phase 1.5 的清单文件名（**不在** :data:`_PHASE_REGISTRY` 内）。
_PHASE_1_5_MANIFEST = "phase15_changed_files.json"



def _load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _looks_like_file_entry(s: str) -> bool:
    """``regenerated_evidence`` / ``not_modified_evidence`` 中，条目是否为**文件**。

    见 :func:`phase_manifest_paths` 的说明：这两块是证据叙述，其中的**目录**
    条目（``data/raw/binance/futures``）表达「该范围内的资产未被改动」，
    **不是**冻结名录；把目录登记进冻结集会让合法写入方（如
    ``download_data.py``）fail-closed。故只收「看起来是文件」的条目。

    判据刻意**保守**（宁可少收，不可错收）：
      * 含空格或中文标点 ⇒ 是叙述句，跳过；
      * 末段带 ``.`` 且后缀非空 ⇒ 视为文件（``.json`` / ``.parquet`` / ``.py``…）；
      * 其余（无后缀、以 ``/`` 结尾）⇒ 视为目录，跳过。
    """
    s = s.strip()
    if not s or " " in s:
        return False
    tail = s.rsplit("/", 1)[-1]
    if "." not in tail or tail.startswith("."):
        return False
    return bool(tail.rsplit(".", 1)[-1])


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
        # §21ter 覆盖登记：``wired_scripts`` 是**已接线的写盘脚本**，
        # ``reviewed_exclusions`` 是**经审查的例外**（键为路径）；两者都是
        # 冻结清单的组成部分，必须计入 frozen 集合 —— 否则这些脚本会
        # 「自己绕过自己」（写前门认不出它们 = 保护形同虚设）。
        # **缺块视为空集**（历史清单在 §21ter 引入前不存在该块）：
        # 这是「不存在 ⇒ 未登记」，不是「登记了空」——语义等价，都表示
        # 「没有脚本经此清单接线」，故一律按空集处理，不因缺块而报错。
        wbp = doc.get("write_before_protection")
        if isinstance(wbp, dict):
            for entry in (wbp.get("wired_scripts") or []):
                if isinstance(entry, str):
                    _add(fname, entry)
            excl = wbp.get("reviewed_exclusions")
            if isinstance(excl, dict):
                for k in excl:
                    _add(fname, k)
            elif isinstance(excl, list):
                for entry in excl:
                    if isinstance(entry, str):
                        _add(fname, entry)
                    elif isinstance(entry, dict) and isinstance(entry.get("path"), str):
                        _add(fname, entry["path"])
        # regenerated / not_modified 证据（可能是扁平 str 列表或 dict 键）
        #
        # **只登记「文件」形态的条目**。这两块是**证据叙述**，不是冻结名录；
        # 其中出现的**目录**条目表达的是「该目录下的资产未被改动」的**范围
        # 陈述**（如 P15 的 ``data/raw/binance/futures``），**不是**「把该目录
        # 冻结为只读」。若照单全收，会得到反向效果：把 RAW 目录冻住 ⇒
        # ``download_data.py``（RAW 的**唯一**合法写入方）反而写不了自己的
        # 领域 —— 与「RAW 是唯一事实来源、只由 download_data.py 独写」的铁律
        # 直接冲突（P16 起 ``data/raw/binance/futures`` 会让该脚本 fail-closed）。
        # 判据：带扩展名（``.json``/``.parquet``/…）视为文件；无扩展名视为
        # 目录/叙述 ⇒ 跳过。``changed``/``added`` 才是**权威**冻结名录，
        # 那两块不做此过滤（登记即冻结）。
        for block in ("regenerated_evidence", "not_modified_evidence"):
            sub = doc.get(block)
            if isinstance(sub, dict):
                for k in sub:
                    if _looks_like_file_entry(k):
                        _add(fname, k)
            elif isinstance(sub, list):
                for item in sub:
                    if isinstance(item, str):
                        if _looks_like_file_entry(item):
                            _add(fname, item)
                    elif isinstance(item, dict):
                        for key in ("path", "rel", "file"):
                            if isinstance(item.get(key), str) \
                                    and _looks_like_file_entry(item[key]):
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
#: 或通过 ``QUANT_CURRENT_ROUND_MANIFEST`` 环境变量指定。
#:
#: **本常量已废弃**（Step 2，2026-10-02）：它此前被硬编码为
#: ``phase2-p15-changed-files.json`` 且**从未随期次推进**（P16/P17/P18 都已
#: 不是「当前轮」）。后果有二：
#:   1. 任何新一期（如 P18）登记的授权，在默认环境下**永远不被承认**；
#:   2. 更隐蔽的是，一旦 P15 清单本身被后续机制读取/校验，其端点会出现
#:      「陈旧」错觉。
#: 现改为**从 :data:`_PHASE_REGISTRY` 的最后一项派生**（见
#: :func:`latest_phase_manifest`）。保留本常量仅为向后兼容（外部若显式
#: 引用它，仍得到严格的安全姿态：只认那一期）。新代码请用
#: :func:`current_round_manifest`。
_DEFAULT_CURRENT_ROUND_MANIFEST = "phase2-p15-changed-files.json"


def latest_phase_manifest() -> str | None:
    """最新一期的 phase 清单文件名 = :data:`_PHASE_REGISTRY` 的**最后一项**。

    **不扫描目录、不做通配匹配**：期次只能由显式登记表决定。
    这样「当前轮」随登记表推进，且**无法被仓库里凭空出现的文件劫持** ——
    若用 ``glob``，任何被意外放入 ``reports/`` 的 ``phase2-p99-*.json``
    都会立刻成为「当前轮」，从而获得对受保护文件的写入授权（伪造攻击面）。

    登记表按「从旧到新」维护，故取末项（若为空则返回 ``None``）。
    """
    if not _PHASE_REGISTRY:
        return None
    return _PHASE_REGISTRY[-1][1]


def current_round_manifest() -> str:
    """返回「当前轮」清单文件名。

    优先级（**fail-closed**）：
      1. 环境变量 ``QUANT_CURRENT_ROUND_MANIFEST`` —— 显式注入（测试/CI）；
      2. :func:`latest_phase_manifest`：:data:`_PHASE_REGISTRY` 最后一项；
      3. 兜底：:data:`_DEFAULT_CURRENT_ROUND_MANIFEST`（严格的安全姿态）。

    从登记表派生是必需的：此前该值被硬编码为 P15 且从不推进，导致
    P16/P17/P18 的授权登记在默认环境下**永不生效**（授权「写了没人认」）。

    **fail-closed 保证**：本函数**永不因仓库内容而放宽**——
      * 登记表为空 ⇒ 退回 :data:`_DEFAULT_CURRENT_ROUND_MANIFEST`（P15，
        **更旧**、授权面**更窄**）；
      * 委托返回 ``None`` ⇒ 同上；
      * 任何异常 ⇒ 同上。
    即：读不到登记表时，授权**收缩**而非扩张。
    """
    env = os.environ.get("QUANT_CURRENT_ROUND_MANIFEST")
    if env:
        return env
    try:
        latest = latest_phase_manifest()
    except Exception:
        latest = None
    return latest or _DEFAULT_CURRENT_ROUND_MANIFEST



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
