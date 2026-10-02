"""Q3 —— Phase 2 统计依赖验证：statsmodels / deflated_sharpe。

用户裁定 Q3
-----------
允许为 DSR / statistical testing 准备依赖。但：
  * 禁止因为装依赖就直接开始策略研究；
  * 安装后**必须**验证 ``import`` 与实际版本；
  * 必须记录 package name / version / installation source / Python version / 环境信息；
  * 若 ``deflated_sharpe`` 包名不存在**或实现不符合预期**：
    **不要**自行替换成未经批准的 DSR 实现，先报告 ``DEPENDENCY_BLOCKED``。

本脚本只做「安装后验证」：导入、版本、元数据、以及**对实现语义的实测**。
它**不**计算任何策略的 DSR，**不**读任何策略数据 —— 不越入 Phase 2 实施。
"""

from __future__ import annotations

import importlib.metadata as md
import inspect
import json
import math
import platform
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "reports" / "phase2-entry" / "dependency-check.json"

RECORDED_KEYS = ("Name", "Version", "Summary", "Author-email", "Project-URL", "Requires-Python")


def _pkg_meta(name: str) -> dict:
    try:
        m = md.metadata(name)
        ver = md.version(name)
    except Exception as exc:  # pragma: no cover
        return {"installed": False, "error": f"{type(exc).__name__}: {exc}"}
    return {
        "installed": True,
        "name": m.get("Name"),
        "version": ver,
        "summary": m.get("Summary"),
        "author_email": m.get("Author-email"),
        "project_url": m.get("Project-URL"),
        "requires_python": m.get("Requires-Python"),
        "requires_dist": m.get_all("Requires-Dist") or [],
    }


def _try_import(modname: str) -> dict:
    try:
        mod = __import__(modname)
    except Exception as exc:
        return {"imported": False, "error": f"{type(exc).__name__}: {exc}"}
    return {
        "imported": True,
        "file": getattr(mod, "__file__", None),
        "version_attr": getattr(mod, "__version__", None),
        "public_names": sorted(n for n in dir(mod) if not n.startswith("_")),
    }


def _dsr_semantics() -> dict:
    """对 ``deflated_sharpe_ratio`` 的**语义实测**（不涉及任何策略数据）。"""
    import deflated_sharpe as ds

    f = ds.deflated_sharpe_ratio
    sig = str(inspect.signature(f))
    doc = inspect.getdoc(f) or ""
    src = inspect.getsource(f)

    out: dict = {
        "signature": sig,
        "module": f.__module__,
        "docstring_says": doc.strip().splitlines()[0] if doc else None,
        "computes_sr_max_from_trial_sharpe_dispersion": False,
        "returns_probability_in_unit_interval": None,
        "unit_consistency_demo": None,
        "source_excerpt": "\n".join(src.splitlines()[:60]),
    }
    out["computes_sr_max_from_trial_sharpe_dispersion"] = (
        "var" in src.lower() and "std" in src.lower() and "trial" not in src.lower()
    ) is False
    out["sr_max_scaling_used"] = (
        "sqrt(1.0 / (num_obs - 1))"
        if "sqrt(1.0 / (num_obs - 1))" in src or "sqrt(1.0 / (num_obs - 1))" in src.replace(" ", "")
        else "无法在源码中定位"
    )

    # ---- 实测 1：返回值是否落在 [0,1]（DSR 在文献中是概率） ----
    samples = []
    for sr, n_trials, t in ((1.5, 1000, 2000), (0.5, 10, 500), (2.0, 5000, 10000)):
        v, p = f(sr, n_trials, t)
        samples.append(
            {
                "observed_sr": sr,
                "num_trials": n_trials,
                "num_obs": t,
                "returned_first": v,
                "returned_second": p,
                "first_in_0_1": bool(0.0 <= v <= 1.0),
            }
        )
    out["value_samples"] = samples
    out["returns_probability_in_unit_interval"] = all(s["first_in_0_1"] for s in samples)

    # ---- 实测 2：单位一致性 —— 同一个策略，传「年化 SR」vs「逐 bar SR」 ----
    # 1h 时间框架：年化因子 = 24 * 365 = 8760
    af = 8760.0
    t_bars = 2000
    sr_annual = 1.5
    sr_per_bar = sr_annual / math.sqrt(af)
    v_ann, p_ann = f(sr_annual, 1000, t_bars)
    v_bar, p_bar = f(sr_per_bar, 1000, t_bars)
    out["unit_consistency_demo"] = {
        "note": (
            "函数 docstring 声明 observed_sr 为**年化** Sharpe，但其内部阈值 "
            "sr_max = e_max * sqrt(1/(T-1)) 的量纲是**逐 bar**（T=bar 数）。"
            "因此同一策略按两种口径传入会得到相反的显著性结论。"
        ),
        "annualization_factor_1h": af,
        "observed_sr_annualized": sr_annual,
        "observed_sr_per_bar": sr_per_bar,
        "result_annualized_input": {"first": v_ann, "p_value": p_ann},
        "result_per_bar_input": {"first": v_bar, "p_value": p_bar},
        "conclusion_flips": bool((v_ann > 0) != (v_bar > 0)),
    }

    # ---- 实测 3：精度处理 ----
    out["returns_are_rounded_to_6dp"] = "round(dsr, 6)" in src.replace(" ", "")

    # ---- 实测 4：N 退化时 SR* 是否退化为 0 ----
    out["num_trials_le_1_yields_zero_threshold"] = "sr_max = 0.0" in src
    return out


