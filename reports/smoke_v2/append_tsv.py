"""向 results.tsv 追加一行（仅追加，绝不覆盖）。

保留现有 18 列表头，按列名定位写入，避免列错位。
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TSV = ROOT / "results.tsv"

HEADER = (
    "timestamp_utc\texperiment_id\tstage\tengine\tmethod\tsymbol\ttimeframe\tdata_version\t"
    "config_hash\tis_range\toos_range\tn_windows\toos_sharpe_mean\twfe_mean\t"
    "oos_positive_ratio\tleakage_detected\tstatus\tnotes"
)

row = {
    "timestamp_utc": "2026-09-22T12:45:00+00:00",
    "experiment_id": "EXP-20260922-06-smoke",
    "stage": "PIPELINE_SMOKE_TEST",
    "engine": "vectorbt_vs_freqtrade",
    "method": "DoubleMA_12_26_FIXED",
    "symbol": "BTC/USDT:USDT",
    "timeframe": "1h",
    "data_version": "IS_Train_only_no_data_version",
    "config_hash": "IS_Train_only_no_config_hash",
    "is_range": "2024-01-01T00:00:00+00:00~2025-03-31T00:00:00+00:00",
    "oos_range": "NOT_READ_OOS_LOCKED",
    "n_windows": "1",
    "oos_sharpe_mean": "0.0",
    "wfe_mean": "0.0",
    "oos_positive_ratio": "0.0",
    "leakage_detected": "False",
    "status": "PIPELINE_OK",
    "notes": (
        "smoke test vbt vs ft; strategies=1 trials_count=1; "
        "vbt_trades=180 vbt_sharpe=-0.156267 vbt_maxdd=-0.370010(37.00%) vbt_ret=-14.5498%; "
        "ft_trades=178 ft_sharpe=0.34 ft_maxdd=-0.0883(8.83%) ft_ret=+8.21%; "
        "div_trades=1.11% div_sharpe=317.6% div_maxdd=319.0% div_return=276.0%; "
        "verdict=PIPELINE_FAIL_on_metrics(>50% except trades); "
        "two structural diffs: ft ignores slippage (options/slippage absent in 2026.8) + ft exits on top of cross-down; "
        "HEADER_CONFLICT: task-spec asked 8-col header (experiment_id date strategy_name sharpe max_dd trials_count) "
        "but results.tsv has 18-col header + protocol 12.1 defines 9-col w/ dsr -> kept existing 18-col, appended only"
    ),
}

lines = TSV.read_text(encoding="utf-8").splitlines()
hdr = lines[0].split("\t")
assert hdr == HEADER.split("\t"), f"header mismatch:\n{hdr}"
assert all(k in hdr for k in row), [k for k in row if k not in hdr]
assert not any(l.split("\t")[1:2] == [row["experiment_id"]] for l in lines[1:]), "already exists"

before = len(lines)
TSV.write_text(
    TSV.read_text(encoding="utf-8").rstrip("\n") + "\n" + "\t".join(row[c] for c in HEADER.split("\t")) + "\n",
    encoding="utf-8",
)
after = len(TSV.read_text(encoding="utf-8").splitlines())
print(f"rows before={before} after={after} (+{after-before})")
for l in TSV.read_text(encoding="utf-8").splitlines():
    print(len(l.split("\t")), l.split("\t")[1])
