import pandas as pd
import pytest

from src.signals.liquidity import ET
from src.signals.params import SignalParams
from src.signals.setups import build_setups, to_4h

P = SignalParams(swing_n={"5m": 1})


def scenario(asia_low=4980.0):
    idx = pd.date_range("2026-12-01 18:00", "2026-12-02 16:55", freq="5min", tz=ET)
    df = pd.DataFrame({"open": 5000.0, "high": 5000.5, "low": 4999.5, "close": 5000.0,
                       "volume": 100.0}, index=idx)
    bars = {
        "2026-12-01 21:00": dict(high=5005),                                   # Asia high
        "2026-12-01 22:00": dict(low=asia_low),                                # Asia low (target)
        "2026-12-02 09:20": dict(low=4999.0),                                  # 5m swing low
        "2026-12-02 09:25": dict(open=5000, high=5002.5, low=4999.75, close=5002),   # order block
        "2026-12-02 09:30": dict(open=5004, high=5007, low=5002.5, close=5003, volume=400),  # sweep
        "2026-12-02 09:35": dict(open=5003, high=5003.5, low=5000, close=5000.5, volume=400),
        "2026-12-02 09:40": dict(open=5000.5, high=5001, low=4998, close=4998.5, volume=400),  # break
        "2026-12-02 09:45": dict(open=4998.5, high=4999, low=4997, close=4998),
        "2026-12-02 09:50": dict(open=4998, high=5001.25, low=4998, close=5000),     # retrace fill
    }
    for t, cols in bars.items():
        for col, v in cols.items():
            df.loc[pd.Timestamp(t, tz=ET), col] = float(v)
    return df


def mirror(df, axis=10000.0):
    out = df.copy()
    out["high"], out["low"] = axis - df["low"], axis - df["high"]
    out["open"], out["close"] = axis - df["open"], axis - df["close"]
    return out


def only(st, direction):
    rows = st[st.direction == direction]
    assert len(rows) == 1
    return rows.iloc[0]


def test_short_setup_entry_stop_target_fill():
    s = only(build_setups(scenario(), {}, P), "short")
    assert s.levels == "asia_high"
    assert s.confirm_time == pd.Timestamp("2026-12-02 09:40", tz=ET)
    assert (s.entry, s.stop, s.target, s.target_source) == (5001.0, 5007.25, 4980.0, "liquidity")
    assert s.r_multiple == 3.36
    assert s.status == "filled" and s.fill_time == pd.Timestamp("2026-12-02 09:50", tz=ET)


def test_confluence_score_and_threshold():
    s = only(build_setups(scenario(), {}, P), "short")
    assert (s.fvg, s.ob, s.vol_surge, s.session_pts, s.bias_pts) == (True, True, True, 1.0, 0.0)
    assert s.score == 4 and s["take"] and s.confluence_scale == pytest.approx(4 / 7)
    strict = SignalParams(swing_n={"5m": 1}, min_score=4.5)
    s2 = only(build_setups(scenario(), {}, strict), "short")
    assert not s2["take"] and s2.confluence_scale == 0


def test_target_capped_at_4r():
    s = only(build_setups(scenario(asia_low=4960), {}, P), "short")
    assert (s.target, s.target_source, s.r_multiple) == (4976.0, "cap", 4.0)


def test_fixed_2r_when_no_level_far_enough():
    s = only(build_setups(scenario(asia_low=4990), {}, P), "short")
    assert (s.target, s.target_source, s.r_multiple) == (4988.5, "fixed", 2.0)


def test_long_is_mirror_of_short():
    s = only(build_setups(mirror(scenario()), {}, P), "long")
    assert (s.entry, s.stop, s.target, s.status, s.score) == (4999.0, 4992.75, 5020.0, "filled", 4)


def test_no_confirmation_no_setup():
    df = scenario()
    for t in ("2026-12-02 09:40", "2026-12-02 09:45"):
        df.loc[pd.Timestamp(t, tz=ET), "close"] = 4999.5
    assert build_setups(df, {}, P).empty


def test_to_4h_aligns_to_session_open():
    idx = pd.date_range("2026-12-01 18:00", periods=8, freq="1h", tz=ET).tz_convert("UTC")
    h1 = pd.DataFrame({"open": range(8), "high": range(10, 18), "low": range(8), "close": range(8)},
                      index=idx, dtype=float)
    h4 = to_4h(h1)
    assert [t.tz_convert(ET).hour for t in h4.index] == [18, 22]
    assert h4["high"].tolist() == [13.0, 17.0]


def test_params_reject_bad_r_range():
    with pytest.raises(ValueError):
        SignalParams(min_r=4, max_r=2)
