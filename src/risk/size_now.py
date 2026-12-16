"""Sizing table for every account.

    python -m src.risk.size_now --auto --live                 (measured regime + stop, live state)
    python -m src.risk.size_now --auto --stop 6               (measured regime, your stop)
    python -m src.risk.size_now --stop 4 --regime normal      (manual, saved state)
    python -m src.risk.size_now --auto --refresh --live       (pull fresh bars first)
"""
import argparse

from src.risk.sizing import size_trade
from src.risk.state_store import load_state
from src.settings import REGIMES, load_settings


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stop", type=float, help="stop distance in points (overrides --auto stop)")
    ap.add_argument("--regime", choices=REGIMES, help="overrides --auto regime")
    ap.add_argument("--auto", action="store_true", help="regime and stop from the volatility engine")
    ap.add_argument("--refresh", action="store_true", help="run update_data + build_continuous first")
    ap.add_argument("--mini", default="ES")
    ap.add_argument("--micro", default="MES")
    ap.add_argument("--confluence", type=float, default=1.0)
    ap.add_argument("--live", action="store_true", help="sync account state from ProjectX first")
    a = ap.parse_args()
    s = load_settings()
    notes = []

    stop, regime = a.stop, a.regime
    if a.auto:
        from src.volatility.data import format_snapshot, refresh_data, vol_for_symbol
        if a.refresh:
            refresh_data()
        snap, vol_warnings = vol_for_symbol(a.mini, s)
        print(format_snapshot(a.mini, snap, s.volatility) + "\n")
        notes += vol_warnings
        stop = stop if stop is not None else snap.stop_points
        regime = regime or snap.regime
    if stop is None:
        ap.error("--stop is required unless --auto is used")
    regime = regime or "normal"

    client = api_accounts = None
    if a.live:
        from src.data.projectx_client import ProjectXClient
        from src.risk.live_sync import sync_account
        client = ProjectXClient()
        api_accounts = client.search_accounts(only_active=False)

    print(f"stop {stop} pts | regime {regime} | {a.mini}/{a.micro} | {'live' if a.live else 'saved'} state\n")
    print(f"{'account':<24}{a.mini:>5}{a.micro:>6}{'budget':>10}{'at risk':>10}{'buffer left':>13}  reason")
    for acct in s.accounts:
        if a.live and acct.projectx_account_id is not None:
            snap_acct = sync_account(client, acct, s, api_accounts=api_accounts)
            state = snap_acct.state
            notes += [f"{acct.name}: {w}" for w in snap_acct.warnings]
            if not snap_acct.can_trade:
                print(f"{acct.name:<24}{0:>5}{0:>6}{0:>10.2f}{0:>10.2f}{'':>13}  canTrade is false")
                continue
        else:
            state = load_state(acct)
            if a.live:
                notes.append(f"{acct.name}: no projectx_account_id, used saved state")
        r = size_trade(acct, state, stop, regime, s, a.mini, a.micro, a.confluence)
        print(f"{acct.name:<24}{r.minis:>5}{r.micros:>6}{r.risk_budget:>10.2f}"
              f"{r.risk_dollars:>10.2f}{r.buffer_after:>13.2f}  {r.reason}")
    for n in notes:
        print(f"WARNING: {n}")


if __name__ == "__main__":
    main()
