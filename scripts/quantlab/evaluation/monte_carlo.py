"""Monte Carlo 重采样（P5）—— 稳健性诊断的**唯一权威实现**。

任务书：``reports/phase2-p5-monte-carlo-order.md``（以该文件为准）。

定位与边界（铁律）
------------------
1. **它不是 trial**（§2.4 / §2.5 既有裁定）：不写 trial 台账、不改 ``dsr_n``。
   本模块**不 import** ``quantlab.trials``、**不触碰** ``experiments/`` 下任何
   文件（有静态断言测试钉住）。
2. **不衡量参数选择的过拟合** —— 那是 DSR/PBO 的职责。本模块回答的是
   「若历史以相同分布重演，指标的分布如何」。
3. **纯函数、无 IO**：给定序列与参数，返回确定结果（种子固定 ⇒ 逐位可复现）。
   与 ``metrics.py`` 同一纪律（批量调用必须能安全复用它）。
4. **不重跑策略**：输入是一维策略 bar 收益序列（``float64``，无 NaN）。

方法：平稳 bootstrap（Politis & Romano 1994）
--------------------------------------------
- 块长为**几何分布**，参数 ``mean_block`` = 期望块长（bar 数）；
- 每个位置以概率 ``p = 1/mean_block`` 重新均匀抽取起点，否则沿原序列
  前进一格（循环回绕）；
- ``mean_block = 1`` 即 **i.i.d. bootstrap**（特例，对照用）；
- 平均块长取**策略调仓间隔**（P18 = 720 bar），敏感性 0.5×/2×。

指标口径（与 ``metrics.py`` 逐字一致，测试对账锁死）
----------------------------------------------------
- Sharpe（年化）= ``mean(r)/std(r, ddof=1) * sqrt(AF)``
- total_return = ``prod(1+r) - 1``
- max_drawdown = ``(equity/equity.cummax() - 1).min()``，**带符号（负）**，
  其中 ``equity = starting_capital * cumprod(1+r)``（``starting`` 不影响
  MDD 的比率形式，取 1.0）。

性能：**分批二维向量化**（不做 10000 次 Python 循环）。递推
``idx[t] = idx[t-1]+1 or new_start`` 用「段首值 + 段内偏移」的 ``ffill``
技巧消除循环依赖（``pandas.DataFrame.ffill(axis=1)`` 为 C 实现）。
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd

__all__ = [
    "MC_METHOD_VERSION",
    "stationary_indices",
    "metric_trio",
    "quantiles_summary",
    "run_monte_carlo",
]

MC_METHOD_VERSION: str = "stationary-bootstrap@1.0.0"

#: 分位数（任务书 §3：5% / 50% / 95%）。
QUANTILES: tuple[float, ...] = (0.05, 0.50, 0.95)


# ----------------------------------------------------------------------
# 索引生成
# ----------------------------------------------------------------------

def stationary_indices(
    n: int,
    mean_block: float,
    *,
    n_paths: int,
    rng: np.random.Generator,
) -> np.ndarray:
    """生成 ``n_paths`` 条 stationary-bootstrap 重采样索引（形状 ``(n_paths, n)``）。

    参数
    ------
    n          : 原序列长度（bar 数）。
    mean_block : **期望**块长（bar 数）。``1.0`` ⇒ i.i.d. bootstrap。
    n_paths    : 本批重采样条数。
    rng        : 已固定种子的 ``numpy.random.Generator``。

    实现
    ----
    递推 ``idx[t] = new_start``（概率 ``p=1/mean_block``）否则
    ``idx[t-1]+1 (mod n)``。向量化消递推（**无 NaN 哨兵** —— Q5 纪律：
    生产代码不构造 NaN；哨兵用 ``-1`` 列号 + 整数运算）：

    1. ``renew[b,t]`` ⇒ 位置 ``t`` 是段首；
    2. ``head_pos`` = 每位置**最近段首的列号**（``where(renew, t, -1)`` 的
       ``maximum.accumulate`` —— 段首列号在行内单调递增 ⇒ 传播无歧义）；
    3. ``head_val`` = 段首的起点值（``np.take_along_axis`` gather）；
    4. ``idx = (head_val + (t - head_pos)) % n``（段内偏移逐格 +1）。
    """
    if n <= 0:
        raise ValueError(f"序列长度必须为正（got n={n}）")
    if mean_block < 1.0:
        raise ValueError(f"mean_block 必须 >= 1（iid=1；got {mean_block}）")
    if n_paths <= 0:
        raise ValueError(f"n_paths 必须为正（got {n_paths}）")

    p = 1.0 / float(mean_block)
    # 位置 0 恒为段首（每条路径独立）。
    renew = rng.random((n_paths, n)) < p
    renew[:, 0] = True
    starts = rng.integers(0, n, size=(n_paths, n), dtype=np.int64)

    pos = np.broadcast_to(np.arange(n, dtype=np.int64), (n_paths, n))
    # 最近段首列号：-1 = 尚无段首（位置 0 恒为段首 ⇒ accumulate 后无 -1 残留）。
    head_pos = np.maximum.accumulate(np.where(renew, pos, np.int64(-1)), axis=1)
    head_val = np.take_along_axis(starts, head_pos, axis=1)
    idx = (head_val + (pos - head_pos)) % n
    return idx


# ----------------------------------------------------------------------
# 指标（口径 = metrics.py；向量化实现，测试对账）
# ----------------------------------------------------------------------

def metric_trio(returns: np.ndarray, *, af: float) -> dict[str, np.ndarray]:
    """对 ``(n_paths, n)`` 的重采样收益矩阵逐行算三指标 + 每行 bar 数。

    返回 ``{"sharpe": (P,), "total_return": (P,), "max_drawdown": (P,),
    "n_obs": (P,)}``。

    零波动行 ⇒ sharpe 为自然非有限值（``mean/0`` ⇒ ±inf 或 0/0）——
    **不显式构造**（Q5），``quantiles_summary`` 剔除并**如实报告**剔除数
    （``n_nan``），不静默。
    """
    if returns.ndim != 2:
        raise ValueError(f"returns 必须是二维 (n_paths, n)；got {returns.shape}")
    n_paths, n = returns.shape
    if n < 2:
        raise ValueError(f"每条路径至少 2 个观测（ddof=1 无定义；got n={n}）")

    mean = returns.mean(axis=1)
    sd = returns.std(axis=1, ddof=1)
    with np.errstate(divide="ignore", invalid="ignore"):
        sharpe = mean / sd * math.sqrt(af)  # sd=0 ⇒ 自然 ±inf/NaN（非构造）

    one_plus = 1.0 + returns
    # 逐行 total_return = prod(1+r) - 1（|r| << 1 ⇒ cumprod 安全；不取
    # log-sum 因 r 可为 -1）。
    equity = np.cumprod(one_plus, axis=1)
    total_return = equity[:, -1] - 1.0
    running_max = np.maximum.accumulate(equity, axis=1)
    dd = equity / running_max - 1.0
    mdd = dd.min(axis=1)

    return {
        "sharpe": sharpe,
        "total_return": total_return,
        "max_drawdown": mdd,
        "n_obs": np.full(n_paths, n, dtype=np.int64),
    }


def _finite(a: np.ndarray) -> np.ndarray:
    return a[np.isfinite(a)]


def quantiles_summary(samples: dict[str, np.ndarray]) -> dict[str, Any]:
    """对三指标的样本数组输出 5/50/95 分位 + P(sharpe<=0) + 样本量。

    非有限样本（零波动重采样等）**剔除但如实计数**（``n_nan``）——
    全部非有限 ⇒ 拒绝（fail-closed，不输出沉默的分位数）。
    """
    out: dict[str, Any] = {}
    for k in ("sharpe", "total_return", "max_drawdown"):
        f = _finite(samples[k])
        if f.size == 0:
            raise ValueError(f"{k} 无有限样本（全部非有限）")
        q05, q50, q95 = np.quantile(f, QUANTILES)
        out[k] = {
            "q05": float(q05),
            "q50": float(q50),
            "q95": float(q95),
            "n_finite": int(f.size),
            "n_nan": int(samples[k].size - f.size),
        }
    sh = _finite(samples["sharpe"])
    out["sharpe_le_zero_share"] = float(np.mean(sh <= 0.0))
    return out


# ----------------------------------------------------------------------
# 主入口
# ----------------------------------------------------------------------

def run_monte_carlo(
    returns: np.ndarray | pd.Series,
    *,
    mean_block: float,
    af: float,
    n_resamples: int = 10_000,
    seed: int = 0,
    batch: int = 500,
) -> dict[str, Any]:
    """对一条一维 bar 收益序列做 stationary-bootstrap Monte Carlo。

    返回（可 ``json.dumps`` 的）dict：分位数汇总 + 全部**确定性输入**
    （种子、块长、次数、方法版本）。同种子同输入 ⇒ **逐位相同**。

    ``mean_block=1.0`` 即 i.i.d. bootstrap（对照）。
    """
    if isinstance(returns, pd.Series):
        returns = pd.to_numeric(returns, errors="coerce").to_numpy(dtype="float64")
    returns = np.asarray(returns, dtype="float64")
    if returns.ndim != 1:
        raise ValueError(f"returns 必须一维（got {returns.ndim}）")
    if returns.size == 0:
        raise ValueError("空序列")
    if not np.all(np.isfinite(returns)):
        raise ValueError("returns 含非有限值（NaN/inf）—— 先清洗再重采样")
    if af <= 0:
        raise ValueError(f"af 必须为正（got {af}）")
    if n_resamples <= 0:
        raise ValueError(f"n_resamples 必须为正（got {n_resamples}）")

    n = int(returns.size)
    rng = np.random.default_rng(seed)
    acc = {k: [] for k in ("sharpe", "total_return", "max_drawdown", "n_obs")}

    done = 0
    while done < n_resamples:
        b = min(batch, n_resamples - done)
        idx = stationary_indices(n, mean_block, n_paths=b, rng=rng)
        resampled = returns[idx]  # (b, n) gather
        trio = metric_trio(resampled, af=af)
        for k in acc:
            acc[k].append(trio[k])
        done += b

    samples = {k: np.concatenate(v) for k, v in acc.items()}
    summary = quantiles_summary(samples)
    return {
        "method_version": MC_METHOD_VERSION,
        "mean_block": float(mean_block),
        "n_resamples": int(n_resamples),
        "seed": int(seed),
        "af": float(af),
        "n_bars_input": int(n),
        **summary,
    }
