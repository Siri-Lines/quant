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
``0``   pytest 全部通过（XML 全绿，且收尾清理无守卫告警）
``1``   pytest 有失败（透传 pytest 退出码）
``2``   清单自校验失败（nodeid 收集不到）—— **须先修清单**
``3``   环境错误（找不到解释器 / pytest 配置缺失）
``10``  **XML 全绿，但收尾清理触发了平台 bulk-delete 守卫**

关于 ``10``（Step 2 收口，2026-10-03）
-----------------------------------
平台注入的 safe-delete shim 会在收尾 ``rmtree`` 一个带**扩展长度前缀**
（``r"\\\\?\\"`` 形式的 Windows verbatim 路径）的
``pytest-of-<user>/garbage-<uuid>`` 时误判「批量删除」并 ``SystemExit(1)``，
把**测试全绿**的一次运行伪装成失败（实测 count=393）。这是平台行为，
**本脚本不修改、不绕过宿主 shim**，只在**自己这一层**把两件事分开表达：

  * 判定以 **JUnit XML 为准**（进程退出码可能被 shim 污染）；
  * XML 全绿 **但** stderr 出现 ``[safe-delete]`` 守卫告警 ⇒ 退出码 **10**
    （=「逻辑通过，但收尾被平台守卫打断」），并打印醒目告警。

**不提供静默忽略开关** —— 守卫告警必须始终可见，否则又会变成「可声明的
状态不是状态」。

``PYTEST_DEBUG_TEMPROOT``（**本入口默认注入**，2026-10-03）
--------------------------------------------------------
默认注入 ``%TEMP%/quant-pytest-tmproot``（**普通路径、在仓库外、不带**扩展长度前缀）。
理由：pytest 默认临时根 ``%TEMP%/pytest-of-<user>`` 在收尾清理 ``garbage-<uuid>``
时会被 Windows 变成**带扩展长度前缀**的 verbatim 路径，使平台 safe-delete shim
**失去临时目录豁免** ⇒ 命中 bulk guard ⇒ ``SystemExit(1)`` ⇒ **测试全绿却报失败**。
实测：默认根下清理目标**带前缀**；改根后**整条 garbage 清理消失、无前缀**。

* 覆盖：``QUANT_PYTEST_TEMPROOT``（设**空串** ⇒ 不注入，供对照）；
* 关闭：``--no-temproot``；
* 约束：该路径**必须**在 ``%TEMP%`` 下（否则**更糟**）、**不在仓库内**
  （``test_p4_real_parquet_wfa`` 断言临时目录在仓库外，放仓库内 ⇒ 19 errors，实测）。
* **该目录由本入口预建**（``mkdir(parents=True, exist_ok=True)``）：pytest **不会**
  自建该根，只在它之下建 ``pytest-of-<user>`` —— 根不存在 ⇒ 每个 ``tmp_path``
  夹具 setup 期即 ``FileNotFoundError``（实测 129 errors）。

用法::

    python scripts/quantlab/run_tests.py --fast          # 快验证（默认）
    python scripts/quantlab/run_tests.py --full          # 全量（收尾验证）
    python scripts/quantlab/run_tests.py --only-slow     # 只跑慢测试
    python scripts/quantlab/run_tests.py --no-temproot   # 对照：退回 pytest 默认根
    python scripts/quantlab/run_tests.py --fast -k amend # 透传 pytest 参数
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

# ----------------------------------------------------------------------
# 常量
# ----------------------------------------------------------------------

ROOT = Path(__file__).resolve().parents[2]
SLOW_LIST = ROOT / "tests" / "slow_tests.txt"

#: 平台 safe-delete 守卫在 stderr 上留下的标记（**只读**，不修改 shim）。
#:
#: 收尾清理误触发时 shim 会打印形如
#: ``[safe-delete][SAFE_DELETE_BULK_CONFIRM_REQUIRED] {"count":393,...}``
#: 然后 ``SystemExit(1)``。我们只**检测**它，不尝试消除或绕过。
_GUARD_MARKER = "[safe-delete]"

#: 退出码：XML 全绿但收尾清理被平台守卫打断（见模块 docstring）。
EXIT_CLEANUP_GUARD = 10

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


