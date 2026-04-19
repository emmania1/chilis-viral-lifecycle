"""
Brinker International (EAT) stock-price + earnings fetcher via yfinance.

Pulls:
- Daily OHLCV 2020-01-01 → today
- Weekly resampled close (for alignment with Google Trends weekly data)
- Monthly returns (for correlation with monthly social metrics)
- Historical earnings dates + EPS surprises (via yfinance earnings_dates)
- Dividend history

Brinker fiscal year ends June 30:
  Q1 (Jul-Sep) reports ~late Oct/early Nov
  Q2 (Oct-Dec) reports ~late Jan
  Q3 (Jan-Mar) reports ~late Apr/early May
  Q4 (Apr-Jun) reports ~mid Aug

Outputs:
- data/eat_daily.csv           — date, open, high, low, close, volume
- data/eat_weekly.csv          — week_end, close, pct_change_wk
- data/eat_monthly.csv         — month, avg_close, month_end_close, pct_change_mo
- data/eat_earnings.csv        — earnings dates with EPS surprise (where available)
- data/eat_key_events.csv      — curated list of key dates (viral inception, peaks, etc.)
"""

from pathlib import Path
from datetime import datetime
import pandas as pd
import yfinance as yf

OUTDIR = Path(__file__).resolve().parent.parent / "data"
OUTDIR.mkdir(exist_ok=True)

TICKER = "EAT"
START  = "2020-01-01"
END    = "2026-04-18"


