"""Scan for setups.  python -m src.signals.scan [--symbol ES] [--last 10] [--all]"""
import argparse

import pandas as pd

from src.settings import load_settings
from src.signals.params import load_signal_params
from src.signals.setups import build_setups, to_4h
from src.volatility.data import load_continuous

SHOW = ["direction", "levels", "confirm_time", "entry", "stop", "target", "r_multiple",
        "target_source", "status", "score", "take"]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", default="ES")
    ap.add_argument("--last", type=int, default=10)
    ap.add_argument("--all", action="store_true", help="include setups below min_score")
    a = ap.parse_args()
    s, p = load_settings(), load_signal_params()
    h1 = load_continuous(a.symbol, "1h")
    htf = {"1h": h1, "4h": to_4h(h1), "1d": load_continuous(a.symbol, "1d")}
    st = build_setups(load_continuous(a.symbol, "5m"), htf, p, s.contracts[a.symbol].tick_size)
    if not a.all:
        st = st[st["take"]]
    st = st.assign(confirm_time=st["confirm_time"].dt.tz_convert("America/New_York").dt.strftime("%m-%d %H:%M"))
    with pd.option_context("display.width", 200):
        print(st.tail(a.last)[SHOW].to_string(index=False))


if __name__ == "__main__":
    main()
