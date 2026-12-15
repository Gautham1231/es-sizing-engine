"""Persist per-account high-water mark and start-of-day balance between sessions (Phase 2.4).

Seed from your TopstepX dashboard once:
    python -m src.risk.state_store --account Combine_50K_Trailing --balance 50850 --mll-floor 48600
Show saved state:
    python -m src.risk.state_store --show
"""
from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

from src.risk.account_state import AccountState, close_day, mll_floor
from src.settings import AccountProfile, load_settings

STATE_FILE = Path(__file__).resolve().parents[2] / "data" / "state" / "accounts.json"


def _read(path: Path) -> dict:
    return json.loads(path.read_text()) if path.exists() else {}


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2))
    tmp.replace(path)


def load_state(acct: AccountProfile, path: Path = STATE_FILE) -> AccountState:
    rec = _read(path).get(acct.name)
    if rec is None:
        return AccountState.fresh(acct)
    return AccountState(rec["start_of_day_balance"], rec["high_water"])


def save_state(acct: AccountProfile, state: AccountState, path: Path = STATE_FILE,
               session: date | None = None) -> None:
    data = _read(path)
    data[acct.name] = {
        "start_of_day_balance": round(state.start_of_day_balance, 2),
        "high_water": round(state.high_water, 2),
        "session": (session or date.today()).isoformat(),
    }
    _write(path, data)


def end_session(acct: AccountProfile, state: AccountState, path: Path = STATE_FILE,
                session: date | None = None) -> AccountState:
    close_day(acct, state)
    save_state(acct, state, path, session)
    return state


def seed(acct: AccountProfile, balance: float, mll_floor_value: float | None = None,
         path: Path = STATE_FILE) -> AccountState:
    """Set state from dashboard numbers. Static accounts ignore the floor."""
    if acct.mll_type == "trailing_eod" and mll_floor_value is not None:
        high_water = mll_floor_value + acct.max_loss_limit
    else:
        high_water = max(balance, acct.starting_balance)
    state = AccountState(balance, high_water)
    save_state(acct, state, path)
    return state


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--account")
    ap.add_argument("--balance", type=float)
    ap.add_argument("--mll-floor", type=float)
    ap.add_argument("--show", action="store_true")
    a = ap.parse_args()
    s = load_settings()
    accounts = {x.name: x for x in s.accounts}

    if a.account:
        if a.account not in accounts:
            raise SystemExit(f"unknown account {a.account!r}; choose from {list(accounts)}")
        if a.balance is None:
            raise SystemExit("--balance is required with --account")
        seed(accounts[a.account], a.balance, a.mll_floor)

    for acct in s.accounts:
        st = load_state(acct)
        print(f"{acct.name:<24} sod {st.start_of_day_balance:>10.2f}  high-water {st.high_water:>10.2f}"
              f"  MLL floor {mll_floor(acct, st):>10.2f}")


if __name__ == "__main__":
    main()
