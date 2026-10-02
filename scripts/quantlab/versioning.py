"""内容寻址版本（Content-addressed versioning）。

背景（授权 §4）：本项目**不是 Git 仓库**（``git rev-parse`` -> fatal），
无法取 commit SHA，但评估结果必须可追溯到「**哪一版代码算出来的**」。

因此采用**内容寻址**：对**明确枚举的**文件集合求 sha256。

设计纪律（授权 §4 明文要求）：
  1. **不得**对整个项目目录求哈希 —— 那会把报告、缓存、实验产物
     混进版本指纹，使「代码没变但版本号变了」，版本号立刻失去意义。
  2. **必须**显式声明 ``CODE_VERSION_SCOPE``，并**在输出中回显解析后的文件清单**，
     使「这个哈希覆盖了什么」可被独立审计。
  3. ``CODE_VERSION_SCOPE`` 只包含**能影响评估结果**的文件。
  4. 明确排除：``reports/`` / ``logs/`` / ``cache/`` / 临时文件 /
     实验产物 / 生成物 / ``data/``（那属于 ``data_version``）。

算法（确定性，与文件系统遍历顺序无关）::

    code_version = sha256( "quantlab-code-version-v1\\n"
                           + "\\n".join(f"{sha256(relpath)}  {relpath}" for relpath sorted) )

即：先对每个文件求内容哈希，再对「按路径排序的 (哈希, 路径) 行」求总哈希。
路径一律使用 POSIX 分隔符，保证跨平台一致。
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

__all__ = [
    "CODE_VERSION_ALGORITHM",
    "CODE_VERSION_SCOPE_INCLUDE",
    "CODE_VERSION_SCOPE_EXCLUDE",
    "CODE_VERSION_EXCLUDED_ROOTS",
    "DEPENDENCY_SCOPE",
    "code_version_scope_doc",
    "resolve_scope_files",
    "dependency_versions",
    "code_version_manifest",
    "code_version_hash",
    "project_root",
]


#: 算法标识（变更算法时必须递增，否则历史哈希不可比）。
CODE_VERSION_ALGORITHM = "quantlab-code-version-v1"

#: **参与哈希**的路径模式（相对项目根，POSIX 分隔符）。
#:
#: 只含评估层与其**唯一**底层依赖 ``quantlab`` 包：
#:   - ``quantlab/evaluation/*``  指标实现 / 适配器 / 契约 / 引擎 / 治理
#:   - ``quantlab/utils.py``      时间切分、年化因子、严格 JSON 写入
#:   - ``quantlab/versioning.py`` 本模块（哈希算法本身也是被评估行为的一部分）
CODE_VERSION_SCOPE_INCLUDE: tuple[str, ...] = (
    "scripts/quantlab/**/*.py",
)

#: **明确排除**的模式。即便落在 include 内也不参与哈希。
CODE_VERSION_SCOPE_EXCLUDE: tuple[str, ...] = (
    "**/__pycache__/**",
    "**/*.pyc",
    "**/*.pyo",
    "**/.ipynb_checkpoints/**",
    "**/_scratch/**",
    "**/scratch/**",
    "**/*.tmp",
)

#: **明确排除**的根目录（文档化，便于审计「为什么这些不算」）。
CODE_VERSION_EXCLUDED_ROOTS: tuple[str, ...] = (
    "reports/",       # 人类可读产物，含时间戳，非代码
    "logs/",          # 运行日志
    "cache/",         # 缓存
    "experiments/",   # 实验产物（由 data_version / config_hash 追溯）
    "data/",          # 数据（由 data_version 追溯）
    "freqtrade/",     # 独立执行环境，不参与评估指标计算
    "vbt/",           # 独立虚拟环境
    "scripts/quantlab/__pycache__/",
    "results.tsv",    # 实验台账（冻结，非代码）
    "svgresults.tsv", # 同上（若存在）
)

#: 依赖版本参与版本元数据（授权 §4：「相关依赖元数据」）。
#:
#: 注意：这些版本**不进入哈希**，而是并列写入 ``dependency_versions``，
#: 因为依赖升级与应用代码变更应可分别审计。
DEPENDENCY_SCOPE: tuple[str, ...] = (
    "python",
    "numpy",
    "pandas",
    "scipy",
    "vectorbt",
    "deflated_sharpe",
    "statsmodels",
)


def project_root() -> Path:
    """项目根目录（``scripts/quantlab/versioning.py`` -> parents[2]）。"""
    return Path(__file__).resolve().parents[2]


def code_version_scope_doc(root: str | Path | None = None) -> dict[str, Any]:
    """返回 ``CODE_VERSION_SCOPE`` 的**自描述文档**（供审计与输出回显）。"""
    ro = Path(root).resolve() if root else project_root()
    return {
        "algorithm": CODE_VERSION_ALGORITHM,
        "root": str(ro),
        "include": list(CODE_VERSION_SCOPE_INCLUDE),
        "exclude": list(CODE_VERSION_SCOPE_EXCLUDE),
        "excluded_roots": list(CODE_VERSION_EXCLUDED_ROOTS),
        "participating_files": [p.relative_to(ro).as_posix() for p in resolve_scope_files(ro)],
        "statement": (
            "code_version 只覆盖能影响评估结果的文件；"
            "reports/、logs/、cache/、实验产物、data/ 一律排除。"
        ),
    }


def resolve_scope_files(root: str | Path | None = None) -> list[Path]:
    """解析参与哈希的文件清单（按相对路径排序，去重，确定性）。"""
    ro = Path(root).resolve() if root else project_root()
    found: dict[str, Path] = {}

    for pattern in CODE_VERSION_SCOPE_INCLUDE:
        for p in ro.glob(pattern):
            if not p.is_file():
                continue
            rel = p.relative_to(ro).as_posix()
            if _excluded(rel):
                continue
            found[rel] = p

    return [found[k] for k in sorted(found)]


def _excluded(rel_posix: str) -> bool:
    from fnmatch import fnmatch

    for pat in CODE_VERSION_SCOPE_EXCLUDE:
        if fnmatch(rel_posix, pat) or fnmatch("/" + rel_posix, pat):
            return True
        # 逐段匹配，确保 '**/__pycache__/**' 之类生效
        parts = rel_posix.split("/")
        for i in range(len(parts)):
            if fnmatch("/".join(parts[: i + 1]), pat.replace("/**/", "/*")):
                return True
    for ro_dir in CODE_VERSION_EXCLUDED_ROOTS:
        if ro_dir.endswith("/"):
            if rel_posix.startswith(ro_dir):
                return True
        elif rel_posix == ro_dir:
            return True
    return False


def _sha256(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            block = fh.read(chunk)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def code_version_manifest(root: str | Path | None = None) -> dict[str, Any]:
    """完整版本清单：``code_version`` 哈希 + 逐文件哈希 + 依赖版本。"""
    ro = Path(root).resolve() if root else project_root()
    files = resolve_scope_files(ro)
    if not files:
        raise RuntimeError(
            f"CODE_VERSION_SCOPE 解析为空（root={ro}）："
            f"include={CODE_VERSION_SCOPE_INCLUDE}。拒绝产出无意义的版本哈希。"
        )

    per_file: dict[str, str] = {}
    for p in files:
        per_file[p.relative_to(ro).as_posix()] = _sha256(p)

    lines = [f"{per_file[k]}  {k}" for k in sorted(per_file)]
    total = hashlib.sha256(
        (CODE_VERSION_ALGORITHM + "\n" + "\n".join(lines)).encode("utf-8")
    ).hexdigest()

    return {
        "code_version": total,
        "code_version_algorithm": CODE_VERSION_ALGORITHM,
        "n_scope_files": len(per_file),
        "scope_files": per_file,
        "scope_include": list(CODE_VERSION_SCOPE_INCLUDE),
        "scope_exclude": list(CODE_VERSION_SCOPE_EXCLUDE),
        "scope_excluded_roots": list(CODE_VERSION_EXCLUDED_ROOTS),
        "dependency_versions": dependency_versions(),
    }


def code_version_hash(root: str | Path | None = None) -> str:
    """只取 ``code_version`` 哈希（便捷入口）。"""
    return code_version_manifest(root)["code_version"]


def dependency_versions() -> dict[str, str | None]:
    """相关依赖版本。缺失包记为 ``None``（**不猜测**）。"""
    import importlib
    import sys

    out: dict[str, str | None] = {}
    for name in DEPENDENCY_SCOPE:
        if name == "python":
            out[name] = sys.version.split()[0]
            continue
        try:
            mod = importlib.import_module(name)
            out[name] = str(getattr(mod, "__version__", "unknown"))
        except Exception:
            out[name] = None
    return out