#: ``PYTEST_DEBUG_TEMPROOT`` 的默认值 —— **%TEMP% 下的普通路径**。
#:
#: 为什么**默认设置**它（Step 2 收口，2026-10-03）：
#:   * pytest 默认用 ``tempfile.gettempdir()/pytest-of-<user>`` 作临时根；
#:     收尾清理 ``garbage-<uuid>`` 时，Windows 上该路径会**带上扩展长度前缀**
#:     （``\\?\`` verbatim 形式）⇒ 平台 safe-delete shim 的 ``_is_under_root``
#:     **无法**把它与小写 OS 临时目录根对齐 ⇒ **失去临时目录豁免** ⇒ 命中
#:     bulk guard（``SAFE_DELETE_BULK_CONFIRM_REQUIRED``）⇒ 进程 ``SystemExit(1)``
#:     ⇒ **测试全绿却被报成失败**。
#:   * 把临时根显式指向**同类但普通**的路径可**消除**该前缀与整条 garbage 清理
#:     （探针实测：默认根下清理目标带 ``\\?\``；改根后**无该前缀**）。
#:
#: ⚠️ 该路径**必须**：
#:   1. 位于 **``%TEMP%`` 之下**（离开临时目录会失去 shim 豁免，**更糟**）；
#:   2. **不在仓库内** —— ``tests/integration/test_p4_real_parquet_wfa.py`` 断言
#:      pytest 临时目录在**仓库之外**（放进仓库 ⇒ 19 errors，实测）；
#:   3. 是**普通路径**（不用 ``\\?\`` / 不 resolve 成 verbatim）。
#: 用 ``QUANT_PYTEST_TEMPROOT`` 可覆盖；设空串则**不注入**（回退 pytest 默认）。
#:
#: ⚠️ **该目录必须预先存在**（Step 2 收口实测）：``PYTEST_DEBUG_TEMPROOT`` 并非
#: 「pytest 会自动 mkdir」的选项，而是**直接替换** ``tempfile.gettempdir()`` 返回
#: 的根；pytest 随后在它下面 ``mkdir(<root>/pytest-of-<user>)``（``parents=False``）
#: ⇒ **根不存在时每个 ``tmp_path`` 夹具都在 setup 期 ``FileNotFoundError``**
#: （实测：不预建 ⇒ 129 errors，全绿基线被打成失败）。故由
#: :func:`default_temproot` 负责 ``mkdir(parents=True, exist_ok=True)``。
_DEFAULT_TEMPROOT_SUBDIR = "quant-pytest-tmproot"


def default_temproot() -> str | None:
    """返回要注入的 ``PYTEST_DEBUG_TEMPROOT`` 值，并**确保该目录存在**。

    优先级：``QUANT_PYTEST_TEMPROOT``（显式覆盖）> ``%TEMP%/<subdir>``。
    显式设为空串 ⇒ 不注入（退回 pytest 默认，供对照实验）。

    返回 ``None`` 表示**不注入**（调用方不得设该环境变量）。
    """
    override = os.environ.get("QUANT_PYTEST_TEMPROOT")
    if override is not None:
        root = override or None
    else:
        # 注意：**不要** .resolve() —— 避免在已存在 verbatim 别名时把它固化。
        root = str(Path(tempfile.gettempdir()) / _DEFAULT_TEMPROOT_SUBDIR)
    if root:
        # **必须**预建：pytest 只会在该根**之下**建 ``pytest-of-<user>``，
        # 不会替我们创建根本身（不存在 ⇒ 全部 tmp_path 夹具报错）。
        Path(root).mkdir(parents=True, exist_ok=True)
    return root


def _child_env(py: str, temproot: str | None) -> dict[str, str]:
    """构造子进程环境；注入 temproot（若给定）。"""
    env = dict(os.environ)
    if temproot:
        env["PYTEST_DEBUG_TEMPROOT"] = temproot
    return env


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


def collect_nodeids(py: str, temproot: str | None = None) -> set[str]:
    """用 pytest 收集全部 nodeid（**不含** basetemp，避免副作用）。"""
    # 注意：**不能**加 ``-q`` —— 加了之后 ``--collect-only`` 只打印
    # **逐文件计数**（``path: N``），不打印逐条 nodeid，自校验会全部误判为缺失。
    cmd = [
        py, "-m", "pytest", "tests/", "--collect-only",
        *FIXED_ARGS,
    ]
    r = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True,
                       env=_child_env(py, temproot))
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
              basetemp: str | None = None,
              junitxml: str | None = None) -> list[str]:
    cmd = [py, "-m", "pytest", *FIXED_ARGS]
    if basetemp:
        cmd.append("--basetemp=" + basetemp)
    if junitxml:
        cmd.append("--junitxml=" + junitxml)
    if mode == "only-slow":
        cmd += load_slow_list()
    else:
        cmd += ["tests/"]
        if mode == "fast":
            for nid in load_slow_list():
                cmd += ["--deselect", nid]
    cmd += extra
    return cmd


