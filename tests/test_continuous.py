from datetime import date, timedelta

import numpy as np
import pandas as pd

import src.data.continuous as continuous
import src.data.loader as loader
from src.data.contracts import contract_expiry, contract_name, make_contract, third_friday

CFG = {"window_days": 21, "confirm_days": 2, "latest_days_before_expiry": 3,
       "spread_bars": 24, "tick_size": 0.25}
EXPIRY = date(2025, 12, 19)


def series(start, values):
    return pd.Series(values, index=[start + timedelta(days=i) for i in range(len(values))])


def make_bars(timestamps, base, volume=10):
    close = base + np.arange(len(timestamps)) * 0.25
    return pd.DataFrame({"timestamp": timestamps, "open": close, "high": close + 0.25,
                         "low": close - 0.25, "close": close, "volume": volume})


def write_contract(path, name, base, daily_volumes):
    days = pd.date_range("2025-11-25", periods=len(daily_volumes), freq="D", tz="UTC")
    hours = pd.date_range("2025-11-20", "2025-12-19 23:00", freq="h", tz="UTC")
    mins5 = pd.date_range("2025-12-07", "2025-12-11", freq="5min", tz="UTC")
    make_bars(days, base, daily_volumes).to_parquet(path / f"{name}_1d.parquet", index=False)
    make_bars(hours, base).to_parquet(path / f"{name}_1h.parquet", index=False)
    make_bars(mins5, base).to_parquet(path / f"{name}_5m.parquet", index=False)


def test_third_friday():
    assert third_friday(2026, 12) == date(2026, 12, 18)
    assert third_friday(2026, 9) == date(2026, 9, 18)
    assert third_friday(2026, 3) == date(2026, 3, 20)
    assert third_friday(2026, 6) == date(2026, 6, 19)


def test_contract_helpers():
    assert contract_expiry("Z26") == date(2026, 12, 18)
    assert contract_name("ES", "Z26") == "ESZ6"
    assert contract_name("MES", "H27") == "MESH7"
    assert make_contract("ES", "F.US.EP", "Z26") == {"id": "CON.F.US.EP.Z26", "name": "ESZ6"}


def test_roll_on_confirmed_crossover():
    start = date(2025, 11, 25)
    old = series(start, [1000] * 14 + [100] * 10)
    new = series(start, [100] * 14 + [1000] * 10)
    roll, reason = continuous.find_roll_date(old, new, EXPIRY, 21, 2, 3, date(2026, 1, 1))
    assert roll == start + timedelta(days=14)  # 2025-12-09
    assert reason == "volume crossover"


def test_single_day_blip_is_ignored_and_roll_stays_pending():
    start = date(2025, 11, 25)
    old = series(start, [1000] * 24)
    new = series(start, [100] * 5 + [5000] + [100] * 18)  # one-day spike only
    roll, reason = continuous.find_roll_date(old, new, EXPIRY, 21, 2, 3, date(2025, 12, 1))
    assert roll is None and reason == "pending"


def test_cap_date_forces_the_roll():
    start = date(2025, 11, 25)
    old = series(start, [1000] * 24)
    new = series(start, [100] * 24)
    roll, reason = continuous.find_roll_date(old, new, EXPIRY, 21, 2, 3, date(2025, 12, 17))
    assert roll == date(2025, 12, 16)
    assert "cap" in reason


def test_rolls_and_difference_adjustment(tmp_path, monkeypatch):
    monkeypatch.setattr(loader, "DATA_DIR", tmp_path)
    write_contract(tmp_path, "ESZ5", 5000, [1000] * 14 + [100] * 10)
    write_contract(tmp_path, "ESH6", 5008, [100] * 14 + [1000] * 10)  # always 8 points higher

    used, rolls, pending = continuous.find_rolls("ES", ["Z25", "H26"], CFG, date(2026, 1, 1))
    assert used == ["Z25", "H26"] and pending is None
    assert rolls[0]["roll_time"] == pd.Timestamp("2025-12-09", tz="UTC")
    assert rolls[0]["spread"] == 8.0

    hourly = continuous.build_series("ES", "1h", used, rolls)
    before = hourly[hourly["timestamp"] < rolls[0]["roll_time"]]
    after = hourly[hourly["timestamp"] >= rolls[0]["roll_time"]]
    assert set(before["contract"]) == {"ESZ5"} and set(after["contract"]) == {"ESH6"}
    assert (before["adjustment"] == 8.0).all() and (after["adjustment"] == 0.0).all()

    # no fake jump: the last adjusted old close equals the new contract's close at that time
    new_raw = pd.read_parquet(tmp_path / "ESH6_1h.parquet").set_index("timestamp")["close"]
    assert before.iloc[-1]["close"] == new_raw[before.iloc[-1]["timestamp"]]

    # raw prices can be recovered, and the series is clean
    old_raw = pd.read_parquet(tmp_path / "ESZ5_1h.parquet").set_index("timestamp")["close"]
    assert (before["close"] - before["adjustment"]).tolist() == old_raw[before["timestamp"]].tolist()
    assert hourly["timestamp"].is_monotonic_increasing
    assert not hourly["timestamp"].duplicated().any()

    # the same roll applies to other timeframes
    five = continuous.build_series("ES", "5m", used, rolls)
    assert set(five["contract"]) == {"ESZ5", "ESH6"}


def test_pending_roll_keeps_the_current_contract(tmp_path, monkeypatch):
    monkeypatch.setattr(loader, "DATA_DIR", tmp_path)
    write_contract(tmp_path, "ESZ5", 5000, [1000] * 24)
    write_contract(tmp_path, "ESH6", 5008, [100] * 24)  # never overtakes

    used, rolls, pending = continuous.find_rolls("ES", ["Z25", "H26"], CFG, date(2025, 12, 1))
    assert used == ["Z25"] and rolls == [] and pending == ("Z25", "H26")
    hourly = continuous.build_series("ES", "1h", used, rolls)
    assert set(hourly["contract"]) == {"ESZ5"} and (hourly["adjustment"] == 0).all()
