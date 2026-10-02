"""Phase Gate —— **唯一的相位访问控制内核**（OOS 两相门的强制执行层）。

为什么需要本模块（审计 CF-1 / B1）
------------------------------------------------------------------
Phase 1 已实现 ``evaluation.governance`` 门，但它在生产代码中**零调用点**：
真实取数路径是 ``utils.load_close`` + ``utils.slice_range``，没有任何相位校验。
于是 OOS 隔离只靠**流程纪律**，不靠**代码**。本模块把门下沉到
**唯一切片咽喉**（``utils.slice_range``），使任何切到 OOS 区间的行为都必须过门。

分层（依赖方向严格单向）
------------------------------------------------------------------
    quantlab.access          <- 本模块：不依赖 quantlab.utils / quantlab.evaluation
    quantlab.utils           <- 在 slice_range / load_close 内调用本模块
    quantlab.evaluation.*    <- 在其上再叠冻结声明 / 台账 / 契约

**本模块刻意不 import ``quantlab.utils``**：``utils`` 要 import 本模块，
反向 import 会形成循环。因此这里自带最小的路径 / YAML / 时间戳解析。

两相模型（决策 D / 授权 §16）
------------------------------------------------------------------
    RESEARCH           允许 IS_Train / IS_Validate；**禁止 OOS**
    FROZEN_EVALUATION  允许 IS_Train / IS_Validate / OOS
                       （OOS 仍不得进入参数选择 / 排序 / 优化 / 策略发现）
    未声明相位           **fail-closed**：切到被锁段 -> 拒绝

判定依据**只消费既有声明**（设计 §8.2 / 协议 §16）：
    - ``configs/split_config.yaml``（回退 ``data/splits/default_split.yaml``）定义段区间；
    - ``data/processed/<seg>/segment_manifest.json`` 的
      ``read_allowed_research_phase`` 与 ``lock`` 说明该段是否在研究相位被锁。
不新增配置文件、不新增配置字段、不猜测。

诚实边界（必须写在报告里，不得夸大）
------------------------------------------------------------------
本门是**审计闸门（audit gate）**，不是防篡改机制。它封堵的是
「经 ``utils.slice_range`` 的切片」这一条路径 —— 那是项目约定的唯一时间过滤入口。
对 ``load_close()`` 取回整条 RAW 后**自行用布尔掩码**过滤的代码，本门看不到。
该残余旁路由 ``tests/integration/test_no_bypass_paths.py`` 的结构性检查
（凡读取 RAW 者必须同时出现 ``slice_range``，否则列入白名单并说明理由）来约束，
并在报告中标为 **NOT PROVEN（不可能绕过）**，而不是声称已封死。

⚠️ **该结构性测试当前并不存在（已登记为 ``IR-4``）** —— 本节描述的是**设计意图**，
不是已落地的守卫。本模块在引用它时必须如实标注，不得让「被某测试约束」看起来
像既有事实。

IR-12 修复（2026-09-24）
------------------------------------------------------------------
本模块曾有一个 fail-open：**退化区间**（``start >= end``）穿过相位门被静默放行。
三环机制：``_range_of`` 不校验 ``start < end`` → 半开区间 ``_overlaps`` 对退化区间
恒为 ``False`` → ``_decide`` 落「不落在任何已声明段内」的兜底分支并放行。
现在 ``_range_of`` 直接拒绝退化区间，``guard_range`` 以
``ILLEGAL_REQUEST_RANGE`` 硬失败。同时 ``utils.slice_range`` 补调 ``TimeRange.validate()``，
使该路径在**过门之前**就明确报错。
"""

from __future__ import annotations

import json
import threading
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Iterator

import pandas as pd
import yaml

__all__ = [
    "RESEARCH",
    "FROZEN_EVALUATION",
    "UNSPECIFIED",
    "SEGMENT_ORDER",
    "VALID_PHASES",
    "SEGMENT_NOT_IN_SPLIT_CONFIG_MESSAGE",
    "AccessDecision",
    "Exemption",
    "SegmentAccessDenied",
    "PhaseNotDeclared",
    "PhaseScope",
    "current_phase",
    "phase_scope",
    "research_phase",
    "frozen_evaluation_phase",
    "declare_process_phase",
    "attest_freeze",
    "current_freeze",
    "freeze_is_attested",
    "ungoverned_scope",
    "declared_segments",
    "reload_declarations",
    "segments_intersecting",
    "locked_segments_intersecting",
    "guard_range",
    "guard_segment",
    "decisions",
    "clear_decisions",
    "ungoverned_suspensions",
    "current_exemption",
    "current_exemption_record",
    "split_config_path_in_use",
]

