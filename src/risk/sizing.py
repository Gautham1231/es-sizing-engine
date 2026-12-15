"""Volatility-scaled position sizing for prop firm accounts (Phase 2.2)."""
from __future__ import annotations

from dataclasses import dataclass

from src.risk.account_state import AccountState, buffer_report
from src.settings import AccountProfile, ContractSpec, Settings


@dataclass(frozen=True)
class SizingResult:
    account: str
    trade: bool
    minis: int
    micros: int
    risk_budget: float
    risk_dollars: float
    buffer_before: float
    buffer_after: float
    reason: str


def risk_per_contract(spec: ContractSpec, stop_points: float, slippage_ticks: float) -> float:
    """Dollars lost if stopped: stop + slippage on entry and exit + round-trip fees."""
    return stop_points * spec.point_value + 2 * slippage_ticks * spec.tick_value + spec.fees_round_trip


def size_trade(
    acct: AccountProfile,
    state: AccountState,
    stop_points: float,
    regime: str,
    settings: Settings,
    mini: str = "ES",
    micro: str = "MES",
    confluence_scale: float = 1.0,
) -> SizingResult:
    p = settings.sizing
    regime = regime.lower()
    if regime not in p.vol_scalars:
        raise ValueError(f"unknown regime {regime!r}; expected {sorted(p.vol_scalars)}")
    for sym in (mini, micro):
        if sym not in settings.contracts:
            raise ValueError(f"{sym} is not in contracts.yaml")
    report = buffer_report(acct, state)

    def no_trade(reason: str, budget: float = 0.0) -> SizingResult:
        rem = round(report.remaining, 2)
        return SizingResult(acct.name, False, 0, 0, round(budget, 2), 0.0, rem, rem, reason)

    if report.breached:
        return no_trade(report.reason)
    if stop_points < p.min_stop_points:
        return no_trade(f"stop {stop_points} pts below minimum {p.min_stop_points}")
    scale = p.vol_scalars[regime] * max(0.0, min(confluence_scale, 1.0))
    if scale <= 0:
        return no_trade(f"{regime} volatility or zero confluence: size scale is 0")

    budget = min(acct.risk_pct_of_daily_budget * acct.daily_risk_budget,
                 p.max_buffer_fraction * report.remaining) * scale

    units_left = acct.max_micros - state.open_units(acct)
    if units_left <= 0:
        return no_trade("contract cap reached", budget)

    r_mini = risk_per_contract(settings.contracts[mini], stop_points, p.slippage_ticks)
    r_micro = risk_per_contract(settings.contracts[micro], stop_points, p.slippage_ticks)

    minis = min(int(budget // r_mini), units_left // acct.micros_per_mini)
    micros = 0
    if p.allow_mix or minis == 0:
        left_budget = budget - minis * r_mini
        left_units = units_left - minis * acct.micros_per_mini
        micros = min(int(left_budget // r_micro), left_units)

    if minis + micros == 0:
        return no_trade(f"stop too wide: 1 {micro} risks ${r_micro:.2f} vs budget ${budget:.2f}", budget)

    risk = minis * r_mini + micros * r_micro
    if risk > report.remaining:          # safety net; budget is capped below buffer
        return no_trade("risk exceeds remaining buffer", budget)
    return SizingResult(acct.name, True, minis, micros, round(budget, 2), round(risk, 2),
                        round(report.remaining, 2), round(report.remaining - risk, 2), "ok")
