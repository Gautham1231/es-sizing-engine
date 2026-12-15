import pytest

from src.risk.account_state import AccountRules, AccountState
from src.risk.sizing import ContractSpec, size_trade

ES = ContractSpec("ES", 50.0, 0.25, 3.80, 10)
MES = ContractSpec("MES", 5.0, 0.25, 1.24, 1)


def rules(pct=0.20):
    return AccountRules("50K", 50_000, "trailing_eod", 2_000, 1_000, 5, pct)


def size(r, s=None, stop=4.0, regime="Normal"):
    return size_trade(r, s or AccountState.fresh(r), stop, regime, ES, MES)


def test_budget_200_fills_with_micros():
    res = size(rules())
    assert (res.minis, res.micros, res.risk_dollars) == (0, 8, 189.92)


def test_mix_minis_then_micros():
    res = size(rules(0.5))
    assert (res.minis, res.micros, res.risk_dollars) == (2, 1, 481.34)


def test_high_vol_scales_down():
    assert size(rules(), regime="High").micros == 5


def test_extreme_is_no_trade():
    assert not size(rules(), regime="Extreme").trade


def test_buffer_fraction_binds_late_in_day():
    r = rules()
    s = AccountState.fresh(r)
    s.realized_today = -800
    res = size(r, s)
    assert res.risk_budget == 100 and res.micros == 4


def test_cap_limits_micros():
    r = rules(0.5)
    s = AccountState.fresh(r)
    s.open_minis, s.open_micros = 4, 5
    res = size(r, s)
    assert (res.minis, res.micros) == (0, 5)


def test_cap_reached_and_breach_and_wide_stop():
    r = rules()
    full = AccountState.fresh(r)
    full.open_minis = 5
    assert size(r, full).reason == "contract cap reached"
    hit = AccountState.fresh(r)
    hit.unrealized = -1_000
    assert size(r, hit).reason == "daily loss limit hit"
    assert size(r, stop=50).reason.startswith("stop too wide")


def test_unknown_regime_raises():
    with pytest.raises(ValueError):
        size(rules(), regime="Calm")