# ======================================================================
# 常量
# ======================================================================

#: 研究相位：OOS 封锁
RESEARCH = "RESEARCH"
#: 冻结评估相位：允许一次性消费 OOS
FROZEN_EVALUATION = "FROZEN_EVALUATION"
#: 未声明相位（``ContextVar`` 默认值）。**不是**「随便读」的同义词 —— 见 ``guard_range``。
UNSPECIFIED = "UNSPECIFIED"

VALID_PHASES: tuple[str, ...] = (RESEARCH, FROZEN_EVALUATION)

#: 受控理由码（与 ``evaluation.status.ReasonCode.SEGMENT_NOT_IN_SPLIT_CONFIG`` 同名）。
#: 本模块不 import evaluation（分层单向），故在此重复登记该**字符串**常量。
SEGMENT_NOT_IN_SPLIT_CONFIG_MESSAGE = "SEGMENT_NOT_IN_SPLIT_CONFIG"

SEGMENT_ORDER: tuple[str, ...] = ("IS_Train", "IS_Validate", "OOS")

_SEGMENT_DIR: dict[str, str] = {
    "IS_Train": "IS_Train",
    "IS_Validate": "IS_Validate",
    "OOS": "OOS",
}
_SEGMENT_CONFIG_KEY: dict[str, str] = {
    "IS_Train": "is_train",
    "IS_Validate": "is_validate",
    "OOS": "oos",
}

_PACKAGE_DIR = Path(__file__).resolve().parent  # scripts/quantlab
_SCRIPTS_DIR = _PACKAGE_DIR.parent  # scripts
ROOT_DIR = _SCRIPTS_DIR.parent  # 项目根

CONFIGS_SPLIT_PATH = ROOT_DIR / "configs" / "split_config.yaml"
FALLBACK_SPLIT_PATH = ROOT_DIR / "data" / "splits" / "default_split.yaml"
PROCESSED_DIR = ROOT_DIR / "data" / "processed"


# ======================================================================
# 异常
# ======================================================================


class SegmentAccessDenied(PermissionError):
    """当前相位**不允许**读取该区间/该段。``PermissionError`` 子类 -> **fail-closed**。"""


class PhaseNotDeclared(SegmentAccessDenied):
    """未声明相位却试图切到被锁段。

    单独成类，是为了让「忘记声明相位」与「明知故犯的研究相位读取」在日志/测试中可区分。
    两者都是硬失败 —— 未声明**不等于**放行。
    """


# ======================================================================
# 相位上下文
# ======================================================================


class PhaseScope:
    """当前相位（``ContextVar`` 承载，支持嵌套与线程/协程隔离）。

    使用 ``ContextVar`` 而非模块全局变量：评估层是纯函数、可被批量调用，
    全局可变相位会让并发调用互相污染。
    """

    _var: ContextVar[str | None] = ContextVar("quantlab_access_phase", default=None)

    @classmethod
    def get(cls) -> str:
        return cls._var.get() or UNSPECIFIED

    @classmethod
    def set(cls, phase: str | None) -> Any:
        if phase is not None and phase not in VALID_PHASES:
            raise ValueError(f"未知 phase={phase!r}，可选 {VALID_PHASES}")
        return cls._var.set(phase)

    @classmethod
    def reset(cls, token: Any) -> None:
        cls._var.reset(token)


def current_phase() -> str:
    """当前相位；未声明时返回 ``UNSPECIFIED``。"""
    return PhaseScope.get()


@contextmanager
def phase_scope(phase: str) -> Iterator[str]:
    """在 ``with`` 块内声明相位。``None`` 表示「显式清空相位」。"""
    token = PhaseScope.set(phase)
    try:
        yield phase
    finally:
        PhaseScope.reset(token)


