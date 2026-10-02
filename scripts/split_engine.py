"""Step 4 —— IS/OOS 逻辑切分引擎（只生成计划，不复制数据）。

【核心契约】（协议 §23）
  IS / OOS 是**逻辑时间区间**，不是数据源。
  本脚本：
    - 读取切分配置（优先 configs/split_config.yaml，回退 data/splits/default_split.yaml）
    - 校验区间合法性
    - 输出「逻辑切分计划」(split plan)：每个区间覆盖哪些时间、
      对应每份 RAW 的哪些行范围（行号 + 首末时间戳）
    - **绝不复制、绝不写出任何 parquet**
    - 修改 YAML 日期即可重新运行；不需要重新下载数据，不需要改 Python

【配置来源（2026-09-22 迁移）】
  优先 configs/split_config.yaml（协议附录 H）；若不存在或为 0 字节，
  回退 data/splits/default_split.yaml。只改「读哪个文件」，不改值、不改逻辑。

【字段兼容】
  is_train    <- is_train | is                    （旧字段名 is）
  is_validate <- is_validate | validate | is_val
  oos         <- oos

时间边界（协议 §17）
  UTC，半开区间 [start, end)
  显式 index >= start 且 index < end；禁止 loc[start:end]

校验规则
  is_train.start    <  is_train.end
  is_validate.start <  is_validate.end          （若存在）
  oos.start         <  oos.end
  is_train.end <= is_validate.start <= is_validate.end <= oos.start （禁止重叠）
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

# 逻辑段展示顺序（三分在前；旧两分配置里 is_validate 缺失，自动跳过）
SEGMENT_ORDER = ("is_train", "is_validate", "oos")

# 规范名 -> 展示标签
SEGMENT_LABELS = {
    "is_train": "IS_Train",
    "is_validate": "IS_Validate",
    "oos": "OOS",
}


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


def validate_split(
    split: dict,
) -> tuple[list[utils.TimeRange], list[str], dict[str, utils.TimeRange], dict[str, str]]:
    """校验 YAML 切分配置。

    返回 ``(区间列表, 错误列表, {规范名: TimeRange}, {规范名: 实际键名})``。

    兼容性：
      - 新三段配置：``is_train`` / ``is_validate`` / ``oos``
      - 旧两分配置：``is`` / ``oos``（``is`` 自动映射为 ``is_train``）
    只做键名映射，不改任何日期值与半开区间语义。
    """
    errors: list[str] = []

    parsed, actual_keys = utils.parse_split_segments(split)

    # is_train 与 oos 是必需段
    if "is_train" not in parsed:
        errors.append(
            "缺少必需的逻辑段 'is_train'（可写作 is_train 或旧名 is，"
            "且必须同时有 start 与 end）"
        )
    if "oos" not in parsed:
        errors.append("缺少必需的逻辑段 'oos'（必须同时有 start 与 end）")
    if errors:
        return [], errors, parsed, actual_keys

    # 逐段区间自校验
    for name in SEGMENT_ORDER:
        rng = parsed.get(name)
        if rng is None:
            continue
        try:
            rng.validate(SEGMENT_LABELS[name])
        except Exception as exc:
            errors.append(f"'{SEGMENT_LABELS[name]}' 区间非法: {exc}")

    # 段间顺序与不重叠：按时间先后串成链
    chain = [n for n in SEGMENT_ORDER if n in parsed]
    for left, right in zip(chain, chain[1:]):
        l_rng, r_rng = parsed[left], parsed[right]
        if l_rng.end > r_rng.start:
            errors.append(
                f"{SEGMENT_LABELS[left]}/{SEGMENT_LABELS[right]} 重叠或顺序错误："
                f"要求 {SEGMENT_LABELS[left]}.end <= {SEGMENT_LABELS[right]}.start，"
                f"实际 {l_rng.end} > {r_rng.start}"
            )

    ranges: list[utils.TimeRange] = [parsed[n] for n in chain]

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

    return ranges, errors, parsed, actual_keys


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Step4: IS/OOS 逻辑切分（不复制数据）")
    parser.add_argument("--config", default=None)
    parser.add_argument("--split", default=None, help="切分配置 YAML 路径")
    parser.add_argument("--json", default=None, help="输出计划路径")
    parser.add_argument("--symbols", nargs="*", default=None)
    parser.add_argument("--timeframes", nargs="*", default=None)
    args = parser.parse_args(argv)

    config = utils.load_config(args.config)
    split, split_path, split_source = utils.load_split_config_with_source(args.split)
    data_cfg = config.get("data", {})
    raw_dir = utils.resolve_path(data_cfg.get("raw_dir", "data/raw"))

    print("=" * 78)
    print("Step 4  IS/OOS 逻辑切分（LOGICAL ONLY —— 不复制、不写出任何数据）")
    print("=" * 78)
    print(f"  切分配置: {split_path}")
    print(f"  配置来源: {split_source}"
          f"  （configs/ 优先，缺失或 0 字节时回退 data/splits/）")
    print(f"  RAW 目录: {raw_dir}  (只读)")
    print()

    ranges, errors, parsed, actual_keys = validate_split(split)

    if errors:
        print("  [FAIL] 切分配置校验失败：")
        for e in errors:
            print(f"      - {e}")
        return 2

    chain = [n for n in SEGMENT_ORDER if n in parsed]
    layout = "三段（IS_Train / IS_Validate / OOS）" if "is_validate" in parsed else "两段（IS / OOS）"
    print(f"  [PASS] 切分配置校验通过（{layout}，各段无重叠，窗口合法）")

    oos_rng = parsed["oos"]
    prev_rng: utils.TimeRange | None = None

    print()
    print("  --- 逻辑区间 ---")
    for name in chain:
        rng = parsed[name]
        alias = actual_keys.get(name, name)
        alias_note = f"  [字段名: {alias}]" if alias != name else ""
        print(f"  {SEGMENT_LABELS[name]:<12}: {rng}  共 {rng.duration_days:.0f} 天{alias_note}")
        if prev_rng is not None:
            gap = (rng.start - prev_rng.end).total_seconds() / 86400
            print(f"  {'':<12}  与前段间隔: {gap:.1f} 天（>=0 即无重叠）")
        prev_rng = rng
    for w in split.get("oos_windows") or []:
        wr = utils.TimeRange.parse(w["start"], w["end"])
        print(f"  {'':<12}  {w.get('name','?'):<8} {wr}  {wr.duration_days:.0f} 天")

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
        for name in chain:
            label = SEGMENT_LABELS[name]
            rng = parsed[name]
            cov = coverage_for_range(df.index, rng)
            exp = expected_bars(rng, timeframe)
            cov["expected_bars"] = exp
            cov["completeness"] = (cov["bars"] / exp) if exp else 0.0
            cov["segment"] = name
            entry["ranges"][label] = cov
            status = "" if cov["bars"] else "  <-- 空区间!"
            print(
                f"      {label:<12} rows[{cov['row_start']}, {cov['row_end']}] "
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
        "split_config_path": str(split_path),
        "split_config_source": split_source,
        "config_version": split.get("config_version"),
        "boundary_semantics": "UTC half-open [start, end); index >= start and index < end",
        "layout": "THREE_WAY" if "is_validate" in parsed else "TWO_WAY",
        "segments": {
            SEGMENT_LABELS[n]: {
                "segment": n,
                "source_key": actual_keys.get(n, n),
                **parsed[n].to_dict(),
                "duration_days": parsed[n].duration_days,
            }
            for n in chain
        },
        # 向后兼容字段：旧消费方读 is / oos，这里 is 映射到 is_train
        "is": parsed["is_train"].to_dict(),
        "is_train": parsed["is_train"].to_dict(),
        "is_validate": parsed["is_validate"].to_dict() if "is_validate" in parsed else None,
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
    print(f"  段布局   : {payload['layout']}")
    print(f"  DATA_VERSION: {payload['data_version']}")
    print(f"  计划已写出: {utils.resolve_path(out)}")
    print("  提示：修改 configs/split_config.yaml 的日期后重跑本脚本即可，")
    print("        无需重新下载数据，无需修改任何 Python 代码。")
    return 1 if any_missing else 0


if __name__ == "__main__":
    raise SystemExit(main())
