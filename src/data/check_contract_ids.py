"""
Tests fetching bars by guessed contract ID (no search): expired months and the March contract.
Does not write to your data folder.

Usage:  python -m src.data.check_contract_ids
"""
from datetime import datetime, timezone

from src.data.loader import fetch_bars
from src.data.projectx_client import ProjectXClient

IDS = [
    "CON.F.US.EP.H26", "CON.F.US.EP.M26", "CON.F.US.EP.U26",
    "CON.F.US.EP.Z26", "CON.F.US.EP.H27",
    "CON.F.US.MES.U26", "CON.F.US.MES.H27",
]


def main():
    client = ProjectXClient()
    end = datetime.now(timezone.utc)
    for cid in IDS:
        for tf, start in [("1h", datetime(2025, 1, 1, tzinfo=timezone.utc)),
                          ("5m", datetime(2026, 6, 1, tzinfo=timezone.utc))]:
            try:
                df = fetch_bars(client, cid, tf, start, end)
            except Exception as exc:
                print(f"{cid} {tf}: error {exc}")
                continue
            if df.empty:
                print(f"{cid} {tf}: no bars")
            else:
                print(f"{cid} {tf}: {len(df):>6} bars, {df['timestamp'].min()} -> {df['timestamp'].max()}")


if __name__ == "__main__":
    main()
