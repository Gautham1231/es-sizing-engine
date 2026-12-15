import pytest

from src.risk.account_state import AccountState
from src.risk.sizing import size_trade
from src.settings import Settings

CONTRACTS = {
    "ES": dict(point_value=50, tick_size=0.25, tick_value=12.5, fees_round_trip=3.80),
    "MES": dict(point_value=5, tick_size=0.25, tick_value=1.25, fees_round_trip=1.24),
    "NQ": dict(point_value=20, tick_size=0.25, tick_value=5.0, fees_round_trip=3.80),
    "MNQ": dict(point_value=2, tick_size=0.25, tick_value=0.5, fees_round_trip=1.24),
}
ACCT_50K = dict(name="50K", starting_balance=50_000, mll_type="trailing_eod", max_loss_limit=2_000,
                daily_loss_limit=1_000, max_contracts=5, risk_pct_of_daily_budget=0.20)
ACCT_25K = dict(name="25K", starting_balance=25_000, mll_type="static", max_loss_limit=1_000,
                daily_loss_limit=500, max_contracts=2, risk_pct_of_daily_budget=0.20)


def settings(**acct_kw):
    return Settings(contracts=CONTRACTS, accounts=[{**ACCT_50K, **acct_kw}],
                    sizing=dict(slippage_ticks=1,
                                vol_scalars={"low": 1.0, "normal": 1.0, "high": 0.6, "extreme": 0.0}))


def size(s, state=None, stop=4.0, regime="normal", **kw):
    a = s.accounts[0]
    return size_trade(a, state or AccountState.fresh(a), stop, regime, s, **kw)


def test_budget_200_fills_with_micros():
    r = size(settings())
    assert (r.minis, r.micros, r.risk_dollars) == (0, 8, 189.92)


def test_mix_minis_then_micros():
    r = size(settings(risk_pct_of_daily_budget=0.5))
    assert (r.minis, r.micros, r.risk_dollars) == (2, 1, 481.34)


def test_high_vol_scales_down():
    assert size(settings(), regime="High").micros == 5


def test_extreme_is_no_trade():
    assert not size(settings(), regime="extreme").trade


def test_buffer_fraction_binds_late_in_day():
    s = settings()
    st = AccountState.fresh(s.accounts[0])
    st.realized_today = -800
    r = size(s, st)
    assert r.risk_budget == 100 and r.micros == 4


def test_cap_limits_micros():
    s = settings(risk_pct_of_daily_budget=0.5)
    st = AccountState.fresh(s.accounts[0])
    st.open_minis, st.open_micros = 4, 5
    r = size(s, st)
    assert (r.minis, r.micros) == (0, 5)


def test_cap_reached_breach_and_wide_stop():
    s = settings()
    full = AccountState.fresh(s.accounts[0])
    full.open_minis = 5
    assert size(s, full).reason == "contract cap reached"
    hit = AccountState.fresh(s.accounts[0])
    hit.unrealized = -1_000
    assert size(s, hit).reason == "daily risk budget used up"
    assert size(s, stop=50).reason.startswith("stop too wide")


def test_static_25k():
    r = size(settings(**ACCT_25K))
    assert (r.risk_budget, r.minis, r.micros) == (100, 0, 4)


def test_nq_pair_works():
    r = size(settings(), stop=10, mini="NQ", micro="MNQ")
    assert (r.minis, r.micros, r.risk_dollars) == (0, 8, 177.92)


def test_unknown_regime_raises():
    with pytest.raises(ValueError):
        size(settings(), regime="calm")


def test_unknown_contract_raises():
    with pytest.raises(ValueError):
        size(settings(), mini="YM", micro="MYM")
