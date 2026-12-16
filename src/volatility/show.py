"""Show the volatility snapshot.  python -m src.volatility.show [--symbol ES] [--refresh]"""
import argparse

from src.settings import load_settings
from src.volatility.data import format_snapshot, refresh_data, vol_for_symbol


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", default="ES")
    ap.add_argument("--refresh", action="store_true", help="run update_data + build_continuous first")
    a = ap.parse_args()
    s = load_settings()
    if a.refresh:
        refresh_data()
    snap, warnings = vol_for_symbol(a.symbol, s)
    print(format_snapshot(a.symbol, snap, s.volatility))
    for w in warnings:
        print(f"WARNING: {w}")


if __name__ == "__main__":
    main()
