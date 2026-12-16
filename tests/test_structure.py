import pandas as pd
import pytest

from src.signals.structure import bias_at, find_swings, market_structure


def line(closes):
    idx = pd.date_range("2026-12-01", periods=len(closes), freq="5min", tz="UTC")
    c = pd.Series(closes, index=idx, dtype=float)
    return pd.DataFrame({"open": c, "high": c, "low": c, "close": c})


PATH = [10, 11, 12, 11, 10, 11, 13, 14, 13, 12, 13, 15, 16, 15, 14, 13, 12, 11, 10, 9]


def test_swings_found_with_confirm_bar():
    sw = find_swings(line(PATH), n=1)
    highs = sw[sw.kind == "high"][["bar", "confirm_bar", "price"]].values.tolist()
    lows = sw[sw.kind == "low"][["bar", "confirm_bar", "price"]].values.tolist()
    assert highs == [[2, 3, 12], [7, 8, 14], [12, 13, 16]]
    assert lows == [[4, 5, 10], [9, 10, 12]]


def test_bos_bos_then_choch():
    ev = market_structure(line(PATH), n=1).events
    got = [(e.kind, e.direction, e.level) for e in ev.itertuples()]
    assert got == [("BOS", "up", 12), ("BOS", "up", 14), ("CHoCH", "down", 12)]
    assert ev.time.tolist() == list(line(PATH).index[[6, 11, 17]])


def test_trend_series_and_bias():
    df = line(PATH)
    st = market_structure(df, n=1)
    assert st.trend.iloc[5] == "none" and st.trend.iloc[6] == "bullish" and st.trend.iloc[-1] == "bearish"
    assert bias_at(st, df.index[10]) == "bullish"
    assert bias_at(st, df.index[0] - pd.Timedelta(minutes=5)) == "none"


def test_no_break_before_swing_confirmed():
    # swing high 12 at bar 2 confirms at bar 3; bar 3 itself breaks it only if close > 12
    df = line([10, 11, 12, 11, 12.5])
    ev = market_structure(df, n=1).events
    assert ev.time.tolist() == [df.index[4]]


def test_wick_vs_close():
    idx = pd.date_range("2026-12-01", periods=5, freq="5min", tz="UTC")
    df = pd.DataFrame({"high": [10, 12, 11, 10.5, 12.5], "low": [9, 10, 9.8, 9.5, 10],
                       "close": [9.5, 11, 10, 10, 11.5]}, index=idx)
    df["open"] = df["close"]
    assert market_structure(df, n=1, break_on="close").events.empty
    assert market_structure(df, n=1, break_on="wick").events.direction.tolist() == ["up"]


def test_bad_args_raise():
    with pytest.raises(ValueError):
        find_swings(line(PATH), n=0)
    with pytest.raises(ValueError):
        market_structure(line(PATH), break_on="body")
