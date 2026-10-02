"""Smoke test for the VectorBT environment.

Follows knowledge/quant-protocol.md section 0.1:
  - entries/exits must be shifted by 1 bar to avoid look-ahead bias
  - fees and slippage must always be passed to the backtest

Generates a synthetic price series, runs a crossover strategy, and prints a few
headline metrics. Exits non-zero if anything is misconfigured.
"""

import numpy as np
import pandas as pd
import vectorbt as vbt

N = 500
IDX = pd.date_range("2024-01-01", periods=N, freq="1h", tz="UTC")

rng = np.random.default_rng(42)
close = pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.002, N))), index=IDX)

fast = vbt.MA.run(close, 10).ma
slow = vbt.MA.run(close, 30).ma

# Signal is computed on the closed bar; execute on the NEXT bar -> shift(1).
# NOTE: pandas' shift() upcasts bool -> object, and fillna() does NOT convert it
# back. numba rejects object-dtype arrays ("non-precise type array(pyobject,...)"),
# so an explicit .astype(bool) is mandatory before handing signals to vectorbt.
entries = (fast > slow).shift(1).fillna(False).astype(bool)
exits = (fast < slow).shift(1).fillna(False).astype(bool)

pf = vbt.Portfolio.from_signals(
    close,
    entries,
    exits,
    init_cash=10_000,
    fees=0.0005,      # Binance USDT-perp taker (protocol 6.1)
    slippage=0.0002,  # BTC/USDT-ish slippage
    freq="1h",
)

print("vectorbt version :", vbt.__version__)
print("pandas / numpy   :", pd.__version__, "/", np.__version__)
print("total return     : %.4f%%" % (pf.total_return() * 100))
print("sharpe ratio     : %.4f" % pf.sharpe_ratio())
print("max drawdown     : %.4f%%" % (pf.max_drawdown() * 100))
print("n trades         :", pf.trades.count())
print("SMOKE TEST OK")