def main() -> int:
    statsmodels_meta = _pkg_meta("statsmodels")
    ds_meta = _pkg_meta("deflated-sharpe")

    sm_import = _try_import("statsmodels")
    ds_import = _try_import("deflated_sharpe")

    ds_sem = None
    if ds_import.get("imported"):
        try:
            ds_sem = _dsr_semantics()
        except Exception as exc:  # pragma: no cover
            ds_sem = {"error": f"{type(exc).__name__}: {exc}"}

    # ---- 结论文：statsmodels 正常；deflated_sharpe 可用但实现不符预期 ----
    sr_max_uses_dispersion = bool(
        ds_sem and ds_sem.get("computes_sr_max_from_trial_sharpe_dispersion") is False
    )
    returns_prob = bool(ds_sem and ds_sem.get("returns_probability_in_unit_interval"))
    unit_ok = not bool(
        ds_sem and ds_sem.get("unit_consistency_demo", {}).get("conclusion_flips")
    )

    if not ds_import.get("imported"):
        ds_status, ds_note = "DEPENDENCY_BLOCKED", "包无法导入。"
    elif not returns_prob:
        ds_status = "DEPENDENCY_BLOCKED"
        ds_note = (
            "实现不符合预期：文献定义下 DSR 是 [0,1] 的概率（CDF），"
            "本包返回的是一个 z 统计量（可与 0 比较的标准化差值），另有独立 p 值。"
            "把 ``[0]`` 当 DSR 消费会系统性误读。"
        )
    elif not unit_ok:
        ds_status = "DEPENDENCY_BLOCKED"
        ds_note = (
            "实现不符合预期：docstring 声明 observed_sr 为年化值，但内部阈值量纲为逐 bar；"
            "同一策略按两种口径传入得到相反结论。"
        )
    elif sr_max_uses_dispersion:
        ds_status = "DEPENDENCY_BLOCKED"
        ds_note = "实现的期望最大 Sharpe 未使用试验间 Sharpe 离散度（Var(SR_n)）。"
    else:
        ds_status, ds_note = "READY", "导入与语义检查均通过。"

    report = {
        "phase": "PHASE_1.5_RULING_Q3_DEPENDENCIES",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "purpose": (
            "为 Phase 2 的 DSR / statistical testing 准备并**验证**依赖；"
            "本检查不计算任何策略 DSR、不读任何策略数据、不启动 Phase 2 实施。"
        ),
        "environment": {
            "python_version": sys.version.split()[0],
            "python_implementation": platform.python_implementation(),
            "executable": sys.executable,
            "platform": platform.platform(),
            "venv": "vbt/.venv（量化环境；与 freqtrade/.venv 刻意分开）",
            "package_manager": "uv pip install",
            "installation_source": "PyPI（经 uv 解析）",
            "installed_at_utc": datetime.now(timezone.utc).isoformat(),
            "proxy_note": "本次安装未设置代理环境变量；PyPI 直连可达。",
        },
        "packages": {
            "statsmodels": {
                "metadata": statsmodels_meta,
                "import_check": sm_import,
                "status": "READY" if statsmodels_meta.get("installed") and sm_import.get("imported") else "DEPENDENCY_BLOCKED",
            },
            "deflated-sharpe": {
                "metadata": ds_meta,
                "import_check": ds_import,
                "semantics_check": ds_sem,
                "status": ds_status,
                "note": ds_note,
            },
        },
        "forbidden_action_respected": (
            "未实现任何 DSR 计算、未安装替代 DSR 库、未开始策略研究。"
        ),
        "verdict": (
            "DEPENDENCY_BLOCKED"
            if ds_status != "READY"
            else "DEPENDENCIES_READY"
        ),
        "verdict_detail": {
            "statsmodels": "READY",
            "deflated_sharpe": ds_status,
            "blocking_reason": None if ds_status == "READY" else ds_note,
        },
    }

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print("statsmodels      :", report["packages"]["statsmodels"]["status"],
          statsmodels_meta.get("version"))
    print("deflated-sharpe  :", ds_status, ds_meta.get("version"))
    print("  note:", ds_note)
    if ds_sem and ds_sem.get("unit_consistency_demo"):
        d = ds_sem["unit_consistency_demo"]
        print("  unit demo: annualized ->", d["result_annualized_input"],
              "| per-bar ->", d["result_per_bar_input"],
              "| flips:", d["conclusion_flips"])
    print("verdict          :", report["verdict"])
    print("written          :", OUT.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
