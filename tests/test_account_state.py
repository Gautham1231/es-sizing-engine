from src.risk.account_state import AccountState, buffer_report, close_day, mll_floor
from src.settings import AccountProfile


def acct(**kw):
    base = dict(name="50K", starting_balance=50_000, mll_type="trailing_eod", max_loss_limit=2_000,
                daily_loss_limit=1_000, max_contracts=5, risk_pct_of_daily_budget=0.20)
    base.update(kw)
    return AccountProfile(**base)


def test_static_floor_never_moves():
    a = acct(name="25K", starting_balance=25_000, mll_type="static", max_loss_limit=1_000,
             daily_loss_limit=500, max_contracts=2)
    assert mll_floor(a, AccountState(26_000, 26_000)) == 24_000


def test_trailing_floor_and_lock():
    a = acct()
    assert mll_floor(a, AccountState(51_500, 51_500)) == 49_500
    assert mll_floor(a, AccountState(53_000, 53_000)) == 50_000
    assert mll_floor(acct(lock_floor_at_start=False), AccountState(53_000, 53_000)) == 51_000


def test_close_day_raises_high_water_on_gain():
    a, s = acct(), AccountState.fresh(acct())
    s.realized_today = 600
    close_day(a, s)
    assert (s.start_of_day_balance, s.high_water, mll_floor(a, s)) == (50_600, 50_600, 48_600)


def test_close_day_loss_keeps_high_water():
    a, s = acct(), AccountState.fresh(acct())
    s.realized_today = -300
    close_day(a, s)
    assert (s.start_of_day_balance, s.high_water) == (49_700, 50_000)


def test_own_daily_budget_tightens_buffer():
    a = acct(daily_risk_budget=600)
    assert buffer_report(a, AccountState.fresh(a)).remaining == 600


def test_daily_breach():
    a, s = acct(), AccountState.fresh(acct())
    s.unrealized = -1_000
    rep = buffer_report(a, s)
    assert rep.breached and rep.reason == "daily risk budget used up"


def test_mll_breach():
    rep = buffer_report(acct(), AccountState(48_500, 50_000, unrealized=-500))
    assert rep.breached and rep.reason == "max loss limit breached"
