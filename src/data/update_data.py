"""
Update script: refreshes the cached market data for every contract in config/data.yaml.

For each symbol, each contract month listed, and each timeframe, it downloads any bars
we do not have yet and saves them to data/<contract>_<timeframe>.parquet.
Contract IDs are built from the config rather than searched, so expired months and the
next contract can be cached too.

Usage (from the project root):
    python -m src.data.update_data

Safe to run as often as you like. After the first run it only fetches new bars.
"""
from pathlib import Path

import yaml

from src.data.contracts import make_contract
from src.data.loader import update_cache
from src.data.projectx_client import ProjectXClient

CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "data.yaml"


def main():
    config = yaml.safe_load(CONFIG_PATH.read_text())
    client = ProjectXClient(live=config.get("live", False))

    for symbol, spec in config["symbols"].items():
        print(f"\n{symbol}")
        for code in spec["contracts"]:
            contract = make_contract(symbol, spec["symbol_id"], code)
            counts = []
            for tf in config["timeframes"]:
                try:
                    df = update_cache(client, contract, tf, config["initial_history_days"])
                    counts.append(f"{tf}={len(df)}")
                except Exception as exc:  # keep going if one contract or timeframe fails
                    counts.append(f"{tf}=ERROR({str(exc)[:50]})")
            # One line per contract: bars held per timeframe (0 = none available)
            print(f"  {contract['name']:<7} " + "  ".join(counts))


if __name__ == "__main__":
    main()
