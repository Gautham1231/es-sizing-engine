from datetime import datetime, timedelta, timezone

import pandas as pd

import src.data.loader as loader

UTC = timezone.utc


def make_bars(n, start):
    return [
        {
            "t": (start + timedelta(minutes=i)).isoformat(),
            "o": 100.0 + i,
            "h": 101.0 + i,
            "l": 99.0 + i,
            "c": 100.5 + i,
            "v": 10 + i,
        }
        for i in range(n)
    ]


class FakeClient:
    """Mimics the API: bars inside [start, end], newest first, capped at MAX_BARS."""

    def __init__(self, bars):
        self.bars = bars
        self.calls = []

    def retrieve_bars(self, contract_id, start, end, unit, unit_number):
        self.calls.append((start, end))
        in_range = [b for b in self.bars if start <= pd.Timestamp(b["t"]) <= end]
        in_range.sort(key=lambda b: pd.Timestamp(b["t"]), reverse=True)
        return in_range[: loader.MAX_BARS]


def test_parse_timeframe():
    assert loader.parse_timeframe("1m") == (2, 1)
    assert loader.parse_timeframe("5m") == (2, 5)
    assert loader.parse_timeframe("1h") == (3, 1)
    assert loader.parse_timeframe("1d") == (4, 1)


def test_normalize_sorts_and_dedupes():
    start = datetime(2026, 1, 5, 14, 0, tzinfo=UTC)
    bars = list(reversed(make_bars(5, start)))
    bars.append(bars[0])  # duplicate
    df = loader.normalize(bars)
    assert list(df.columns) == ["timestamp", "open", "high", "low", "close", "volume"]
    assert len(df) == 5
    assert df["timestamp"].is_monotonic_increasing
    assert str(df["timestamp"].dt.tz) == "UTC"


def test_fetch_bars_paginates_past_the_cap(monkeypatch):
    monkeypatch.setattr(loader, "MAX_BARS", 3)
    start = datetime(2026, 1, 5, 14, 0, tzinfo=UTC)
    client = FakeClient(make_bars(7, start))
    df = loader.fetch_bars(client, "X", "1m", start, start + timedelta(minutes=10))
    assert len(df) == 7
    assert df["timestamp"].is_monotonic_increasing
    assert not df["timestamp"].duplicated().any()
    assert len(client.calls) == 3  # 3 + 3 + 1 bars


def test_fetch_bars_empty():
    start = datetime(2026, 1, 5, 14, 0, tzinfo=UTC)
    df = loader.fetch_bars(FakeClient([]), "X", "1m", start, start + timedelta(hours=1))
    assert df.empty
    assert list(df.columns) == ["timestamp", "open", "high", "low", "close", "volume"]


def test_update_cache_is_incremental(tmp_path, monkeypatch):
    monkeypatch.setattr(loader, "DATA_DIR", tmp_path)
    base = (datetime.now(UTC) - timedelta(days=1)).replace(second=0, microsecond=0)
    all_bars = make_bars(15, base)
    contract = {"id": "X", "name": "TEST"}

    first = loader.update_cache(FakeClient(all_bars[:10]), contract, "1m", 30)
    assert len(first) == 10

    second_client = FakeClient(all_bars)
    second = loader.update_cache(second_client, contract, "1m", 30)
    assert len(second) == 15
    assert not second["timestamp"].duplicated().any()
    # the second run must start from the last cached bar, not re-download everything
    assert second_client.calls[0][0] == first["timestamp"].max().to_pydatetime()
