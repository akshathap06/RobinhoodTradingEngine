"""Triple-barrier labeling for long entries.

For each bar we imagine entering long at the close. Over the next `horizon`
bars we check whether price first touches the profit target (entry + tp*ATR) or
the stop (entry - sl*ATR):

  label = 1  -> target hit first  (a winning long)
  label = 0  -> stop hit first, or neither within horizon (not worth taking)

We also return the holding length and realized R for diagnostics. The last
`horizon` bars are dropped (their outcome isn't known yet).
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def triple_barrier(df: pd.DataFrame, atr: pd.Series, tp_mult: float = 1.8,
                   sl_mult: float = 1.3, horizon: int = 12) -> pd.DataFrame:
    high = df["High"].values
    low = df["Low"].values
    close = df["Close"].values
    a = atr.bfill().fillna(pd.Series(close, index=atr.index).mul(0.01)).values
    n = len(df)

    label = np.full(n, np.nan)
    rmult = np.full(n, np.nan)
    held = np.full(n, np.nan)

    for i in range(n - 1):
        entry = close[i]
        av = a[i]
        if not np.isfinite(av) or av <= 0:
            continue
        tp = entry + tp_mult * av
        sl = entry - sl_mult * av
        end = min(i + horizon, n - 1)
        outcome = 0
        r = 0.0
        bars = end - i
        for j in range(i + 1, end + 1):
            if low[j] <= sl:
                outcome = 0
                r = -sl_mult
                bars = j - i
                break
            if high[j] >= tp:
                outcome = 1
                r = tp_mult
                bars = j - i
                break
        else:
            # neither barrier touched within horizon -> mark by final drift
            final = close[end]
            r = (final - entry) / av
            outcome = 1 if r >= tp_mult * 0.5 else 0
        label[i] = outcome
        rmult[i] = r
        held[i] = bars

    out = pd.DataFrame({"label": label, "rmult": rmult, "held": held}, index=df.index)
    out.iloc[-horizon:] = np.nan  # outcomes for the tail are not yet decided
    return out
