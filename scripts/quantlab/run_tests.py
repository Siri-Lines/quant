#!/usr/bin/env python
"""测试分层入口 —— 快测试 / 慢测试 / 全量，**单一权威入口**。

问题
----
全量 1132 个用例耗时 ≈128 s，其中 **10 个用例占 ≈110 s（86%）**；
日常验证改一行代码却要等两分钟。但**慢测试不可从终局验证中删除** ——
`test_A30`（27.8 s）验证 trial 登记不污染生产台账，`test_no_repo_pollution`
（20.6 s）验证仓库无污染，二者正是最关键的守卫。

本脚本的做法
------------
1. 慢测试登记在**显式清单** ``tests/slow_tests.txt``（非目录扫描）。
2. 三种模式，底层都是同一条 pytest 命令，只差 ``--deselect``：
   * ``--fast``（默认）：全量 ``--deselect`` 清单内条目 ⇒ 快验证；
   * ``--full``：全量，含慢测试 ⇒ **收尾验证必须用此模式**（不含则不算验证）；
   * ``--only-slow``：只跑清单内条目 ⇒ 慢层单独复现。
3. **自校验**：清单里每个 nodeid 必须能被 pytest 实际收集到；
   收集不到（改名/删除/写错）⇒ 退出码 **2**，不静默继续。
   —— 这正是「改名 = 静默删除」这一高频缺陷的拦截点。
4. 全量口径固定：``-p no:cacheprovider`` + ``--basetemp=<固定目录>``
   ⇒ 消除内置 **safe-delete guard** 造成的 EXIT=1 与汇总行丢失（见执行指令 §0.11）。

安全
----
* **只读**：不写任何仓库文件；只启动 pytest 子进程。
* 不改测试、不改断言、不改名 —— 分层**只影响跑哪些**，不影响**跑什么**。

退出码
------
``0``   pytest 全部通过
``1``   pytest 有失败（透传 pytest 退出码）
``2``   清单自校验失败（nodeid 收集不到）—— **须先修清单**
``3``   环境错误（找不到解释器 / pytest 配置缺失）

用法::

    python scripts/quantlab/run_tests.py --fast          # 快验证（默认）
    python scripts/quantlab/run_tests.py --full          # 全量（收尾验证）
    python scripts/quantlab/run_tests.py --only-slow     # 只跑慢测试
    python scripts/quantlab/run_tests.py --fast -k amend # 透传 pytest 参数
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

# ----------------------------------------------------------------------
# 常量
# ----------------------------------------------------------------------

ROOT = Path(__file__).resolve().parents[2]
SLOW_LIST = ROOT / "tests" / "slow_tests.txt"

#: 全量口径固定的 pytest 附加参数（见执行指令 §0.11）。
#:
#: ``-p no:cacheprovider``：不写 ``.pytest_cache``（避免污染仓库、避免
#: 会话间状态残留）。
#:
#: **关于 ``--basetemp``（Step 2 实测修正）**：本入口**默认不加**
#: ``--basetemp``。原因是——平台内置的 safe-delete shim 只对「**位于 OS
#: 临时目录之下**」的删除豁免；而 ``shutil.rmtree(basetemp根)`` 的目标恰好
#: **等于**临时目录的子目录本身，shim 的 ``_is_under_root`` 对 ``rel in ("", ".")``
#: 返回 False ⇒ **不**豁免 ⇒ 递归删 basetemp 根时命中 bulk guard
#: （``SAFE_DELETE_BULK_CONFIRM_REQUIRED``，count = 累积条目数），
#: 表现为 EXIT=1。更糟的是：**失败与否取决于该目录的历史累积条目数**
#: （<50 时不触发）⇒ 不确定、不可复现。
#: 不加 ``--basetemp`` 时，pytest 在 ``tempfile.gettempdir()/pytest-of-<user>``
#: 下新建临时目录，**单个删除**在 50 阈值之下，不触发 guard。
#: 若确需固定 basetemp（例如排查），用 ``--basetemp-dir`` 显式开启，
#: 并**自行承担**该目录累积 >50 条目后触发 guard 的风险。
FIXED_ARGS: list[str] = ["-p", "no:cacheprovider"]


def _default_basetemp() -> str:
    """固定 basetemp 候选目录（放在系统临时目录下，不入仓库）。

    仅供 ``--basetemp-dir`` 显式开启时使用 —— 见 ``FIXED_ARGS`` 的说明：
    该目录一旦累积 >50 条目，删除时会触发平台 bulk guard。
    """
    return str(Path(tempfile.gettempdir()) / "quant-pytest-basetemp")


def _interpreter() -> str:
    """优先用 VBT venv 的解释器（项目的测试环境）；回落到当前解释器。"""
    for cand in (
        ROOT / "vbt" / ".venv" / "Scripts" / "python.exe",
        ROOT / "vbt" / ".venv" / "bin" / "python",
    ):
        if cand.is_file():
            return str(cand)
    return sys.executable


def load_slow_list() -> list[str]:
    """读取慢测试显式清单（忽略空行与 ``#`` 注释）。"""
    if not SLOW_LIST.is_file():
        return []
    out: list[str] = []
    for raw in SLOW_LIST.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if line:
            out.append(line)
    return out


