from datetime import date

from src.risk.state_store import end_session, load_state, save_state, seed
from src.risk.account_state import AccountState, mll_floor
from src.settings import AccountProfile

A50 = AccountProfile(name="50K", starting_balance=50_000, mll_type="trailing_eod", max_loss_limit=2_000,
                     daily_loss_limit=1_000, max_contracts=5, risk_pct_of_daily_budget=0.20)
A25 = AccountProfile(name="25K", starting_balance=25_000, mll_type="static", max_loss_limit=1_000,
                     daily_loss_limit=500, max_contracts=2, risk_pct_of_daily_budget=0.20)


def test_missing_record_is_fresh(tmp_path):
    st = load_state(A50, tmp_path / "s.json")
    assert (st.start_of_day_balance, st.high_water) == (50_000, 50_000)


def test_round_trip_keeps_both_accounts(tmp_path):
    p = tmp_path / "s.json"
    save_state(A50, AccountState(50_400, 50_900), p, date(2026, 12, 15))
    save_state(A25, AccountState(25_200, 25_200), p, date(2026, 12, 15))
    assert load_state(A50, p).high_water == 50_900
    assert load_state(A25, p).start_of_day_balance == 25_200


def test_end_session_raises_high_water_and_persists(tmp_path):
    p = tmp_path / "s.json"
    st = AccountState(50_000, 50_000, realized_today=750)
    end_session(A50, st, p)
    saved = load_state(A50, p)
    assert (saved.start_of_day_balance, saved.high_water) == (50_750, 50_750)


def test_seed_from_dashboard_floor(tmp_path):
    p = tmp_path / "s.json"
    st = seed(A50, balance=50_850, mll_floor_value=48_600, path=p)
    assert st.high_water == 50_600 and mll_floor(A50, load_state(A50, p)) == 48_600


def test_seed_static_ignores_floor(tmp_path):
    st = seed(A25, balance=25_300, mll_floor_value=99_999, path=tmp_path / "s.json")
    assert mll_floor(A25, st) == 24_000
