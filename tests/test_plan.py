from datetime import date

import numpy as np
import pandas as pd

from src.plan.trade_plan import actionable, format_plan, plan_rows, regime_at, vol_columns
from src.risk.account_state import AccountState
from src.settings import Settings, VolatilityParams
from src.signals.liquidity import ET
from src.signals.setups import build_setups
from test_setups import P, only, scenario

CONTRACTS = {
    "ES": dict(point_value=50, tick_size=0.25, tick_value=12.5, fees_round_trip=3.80),
    "MES": dict(point_value=5, tick_size=0.25, tick_value=1.25, fees_round_trip=1.24),
}
ACCTS = [
    dict(name="50K", starting_balance=50_000, mll_type="trailing_eod", max_loss_limit=2_000,
         daily_loss_limit=1_000, max_contracts=5, risk_pct_of_daily_budget=0.20),
    dict(name="25K", starting_balance=25_000, mll_type="static", max_loss_limit=1_000,
         daily_loss_limit=500, max_contracts=2, risk_pct_of_daily_budget=0.20),
]


def settings():
    return Settings(contracts=CONTRACTS, accounts=ACCTS,
                    sizing=dict(slippage_ticks=1,
                                vol_scalars={"low": 1.0, "normal": 1.0, "high": 0.6, "extreme": 0.0}))


def fresh(s):
    return {a.name: AccountState.fresh(a) for a in s.accounts}


def test_setup_is_pending_while_fill_window_open():
    df = scenario().loc[:pd.Timestamp("2026-12-02 09:45", tz=ET)]
    assert only(build_setups(df, {}, P), "short")["status"] == "pending"


def test_plan_rows_side_by_side():
    s = settings()
    setup = only(build_setups(scenario(), {}, P), "short")
    t = plan_rows(setup, s, fresh(s), "normal").set_index("account")
    cols = ["minis", "micros", "risk_dollars", "reward_dollars", "buffer_left"]
    assert tuple(t.loc["50K", cols]) == (0, 3, 104.97, 311.28, 895.03)
    assert tuple(t.loc["25K", cols]) == (0, 1, 34.99, 103.76, 465.01)


def test_blocked_account_shows_reason():
    s = settings()
    setup = only(build_setups(scenario(), {}, P), "short")
    t = plan_rows(setup, s, fresh(s), "normal", blocked={"25K": "canTrade is false"}).set_index("account")
    assert t.loc["25K", "micros"] == 0 and t.loc["25K", "reason"] == "canTrade is false"


def test_regime_at_uses_completed_bars_only():
    p = VolatilityParams(pct_lookback={"1h": 100}, periods_per_year={"1h": 5796},
                         regime_timeframes=["1h"], stop_timeframe="1h")
    r = np.array([2.0] * 300 + [10.0] * 5)
    idx = pd.date_range("2026-11-01", periods=len(r), freq="1h", tz="UTC")
    h1 = pd.DataFrame({"open": 5000.0, "high": 5000 + r / 2, "low": 5000 - r / 2, "close": 5000.0}, index=idx)
    vcols = vol_columns({"1h": h1}, p)
    assert regime_at(vcols, idx[300], p) == "normal"
    assert regime_at(vcols, idx[-1] + pd.Timedelta(hours=1), p) == "extreme"


def test_actionable_keeps_pending_and_filled_today():
    d1, d2 = date(2026, 12, 1), date(2026, 12, 2)
    st = pd.DataFrame({"take": [True, True, True, False, True],
                       "status": ["pending", "filled", "filled", "pending", "no_fill"],
                       "trading_day": [d2, d2, d1, d2, d2]})
    got = actionable(st, now=pd.Timestamp("2026-12-02 10:00", tz=ET))
    assert got.index.tolist() == [0, 1]


def test_format_plan_lists_accounts():
    s = settings()
    setup = only(build_setups(scenario(), {}, P), "short")
    text = format_plan(setup, "normal", plan_rows(setup, s, fresh(s), "normal"), "ES", "MES", 1.0)
    assert text.startswith("SHORT ES | asia_high swept") and "50K" in text and "25K" in text
