"""Signal parameters (Phase 4). Override any field under a `signals:` section in parameters.yaml."""
from __future__ import annotations

from datetime import time
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, model_validator

from src.settings import CONFIG_DIR

MAX_SCORE = 7.0


class SignalParams(BaseModel):
    swing_n: dict[str, int] = Field(default_factory=lambda: {"5m": 3, "1h": 2, "4h": 2, "1d": 2})
    break_on: Literal["close", "wick"] = "close"
    sweep_min_ticks: int = Field(default=1, ge=1)
    sweep_extra_bars: int = Field(default=1, ge=0)       # close back inside on this bar or the next
    confirm_bars: int = Field(default=12, gt=0)          # 5m bars after the sweep (60 min)
    fill_bars: int = Field(default=12, gt=0)             # 5m bars after confirmation (60 min)
    fvg_entry: Literal["near", "mid", "far"] = "near"
    stop_buffer_ticks: int = Field(default=1, ge=0)
    min_r: float = Field(default=2.0, gt=0)
    max_r: float = Field(default=4.0, gt=0)
    entry_cutoff: time = time(15, 30)                    # ET; check Topstep's close time
    volume_mult: float = Field(default=1.5, gt=0)
    volume_lookback: int = Field(default=20, gt=4)
    ob_lookback: int = Field(default=10, gt=0)
    ifvg_lookback: int = Field(default=50, gt=2)
    prime_session: tuple[time, time] = (time(9, 30), time(11, 0))
    secondary_sessions: list[tuple[time, time]] = Field(
        default_factory=lambda: [(time(11, 0), time(11, 30)), (time(2, 0), time(5, 0))])
    min_score: float = Field(default=4.0, ge=0, le=MAX_SCORE)
    min_scale: float = Field(default=0.5, gt=0, le=1)

    @model_validator(mode="after")
    def check_whole(self):
        if self.min_r > self.max_r:
            raise ValueError("min_r cannot exceed max_r")
        if "5m" not in self.swing_n:
            raise ValueError("swing_n needs a 5m entry")
        return self


def load_signal_params(config_dir: Path = CONFIG_DIR) -> SignalParams:
    data = yaml.safe_load((config_dir / "parameters.yaml").read_text()) or {}
    return SignalParams(**(data.get("signals") or {}))
