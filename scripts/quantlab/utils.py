"""quant-lab 公共工具模块。

集中处理：
  - 路径解析（禁止在其他脚本里硬编码路径）
  - YAML 配置加载
  - timeframe -> pandas offset / Timedelta 映射（禁止硬编码 bars_per_day，协议 §18）
  - UTC 时间戳标准化（协议 §17）
  - 半开区间 [start, end) 语义
  - RAW parquet 定位与只读加载

硬性约束：
  - 本模块只读 RAW，永不写入 / 修改 / 删除 RAW。
  - ``slice_range`` 是**唯一的相位门执行点**（Phase 1.5 / 审计 CF-1）：
    任何切到被锁段（OOS）的调用都必须先过 ``quantlab.access`` 的相位门。
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Iterator

import pandas as pd
import yaml

from . import access as _access

# ----------------------------------------------------------------------
# 路径
# ----------------------------------------------------------------------

# scripts/quantlab/utils.py -> scripts/quantlab -> scripts -> 项目根
PACKAGE_DIR = Path(__file__).resolve().parent
SCRIPTS_DIR = PACKAGE_DIR.parent
ROOT_DIR = SCRIPTS_DIR.parent

DEFAULT_CONFIG_PATH = ROOT_DIR / "data" / "config.yaml"
DEFAULT_SPLIT_PATH = ROOT_DIR / "data" / "splits" / "default_split.yaml"
DEFAULT_WF_PATH = ROOT_DIR / "data" / "splits" / "wf_config.yaml"

# ----------------------------------------------------------------------
# 配置体系迁移（2026-09-22）：configs/ 为首选，data/splits/ 为回退
# ----------------------------------------------------------------------
# 协议附录 H「配置文件规范」规定项目配置放 configs/。
# 迁移期两套并存：优先 configs/，若不存在或为 0 字节则回退 data/splits/。
# 只改「读哪个文件」，不改任何值、不改任何计算逻辑。
CONFIGS_DIR = ROOT_DIR / "configs"
CONFIGS_SPLIT_PATH = CONFIGS_DIR / "split_config.yaml"
CONFIGS_WF_PATH = CONFIGS_DIR / "wf_config.yaml"


def resolve_path(value: str | os.PathLike[str]) -> Path:
    """配置路径 -> 绝对 Path。相对路径相对项目根目录。"""
    p = Path(value)
    if p.is_absolute():
        return p
    return (ROOT_DIR / p).resolve()


def load_yaml(path: str | os.PathLike[str]) -> dict[str, Any]:
    p = resolve_path(path)
    if not p.is_file():
        raise FileNotFoundError(f"配置文件不存在: {p}")
    with p.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"配置文件顶层必须是 mapping: {p}")
    return data


def load_config(path: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    """加载 data/config.yaml。"""
    return load_yaml(path or DEFAULT_CONFIG_PATH)


def is_usable_config_file(path: str | os.PathLike[str]) -> bool:
    """配置文件是否「可用」：存在、是文件、且 > 0 字节。

    迁移期判据 —— 0 字节文件视为「未填写」，应回退到旧配置。
    """
    p = Path(path)
    if not p.is_absolute():
        p = ROOT_DIR / p
    try:
        return p.is_file() and p.stat().st_size > 0
    except OSError:
        return False


def resolve_config_path(
    explicit: str | os.PathLike[str] | None,
    preferred: str | os.PathLike[str],
    fallback: str | os.PathLike[str],
) -> tuple[Path, str]:
    """决定实际读取哪个配置文件，返回 (路径, 来源标签)。

    优先级：
      1. 显式传入的路径（若不可用则直接报错，避免静默改读别的文件）
      2. preferred（configs/ 下）
      3. fallback（data/splits/ 下）

    来源标签取值：``"explicit"`` / ``"configs"`` / ``"data/splits"``。
    """
    if explicit is not None:
        p = resolve_path(explicit)
        if not is_usable_config_file(p):
            raise FileNotFoundError(
                f"显式指定的配置文件不可用（不存在或为 0 字节）: {p}"
            )
        return p, "explicit"

    pref = Path(preferred)
    if is_usable_config_file(pref):
        return pref.resolve(), "configs"

    fb = Path(fallback)
    if is_usable_config_file(fb):
        return fb.resolve(), "data/splits"

    raise FileNotFoundError(
        "找不到可用的配置文件："
        f"preferred={pref}（不存在或为 0 字节），"
        f"fallback={fb}（不存在或为 0 字节）"
    )


def load_split_config(path: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    """加载切分配置：优先 configs/split_config.yaml，回退 data/splits/default_split.yaml。"""
    resolved, _source = resolve_config_path(path, CONFIGS_SPLIT_PATH, DEFAULT_SPLIT_PATH)
    return load_yaml(resolved)


def load_split_config_with_source(
    path: str | os.PathLike[str] | None = None,
) -> tuple[dict[str, Any], Path, str]:
    """同上，但额外返回 (配置, 实际路径, 来源标签)，供报告与审计使用。"""
    resolved, source = resolve_config_path(path, CONFIGS_SPLIT_PATH, DEFAULT_SPLIT_PATH)
    return load_yaml(resolved), resolved, source


def load_wf_config(path: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    """加载 walk-forward 配置：优先 configs/wf_config.yaml，回退 data/splits/wf_config.yaml。"""
    resolved, _source = resolve_config_path(path, CONFIGS_WF_PATH, DEFAULT_WF_PATH)
    return load_yaml(resolved)


def load_wf_config_with_source(
    path: str | os.PathLike[str] | None = None,
) -> tuple[dict[str, Any], Path, str]:
    """同上，但额外返回 (配置, 实际路径, 来源标签)。"""
    resolved, source = resolve_config_path(path, CONFIGS_WF_PATH, DEFAULT_WF_PATH)
    return load_yaml(resolved), resolved, source


# ----------------------------------------------------------------------
# 三段切分字段兼容（is_train / is_validate / oos  <->  is / oos）
# ----------------------------------------------------------------------

# 规范名 -> 允许的别名（按优先级）
SPLIT_SEGMENT_ALIASES: dict[str, tuple[str, ...]] = {
    "is_train": ("is_train", "is"),
    "is_validate": ("is_validate", "validate", "is_val"),
    "oos": ("oos",),
}


def get_split_segment(
    split: dict[str, Any], canonical: str
) -> tuple[dict[str, Any] | None, str | None]:
    """从切分配置里取出某个逻辑段，兼容旧字段名。

    返回 ``(段字典, 命中的实际键名)``；不存在则 ``(None, None)``。

    兼容表：
      - ``is_train``     <- ``is_train`` | ``is``
      - ``is_validate``  <- ``is_validate`` | ``validate`` | ``is_val``
      - ``oos``          <- ``oos``

    注意：只做**键名兼容**，不改变任何日期值，也不改变半开区间语义。
    """
    for alias in SPLIT_SEGMENT_ALIASES.get(canonical, (canonical,)):
        block = split.get(alias)
        if isinstance(block, dict) and "start" in block and "end" in block:
            return block, alias
    return None, None


def parse_split_segments(
    split: dict[str, Any],
) -> tuple[dict[str, "TimeRange"], dict[str, str]]:
    """把切分配置解析成 ``{规范名: TimeRange}`` 与 ``{规范名: 实际键名}``。

    只解析**存在**的段；缺失的段不出现在结果里。不抛异常，由调用方校验。
    """
    ranges: dict[str, TimeRange] = {}
    keys: dict[str, str] = {}
    for canonical in SPLIT_SEGMENT_ALIASES:
        block, actual_key = get_split_segment(split, canonical)
        if block is None:
            continue
        try:
            ranges[canonical] = TimeRange.parse(block["start"], block["end"])
            keys[canonical] = actual_key or canonical
        except Exception:
            continue
    return ranges, keys


def ensure_dir(path: str | os.PathLike[str]) -> Path:
    p = resolve_path(path)
    p.mkdir(parents=True, exist_ok=True)
    return p


def report_path(config: dict[str, Any], name: str) -> Path:
    reports_dir = resolve_path(config.get("paths", {}).get("reports_dir", "reports"))
    return reports_dir / name


def manifests_dir(config: dict[str, Any]) -> Path:
    d = resolve_path(config.get("paths", {}).get("manifests_dir", "data/manifests"))
    d.mkdir(parents=True, exist_ok=True)
    return d


# ----------------------------------------------------------------------
# timeframe（协议 §18：禁止硬编码 96）
# ----------------------------------------------------------------------

TIMEFRAME_TO_PANDAS: dict[str, str] = {
    "1m": "1min",
    "3m": "3min",
    "5m": "5min",
    "15m": "15min",
    "30m": "30min",
    "1h": "1h",
    "2h": "2h",
    "4h": "4h",
    "6h": "6h",
    "8h": "8h",
    "12h": "12h",
    "1d": "1D",
    "3d": "3D",
    "1w": "1W",
}

_UNIT_MINUTES = {"m": 1, "h": 60, "d": 1440, "w": 10080}


def timeframe_to_timedelta(timeframe: str) -> pd.Timedelta:
    """timeframe -> pd.Timedelta。支持 <数字><单位>，单位 m/h/d/w。"""
    tf = str(timeframe).strip()
    if tf == "1M":  # 月线特殊处理
        return pd.Timedelta(days=30)
    unit = tf[-1]
    number = tf[:-1]
    if unit not in _UNIT_MINUTES or not number.isdigit():
        raise ValueError(f"无法解析 timeframe: {timeframe!r}")
    return pd.Timedelta(minutes=int(number) * _UNIT_MINUTES[unit])


def timeframe_to_offset(timeframe: str) -> str:
    """timeframe -> pandas resample offset alias。"""
    if timeframe in TIMEFRAME_TO_PANDAS:
        return TIMEFRAME_TO_PANDAS[timeframe]
    # 兜底推导
    return f"{timeframe_to_timedelta(timeframe).value // 60}min"


def bars_per_day(timeframe: str) -> float:
    """由 timeframe 推导每天 bar 数。

    15m -> 96, 1h -> 24, 4h -> 6, 1d -> 1
    推导而非硬编码（协议 §18）。
    """
    delta = timeframe_to_timedelta(timeframe)
    if delta <= pd.Timedelta(0):
        raise ValueError(f"非法 timeframe: {timeframe!r}")
    return float(pd.Timedelta(days=1) / delta)


def expected_bars_in_range(rng: "TimeRange", timeframe: str) -> int:
    """区间 ``rng`` 内某 timeframe 的**理论 bar 数**（由 timeframe 推导，非硬编码）。

    ``floor(duration / bar_delta)``。用于 manifest 完整度分母。
    """
    delta = timeframe_to_timedelta(timeframe)
    if delta <= pd.Timedelta(0):
        raise ValueError(f"非法 timeframe: {timeframe!r}")
    return int(rng.duration_days * 86400 / delta.total_seconds())


def annualization_factor(timeframe: str, days_per_year: int = 365) -> float:
    """年化因子 = 每年 bar 数，由 timeframe 推导。"""
    return bars_per_day(timeframe) * days_per_year


# ----------------------------------------------------------------------
# 时间戳与区间（协议 §17）
# ----------------------------------------------------------------------


def to_utc(ts: Any) -> pd.Timestamp:
    """把任意时间输入标准化为 UTC tz-aware Timestamp。

    只有 YYYY-MM-DD 或 naive datetime 时，解释为 UTC midnight。
    """
    t = pd.Timestamp(ts)
    if t.tzinfo is not None:
        return t.tz_convert("UTC")
    return t.tz_localize("UTC")


def normalize_index_utc(index: pd.Index) -> pd.DatetimeIndex:
    """索引 -> UTC tz-aware DatetimeIndex。

    防御：整数索引（如 RangeIndex）会被 pd.DatetimeIndex 当作纳秒 epoch，
    静默产生 1970 年的时间戳。这里显式拒绝，避免「看起来成功但数据全错」。
    """
    if not isinstance(index, pd.DatetimeIndex):
        if pd.api.types.is_integer_dtype(index):
            raise TypeError(
                "拒绝把整数索引（RangeIndex 等）当作时间戳解析："
                "pd.DatetimeIndex 会把整数解释为纳秒 epoch，导致 1970 年假时间。"
                f"实际 dtype={index.dtype}。请确认已正确 set_index('date')。"
            )
    idx = pd.DatetimeIndex(index)
    if idx.tz is None:
        idx = idx.tz_localize("UTC")
    else:
        idx = idx.tz_convert("UTC")
    return idx


@dataclass(frozen=True)
class TimeRange:
    """半开区间 [start, end)。协议 §17。"""

    start: pd.Timestamp
    end: pd.Timestamp

    @classmethod
    def parse(cls, start: Any, end: Any) -> "TimeRange":
        return cls(start=to_utc(start), end=to_utc(end))

    def validate(self, label: str = "range") -> None:
        if self.start >= self.end:
            raise ValueError(
                f"{label} 非法: start ({self.start}) 必须早于 end ({self.end})"
            )

    def contains(self, ts: pd.Timestamp) -> bool:
        return self.start <= ts < self.end

    def overlaps(self, other: "TimeRange") -> bool:
        """两个半开区间是否重叠。"""
        return self.start < other.end and other.start < self.end

    @property
    def duration_days(self) -> float:
        return (self.end - self.start).total_seconds() / 86400.0

    def to_dict(self) -> dict[str, str]:
        return {"start": self.start.isoformat(), "end": self.end.isoformat()}

    def __str__(self) -> str:  # pragma: no cover - 展示用
        return f"[{self.start:%Y-%m-%d %H:%M}, {self.end:%Y-%m-%d %H:%M})"


def slice_range(
    df: pd.DataFrame | pd.Series,
    rng: TimeRange,
    *,
    phase: str | None = None,
    purpose: str | None = None,
) -> Any:
    """按 [start, end) 逻辑切分。**本项目唯一的相位门执行点。**

    显式使用 >= start 与 < end，禁止 loc[start:end] 闭区间（协议 §17）。
    RAW 不做物理切分，只做时间过滤（协议 §23）。

    相位门（Phase 1.5 / 审计 CF-1 / B1）
    ------------------------------------
    切分前调用 ``access.guard_range``：
      - 请求区间与**研究相位被锁段**（OOS，依据既有 ``segment_manifest.json``
        的 ``read_allowed_research_phase=False`` 判定）**无交集** -> 放行；
      - 有交集且相位为 ``FROZEN_EVALUATION`` -> 放行；
      - 有交集且相位为 ``RESEARCH`` -> ``SegmentAccessDenied``；
      - 有交集且**未声明相位** -> ``PhaseNotDeclared``（**未声明不等于放行**）。

    门只依赖「既有声明 + 请求区间」，不做任何启发式猜测。
    这是 OOS 隔离从「流程纪律」变为「代码强制」的关键一步：
    ``walk_forward`` / ``verify_isolation`` / 评估管线切数时**无法绕过**。

    IR-12（2026-09-24）：过门**之前**先 ``rng.validate()``。此前调用方不校验
    退化区间（``start >= end``），而半开区间的相交判定对退化区间恒为 ``False``，
    于是它会被相位门静默放行（fail-open）。现在退化区间在这里直接
    ``ValueError`` —— 比 ``access.guard_range`` 的 ``SegmentAccessDenied``
    更早触发，语义仍是「拒绝」。
    """
    if isinstance(rng, TimeRange):
        rng.validate("slice_range 请求区间")
    _access.guard_range(rng, phase=phase, purpose=purpose or "utils.slice_range")
    idx = df.index
    mask = (idx >= rng.start) & (idx < rng.end)
    return df.loc[mask]


# ----------------------------------------------------------------------
# RAW 数据定位（只读）
# ----------------------------------------------------------------------


def freqtrade_filename(
    symbol: str,
    timeframe: str,
    market_type: str = "futures",
    data_format: str = "parquet",
) -> str:
    """构造 freqtrade 数据文件名。

    freqtrade 把 '/' 和 ':' 替换为 '_'：
    BTC/USDT:USDT + 15m -> BTC_USDT_USDT-15m-futures.parquet
    """
    safe = symbol.replace("/", "_").replace(":", "_")
    return f"{safe}-{timeframe}-{market_type}.{data_format}"


def raw_file_path(
    symbol: str,
    timeframe: str,
    config: dict[str, Any],
    raw_dir: str | os.PathLike[str] | None = None,
) -> Path:
    """RAW parquet 绝对路径（不检查存在性）。"""
    data_cfg = config.get("data", {})
    base = resolve_path(raw_dir or data_cfg.get("raw_dir", "data/raw"))
    fname = freqtrade_filename(
        symbol,
        timeframe,
        market_type=data_cfg.get("market_type", "futures"),
        data_format=data_cfg.get("data_format", "parquet"),
    )
    return Path(base) / fname


def find_raw_files(config: dict[str, Any]) -> list[Path]:
    """列出 RAW 目录下所有 parquet（递归），按文件名排序。"""
    base = resolve_path(config.get("data", {}).get("raw_dir", "data/raw"))
    if not base.is_dir():
        return []
    return sorted(base.rglob("*.parquet"))


def parse_raw_filename(path: Path) -> dict[str, str] | None:
    """从 freqtrade 文件名反解 symbol / timeframe / market_type。"""
    if path.suffix != ".parquet":
        return None
    parts = path.stem.rsplit("-", 2)
    if len(parts) != 3:
        return None
    symbol_part, timeframe, market_type = parts
    token = symbol_part.split("_")
    if len(token) == 3:
        symbol = f"{token[0]}/{token[1]}:{token[2]}"
    elif len(token) == 2:
        symbol = f"{token[0]}/{token[1]}"
    else:
        symbol = symbol_part
    return {"symbol": symbol, "timeframe": timeframe, "market_type": market_type}


def load_raw(
    symbol: str,
    timeframe: str,
    config: dict[str, Any],
    columns: Iterable[str] | None = None,
    *,
    segment: str | None = None,
    phase: str | None = None,
) -> pd.DataFrame:
    """读取单个 RAW parquet，索引标准化为 UTC。只读，绝不写回。

    注意：date 列**必须始终读取**，因为它是索引来源。
    否则（如只请求 ["close"]）parquet 只返回该列，索引会退化成 RangeIndex，
    pd.DatetimeIndex(RangeIndex) 会把整数当作纳秒 epoch 解析，
    产生 1970-01-01 一类的错误时间戳。

    相位门：``segment`` 给定时，先过 ``access.guard_segment``。
    整卷 RAW 读取本身**不含段语义**（RAW 是唯一事实来源、永不物理切分），
    因此默认放行；段级使用必须经 ``slice_range`` 或 ``load_segment``。
    """
    if segment is not None:
        _access.guard_segment(
            segment, phase=phase, purpose=f"utils.load_raw(segment={segment!r})"
        )
    path = raw_file_path(symbol, timeframe, config)
    if not path.is_file():
        raise FileNotFoundError(f"RAW 数据不存在: {path}")

    want: list[str] | None = None
    if columns:
        want = list(dict.fromkeys(["date", *columns]))  # date 必读且去重
    df = pd.read_parquet(path, columns=want)

    if "date" in df.columns:
        df = df.set_index("date")
    elif "date" not in df.index.names:
        # 文件本身没有 date 列 —— 属于非 freqtrade 格式，明确报错而不是静默出错
        raise ValueError(
            f"RAW 文件缺少 'date' 列，无法构造时间索引: {path}（实际列={list(df.columns)}）"
        )

    df.index = normalize_index_utc(df.index)
    df.index.name = "date"
    return df.sort_index()


def load_close(
    symbol: str,
    timeframe: str,
    config: dict[str, Any],
    *,
    segment: str | None = None,
    phase: str | None = None,
) -> pd.Series:
    """读取 close 序列（协议 §20：引擎须可直接接受 pandas Series）。

    相位门：``segment`` 给定时先过门（见 ``load_raw``）。
    **注意**：不带 ``segment`` 的调用返回**整卷** close，其中包含所有段
    （含 OOS）。该调用本身不受门约束 —— 因为它没有段语义；
    但**任何段级使用都必须经 ``slice_range``**，那里是相位门的执行点。
    需要「受门控的段读取」请用 ``load_segment``（推荐）或
    ``evaluation.governance.load_segment_series``（带冻结声明 + 台账）。
    """
    df = load_raw(symbol, timeframe, config, columns=["close"], segment=segment, phase=phase)
    return df["close"].astype("float64")


def load_segment(
    symbol: str,
    timeframe: str,
    config: dict[str, Any],
    segment: str,
    *,
    phase: str | None = None,
    split_path: str | None = None,
) -> tuple[pd.Series, "TimeRange"]:
    """**受相位门控的段读取原语**：返回 ``(该段的 close, 声明的半开区间)``。

    与 ``load_close`` 的区别：本函数带**段语义**，因此必须过门 ——
    段的区间来自既有声明（``data/processed/<seg>/segment_manifest.json``、
    回退 ``configs/split_config.yaml``），不猜测。

    ``phase`` 为 ``None`` 时使用环境相位（``access.research_phase()`` 等）；
    未声明相位而直接读被锁段会 ``PhaseNotDeclared``（fail-closed）。
    """
    rng = declared_segment_range(segment, split_path)
    close_full = load_close(symbol, timeframe, config)
    return slice_range(close_full, rng, phase=phase, purpose=f"utils.load_segment({segment!r})"), rng


def declared_segment_range(segment: str, split_path: str | None = None) -> "TimeRange":
    """段声明的半开区间。**只消费既有声明**（manifest 优先，回退切分配置）。"""
    ds = _access.declared_segments(split_path=split_path) if split_path else _access.declared_segments()
    d = ds.get(segment)
    if d is None:
        raise KeyError(
            f"{_access.SEGMENT_NOT_IN_SPLIT_CONFIG_MESSAGE}: 段 {segment!r} 无既有声明"
            f"（已有段: {sorted(ds.declarations)}）"
        )
    return TimeRange(start=d.start, end=d.end)


def iter_symbol_timeframe(
    config: dict[str, Any],
    symbols: list[str] | None = None,
    timeframes: list[str] | None = None,
) -> Iterator[tuple[str, str]]:
    """遍历 (symbol, timeframe) 组合。"""
    if symbols is None:
        symbols = [
            s["symbol"] for s in config.get("symbols", []) if s.get("enabled", True)
        ]
    if timeframes is None:
        timeframes = list(config.get("timeframes", []))
    for sym in symbols:
        for tf in timeframes:
            yield sym, tf


# ----------------------------------------------------------------------
# 多标的（横截面）声明读取
# ----------------------------------------------------------------------


def iter_pairs(split_config: dict[str, Any]) -> list[str]:
    """从切分配置读取标的列表（``data_source.pairs``）。

    **向后兼容**：``pairs`` 既可能是单个字符串（单标的时代），也可能是
    列表（横截面时代）。本函数统一返回规范化列表，绝不因形态而静默返回空。

    - ``str`` -> ``[str]``（去空白；空串 -> ``[]``）
    - ``list/tuple`` -> 逐项 ``str`` 化并去空白，丢弃空项
    - 缺失 / ``None`` -> ``[]``
    """
    ds = split_config.get("data_source")
    if not isinstance(ds, dict):
        return []
    raw = ds.get("pairs")
    if raw is None:
        return []
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, (list, tuple)):
        return []
    out: list[str] = []
    for item in raw:
        if item is None:
            continue
        s = str(item).strip()
        if s:
            out.append(s)
    return out


def load_universe(path: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    """加载 ``configs/universe.yaml``（横截面 universe 可复现配置）。

    默认路径 ``configs/universe.yaml``。文件不存在时抛 ``FileNotFoundError``
    （不静默返回空 —— 静默返回空会被误认为「universe 为空」）。
    """
    return load_yaml(path or "configs/universe.yaml")


def universe_symbols(universe: dict[str, Any]) -> list[str]:
    """从 universe 配置提取 quantlab 表示法标的列表（按 rank 顺序）。"""
    out: list[str] = []
    for entry in universe.get("symbols", []) or []:
        if isinstance(entry, dict):
            sym = entry.get("quantlab_symbol")
            if sym:
                out.append(str(sym))
    return out


def resolve_symbol_set(
    config: dict[str, Any],
    explicit_symbols: list[str] | None = None,
    universe_path: str | os.PathLike[str] | None = None,
) -> tuple[list[str] | None, str]:
    """统一解析「本次要处理哪些标的」，返回 ``(symbols 或 None, 来源标签)``。

    优先级（高 -> 低）：
      1. ``explicit_symbols`` -> 标签 ``"explicit"``
      2. ``universe_path`` 给定的 universe 配置 -> 标签 ``"universe:<path>"``
      3. ``config.yaml#symbols``（enabled=true） -> 标签 ``"config"``

    返回 ``symbols=None`` 表示「沿用 config.yaml#symbols 的默认逻辑」
    （调用方把 None 直接喂给 ``iter_symbol_timeframe``）。这样避免把
    「未显式指定」与「显式指定为空」混为一谈。
    """
    if explicit_symbols:
        return list(explicit_symbols), "explicit"
    if universe_path is not None:
        universe = load_universe(universe_path)
        syms = universe_symbols(universe)
        if not syms:
            raise ValueError(f"universe 配置中没有任何 symbols: {universe_path}")
        return syms, f"universe:{universe_path}"
    return None, "config"


# ----------------------------------------------------------------------
# 哈希 / 序列化 / 环境指纹
# ----------------------------------------------------------------------


def sha256_file(path: str | os.PathLike[str], chunk: int = 1 << 20) -> str:
    """分块计算文件 sha256，避免大文件占内存。"""
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            block = fh.read(chunk)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def json_default(obj: Any) -> Any:
    """JSON 序列化兜底。"""
    if isinstance(obj, (pd.Timestamp, dt.datetime, dt.date)):
        return obj.isoformat()
    if isinstance(obj, pd.Timedelta):
        return obj.isoformat()
    if isinstance(obj, Path):
        return str(obj)
    if hasattr(obj, "item"):
        try:
            return obj.item()
        except Exception:  # pragma: no cover
            pass
    if isinstance(obj, set):
        return sorted(obj)
    return str(obj)


class _NumpyEncoder(json.JSONEncoder):
    """让 numpy 标量 / 数组可序列化。"""

    def default(self, o: Any) -> Any:  # noqa: D102
        return json_default(o)


def write_json(
    path: str | os.PathLike[str],
    payload: Any,
    *,
    preflight: bool = True,
    intent: str = "MUST_BE_FROZEN",
) -> Path:
    """写 JSON（UTF-8，缩进 2，末尾换行）。

    协议 §21ter：写盘**之前**先过 frozen-path 门（``preflight=True`` 默认开启）。
    命中「已登记冻结/受保护路径」即 ``FrozenPathWriteError``（fail-closed，
    不留半条记录）。仅当调用方**显式**传 ``intent`` 且当期清单登记佐证时才放行。
    """
    p = resolve_path(path)
    if preflight:
        from . import frozen_preflight as _fp

        _fp.assert_writable(p, intent=intent)  # type: ignore[arg-type]
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2, ensure_ascii=False, cls=_NumpyEncoder)
        fh.write("\n")
    return p


def read_json(path: str | os.PathLike[str]) -> Any:
    with resolve_path(path).open("r", encoding="utf-8") as fh:
        return json.load(fh)


class NonFiniteJSONError(ValueError):
    """严格 JSON 序列化遇到 NaN / ±inf。**fail-closed**：拒绝写盘。"""


def _assert_finite_json(obj: Any, path: str = "$") -> None:
    """递归断言不含 NaN / ±inf；发现即抛 ``NonFiniteJSONError``（含路径）。

    ``None`` 合法 —— 代表「**带状态的缺失**」，与 NaN 有本质区别。
    """
    import math as _math

    if obj is None or isinstance(obj, (bool, str)):
        return
    if isinstance(obj, float):
        if not _math.isfinite(obj):
            raise NonFiniteJSONError(
                f"非有限浮点值出现在 {path}: {obj!r}。"
                "评估结果不得写入 NaN/inf；失败的计算必须表示为 "
                "value=null + status + reason。"
            )
        return
    if isinstance(obj, int):
        return
    if isinstance(obj, dict):
        for k, v in obj.items():
            _assert_finite_json(v, f"{path}.{k}")
        return
    if isinstance(obj, (list, tuple, set, frozenset)):
        for i, v in enumerate(obj):
            _assert_finite_json(v, f"{path}[{i}]")
        return
    item = getattr(obj, "item", None)
    if callable(item):
        try:
            _assert_finite_json(item(), path)
        except NonFiniteJSONError:
            raise
        except Exception:
            return


def write_json_strict(
    path: str | os.PathLike[str],
    payload: Any,
    *,
    preflight: bool = True,
    intent: str = "MUST_BE_FROZEN",
) -> Path:
    """写 JSON，**强制** ``allow_nan=False``。

    与 ``write_json`` 的唯一差别：NaN / ±inf 一律**炸掉而不是写盘**。
    评估层必须使用本函数；``write_json`` 为兼容既有脚本而保持原行为不变。

    协议 §21ter：同样先过 frozen-path 门（``preflight=True`` 默认开启）。
    """
    _assert_finite_json(payload)
    p = resolve_path(path)
    if preflight:
        from . import frozen_preflight as _fp

        _fp.assert_writable(p, intent=intent)  # type: ignore[arg-type]
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", encoding="utf-8") as fh:
        json.dump(
            payload,
            fh,
            indent=2,
            ensure_ascii=False,
            allow_nan=False,
            cls=_NumpyEncoder,
        )
        fh.write("\n")
    return p


def env_fingerprint() -> dict[str, str]:
    """记录运行环境版本（协议 §22：便于复现）。"""
    import platform
    import sys

    fp = {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "pandas": pd.__version__,
        "generated_at": utc_now_iso(),
    }
    try:  # numpy
        import numpy as np

        fp["numpy"] = np.__version__
    except Exception:  # pragma: no cover
        pass
    try:  # vectorbt（可选）
        import vectorbt as vbt

        fp["vectorbt"] = getattr(vbt, "__version__", "unknown")
    except Exception:
        fp["vectorbt"] = None
    try:  # freqtrade（可选）
        import freqtrade

        fp["freqtrade"] = getattr(freqtrade, "__version__", "unknown")
    except Exception:
        fp["freqtrade"] = None
    return fp


def config_hash(config: dict[str, Any]) -> str:
    """配置内容指纹，用于证明实验可复现。"""
    import io

    buf = io.StringIO()
    yaml.safe_dump(config, buf, sort_keys=True, allow_unicode=True)
    return sha256_text(buf.getvalue())
