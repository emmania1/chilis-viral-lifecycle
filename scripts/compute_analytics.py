"""
Compute peak detection + decline analytics from the fetched CSVs.

Reads all data/*.csv and produces:
- data/analytics_peaks.csv         — peak/current/decline per metric
- data/analytics_platform_seq.csv  — inception dates per platform
- data/analytics_correlations.csv  — correlation of social metrics vs EAT returns
- data/analytics_summary.json      — consolidated JSON for the dashboard

A 'peak' is defined by a combination of:
  - rolling 4-week max (so we don't pick single-week spikes)
  - must be higher than the 2020-2022 baseline mean by 2+ standard deviations
'Inception' is the first week the metric crosses baseline + 1 std.
"""

import json
from pathlib import Path
from datetime import datetime
import pandas as pd
import numpy as np

DATA = Path(__file__).resolve().parent.parent / "data"
OUT  = DATA  # write analytics alongside raw data


def read_if_exists(path, **kwargs):
    p = DATA / path
    if p.exists() and p.stat().st_size > 0:
        try:
            return pd.read_csv(p, **kwargs)
        except Exception as e:
            print(f"  WARN reading {path}: {e}")
    return pd.DataFrame()


def detect_peak_and_inception(series, dates, baseline_end="2022-12-31", rolling_window=4,
                                min_signal=0.5):
    """
    series: numeric values
    dates:  parallel date strings (YYYY-MM-DD or YYYY-MM)
    min_signal: if max value is below this, treat as no-signal and return None

    Returns dict with baseline, inception, all-time peak, viral-era peak
    (post-2023 separately, for Google Trends where the "Chili's" term has
    historical non-viral peaks from promotions).
    """
    df = pd.DataFrame({"date": pd.to_datetime(dates), "v": pd.to_numeric(series, errors="coerce")})
    df = df.dropna().sort_values("date").reset_index(drop=True)
    if df.empty:
        return None

    max_val = float(df["v"].max())
    if max_val < min_signal:
        return {
            "status":      "no_signal",
            "max_value":   round(max_val, 2),
            "n_points":    len(df),
            "note":        f"series max {max_val:.2f} below threshold {min_signal}",
        }

    baseline = df[df["date"] <= pd.to_datetime(baseline_end)]["v"]
    if len(baseline) < 5:
        cut = max(5, int(0.2 * len(df)))
        baseline = df["v"].head(cut)

    bmean = float(baseline.mean())
    bstd  = float(baseline.std() or bmean * 0.2 or 1.0)

    df["rmax"] = df["v"].rolling(rolling_window, min_periods=1).mean()

    # Inception: first date where v > baseline + 1*std sustained 2 periods
    threshold_incept = bmean + bstd
    df["above_incept"] = df["v"] > threshold_incept
    df["above_sustained"] = df["above_incept"].rolling(2, min_periods=1).sum() >= 2
    incept_rows = df[df["above_sustained"] & (df["date"] > pd.to_datetime(baseline_end))]
    inception_date = incept_rows.iloc[0]["date"] if not incept_rows.empty else None

    # All-time peak
    peak_idx = int(df["rmax"].idxmax())
    peak_date = df.loc[peak_idx, "date"]
    peak_value = float(df.loc[peak_idx, "v"])

    # Viral-era peak (post 2023-06-01) — captures the cheese-pull era cleanly
    viral = df[df["date"] >= pd.to_datetime("2023-06-01")].copy()
    if not viral.empty:
        viral["rmax"] = viral["v"].rolling(rolling_window, min_periods=1).mean()
        viral_peak_idx = int(viral["rmax"].idxmax())
        viral_peak_date = viral.loc[viral_peak_idx, "date"]
        viral_peak_value = float(viral.loc[viral_peak_idx, "v"])
    else:
        viral_peak_date = None
        viral_peak_value = None

    cur = df.iloc[-1]
    cur_value = float(cur["v"])
    cur_date  = cur["date"]
    weeks_since_peak = int((cur_date - peak_date).days / 7)
    weeks_since_viral_peak = int((cur_date - viral_peak_date).days / 7) if viral_peak_date is not None else None

    pct_decline = (cur_value / peak_value - 1) * 100 if peak_value else 0.0
    pct_decline_viral = ((cur_value / viral_peak_value - 1) * 100) if viral_peak_value else 0.0

    # Trend: slope of last 8 periods vs baseline std
    recent = df.tail(8)
    if len(recent) >= 4:
        x = np.arange(len(recent))
        y = recent["v"].values
        slope, _ = np.polyfit(x, y, 1)
        trend = "rising" if slope > (bstd * 0.1) else ("falling" if slope < -(bstd * 0.1) else "flat")
    else:
        trend = "unknown"

    return {
        "status":        "signal",
        "baseline_mean": round(bmean, 2),
        "baseline_std":  round(bstd, 2),
        "inception_date": inception_date.strftime("%Y-%m-%d") if inception_date is not None else None,
        "peak_date":     peak_date.strftime("%Y-%m-%d"),
        "peak_value":    round(peak_value, 2),
        "viral_peak_date":  viral_peak_date.strftime("%Y-%m-%d") if viral_peak_date is not None else None,
        "viral_peak_value": round(viral_peak_value, 2) if viral_peak_value is not None else None,
        "current_value": round(cur_value, 2),
        "current_date":  cur_date.strftime("%Y-%m-%d"),
        "pct_decline_from_peak":       round(pct_decline, 2),
        "pct_decline_from_viral_peak": round(pct_decline_viral, 2),
        "weeks_since_peak": weeks_since_peak,
        "weeks_since_viral_peak": weeks_since_viral_peak,
        "trend_direction": trend,
    }


