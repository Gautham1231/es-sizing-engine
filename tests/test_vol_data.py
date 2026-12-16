import pandas as pd
import pytest

from src.settings import Settings
from src.volatility.data import load_continuous, vol_for_symbol

CONTRACTS = {
    "ES": dict(point_value=50, tick_size=0.25, tick_value=12.5, fees_round_trip=3.80),
    "MES": dict(point_value=5, tick_size=0.25, tick_value=1.25, fees_round_trip=1.24),
}
VOL = dict(pct_lookback={"5m": 100, "1h": 100, "1d": 100},
           periods_per_year={"5m": 69552, "1h": 5796, "1d": 252},
           regime_timeframes=["1h", "1d"], stop_timeframe="5m")


def settings():
    acct = dict(name="50K", starting_balance=50_000, mll_type="trailing_eod", max_loss_limit=2_000,
                daily_loss_limit=1_000, max_contracts=5, risk_pct_of_daily_budget=0.20)
    return Settings(contracts=CONTRACTS, accounts=[acct], volatility=VOL,
                    sizing=dict(slippage_ticks=1,
                                vol_scalars={"low": 1.0, "normal": 1.0, "high": 0.6, "extreme": 0.0}))


def write(folder, symbol, tf, n, freq):
    idx = pd.date_range("2026-12-01", periods=n, freq=freq, tz="UTC")
    df = pd.DataFrame({"timestamp": idx, "open": 5000.0, "high": 5001.0, "low": 4999.0, "close": 5000.0,
                       "volume": 100, "contract": "ESH7", "adjustment": 0.0})
    df.to_parquet(folder / f"{symbol}_{tf}.parquet", index=False)
    return idx


def write_all(folder):
    idx_5m = write(folder, "ES", "5m", 300, "5min")
    write(folder, "ES", "1h", 300, "1h")
    write(folder, "ES", "1d", 300, "1D")
    return idx_5m


def test_load_sorts_and_drops_duplicates(tmp_path):
    idx = pd.date_range("2026-12-01", periods=3, freq="5min", tz="UTC")
    rows = pd.DataFrame({"timestamp": [idx[2], idx[0], idx[1], idx[1]], "open": 1.0, "high": 1.0,
                         "low": 1.0, "close": [3.0, 1.0, 2.0, 2.5]})
    rows.to_parquet(tmp_path / "ES_5m.parquet", index=False)
    df = load_continuous("ES", "5m", tmp_path)
    assert df.index.is_monotonic_increasing and df.index.is_unique
    assert df["close"].tolist() == [1.0, 2.5, 3.0]


def test_missing_file_hints_build(tmp_path):
    with pytest.raises(FileNotFoundError, match="build_continuous"):
        load_continuous("ES", "5m", tmp_path)


def test_calm_data_normal_and_fresh(tmp_path):
    idx = write_all(tmp_path)
    now = (idx[-1] + pd.Timedelta(minutes=6)).to_pydatetime()
    snap, warnings = vol_for_symbol("ES", settings(), tmp_path, now=now)
    assert snap.regime == "normal" and snap.stop_points == 3.0 and warnings == []


def test_stale_data_warns(tmp_path):
    idx = write_all(tmp_path)
    now = (idx[-1] + pd.Timedelta(hours=5)).to_pydatetime()
    _, warnings = vol_for_symbol("ES", settings(), tmp_path, now=now)
    assert warnings and "--refresh" in warnings[0]
