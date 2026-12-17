"""Trade plan across accounts.

    python -m src.plan.show                     actionable setups (pending or filled today), saved state
    python -m src.plan.show --live --refresh    fresh bars + live ProjectX account state
    python -m src.plan.show --last 5            last 5 taken setups, whatever their status
"""
import argparse

from src.risk.state_store import load_state
from src.settings import load_settings
from src.signals.params import load_signal_params
from src.signals.setups import build_setups, to_4h
from src.plan.trade_plan import actionable, format_plan, plan_rows, regime_at, vol_columns
from src.volatility.data import load_continuous, refresh_data, vol_for_symbol


def account_states(settings, live: bool):
    states, blocked, notes = {}, {}, []
    if live:
        from src.data.projectx_client import ProjectXClient
        from src.risk.live_sync import sync_account
        client = ProjectXClient()
        api_accounts = client.search_accounts(only_active=False)
    for acct in settings.accounts:
        if live and acct.projectx_account_id is not None:
            snap = sync_account(client, acct, settings, api_accounts=api_accounts)
            states[acct.name] = snap.state
            notes += [f"{acct.name}: {w}" for w in snap.warnings]
            if not snap.can_trade:
                blocked[acct.name] = "canTrade is false"
        else:
            states[acct.name] = load_state(acct)
            if live:
                notes.append(f"{acct.name}: no projectx_account_id, used saved state")
    return states, blocked, notes


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mini", default="ES")
    ap.add_argument("--micro", default="MES")
    ap.add_argument("--live", action="store_true", help="sync account state from ProjectX")
    ap.add_argument("--refresh", action="store_true", help="run update_data + build_continuous first")
    ap.add_argument("--last", type=int, default=0, help="show the last N taken setups instead")
    a = ap.parse_args()
    s, p = load_settings(), load_signal_params()
    if a.refresh:
        refresh_data()

    h1 = load_continuous(a.mini, "1h")
    frames = {"5m": load_continuous(a.mini, "5m"), "1h": h1, "4h": to_4h(h1),
              "1d": load_continuous(a.mini, "1d")}
    setups = build_setups(frames["5m"], {tf: frames[tf] for tf in ("1h", "4h", "1d")}, p,
                          s.contracts[a.mini].tick_size)
    picks = setups[setups["take"].astype(bool)].tail(a.last) if a.last else actionable(setups)

    _, vol_warnings = vol_for_symbol(a.mini, s)
    if picks.empty:
        print("no actionable setups right now (use --last 5 to see recent ones)")
    else:
        vcols = vol_columns({tf: frames[tf] for tf in s.volatility.regime_timeframes}, s.volatility)
        states, blocked, notes = account_states(s, a.live)
        vol_warnings += notes
        for _, setup in picks.iterrows():
            regime = regime_at(vcols, setup["confirm_time"], s.volatility) or "normal"
            table = plan_rows(setup, s, states, regime, a.mini, a.micro, blocked)
            print(format_plan(setup, regime, table, a.mini, a.micro, s.sizing.vol_scalars[regime]))
            print()
    for w in vol_warnings:
        print(f"WARNING: {w}")


if __name__ == "__main__":
    main()
