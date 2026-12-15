"""Sizing table for every account.

Example:  python -m src.risk.size_now --stop 4 --regime normal
          python -m src.risk.size_now --stop 10 --mini NQ --micro MNQ   (once NQ/MNQ are in contracts.yaml)
Uses start-of-day state; live P&L from the API comes in a later phase.
"""
import argparse

from src.risk.account_state import AccountState
from src.risk.sizing import size_trade
from src.settings import REGIMES, load_settings


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stop", type=float, required=True, help="stop distance in points")
    ap.add_argument("--regime", default="normal", choices=REGIMES)
    ap.add_argument("--mini", default="ES")
    ap.add_argument("--micro", default="MES")
    ap.add_argument("--confluence", type=float, default=1.0)
    a = ap.parse_args()

    s = load_settings()
    print(f"stop {a.stop} pts | regime {a.regime} | {a.mini}/{a.micro}\n")
    print(f"{'account':<24}{a.mini:>5}{a.micro:>6}{'budget':>10}{'at risk':>10}{'buffer left':>13}  reason")
    for acct in s.accounts:
        r = size_trade(acct, AccountState.fresh(acct), a.stop, a.regime, s, a.mini, a.micro, a.confluence)
        print(f"{acct.name:<24}{r.minis:>5}{r.micros:>6}{r.risk_budget:>10.2f}"
              f"{r.risk_dollars:>10.2f}{r.buffer_after:>13.2f}  {r.reason}")


if __name__ == "__main__":
    main()
