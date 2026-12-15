"""Prop firm account rules and live account state (Phase 2.1)."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class DrawdownType(str, Enum):
    TRAILING_EOD = "trailing_eod"
    TRAILING_INTRADAY = "trailing_intraday"
    STATIC = "static"


@dataclass(frozen=True)
class AccountRules:
    name: str
    starting_balance: float
    drawdown_type: DrawdownType
    max_drawdown: float
    max_daily_loss: float | None
    max_minis: int                      # cap in minis; 1 mini = 10 micros
    risk_pct_of_daily_loss: float = 0.20
    lock_floor_at_start: bool = True    # trailing floor stops at starting balance

    def __post_init__(self) -> None:
        object.__setattr__(self, "drawdown_type", DrawdownType(self.drawdown_type))
        if self.max_drawdown <= 0:
            raise ValueError(f"{self.name}: max_drawdown must be > 0")
        if self.max_daily_loss is not None and self.max_daily_loss <= 0:
            raise ValueError(f"{self.name}: max_daily_loss must be > 0 or None")
        if self.max_minis < 1:
            raise ValueError(f"{self.name}: max_minis must be >= 1")
        if not 0 < self.risk_pct_of_daily_loss <= 1:
            raise ValueError(f"{self.name}: risk_pct_of_daily_loss must be in (0, 1]")

    @property
    def max_micro_units(self) -> int:
        return self.max_minis * 10


@dataclass
class AccountState:
    start_of_day_balance: float
    high_water: float                   # peak the trailing floor follows
    realized_today: float = 0.0
    unrealized: float = 0.0
    open_minis: int = 0
    open_micros: int = 0

    @classmethod
    def fresh(cls, rules: AccountRules) -> "AccountState":
        return cls(rules.starting_balance, rules.starting_balance)

    @property
    def equity(self) -> float:
        return self.start_of_day_balance + self.realized_today + self.unrealized

    @property
    def open_micro_units(self) -> int:
        return self.open_minis * 10 + self.open_micros


def drawdown_floor(rules: AccountRules, state: AccountState) -> float:
    if rules.drawdown_type is DrawdownType.STATIC:
        return rules.starting_balance - rules.max_drawdown
    floor = state.high_water - rules.max_drawdown
    if rules.lock_floor_at_start:
        floor = min(floor, rules.starting_balance)
    return floor


def daily_floor(rules: AccountRules, state: AccountState) -> float | None:
    if rules.max_daily_loss is None:
        return None
    return state.start_of_day_balance - rules.max_daily_loss


def mark_equity(rules: AccountRules, state: AccountState, unrealized: float) -> None:
    """Update open P&L; intraday-trailing accounts raise the high-water mark on new peaks."""
    state.unrealized = unrealized
    if rules.drawdown_type is DrawdownType.TRAILING_INTRADAY:
        state.high_water = max(state.high_water, state.equity)


def book_realized(rules: AccountRules, state: AccountState, pnl: float) -> None:
    """Record a closed trade's net P&L."""
    state.realized_today += pnl
    mark_equity(rules, state, state.unrealized)


def close_day(rules: AccountRules, state: AccountState) -> None:
    """End of session: roll balance forward, raise EOD high-water, reset daily counters."""
    eod = state.equity
    if rules.drawdown_type is not DrawdownType.STATIC:
        state.high_water = max(state.high_water, eod)
    state.start_of_day_balance = eod
    state.realized_today = 0.0
    state.unrealized = 0.0


@dataclass(frozen=True)
class BufferReport:
    equity: float
    drawdown_floor: float
    daily_floor: float | None
    drawdown_buffer: float
    daily_buffer: float | None
    remaining: float
    breached: bool
    reason: str


def buffer_report(rules: AccountRules, state: AccountState) -> BufferReport:
    eq = state.equity
    dd_floor = drawdown_floor(rules, state)
    d_floor = daily_floor(rules, state)
    dd_buf = eq - dd_floor
    d_buf = None if d_floor is None else eq - d_floor
    remaining = dd_buf if d_buf is None else min(dd_buf, d_buf)
    if dd_buf <= 0:
        return BufferReport(eq, dd_floor, d_floor, dd_buf, d_buf, 0.0, True, "max drawdown breached")
    if d_buf is not None and d_buf <= 0:
        return BufferReport(eq, dd_floor, d_floor, dd_buf, d_buf, 0.0, True, "daily loss limit hit")
    return BufferReport(eq, dd_floor, d_floor, dd_buf, d_buf, remaining, False, "ok")