def analyze_google_trends():
    df = read_if_exists("gtrends_chilis_weekly.csv")
    if df.empty:
        print("  no gtrends weekly data")
        return {}

    results = {}
    for term in df["term"].unique():
        sub = df[df["term"] == term].copy()
        res = detect_peak_and_inception(sub["value"], sub["date"], rolling_window=4)
        if res:
            results[f"gtrends:{term}"] = res
    return results


def analyze_reddit():
    df = read_if_exists("reddit_chilis_monthly_unique.csv")
    if df.empty:
        return {}
    df["date"] = df["month"] + "-15"  # mid-month
    res = detect_peak_and_inception(df["unique_posts"], df["date"], rolling_window=2)
    out = {"reddit:monthly_posts": res} if res else {}
    if res and "avg_sentiment" in df.columns:
        sent_res = detect_peak_and_inception(df["avg_sentiment"].fillna(0), df["date"], rolling_window=2)
        if sent_res:
            out["reddit:avg_sentiment"] = sent_res
    return out


def analyze_youtube():
    df = read_if_exists("youtube_chilis_cumulative.csv")
    if df.empty:
        return {}
    df["date"] = df["month"] + "-15"
    out = {}
    for col in ["month_uploads", "month_views"]:
        if col in df.columns:
            res = detect_peak_and_inception(df[col], df["date"], rolling_window=2)
            if res:
                out[f"youtube:{col}"] = res
    return out


def analyze_stock():
    df = read_if_exists("eat_weekly.csv")
    if df.empty:
        return {}
    res = detect_peak_and_inception(df["close"], df["week_end"], rolling_window=4)
    return {"stock:eat_close": res} if res else {}


def compute_correlations():
    """Month-level correlation: social metrics vs EAT monthly return."""
    eat = read_if_exists("eat_monthly.csv")
    if eat.empty:
        return {}
    eat = eat[["month", "month_end_close", "pct_change_mo"]].copy()

    corrs = {}

    # Google Trends monthly per term
    gt = read_if_exists("gtrends_chilis_monthly.csv")
    if not gt.empty:
        gt["month"] = pd.to_datetime(gt["date"]).dt.strftime("%Y-%m")
        for term in gt["term"].unique():
            sub = gt[gt["term"] == term].groupby("month")["value"].mean().reset_index()
            merged = pd.merge(sub, eat, on="month", how="inner")
            if len(merged) >= 12:
                try:
                    c = merged["value"].corr(merged["month_end_close"])
                    corrs[f"gtrends:{term}"] = {"level_corr_vs_price": round(c, 3), "n": len(merged)}
                except Exception:
                    pass

    # Reddit monthly
    rd = read_if_exists("reddit_chilis_monthly_unique.csv")
    if not rd.empty:
        merged = pd.merge(rd, eat, on="month", how="inner")
        if len(merged) >= 12:
            c = merged["unique_posts"].corr(merged["month_end_close"])
            corrs["reddit:monthly_posts"] = {"level_corr_vs_price": round(c, 3), "n": len(merged)}

    # YouTube monthly
    yt = read_if_exists("youtube_chilis_cumulative.csv")
    if not yt.empty:
        merged = pd.merge(yt[["month", "month_uploads", "month_views"]], eat, on="month", how="inner")
        if len(merged) >= 12:
            c = merged["month_uploads"].corr(merged["month_end_close"])
            corrs["youtube:month_uploads"] = {"level_corr_vs_price": round(c, 3), "n": len(merged)}
            c = merged["month_views"].corr(merged["month_end_close"])
            corrs["youtube:month_views"] = {"level_corr_vs_price": round(c, 3), "n": len(merged)}

    return corrs