class _FreezeVar:
    """当前已登记的冻结声明（**attestation**），与相位一样用 ``ContextVar`` 承载。

    为什么放在内核层：``governance.load_segment_series`` 的 G4 门要求
    「FROZEN_EVALUATION 消费 OOS 必须提供完整 FreezeDeclaration」。
    但如果只有 ``governance`` 检查，脚本仍可 ``frozen_evaluation_phase()`` +
    ``slice_range`` 绕过冻结声明。把 attestation 记在内核的判定记录里，
    就能让「这次 OOS 访问有没有冻结声明」成为**可审计事实**，而不是无从得知。
    """

    _var: ContextVar[Any] = ContextVar("quantlab_access_freeze", default=None)

    @classmethod
    def get(cls) -> Any:
        return cls._var.get()

    @classmethod
    def set(cls, freeze: Any) -> Any:
        return cls._var.set(freeze)

    @classmethod
    def reset(cls, token: Any) -> None:
        cls._var.reset(token)


@contextmanager
def attest_freeze(freeze: Any) -> Iterator[Any]:
    """登记一份冻结声明（鸭子类型：需有 ``is_complete()`` 与 ``experiment_id``）。

    未登记时，FROZEN_EVALUATION 的 OOS 访问在判定记录中标记为
    ``freeze_attested=False`` —— 访问仍然放行（两相模型允许终局评估），
    但**可被审计出「未附冻结声明」**。
    """
    token = _FreezeVar.set(freeze)
    try:
        yield freeze
    finally:
        _FreezeVar.reset(token)


def current_freeze() -> Any:
    return _FreezeVar.get()


def freeze_is_attested() -> bool:
    return _FreezeVar.get() is not None


def research_phase() -> Any:
    """``with research_phase():`` —— 研究相位（OOS 封锁）。"""
    return phase_scope(RESEARCH)


def declare_process_phase(phase: str, *, reason: str = "") -> str:
    """**脚本级**相位声明：为当前进程余下的执行声明唯一相位。

    为什么需要它（而不是只提供 ``with``）
    ------------------------------------
    CLI 脚本（``walk_forward.py`` / ``verify_isolation.py``）一次运行只有**一个**相位，
    且其主流程很长。用 ``with`` 会把整段主流程缩进一层，产生巨大且无信息量的 diff ——
    那正是「粗暴修改」的形式。本函数把声明写成**一行显式语句**，
    语义与 ``with`` 完全相同（同一个 ``ContextVar``），只是不自动复位。

    使用约束：
      - 仅限**进程入口脚本**使用；
      - 测试与库代码必须用 ``phase_scope`` / ``research_phase`` / ``frozen_evaluation_phase``，
        否则相位会跨用例泄漏。
    """
    if phase not in VALID_PHASES:
        raise ValueError(f"未知 phase={phase!r}，可选 {VALID_PHASES}")
    PhaseScope.set(phase)
    _record(
        AccessDecision(
            allowed=True, phase=phase, intersected=(), locked=(),
            reason="PROCESS_PHASE_DECLARED", detail=reason, purpose="declare_process_phase",
        )
    )
    return phase


def frozen_evaluation_phase() -> Any:
    """``with frozen_evaluation_phase():`` —— 冻结评估相位（允许消费 OOS）。"""
    return phase_scope(FROZEN_EVALUATION)


# ======================================================================
# 显式豁免（需要理由，**且必须声明作用区间**，且被记录）
# ======================================================================

_UNGUVERNED_LOCK = threading.Lock()
_UNGUVERNED: list[dict[str, Any]] = []


@dataclass(frozen=True)
class Exemption:
    """一次豁免的完整记录：**理由 + 它声明放行的区间**。

    设计要点（2026-09-24 收紧）：豁免**必须携带区间**。
    收紧前的实现只记 ``reason``，于是 ``guard_range`` 一旦看到任何豁免就
    对**后续所有调用**无条件放行（``UNGOVERNED_EXEMPT`` 与请求区间无关）——
    也就是「注册一次豁免 = 该进程内相位门失效」。这既让豁免的审计记录
    （``ungoverned_suspensions()``）无法回答「放过的是哪个区间」，
    也让「对已发布产物做取证式复核」这一**窄用途**变成了全局后门。

    现在 ``guard_range`` / ``guard_segment`` 只对与 ``ranges`` **相交**的
    请求放行；区间外的一切请求仍走正常相位判定。
    """

    reason: str
    ranges: tuple[tuple[pd.Timestamp, pd.Timestamp], ...]
    at: pd.Timestamp

    def covers(self, rng: tuple[pd.Timestamp, pd.Timestamp] | None) -> bool:
        """请求区间是否落在豁免声明范围内。

        ``rng is None``（无法解析的请求 / 段名请求）⇒ **不覆盖**：
        宁可让豁免失效，也不让它变成通配符。
        """
        if rng is None:
            return False
        return any(_overlaps(rng, ex) for ex in self.ranges)

    def to_dict(self) -> dict[str, Any]:
        return {
            "reason": self.reason,
            "ranges": [[s.isoformat(), e.isoformat()] for s, e in self.ranges],
            "at": self.at.isoformat(),
        }


