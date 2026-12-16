"""Load continuous series and run the volatility engine on them (Phase 3.2)."""
from __future__ import annotations

import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

from src.settings import Settings, VolatilityParams
from src.volatility.engine import VolSnapshot, snapshot

CONT_DIR = Path(__file__).resolve().parents[2] / "data" / "continuous"
BAR_LENGTH = {"1m": timedelta(minutes=1), "5m": timedelta(minutes=5), "15m": timedelta(minutes=15),
              "1h": timedelta(hours=1), "1d": timedelta(days=1)}
STALE_AFTER = timedelta(hours=2)


def refresh_data() -> None:
    """Pull new bars and rebuild the continuous series."""
    for module in ("src.data.update_data", "src.data.build_continuous"):
        subprocess.run([sys.executable, "-m", module], check=True)


def load_continuous(symbol: str, timeframe: str, cont_dir: Path = CONT_DIR) -> pd.DataFrame:
    path = Path(cont_dir) / f"{symbol}_{timeframe}.parquet"
    if not path.exists():
        raise FileNotFoundError(f"{path} not found; run python -m src.data.build_continuous")
    df = pd.read_parquet(path).set_index("timestamp").sort_index()
    return df[~df.index.duplicated(keep="last")]


def vol_for_symbol(symbol: str, settings: Settings, cont_dir: Path = CONT_DIR,
                   now: datetime | None = None) -> tuple[VolSnapshot, list[str]]:
    if symbol not in settings.contracts:
        raise ValueError(f"{symbol} is not in contracts.yaml")
    p = settings.volatility
    needed = {*p.regime_timeframes, p.stop_timeframe}
    frames = {tf: load_continuous(symbol, tf, cont_dir) for tf in needed}
    snap = snapshot(frames, p, settings.contracts[symbol].tick_size)

    warnings: list[str] = []
    bar_end = snap.asof + BAR_LENGTH.get(p.stop_timeframe, timedelta(0))
    age = pd.Timestamp(now or datetime.now(timezone.utc)) - bar_end
    if age > STALE_AFTER:
        warnings.append(f"last {p.stop_timeframe} bar ended {str(age).split('.')[0]} ago; "
                        f"use --refresh for current numbers")
    return snap, warnings


def format_snapshot(symbol: str, snap: VolSnapshot, p: VolatilityParams) -> str:
    order = list(BAR_LENGTH)
    lines = [f"{symbol} volatility | last {p.stop_timeframe} bar {snap.asof:%Y-%m-%d %H:%M} UTC",
             f"{'tf':<5}{'ATR':>8}{'pct':>7}{'RV':>8}  regime"]
    for tf in sorted(snap.timeframes, key=lambda t: order.index(t) if t in order else 99):
        v = snap.timeframes[tf]
        atr = "-" if v.atr is None else f"{v.atr:.2f}"
        pct = "-" if v.atr_pct is None else f"{v.atr_pct:.2f}"
        rv = "-" if v.rv is None else f"{v.rv:.1%}"
        lines.append(f"{tf:<5}{atr:>8}{pct:>7}{rv:>8}  {v.regime or '-'}")
    lines.append(f"regime: {snap.regime} (most severe of {', '.join(p.regime_timeframes)}) | "
                 f"stop: {snap.stop_points:.2f} pts ({p.stop_timeframe} ATR x {p.stop_atr_mult})")
    return "\n".join(lines)
