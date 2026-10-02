"""Step 4b —— 生成 ``data/processed/<seg>/segment_manifest.json``（多标的）。

背景与职责
  - 每个逻辑段（IS_Train / IS_Validate / OOS）在 ``data/processed/<seg>/`` 下
    有一份 ``segment_manifest.json``，声明该段的**半开区间**、相位可读性
    与锁策略。它是「段的权威声明」，由 ``access.py`` / ``governance.py`` 读取。
  - 历史上该文件是**人工/一次性撰写**的静态声明（仓库中无生成脚本），
    且 schema 是**单标的标量**（``raw_file`` / ``bars`` / ``row_start`` /
    ``row_end`` 各只有一个值）。多标的引入使其**静默覆盖**（最后一个标的
    覆盖前面的）—— 这是本脚本要解决的核心问题。

本脚本的多标的设计（向后兼容优先）
  1. **段级字段保持不变**：``range`` / ``read_allowed_research_phase`` /
     ``lock`` / ``config_version`` / ``split_config_path`` 逐字沿用旧语义，
     ``access.py::_build_declarations`` 与 ``governance.read_allowed_in_phase``
     无需改动即可继续读取。
  2. **新增 ``symbols`` 列表**：每个标的一条记录（symbol / raw_file / bars /
     row_start / row_end / first_bar / last_bar / complete / completeness）。
     这就是多标的结构，**不再互相覆盖**。
  3. **旧标量键保留为「首个标的的镜像」**：``raw_file`` / ``bars`` /
     ``row_start`` / ``row_end`` / ``first_bar`` / ``last_bar`` 仍然写出，
     值等于 ``symbols[0]`` 的对应字段。这样**老读者**（若有）读到的是
     首个标的，不会因 schema 变更而崩溃；但**新读者应读 ``symbols``**。
     该镜像在 ``legacy_scalar_mirror_of`` 字段中显式标注，避免误用。
  4. ``schema_version`` = ``2.0``（多标的）；旧文件为 ``1.0``（单标的）。
  5. ``bars`` / ``raw_total_rows`` 等标量语义：``bars`` 保留为**首个标的**
     的 bar 数（与旧文件同形），多标的完整计数见 ``symbols[].bars`` 与
     ``symbols_summary``。

用法：
  python scripts/build_segment_manifests.py                      # 默认 config.yaml 标的
  python scripts/build_segment_manifests.py --universe           # 横截面 universe
  python scripts/build_segment_manifests.py --universe --dry-run
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pandas as pd  # noqa: E402

from quantlab import access, utils  # noqa: E402

# 规范段名 -> (展示标签, split 配置键, processed 子目录)
SEGMENTS = (
    ("IS_Train", "is_train", "IS_Train"),
    ("IS_Validate", "is_validate", "IS_Validate"),
    ("OOS", "oos", "OOS"),
)

HALF_OPEN_NOTE = (
    "本目录存放该逻辑段的行号区间清单，**不含任何 parquet 副本**。"
    "RAW 是唯一事实来源，永不物理切分（README §3.1 / §3.2）。"
    "实际切片在运行时由 utils.slice_range 用半开区间 [start, end) 完成。"
)


def segment_range(split: dict, key: str) -> utils.TimeRange:
    """从切分配置读取段的半开区间（只读既有声明）。"""
    block = split.get(key)
    if not isinstance(block, dict) or "start" not in block or "end" not in block:
        raise KeyError(f"切分配置缺少段 {key!r}（需 start/end）")
    return utils.TimeRange.parse(block["start"], block["end"])


def build_symbol_entry(
    symbol: str,
    timeframe: str,
    config: dict,
    rng: utils.TimeRange,
) -> dict:
    """单个标的在该段内的覆盖记录（多标的 schema 的基本单元）。"""
    path = utils.raw_file_path(symbol, timeframe, config)
    base = {
        "symbol": symbol,
        "timeframe": timeframe,
        "raw_file": str(path) if path.is_file() else None,
        "exists": False,
        "raw_total_rows": None,
        "bars": 0,
        "row_start": None,
        "row_end": None,
        "first_bar": None,
        "last_bar": None,
        "complete": False,
        "completeness": 0.0,
    }
    if not path.is_file():
        return base

    df = pd.read_parquet(path)
    if "date" in df.columns:
        df = df.set_index("date")
    df.index = utils.normalize_index_utc(df.index)
    df = df.sort_index()

    mask = (df.index >= rng.start) & (df.index < rng.end)
    hit = df.index[mask]
    n = len(hit)
    base["exists"] = True
    base["raw_total_rows"] = int(len(df))
    if n == 0:
        return base

    positions = df.index.searchsorted([hit[0], hit[-1]])
    expected = utils.expected_bars_in_range(rng, timeframe)
    base.update(
        {
            "bars": int(n),
            "row_start": int(positions[0]),
            "row_end": int(positions[1]),
            "first_bar": hit[0].isoformat(),
            "last_bar": hit[-1].isoformat(),
            "complete": bool(hit[0] >= rng.start and hit[-1] < rng.end),
            "completeness": round(float(n) / expected, 6) if expected else 0.0,
        }
    )
    return base


def build_manifest(
    segment_label: str,
    split_key: str,
    subdir: str,
    split: dict,
    split_path: str,
    split_source: str,
    symbols: list[str],
    config: dict,
    timeframe: str,
    data_version: str | None,
) -> dict:
    rng = segment_range(split, split_key)
    entries = [build_symbol_entry(s, timeframe, config, rng) for s in symbols]

    present = [e for e in entries if e["exists"]]
    bars_list = [e["bars"] for e in present]
    firsts = [e["first_bar"] for e in present if e["first_bar"]]
    lasts = [e["last_bar"] for e in present if e["last_bar"]]

    # 段级锁声明（OOS 锁；其余 null）—— 沿用旧语义
    lock = None
    allowed = True
    if segment_label == "OOS":
        allowed = False
        lock = {
            "locked": True,
            "policy": "OOS_LOCKED_DURING_RESEARCH",
            "statement": (
                "OOS 段在研究相位被锁定，仅可在参数冻结并通过 IS_Validate 后"
                "读取一次做终局评估（协议 §14 / D5）。"
            ),
            "unlock_condition": (
                "仅在参数冻结并通过 IS_Validate 后，方可读取一次做终局评估。"
            ),
        }

    first = self_first(entries)

    manifest = {
        "schema_version": "2.0",          # 2.0 = 多标的（1.0 = 旧单标的）
        "segment": split_key,
        "label": segment_label,
        "mode": "LOGICAL_ONLY_NO_DATA_COPY",
        "note": HALF_OPEN_NOTE,
        "config_version": split.get("config_version"),
        "split_config_path": split_path,
        "split_config_source": split_source,
        "source_key": split_key,
        "range": rng.to_dict(),
        "duration_days": rng.duration_days,
        "half_open_semantics": "[start, end)",
        "boundary_rule": "index >= start AND index < end",
        "timeframe": timeframe,
        # ---- 多标的结构（权威）----
        "symbol_count": len(entries),
        "symbols_present": len(present),
        "symbols_missing": len(entries) - len(present),
        "symbols": entries,
        "symbols_summary": {
            "bars_min": min(bars_list) if bars_list else 0,
            "bars_max": max(bars_list) if bars_list else 0,
            "bars_total": sum(bars_list),
            "first_bar_earliest": min(firsts) if firsts else None,
            "last_bar_latest": max(lasts) if lasts else None,
            "all_complete": bool(present) and all(e["complete"] for e in present),
        },
        # ---- 旧标量键：保留为「首个标的的镜像」（向后兼容）----
        "legacy_scalar_mirror_of": first["symbol"] if first else None,
        "raw_file": first["raw_file"] if first else None,
        "raw_total_rows": first["raw_total_rows"] if first else None,
        "bars": first["bars"] if first else 0,
        "row_start": first["row_start"] if first else None,
        "row_end": first["row_end"] if first else None,
        "first_bar": first["first_bar"] if first else None,
        "last_bar": first["last_bar"] if first else None,
        # ---- 段级相位/锁 ----
        "data_version": data_version,
        "read_allowed_research_phase": allowed,
        "lock": lock,
    }
    return manifest


def self_first(entries: list[dict]) -> dict | None:
    """镜像源 = ``symbols`` 列表里的第一个标的（保持旧文件「BTC 在前」的观感）。"""
    for e in entries:
        if e["exists"]:
            return e
    return None


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Step4b: 生成多标的 segment_manifest.json（不复制数据）"
    )
    parser.add_argument("--config", default=None)
    parser.add_argument("--split", default=None, help="切分配置 YAML 路径")
    parser.add_argument("--timeframe", default=None,
                        help="时间周期（默认取 split_config.data_source.timeframe）")
    parser.add_argument("--symbols", nargs="*", default=None)
    parser.add_argument(
        "--universe",
        nargs="?",
        const="configs/universe.yaml",
        default=None,
        help="从横截面 universe 配置文件读取标的（默认 configs/universe.yaml）",
    )
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    config = utils.load_config(args.config)
    split, split_path, split_source = utils.load_split_config_with_source(args.split)

    # 标的来源：显式 > universe > split_config.data_source.pairs > config.yaml
    if args.symbols:
        symbols, symbols_source = list(args.symbols), "explicit"
    elif args.universe is not None:
        symbols, symbols_source = utils.resolve_symbol_set(config, None, args.universe)
    else:
        pairs = utils.iter_pairs(split)
        if pairs:
            symbols, symbols_source = pairs, f"split_config.data_source.pairs ({len(pairs)})"
        else:
            symbols, symbols_source = utils.resolve_symbol_set(config, None, None)

    timeframe = args.timeframe or (split.get("data_source", {}) or {}).get("timeframe") or "1h"
    if not symbols:
        print("[ERROR] 未解析到任何标的", file=sys.stderr)
        return 2

    print("=" * 78)
    print("Step 4b  生成多标的 segment_manifest.json（LOGICAL ONLY）")
    print("=" * 78)
    print(f"  切分配置  : {split_path}  (来源: {split_source})")
    print(f"  标的来源  : {symbols_source}")
    print(f"  标的数    : {len(symbols)}")
    print(f"  时间周期  : {timeframe}")
    print()

    data_version = None
    mf = utils.manifests_dir(config) / "manifest_universe.json"
    if mf.is_file():
        try:
            data_version = utils.read_json(mf).get("data_version")
        except Exception:  # noqa: BLE001
            pass
    if data_version is None:
        mf2 = utils.manifests_dir(config) / "manifest.json"
        if mf2.is_file():
            try:
                data_version = utils.read_json(mf2).get("data_version")
            except Exception:  # noqa: BLE001
                pass

    written = []
    for label, key, subdir in SEGMENTS:
        try:
            manifest = build_manifest(
                label, key, subdir, split, str(split_path), split_source,
                symbols, config, timeframe, data_version,
            )
        except KeyError as exc:
            print(f"  [{label}] 跳过：{exc}")
            continue

        print(f"  [{label}] range={manifest['range']['start']} ~ {manifest['range']['end']}")
        print(f"          symbols={manifest['symbol_count']}  present={manifest['symbols_present']}"
              f"  missing={manifest['symbols_missing']}"
              f"  bars[{manifest['symbols_summary']['bars_min']},"
              f"{manifest['symbols_summary']['bars_max']}]"
              f"  all_complete={manifest['symbols_summary']['all_complete']}")

        target = access.PROCESSED_DIR / subdir / "segment_manifest.json"
        if args.dry_run:
            print(f"          [DRY-RUN] 将写出 {target}")
            continue
        # 协议 §21ter：segment_manifest 是**受保护/冻结**路径（由 phase 清单登记）。
        # 本脚本是其**声明的生成器**，故走 AUTHORIZED_CURRENT_ROUND —— 但仍须由
        # 当期清单登记佐证，否则 fail-closed（可声明的状态不是状态）。
        from quantlab import frozen_preflight as _fp

        _fp.assert_writable(target, intent="AUTHORIZED_CURRENT_ROUND")
        utils.write_json(target, manifest, preflight=False)  # 门已显式执行
        written.append(str(target))
        print(f"          已写出 {target}")

    print()
    if args.dry_run:
        print("[DRY-RUN] 未写任何文件。")
    else:
        print(f"[OK] 写出 {len(written)} 份 segment_manifest.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
