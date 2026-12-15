import pytest

from src.risk.account_state import (
    AccountRules, AccountState, buffer_report, close_day, drawdown_floor, mark_equity,
)


def trailing(lock=True):
    return AccountRules("50K", 50_000, "trailing_eod", 2_000, 1_000, 5, 0.20, lock)


def test_static_floor_never_moves():
    r = AccountRules("25K", 25_000, "static", 1_500, None, 3)
    s = AccountState(27_000, 27_000)
    assert drawdown_floor(r, s) == 23_500


def test_trailing_floor_and_lock():
    r = trailing()
    assert drawdown_floor(r, AccountState(51_500, 51_500)) == 49_500
    assert drawdown_floor(r, AccountState(53_000, 53_000)) == 50_000
    assert drawdown_floor(trailing(lock=False), AccountState(53_000, 53_000)) == 51_000


def test_close_day_raises_eod_high_water():
    r, s = trailing(), AccountState.fresh(trailing())
    s.realized_today = 600
    close_day(r, s)
    assert (s.start_of_day_balance, s.high_water, drawdown_floor(r, s)) == (50_600, 50_600, 48_600)


def test_intraday_trailing_follows_peak():
    r = AccountRules("50K-i", 50_000, "trailing_intraday", 2_000, None, 5)
    s = AccountState.fresh(r)
    mark_equity(r, s, 700)
    mark_equity(r, s, -200)
    assert s.high_water == 50_700 and drawdown_floor(r, s) == 48_700


def test_remaining_is_tighter_limit_and_breach():
    r, s = trailing(), AccountState.fresh(trailing())
    assert buffer_report(r, s).remaining == 1_000
    s.unrealized = -1_000
    rep = buffer_report(r, s)
    assert rep.breached and rep.reason == "daily loss limit hit"


def test_no_daily_limit_uses_drawdown_buffer():
    r = AccountRules("x", 50_000, "static", 2_000, None, 5)
    assert buffer_report(r, AccountState.fresh(r)).remaining == 2_000


def test_bad_drawdown_type_raises():
    with pytest.raises(ValueError):
        AccountRules("x", 50_000, "weekly", 2_000, None, 5)
