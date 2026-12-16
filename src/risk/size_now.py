"""Sizing table for every account.

    python -m src.risk.size_now --stop 4 --regime normal          (saved state)
    python -m src.risk.size_now --stop 4 --regime normal --live   (synced from ProjectX)
    python -m src.risk.size_now --stop 10 --mini NQ --micro MNQ
"""
import argparse

from src.risk.sizing import size_trade
from src.risk.state_store import load_state
from src.settings import REGIMES, load_settings


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stop", type=float, required=True, help="stop distance in points")
    ap.add_argument("--regime", default="normal", choices=REGIMES)
    ap.add_argument("--mini", default="ES")
    ap.add_argument("--micro", default="MES")
    ap.add_argument("--confluence", type=float, default=1.0)
    ap.add_argument("--live", action="store_true", help="sync state from ProjectX first")
    a = ap.parse_args()
    s = load_settings()

    client = api_accounts = None
    if a.live:
        from src.data.projectx_client import ProjectXClient
        from src.risk.live_sync import sync_account
        client = ProjectXClient()
        api_accounts = client.search_accounts(only_active=False)

    print(f"stop {a.stop} pts | regime {a.regime} | {a.mini}/{a.micro} | {'live' if a.live else 'saved'} state\n")
    print(f"{'account':<24}{a.mini:>5}{a.micro:>6}{'budget':>10}{'at risk':>10}{'buffer left':>13}  reason")
    notes = []
    for acct in s.accounts:
        if a.live and acct.projectx_account_id is not None:
            snap = sync_account(client, acct, s, api_accounts=api_accounts)
            state = snap.state
            notes += [f"{acct.name}: {w}" for w in snap.warnings]
            if not snap.can_trade:
                print(f"{acct.name:<24}{0:>5}{0:>6}{0:>10.2f}{0:>10.2f}{'':>13}  canTrade is false")
                continue
        else:
            state = load_state(acct)
            if a.live:
                notes.append(f"{acct.name}: no projectx_account_id, used saved state")
        r = size_trade(acct, state, a.stop, a.regime, s, a.mini, a.micro, a.confluence)
        print(f"{acct.name:<24}{r.minis:>5}{r.micros:>6}{r.risk_budget:>10.2f}"
              f"{r.risk_dollars:>10.2f}{r.buffer_after:>13.2f}  {r.reason}")
    for n in notes:
        print(f"WARNING: {n}")


if __name__ == "__main__":
    main()
