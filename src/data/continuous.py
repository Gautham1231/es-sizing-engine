"""
Continuous series builder: volume-crossover rolls, difference-adjusted prices.

Steps:
  1. find_roll_date : when to switch from the old contract to the new one.
  2. compute_spread : price gap between the two contracts at the roll.
  3. find_rolls     : applies 1 and 2 to every consecutive pair of contracts.
  4. build_series   : stitches the cached bars together and shifts older contracts
                      by the cumulative spreads so there are no fake jumps.
Raw cache files are never modified.
"""
from datetime import date, timedelta

import pandas as pd

import src.data.loader as loader
from src.data.contracts import contract_expiry, contract_name

PRICE_COLS = ["open", "high", "low", "close"]


def read_cache(symbol: str, code: str, timeframe: str):
    """Load one contract's cached bars, or None if the file does not exist."""
    path = loader.DATA_DIR / f"{contract_name(symbol, code)}_{timeframe}.parquet"
    return pd.read_parquet(path) if path.exists() else None


def daily_volume(df: pd.DataFrame) -> pd.Series:
    """Daily bars -> volume per calendar date."""
    return df.set_index(df["timestamp"].dt.date)["volume"]


def find_roll_date(vol_old, vol_new, expiry, window_days, confirm_days, cap_days, today):
    """
    Returns (roll_date, reason).
      - roll_date = first day the new contract's volume beats the old one's, holding for
        `confirm_days` days in a row, searched in the `window_days` before expiry.
      - If none is found and the cap date (expiry - cap_days) has arrived, roll on the cap.
      - Otherwise (None, "pending"): the roll has not happened yet.
    """
    both = pd.concat([vol_old.rename("old"), vol_new.rename("new")], axis=1, join="inner")
    lo = expiry - timedelta(days=window_days)
    both = both.loc[[(lo <= d <= expiry) for d in both.index]]
    wins = (both["new"] > both["old"]).tolist()
    dates = list(both.index)
    for i in range(len(wins) - confirm_days + 1):
        if all(wins[i:i + confirm_days]):
            return dates[i], "volume crossover"
    cap_date = expiry - timedelta(days=cap_days)
    if today >= cap_date:
        return cap_date, "cap (no crossover found)"
    return None, "pending"


def compute_spread(old_hourly, new_hourly, roll_time, bars, tick):
    """
    Median of (new close - old close) over the last `bars` hourly bars before the roll,
    rounded to the tick size. The median ignores a stray thin-market print.
    """
    old = old_hourly.set_index("timestamp")["close"].rename("old")
    new = new_hourly.set_index("timestamp")["close"].rename("new")
    both = pd.concat([old, new], axis=1, join="inner")
    both = both[both.index < roll_time].tail(bars)
    if both.empty:
        raise ValueError("No overlapping hourly bars before the roll; cannot compute spread")
    spread = float((both["new"] - both["old"]).median())
    return round(spread / tick) * tick


def find_rolls(symbol, codes, roll_cfg, today):
    """
    Walks the contracts oldest to newest. Returns:
      used    : contract codes that make up the series (stops at a pending roll)
      rolls   : one dict per completed roll (from, to, roll_time, spread, reason)
      pending : (old, new) if the next roll has not happened yet, else None
    """
    usable = []
    for code in sorted(codes, key=contract_expiry):
        daily, hourly = read_cache(symbol, code, "1d"), read_cache(symbol, code, "1h")
        if daily is None or hourly is None or daily.empty or hourly.empty:
            print(f"  skipping {contract_name(symbol, code)}: missing 1d or 1h data")
            continue
        usable.append((code, daily, hourly))
    if not usable:
        return [], [], None

    rolls, pending = [], None
    for (old_code, old_d, old_h), (new_code, new_d, new_h) in zip(usable, usable[1:]):
        roll_date, reason = find_roll_date(
            daily_volume(old_d), daily_volume(new_d), contract_expiry(old_code),
            roll_cfg["window_days"], roll_cfg["confirm_days"],
            roll_cfg["latest_days_before_expiry"], today,
        )
        if roll_date is None:
            pending = (old_code, new_code)
            break
        roll_time = pd.Timestamp(roll_date, tz="UTC")
        # never roll after the old contract's data has ended
        roll_time = min(roll_time, old_h["timestamp"].max() + pd.Timedelta(hours=1))
        spread = compute_spread(old_h, new_h, roll_time,
                                roll_cfg["spread_bars"], roll_cfg["tick_size"])
        rolls.append({"from": old_code, "to": new_code, "roll_time": roll_time,
                      "spread": spread, "reason": reason})

    used = [usable[0][0]] + [r["to"] for r in rolls]
    return used, rolls, pending


def build_series(symbol, timeframe, used, rolls) -> pd.DataFrame:
    """
    Stitch the contracts for one timeframe. Each contract supplies the bars between its
    own roll-in and roll-out times, shifted by the sum of the spreads of all LATER rolls,
    so the whole series lines up with the newest contract.
    Adds columns: contract (source) and adjustment (amount added to the raw prices).
    """
    parts = []
    for i, code in enumerate(used):
        df = read_cache(symbol, code, timeframe)
        if df is None or df.empty:
            continue
        if i > 0:
            df = df[df["timestamp"] >= rolls[i - 1]["roll_time"]]
        if i < len(rolls):
            df = df[df["timestamp"] < rolls[i]["roll_time"]]
        adjustment = sum(r["spread"] for r in rolls[i:])
        df = df.copy()
        for col in PRICE_COLS:
            df[col] = df[col] + adjustment
        df["contract"] = contract_name(symbol, code)
        df["adjustment"] = adjustment
        parts.append(df)
    if not parts:
        return pd.DataFrame()
    return pd.concat(parts).sort_values("timestamp").reset_index(drop=True)
