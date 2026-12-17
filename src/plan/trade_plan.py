"""Trade plan per account (Phase 5).

setup (entry, stop, target, confluence) + vol regime at confirmation + account state
-> contracts, dollars at risk, dollars to target, buffer left, side by side.
"""
from __future__ import annotations

import pandas as pd

from src.risk.account_state import AccountState
from src.risk.sizing import size_trade
from src.settings import Settings, VolatilityParams
from src.signals.liquidity import ET
from src.signals.setups import TF_LEN
from src.volatility.engine import SEVERITY, add_vol_columns

PLAN_COLS = ["account", "minis", "micros", "risk_dollars", "reward_dollars", "buffer_left", "reason"]


def vol_columns(frames: dict[str, pd.DataFrame], p: VolatilityParams) -> dict[str, pd.DataFrame]:
    """Precompute vol columns once for the regime timeframes."""
    return {tf: add_vol_columns(frames[tf], tf, p) for tf in p.regime_timeframes}


def regime_at(vcols: dict[str, pd.DataFrame], ts: pd.Timestamp, p: VolatilityParams) -> str | None:
    """Most severe regime across regime timeframes, using only bars completed by ts."""
    labels = []
    for tf in p.regime_timeframes:
        done = vcols[tf].loc[:ts - TF_LEN.get(tf, pd.Timedelta(0))]
        if done.empty or done["regime"].iloc[-1] is None:
            return None
        labels.append(done["regime"].iloc[-1])
    return max(labels, key=SEVERITY.get)


def trading_day_of(ts: pd.Timestamp):
    return (pd.Timestamp(ts).tz_convert(ET) + pd.Timedelta(hours=6)).date()


def actionable(setups: pd.DataFrame, now: pd.Timestamp | None = None) -> pd.DataFrame:
    """Taken setups that are pending (limit should be working) or filled today."""
    if setups.empty:
        return setups
    st = setups[setups["take"].astype(bool)]
    day = trading_day_of(now or pd.Timestamp.now(tz="UTC"))
    keep = (st["status"] == "pending") | ((st["status"] == "filled") & (st["trading_day"] == day))
    return st[keep]


def plan_rows(setup: pd.Series, settings: Settings, states: dict[str, AccountState], regime: str,
              mini: str = "ES", micro: str = "MES", blocked: dict[str, str] | None = None) -> pd.DataFrame:
    blocked = blocked or {}
    target_pts = abs(setup["entry"] - setup["target"])
    rows = []
    for acct in settings.accounts:
        if acct.name in blocked:
            rows.append(dict(account=acct.name, minis=0, micros=0, risk_dollars=0.0,
                             reward_dollars=0.0, buffer_left=0.0, reason=blocked[acct.name]))
            continue
        r = size_trade(acct, states[acct.name], float(setup["stop_points"]), regime, settings,
                       mini, micro, float(setup["confluence_scale"]))
        reward = 0.0
        if r.trade:
            for n, sym in ((r.minis, mini), (r.micros, micro)):
                spec = settings.contracts[sym]
                reward += n * (target_pts * spec.point_value - spec.fees_round_trip)
        rows.append(dict(account=acct.name, minis=r.minis, micros=r.micros, risk_dollars=r.risk_dollars,
                         reward_dollars=round(reward, 2), buffer_left=r.buffer_after, reason=r.reason))
    return pd.DataFrame(rows, columns=PLAN_COLS)


def format_plan(setup: pd.Series, regime: str, table: pd.DataFrame, mini: str, micro: str,
                vol_scalar: float) -> str:
    et = lambda t: pd.Timestamp(t).tz_convert(ET).strftime("%m-%d %H:%M")
    lines = [
        f"{setup['direction'].upper()} {mini} | {setup['levels']} swept | confirmed {et(setup['confirm_time'])} ET"
        f" | {setup['status']}",
        f"entry {setup['entry']:.2f}  stop {setup['stop']:.2f} ({setup['stop_points']:.2f} pts)  "
        f"target {setup['target']:.2f} ({setup['r_multiple']:.2f}R, {setup['target_source']})",
        f"score {setup['score']:.1f}/7 -> size x{setup['confluence_scale']:.2f} | regime {regime} (vol x{vol_scalar:.2f})",
        "",
        f"{'account':<24}{mini:>5}{micro:>6}{'at risk':>10}{'to target':>11}{'buffer left':>13}  reason",
    ]
    for r in table.itertuples(index=False):
        lines.append(f"{r.account:<24}{r.minis:>5}{r.micros:>6}{r.risk_dollars:>10.2f}"
                     f"{r.reward_dollars:>11.2f}{r.buffer_left:>13.2f}  {r.reason}")
    return "\n".join(lines)
