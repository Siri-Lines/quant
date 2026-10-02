"""重新生成 A/B 回归证据（可复现）。

流程（授权 §19：必须证明「成功路径数值未变」）：
  1. ``make_pristine.py``  从**已改动**的 ``scripts/walk_forward.py`` 反向还原出改动前语义；
  2. 以**完全相同的配置**分别运行 pristine 与 patched，各自产出 rolling / expanding 三件套；
  3. ``compare_ab.py`` 逐字节比对 CSV、逐数值比对 JSON，并列举新增键。

判定：
  * ``*_is_trials.csv`` / ``*_windows.csv`` -> 必须逐字节相同；
  * ``*.json`` -> 除 ``generated_at`` 外既有值必须逐位相同；允许**纯新增**键（additive 迁移）。

用法::

    python reports/evaluation/regression/refresh_ab.py
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
ROOT = BASE.parents[2]

PRISTINE_SCRIPT = BASE / "_pristine_walk_forward.py"
PRISTINE_OUT = BASE / "pristine"
PATCHED_OUT = BASE / "patched"

METHODS = ("rolling", "expanding")


def run(cmd: list[str]) -> None:
    print("+", " ".join(cmd), flush=True)
    proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True)
    if proc.returncode != 0:
        sys.stdout.write(proc.stdout[-4000:])
        sys.stderr.write(proc.stderr[-4000:])
        raise SystemExit(f"命令失败（退出码 {proc.returncode}）: {' '.join(cmd)}")


def run_wfo(script: Path, method: str, outdir: Path, ledger: Path) -> None:
    """以**完全相同的配置**运行一侧。

    ``--trial-ledger`` 指向回归目录内的临时账本：A/B 是**控制实验**，
    不参与研究历史的计数，绝不能污染 ``experiments/trial_ledger.tsv``。
    （pristine 副本同样接受该参数 —— 它导入的是当前脚本，CLI 未回退。）
    """
    outdir.mkdir(parents=True, exist_ok=True)
    run(
        [
            sys.executable,
            str(script),
            "--method",
            method,
            "--outdir",
            str(outdir),
            "--trial-ledger",
            str(ledger),
            "--experiment-id",
            f"AB-REGRESSION-{method}",
        ]
    )


def main() -> int:
    # 1) 重建 pristine
    run([sys.executable, str(BASE / "make_pristine.py")])

    # 2) 同配置分别运行（各自独立账本，互不干扰，也不碰生产账本）
    for method in METHODS:
        run_wfo(
            PRISTINE_SCRIPT, method, PRISTINE_OUT,
            BASE / f"_ab_ledger_pristine_{method}.tsv",
        )
        run_wfo(
            ROOT / "scripts" / "walk_forward.py", method, PATCHED_OUT,
            BASE / f"_ab_ledger_patched_{method}.tsv",
        )

    # 3) 比对
    print()
    proc = subprocess.run(
        [sys.executable, str(BASE / "compare_ab.py")], cwd=str(ROOT), text=True
    )
    return proc.returncode


if __name__ == "__main__":
    raise SystemExit(main())
