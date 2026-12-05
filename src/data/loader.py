from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

from src.data.projectx_client import MAX_BARS, UNITS, ProjectXClient

DATA_DIR = Path(__file__).resolve().parents[2] / "data"


def parse_timeframe(timeframe: str) -> tuple[int, int]:
    """'5m' -> (unit=2, unit_number=5)"""
    return UNITS[timeframe[-1].lower()], int(timeframe[:-1])


def resolve_contract(client: ProjectXClient, search_text: str, symbol_id: str) -> dict:
    contracts = client.search_contracts(search_text)
    matches = [
        c for c in contracts
        if c.get("symbolId") == symbol_id and c.get("activeContract")
    ]
    if not matches:
        found = [(c["name"], c["symbolId"], c["activeContract"]) for c in contracts]
        raise ValueError(
            f"No active contract with symbolId {symbol_id} for search '{search_text}'. "
            f"Search returned: {found}"
        )
    return matches[0]


def normalize(bars: list[dict]) -> pd.DataFrame:
    df = pd.DataFrame(bars).rename(
        columns={"t": "timestamp", "o": "open", "h": "high",
                 "l": "low", "c": "close", "v": "volume"}
    )
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    df = df.sort_values("timestamp").drop_duplicates("timestamp")
    return df[["timestamp", "open", "high", "low", "close", "volume"]].reset_index(drop=True)


def fetch_bars(
    client: ProjectXClient,
    contract_id: str,
    timeframe: str,
    start: datetime,
    end: datetime,
) -> pd.DataFrame:
    unit, unit_number = parse_timeframe(timeframe)
    all_bars: list[dict] = []
    cursor = end
    while cursor > start:
        bars = client.retrieve_bars(contract_id, start, cursor, unit, unit_number)
        if not bars:
            break
        all_bars.extend(bars)
        if len(bars) < MAX_BARS:
            break  # window exhausted
        oldest = min(pd.to_datetime(b["t"], utc=True) for b in bars)
        cursor = (oldest - pd.Timedelta(seconds=1)).to_pydatetime()
    if not all_bars:
        return pd.DataFrame(columns=["timestamp", "open", "high", "low", "close", "volume"])
    return normalize(all_bars)


def update_cache(
    client: ProjectXClient,
    contract: dict,
    timeframe: str,
    initial_history_days: int,
) -> pd.DataFrame:
    DATA_DIR.mkdir(exist_ok=True)
    path = DATA_DIR / f"{contract['name']}_{timeframe}.parquet"
    end = datetime.now(timezone.utc)

    cached = None
    if path.exists():
        cached = pd.read_parquet(path)
        start = cached["timestamp"].max().to_pydatetime()  # re-fetch the last bar
    else:
        start = end - timedelta(days=initial_history_days)

    new = fetch_bars(client, contract["id"], timeframe, start, end)
    frames = [f for f in (cached, new) if f is not None and not f.empty]
    if not frames:
        return pd.DataFrame()
    combined = (
        pd.concat(frames)
        .drop_duplicates("timestamp", keep="last")
        .sort_values("timestamp")
        .reset_index(drop=True)
    )
    combined.to_parquet(path, index=False)
    return combined
