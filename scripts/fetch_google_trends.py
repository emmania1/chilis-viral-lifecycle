"""
Google Trends fetcher for the Chili's / Brinker (EAT) cheese-pull viral trend.

Strategy for 6+ years of weekly data:
- pytrends returns WEEKLY granularity only for ranges <= 5 years.
- For 2020-01 → today (>6yr), a single query returns MONTHLY data.
- So we run three overlapping ~2.5yr queries and stitch them using the overlap
  period as a normalization anchor. All outputs are written in weekly granularity
  on a single 0-100 relative index keyed to the most recent window.

Also pulls peer restaurants (Applebee's, Olive Garden, Texas Roadhouse) in a
separate query batch with "Chili's" as the anchor term for cross-query normalization.

Outputs:
- data/gtrends_chilis_weekly.csv   (date, term, value)
- data/gtrends_peers_weekly.csv    (date, term, value)
- data/gtrends_chilis_monthly.csv  (date, term, value)  full-period monthly as backup
"""

import time
import sys
from pathlib import Path
import pandas as pd
from pytrends.request import TrendReq

OUTDIR = Path(__file__).resolve().parent.parent / "data"
OUTDIR.mkdir(exist_ok=True)

CHILIS_TERMS = [
    "Chili's",
    "Triple Dipper",
    "Chili's cheese pull",
    "mozzarella sticks Chili's",
    "Chili's TikTok",
]

PEER_TERMS = [
    "Chili's",        # anchor for normalization
    "Applebee's",
    "Olive Garden",
    "Texas Roadhouse",
]

# Three overlapping windows — each <5yr so pytrends gives weekly data
WEEKLY_WINDOWS = [
    ("2020-01-01", "2022-06-30"),   # 2.5yr
    ("2022-01-01", "2024-06-30"),   # 2.5yr — overlaps window 1 by 6mo
    ("2024-01-01", "2026-04-18"),   # 2.3yr — overlaps window 2 by 6mo
]

FULL_WINDOW = "2020-01-01 2026-04-18"  # monthly data for full period


def get_pytrends():
    # NOTE: pytrends 4.9.2 + urllib3 >= 1.26 breaks when retries= is passed
    # (pytrends uses the deprecated `method_whitelist` kwarg on Retry).
    # Skip built-in retries and handle retry loop manually in fetch_window.
    return TrendReq(hl="en-US", tz=360)


def fetch_window(pytrends, terms, timeframe, label):
    """Fetch a single pytrends window with retries."""
    print(f"  [{label}] fetching {terms} @ {timeframe}")
    for attempt in range(4):
        try:
            pytrends.build_payload(terms, cat=0, timeframe=timeframe, geo="US", gprop="")
            df = pytrends.interest_over_time()
            if df.empty:
                print(f"    empty result — attempt {attempt+1}")
            else:
                if "isPartial" in df.columns:
                    df = df.drop(columns=["isPartial"])
                df = df.reset_index().rename(columns={"date": "date"})
                return df
        except Exception as e:
            print(f"    error attempt {attempt+1}: {e}")
        time.sleep(15 * (attempt + 1))
    return pd.DataFrame()


def normalize_and_stitch(windows_data, terms):
    """
    windows_data: list of DataFrames, each with columns [date, term1, term2, ...]
    Stitches them together using overlap periods.
    Each window has its own 0-100 scale relative to the max value in that window.
    We normalize to the LAST window's scale (most recent = most interesting).
    """
    if not windows_data:
        return pd.DataFrame()

    # Reverse order: most recent first, since that's our reference scale
    anchor = windows_data[-1].copy()

    for i in range(len(windows_data) - 2, -1, -1):
        prev = windows_data[i].copy()
        # find overlap dates
        overlap_dates = set(prev["date"]) & set(anchor["date"])
        if not overlap_dates:
            print(f"    WARN: no overlap between window {i} and window {i+1}, using raw values")
            anchor = pd.concat([prev, anchor], ignore_index=True).drop_duplicates("date")
            continue

        # compute scale factor per-term using overlap mean
        scales = {}
        for t in terms:
            if t not in prev.columns or t not in anchor.columns:
                continue
            prev_overlap = prev[prev["date"].isin(overlap_dates)][t].astype(float).mean()
            anc_overlap  = anchor[anchor["date"].isin(overlap_dates)][t].astype(float).mean()
            if prev_overlap > 0:
                scales[t] = anc_overlap / prev_overlap
            else:
                scales[t] = 1.0

        # apply scale to previous window's values
        for t, s in scales.items():
            prev[t] = (prev[t].astype(float) * s).round(2)

        # drop overlapping dates from prev (keep anchor's values for the overlap)
        prev = prev[~prev["date"].isin(overlap_dates)]
        anchor = pd.concat([prev, anchor], ignore_index=True).sort_values("date")

    return anchor.drop_duplicates("date").sort_values("date")


def to_long(df, batch_label):
    if df.empty:
        return df
    long = df.melt(id_vars="date", var_name="term", value_name="value")
    long["batch"] = batch_label
    return long


def fetch_batch(terms, batch_label, out_path):
    pytrends = get_pytrends()
    windows = []

    # 1) weekly: three overlapping windows
    for start, end in WEEKLY_WINDOWS:
        tf = f"{start} {end}"
        df = fetch_window(pytrends, terms, tf, f"weekly:{start[:7]}")
        if not df.empty:
            windows.append(df)
        # Be polite — pytrends rate-limits aggressively
        time.sleep(8)

    if not windows:
        print(f"  [{batch_label}] NO weekly windows returned — check rate limits")
        return

    weekly = normalize_and_stitch(windows, terms)
    weekly_long = to_long(weekly, batch_label)
    weekly_long.to_csv(out_path, index=False)
    print(f"  [{batch_label}] WROTE weekly → {out_path} ({len(weekly_long)} rows)")

    # 2) monthly backup for full period
    time.sleep(8)
    monthly = fetch_window(pytrends, terms, FULL_WINDOW, "monthly:full")
    if not monthly.empty:
        monthly_long = to_long(monthly, batch_label)
        monthly_path = out_path.with_name(out_path.name.replace("_weekly", "_monthly"))
        monthly_long.to_csv(monthly_path, index=False)
        print(f"  [{batch_label}] WROTE monthly → {monthly_path} ({len(monthly_long)} rows)")


def main():
    print("Fetching Chili's search terms...")
    fetch_batch(CHILIS_TERMS, "chilis", OUTDIR / "gtrends_chilis_weekly.csv")

    print()
    print("Fetching peer restaurants...")
    fetch_batch(PEER_TERMS, "peers", OUTDIR / "gtrends_peers_weekly.csv")

    print()
    print("Done. Files in:", OUTDIR)


if __name__ == "__main__":
    main()
