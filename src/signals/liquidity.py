"""Liquidity levels (PDH/PDL, Asia, London) and sweeps (Phase 4.2).

Trading day runs 18:00 ET to 17:00 ET and is labeled by the date it ends.
A level is usable only after its window closes, and resolves once (swept or broken).
"""
from __future__ import annotations

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

ET = ZoneInfo("America/New_York")
SESSION_OPEN_MIN = 18 * 60
SESSIONS = {"asia": (time(19, 0), time(0, 0)), "london": (time(2, 0), time(5, 0))}
LEVEL_COLS = ["name", "side", "price", "active_from", "expires", "trading_day"]
SWEEP_COLS = ["level_name", "side", "level", "trading_day", "wick_time", "sweep_time",
              "extreme", "direction"]


def _rel(t: time) -> int:
    """Minutes after the 18:00 ET session open."""
    return ((t.hour * 60 + t.minute) - SESSION_OPEN_MIN) % 1440


def liquidity_levels(df: pd.DataFrame, sessions: dict = SESSIONS) -> pd.DataFrame:
    et = df.index.tz_convert(ET)
    frame = pd.DataFrame({
        "high": df["high"].to_numpy(),
        "low": df["low"].to_numpy(),
        "tday": (et + pd.Timedelta(hours=6)).date,
        "mins": np.asarray((et.hour * 60 + et.minute - SESSION_OPEN_MIN) % 1440),
    })
    rows, prev = [], None
    for day, g in frame.groupby("tday", sort=True):
        start = pd.Timestamp(datetime.combine(day - timedelta(days=1), time(18, 0)), tz=ET)
        end = pd.Timestamp(datetime.combine(day, time(17, 0)), tz=ET)
        if prev is not None:
            rows.append(("PDH", "high", prev["high"].max(), start, end, day))
            rows.append(("PDL", "low", prev["low"].min(), start, end, day))
        last_min = g["mins"].max()
        for name, (s, e) in sessions.items():
            sm, em = _rel(s), _rel(e)
            if last_min < em:                      # session not finished yet
                continue
            w = g[(g["mins"] >= sm) & (g["mins"] < em)]
            if w.empty:
                continue
            active = start + pd.Timedelta(minutes=em)
            rows.append((f"{name}_high", "high", w["high"].max(), active, end, day))
            rows.append((f"{name}_low", "low", w["low"].min(), active, end, day))
        prev = g
    return pd.DataFrame(rows, columns=LEVEL_COLS)


def find_sweeps(df: pd.DataFrame, levels: pd.DataFrame, tick_size: float = 0.25,
                min_ticks: int = 1, max_extra_bars: int = 1) -> pd.DataFrame:
    hi, lo, cl, idx = (df["high"].to_numpy(), df["low"].to_numpy(),
                       df["close"].to_numpy(), df.index)
    through = min_ticks * tick_size
    out = []
    for lv in levels.itertuples(index=False):
        high = lv.side == "high"
        i0 = idx.searchsorted(pd.Timestamp(lv.active_from).tz_convert(idx.tz))
        i1 = idx.searchsorted(pd.Timestamp(lv.expires).tz_convert(idx.tz))
        for i in range(i0, i1):
            hit = hi[i] >= lv.price + through if high else lo[i] <= lv.price - through
            if not hit:
                continue
            for k in range(max_extra_bars + 1):
                j = i + k
                if j >= len(df):
                    break
                inside = cl[j] <= lv.price if high else cl[j] >= lv.price
                if inside:
                    extreme = hi[i:j + 1].max() if high else lo[i:j + 1].min()
                    out.append((lv.name, lv.side, lv.price, lv.trading_day, idx[i], idx[j],
                                extreme, "short" if high else "long"))
                    break
            break                                   # level resolved: swept or broken
    return pd.DataFrame(out, columns=SWEEP_COLS).sort_values("sweep_time", ignore_index=True)
