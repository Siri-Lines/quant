"""策略适配层（Strategy Adapters）。

两个真实策略落在此包下：``ma_crossover``（趋势跟随）与 ``mean_reversion``
（均值回归）。本包**不**属于评估引擎：策略只产生「目标仓位 / 权益曲线」，
评估（P1–P3）只消费这些数组 —— 两者通过
:class:`quantlab.evaluation.contracts.EvaluationInput` 解耦。

D15 命名约束：``strategy_id != trial_id != experiment_id``；策略标识与版本
由本包定义，评估侧不重复定义。

⚠️ **两个策略模块之间不得相互 import**（独立可比性，见 ``mean_reversion``
模块 docstring 的「有意复制」说明）。
"""

from __future__ import annotations

from .ma_crossover import (
    MACrossoverParams,
    build_equity_for_segment,
    compute_signals,
    signals_to_equity,
)
from .ma_crossover import PARAMETER_NAMES as MA_PARAMETER_NAMES
from .ma_crossover import STRATEGY_ID as MA_STRATEGY_ID
from .ma_crossover import STRATEGY_VERSION as MA_STRATEGY_VERSION
from .mean_reversion import (
    DEFAULT_EXIT_THRESHOLD,
    MeanReversionParams,
    bar_returns as mean_reversion_bar_returns,
)
from .mean_reversion import (
    build_equity_for_segment as mean_reversion_build_equity_for_segment,
)
from .mean_reversion import (
    compute_signals as mean_reversion_compute_signals,
)
from .mean_reversion import (
    signals_to_equity as mean_reversion_signals_to_equity,
)
from .mean_reversion import PARAMETER_NAMES as MR_PARAMETER_NAMES
from .mean_reversion import STRATEGY_ID as MR_STRATEGY_ID
from .mean_reversion import STRATEGY_VERSION as MR_STRATEGY_VERSION
from .cross_sectional import (
    REBALANCE_FREQUENCIES,
    SIGNAL_FAMILIES,
    WEIGHTING_SCHEMES,
    CrossSectionalParams,
)
from .cross_sectional import bar_returns as cs_bar_returns
from .cross_sectional import build_equity_for_segment as cs_build_equity_for_segment
from .cross_sectional import build_target_weights as cs_build_target_weights
from .cross_sectional import compute_scores as cs_compute_scores
from .cross_sectional import signals_to_equity as cs_signals_to_equity
from .cross_sectional import PARAMETER_NAMES as CS_PARAMETER_NAMES
from .cross_sectional import STRATEGY_ID as CS_STRATEGY_ID
from .cross_sectional import STRATEGY_VERSION as CS_STRATEGY_VERSION

#: ``ma_crossover`` 的符号名（含两个**未加前缀**的历史导出，向后兼容）。
MA_CROSSOVER_SYMBOLS: tuple[str, ...] = (
    "MACrossoverParams",
    "PARAMETER_NAMES",
    "STRATEGY_ID",
    "STRATEGY_VERSION",
    "build_equity_for_segment",
    "compute_signals",
    "signals_to_equity",
)

#: ``mean_reversion`` 的符号名（**全部加前缀**，避免与上者同名冲突）。
MEAN_REVERSION_SYMBOLS: tuple[str, ...] = (
    "MR_PARAMETER_NAMES",
    "MR_STRATEGY_ID",
    "MR_STRATEGY_VERSION",
    "DEFAULT_EXIT_THRESHOLD",
    "MeanReversionParams",
    "mean_reversion_bar_returns",
    "mean_reversion_build_equity_for_segment",
    "mean_reversion_compute_signals",
    "mean_reversion_signals_to_equity",
)

#: ``cross_sectional`` 的符号名（**全部加 ``cs_``/``CS_`` 前缀**，避免同名冲突）。
CROSS_SECTIONAL_SYMBOLS: tuple[str, ...] = (
    "CS_PARAMETER_NAMES",
    "CS_STRATEGY_ID",
    "CS_STRATEGY_VERSION",
    "SIGNAL_FAMILIES",
    "WEIGHTING_SCHEMES",
    "REBALANCE_FREQUENCIES",
    "CrossSectionalParams",
    "cs_bar_returns",
    "cs_build_equity_for_segment",
    "cs_build_target_weights",
    "cs_compute_scores",
    "cs_signals_to_equity",
)

__all__ = [
    # ma_crossover（历史导出名保持不变 —— 不得静默改名）
    "MACrossoverParams",
    "PARAMETER_NAMES",
    "STRATEGY_ID",
    "STRATEGY_VERSION",
    "build_equity_for_segment",
    "compute_signals",
    "signals_to_equity",
    # ma_crossover（带前缀的显式别名）
    "MA_PARAMETER_NAMES",
    "MA_STRATEGY_ID",
    "MA_STRATEGY_VERSION",
    # mean_reversion
    "MR_PARAMETER_NAMES",
    "MR_STRATEGY_ID",
    "MR_STRATEGY_VERSION",
    "DEFAULT_EXIT_THRESHOLD",
    "MeanReversionParams",
    "mean_reversion_bar_returns",
    "mean_reversion_build_equity_for_segment",
    "mean_reversion_compute_signals",
    "mean_reversion_signals_to_equity",
    # cross_sectional（横截面市场中性多空，P15）
    "CS_PARAMETER_NAMES",
    "CS_STRATEGY_ID",
    "CS_STRATEGY_VERSION",
    "SIGNAL_FAMILIES",
    "WEIGHTING_SCHEMES",
    "REBALANCE_FREQUENCIES",
    "CrossSectionalParams",
    "cs_bar_returns",
    "cs_build_equity_for_segment",
    "cs_build_target_weights",
    "cs_compute_scores",
    "cs_signals_to_equity",
    # 符号清单（跨策略契约测试消费）
    "MA_CROSSOVER_SYMBOLS",
    "MEAN_REVERSION_SYMBOLS",
    "CROSS_SECTIONAL_SYMBOLS",
]