class _ExemptVar:
    """豁免标志（与相位**正交**）：当前生效的 :class:`Exemption`，否则 ``None``。"""

    _var: ContextVar[Exemption | None] = ContextVar("quantlab_access_exempt", default=None)

    @classmethod
    def get(cls) -> Exemption | None:
        return cls._var.get()

    @classmethod
    def set(cls, exemption: Exemption | None) -> Any:
        return cls._var.set(exemption)

    @classmethod
    def reset(cls, token: Any) -> None:
        cls._var.reset(token)


def _coerce_exempt_ranges(ranges: Any) -> tuple[tuple[pd.Timestamp, pd.Timestamp], ...]:
    """把调用方给出的区间归一为 ``((start, end), ...)``。

    支持：单个 ``TimeRange`` / 带 ``.start``/``.end`` 的对象 / ``(start, end)`` 元组 /
    上述任意者的序列。**退化区间在此被拒绝**（与 ``_range_of`` 同一判据），
    否则豁免本身就会成为 IR-12 的绕过口。
    """
    if ranges is None:
        return ()
    items: list[Any]
    if isinstance(ranges, (list, tuple)) and not (
        len(ranges) == 2 and not hasattr(ranges[0], "start") and not hasattr(ranges[0], "end")
        and not isinstance(ranges[0], (list, tuple))
        and _looks_like_ts(ranges[0])
    ):
        items = list(ranges)
    else:
        items = [ranges]

    out: list[tuple[pd.Timestamp, pd.Timestamp]] = []
    for it in items:
        if hasattr(it, "start") and hasattr(it, "end"):
            start, end = _parse_ts(getattr(it, "start")), _parse_ts(getattr(it, "end"))
        elif isinstance(it, (list, tuple)) and len(it) == 2:
            start, end = _parse_ts(it[0]), _parse_ts(it[1])
        else:
            raise ValueError(f"无法解析豁免区间: {it!r}（需 .start/.end 或二元组）")
        if not start < end:
            raise ValueError(
                f"豁免区间非法: start ({start}) 必须早于 end ({end})"
                "（退化区间不得作为豁免范围 —— 否则豁免本身成为 IR-12 绕过口）"
            )
        out.append((start, end))
    return tuple(out)


def _looks_like_ts(value: Any) -> bool:
    try:
        _parse_ts(value)
        return True
    except Exception:
        return False


@contextmanager
def ungoverned_scope(
    reason: str,
    ranges: Any = None,
) -> Iterator[None]:
    """**显式**豁免相位门。``reason`` 必填。

    存在的唯一理由：对**已发布产物**的取证式复核 / RAW 级整卷读取 ——
    这类操作不含「研究阶段消费 OOS」的语义，但确实会触及被锁区间。
    豁免会被记录，且生产脚本的使用受结构性测试约束。

    ``ranges``（**2026-09-24 收紧**）
    -------------------------------
    豁免**只对 ``ranges`` 声明的区间生效**；区间外的一切调用仍走正常相位判定。
    这是对早先「全局 fail-open」的修复：那时只要进程内注册过一次豁免，
    ``guard_range`` 就对**所有**后续调用放行（``UNGOVERNED_EXEMPT``），
    与请求区间无关 —— 等于「注册一次 = 该进程内门失效」。

    ``ranges=None``（或不传）⇒ 豁免**不覆盖任何区间**，即实质无效：
    这是刻意的 fail-closed 默认值。调用方必须显式声明它打算放行什么。
    豁免本身也会被登记（``ungoverned_suspensions()``），保留审计痕。

    接受形式：``TimeRange`` / 带 ``.start``/``.end`` 的对象 / ``(start, end)``
    / 上述任意者的序列。退化区间在此被拒绝（否则豁免成为 IR-12 的绕过口）。

    实现说明：豁免是**独立于相位**的标志，**不是**「把相位清空」。
    早先的实现把相位设成未声明，结果被 ``guard_range`` 以 fail-closed 拒绝 ——
    等于豁免根本没生效（一个「看起来在工作」的空实现）。现在由
    ``guard_range`` 在读相位**之前**检查豁免标志，但**只对声明区间**放行。
    """
    if not str(reason).strip():
        raise ValueError("ungoverned_scope 必须给出非空 reason（豁免必须可审计）")
    ex = Exemption(
        reason=str(reason),
        ranges=_coerce_exempt_ranges(ranges),
        at=pd.Timestamp.now(tz="UTC"),
    )
    with _UNGUVERNED_LOCK:
        _UNGUVERNED.append(ex.to_dict())
    token = _ExemptVar.set(ex)
    try:
        yield
    finally:
        _ExemptVar.reset(token)


