from datetime import date

import pandas as pd

from src.signals.liquidity import ET, find_sweeps, liquidity_levels


def base():
    idx = pd.date_range("2026-12-01 18:00", "2026-12-03 16:55", freq="5min", tz=ET)
    return pd.DataFrame({"open": 5000.0, "high": 5000.5, "low": 4999.5, "close": 5000.0}, index=idx)


def setbar(df, t, high=None, low=None, close=None):
    ts = pd.Timestamp(t, tz=ET)
    for col, v in (("high", high), ("low", low), ("close", close)):
        if v is not None:
            df.loc[ts, col] = v


def scenario():
    df = base()
    setbar(df, "2026-12-01 21:00", high=5005, low=4995)      # Asia range for Dec 2
    setbar(df, "2026-12-02 10:00", high=5010)                  # Dec 2 high -> PDH for Dec 3
    return df


def pick(frame, name, day, col="name"):
    return frame[(frame[col] == name) & (frame.trading_day == day)]


def test_levels_pdh_and_sessions():
    lv = liquidity_levels(scenario())
    asia = pick(lv, "asia_high", date(2026, 12, 2)).iloc[0]
    assert asia.price == 5005 and asia.active_from == pd.Timestamp("2026-12-02 00:00", tz=ET)
    assert pick(lv, "PDH", date(2026, 12, 2)).empty                # no prior day in data
    assert pick(lv, "PDH", date(2026, 12, 3)).iloc[0].price == 5010
    assert pick(lv, "PDL", date(2026, 12, 3)).iloc[0].price == 4995


def test_same_bar_sweep():
    df = scenario()
    sw = pick(find_sweeps(df, liquidity_levels(df)), "asia_high", date(2026, 12, 2), "level_name").iloc[0]
    assert sw.sweep_time == pd.Timestamp("2026-12-02 10:00", tz=ET)
    assert (sw.extreme, sw.direction) == (5010, "short")


def test_no_sweep_before_level_is_active():
    df = scenario()
    lv, sw = liquidity_levels(df), find_sweeps(df, liquidity_levels(df))
    merged = sw.merge(lv, left_on=["level_name", "trading_day"], right_on=["name", "trading_day"])
    assert (merged.wick_time >= merged.active_from).all()


def test_next_bar_sweep():
    df = scenario()
    setbar(df, "2026-12-03 09:30", high=5012, close=5011)
    setbar(df, "2026-12-03 09:35", high=5011.5, close=5008)
    sw = pick(find_sweeps(df, liquidity_levels(df)), "PDH", date(2026, 12, 3), "level_name").iloc[0]
    assert sw.sweep_time == pd.Timestamp("2026-12-03 09:35", tz=ET) and sw.extreme == 5012


def test_two_closes_beyond_breaks_level():
    df = scenario()
    setbar(df, "2026-12-03 09:30", high=5012, close=5011)
    setbar(df, "2026-12-03 09:35", high=5011.5, close=5011)
    setbar(df, "2026-12-03 11:00", high=5013, close=5005)          # later wick does not count
    assert pick(find_sweeps(df, liquidity_levels(df)), "PDH", date(2026, 12, 3), "level_name").empty


def test_low_side_sweep_is_long():
    df = scenario()
    setbar(df, "2026-12-03 10:00", low=4990, close=4999)
    sw = pick(find_sweeps(df, liquidity_levels(df)), "PDL", date(2026, 12, 3), "level_name").iloc[0]
    assert (sw.direction, sw.extreme) == ("long", 4990)


def test_unfinished_session_has_no_level():
    df = scenario().loc[:pd.Timestamp("2026-12-03 03:00", tz=ET)]
    lv = liquidity_levels(df)
    assert pick(lv, "london_high", date(2026, 12, 3)).empty
    assert not pick(lv, "asia_high", date(2026, 12, 3)).empty
