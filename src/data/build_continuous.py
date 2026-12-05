"""
Builds the continuous (rolled, difference-adjusted) series for every symbol and timeframe
and saves them to data/continuous/<symbol>_<timeframe>.parquet.

Usage (from the project root):
    python -m src.data.build_continuous
"""
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

import src.data.loader as loader
from src.data.continuous import build_series, find_rolls
from src.data.contracts import contract_expiry, contract_name

CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "data.yaml"


def main():
    config = yaml.safe_load(CONFIG_PATH.read_text())
    roll_cfg = config["roll"]
    out_dir = loader.DATA_DIR / "continuous"
    out_dir.mkdir(parents=True, exist_ok=True)
    today = datetime.now(timezone.utc).date()

    for symbol, spec in config["symbols"].items():
        print(f"\n{symbol}")
        used, rolls, pending = find_rolls(symbol, spec["contracts"], roll_cfg, today)

        # The roll table: check these dates and spreads make sense
        for r in rolls:
            print(f"  {contract_name(symbol, r['from'])} -> {contract_name(symbol, r['to'])}"
                  f"  roll {r['roll_time']:%Y-%m-%d %H:%M} UTC"
                  f"  spread {r['spread']:+.2f}  ({r['reason']})")
        if pending:
            old, new = pending
            cap = contract_expiry(old) - timedelta(days=roll_cfg["latest_days_before_expiry"])
            print(f"  pending: {contract_name(symbol, old)} -> {contract_name(symbol, new)} "
                  f"not rolled yet (expiry {contract_expiry(old)}, latest roll {cap})")

        for tf in config["timeframes"]:
            df = build_series(symbol, tf, used, rolls)
            if df.empty:
                print(f"  {tf:>3}: no data")
                continue
            df.to_parquet(out_dir / f"{symbol}_{tf}.parquet", index=False)
            print(f"  {tf:>3}: {len(df):>7} bars  {df['timestamp'].min()} -> {df['timestamp'].max()}")


if __name__ == "__main__":
    main()
