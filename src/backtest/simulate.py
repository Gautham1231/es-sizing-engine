"""Trade simulation on 5m bars (Phase 6.1).

Conservative rules: stop is checked before target on every bar; the fill bar can stop
out but cannot hit target; a bar that opens beyond the stop exits at its open (gap);
stops pay slippage, targets fill at the limit; flat at flat_time or a new trading day.
"""
from __future__ import annotations

from datetime import time

import pandas as pd

from src.plan.trade_plan import trading_day_of
from src.signals.liquidity import ET


def _rel(t: time) -> int:
    """Minutes after the 18:00 ET session open."""
    return ((t.hour * 60 + t.minute) - 18 * 60) % 1440


def simulate_trade(df: pd.DataFrame, setup: pd.Series, tick_size: float = 0.25,
                   slippage_ticks: float = 1.0, flat_time: time = time(15, 55)) -> dict:
    short = setup["direction"] == "short"
    entry, stop, target = float(setup["entry"]), float(setup["stop"]), float(setup["target"])
    slip = slippage_ticks * tick_size
    hi, lo, op, cl, idx = (df["high"].to_numpy(), df["low"].to_numpy(), df["open"].to_numpy(),
                           df["close"].to_numpy(), df.index)
    i0 = idx.get_loc(pd.Timestamp(setup["fill_time"]))
    day0, flat_rel = trading_day_of(idx[i0]), _rel(flat_time)

    def done(i, price, reason):
        pts = (entry - price) if short else (price - entry)
        return {"exit_time": idx[i], "exit_price": round(price, 6), "exit_reason": reason,
                "points": round(pts, 6), "r": round(pts / float(setup["stop_points"]), 3)}

    for i in range(i0, len(df)):
        if i > i0 and (_rel(idx[i].tz_convert(ET).time()) >= flat_rel or trading_day_of(idx[i]) != day0):
            return done(i, op[i], "time")
        if short:
            if hi[i] >= stop:
                return done(i, (max(op[i], stop) if i > i0 else stop) + slip, "stop")
            if i > i0 and lo[i] <= target:
                return done(i, target, "target")
        else:
            if lo[i] <= stop:
                return done(i, (min(op[i], stop) if i > i0 else stop) - slip, "stop")
            if i > i0 and hi[i] >= target:
                return done(i, target, "target")
    return done(len(df) - 1, cl[-1], "open")
