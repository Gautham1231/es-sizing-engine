import pytest

from src.settings import Settings, load_settings

CONTRACTS = {
    "ES": {"point_value": 50, "tick_size": 0.25, "tick_value": 12.5, "fees_round_trip": 3.0},
    "MES": {"point_value": 5, "tick_size": 0.25, "tick_value": 1.25, "fees_round_trip": 1.0},
}
ACCOUNT = {"name": "A", "starting_balance": 50000, "mll_type": "trailing_eod",
           "max_loss_limit": 2000, "daily_loss_limit": 1000, "max_contracts": 5,
           "risk_pct_of_daily_budget": 0.2}
SIZING = {"slippage_ticks": 2,
          "vol_scalars": {"low": 1.0, "normal": 1.0, "high": 0.5, "extreme": 0.0}}


def build(contracts=None, accounts=None, sizing=None):
    return Settings(contracts=contracts or CONTRACTS,
                    accounts=accounts or [ACCOUNT],
                    sizing=sizing or SIZING)


def test_real_config_files_load():
    settings = load_settings()
    assert settings.contracts["ES"].point_value == 50
    assert len(settings.accounts) >= 1


def test_tick_value_must_match_point_value():
    bad = {**CONTRACTS, "ES": {**CONTRACTS["ES"], "tick_value": 12.0}}
    with pytest.raises(ValueError):
        build(contracts=bad)


def test_account_needs_a_daily_budget():
    with pytest.raises(ValueError):
        build(accounts=[{**ACCOUNT, "daily_loss_limit": None}])


def test_budget_defaults_to_daily_loss_limit_and_micros_follow_ratio():
    account = build().accounts[0]
    assert account.daily_risk_budget == 1000
    assert account.max_micros == 50


def test_budget_cannot_exceed_daily_loss_limit():
    with pytest.raises(ValueError):
        build(accounts=[{**ACCOUNT, "daily_risk_budget": 1500}])


def test_duplicate_account_names_rejected():
    with pytest.raises(ValueError):
        build(accounts=[ACCOUNT, ACCOUNT])


def test_vol_scalars_need_every_regime():
    bad = {"slippage_ticks": 2, "vol_scalars": {"low": 1.0, "normal": 1.0, "high": 0.5}}
    with pytest.raises(ValueError):
        build(sizing=bad)


def test_zero_fees_trigger_a_warning():
    zero = {**CONTRACTS, "ES": {**CONTRACTS["ES"], "fees_round_trip": 0.0}}
    with pytest.warns(UserWarning):
        build(contracts=zero)
