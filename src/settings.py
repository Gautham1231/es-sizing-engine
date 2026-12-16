"""
Settings: loads and validates config/contracts.yaml, accounts.yaml and parameters.yaml.

Every value is checked when the program starts, so a typo or a missing field fails
loudly instead of silently mis-sizing a trade.

Usage:
    from src.settings import load_settings
    settings = load_settings()
"""
import warnings
from pathlib import Path
from typing import Literal, Optional

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator

CONFIG_DIR = Path(__file__).resolve().parents[1] / "config"
REGIMES = ("low", "normal", "high", "extreme")


class ContractSpec(BaseModel):
    point_value: float = Field(gt=0)        # dollars per index point
    tick_size: float = Field(gt=0)          # points per tick
    tick_value: float = Field(gt=0)         # dollars per tick
    fees_round_trip: float = Field(ge=0)    # dollars per contract, entry plus exit

    @model_validator(mode="after")
    def check_tick_value(self):
        if abs(self.point_value * self.tick_size - self.tick_value) > 1e-9:
            raise ValueError("tick_value must equal point_value x tick_size")
        return self


class AccountProfile(BaseModel):
    name: str
    starting_balance: float = Field(gt=0)
    mll_type: Literal["trailing_eod", "static"]       # how the Max Loss Limit floor moves
    max_loss_limit: float = Field(gt=0)               # dollars between balance (or peak) and the floor
    daily_loss_limit: Optional[float] = Field(default=None, gt=0)   # firm-enforced, optional
    daily_risk_budget: Optional[float] = Field(default=None, gt=0)  # your own daily cap
    max_contracts: int = Field(gt=0)                  # counted in minis
    micros_per_mini: int = Field(default=10, gt=0)    # micros count 1/this toward max_contracts
    risk_pct_of_daily_budget: float = Field(gt=0, le=1)
    lock_floor_at_start: bool = True                  # trailing floor stops rising at starting balance
    projectx_account_id: Optional[int] = None         # from: python -m src.risk.live_sync --list

    @model_validator(mode="after")
    def resolve_budget(self):
        # The budget defaults to the daily loss limit; one of the two must exist.
        if self.daily_risk_budget is None:
            if self.daily_loss_limit is None:
                raise ValueError(f"{self.name}: set daily_loss_limit or daily_risk_budget")
            self.daily_risk_budget = self.daily_loss_limit
        if self.daily_loss_limit is not None and self.daily_risk_budget > self.daily_loss_limit:
            raise ValueError(f"{self.name}: daily_risk_budget cannot exceed daily_loss_limit")
        if self.daily_risk_budget > self.max_loss_limit:
            raise ValueError(f"{self.name}: daily_risk_budget cannot exceed max_loss_limit")
        return self

    @property
    def max_micros(self) -> int:
        """Micro contracts allowed if no minis are held."""
        return self.max_contracts * self.micros_per_mini


class SizingParams(BaseModel):
    slippage_ticks: float = Field(ge=0)
    vol_scalars: dict[str, float]
    max_buffer_fraction: float = Field(default=0.5, gt=0, le=1)  # max share of remaining buffer per trade
    min_stop_points: float = Field(default=1.0, gt=0)
    allow_mix: bool = True                            # fill leftover budget with micros

    @field_validator("vol_scalars")
    @classmethod
    def check_regimes(cls, value):
        if set(value) != set(REGIMES):
            raise ValueError(f"vol_scalars must have exactly these keys: {REGIMES}")
        if any(not 0 <= v <= 1 for v in value.values()):
            raise ValueError("vol_scalars values must be between 0 and 1")
        return value


class VolatilityParams(BaseModel):
    atr_length: int = Field(default=14, gt=1)
    rv_window: int = Field(default=20, gt=1)
    # ATR percentile lookback in bars (5m/15m ~20 days, 1h ~60 days, 1d 1 year)
    pct_lookback: dict[str, int] = Field(
        default_factory=lambda: {"5m": 5520, "15m": 1840, "1h": 1380, "1d": 252})
    # bars per year for annualizing realized vol (~23 trading hours x 252 days)
    periods_per_year: dict[str, int] = Field(
        default_factory=lambda: {"1m": 347760, "5m": 69552, "15m": 23184, "1h": 5796, "1d": 252})
    low_below: float = 0.25
    high_at: float = 0.75
    extreme_at: float = 0.95
    regime_timeframes: list[str] = Field(default_factory=lambda: ["1h", "1d"])
    stop_timeframe: str = "5m"
    stop_atr_mult: float = Field(default=1.5, gt=0)

    @model_validator(mode="after")
    def check_whole(self):
        if not 0 < self.low_below < self.high_at < self.extreme_at < 1:
            raise ValueError("need 0 < low_below < high_at < extreme_at < 1")
        for tf in {*self.regime_timeframes, self.stop_timeframe}:
            if tf not in self.pct_lookback or tf not in self.periods_per_year:
                raise ValueError(f"timeframe {tf} needs pct_lookback and periods_per_year entries")
        return self


class Settings(BaseModel):
    contracts: dict[str, ContractSpec]
    accounts: list[AccountProfile]
    sizing: SizingParams
    volatility: VolatilityParams = Field(default_factory=VolatilityParams)

    @model_validator(mode="after")
    def check_whole(self):
        missing = {"ES", "MES"} - set(self.contracts)
        if missing:
            raise ValueError(f"contracts.yaml is missing: {sorted(missing)}")
        if not self.accounts:
            raise ValueError("accounts.yaml needs at least one account")
        names = [a.name for a in self.accounts]
        if len(names) != len(set(names)):
            raise ValueError("account names must be unique")
        for symbol, spec in self.contracts.items():
            if spec.fees_round_trip == 0:
                warnings.warn(f"{symbol}: fees_round_trip is 0; replace it with your real fee",
                              stacklevel=2)
        return self


def load_settings(config_dir: Path = CONFIG_DIR) -> Settings:
    """Read and validate all three config files."""
    def read(name):
        return yaml.safe_load((config_dir / name).read_text())

    params = read("parameters.yaml")
    return Settings(
        contracts=read("contracts.yaml"),
        accounts=read("accounts.yaml")["accounts"],
        sizing=params["sizing"],
        volatility=params.get("volatility") or {},
    )