def parse_junitxml(path: str | os.PathLike[str]) -> tuple[bool, str]:
    """解析 JUnit XML，返回 ``(全绿?, 摘要)``。

    判定以 **XML 为准**（进程退出码可能被平台 safe-delete shim 污染）：
      * 文件不存在 / 解析失败 ⇒ ``(False, "missing"|"corrupt")``；
      * 有 ``<failure>`` / ``<error>`` ⇒ ``(False, "N failed, M errors")``；
      * 否则 ⇒ ``(True, "tests=T ...")``。

    注意：``<skipped>`` **不算**失败（项目基线本就含 skipped）。
    """
    p = Path(path)
    if not p.is_file() or p.stat().st_size == 0:
        return False, "missing"
    try:
        root = ET.parse(p).getroot()
    except Exception as e:  # noqa: BLE001
        return False, f"corrupt ({e.__class__.__name__})"
    suites = root if root.tag == "testsuites" else [root]
    tests = failures = errors = skipped = 0
    for s in suites:
        tests += int(s.get("tests", 0) or 0)
        failures += int(s.get("failures", 0) or 0)
        errors += int(s.get("errors", 0) or 0)
        skipped += int(s.get("skipped", 0) or 0)
    if failures == 0 and errors == 0:
        return True, f"tests={tests} failures=0 errors=0 skipped={skipped}"
    return False, f"tests={tests} failures={failures} errors={errors} skipped={skipped}"


def detect_cleanup_guard(stderr_text: str) -> str | None:
    """从子进程 stderr 中检出平台 safe-delete 守卫告警；命中则返回该行。"""
    for line in stderr_text.splitlines():
        if _GUARD_MARKER in line:
            return line.strip()
    return None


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
    ap.add_argument("--no-temproot", action="store_true",
                    help="**不注入** PYTEST_DEBUG_TEMPROOT（退回 pytest 默认临时根）。"
                         "仅供对照实验；默认会注入 %%TEMP%% 下的普通路径。")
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

    # ---- 注入 PYTEST_DEBUG_TEMPROOT（默认开启；见 default_temproot 说明）----
    temproot = None if args.no_temproot else default_temproot()
    if temproot:
        # 目录已由 default_temproot() 预建（pytest 不会自建根，见其 docstring）。
        sys.stderr.write(f"[run_tests] PYTEST_DEBUG_TEMPROOT={temproot}\n")

    # ---- 清单自校验（拦截「改名 = 静默删除」）----
    if mode in ("fast", "only-slow") and not args.no_verify:
        slow = load_slow_list()
        collected = collect_nodeids(py, temproot=temproot)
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

    # ---- 用临时 JUnit XML 作为**权威判定来源**（不依赖被 shim 污染的 RC）----
    # 若调用方已自行传 --junitxml，则尊重之（并以其为判据）。
    user_xml = None
    for a in extra:
        if a.startswith("--junitxml="):
            user_xml = a.split("=", 1)[1]
    tmp_xml = user_xml
    if tmp_xml is None:
        fd, tmp_xml = tempfile.mkstemp(prefix="quant-run-", suffix=".xml")
        os.close(fd)

    cmd = build_cmd(py, mode, extra, basetemp=basetemp, junitxml=tmp_xml)
    sys.stderr.write(f"[run_tests] mode={mode}  cmd={' '.join(cmd)}\n")

    proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True,
                          env=_child_env(py, temproot))
    # 回显子进程输出（保持与旧版一致的可见性）。
    sys.stdout.write(proc.stdout)
    sys.stderr.write(proc.stderr)

    green, summary = parse_junitxml(tmp_xml)
    guard_line = detect_cleanup_guard(proc.stderr)

    if not green:
        # XML 缺失 / 损坏 / 有失败 ⇒ **非零**（透传 pytest RC，缺失用 RC 兜底）。
        rc = proc.returncode if proc.returncode != 0 else 1
        sys.stderr.write(
            f"[run_tests] 判定：XML={summary} ⇒ 失败（退出码 {rc}）\n")
        return rc

    if guard_line is not None:
        sys.stderr.write(
            "\n" + "!" * 72 + "\n"
            "[run_tests] ⚠️  测试逻辑全部通过，但**收尾清理触发了平台 "
            "safe-delete 守卫**。\n"
            f"[run_tests] 守卫输出：{guard_line}\n"
            "[run_tests] 这**不是**测试失败 —— 进程退出码可能被 shim 污染，"
            "本脚本以 XML 为准。\n"
            "[run_tests] 本入口**已默认注入** PYTEST_DEBUG_TEMPROOT="
            f"{temproot or '(未注入)'}；仍触发说明该路径未生效或被 --no-temproot 关闭。\n"
            f"[run_tests] 判定：XML={summary} ⇒ 退出码 {EXIT_CLEANUP_GUARD}"
            "（清理告警）。\n"
            + "!" * 72 + "\n")
        return EXIT_CLEANUP_GUARD

    sys.stderr.write(f"[run_tests] 判定：XML={summary} ⇒ 全部通过（退出码 0）\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
