from datetime import date, time

import pandas as pd
import pytest

from src.backtest.replay import Variant, replay_account, summarize, trade_list, walk_forward
from src.backtest.simulate import simulate_trade
from src.settings import Settings
from src.signals.liquidity import ET

D1, D2 = date(2026, 12, 2), date(2026, 12, 3)
FILL = pd.Timestamp("2026-12-02 09:50", tz=ET)
SHORT = dict(direction="short", entry=5001.0, stop=5007.25, target=4980.0, stop_points=6.25, fill_time=FILL)
LONG = dict(direction="long", entry=4999.0, stop=4992.75, target=5020.0, stop_points=6.25, fill_time=FILL)


def bars():
    idx = pd.date_range("2026-12-02 09:00", "2026-12-02 16:30", freq="5min", tz=ET)
    return pd.DataFrame({"open": 5000.0, "high": 5000.5, "low": 4999.5, "close": 5000.0}, index=idx)


def put(df, t, **cols):
    for c, v in cols.items():
        df.loc[pd.Timestamp(t, tz=ET), c] = float(v)
    return df


def sim(df, setup):
    return simulate_trade(df, pd.Series(setup), 0.25, 1, time(15, 55))


def test_target_hit():
    out = sim(put(bars(), "2026-12-02 10:00", low=4979), SHORT)
    assert (out["exit_reason"], out["points"], out["r"]) == ("target", 21.0, 3.36)


def test_stop_pays_slippage():
    out = sim(put(bars(), "2026-12-02 10:00", high=5008), SHORT)
    assert (out["exit_reason"], out["exit_price"], out["points"]) == ("stop", 5007.5, -6.5)


def test_stop_checked_before_target():
    out = sim(put(bars(), "2026-12-02 10:00", high=5008, low=4979), SHORT)
    assert out["exit_reason"] == "stop"


def test_gap_through_stop_exits_at_open():
    out = sim(put(bars(), "2026-12-02 10:00", open=5010, high=5012), SHORT)
    assert (out["exit_price"], out["points"]) == (5010.25, -9.25)


def test_fill_bar_stops_but_never_targets():
    assert sim(put(bars(), "2026-12-02 09:50", high=5008), SHORT)["exit_reason"] == "stop"
    assert sim(put(bars(), "2026-12-02 09:50", low=4979), SHORT)["exit_reason"] == "time"


def test_flat_at_cutoff():
    out = sim(bars(), SHORT)
    assert out["exit_reason"] == "time" and out["exit_time"] == pd.Timestamp("2026-12-02 15:55", tz=ET)
    assert out["points"] == 1.0


def test_long_stop():
    out = sim(put(bars(), "2026-12-02 10:00", low=4992), LONG)
    assert (out["exit_reason"], out["exit_price"], out["points"]) == ("stop", 4992.5, -6.5)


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


def trades(*specs):
    return pd.DataFrame([dict(trading_day=d, fill_time=FILL, stop_points=6.25, confluence_scale=4 / 7,
                              regime="normal", points=p, r=p / 6.25, exit_reason="x") for d, p in specs])


def acct(s, name):
    return next(a for a in s.accounts if a.name == name)


def test_replay_pnl_matches_plan():
    s = settings()
    rows = replay_account(trades((D1, 21.0)), acct(s, "50K"), s)
    assert (rows.micros[0], rows.pnl[0]) == (3, 311.28)


def test_dll_hit_stops_the_day():
    s = settings()
    rows = replay_account(trades((D1, -100.0), (D1, 21.0)), acct(s, "25K"), s)
    assert rows.event.tolist() == ["DLL hit", "day stopped"]
    assert summarize(rows)["dll_hits"] == 1


def test_mll_breach_counts_and_resets():
    s = settings()
    rows = replay_account(trades((D1, -200.0), (D2, 21.0)), acct(s, "25K"), s)
    assert rows.event.tolist() == ["MLL breach", "ok"]
    assert rows.equity[1] == 25_103.76 and summarize(rows)["mll_breaches"] == 1


def test_trade_list_skips_overlap_and_applies_stop_cap():
    base = dict(SHORT, take=True, status="filled", trading_day=D1, score=4.0, confluence_scale=4 / 7,
                confirm_time=FILL - pd.Timedelta(minutes=10))
    second = dict(base, fill_time=pd.Timestamp("2026-12-02 10:05", tz=ET))
    st = pd.DataFrame([base, second])
    df = put(bars(), "2026-12-02 10:30", low=4979)
    assert len(trade_list(st, df, settings(), Variant("baseline"))) == 1
    assert len(trade_list(st, df, settings(), Variant("cap", max_stop_points=5))) == 0


def test_summarize_metrics():
    rows = pd.DataFrame({"trading_day": [D1] * 3, "fill_time": [FILL] * 3, "exit_reason": ["x"] * 3,
                         "r": [2.0, -1.0, 0.0], "minis": [0, 0, 0], "micros": [1, 1, 0],
                         "pnl": [100.0, -50.0, 0.0], "equity": [0.0] * 3,
                         "event": ["ok", "ok", "stop too wide"]})
    m = summarize(rows)
    assert (m["trades"], m["win_rate"], m["profit_factor"], m["max_dd"], m["skipped"]) == (2, 0.5, 2.0, 50.0, 1)


def test_walk_forward_picks_train_winner():
    days = list(range(8))
    daily = pd.DataFrame({"A": [1, 1, 1, 1, -1, -1, -1, -1], "B": [-1, -1, -1, -1, 1, 1, 1, 1]},
                         index=days, dtype=float)
    folds = walk_forward(daily, train=2, test=2, baseline="A")
    assert folds.chosen.tolist() == ["A", "A", "B"]
    assert folds.oos_pnl.sum() == 2.0
