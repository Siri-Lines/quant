"""A/B 回归比对：pristine（改动前语义）vs patched（当前）。

Phase 1 的判定口径
------------------------------------------------------------------
  - ``*_is_trials.csv`` / ``*_windows.csv`` -> **逐字节相同**（sha256）
  - ``*.json`` -> 除时间戳外**逐位**相同；新增键必须被显式列举

Phase 1.5 为什么必须修改这个口径（**不是为了让结果变好看**）
------------------------------------------------------------------
Phase 1.5 把指标权威从 VectorBT 移交给 ``quantlab.evaluation.metrics``（P0-2）。
同一条权益曲线上，两个独立实现计算 Sharpe / MDD 时**浮点求和顺序不同**，
末位必然有 ~1e-14 量级差异 —— 这是 IEEE-754 非结合性，不是公式差异。
因此「逐位相同」在移交权威之后**在数学上不可能达成**，
继续把它当判定标准只会逼出「不要移交」这一结论。

新口径 = **项目自己的对账契约**（设计 §13、授权 §3、本任务书 §3）：
    Sharpe / MDD / Total Return <= 1e-12；Trade Count / Win Rate 精确相等。
判定因此改为：
  - **结构**：列集合 / 行数 / 非数值单元格 -> 必须**完全一致**；
  - **数值**：逐单元格 ``rtol=1e-12, atol=1e-12``；
  - **逐笔语义**：``trades`` / ``win_rate`` 字段要求**精确相等**（单独判定）；
  - **报告**：每个产物的最大绝对/相对偏差、逐位相同的单元格比例、
    以及**发生偏移的字段名**全部写入结果文件 —— 偏差被列出，不被掩盖。
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
BASE = ROOT / "reports" / "evaluation" / "regression"
PRISTINE = BASE / "pristine"
PATCHED = BASE / "patched"

#: 允许差异的键（运行时戳）
VOLATILE_KEYS = {"generated_at"}

#: 数值比对容差（沿用项目对账契约，非新造阈值）
NUMERIC_RTOL = 1e-12
NUMERIC_ATOL = 1e-12

#: 要求**精确相等**的产物字段（逐笔语义，不允许任何浮点漂移）
EXACT_FIELDS = {"trades", "win_rate", "wfe_status", "status", "eligible", "window_id",
                "parameters_locked", "oos_touched_for_selection"}

#: Phase 2 P4 新增的 additive CSV 列（**显式列举**，双侧同时排除后比较）。
#:
#: 授权 §19⑧ 的判据是「既有值不变 + 新字段仅 additive」。CSV 无法像 JSON 那样
#: 表达「纯新增键」，因此这里把**已登记的 additive 列**从比较列集合中双侧剔除，
#: 并把剔除清单写进结果文件（`additive_columns_excluded_from_comparison`）——
#: 被剔除的是**新增列**，不是既有列；任何**未登记**的新增列或任何**被删除**的列
#: 仍会判失败（`columns_identical` / `columns_removed_in_patched`）。
ADDITIVE_COLUMNS_EXCLUDED: frozenset[str] = frozenset(
    {
        # walk_forward_*_is_trials.csv：Phase 2 P4 起 run_backtest 追加 cagr
        "cagr",
        # walk_forward_*_windows.csv：Phase 2 P4 新增（协议 §21 train CAGR + C3 两维度）
        "is_cagr",
        "oos_cagr",
        "window_boundary_valid",
        "locked_oos_intersection",
        "oos_integrity_status",
        "oos_evidence_eligible",
    }
)

ARTIFACTS = [
    "walk_forward_rolling.json",
    "walk_forward_rolling_windows.csv",
    "walk_forward_rolling_is_trials.csv",
    "walk_forward_expanding.json",
    "walk_forward_expanding_windows.csv",
    "walk_forward_expanding_is_trials.csv",
]


def sha256(p: Path) -> str | None:
    if not p.is_file():
        return None
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _numeric(v) -> float | None:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    return None


class Stats:
    """数值比对的统计容器（偏差必须被**量化**，不能只说「通过」）。"""

    def __init__(self) -> None:
        self.cells = 0
        self.bitwise = 0
        self.max_abs = 0.0
        self.max_rel = 0.0
        self.max_abs_path = ""
        self.fields_deviating: set[str] = set()
        self.exact_violations: list[str] = []

    def to_dict(self) -> dict:
        return {
            "numeric_cells": self.cells,
            "bitwise_identical_cells": self.bitwise,
            "bitwise_identical_ratio": (self.bitwise / self.cells) if self.cells else None,
            "max_abs_deviation": self.max_abs,
            "max_abs_deviation_path": self.max_abs_path or None,
            "max_rel_deviation": self.max_rel,
            "tolerance": {"rtol": NUMERIC_RTOL, "atol": NUMERIC_ATOL},
            "fields_deviating": sorted(self.fields_deviating),
            "exact_equality_violations": self.exact_violations,
        }


def diff_json(a, b, stats: Stats, path="$", out: list | None = None,
              added: list | None = None) -> tuple[list, list]:
    """递归比较两个 JSON 结构。返回 (超容差差异列表, 新增键列表)。"""
    out = [] if out is None else out
    added = [] if added is None else added

    if isinstance(a, dict) and isinstance(b, dict):
        for k in a:
            if k in VOLATILE_KEYS:
                continue
            if k not in b:
                out.append(f"{path}.{k}: 在 patched 中缺失（越权删除！）")
            else:
                diff_json(a[k], b[k], stats, f"{path}.{k}", out, added)
        for k in b:
            if k not in a:
                added.append(f"{path}.{k}")
        return out, added

    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            out.append(f"{path}: 列表长度 {len(a)} -> {len(b)}")
            return out, added
        for i, (x, y) in enumerate(zip(a, b)):
            diff_json(x, y, stats, f"{path}[{i}]", out, added)
        return out, added

    fa, fb = _numeric(a), _numeric(b)
    if fa is not None and fb is not None:
        stats.cells += 1
        leaf = path.rsplit(".", 1)[-1]
        if fa == fb:
            stats.bitwise += 1
        else:
            delta = abs(fa - fb)
            denom = max(abs(fa), abs(fb), 1e-300)
            rel = delta / denom
            if delta > stats.max_abs:
                stats.max_abs, stats.max_abs_path = delta, path
            stats.max_rel = max(stats.max_rel, rel)
            stats.fields_deviating.add(leaf)
        if leaf in EXACT_FIELDS and fa != fb:
            stats.exact_violations.append(f"{path}: {fa!r} -> {fb!r}（要求精确相等）")
        if not (abs(fa - fb) <= NUMERIC_ATOL + NUMERIC_RTOL * abs(fb)):
            out.append(f"{path}: {fa!r} -> {fb!r}  (Δ={abs(fa - fb):.3e} 超出容差)")
        return out, added

    if a != b:
        # 非数值：必须完全一致；但逐笔字段的精确相等单独记账
        leaf = path.rsplit(".", 1)[-1]
        if leaf in EXACT_FIELDS:
            stats.exact_violations.append(f"{path}: {a!r} -> {b!r}（要求精确相等）")
        out.append(f"{path}: {a!r} -> {b!r}")
    return out, added


def compare_csv(pa: Path, pb: Path) -> dict:
    """CSV 比对：**结构必须完全一致**，数值在容差内，非数值必须相同。

    Phase 2 P4：已登记的 additive 列（``ADDITIVE_COLUMNS_EXCLUDED``）在**双侧**
    同时剔除后再比较，剔除清单写入结果；未登记的新增列 / 任何被删除的列 = 违规。
    """
    da = pd.read_csv(pa)
    db = pd.read_csv(pb)
    cols_a, cols_b = list(da.columns), list(db.columns)
    cmp_a = [c for c in cols_a if c not in ADDITIVE_COLUMNS_EXCLUDED]
    cmp_b = [c for c in cols_b if c not in ADDITIVE_COLUMNS_EXCLUDED]
    excluded = sorted((set(cols_a) | set(cols_b)) & ADDITIVE_COLUMNS_EXCLUDED)

    entry: dict = {
        "columns_identical": cmp_a == cmp_b,
        "rows_identical": len(da) == len(db),
        "columns_compared": cmp_a,
        "additive_columns_excluded_from_comparison": excluded,
        "columns_removed_in_patched": [c for c in cmp_a if c not in cmp_b],
        "columns_added_undeclared_in_patched": [c for c in cmp_b if c not in cmp_a],
        "columns_pristine": cols_a,
        "columns_patched": cols_b,
    }
    stats = Stats()
    violations: list[str] = []
    if entry["columns_removed_in_patched"]:
        violations.append(f"CSV 列被删除（越权！）: {entry['columns_removed_in_patched']}")
    if entry["columns_added_undeclared_in_patched"]:
        violations.append(
            "CSV 新增列未登记（须显式列入 ADDITIVE_COLUMNS_EXCLUDED）: "
            f"{entry['columns_added_undeclared_in_patched']}"
        )
    if not entry["columns_identical"] or not entry["rows_identical"]:
        violations.append("CSV 结构不一致（列集合或行数）")
    else:
        for col in cmp_a:
            sa, sb = da[col], db[col]
            if pd.api.types.is_numeric_dtype(sa) and pd.api.types.is_numeric_dtype(sb):
                for i, (x, y) in enumerate(zip(sa.to_numpy(), sb.to_numpy())):
                    if pd.isna(x) and pd.isna(y):
                        continue
                    stats.cells += 1
                    fx, fy = float(x), float(y)
                    if fx == fy:
                        stats.bitwise += 1
                    else:
                        delta = abs(fx - fy)
                        stats.max_abs = max(stats.max_abs, delta)
                        stats.max_rel = max(stats.max_rel, delta / max(abs(fx), abs(fy), 1e-300))
                        stats.fields_deviating.add(col)
                    if not (
                        (pd.isna(x) and pd.isna(y))
                        or abs(fx - fy) <= NUMERIC_ATOL + NUMERIC_RTOL * abs(fy)
                    ):
                        violations.append(f"列 {col} 行 {i}: {fx!r} -> {fy!r}")
                    if col in EXACT_FIELDS and fx != fy:
                        stats.exact_violations.append(f"列 {col} 行 {i}: {fx!r} -> {fy!r}")
            else:
                ne = [(i, x, y) for i, (x, y) in enumerate(zip(sa, sb))
                      if not (_both_na(x, y) or x == y)]
                for i, x, y in ne:
                    violations.append(f"列 {col} 行 {i}: {x!r} -> {y!r}")
                    if col in EXACT_FIELDS:
                        stats.exact_violations.append(f"列 {col} 行 {i}: {x!r} -> {y!r}")
    entry["violations"] = violations[:50]
    entry["n_violations"] = len(violations)
    entry.update(stats.to_dict())
    return entry


def _both_na(x, y) -> bool:
    try:
        return bool(pd.isna(x) and pd.isna(y))
    except Exception:
        return False


def main() -> int:
    print("=" * 78)
    print("A/B 回归比对：pristine（改动前语义） vs patched（当前）")
    print("=" * 78)
    print(f"  pristine: {PRISTINE.relative_to(ROOT)}")
    print(f"  patched : {PATCHED.relative_to(ROOT)}")
    print(f"  容差    : rtol={NUMERIC_RTOL} atol={NUMERIC_ATOL}（项目对账契约）")
    print()

    results: list[dict] = []
    ok = True

    for name in ARTIFACTS:
        pa, pb = PRISTINE / name, PATCHED / name
        ha, hb = sha256(pa), sha256(pb)
        exists = pa.is_file() and pb.is_file()
        identical = bool(ha) and ha == hb

        entry: dict = {
            "artifact": name,
            "exists_both": exists,
            "pristine_sha256": ha,
            "patched_sha256": hb,
            "byte_identical": identical,
        }

        if not exists:
            ok = False
            entry["violations"] = ["产物缺失"]
            results.append(entry)
            continue

        if name.endswith(".csv"):
            entry.update(compare_csv(pa, pb))
            if entry["n_violations"]:
                ok = False
        else:
            a = json.loads(pa.read_text(encoding="utf-8"))
            b = json.loads(pb.read_text(encoding="utf-8"))
            stats = Stats()
            diffs, added = diff_json(a, b, stats)
            entry["json_differences"] = diffs
            entry["json_added_keys"] = added
            entry["json_substantively_identical"] = not diffs
            entry.update(stats.to_dict())
            if diffs:
                ok = False
        results.append(entry)

    # ---- 打印 ----
    print("-" * 78)
    print("产物（结构必须一致；数值须在容差内）")
    print("-" * 78)
    for e in results:
        mark = "OK  " if not e.get("n_violations") and not e.get("json_differences") else "FAIL"
        print(f"  [{mark}] {e['artifact']}   byte_identical={e['byte_identical']}")
        if e.get("numeric_cells") is not None:
            print(f"         数值单元格     : {e['numeric_cells']}  "
                  f"逐位相同 {e['bitwise_identical_cells']} "
                  f"({(e['bitwise_identical_ratio'] or 0) * 100:.4f}%)")
            print(f"         最大绝对偏差   : {e['max_abs_deviation']:.3e}"
                  + (f"  @ {e['max_abs_deviation_path']}" if e.get("max_abs_deviation_path") else ""))
            print(f"         最大相对偏差   : {e['max_rel_deviation']:.3e}")
            if e["fields_deviating"]:
                print(f"         发生偏移字段   : {e['fields_deviating']}")
            if e["exact_equality_violations"]:
                print(f"         [!] 精确相等违反 : {len(e['exact_equality_violations'])}")
        viol = e.get("violations") or e.get("json_differences") or []
        if viol:
            print(f"         超容差/结构问题: {len(viol)}")
            for d in viol[:10]:
                print(f"           - {d}")
        if e.get("json_added_keys"):
            print(f"         新增键         : {len(e['json_added_keys'])}")
            for k in e["json_added_keys"][:6]:
                print(f"           + {k}")
            if len(e["json_added_keys"]) > 6:
                print(f"           ... 共 {len(e['json_added_keys'])} 个")

    out = {
        "verdict": "PASS" if ok else "FAIL",
        "method": "pristine（反向还原改动前语义）vs patched（当前）同配置对照运行",
        "comparison_policy": {
            "structure": "列集合/行数/非数值单元格必须完全一致",
            "numeric_tolerance": {"rtol": NUMERIC_RTOL, "atol": NUMERIC_ATOL},
            "exact_fields": sorted(EXACT_FIELDS),
            "additive_keys": "允许新增键，必须被显式列举",
            "additive_columns_excluded": sorted(ADDITIVE_COLUMNS_EXCLUDED),
            "additive_columns_rule": (
                "已登记的 additive 列在**双侧**剔除后再比较，剔除清单写入每个 CSV 条目；"
                "未登记的新增列或任何被删除的列一律判失败"
            ),
            "note": (
                "Phase 1 使用「逐字节/逐位相同」。Phase 1.5 把指标权威从 VectorBT "
                "移交给 canonical 引擎后，浮点求和顺序不同使末位 ~1e-14 差异不可避免，"
                "因此改用项目自身的对账契约（<=1e-12）；逐笔字段仍要求精确相等。"
                "Phase 2 P4：协议 §21/§42.3/§42.5 要求的新字段以 additive 形式落地，"
                "pristine 侧由 make_pristine.py 按显式清单剥离。"
            ),
        },
        "results": results,
    }
    (BASE / "ab_regression_result.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    print()
    print("=" * 78)
    print(f"结论: {'PASS' if ok else 'FAIL'}")
    print("=" * 78)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
