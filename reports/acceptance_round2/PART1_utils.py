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


def load_split_config(path: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    """加载 data/splits/default_split.yaml。"""
    return load_yaml(path or DEFAULT_SPLIT_PATH)


def load_wf_config(path: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    """加载 data/splits/wf_config.yaml。"""
    return load_yaml(path or DEFAULT_WF_PATH)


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


def slice_range(df: pd.DataFrame | pd.Series, rng: TimeRange) -> Any:
    """按 [start, end) 逻辑切分。

    显式使用 >= start 与 < end，禁止 loc[start:end] 闭区间（协议 §17）。
    RAW 不做物理切分，只做时间过滤（协议 §23）。
    """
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
) -> pd.DataFrame:
    """读取单个 RAW parquet，索引标准化为 UTC。只读，绝不写回。

    注意：date 列**必须始终读取**，因为它是索引来源。
    否则（如只请求 ["close"]）parquet 只返回该列，索引会退化成 RangeIndex，
    pd.DatetimeIndex(RangeIndex) 会把整数当作纳秒 epoch 解析，
    产生 1970-01-01 一类的错误时间戳。
    """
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


def load_close(symbol: str, timeframe: str, config: dict[str, Any]) -> pd.Series:
    """读取 close 序列（协议 §20：引擎须可直接接受 pandas Series）。"""
    df = load_raw(symbol, timeframe, config, columns=["close"])
    return df["close"].astype("float64")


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


def write_json(path: str | os.PathLike[str], payload: Any) -> Path:
    """写 JSON（UTF-8，缩进 2，末尾换行）。"""
    p = resolve_path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2, ensure_ascii=False, cls=_NumpyEncoder)
        fh.write("\n")
    return p


def read_json(path: str | os.PathLike[str]) -> Any:
    with resolve_path(path).open("r", encoding="utf-8") as fh:
        return json.load(fh)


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
