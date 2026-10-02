"""Q5 成功路径兼容性证据：证明「静默 NaN 修复」对成功路径**零影响**。

方法
----
``pre/`` 是改动前（Q5 之前）用 ``walk_forward.py --smoke`` 生成的产物快照（已归档）。
本脚本用**当前**代码重跑同样的命令到 ``post/``，然后逐字段比对：

  - CSV：逐字节比对（CSV 不含任何时间戳，所以可以要求 byte-identical）；
  - JSON：逐叶子路径比对数值的 **float64 位模式**（``struct.pack(">d")``），
    并显式忽略 ``generated_at`` / ``env.generated_at`` 两个时间戳字段。

判定口径
--------
``success_path_bitwise_compatible = True`` 需同时满足：
  1. 4 个 CSV 全部逐字节相同；
  2. 每个 JSON 的叶子路径集合完全相同（新增键 0、删除键 0）；
  3. 除时间戳外，任何叶子值（含 float 位模式）变化 0。

这是「成功路径必须保持数值逐位兼容」的可复现形式。
"""

from __future__ import annotations

import hashlib
import json
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = ROOT / "scripts"
HERE = Path(__file__).resolve().parent
Q5 = HERE / "q5"
PRE = Q5 / "pre"
POST = Q5 / "post"

TIMESTAMP_PATHS = {"$.generated_at", "$.env.generated_at"}
CSV_NAMES = (
    "walk_forward_rolling_windows.csv",
    "walk_forward_expanding_windows.csv",
    "walk_forward_rolling_is_trials.csv",
    "walk_forward_expanding_is_trials.csv",
)
JSON_NAMES = ("walk_forward_rolling.json", "walk_forward_expanding.json")


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _leaves(obj, path="$"):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from _leaves(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from _leaves(v, f"{path}[{i}]")
    else:
        yield path, obj


def _bits(v):
    if isinstance(v, bool):
        return ("bool", v)
    if isinstance(v, (int, float)):
        return ("num", struct.pack(">d", float(v)).hex())
    return (type(v).__name__, v)


def main() -> int:
    POST.mkdir(parents=True, exist_ok=True)
    for method in ("rolling", "expanding"):
        cmd = [
            sys.executable,
            str(SCRIPTS / "walk_forward.py"),
            "--smoke",
            "--method",
            method,
            "--outdir",
            str(POST),
            "--no-trial-ledger",
        ]
        r = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True)
        if r.returncode != 0:
            print(r.stdout[-3000:], r.stderr[-3000:])
            return 1

    report: dict = {
        "phase": "PHASE_1.5_Q5_SILENT_NAN",
        "purpose": "证明 Q5（静默 NaN 契约）对**成功路径**零影响：数值逐位兼容。",
        "method": "pre = 改动前 --smoke 产物快照；post = 当前代码同命令重跑；逐叶子路径比 float64 位模式",
        "ignored_paths": sorted(TIMESTAMP_PATHS),
        "csv": [],
        "json": [],
    }

    all_csv_ok = True
    for name in CSV_NAMES:
        a, b = PRE / name, POST / name
        same = a.read_bytes() == b.read_bytes()
        all_csv_ok &= same
        report["csv"].append(
            {
                "file": name,
                "byte_identical": same,
                "sha256_pre": _sha(a),
                "sha256_post": _sha(b),
            }
        )

    all_json_ok = True
    for name in JSON_NAMES:
        da = dict(_leaves(json.loads((PRE / name).read_text(encoding="utf-8"))))
        db = dict(_leaves(json.loads((POST / name).read_text(encoding="utf-8"))))
        added = sorted(set(db) - set(da))
        removed = sorted(set(da) - set(db))
        changed = []
        ts_changed = []
        for p in sorted(set(da) & set(db)):
            if _bits(da[p]) == _bits(db[p]):
                continue
            if p in TIMESTAMP_PATHS:
                ts_changed.append(p)
            else:
                changed.append({"path": p, "pre": da[p], "post": db[p]})
        ok = not added and not removed and not changed
        all_json_ok &= ok
        report["json"].append(
            {
                "file": name,
                "n_leaf_paths_pre": len(da),
                "n_leaf_paths_post": len(db),
                "added_keys": added,
                "removed_keys": removed,
                "value_changes_excluding_timestamps": len(changed),
                "changes": changed[:10],
                "timestamp_only_changes": ts_changed,
                "bitwise_compatible": ok,
            }
        )

    verdict = all_csv_ok and all_json_ok
    report["csv_all_byte_identical"] = all_csv_ok
    report["json_all_leaf_values_identical_except_timestamps"] = all_json_ok
    report["success_path_bitwise_compatible"] = verdict
    report["verdict"] = "PASS" if verdict else "FAIL"

    out = Q5 / "q5_success_path_compat.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"CSV byte-identical        : {all_csv_ok}")
    print(f"JSON leaves identical     : {all_json_ok}")
    print(f"verdict                   : {report['verdict']}")
    print(f"written                   : {out.relative_to(ROOT)}")
    return 0 if verdict else 1


if __name__ == "__main__":
    raise SystemExit(main())
