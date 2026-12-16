import numpy as np
import pandas as pd
import pytest

from src.settings import VolatilityParams
from src.volatility.engine import (
    atr, classify, realized_vol, rolling_percentile, snapshot, true_range,
)

P = VolatilityParams(pct_lookback={"5m": 100, "1h": 100}, periods_per_year={"5m": 69552, "1h": 5796},
                     regime_timeframes=["5m", "1h"], stop_timeframe="5m")


def bars(ranges, base=5000.0, freq="5min"):
    r = np.asarray(ranges, dtype=float)
    idx = pd.date_range("2026-12-01", periods=len(r), freq=freq, tz="UTC")
    return pd.DataFrame({"open": base, "high": base + r / 2, "low": base - r / 2, "close": base}, index=idx)


def test_true_range_counts_gap():
    df = pd.DataFrame({"open": [100, 104], "high": [101, 105], "low": [99, 103], "close": [100, 104]})
    assert true_range(df).tolist() == [2, 5]


def test_atr_constant_range():
    assert atr(bars([2.0] * 50)).iloc[-1] == pytest.approx(2.0)


def test_percentile_of_new_high_is_one():
    assert rolling_percentile(pd.Series(range(50), dtype=float), 20).iloc[-1] == 1.0


def test_classify_thresholds():
    assert [classify(x, P) for x in (0.1, 0.5, 0.8, 0.97)] == ["low", "normal", "high", "extreme"]
    assert classify(float("nan"), P) is None


def test_realized_vol_zero_for_constant_returns():
    close = pd.Series(100 * 1.001 ** np.arange(60))
    assert realized_vol(close, 20, 252).iloc[-1] == pytest.approx(0.0, abs=1e-12)


def test_calm_market_is_normal():
    snap = snapshot({"5m": bars([2.0] * 300), "1h": bars([2.0] * 300, freq="1h")}, P)
    assert snap.regime == "normal" and snap.stop_points == 3.0


def test_spike_takes_most_severe_and_rounds_stop_up():
    spiked = bars([2.0] * 300 + [10.0] * 5)
    snap = snapshot({"5m": spiked, "1h": bars([2.0] * 300, freq="1h")}, P)
    assert snap.timeframes["1h"].regime == "normal"
    assert snap.regime == "extreme"
    assert snap.stop_points == 6.75           # ATR 4.477 x 1.5 = 6.716 -> next tick


def test_short_history_raises():
    with pytest.raises(ValueError):
        snapshot({"5m": bars([2.0] * 10), "1h": bars([2.0] * 10, freq="1h")}, P)


def test_params_reject_bad_thresholds():
    with pytest.raises(ValueError):
        VolatilityParams(low_below=0.8, high_at=0.75)
