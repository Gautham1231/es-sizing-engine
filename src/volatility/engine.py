"""Volatility engine (Phase 3): ATR, realized vol, ATR percentile, regime, expected stop.

Input frames: pandas DataFrame per timeframe with columns open, high, low, close
and a time-sorted index (completed bars only).
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

from src.settings import REGIMES, VolatilityParams

SEVERITY = {r: i for i, r in enumerate(REGIMES)}


def true_range(df: pd.DataFrame) -> pd.Series:
    prev_close = df["close"].shift(1)
    parts = pd.concat([df["high"] - df["low"],
                       (df["high"] - prev_close).abs(),
                       (df["low"] - prev_close).abs()], axis=1)
    return parts.max(axis=1)            # first bar: high - low


def atr(df: pd.DataFrame, length: int = 14) -> pd.Series:
    """Wilder's ATR."""
    return true_range(df).ewm(alpha=1 / length, adjust=False, min_periods=length).mean()


def realized_vol(close: pd.Series, window: int, periods_per_year: int) -> pd.Series:
    """Annualized std of log returns."""
    return np.log(close).diff().rolling(window).std() * math.sqrt(periods_per_year)


def rolling_percentile(series: pd.Series, lookback: int) -> pd.Series:
    """Rank of each value within its trailing window, 0..1."""
    return series.rolling(lookback, min_periods=max(20, lookback // 4)).rank(pct=True)


def classify(pct: float, p: VolatilityParams) -> str | None:
    if pct is None or pd.isna(pct):
        return None
    if pct < p.low_below:
        return "low"
    if pct < p.high_at:
        return "normal"
    if pct < p.extreme_at:
        return "high"
    return "extreme"


def add_vol_columns(df: pd.DataFrame, timeframe: str, p: VolatilityParams) -> pd.DataFrame:
    """Full history with atr, atr_pct, rv and regime columns (for backtests and charts)."""
    if timeframe not in p.pct_lookback or timeframe not in p.periods_per_year:
        raise ValueError(f"no pct_lookback/periods_per_year configured for {timeframe}")
    out = df.copy()
    out["atr"] = atr(out, p.atr_length)
    out["atr_pct"] = rolling_percentile(out["atr"], p.pct_lookback[timeframe])
    out["rv"] = realized_vol(out["close"], p.rv_window, p.periods_per_year[timeframe])
    out["regime"] = out["atr_pct"].map(lambda x: classify(x, p))
    return out


@dataclass(frozen=True)
class TimeframeVol:
    timeframe: str
    atr: float
    atr_pct: float | None
    rv: float | None
    regime: str | None


@dataclass(frozen=True)
class VolSnapshot:
    asof: pd.Timestamp
    timeframes: dict[str, TimeframeVol]
    regime: str
    stop_points: float


def _last(df: pd.DataFrame, tf: str, p: VolatilityParams) -> TimeframeVol:
    row = add_vol_columns(df, tf, p).iloc[-1]
    num = lambda x: None if pd.isna(x) else float(x)
    return TimeframeVol(tf, num(row["atr"]), num(row["atr_pct"]), num(row["rv"]), row["regime"])


def snapshot(frames: dict[str, pd.DataFrame], p: VolatilityParams, tick_size: float = 0.25) -> VolSnapshot:
    needed = {*p.regime_timeframes, p.stop_timeframe}
    missing = needed - set(frames)
    if missing:
        raise ValueError(f"missing timeframes: {sorted(missing)}")
    per_tf = {tf: _last(frames[tf], tf, p) for tf in needed}

    unranked = [tf for tf in p.regime_timeframes if per_tf[tf].regime is None]
    if unranked:
        raise ValueError(f"not enough history to rank ATR on {unranked}")
    regime = max((per_tf[tf].regime for tf in p.regime_timeframes), key=SEVERITY.get)

    stop_atr = per_tf[p.stop_timeframe].atr
    if stop_atr is None:
        raise ValueError(f"not enough bars for ATR on {p.stop_timeframe}")
    raw = stop_atr * p.stop_atr_mult
    stop = math.ceil(raw / tick_size - 1e-9) * tick_size

    return VolSnapshot(frames[p.stop_timeframe].index[-1], per_tf, regime, stop)
