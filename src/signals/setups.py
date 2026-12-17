"""5m setups from sweeps (Phase 4.3) and confluence scoring (Phase 4.4).

Flow per sweep: 5m break against the sweep within confirm_bars -> retrace entry
(FVG edge, else 50% of leg) -> stop beyond sweep wick -> target 2R-4R at opposite
liquidity -> limit fill within fill_bars -> confluence score.
Longs reuse the short logic on a price-mirrored copy of the data.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from src.signals.liquidity import ET, find_sweeps, liquidity_levels
from src.signals.params import MAX_SCORE, SignalParams
from src.signals.structure import bias_at, market_structure

LEVEL_PRIORITY = {"PDH": 0, "PDL": 0, "london_high": 1, "london_low": 1, "asia_high": 2, "asia_low": 2}
TF_LEN = {"1h": pd.Timedelta(hours=1), "4h": pd.Timedelta(hours=4), "1d": pd.Timedelta(days=1)}
PRICE_COLS = ["entry", "stop", "target"]
SETUP_COLS = ["direction", "levels", "trading_day", "sweep_time", "confirm_time", "entry", "stop",
              "target", "stop_points", "r_multiple", "target_source", "status", "fill_time",
              "bias_pts", "session_pts", "vol_surge", "fvg", "ifvg", "ob", "score", "take",
              "confluence_scale"]


def to_4h(df1h: pd.DataFrame) -> pd.DataFrame:
    """4h bars from 1h, aligned to the 18:00 ET session open."""
    agg = {"open": "first", "high": "max", "low": "min", "close": "last"}
    if "volume" in df1h:
        agg["volume"] = "sum"
    et = df1h.tz_convert(ET)
    out = et.resample("4h", origin=pd.Timestamp("2026-01-01 18:00", tz=ET)).agg(agg)
    return out.dropna(subset=["open"]).tz_convert("UTC")


def _mirror(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    out["high"], out["low"] = -df["low"], -df["high"]
    out["open"], out["close"] = -df["open"], -df["close"]
    return out


def _tick(x: float, tick: float) -> float:
    return round(round(x / tick) * tick, 6)


def _session_points(ts: pd.Timestamp, p: SignalParams) -> float:
    t = ts.tz_convert(ET).time()
    if p.prime_session[0] <= t < p.prime_session[1]:
        return 1.0
    return 0.5 if any(a <= t < b for a, b in p.secondary_sessions) else 0.0


def _pick_target(d, targets, day, t_confirm, entry, risk, p, tick):
    """Nearest untouched opposite level giving >= min_r; cap at max_r; else fixed min_r."""
    keep = []
    for lv in targets[targets.trading_day == day].itertuples(index=False):
        start = pd.Timestamp(lv.active_from).tz_convert(d.index.tz)
        end = pd.Timestamp(lv.expires).tz_convert(d.index.tz)
        if not (start <= t_confirm < end) or lv.price >= entry:
            continue
        seen = d["low"].loc[start:t_confirm]
        if seen.empty or seen.min() > lv.price:
            keep.append(lv.price)
    for price in sorted(keep, reverse=True):
        r = (entry - price) / risk
        if r >= p.min_r:
            return (_tick(entry - p.max_r * risk, tick), "cap") if r > p.max_r else (price, "liquidity")
    return _tick(entry - p.min_r * risk, tick), "fixed"


def _short_setups(d: pd.DataFrame, sweeps: pd.DataFrame, targets: pd.DataFrame,
                  p: SignalParams, tick: float) -> list[dict]:
    if sweeps.empty:
        return []
    hi, lo, op, cl = (d[c].to_numpy() for c in ("high", "low", "open", "close"))
    vol = d["volume"].to_numpy(dtype=float) if "volume" in d else None
    idx = d.index
    ev = market_structure(d, p.swing_n["5m"], p.break_on).events
    down = np.sort(idx.get_indexer(ev.loc[ev.direction == "down", "time"]))
    rows = []
    for s in sweeps.itertuples(index=False):
        w, sb = idx.get_loc(s.wick_time), idx.get_loc(s.sweep_time)
        later = down[(down > sb) & (down <= sb + p.confirm_bars)]
        if len(later) == 0:
            continue                                       # no confirmation in time
        c = int(later[0])
        if hi[sb + 1:c + 1].max(initial=-np.inf) > s.extreme:
            continue                                       # wick failed before confirmation
        if idx[c].tz_convert(ET).time() >= p.entry_cutoff:
            continue

        fvg = None
        for k in range(c, w + 1, -1):                      # most recent gap in the leg
            if lo[k - 2] > hi[k]:
                fvg = (hi[k], lo[k - 2])
                break
        if fvg:
            raw = {"near": fvg[0], "mid": (fvg[0] + fvg[1]) / 2, "far": fvg[1]}[p.fvg_entry]
        else:
            leg_low = lo[w:c + 1].min()
            raw = leg_low + 0.5 * (s.extreme - leg_low)
        entry = _tick(raw, tick)
        stop = _tick(s.extreme + p.stop_buffer_ticks * tick, tick)
        risk = stop - entry
        if risk <= 0:
            continue
        target, source = _pick_target(d, targets, s.trading_day, idx[c], entry, risk, p, tick)

        status, fill_time = "no_fill", None
        for j in range(c + 1, min(c + 1 + p.fill_bars, len(d))):
            if idx[j].tz_convert(ET).time() >= p.entry_cutoff:
                status = "cutoff"
                break
            if hi[j] >= entry:
                status, fill_time = "filled", idx[j]
                break
            if lo[j] <= target:
                status = "target_first"
                break

        if status == "no_fill" and c + p.fill_bars >= len(d):
            status = "pending"          # fill window still open

        ob = False
        for k in range(w, max(-1, w - p.ob_lookback - 1), -1):    # last up-close candle
            if cl[k] > op[k]:
                ob = bool(lo[k] <= entry <= hi[k])
                break
        ifvg = False
        if fvg is None:
            for k in range(max(2, w - p.ifvg_lookback), w):          # earlier bullish gap, closed through
                bottom, top = hi[k - 2], lo[k]
                if bottom < top and (cl[k + 1:w + 1] < bottom).any() and bottom <= entry <= top:
                    ifvg = True
                    break
        vol_surge = False
        if vol is not None:
            pre = vol[max(0, w - p.volume_lookback):w]
            vol_surge = bool(len(pre) >= 5 and vol[w:c + 1].mean() > p.volume_mult * pre.mean())

        rows.append(dict(level_name=s.level_name, trading_day=s.trading_day, sweep_time=s.sweep_time,
                         confirm_time=idx[c], entry=entry, stop=stop, target=target,
                         stop_points=round(risk, 6), r_multiple=round((entry - target) / risk, 2),
                         target_source=source, status=status, fill_time=fill_time,
                         fvg=fvg is not None, ifvg=ifvg, ob=ob, vol_surge=vol_surge))
    return rows


def build_setups(df5: pd.DataFrame, htf: dict[str, pd.DataFrame], p: SignalParams,
                 tick_size: float = 0.25) -> pd.DataFrame:
    levels = liquidity_levels(df5)
    sweeps = find_sweeps(df5, levels, tick_size, p.sweep_min_ticks, p.sweep_extra_bars)

    rows = [dict(r, direction="short") for r in
            _short_setups(df5, sweeps[sweeps.direction == "short"], levels[levels.side == "low"], p, tick_size)]
    long_sweeps = sweeps[sweeps.direction == "long"].assign(
        extreme=lambda x: -x["extreme"], level=lambda x: -x["level"])
    long_targets = levels[levels.side == "high"].assign(price=lambda x: -x["price"])
    for r in _short_setups(_mirror(df5), long_sweeps, long_targets, p, tick_size):
        r.update({col: -r[col] for col in PRICE_COLS})
        rows.append(dict(r, direction="long"))
    if not rows:
        return pd.DataFrame(columns=SETUP_COLS)

    df = pd.DataFrame(rows)
    df["prio"] = df["level_name"].map(LEVEL_PRIORITY).fillna(9)
    df = df.sort_values(["confirm_time", "direction", "prio"])
    names = df.groupby(["direction", "confirm_time"])["level_name"].agg("+".join)
    df = df.drop_duplicates(["direction", "confirm_time"]).set_index(["direction", "confirm_time"])
    df["levels"] = names
    df = df.reset_index()

    structs = {tf: market_structure(f, p.swing_n.get(tf, 2), p.break_on) for tf, f in htf.items()}

    def bias_points(r):
        want = "bearish" if r.direction == "short" else "bullish"
        return float(sum(bias_at(st, r.confirm_time - TF_LEN.get(tf, pd.Timedelta(0))) == want
                         for tf, st in structs.items()))

    df["bias_pts"] = [bias_points(r) for r in df.itertuples()]
    df["session_pts"] = [_session_points(t, p) for t in df["confirm_time"]]
    df["score"] = (df["bias_pts"] + df["session_pts"] + df["vol_surge"].astype(float)
                   + (df["fvg"] | df["ifvg"]).astype(float) + df["ob"].astype(float))
    df["take"] = df["score"] >= p.min_score
    df["confluence_scale"] = np.where(df["take"], np.maximum(p.min_scale, df["score"] / MAX_SCORE), 0.0)
    return df[SETUP_COLS].sort_values("confirm_time", ignore_index=True)