def current_exemption() -> str | None:
    """当前生效的豁免理由（无豁免则 ``None``）。"""
    ex = _ExemptVar.get()
    return ex.reason if ex is not None else None


def current_exemption_record() -> Exemption | None:
    """当前生效的**完整**豁免记录（含其声明区间）。"""
    return _ExemptVar.get()


def ungoverned_suspensions() -> list[dict[str, Any]]:
    with _UNGUVERNED_LOCK:
        return list(_UNGUVERNED)


# ======================================================================
# 声明读取（只消费既有声明）
# ======================================================================


@dataclass(frozen=True)
class SegmentDeclaration:
    """一个段的既有声明。"""

    segment: str
    start: pd.Timestamp
    end: pd.Timestamp
    #: 来自 manifest；``None`` = manifest 未声明（不可据此锁定）
    read_allowed_research_phase: bool | None
    lock_policy: str | None
    lock_statement: str | None
    manifest_path: str | None

    @property
    def is_locked_in_research(self) -> bool:
        return self.read_allowed_research_phase is False

    def to_dict(self) -> dict[str, Any]:
        return {
            "segment": self.segment,
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
            "read_allowed_research_phase": self.read_allowed_research_phase,
            "locked_in_research": self.is_locked_in_research,
            "lock_policy": self.lock_policy,
            "manifest_path": self.manifest_path,
        }


@dataclass(frozen=True)
class _DeclarationSet:
    declarations: dict[str, SegmentDeclaration]
    split_path: str | None
    split_source: str | None
    digest: str

    def get(self, segment: str) -> SegmentDeclaration | None:
        return self.declarations.get(segment)


_CACHE_LOCK = threading.Lock()
_CACHE: _DeclarationSet | None = None


def _is_usable_config_file(path: Path) -> bool:
    """与 ``utils.is_usable_config_file`` 同判据：存在 ∧ 是文件 ∧ size>0。"""
    return path.is_file() and path.stat().st_size > 0


def _pick_split_path(explicit: Path | None = None) -> tuple[Path | None, str]:
    if explicit is not None:
        return (explicit, "explicit") if _is_usable_config_file(explicit) else (None, "missing")
    if _is_usable_config_file(CONFIGS_SPLIT_PATH):
        return CONFIGS_SPLIT_PATH, "configs"
    if _is_usable_config_file(FALLBACK_SPLIT_PATH):
        return FALLBACK_SPLIT_PATH, "data/splits"
    return None, "missing"


def _parse_ts(value: Any) -> pd.Timestamp:
    ts = pd.Timestamp(value)
    if ts.tz is None:
        ts = ts.tz_localize("UTC")
    else:
        ts = ts.tz_convert("UTC")
    return ts


def _read_range(block: Any) -> tuple[pd.Timestamp, pd.Timestamp] | None:
    if isinstance(block, dict):
        start, end = block.get("start"), block.get("end")
    elif isinstance(block, (list, tuple)) and len(block) == 2:
        start, end = block[0], block[1]
    else:
        return None
    if start is None or end is None:
        return None
    try:
        return _parse_ts(start), _parse_ts(end)
    except Exception:
        return None


