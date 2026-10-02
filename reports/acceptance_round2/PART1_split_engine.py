"""Step 4 —— IS/OOS 逻辑切分引擎（只生成计划，不复制数据）。

【核心契约】（协议 §23）
  IS / OOS 是**逻辑时间区间**，不是数据源。
  本脚本：
    - 读取 data/splits/default_split.yaml
    - 校验区间合法性
    - 输出「逻辑切分计划」(split plan)：每个区间覆盖哪些时间、
      对应每份 RAW 的哪些行范围（行号 + 首末时间戳）
    - **绝不复制、绝不写出任何 parquet**
    - 修改 YAML 日期即可重新运行；不需要重新下载数据，不需要改 Python

时间边界（协议 §17）
  UTC，半开区间 [start, end)
  显式 index >= start 且 index < end；禁止 loc[start:end]

校验规则
  is.start  <  is.end
  oos.start <  oos.end
  is.end    <= oos.start        （禁止重叠）
  oos_windows 必须落在 oos 区间内且互不重叠

用法：
  python scripts/split_engine.py
  python scripts/split_engine.py --json reports/split_plan.json
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pandas as pd  # noqa: E402

from quantlab import utils  # noqa: E402


def coverage_for_range(
    index: pd.DatetimeIndex, rng: utils.TimeRange
) -> dict:
    """计算某个逻辑区间在给定索引上的覆盖情况（纯计算，不落地）。"""
    mask = (index >= rng.start) & (index < rng.end)
    hit = index[mask]
    n = len(hit)
    if n == 0:
        return {
            "range": rng.to_dict(),
            "range_str": str(rng),
            "bars": 0,
            "first_bar": None,
            "last_bar": None,
            "coverage_of_range": 0.0,
            "row_start": None,
            "row_end": None,
            "complete": False,
        }

    # 行号范围（相对该文件）
    positions = index.searchsorted([hit[0], hit[-1]])
    tf_delta = None
    return {
        "range": rng.to_dict(),
        "range_str": str(rng),
        "bars": n,
        "first_bar": hit[0].isoformat(),
        "last_bar": hit[-1].isoformat(),
        "row_start": int(positions[0]),
        "row_end": int(positions[1]),
        "complete": bool(hit[0] >= rng.start and hit[-1] < rng.end),
    }


def expected_bars(rng: utils.TimeRange, timeframe: str) -> int:
    """区间内理论 bar 数（由 timeframe 推导，非硬编码）。"""
    tf = utils.timeframe_to_timedelta(timeframe)
    return int(rng.duration_days * 86400 / tf.total_seconds())


def validate_split(split: dict) -> tuple[list[utils.TimeRange], list[str]]:
    """校验 YAML 切分配置，返回 (区间列表, 错误列表)。"""
    errors: list[str] = []

    for key in ("is", "oos"):
        if key not in split or not isinstance(split[key], dict):
            errors.append(f"缺少必需的顶层区间 '{key}'")
    if errors:
        return [], errors

    ranges: list[utils.TimeRange] = []
    parsed: dict[str, utils.TimeRange] = {}
    for key in ("is", "oos"):
        block = split[key]
        if "start" not in block or "end" not in block:
            errors.append(f"'{key}' 必须同时有 start 与 end")
            continue
        try:
            rng = utils.TimeRange.parse(block["start"], block["end"])
            rng.validate(key)
            parsed[key] = rng
        except Exception as exc:
            errors.append(f"'{key}' 区间非法: {exc}")

    if len(parsed) == 2:
        if parsed["is"].end > parsed["oos"].start:
            errors.append(
                "IS/OOS 重叠或顺序错误：要求 is.end <= oos.start，"
                f"实际 is.end={parsed['is'].end} > oos.start={parsed['oos'].start}"
            )
        ranges = [parsed["is"], parsed["oos"]]

    # oos_windows
    windows = split.get("oos_windows") or []
    oos = parsed.get("oos")
    prev: utils.TimeRange | None = None
    for i, w in enumerate(windows):
        name = w.get("name", f"OOS_W{i}")
        if "start" not in w or "end" not in w:
            errors.append(f"oos_windows[{name}] 必须有 start 与 end")
            continue
        try:
            rng = utils.TimeRange.parse(w["start"], w["end"])
            rng.validate(f"oos_windows[{name}]")
        except Exception as exc:
            errors.append(f"oos_windows[{name}] 非法: {exc}")
            continue
        if oos is not None and not (oos.start <= rng.start and rng.end <= oos.end):
            errors.append(
                f"oos_windows[{name}] 越出 oos 区间 {oos}（实际 {rng}）"
            )
        if prev is not None and prev.overlaps(rng):
            errors.append(f"oos_windows[{name}] 与前一个窗口重叠")
        prev = rng
        ranges.append(rng)

    return ranges, errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Step4: IS/OOS 逻辑切分（不复制数据）")
    parser.add_argument("--config", default=None)
    parser.add_argument("--split", default=None, help="切分配置 YAML 路径")
    parser.add_argument("--json", default=None, help="输出计划路径")
    parser.add_argument("--symbols", nargs="*", default=None)
    parser.add_argument("--timeframes", nargs="*", default=None)
    args = parser.parse_args(argv)

    config = utils.load_config(args.config)
    split = utils.load_split_config(args.split)
    data_cfg = config.get("data", {})
    raw_dir = utils.resolve_path(data_cfg.get("raw_dir", "data/raw"))

    print("=" * 78)
    print("Step 4  IS/OOS 逻辑切分（LOGICAL ONLY —— 不复制、不写出任何数据）")
    print("=" * 78)
    print(f"  切分配置: {args.split or utils.DEFAULT_SPLIT_PATH}")
    print(f"  RAW 目录: {raw_dir}  (只读)")
    print()

    ranges, errors = validate_split(split)

    if errors:
        print("  [FAIL] 切分配置校验失败：")
        for e in errors:
            print(f"      - {e}")
        return 2
    print("  [PASS] 切分配置校验通过（IS/OOS 无重叠，窗口合法）")

    is_rng = utils.TimeRange.parse(split["is"]["start"], split["is"]["end"])
    oos_rng = utils.TimeRange.parse(split["oos"]["start"], split["oos"]["end"])

    print()
    print("  --- 逻辑区间 ---")
    print(f"  IS  : {is_rng}  共 {is_rng.duration_days:.0f} 天")
    print(f"  OOS : {oos_rng} 共 {oos_rng.duration_days:.0f} 天")
    for w in split.get("oos_windows") or []:
        wr = utils.TimeRange.parse(w["start"], w["end"])
        print(f"       {w.get('name','?'):<8} {wr}  {wr.duration_days:.0f} 天")
    gap = (oos_rng.start - is_rng.end).total_seconds() / 86400
    print(f"  IS->OOS 间隔: {gap:.1f} 天（>=0 即无重叠）")

    # 逐文件覆盖
    print()
    print("  --- 逐文件逻辑覆盖（行号区间，不落地）---")
    files_plan: list[dict] = []
    any_missing = False
    for symbol, timeframe in utils.iter_symbol_timeframe(
        config, args.symbols, args.timeframes
    ):
        path = utils.raw_file_path(symbol, timeframe, config)
        if not path.is_file():
            print(f"  [{symbol} {timeframe}] 跳过：RAW 不存在")
            any_missing = True
            continue

        df = pd.read_parquet(path)
        if "date" in df.columns:
            df = df.set_index("date")
        df.index = utils.normalize_index_utc(df.index)
        df = df.sort_index()

        entry = {
            "symbol": symbol,
            "timeframe": timeframe,
            "file": str(path),
            "total_rows": len(df),
            "ranges": {},
        }
        print(f"  [{symbol} {timeframe}] 总行数={len(df)}")
        for label, rng in (("IS", is_rng), ("OOS", oos_rng)):
            cov = coverage_for_range(df.index, rng)
            exp = expected_bars(rng, timeframe)
            cov["expected_bars"] = exp
            cov["completeness"] = (cov["bars"] / exp) if exp else 0.0
            entry["ranges"][label] = cov
            status = "" if cov["bars"] else "  <-- 空区间!"
            print(
                f"      {label:<4} rows[{cov['row_start']}, {cov['row_end']}] "
                f"bars={cov['bars']:>6} 理论={exp:>6} 完整度={cov['completeness']:.2%}{status}"
            )

        for w in split.get("oos_windows") or []:
            wr = utils.TimeRange.parse(w["start"], w["end"])
            cov = coverage_for_range(df.index, wr)
            cov["expected_bars"] = expected_bars(wr, timeframe)
            cov["completeness"] = (
                cov["bars"] / cov["expected_bars"] if cov["expected_bars"] else 0.0
            )
            entry["ranges"][w.get("name", "OOS_W")] = cov

        files_plan.append(entry)

    payload = {
        "generated_at": utils.utc_now_iso(),
        "mode": "LOGICAL_ONLY_NO_DATA_COPY",
        "split_config_path": str(utils.resolve_path(args.split or utils.DEFAULT_SPLIT_PATH)),
        "boundary_semantics": "UTC half-open [start, end); index >= start and index < end",
        "is": is_rng.to_dict(),
        "oos": oos_rng.to_dict(),
        "oos_windows": [
            {
                "name": w.get("name"),
                **utils.TimeRange.parse(w["start"], w["end"]).to_dict(),
            }
            for w in (split.get("oos_windows") or [])
        ],
        "validation": {"passed": True, "errors": []},
        "meta": split.get("meta", {}),
        "files": files_plan,
        "data_version": None,  # 由 build_manifest 提供，实验时关联
        "env": utils.env_fingerprint(),
    }

    # 尝试关联 manifest data_version（若已生成）
    mf = utils.manifests_dir(config) / "manifest.json"
    if mf.is_file():
        try:
            payload["data_version"] = utils.read_json(mf).get("data_version")
        except Exception:
            pass

    out = args.json or utils.report_path(config, "split_plan.json")
    utils.write_json(out, payload)

    print()
    print("=" * 78)
    print("  切分模式 : LOGICAL_ONLY（RAW 未做任何物理切分/复制）")
    print(f"  DATA_VERSION: {payload['data_version']}")
    print(f"  计划已写出: {utils.resolve_path(out)}")
    print("  提示：修改 data/splits/default_split.yaml 的日期后重跑本脚本即可，")
    print("        无需重新下载数据，无需修改任何 Python 代码。")
    return 1 if any_missing else 0


if __name__ == "__main__":
    raise SystemExit(main())
