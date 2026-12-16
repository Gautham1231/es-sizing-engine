"""Live account state from the ProjectX API (Phase 2.5).

List account IDs:   python -m src.risk.live_sync --list
Show live state:    python -m src.risk.live_sync
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from datetime import datetime, time as dtime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from src.risk.account_state import AccountState, buffer_report, mll_floor
from src.risk.state_store import STATE_FILE, load_state, save_state
from src.settings import AccountProfile, Settings, load_settings

ET = ZoneInfo("America/New_York")
SESSION_OPEN = dtime(18, 0)                      # trading day starts 6 pm ET
ROOTS = {"EP": ("ES", False), "MES": ("MES", True), "ENQ": ("NQ", False), "MNQ": ("MNQ", True)}
LONG, SHORT = 1, 2                               # Position.type; confirm against TopstepX


def session_start(now: datetime | None = None) -> datetime:
    now = (now or datetime.now(timezone.utc)).astimezone(ET)
    start = datetime.combine(now.date(), SESSION_OPEN, tzinfo=ET)
    return start if now >= start else start - timedelta(days=1)


def parse_root(contract_id: str) -> str:
    parts = contract_id.split(".")              # CON.F.US.EP.H27 -> EP
    return parts[3] if len(parts) >= 5 else contract_id


def realized_net(trades: list[dict]) -> float:
    total = 0.0
    for t in trades:
        if t.get("voided"):
            continue
        total += (t.get("profitAndLoss") or 0.0) - (t.get("fees") or 0.0) - (t.get("commissions") or 0.0)
    return total


def last_price(client, contract_id: str, now: datetime) -> float | None:
    bars = client.retrieve_bars(contract_id, now - timedelta(minutes=30), now, unit=2, unit_number=1)
    return max(bars, key=lambda b: b["t"])["c"] if bars else None


def read_positions(client, account_id: int, settings: Settings, now: datetime,
                   warnings: list[str]) -> tuple[int, int, float]:
    minis = micros = 0
    unrealized = 0.0
    for p in client.search_open_positions(account_id):
        root = parse_root(p["contractId"])
        if root not in ROOTS:
            warnings.append(f"unmapped position {p['contractId']} x{p['size']} not counted")
            continue
        symbol, is_micro = ROOTS[root]
        if is_micro:
            micros += p["size"]
        else:
            minis += p["size"]
        if p["type"] not in (LONG, SHORT):
            raise ValueError(f"unknown position type {p['type']} for {p['contractId']}")
        spec = settings.contracts.get(symbol)
        price = last_price(client, p["contractId"], now)
        if spec is None or price is None:
            warnings.append(f"no price or spec for {p['contractId']}; unrealized treated as 0")
            continue
        direction = 1 if p["type"] == LONG else -1
        unrealized += direction * (price - p["averagePrice"]) * p["size"] * spec.point_value
    return minis, micros, unrealized


@dataclass
class LiveSnapshot:
    account: str
    state: AccountState
    can_trade: bool
    warnings: list[str] = field(default_factory=list)


def sync_account(client, acct: AccountProfile, settings: Settings, now: datetime | None = None,
                 state_path: Path = STATE_FILE, api_accounts: list[dict] | None = None) -> LiveSnapshot:
    if acct.projectx_account_id is None:
        raise ValueError(f"{acct.name}: set projectx_account_id in accounts.yaml")
    now = now or datetime.now(timezone.utc)
    api_accounts = api_accounts if api_accounts is not None else client.search_accounts(only_active=False)
    api = next((a for a in api_accounts if a["id"] == acct.projectx_account_id), None)
    if api is None:
        raise ValueError(f"{acct.name}: ProjectX account {acct.projectx_account_id} not found")

    warnings: list[str] = []
    start = session_start(now)
    realized = realized_net(client.search_trades(acct.projectx_account_id, start))
    sod = api["balance"] - realized

    high_water = load_state(acct, state_path).high_water
    if acct.mll_type == "trailing_eod":
        high_water = max(high_water, sod)     # today's start = yesterday's EOD balance

    minis, micros, unrealized = read_positions(client, acct.projectx_account_id, settings, now, warnings)
    state = AccountState(sod, high_water, realized, unrealized, minis, micros)
    save_state(acct, state, state_path, (start + timedelta(days=1)).date())

    can_trade = bool(api.get("canTrade", False))
    if not can_trade:
        warnings.append("canTrade is false on ProjectX")
    return LiveSnapshot(acct.name, state, can_trade, warnings)


def main() -> None:
    from src.data.projectx_client import ProjectXClient

    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true", help="print ProjectX account IDs")
    ap.add_argument("--all", action="store_true", help="with --list, include inactive accounts")
    a = ap.parse_args()
    client = ProjectXClient()

    if a.list:
        for x in client.search_accounts(only_active=not a.all):
            print(f"id {x['id']:<10} {x['name']:<30} balance {x['balance']:>10.2f}  canTrade {x.get('canTrade')}")
        return

    s = load_settings()
    api_accounts = client.search_accounts(only_active=False)
    for acct in s.accounts:
        if acct.projectx_account_id is None:
            print(f"{acct.name}: no projectx_account_id, skipped")
            continue
        snap = sync_account(client, acct, s, api_accounts=api_accounts)
        st, rep = snap.state, buffer_report(acct, snap.state)
        print(f"{acct.name}\n  equity {st.equity:.2f} | sod {st.start_of_day_balance:.2f} | realized {st.realized_today:.2f}"
              f" | open P&L {st.unrealized:.2f} | open {st.open_minis} mini / {st.open_micros} micro"
              f"\n  MLL floor {mll_floor(acct, st):.2f} | buffer left {rep.remaining:.2f} | {rep.reason}")
        for w in snap.warnings:
            print(f"  WARNING: {w}")


if __name__ == "__main__":
    main()