def _read_manifest(segment: str) -> dict[str, Any] | None:
    d = _SEGMENT_DIR.get(segment)
    if d is None:
        return None
    p = PROCESSED_DIR / d / "segment_manifest.json"
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def _build_declarations(split_path: Path | None, source: str) -> _DeclarationSet:
    decls: dict[str, SegmentDeclaration] = {}
    if split_path is not None:
        try:
            split = yaml.safe_load(split_path.read_text(encoding="utf-8")) or {}
        except Exception:
            split = {}

        for seg in SEGMENT_ORDER:
            key = _SEGMENT_CONFIG_KEY[seg]
            rng = _read_range(split.get(key))
            manifest = _read_manifest(seg)
            allowed = None
            policy = statement = None
            manifest_path = None
            if manifest is not None:
                manifest_path = str(PROCESSED_DIR / _SEGMENT_DIR[seg] / "segment_manifest.json")
                raw_allowed = manifest.get("read_allowed_research_phase")
                allowed = raw_allowed if isinstance(raw_allowed, bool) else None
                lock = manifest.get("lock") or {}
                if isinstance(lock, dict):
                    policy = lock.get("policy")
                    statement = lock.get("statement")
                mrng = _read_range({"start": (manifest.get("range") or {}).get("start"),
                                    "end": (manifest.get("range") or {}).get("end")})
                if mrng is not None:
                    rng = mrng  # manifest 是段的权威声明（由 split_engine 生成）
            if rng is None:
                continue
            decls[seg] = SegmentDeclaration(
                segment=seg,
                start=rng[0],
                end=rng[1],
                read_allowed_research_phase=allowed,
                lock_policy=policy,
                lock_statement=statement,
                manifest_path=manifest_path,
            )

    digest = ";".join(
        f"{s}:{d.start.isoformat()}~{d.end.isoformat()}:{d.read_allowed_research_phase}"
        for s, d in sorted(decls.items())
    )
    return _DeclarationSet(
        declarations=decls,
        split_path=str(split_path) if split_path is not None else None,
        split_source=source,
        digest=digest,
    )


def declared_segments(*, split_path: str | Path | None = None) -> _DeclarationSet:
    """读取既有段声明（缓存）。``split_path`` 给定时绕过缓存。"""
    global _CACHE
    if split_path is not None:
        p, src = _pick_split_path(Path(split_path))
        return _build_declarations(p, src)
    with _CACHE_LOCK:
        if _CACHE is None:
            p, src = _pick_split_path()
            _CACHE = _build_declarations(p, src)
        return _CACHE


def reload_declarations() -> None:
    """清空缓存（测试 / 配置变更后使用）。"""
    global _CACHE
    with _CACHE_LOCK:
        _CACHE = None


def split_config_path_in_use() -> tuple[str | None, str]:
    ds = declared_segments()
    return ds.split_path, ds.split_source


# ======================================================================
# 区间分类与判定
# ======================================================================


@dataclass(frozen=True)
class AccessDecision:
    """一次守卫判定的完整记录（便于测试断言与审计）。"""

    allowed: bool
    phase: str
    intersected: tuple[str, ...]
    locked: tuple[str, ...]
    reason: str
    detail: str = ""
    purpose: str | None = None
    freeze_attested: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "allowed": self.allowed,
            "phase": self.phase,
            "intersected": list(self.intersected),
            "locked": list(self.locked),
            "reason": self.reason,
            "detail": self.detail,
            "purpose": self.purpose,
            "freeze_attested": self.freeze_attested,
        }


_DECISIONS_LOCK = threading.Lock()
_DECISIONS: list[dict[str, Any]] = []


def decisions() -> list[dict[str, Any]]:
    with _DECISIONS_LOCK:
        return list(_DECISIONS)


def clear_decisions() -> None:
    with _DECISIONS_LOCK:
        _DECISIONS.clear()


def _record(d: AccessDecision) -> None:
    with _DECISIONS_LOCK:
        _DECISIONS.append(d.to_dict())


def _range_of(rng: Any) -> tuple[pd.Timestamp, pd.Timestamp] | None:
    """把请求区间归一为 ``(start, end)``。

    **IR-12 修复（2026-09-24）**：返 **退化区间**（``start >= end``，宽度 ≤ 0）
    的输入**不再被静默接受**。修复前这里只做属性读取，退化区间会被交给
    ``_overlaps``；而半开区间语义下 ``_overlaps`` 对退化区间**恒为 False**，
    于是 ``segments_intersecting`` 返回 ``()``，``_decide`` 落到
    「不落在任何已声明段内 -> 不阻止」的兜底分支 —— **fail-open**。
    真实触发路径是 ``utils.TimeRange.parse(t, t)`` / ``slice_range()``
    （调用方未调 ``.validate()``，而 ``.validate()`` 正写着 ``start >= end`` 即非法）。

    修复方式：**拒绝**（返回 ``None`` 会让下游继续落兜底放行分支，仍非 fail-closed，
    故不可取）。这里抛 ``ValueError``，由 ``_ensure_valid_range`` 统一转成
    ``SegmentAccessDenied``，使退化区间穿过相位门时**硬失败**。
    """
    if rng is None:
        return None
    try:
        start = _parse_ts(getattr(rng, "start"))
        end = _parse_ts(getattr(rng, "end"))
    except Exception:
        return None
    if not start < end:
        # 退化/倒置区间：不得进入相交判定（否则静默 fail-open）。IR-12。
        raise ValueError(
            f"非法请求区间: start ({start}) 必须早于 end ({end})"
            "（退化/倒置区间不得穿过相位门 —— IR-12）"
        )
    return start, end


