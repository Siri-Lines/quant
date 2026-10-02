"""pytest 根配置：把 ``scripts/`` 放进 import path，并提供合成数据夹具。

设计纪律：
  - 测试**不读写 RAW 数据**、**不联网**、**不写实验台账**；
  - 所有夹具均为**合成数据**（确定性 seed），避免测试依赖数据版本；
  - 涉及真实配置文件（split/wf）的测试是**只读**的。
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))


# ======================================================================
# 合成数据夹具
# ======================================================================


@pytest.fixture(scope="session")
def root() -> Path:
    return ROOT


def make_index(n: int, freq: str = "1h", start: str = "2024-01-01") -> pd.DatetimeIndex:
    return pd.date_range(start, periods=n, freq=freq, tz="UTC")


def make_equity(n: int = 500, freq: str = "1h", seed: int = 42, drift: float = 0.00005,
                vol: float = 0.004, start: str = "2024-01-01") -> pd.Series:
    """合成权益曲线（GBM 近似）。"""
    rng = np.random.default_rng(seed)
    r = rng.normal(drift, vol, n)
    eq = 10000.0 * np.exp(np.cumsum(r))
    return pd.Series(eq, index=make_index(n, freq, start), name="equity")


@pytest.fixture
def equity_series() -> pd.Series:
    return make_equity()


@pytest.fixture
def returns_series(equity_series: pd.Series) -> pd.Series:
    r = equity_series.pct_change()
    r.name = "returns"
    return r


@pytest.fixture
def base_input(equity_series: pd.Series, returns_series: pd.Series):
    """一个合法的 EvaluationInput（IS_Train 段）。"""
    from quantlab.evaluation import build_input_from_arrays

    return build_input_from_arrays(
        equity=equity_series,
        returns=returns_series,
        starting_capital=10000.0,
        segment="IS_Train",
        timeframe="1h",
    )


@pytest.fixture
def context():
    from quantlab.evaluation import EvaluationContext, RESEARCH_PHASE

    return EvaluationContext(
        timeframe="1h",
        symbol="BTC/USDT:USDT",
        data_version="TEST_DATA_VERSION",
        configuration_version="TEST_CFG_VERSION",
        code_version="TEST_CODE_VERSION",
        phase=RESEARCH_PHASE,
    )


def make_trades(pnls: list[float], *, entry_prices: float = 100.0,
                exit_prices: float | None = None, size: float = 1.0,
                fees: float = 5.0, status: str = "Closed",
                start: str = "2024-01-01") -> pd.DataFrame:
    """构造与 VBT ``records_readable`` 同构的逐笔明细（含必需列 PnL / Status）。"""
    n = len(pnls)
    idx = make_index(n * 4, "1h", start)
    rows = []
    for i, p in enumerate(pnls):
        rows.append(
            {
                "Exit Trade Id": i,
                "Column": 0,
                "Size": size,
                "Entry Timestamp": idx[i * 4],
                "Avg Entry Price": entry_prices,
                "Entry Fees": fees,
                "Exit Timestamp": idx[i * 4 + 2],
                "Avg Exit Price": exit_prices if exit_prices is not None else entry_prices,
                "Exit Fees": fees,
                "PnL": p,
                "Return": p / 100.0,
                "Direction": "Long",
                "Status": status,
                "Position Id": i,
            }
        )
    return pd.DataFrame(rows)


@pytest.fixture
def trades_df() -> pd.DataFrame:
    # 6 盈 / 4 亏；PnL 已扣费（与 VBT 语义一致）
    return make_trades([120.0, -60.0, 200.0, -80.0, 40.0, -30.0, 90.0, -110.0, 15.0, -5.0])


@pytest.fixture
def input_with_trades(base_input, trades_df):
    from dataclasses import replace

    return replace(base_input, trades=trades_df)
