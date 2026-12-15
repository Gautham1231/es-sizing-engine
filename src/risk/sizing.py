"""Volatility-scaled position sizing for prop firm accounts (Phase 2.2)."""
from __future__ import annotations

from dataclasses import dataclass, field

from src.risk.account_state import AccountRules, AccountState, buffer_report


@dataclass(frozen=True)
class ContractSpec:
    symbol: str
    point_value: float
    tick_size: float
    fee_round_turn: float
    micro_units: int                    # cap usage: mini = 10, micro = 1


@dataclass(frozen=True)
class SizingParams:
    regime_scale: dict[str, float] = field(
        default_factory=lambda: {"Low": 1.0, "Normal": 1.0, "High": 0.6, "Extreme": 0.0}
    )
    max_buffer_fraction: float = 0.5    # max share of remaining buffer on one trade
    slippage_ticks: int = 1             # per side
    min_stop_points: float = 1.0
    allow_mix: bool = True              # fill leftover budget with micros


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


def risk_per_contract(spec: ContractSpec, stop_points: float, slippage_ticks: int) -> float:
    slippage = 2 * slippage_ticks * spec.tick_size * spec.point_value
    return stop_points * spec.point_value + slippage + spec.fee_round_turn


def size_trade(
    rules: AccountRules,
    state: AccountState,
    stop_points: float,
    regime: str,
    mini: ContractSpec,
    micro: ContractSpec,
    params: SizingParams | None = None,
    confluence_scale: float = 1.0,
) -> SizingResult:
    params = params or SizingParams()
    if regime not in params.regime_scale:
        raise ValueError(f"unknown regime {regime!r}; expected {list(params.regime_scale)}")
    report = buffer_report(rules, state)

    def no_trade(reason: str, budget: float = 0.0) -> SizingResult:
        rem = round(report.remaining, 2)
        return SizingResult(rules.name, False, 0, 0, round(budget, 2), 0.0, rem, rem, reason)

    if report.breached:
        return no_trade(report.reason)
    if stop_points < params.min_stop_points:
        return no_trade(f"stop {stop_points} pts below minimum {params.min_stop_points}")
    scale = params.regime_scale[regime] * max(0.0, min(confluence_scale, 1.0))
    if scale <= 0:
        return no_trade(f"{regime} volatility or zero confluence: size scale is 0")

    base = rules.max_daily_loss if rules.max_daily_loss is not None else rules.max_drawdown
    budget = min(rules.risk_pct_of_daily_loss * base,
                 params.max_buffer_fraction * report.remaining) * scale

    units_left = rules.max_micro_units - state.open_micro_units
    if units_left <= 0:
        return no_trade("contract cap reached", budget)

    r_mini = risk_per_contract(mini, stop_points, params.slippage_ticks)
    r_micro = risk_per_contract(micro, stop_points, params.slippage_ticks)

    minis = min(int(budget // r_mini), units_left // mini.micro_units)
    micros = 0
    if params.allow_mix or minis == 0:
        left_budget = budget - minis * r_mini
        left_units = units_left - minis * mini.micro_units
        micros = min(int(left_budget // r_micro), left_units // micro.micro_units)

    if minis + micros == 0:
        return no_trade(
            f"stop too wide: 1 {micro.symbol} risks ${r_micro:.2f} vs budget ${budget:.2f}", budget
        )

    risk = minis * r_mini + micros * r_micro
    if risk > report.remaining:         # safety net; budget is capped below buffer
        return no_trade("risk exceeds remaining buffer", budget)
    return SizingResult(rules.name, True, minis, micros, round(budget, 2), round(risk, 2),
                        round(report.remaining, 2), round(report.remaining - risk, 2), "ok")