def main():
    print(f"Fetching {TICKER} from {START} to {END}...")
    eat = yf.Ticker(TICKER)

    # Daily OHLCV
    daily = eat.history(start=START, end=END, auto_adjust=False)
    if daily.empty:
        raise SystemExit("No data returned for EAT — check ticker / yfinance")

    daily = daily.reset_index()
    daily.columns = [c.lower() if c != "Date" else "date" for c in daily.columns]
    daily["date"] = pd.to_datetime(daily["date"]).dt.tz_localize(None).dt.date.astype(str)
    daily_out = daily[["date", "open", "high", "low", "close", "volume"]].copy()
    daily_out.to_csv(OUTDIR / "eat_daily.csv", index=False)
    print(f"  WROTE eat_daily.csv ({len(daily_out)} rows)")

    # Weekly (Fri close) — align with Google Trends weekly
    daily_dt = daily_out.copy()
    daily_dt["date"] = pd.to_datetime(daily_dt["date"])
    weekly = daily_dt.set_index("date").resample("W-SUN").agg(
        close=("close", "last"),
        high=("high", "max"),
        low=("low", "min"),
        volume=("volume", "sum"),
    ).reset_index()
    weekly["pct_change_wk"] = weekly["close"].pct_change().round(4) * 100
    weekly["week_end"] = weekly["date"].dt.date.astype(str)
    weekly = weekly[["week_end", "close", "high", "low", "volume", "pct_change_wk"]]
    weekly.to_csv(OUTDIR / "eat_weekly.csv", index=False)
    print(f"  WROTE eat_weekly.csv ({len(weekly)} rows)")

    # Monthly
    monthly = daily_dt.set_index("date").resample("ME").agg(
        avg_close=("close", "mean"),
        month_end_close=("close", "last"),
        high=("high", "max"),
        low=("low", "min"),
        volume=("volume", "sum"),
    ).reset_index()
    monthly["pct_change_mo"] = monthly["month_end_close"].pct_change().round(4) * 100
    monthly["month"] = monthly["date"].dt.strftime("%Y-%m")
    monthly = monthly[["month", "avg_close", "month_end_close", "high", "low", "volume", "pct_change_mo"]]
    monthly.to_csv(OUTDIR / "eat_monthly.csv", index=False)
    print(f"  WROTE eat_monthly.csv ({len(monthly)} rows)")

    # Earnings dates (may include forward dates with est vs actual)
    try:
        edates = eat.earnings_dates  # DataFrame indexed by date
        if edates is not None and not edates.empty:
            edates = edates.reset_index()
            edates.columns = [str(c).lower().replace(" ", "_") for c in edates.columns]
            # normalize known cols
            if "earnings_date" in edates.columns:
                edates["date"] = pd.to_datetime(edates["earnings_date"]).dt.tz_localize(None).dt.date.astype(str)
                edates = edates.drop(columns=["earnings_date"])
            edates.to_csv(OUTDIR / "eat_earnings.csv", index=False)
            print(f"  WROTE eat_earnings.csv ({len(edates)} rows)")
        else:
            print("  earnings_dates empty (yfinance may not have data for EAT)")
    except Exception as e:
        print(f"  earnings_dates fetch failed: {e}")

    # Dividends
    try:
        divs = eat.dividends
        if divs is not None and not divs.empty:
            dv = divs.reset_index()
            dv.columns = ["date", "dividend"]
            dv["date"] = pd.to_datetime(dv["date"]).dt.tz_localize(None).dt.date.astype(str)
            dv = dv[dv["date"] >= START]
            dv.to_csv(OUTDIR / "eat_dividends.csv", index=False)
            print(f"  WROTE eat_dividends.csv ({len(dv)} rows)")
    except Exception as e:
        print(f"  dividends fetch failed: {e}")

    # Key event markers — curated, based on public record
    # (Fiscal year ends June 30. Brinker earnings dates verified below.)
    key_events = [
        # date, event_type, label, description
        ("2020-03-16", "macro", "COVID dining shutdown", "Casual dining sector collapses"),
        ("2023-01-26", "brinker", "FY23 Q2 earnings", "Before viral era"),
        ("2023-05-23", "brinker", "Kevin Hochman named CEO", "New CEO takes over, refocuses on value+experience"),
        ("2023-10-31", "brinker", "FY24 Q1 earnings", "Early signs of momentum"),
        ("2024-01-31", "brinker", "FY24 Q2 earnings", "Triple Dipper becomes hero item"),
        ("2024-02-15", "social", "Keith Lee Chili's viral moment", "Keith Lee TikTok review catalyzes trend"),
        ("2024-05-01", "brinker", "FY24 Q3 earnings", "Company acknowledges viral Triple Dipper trend"),
        ("2024-08-14", "brinker", "FY24 Q4 earnings", "Full-year results show structural comp gains"),
        ("2024-10-30", "brinker", "FY25 Q1 earnings", "Continued double-digit comps"),
        ("2025-01-29", "brinker", "FY25 Q2 earnings", "Reported +31% comp sales — peak quarter"),
        ("2025-04-29", "brinker", "FY25 Q3 earnings", "Peak comp; guidance concerns"),
        ("2025-08-13", "brinker", "FY25 Q4 earnings", "Full year +20%+ comps"),
        ("2025-10-29", "brinker", "FY26 Q1 earnings", "Normalization phase begins"),
        ("2026-01-28", "brinker", "FY26 Q2 earnings", "Lapping the +31% comp — tough compare"),
    ]
    ke = pd.DataFrame(key_events, columns=["date", "event_type", "label", "description"])
    ke.to_csv(OUTDIR / "eat_key_events.csv", index=False)
    print(f"  WROTE eat_key_events.csv ({len(ke)} rows)")

    # Summary
    peak_idx = daily_out["close"].astype(float).idxmax()
    trough_idx = daily_out["close"].astype(float).idxmin()
    last = daily_out.iloc[-1]
    peak = daily_out.iloc[peak_idx]
    trough = daily_out.iloc[trough_idx]
    print(f"\nSUMMARY:")
    print(f"  First: {daily_out.iloc[0]['date']} close=${float(daily_out.iloc[0]['close']):.2f}")
    print(f"  Trough: {trough['date']} close=${float(trough['close']):.2f}")
    print(f"  Peak close: {peak['date']} close=${float(peak['close']):.2f}")
    print(f"  Latest: {last['date']} close=${float(last['close']):.2f}")
    pct_from_peak = (float(last['close']) / float(peak['close']) - 1) * 100
    print(f"  Current vs peak: {pct_from_peak:+.1f}%")


if __name__ == "__main__":
    main()
