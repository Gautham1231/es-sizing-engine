import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
TICK = 0.25
COLUMNS = ["timestamp", "open", "high", "low", "close", "volume"]
INTRADAY = {"1m", "5m", "15m", "1h"}
RESAMPLE_RULES = {"5m": "5min", "15m": "15min", "1h": "1h"}

statuses = []


def record(status, label, detail=""):
    statuses.append(status)
    print(f"  [{status}] {label}" + (f": {detail}" if detail else ""))


def check_file(path):
    print(f"\n{path.name}")
    df = pd.read_parquet(path)
    tf = path.stem.split("_")[-1]

    if list(df.columns) != COLUMNS:
        record("FAIL", "columns", f"found {list(df.columns)}")
        return df
    record("PASS", "columns")

    if df.empty:
        record("FAIL", "rows", "file is empty")
        return df
    record("PASS", "rows", f"{len(df)} bars, {df['timestamp'].min()} -> {df['timestamp'].max()}")

    tz = str(df["timestamp"].dt.tz)
    record("PASS" if tz in ("UTC", "+00:00", "datetime.timezone.utc") else "FAIL", "timestamps are UTC", tz)
    record("PASS" if df["timestamp"].is_monotonic_increasing else "FAIL", "sorted oldest to newest")

    dups = int(df["timestamp"].duplicated().sum())
    record("PASS" if dups == 0 else "FAIL", "no duplicate timestamps", f"{dups} duplicates")

    nulls = int(df[COLUMNS].isna().sum().sum())
    record("PASS" if nulls == 0 else "FAIL", "no missing values", f"{nulls} nulls")

    body_hi = df[["open", "close"]].max(axis=1)
    body_lo = df[["open", "close"]].min(axis=1)
    bad = int(((df["high"] < body_hi) | (df["low"] > body_lo) | (df["high"] < df["low"])).sum())
    record("PASS" if bad == 0 else "FAIL", "OHLC consistent", f"{bad} bad bars")

    neg = int((df["volume"] < 0).sum())
    record("PASS" if neg == 0 else "FAIL", "volume non-negative", f"{neg} negative")

    off = 0
    for col in ["open", "high", "low", "close"]:
        ticks = df[col] / TICK
        off += int(((ticks - ticks.round()).abs() > 1e-6).sum())
    record("PASS" if off == 0 else "WARN", f"prices on {TICK} tick grid", f"{off} off-grid values")

    if tf in INTRADAY:
        gaps = df["timestamp"].diff()
        big = gaps[gaps > pd.Timedelta(hours=2)]
        record("INFO", "gaps over 2h (weekends/holidays expected)", f"{len(big)} gaps")
        for idx in big.sort_values(ascending=False).head(3).index:
            print(f"        {gaps[idx]} ending {df.loc[idx, 'timestamp']}")

    age = datetime.now(timezone.utc) - df["timestamp"].max().to_pydatetime()
    record("PASS" if age.days < 4 else "WARN", "data freshness", f"last bar is {age} old")
    return df


def check_resample(contract, frames):
    one = frames.get((contract, "1m"))
    if one is None:
        return
    for tf, rule in RESAMPLE_RULES.items():
        target = frames.get((contract, tf))
        if target is None or one.empty or target.empty:
            continue
        agg = (
            one.set_index("timestamp")
            .resample(rule)
            .agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"})
            .dropna(subset=["close"])
            .iloc[1:-1]  # drop partial edge buckets
        )
        joined = agg.join(target.set_index("timestamp"), how="inner", suffixes=("_1m", "_tf"))
        label = f"{contract}: 1m resampled to {tf} matches cached {tf}"
        if joined.empty:
            record("WARN", label, "no overlapping bars")
            continue
        close_match = ((joined["close_1m"] - joined["close_tf"]).abs() < 1e-9).mean()
        vol_match = (joined["volume_1m"] == joined["volume_tf"]).mean()
        status = "PASS" if close_match >= 0.99 and vol_match >= 0.99 else "WARN"
        record(status, label, f"close {close_match:.1%}, volume {vol_match:.1%} over {len(joined)} bars")


def check_es_vs_mes(frames):
    es = [k for k in frames if k[1] == "5m" and k[0].startswith("ES")]
    mes = [k for k in frames if k[1] == "5m" and k[0].startswith("MES")]
    if not es or not mes:
        return
    a = frames[es[0]].set_index("timestamp")["close"]
    b = frames[mes[0]].set_index("timestamp")["close"]
    joined = pd.concat([a, b], axis=1, join="inner", keys=["es", "mes"])
    if joined.empty:
        record("WARN", "ES vs MES closes", "no overlapping bars")
        return
    diff = (joined["es"] - joined["mes"]).abs()
    status = "PASS" if diff.median() < 2 else "WARN"
    record(status, f"{es[0][0]} vs {mes[0][0]} closes agree (5m)",
           f"median diff {diff.median():.2f} pts, max {diff.max():.2f} pts")


def main():
    files = sorted(DATA_DIR.glob("*.parquet"))
    if not files:
        print(f"No parquet files in {DATA_DIR}. Run: python -m src.data.update_data")
        sys.exit(1)

    frames = {}
    for path in files:
        contract, tf = path.stem.rsplit("_", 1)
        frames[(contract, tf)] = check_file(path)

    print("\nCross-checks")
    for contract in sorted({k[0] for k in frames}):
        check_resample(contract, frames)
    check_es_vs_mes(frames)

    print(f"\nSummary: {statuses.count('PASS')} pass, {statuses.count('WARN')} warn, "
          f"{statuses.count('FAIL')} fail")
    sys.exit(1 if "FAIL" in statuses else 0)


if __name__ == "__main__":
    main()