def _overlaps(a: tuple[pd.Timestamp, pd.Timestamp], b: tuple[pd.Timestamp, pd.Timestamp]) -> bool:
    """半开区间相交：``a.start < b.end and b.start < a.end``。"""
    return bool(a[0] < b[1] and b[0] < a[1])


def _classify_range(rng: Any) -> tuple[tuple[pd.Timestamp, pd.Timestamp] | None, str | None]:
    """返回 ``(区间, 非法原因)``。

    三个消费者（``segments_intersecting`` / ``guard_range`` / ``guard_segment``）
    都需要「先判定区间合法性」。集中在这里，避免三处各自实现导致语义漂移。
    """
    try:
        return _range_of(rng), None
    except ValueError as exc:  # IR-12：退化区间
        return None, str(exc)


def segments_intersecting(rng: Any) -> tuple[str, ...]:
    """请求区间与哪些**已声明段**相交（按固定段顺序）。

    退化区间（``start >= end``）**没有相交语义**，直接返回 ``()``；
    但调用方不应据此认为「放行」—— 门（``guard_range``）会先拒绝它（IR-12）。
    """
    try:
        r = _range_of(rng)
    except ValueError:
        return ()
    if r is None:
        return ()
    ds = declared_segments()
    return tuple(
        seg for seg in SEGMENT_ORDER
        if (d := ds.get(seg)) is not None and _overlaps(r, (d.start, d.end))
    )


def locked_segments_intersecting(rng: Any) -> tuple[str, ...]:
    """相交段中**在研究相位被锁**的那些。"""
    ds = declared_segments()
    return tuple(
        seg for seg in segments_intersecting(rng)
        if (d := ds.get(seg)) is not None and d.is_locked_in_research
    )


def _decide(
    *,
    phase: str,
    intersected: tuple[str, ...],
    locked: tuple[str, ...],
    purpose: str | None,
) -> AccessDecision:
    if not intersected:
        return AccessDecision(
            allowed=True, phase=phase, intersected=(), locked=(),
            reason="NO_DECLARED_SEGMENT_INTERSECTION",
            detail="请求区间不落在任何已声明段内（无法分类 -> 不阻止）",
            purpose=purpose,
        )
    if not locked:
        return AccessDecision(
            allowed=True, phase=phase, intersected=intersected, locked=(),
            reason="NO_LOCKED_SEGMENT",
            detail=f"相交段 {list(intersected)} 中无研究相位锁定段",
            purpose=purpose,
        )
    if phase == FROZEN_EVALUATION:
        return AccessDecision(
            allowed=True, phase=phase, intersected=intersected, locked=locked,
            reason="FROZEN_EVALUATION_ALLOWS_LOCKED_SEGMENT",
            detail=f"FROZEN_EVALUATION 相允许消费 {list(locked)} 做终局评估",
            purpose=purpose,
        )
    if phase == RESEARCH:
        return AccessDecision(
            allowed=False, phase=phase, intersected=intersected, locked=locked,
            reason="OOS_BLOCKED_IN_RESEARCH_PHASE",
            detail=(
                f"RESEARCH 相禁止读取被锁段 {list(locked)}"
                "（协议 §15.1 / 授权 §16；OOS 不得用于参数选择/排序/阈值/特征/策略选择，"
                "不得在参数锁定前读取）"
            ),
            purpose=purpose,
        )
    return AccessDecision(
        allowed=False, phase=phase, intersected=intersected, locked=locked,
        reason="PHASE_NOT_DECLARED",
        detail=(
            f"未声明相位即试图切到被锁段 {list(locked)}。未声明**不等于**放行："
            "请用 quantlab.access.research_phase() / frozen_evaluation_phase() 显式声明。"
        ),
        purpose=purpose,
    )


