"""results.tsv 维护工具（协议要求：每个实验后追加一行，含失败实验，禁止覆盖）。

用法：
  python scripts/log_result.py --list
  python scripts/log_result.py --append --experiment-id ... --status ...

字段固定顺序见 HEADER，追加时若文件不存在会先写表头。
"""
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from quantlab import utils  # noqa: E402
from quantlab import frozen_preflight as _fp  # noqa: E402

HEADER = [
    "timestamp_utc",
    "experiment_id",
    "stage",
    "engine",
    "method",
    "symbol",
    "timeframe",
    "data_version",
    "config_hash",
    "is_range",
    "oos_range",
    "n_windows",
    "oos_sharpe_mean",
    "wfe_mean",
    "oos_positive_ratio",
    "leakage_detected",
    "status",
    "notes",
]

RESULTS_PATH = utils.ROOT_DIR / "results.tsv"


def append_row(row: dict) -> None:
    exists = RESULTS_PATH.is_file()
    # §21ter：append-only 台账也是**受保护路径** —— `results.tsv` 出现在 Phase-1
    # 基线与守卫列表中。追加是它的**合法变更模式**（协议要求「每个实验后追加一行，
    # 禁止覆盖」），但必须**显式授权**：`AUTHORIZED_CURRENT_ROUND` 意味着「只有当
    # 该路径被本轮清单登记为可改动时才放行」，而不是「因为它叫台账就默认放行」。
    # 这正是 §21ter.3「例外必须来自系统可读的登记，不得来自调用方自报」。
    _fp.assert_writable(RESULTS_PATH, intent="AUTHORIZED_CURRENT_ROUND")
    with RESULTS_PATH.open("a", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=HEADER, delimiter="\t", extrasaction="ignore")
        if not exists:
            w.writeheader()
        w.writerow({k: row.get(k, "") for k in HEADER})


def row_from_wf(json_path: Path, stage: str, exp_id: str, status: str, notes: str) -> dict:
    p = utils.read_json(json_path)
    agg = p["aggregate"]
    w0 = p["windows"][0] if p["windows"] else {}
    return {
        "timestamp_utc": utils.utc_now_iso(),
        "experiment_id": exp_id,
        "stage": stage,
        "engine": p["engine"],
        "method": p["method"],
        "symbol": p["symbol"],
        "timeframe": p["timeframe"],
        "data_version": p.get("data_version"),
        "config_hash": p.get("config_hash"),
        "is_range": f"{w0.get('is',{}).get('start','')}~{w0.get('is',{}).get('end','')}",
        "oos_range": f"{w0.get('oos',{}).get('start','')}~{w0.get('oos',{}).get('end','')}",
        "n_windows": agg["n_windows_evaluated"],
        "oos_sharpe_mean": agg["oos_sharpe_mean"],
        "wfe_mean": agg["wfe_mean"],
        "oos_positive_ratio": agg["oos_sharpe_positive_ratio"],
        "leakage_detected": p["leakage_audit"]["OOS_leakage_detected"],
        "status": status,
        "notes": notes,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="results.tsv 追加/查看")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--from-wf-json", default=None, help="从 walk_forward JSON 自动填字段")
    ap.add_argument("--experiment-id", default="")
    ap.add_argument("--stage", default="ENGINE_TEST")
    ap.add_argument("--status", default="OK")
    ap.add_argument("--notes", default="")
    ap.add_argument("--append", action="store_true")
    args = ap.parse_args()

    if args.list:
        if not RESULTS_PATH.is_file():
            print("results.tsv 不存在")
            return 0
        print(RESULTS_PATH.read_text(encoding="utf-8"))
        return 0

    if args.append:
        if args.from_wf_json:
            row = row_from_wf(
                utils.resolve_path(args.from_wf_json),
                args.stage,
                args.experiment_id or utils.resolve_path(args.from_wf_json).stem,
                args.status,
                args.notes,
            )
        else:
            row = {
                "timestamp_utc": utils.utc_now_iso(),
                "experiment_id": args.experiment_id,
                "stage": args.stage,
                "status": args.status,
                "notes": args.notes,
            }
        append_row(row)
        print(f"[OK] 已追加到 {RESULTS_PATH}")
        print("     " + "\t".join(str(row.get(k, "")) for k in HEADER))
        return 0

    ap.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
