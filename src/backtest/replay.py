"""Account replay, variants, metrics (Phase 6.2-6.3) and walk-forward (6.4)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import time

import numpy as np
import pandas as pd

from src.backtest.simulate import simulate_trade
from src.plan.trade_plan import regime_at
from src.risk.account_state import AccountState, buffer_report, close_day
from src.risk.sizing import size_trade
from src.settings import AccountProfile, Settings

ROW_COLS = ["trading_day", "fill_time", "exit_reason", "r", "minis", "micros", "pnl", "equity", "event"]


@dataclass(frozen=True)
class Variant:
    name: str
    vol_scaled: bool = True                 # False: ignore vol regime and confluence (fixed % risk)
    extreme_scalar: float | None = None     # override the extreme vol scalar
    max_stop_points: float | None = None    # skip setups with wider stops


VARIANTS = [
    Variant("baseline"),
    Variant("extreme_0.25", extreme_scalar=0.25),
    Variant("fixed_risk", vol_scaled=False),
    Variant("stop_cap_12", max_stop_points=12),
    Variant("stop_cap_16", max_stop_points=16),
]


def variant_settings(settings: Settings, v: Variant) -> Settings:
    scal = dict(settings.sizing.vol_scalars)
    if not v.vol_scaled:
        scal = {k: 1.0 for k in scal}
    elif v.extreme_scalar is not None:
        scal["extreme"] = v.extreme_scalar
    return settings.model_copy(update={"sizing": settings.sizing.model_copy(update={"vol_scalars": scal})})


def trade_list(setups: pd.DataFrame, df5: pd.DataFrame, settings: Settings, v: Variant,
               vcols: dict | None = None, flat_time: time = time(15, 55),
               tick_size: float = 0.25) -> pd.DataFrame:
    """Taken, filled setups -> simulated trades, one at a time."""
    if setups.empty:
        return pd.DataFrame()
    st = setups[setups["take"].astype(bool) & (setups["status"] == "filled")]
    if v.max_stop_points is not None:
        st = st[st["stop_points"] <= v.max_stop_points]
    rows, busy_until = [], None
    for _, s in st.sort_values("fill_time").iterrows():
        if busy_until is not None and s["fill_time"] <= busy_until:
            continue
        out = simulate_trade(df5, s, tick_size, settings.sizing.slippage_ticks, flat_time)
        busy_until = out["exit_time"]
        regime = (regime_at(vcols, s["confirm_time"], settings.volatility) if vcols else None) or "normal"
        rows.append({"trading_day": s["trading_day"], "direction": s["direction"],
                     "levels": s.get("levels", ""), "fill_time": s["fill_time"], "entry": s["entry"],
                     "stop": s["stop"], "target": s["target"], "stop_points": s["stop_points"],
                     "confluence_scale": s["confluence_scale"], "score": s["score"],
                     "regime": regime, **out})
    return pd.DataFrame(rows)


def replay_account(trades: pd.DataFrame, acct: AccountProfile, settings: Settings,
                   mini: str = "ES", micro: str = "MES", use_confluence: bool = True) -> pd.DataFrame:
    state, day, stopped_day, rows = AccountState.fresh(acct), None, None, []
    for t in trades.itertuples(index=False):
        if day is not None and t.trading_day != day:
            close_day(acct, state)
        day = t.trading_day
        base = dict(trading_day=day, fill_time=t.fill_time, exit_reason=t.exit_reason, r=t.r)
        if stopped_day == day:
            rows.append(dict(base, minis=0, micros=0, pnl=0.0, equity=round(state.equity, 2), event="day stopped"))
            continue
        scale = float(t.confluence_scale) if use_confluence else 1.0
        sz = size_trade(acct, state, float(t.stop_points), t.regime, settings, mini, micro, scale)
        if not sz.trade:
            rows.append(dict(base, minis=0, micros=0, pnl=0.0, equity=round(state.equity, 2), event=sz.reason))
            continue
        pnl = sum(n * (t.points * settings.contracts[sym].point_value - settings.contracts[sym].fees_round_trip)
                  for n, sym in ((sz.minis, mini), (sz.micros, micro)))
        state.realized_today += pnl
        rep = buffer_report(acct, state)
        event = "ok"
        if rep.breached:
            stopped_day = day
            event = "MLL breach" if rep.reason == "max loss limit breached" else "DLL hit"
        rows.append(dict(base, minis=sz.minis, micros=sz.micros, pnl=round(pnl, 2),
                         equity=round(state.equity, 2), event=event))
        if event == "MLL breach":
            state = AccountState.fresh(acct)          # count the failure, start a new account
    return pd.DataFrame(rows, columns=ROW_COLS)


def summarize(rows: pd.DataFrame) -> dict:
    traded = rows[(rows["minis"] + rows["micros"]) > 0]
    pnl = traded["pnl"].astype(float)
    wins, losses = pnl[pnl > 0].sum(), -pnl[pnl < 0].sum()
    cum = pnl.cumsum()
    max_dd = float((cum.cummax().clip(lower=0) - cum).max()) if len(cum) else 0.0
    return dict(
        trades=len(traded),
        win_rate=round(float((pnl > 0).mean()), 3) if len(pnl) else 0.0,
        avg_r=round(float(traded["r"].mean()), 2) if len(traded) else 0.0,
        net_pnl=round(float(pnl.sum()), 2),
        profit_factor=round(wins / losses, 2) if losses > 0 else (float("inf") if wins > 0 else 0.0),
        max_dd=round(max_dd, 2),
        skipped=int(len(rows) - len(traded)),
        dll_hits=int((rows["event"] == "DLL hit").sum()),
        mll_breaches=int((rows["event"] == "MLL breach").sum()),
    )


def daily_pnl(rows: pd.DataFrame, days: list) -> pd.Series:
    if rows.empty:
        return pd.Series(0.0, index=days)
    return rows.groupby("trading_day")["pnl"].sum().reindex(days, fill_value=0.0)


def walk_forward(daily: pd.DataFrame, train: int = 20, test: int = 5,
                 baseline: str | None = None) -> pd.DataFrame:
    """Pick the best config on `train` days, trade it on the next `test` days, roll forward."""
    folds, i = [], 0
    while i + train + test <= len(daily):
        tr, te = daily.iloc[i:i + train], daily.iloc[i + train:i + train + test]
        chosen = tr.sum().idxmax()
        folds.append(dict(test_start=te.index[0], test_end=te.index[-1], chosen=chosen,
                          oos_pnl=round(float(te[chosen].sum()), 2),
                          baseline_pnl=round(float(te[baseline].sum()), 2) if baseline in te else np.nan))
        i += test
    return pd.DataFrame(folds, columns=["test_start", "test_end", "chosen", "oos_pnl", "baseline_pnl"])
