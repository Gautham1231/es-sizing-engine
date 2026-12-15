"""Live account state and loss-limit floors (Phase 2.1). Rules come from src.settings.AccountProfile."""
from __future__ import annotations

from dataclasses import dataclass

from src.settings import AccountProfile


@dataclass
class AccountState:
    start_of_day_balance: float
    high_water: float               # highest end-of-day balance (trailing_eod)
    realized_today: float = 0.0
    unrealized: float = 0.0
    open_minis: int = 0
    open_micros: int = 0

    @classmethod
    def fresh(cls, acct: AccountProfile) -> "AccountState":
        return cls(acct.starting_balance, acct.starting_balance)

    @property
    def equity(self) -> float:
        return self.start_of_day_balance + self.realized_today + self.unrealized

    def open_units(self, acct: AccountProfile) -> int:
        """Open position in micro units (1 mini = micros_per_mini units)."""
        return self.open_minis * acct.micros_per_mini + self.open_micros


def mll_floor(acct: AccountProfile, state: AccountState) -> float:
    if acct.mll_type == "static":
        return acct.starting_balance - acct.max_loss_limit
    floor = state.high_water - acct.max_loss_limit
    if acct.lock_floor_at_start:
        floor = min(floor, acct.starting_balance)
    return floor


def daily_floor(acct: AccountProfile, state: AccountState) -> float:
    """Daily stop. daily_risk_budget is never above the firm DLL (settings enforces this)."""
    return state.start_of_day_balance - acct.daily_risk_budget


def book_realized(state: AccountState, pnl: float) -> None:
    state.realized_today += pnl


def close_day(acct: AccountProfile, state: AccountState) -> None:
    """End of session: roll balance forward, raise EOD high-water, reset daily counters."""
    eod = state.equity
    if acct.mll_type == "trailing_eod":
        state.high_water = max(state.high_water, eod)
    state.start_of_day_balance = eod
    state.realized_today = 0.0
    state.unrealized = 0.0


@dataclass(frozen=True)
class BufferReport:
    equity: float
    mll_floor: float
    daily_floor: float
    mll_buffer: float
    daily_buffer: float
    remaining: float
    breached: bool
    reason: str


def buffer_report(acct: AccountProfile, state: AccountState) -> BufferReport:
    eq = state.equity
    m_floor, d_floor = mll_floor(acct, state), daily_floor(acct, state)
    m_buf, d_buf = eq - m_floor, eq - d_floor
    if m_buf <= 0:
        return BufferReport(eq, m_floor, d_floor, m_buf, d_buf, 0.0, True, "max loss limit breached")
    if d_buf <= 0:
        return BufferReport(eq, m_floor, d_floor, m_buf, d_buf, 0.0, True, "daily risk budget used up")
    return BufferReport(eq, m_floor, d_floor, m_buf, d_buf, min(m_buf, d_buf), False, "ok")