def collect_nodeids(py: str) -> set[str]:
    """用 pytest 收集全部 nodeid（**不含** basetemp，避免副作用）。"""
    # 注意：**不能**加 ``-q`` —— 加了之后 ``--collect-only`` 只打印
    # **逐文件计数**（``path: N``），不打印逐条 nodeid，自校验会全部误判为缺失。
    cmd = [
        py, "-m", "pytest", "tests/", "--collect-only",
        *FIXED_ARGS,
    ]
    r = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True)
    ids: set[str] = set()
    for line in (r.stdout + r.stderr).splitlines():
        line = line.strip().rstrip("\r")
        if "::" in line:
            ids.add(line.split(" ", 1)[0])
    return ids


def verify_slow_list(slow: list[str], collected: set[str]) -> list[str]:
    """返回清单中**收集不到**的条目（应为空）。"""
    return [nid for nid in slow if nid not in collected]


def build_cmd(py: str, mode: str, extra: list[str],
              basetemp: str | None = None) -> list[str]:
    cmd = [py, "-m", "pytest", *FIXED_ARGS]
    if basetemp:
        cmd.append("--basetemp=" + basetemp)
    if mode == "only-slow":
        cmd += load_slow_list()
    else:
        cmd += ["tests/"]
        if mode == "fast":
            for nid in load_slow_list():
                cmd += ["--deselect", nid]
    cmd += extra
    return cmd


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="测试分层入口（快 / 慢 / 全量）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--fast", action="store_true",
                   help="全量 --deselect 慢测试（默认）")
    g.add_argument("--full", action="store_true",
                   help="全量，含慢测试（收尾验证必须用此模式）")
    g.add_argument("--only-slow", action="store_true",
                   help="只跑慢测试清单")
    ap.add_argument("--no-verify", action="store_true",
                    help="跳过清单自校验（不推荐）")
    ap.add_argument("--basetemp-dir", nargs="?", const="__default__", default=None,
                    metavar="DIR",
                    help="显式固定 basetemp 目录（默认不加；见 FIXED_ARGS 说明）。"
                         "不带值时用 %s" % _default_basetemp())
    args, extra = ap.parse_known_args(argv)

    mode = "full" if args.full else ("only-slow" if args.only_slow else "fast")
    py = _interpreter()
    basetemp = None
    if args.basetemp_dir is not None:
        basetemp = (_default_basetemp() if args.basetemp_dir == "__default__"
                    else args.basetemp_dir)

    # ---- 清单自校验（拦截「改名 = 静默删除」）----
    if mode in ("fast", "only-slow") and not args.no_verify:
        slow = load_slow_list()
        collected = collect_nodeids(py)
        missing = verify_slow_list(slow, collected)
        if missing:
            sys.stderr.write(
                "[run_tests] 慢测试清单自校验失败 —— 以下条目收集不到：\n")
            for nid in missing:
                sys.stderr.write(f"  - {nid}\n")
            sys.stderr.write(
                "[run_tests] 清单与实际测试集不符（改名/删除/写错）。"
                "请先修 tests/slow_tests.txt。退出码 2。\n")
            return 2

    cmd = build_cmd(py, mode, extra, basetemp=basetemp)
    sys.stderr.write(f"[run_tests] mode={mode}  cmd={' '.join(cmd)}\n")
    return subprocess.run(cmd, cwd=str(ROOT)).returncode


if __name__ == "__main__":
    raise SystemExit(main())
