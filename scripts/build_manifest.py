"""Step 3 —— 生成 RAW 数据版本清单（Manifest）。

目的（协议 §22 可复现性）：
  为每份 RAW 文件生成可审计的指纹记录，使任何实验结果都能追溯到
  「当时用的是哪一份数据」。

记录内容：
  - sha256 文件哈希（data_hash 的物理载体）
  - 行数、首末时间戳
  - 索引是否唯一 / 单调
  - 文件大小、mtime
  - 列名与 dtype

同时生成一个 **version_id**：对所有文件指纹做确定性聚合哈希，
  任何一份 RAW 变化 -> version_id 变化。实验记录引用它即可复现。

本脚本对 RAW 严格只读。

用法：
  python scripts/build_manifest.py
  python scripts/build_manifest.py --json data/manifests/manifest.json
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pandas as pd  # noqa: E402

from quantlab import utils  # noqa: E402


def manifest_one(symbol: str, timeframe: str, config: dict) -> dict:
    """单文件指纹。只读。"""
    path = utils.raw_file_path(symbol, timeframe, config)
    if not path.is_file():
        return {
            "symbol": symbol,
            "timeframe": timeframe,
            "path": str(path),
            "exists": False,
            "error": "RAW 文件不存在",
        }

    st = path.stat()
    df = pd.read_parquet(path)
    if "date" in df.columns:
        df = df.set_index("date")
    df.index = utils.normalize_index_utc(df.index)
    df = df.sort_index()

    n = len(df)
    return {
        "symbol": symbol,
        "timeframe": timeframe,
        "exists": True,
        "path": str(path),
        "file_name": path.name,
        "data_hash": utils.sha256_file(path),
        "file_size_bytes": st.st_size,
        "file_mtime_ns": st.st_mtime_ns,
        "row_count": n,
        "start": df.index[0].isoformat() if n else None,
        "end": df.index[-1].isoformat() if n else None,
        "index_unique": bool(n and not df.index.duplicated().any()),
        "index_monotonic_increasing": bool(n and df.index.is_monotonic_increasing),
        "index_tz": str(df.index.tz) if n else None,
        "columns": list(df.columns),
        "dtypes": {c: str(df[c].dtype) for c in df.columns},
        "has_nat": bool(pd.isna(df.index).any()) if n else False,
        "freq_inferred": (
            str(pd.infer_freq(df.index)) if n >= 3 else None
        ),
        "expected_freq": utils.timeframe_to_offset(timeframe),
        "bars_per_day": utils.bars_per_day(timeframe),
    }


def compute_version_id(entries: list[dict], config_hash: str) -> str:
    """对全部文件指纹做确定性聚合哈希。

    聚合内容刻意只包含「数据身份」相关字段（不含 mtime / 生成时间），
    这样「复制文件导致 mtime 变化」不会误判为数据版本变化。
    """
    parts: list[str] = [f"config_hash={config_hash}"]
    for e in sorted(entries, key=lambda x: (x.get("symbol", ""), x.get("timeframe", ""))):
        if not e.get("exists"):
            parts.append(f"{e.get('symbol')}|{e.get('timeframe')}|MISSING")
            continue
        parts.append(
            "|".join(
                [
                    str(e["symbol"]),
                    str(e["timeframe"]),
                    str(e["data_hash"]),
                    str(e["row_count"]),
                    str(e["start"]),
                    str(e["end"]),
                ]
            )
        )
    return utils.sha256_text("\n".join(parts))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Step3: 生成 RAW 数据清单与版本指纹")
    parser.add_argument("--config", default=None)
    parser.add_argument("--json", default=None, help="输出路径")
    parser.add_argument("--symbols", nargs="*", default=None)
    parser.add_argument("--timeframes", nargs="*", default=None)
    parser.add_argument(
        "--universe",
        nargs="?",
        const="configs/universe.yaml",
        default=None,
        help="从横截面 universe 配置文件读取标的（默认 configs/universe.yaml）",
    )
    args = parser.parse_args(argv)

    config = utils.load_config(args.config)
    data_cfg = config.get("data", {})
    raw_dir = utils.resolve_path(data_cfg.get("raw_dir", "data/raw"))

    symbols, symbols_source = utils.resolve_symbol_set(
        config, args.symbols, args.universe
    )

    print("=" * 78)
    print("Step 3  生成 RAW 数据清单 (Manifest) —— sha256 指纹 + 版本号")
    print("=" * 78)
    print(f"  RAW 目录: {raw_dir}")
    print(f"  标的来源: {symbols_source}（{len(symbols) if symbols else 'config 默认'} 个标的）")
    print()

    entries: list[dict] = []
    for symbol, timeframe in utils.iter_symbol_timeframe(
        config, symbols, args.timeframes
    ):
        e = manifest_one(symbol, timeframe, config)
        entries.append(e)
        if e["exists"]:
            print(f"  [{e['symbol']:>16} {e['timeframe']:>4}] rows={e['row_count']:>7} "
                  f"sha256={e['data_hash'][:16]}...")
            print(f"       range {e['start']} -> {e['end']}")
            print(f"       unique={e['index_unique']} monotonic={e['index_monotonic_increasing']} "
                  f"freq={e['freq_inferred']} (expect {e['expected_freq']})")
        else:
            print(f"  [{e['symbol']:>16} {e['timeframe']:>4}] MISSING: {e['path']}")

    cfg_hash = utils.config_hash(config)
    version_id = compute_version_id(entries, cfg_hash)

    total_rows = sum(e.get("row_count", 0) for e in entries if e.get("exists"))
    total_bytes = sum(e.get("file_size_bytes", 0) for e in entries if e.get("exists"))
    missing = [e for e in entries if not e.get("exists")]

    payload = {
        "generated_at": utils.utc_now_iso(),
        "schema_version": "1.0",
        "raw_dir": str(raw_dir),
        "data_version": version_id,
        "config_hash": cfg_hash,
        "symbols_source": symbols_source,
        "symbol_count": len(symbols) if symbols else None,
        "env": utils.env_fingerprint(),
        "summary": {
            "file_count": len([e for e in entries if e.get("exists")]),
            "missing_count": len(missing),
            "total_rows": total_rows,
            "total_bytes": total_bytes,
        },
        "files": entries,
    }

    print()
    print("=" * 78)
    print("版本指纹")
    print("=" * 78)
    print(f"  DATA_VERSION  : {version_id}")
    print(f"  CONFIG_HASH   : {cfg_hash}")
    print(f"  文件数        : {payload['summary']['file_count']} (缺失 {len(missing)})")
    print(f"  总行数        : {total_rows:,}")
    print(f"  总字节        : {total_bytes:,}")

    # 【非破坏性写出 + 写入前防护（协议 §21ter）】
    # `--universe` 生成的多标的清单写到独立路径 manifest_universe.json，
    # 绝不覆盖单标的时代的 manifest.json（后者被大量既有 ledger / 报告引用，
    # 且其 Phase-1 原始字节已在 P13 轮因原地覆盖而永久丢失 —— 见协议 §21bis）。
    #
    # 显式声明本次写出的 intent：
    #   * 写出到 manifest_universe.json（非冻结路径）→ MUST_BE_FROZEN（即「须非冻结」）
    #   * 显式 --json 指定路径 → 交由调用方决定；若命中冻结路径，必须由**当期清单
    #     登记佐证**才放行（AUTHORIZED_CURRENT_ROUND），否则 fail-closed。
    from quantlab import frozen_preflight as _fp

    if args.json:
        out = args.json
        intent = "AUTHORIZED_CURRENT_ROUND"
    elif args.universe is not None:
        out = str(utils.manifests_dir(config) / "manifest_universe.json")
        intent = "MUST_BE_FROZEN"
    else:
        out = str(utils.manifests_dir(config) / "manifest.json")
        # manifest.json 已被登记为冻结/受保护 ⇒ 默认拒绝覆盖。
        # 若确需重新生成，必须显式通过 --json 并确保当期清单已登记该路径。
        intent = "MUST_BE_FROZEN"

    _fp.assert_writable(out, intent=intent)  # type: ignore[arg-type]
    utils.write_json(out, payload, preflight=False)  # 门已在此显式执行，避免二次检查
    print(f"  已写出        : {utils.resolve_path(out)}")
    print()
    print("  * 后续任何实验只需记录 DATA_VERSION 即可锁定数据快照。")

    return 1 if missing else 0


if __name__ == "__main__":
    raise SystemExit(main())
