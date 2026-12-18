"""Backtest every config on every account.

    python -m src.backtest.run                         15 configs x accounts, summary table
    python -m src.backtest.run --walk-forward --train 20 --test 5
Results: data/backtest/summary.csv, trades_<entry>.csv (baseline), daily_<account>.csv
"""
import argparse
from datetime import time
from pathlib import Path

import pandas as pd

from src.backtest.replay import (VARIANTS, daily_pnl, replay_account, summarize, trade_list,
                                 variant_settings, walk_forward)
from src.plan.trade_plan import vol_columns
from src.settings import load_settings
from src.signals.liquidity import ET
from src.signals.params import load_signal_params
from src.signals.setups import build_setups, to_4h
from src.volatility.data import load_continuous

OUT = Path(__file__).resolve().parents[2] / "data" / "backtest"
SHOW = ["config", "trades", "win_rate", "avg_r", "net_pnl", "profit_factor", "max_dd",
        "dll_hits", "mll_breaches", "skipped"]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mini", default="ES")
    ap.add_argument("--micro", default="MES")
    ap.add_argument("--entries", default="near,mid,far")
    ap.add_argument("--flat", default="15:55", help="flatten time ET, HH:MM")
    ap.add_argument("--walk-forward", action="store_true")
    ap.add_argument("--train", type=int, default=20, help="walk-forward training days")
    ap.add_argument("--test", type=int, default=5, help="walk-forward test days")
    ap.add_argument("--wf-account", help="account for walk-forward (default: first)")
    a = ap.parse_args()

    s, base_p = load_settings(), load_signal_params()
    flat = time(*map(int, a.flat.split(":")))
    tick = s.contracts[a.mini].tick_size
    h1 = load_continuous(a.mini, "1h")
    frames = {"5m": load_continuous(a.mini, "5m"), "1h": h1, "4h": to_4h(h1), "1d": load_continuous(a.mini, "1d")}
    df5, htf = frames["5m"], {tf: frames[tf] for tf in ("1h", "4h", "1d")}
    vcols = vol_columns({tf: frames[tf] for tf in s.volatility.regime_timeframes}, s.volatility)
    days = sorted(set((df5.index.tz_convert(ET) + pd.Timedelta(hours=6)).date))
    wf_account = a.wf_account or s.accounts[0].name
    OUT.mkdir(parents=True, exist_ok=True)

    print(f"5m data {days[0]} to {days[-1]}: {len(days)} trading days "
          f"(small sample - treat results as directional)\n")

    summary, daily = [], {}
    for entry in a.entries.split(","):
        setups = build_setups(df5, htf, base_p.model_copy(update={"fvg_entry": entry}), tick)
        for v in VARIANTS:
            vs = variant_settings(s, v)
            trades = trade_list(setups, df5, vs, v, vcols, flat, tick)
            label = f"{entry}/{v.name}"
            if v.name == "baseline":
                trades.to_csv(OUT / f"trades_{entry}.csv", index=False)
            for acct in s.accounts:
                rows = replay_account(trades, acct, vs, a.mini, a.micro, use_confluence=v.vol_scaled)
                summary.append({"config": label, "account": acct.name, **summarize(rows)})
                if acct.name == wf_account:
                    daily[label] = daily_pnl(rows, days)
        print(f"  {entry}: {int(setups['take'].sum()) if not setups.empty else 0} taken setups, "
              f"{len(trade_list(setups, df5, s, VARIANTS[0], None, flat, tick))} baseline trades")

    table = pd.DataFrame(summary)
    table.to_csv(OUT / "summary.csv", index=False)
    pd.DataFrame(daily).to_csv(OUT / f"daily_{wf_account}.csv")
    with pd.option_context("display.width", 220, "display.max_rows", 200):
        for name, grp in table.groupby("account", sort=False):
            print(f"\n=== {name} ===")
            print(grp[SHOW].to_string(index=False))

    if a.walk_forward:
        base_label = f"{base_p.fvg_entry}/baseline"
        folds = walk_forward(pd.DataFrame(daily), a.train, a.test, base_label)
        print(f"\n=== walk-forward on {wf_account} (train {a.train}d, test {a.test}d) ===")
        if folds.empty:
            print("not enough trading days for one fold; lower --train/--test")
        else:
            print(folds.to_string(index=False))
            print(f"\nout-of-sample total: chosen {folds.oos_pnl.sum():.2f} vs "
                  f"{base_label} {folds.baseline_pnl.sum():.2f}")
    print(f"\nsaved to {OUT}")


if __name__ == "__main__":
    main()
