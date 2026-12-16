from datetime import datetime, timezone

import pytest

from src.risk.live_sync import realized_net, session_start, sync_account
from src.settings import Settings

CONTRACTS = {
    "ES": dict(point_value=50, tick_size=0.25, tick_value=12.5, fees_round_trip=3.80),
    "MES": dict(point_value=5, tick_size=0.25, tick_value=1.25, fees_round_trip=1.24),
}
NOW = datetime(2026, 12, 15, 8, 32, tzinfo=timezone.utc)   # 03:32 ET


def settings(**kw):
    acct = dict(name="50K", starting_balance=50_000, mll_type="trailing_eod", max_loss_limit=2_000,
                daily_loss_limit=1_000, max_contracts=5, risk_pct_of_daily_budget=0.20,
                projectx_account_id=11)
    acct.update(kw)
    return Settings(contracts=CONTRACTS, accounts=[acct],
                    sizing=dict(slippage_ticks=1,
                                vol_scalars={"low": 1.0, "normal": 1.0, "high": 0.6, "extreme": 0.0}))


class FakeClient:
    def __init__(self, balance=50_000.0, trades=(), positions=(), price=6800.0, can_trade=True):
        self.balance, self.trades, self.positions = balance, list(trades), list(positions)
        self.price, self.can_trade = price, can_trade

    def search_accounts(self, only_active=True):
        return [{"id": 11, "name": "X", "balance": self.balance, "canTrade": self.can_trade}]

    def search_trades(self, account_id, start, end=None):
        return self.trades

    def search_open_positions(self, account_id):
        return self.positions

    def retrieve_bars(self, contract_id, start, end, unit, unit_number):
        if self.price is None:
            return []
        return [{"t": "2026-12-15T08:31:00+00:00", "c": self.price},
                {"t": "2026-12-15T08:30:00+00:00", "c": 1.0}]


def sync(client, tmp_path, **kw):
    s = settings(**kw)
    return sync_account(client, s.accounts[0], s, now=NOW, state_path=tmp_path / "s.json")


def test_session_start():
    assert session_start(NOW).isoformat() == "2026-12-14T18:00:00-05:00"
    evening = datetime(2026, 12, 15, 23, 30, tzinfo=timezone.utc)    # 18:30 ET
    assert session_start(evening).isoformat() == "2026-12-15T18:00:00-05:00"


def test_realized_net_skips_voided_and_subtracts_fees():
    trades = [
        {"profitAndLoss": None, "fees": 1.4, "commissions": 0.35, "voided": False},
        {"profitAndLoss": 50.0, "fees": 1.4, "commissions": 0.35, "voided": False},
        {"profitAndLoss": 999.0, "fees": 1.4, "commissions": 0.35, "voided": True},
    ]
    assert realized_net(trades) == pytest.approx(46.5)


def test_sod_derived_and_high_water_raised(tmp_path):
    trades = [{"profitAndLoss": 300.0, "fees": 0.0, "commissions": 0.0, "voided": False}]
    st = sync(FakeClient(balance=50_600, trades=trades), tmp_path).state
    assert (st.start_of_day_balance, st.high_water, st.equity) == (50_300, 50_300, 50_600)


def test_positions_counted_and_unrealized(tmp_path):
    positions = [
        {"contractId": "CON.F.US.MES.H27", "type": 1, "size": 2, "averagePrice": 6790.0},
        {"contractId": "CON.F.US.EP.H27", "type": 2, "size": 1, "averagePrice": 6810.0},
    ]
    st = sync(FakeClient(positions=positions), tmp_path).state
    assert (st.open_minis, st.open_micros, st.unrealized) == (1, 2, 600.0)


def test_missing_price_warns(tmp_path):
    positions = [{"contractId": "CON.F.US.EP.H27", "type": 1, "size": 1, "averagePrice": 6800.0}]
    snap = sync(FakeClient(positions=positions, price=None), tmp_path)
    assert snap.state.unrealized == 0 and any("no price" in w for w in snap.warnings)


def test_unmapped_position_warns(tmp_path):
    positions = [{"contractId": "CON.F.US.GMET.J25", "type": 1, "size": 1, "averagePrice": 1575.75}]
    snap = sync(FakeClient(positions=positions), tmp_path)
    assert snap.state.open_minis == 0 and any("unmapped" in w for w in snap.warnings)


def test_cannot_trade_flagged(tmp_path):
    snap = sync(FakeClient(can_trade=False), tmp_path)
    assert not snap.can_trade and "canTrade is false on ProjectX" in snap.warnings


def test_missing_account_id_raises(tmp_path):
    with pytest.raises(ValueError):
        sync(FakeClient(), tmp_path, projectx_account_id=None)
