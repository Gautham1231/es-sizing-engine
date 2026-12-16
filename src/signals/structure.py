"""Swings and market structure: BOS / CHoCH (Phase 4.1).

No lookahead: a swing at bar i is usable only from bar i + n (its confirm bar).
Input: DataFrame with high, low, close and a time-sorted index.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

SWING_N = {"1m": 3, "5m": 3, "15m": 2, "1h": 2, "1d": 2}


def find_swings(df: pd.DataFrame, n: int = 2) -> pd.DataFrame:
    """Fractal swings: above the n bars before, at least as high as the n bars after."""
    if n < 1:
        raise ValueError("n must be >= 1")
    hi, lo, idx = df["high"].to_numpy(), df["low"].to_numpy(), df.index
    rows = []
    for i in range(n, len(df) - n):
        if hi[i] > hi[i - n:i].max() and hi[i] >= hi[i + 1:i + n + 1].max():
            rows.append((idx[i], idx[i + n], i, i + n, "high", hi[i]))
        if lo[i] < lo[i - n:i].min() and lo[i] <= lo[i + 1:i + n + 1].min():
            rows.append((idx[i], idx[i + n], i, i + n, "low", lo[i]))
    cols = ["time", "confirm_time", "bar", "confirm_bar", "kind", "price"]
    return pd.DataFrame(rows, columns=cols).sort_values(["confirm_bar", "bar"], ignore_index=True)


@dataclass
class Structure:
    swings: pd.DataFrame
    events: pd.DataFrame
    trend: pd.Series            # "bullish" / "bearish" / "none" per bar


def market_structure(df: pd.DataFrame, n: int = 2, break_on: str = "close") -> Structure:
    if break_on not in ("close", "wick"):
        raise ValueError("break_on must be 'close' or 'wick'")
    swings = find_swings(df, n)
    close, hi, lo, idx = (df["close"].to_numpy(), df["high"].to_numpy(),
                          df["low"].to_numpy(), df.index)
    up_px = close if break_on == "close" else hi
    dn_px = close if break_on == "close" else lo

    active = {"high": None, "low": None}     # (price, swing_time) of unbroken latest swing
    trend = "none"
    trend_out = np.empty(len(df), dtype=object)
    events = []
    j, sw = 0, swings.to_dict("records")

    for i in range(len(df)):
        while j < len(sw) and sw[j]["confirm_bar"] <= i:
            active[sw[j]["kind"]] = (sw[j]["price"], sw[j]["time"])
            j += 1
        if active["high"] and up_px[i] > active["high"][0]:
            kind = "CHoCH" if trend == "bearish" else "BOS"
            events.append((idx[i], kind, "up", active["high"][0], active["high"][1]))
            trend, active["high"] = "bullish", None
        if active["low"] and dn_px[i] < active["low"][0]:
            kind = "CHoCH" if trend == "bullish" else "BOS"
            events.append((idx[i], kind, "down", active["low"][0], active["low"][1]))
            trend, active["low"] = "bearish", None
        trend_out[i] = trend

    ev = pd.DataFrame(events, columns=["time", "kind", "direction", "level", "swing_time"])
    return Structure(swings, ev, pd.Series(trend_out, index=idx, name="trend"))


def bias_at(structure: Structure, ts: pd.Timestamp) -> str:
    """HTF trend as of ts (last bar at or before ts)."""
    upto = structure.trend.loc[:ts]
    return "none" if upto.empty else upto.iloc[-1]