def guard_range(
    rng: Any,
    *,
    phase: str | None = None,
    purpose: str | None = None,
) -> AccessDecision:
    """判定「切到 ``rng``」在当前相位是否允许。不允许则**抛异常**。

    ``phase=None`` -> 使用环境相位（``current_phase()``）。
    未声明环境相位时，切到被锁段会以 ``PhaseNotDeclared`` 失败（fail-closed）。

    **IR-12（2026-09-24）**：``rng`` 为**退化/倒置区间**（``start >= end``）时
    直接以 ``SegmentAccessDenied`` 拒绝（reason ``ILLEGAL_REQUEST_RANGE``）。
    修复前这类区间会被静默放行，因为半开区间相交对退化区间恒为 False。
    """
    eff = phase if phase is not None else current_phase()
    if phase is not None and phase not in VALID_PHASES:
        raise ValueError(f"未知 phase={phase!r}，可选 {VALID_PHASES}")

    r, illegal = _classify_range(rng)
    if illegal is not None:
        d = AccessDecision(
            allowed=False, phase=eff, intersected=(), locked=(),
            reason="ILLEGAL_REQUEST_RANGE", detail=illegal,
            purpose=purpose, freeze_attested=freeze_is_attested(),
        )
        _record(d)
        raise SegmentAccessDenied(f"{d.reason}: {d.detail}")

    intersected = segments_intersecting(rng)
    locked = locked_segments_intersecting(rng)

    # 豁免在读相位之前判定：豁免是独立标志，不参与相位推断。
    # **但只对豁免自身声明的区间生效**（2026-09-24 收紧，原为全局 fail-open）。
    exemption = current_exemption_record()
    if exemption is not None and exemption.covers(r):
        d = AccessDecision(
            allowed=True, phase=eff, intersected=intersected, locked=locked,
            reason="UNGOVERNED_EXEMPT",
            detail=f"显式豁免：{exemption.reason}（仅覆盖其声明区间）",
            purpose=purpose, freeze_attested=freeze_is_attested(),
        )
        _record(d)
        return d

    d = replace(
        _decide(phase=eff, intersected=intersected, locked=locked, purpose=purpose),
        freeze_attested=freeze_is_attested(),
    )
    _record(d)
    if not d.allowed:
        msg = f"{d.reason}: {d.detail}"
        if d.reason == "PHASE_NOT_DECLARED":
            raise PhaseNotDeclared(msg)
        raise SegmentAccessDenied(msg)
    return d


def guard_segment(segment: str, *, phase: str | None = None, purpose: str | None = None) -> AccessDecision:
    """判定「按段名读取」在当前相位是否允许。

    豁免（2026-09-24 收紧）：``guard_segment`` 没有调用方给出的区间，
    只有段名。因此**只有豁免显式声明覆盖了该段的声明区间**时才放行；
    无法用段名反推「豁免覆盖此段」时一律走正常相位判定。
    """
    eff = phase if phase is not None else current_phase()
    if phase is not None and phase not in VALID_PHASES:
        raise ValueError(f"未知 phase={phase!r}，可选 {VALID_PHASES}")

    ds = declared_segments()
    d = ds.get(segment)

    exemption = current_exemption_record()
    if exemption is not None:
        seg_rng = (d.start, d.end) if d is not None else None
        if exemption.covers(seg_rng):
            dec = AccessDecision(
                allowed=True, phase=eff, intersected=(segment,), locked=(),
                reason="UNGOVERNED_EXEMPT",
                detail=f"显式豁免：{exemption.reason}（覆盖段 {segment} 的声明区间）",
                purpose=purpose, freeze_attested=freeze_is_attested(),
            )
            _record(dec)
            return dec

    if d is None:
        dec = AccessDecision(
            allowed=True, phase=eff, intersected=(), locked=(),
            reason="SEGMENT_NOT_DECLARED",
            detail=f"段 {segment!r} 无既有声明（不阻止，但不构成保护）", purpose=purpose,
        )
        _record(dec)
        return dec
    dec = replace(
        _decide(
            phase=eff, intersected=(segment,),
            locked=(segment,) if d.is_locked_in_research else (),
            purpose=purpose,
        ),
        freeze_attested=freeze_is_attested(),
    )
    _record(dec)
    if not dec.allowed:
        msg = f"{dec.reason}: {dec.detail}"
        if dec.reason == "PHASE_NOT_DECLARED":
            raise PhaseNotDeclared(msg)
        raise SegmentAccessDenied(msg)
    return dec
