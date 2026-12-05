"""
Depth check: how far back does each timeframe go, and can we reach other contract months?
Does not write to your data folder.

Usage:  python -m src.data.check_depth
"""
from datetime import datetime, timedelta, timezone

from src.data.loader import fetch_bars, resolve_contract
from src.data.projectx_client import ProjectXClient


def main():
    client = ProjectXClient()
    contract = resolve_contract(client, "ES", "F.US.EP")
    print(f"Contract: {contract['name']} ({contract['id']})")

    end = datetime.now(timezone.utc)
    start = end - timedelta(days=365)
    print(f"\nRequesting up to 365 days back for each timeframe (1m may take a minute)")
    for tf in ["1d", "1h", "15m", "5m", "1m"]:
        df = fetch_bars(client, contract["id"], tf, start, end)
        if df.empty:
            print(f"{tf:>3}: no bars")
        else:
            print(f"{tf:>3}: {len(df):>7} bars, earliest {df['timestamp'].min()}")

    print("\nOther contract months (does search return them?)")
    for text in ["ESU6", "ESM6", "ESH6", "ESH7", "MESH7"]:
        found = client.search_contracts(text)
        if not found:
            print(f"{text}: no results")
        for c in found:
            print(f"{text}: {c['id']}  name={c['name']}  active={c['activeContract']}")


if __name__ == "__main__":
    main()