def compute_platform_sequence(peaks):
    """Rank platforms by inception date — who started the trend vs who amplified."""
    rows = []
    for k, v in peaks.items():
        if v and v.get("inception_date"):
            rows.append({
                "metric":         k,
                "inception_date": v["inception_date"],
                "peak_date":      v["peak_date"],
                "peak_value":     v["peak_value"],
                "pct_decline_from_peak": v["pct_decline_from_peak"],
            })
    if not rows:
        return pd.DataFrame()
    return pd.DataFrame(rows).sort_values("inception_date")


def main():
    print("Computing analytics...")
    peaks = {}
    peaks.update(analyze_google_trends())
    peaks.update(analyze_reddit())
    peaks.update(analyze_youtube())
    peaks.update(analyze_stock())

    # Drop no-signal metrics from output
    peaks = {k: v for k, v in peaks.items() if v and v.get("status") == "signal"}

    # Write peaks
    if peaks:
        rows = []
        for k, v in peaks.items():
            row = {"metric": k}
            row.update(v)
            rows.append(row)
        pd.DataFrame(rows).to_csv(OUT / "analytics_peaks.csv", index=False)
        print(f"WROTE analytics_peaks.csv ({len(rows)} metrics)")

    # Platform sequence
    seq_df = compute_platform_sequence(peaks)
    if not seq_df.empty:
        seq_df.to_csv(OUT / "analytics_platform_seq.csv", index=False)
        print(f"WROTE analytics_platform_seq.csv ({len(seq_df)} rows)")

    # Correlations
    corrs = compute_correlations()
    if corrs:
        rows = [{"metric": k, **v} for k, v in corrs.items()]
        pd.DataFrame(rows).to_csv(OUT / "analytics_correlations.csv", index=False)
        print(f"WROTE analytics_correlations.csv ({len(rows)} rows)")

    # Consolidated JSON for dashboard
    summary = {
        "generated_at": datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC"),
        "peaks": peaks,
        "correlations": corrs,
        "platform_sequence": seq_df.to_dict(orient="records") if not seq_df.empty else [],
    }
    with open(OUT / "analytics_summary.json", "w") as f:
        json.dump(summary, f, indent=2, default=str)
    print(f"WROTE analytics_summary.json")

    # Print punchline
    print("\n" + "=" * 60)
    print("KEY FINDINGS:")
    print("=" * 60)
    for metric, v in sorted(peaks.items(), key=lambda kv: kv[1].get("viral_peak_date") or kv[1].get("peak_date") or ""):
        if not v or v.get("status") != "signal":
            continue
        print(f"\n  {metric}")
        print(f"    Inception:     {v.get('inception_date') or '—'}")
        print(f"    All-time peak: {v.get('peak_date')}  (value {v.get('peak_value')})")
        if v.get("viral_peak_date") and v.get("viral_peak_date") != v.get("peak_date"):
            print(f"    Viral peak:    {v.get('viral_peak_date')}  (value {v.get('viral_peak_value')})")
        print(f"    Current:       {v.get('current_date')} (value {v.get('current_value')})")
        print(f"    Decline:       {v.get('pct_decline_from_peak')}% from all-time, {v.get('pct_decline_from_viral_peak')}% from viral peak")
        print(f"    Trend now:     {v.get('trend_direction')}")
        print(f"    Wks since peak: {v.get('weeks_since_peak')} (viral: {v.get('weeks_since_viral_peak')})")

    if not seq_df.empty:
        print("\n  PLATFORM SEQUENCE (inception order — who started the trend):")
        for _, r in seq_df.iterrows():
            print(f"    {r['inception_date']}  {r['metric']}  → peak {r['peak_date']}")


if __name__ == "__main__":
    main()
