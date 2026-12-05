"""
Prints the daily volumes of each old/new contract pair around its roll, so the chosen
roll dates can be checked by eye. A * marks days when the new contract's volume leads.

Usage:  python -m src.data.roll_volumes ES
"""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import yaml

from src.data.continuous import daily_volume, find_rolls, read_cache
from src.data.contracts import contract_expiry, contract_name

CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "data.yaml"


def fmt(value):
    return "        -" if pd.isna(value) else f"{value:>9.0f}"


def main():
    symbol = sys.argv[1] if len(sys.argv) > 1 else "ES"
    config = yaml.safe_load(CONFIG_PATH.read_text())
    roll_cfg = config["roll"]
    codes = sorted(config["symbols"][symbol]["contracts"], key=contract_expiry)
    today = datetime.now(timezone.utc).date()
    _, rolls, _ = find_rolls(symbol, codes, roll_cfg, today)
    chosen = {(r["from"], r["to"]): r["roll_time"] for r in rolls}

    for old, new in zip(codes, codes[1:]):
        old_d, new_d = read_cache(symbol, old, "1d"), read_cache(symbol, new, "1d")
        if old_d is None or new_d is None:
            continue
        expiry = contract_expiry(old)
        both = pd.concat([daily_volume(old_d).rename("old"),
                          daily_volume(new_d).rename("new")], axis=1)
        lo = expiry - timedelta(days=roll_cfg["window_days"])
        both = both.loc[[(lo <= d <= expiry) for d in both.index]]

        print(f"\n{contract_name(symbol, old)} -> {contract_name(symbol, new)}  (expiry {expiry})")
        when = chosen.get((old, new))
        print(f"  chosen roll: {when:%Y-%m-%d %H:%M} UTC" if when is not None else "  chosen roll: pending")
        print("  date         old vol  new vol")
        for d, row in both.iterrows():
            lead = "  *" if row["new"] > row["old"] else ""
            print(f"  {d}  {fmt(row['old'])}  {fmt(row['new'])}{lead}")


if __name__ == "__main__":
    main()
