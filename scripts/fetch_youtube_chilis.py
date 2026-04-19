"""
YouTube Data API fetcher for Chili's viral-trend videos.

Strategy for historical coverage (YouTube search caps at 500 results per query):
- Split each keyword query into yearly windows (publishedAfter / publishedBefore)
- For each window, paginate up to 3 pages (150 results) with relevance order,
  then re-run with date order to catch videos search missed
- Dedup video IDs across keywords
- Batch-fetch statistics (views, likes, comment count, duration) via videos.list

Quota math:
- search.list = 100 units per call
- videos.list = 1 unit per call (returns up to 50)
- 5 keywords × 7 years × 2 orders × ~2 pages avg ≈ 140 search calls = 14,000 units
  → This EXCEEDS the 10k daily quota, so we limit to 1 order + top years.
- Actual plan: 5 keywords × 7 years × 1 page = 35 search calls = 3,500 units
  Plus 2 pages for 2023-2025 (peak viral period) = +1000 units
  Plus stats = ~50 units
  Total ≈ 4,600 units — fits

Outputs:
- data/youtube_chilis_videos.csv       — all matched videos with stats
- data/youtube_chilis_monthly.csv      — monthly upload counts + views by keyword
- data/youtube_chilis_cumulative.csv   — cumulative total views over time
- data/youtube_chilis_top_videos.csv   — top 50 by views
- data/youtube_chilis_creators.csv     — top channels by views (flags Keith Lee etc.)
"""

import os
import time
import re
from pathlib import Path
from datetime import datetime, timezone
import requests
import pandas as pd

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent.parent / ".env", override=True)
except ImportError:
    pass

API_KEY = os.getenv("YOUTUBE_API_KEY")
if not API_KEY:
    raise SystemExit("Missing YOUTUBE_API_KEY — set it in .env")

OUTDIR = Path(__file__).resolve().parent.parent / "data"
OUTDIR.mkdir(exist_ok=True)

KEYWORDS = [
    "Chili's cheese pull",
    "Chili's Triple Dipper",
    "Chili's mukbang",
    "Chili's review",
    "Chili's TikTok",
]

# Per-year windows.  Boost peak-viral years with 2 pages.
YEARS = list(range(2020, 2027))
HIGH_COVERAGE_YEARS = {2023, 2024, 2025}  # 2 pages instead of 1
PAGES_LOW  = 1
PAGES_HIGH = 3

SEARCH_URL = "https://www.googleapis.com/youtube/v3/search"
VIDEOS_URL = "https://www.googleapis.com/youtube/v3/videos"

# Known high-signal creators — flag their videos in the output
NOTABLE_CREATORS = {
    "keith lee": "Keith Lee",
    "keithlee125": "Keith Lee",
    "the food review": "The Food Review",
    "beryl shereshewsky": "Beryl",
    "beast reacts": "MrBeast adjacent",
    "nick digiovanni": "Nick DiGiovanni",
    "zach choi": "Zach Choi ASMR",
    "stephanie soo": "Stephanie Soo",
    "nikocado avocado": "Nikocado Avocado",
    "hungry fam": "Hungry Fam",
    "joshua weissman": "Joshua Weissman",
    "eater": "Eater",
    "mythical kitchen": "Mythical Kitchen",
}


def iso_duration_to_seconds(iso):
    """Parse PT1H2M30S format to total seconds. Shorts are <=60s."""
    if not iso:
        return 0
    m = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", iso)
    if not m:
        return 0
    h, mi, s = (int(x) if x else 0 for x in m.groups())
    return h * 3600 + mi * 60 + s


def search_window(query, year, max_pages):
    """Return list of videoIds for query within [year-01-01, year+1-01-01)."""
    after  = f"{year}-01-01T00:00:00Z"
    before = f"{year+1}-01-01T00:00:00Z"

    page_token = None
    ids = []
    for page in range(max_pages):
        params = {
            "part":       "id",
            "q":          query,
            "type":       "video",
            "order":      "relevance",
            "publishedAfter":  after,
            "publishedBefore": before,
            "maxResults": 50,
            "key":        API_KEY,
        }
        if page_token:
            params["pageToken"] = page_token
        try:
            r = requests.get(SEARCH_URL, params=params, timeout=30)
            if r.status_code == 403:
                print(f"    QUOTA ERROR: {r.text[:200]}")
                return ids, True  # quota exhausted
            r.raise_for_status()
            data = r.json()
        except Exception as e:
            print(f"    search error {query} {year} p{page}: {e}")
            return ids, False

        items = data.get("items", [])
        for it in items:
            vid = it.get("id", {}).get("videoId")
            if vid:
                ids.append(vid)
        page_token = data.get("nextPageToken")
        if not page_token:
            break
    return ids, False


def fetch_video_stats(video_ids):
    """videos.list in batches of 50 — returns dict keyed by videoId."""
    out = {}
    for i in range(0, len(video_ids), 50):
        batch = video_ids[i:i+50]
        params = {
            "part": "snippet,statistics,contentDetails",
            "id":   ",".join(batch),
            "key":  API_KEY,
        }
        try:
            r = requests.get(VIDEOS_URL, params=params, timeout=30)
            r.raise_for_status()
            items = r.json().get("items", [])
        except Exception as e:
            print(f"  stats batch {i//50} error: {e}")
            continue

        for it in items:
            vid = it["id"]
            sn  = it.get("snippet", {})
            st  = it.get("statistics", {})
            cd  = it.get("contentDetails", {})
            out[vid] = {
                "video_id":    vid,
                "title":       sn.get("title", ""),
                "channel":     sn.get("channelTitle", ""),
                "channel_id":  sn.get("channelId", ""),
                "published":   sn.get("publishedAt", ""),
                "description": (sn.get("description") or "")[:500],
                "views":       int(st.get("viewCount", 0) or 0),
                "likes":       int(st.get("likeCount", 0) or 0),
                "comments":    int(st.get("commentCount", 0) or 0),
                "duration_sec": iso_duration_to_seconds(cd.get("duration")),
            }
    return out


def classify_creator(channel_name):
    n = (channel_name or "").lower()
    for key, label in NOTABLE_CREATORS.items():
        if key in n:
            return label
    return ""


def main():
    print(f"Fetching YouTube videos for {len(KEYWORDS)} keywords × {len(YEARS)} years")

    # (video_id, keyword) pairs so we know which queries surfaced each video
    discovered = {}  # vid -> set of keywords

    quota_hit = False
    for kw in KEYWORDS:
        if quota_hit:
            break
        print(f"\n=== {kw} ===")
        for yr in YEARS:
            if quota_hit:
                break
            pages = PAGES_HIGH if yr in HIGH_COVERAGE_YEARS else PAGES_LOW
            ids, quota_hit = search_window(kw, yr, pages)
            print(f"  {yr}: {len(ids)} ids ({pages}p)")
            for vid in ids:
                discovered.setdefault(vid, set()).add(kw)
            time.sleep(0.2)

    if not discovered:
        print("No videos found")
        return

    print(f"\nTotal unique video IDs: {len(discovered)}")
    print("Fetching stats...")
    stats = fetch_video_stats(list(discovered.keys()))
    print(f"Got stats for {len(stats)} videos")

    rows = []
    for vid, d in stats.items():
        d["matched_keywords"] = "|".join(sorted(discovered.get(vid, [])))
        d["notable_creator"]  = classify_creator(d["channel"])
        d["is_short"]         = d["duration_sec"] <= 60
        # Filter out videos whose title+description clearly isn't about Chili's restaurant
        text = f"{d['title']} {d['description']}".lower()
        if "chili's" not in text and "chilis" not in text and "triple dipper" not in text:
            # still keep if matched on a strong query like "Chili's TikTok"
            d["is_chilis_related"] = False
        else:
            d["is_chilis_related"] = True
        rows.append(d)

    df = pd.DataFrame(rows)
    df["date"]  = pd.to_datetime(df["published"]).dt.date.astype(str)
    df["month"] = pd.to_datetime(df["published"]).dt.strftime("%Y-%m")

    # Save raw
    df.to_csv(OUTDIR / "youtube_chilis_videos.csv", index=False)
    print(f"WROTE {OUTDIR / 'youtube_chilis_videos.csv'} ({len(df)} rows)")

    # Filter to Chili's-related for aggregates
    rel = df[df["is_chilis_related"]].copy()
    print(f"Chili's-related: {len(rel)}")

    # Monthly uploads + views by keyword
    rows_long = []
    for _, r in rel.iterrows():
        for k in r["matched_keywords"].split("|"):
            if k:
                rows_long.append({
                    "month": r["month"],
                    "keyword": k,
                    "video_id": r["video_id"],
                    "views": r["views"],
                    "likes": r["likes"],
                    "comments": r["comments"],
                })
    long_df = pd.DataFrame(rows_long)
    if not long_df.empty:
        monthly = long_df.groupby(["month", "keyword"]).agg(
            uploads=("video_id", "nunique"),
            total_views=("views", "sum"),
            total_likes=("likes", "sum"),
            total_comments=("comments", "sum"),
        ).reset_index()
        monthly.to_csv(OUTDIR / "youtube_chilis_monthly.csv", index=False)
        print(f"WROTE {OUTDIR / 'youtube_chilis_monthly.csv'}")

    # Cumulative views over time (all videos, not per-keyword)
    rel_sorted = rel.sort_values("date")
    rel_sorted["cum_videos"] = range(1, len(rel_sorted) + 1)
    rel_sorted["cum_views"] = rel_sorted["views"].cumsum()
    cum_monthly = rel_sorted.groupby("month").agg(
        cum_videos=("cum_videos", "max"),
        cum_views=("cum_views", "max"),
        month_uploads=("video_id", "nunique"),
        month_views=("views", "sum"),
    ).reset_index()
    cum_monthly["view_velocity"] = (cum_monthly["month_views"] / cum_monthly["month_uploads"].replace(0, 1)).round(0)
    cum_monthly.to_csv(OUTDIR / "youtube_chilis_cumulative.csv", index=False)
    print(f"WROTE {OUTDIR / 'youtube_chilis_cumulative.csv'}")

    # Top videos
    top = rel.sort_values("views", ascending=False).head(50)[
        ["date", "title", "channel", "notable_creator", "views", "likes", "comments", "is_short", "video_id"]
    ]
    top["url"] = "https://youtube.com/watch?v=" + top["video_id"]
    top.to_csv(OUTDIR / "youtube_chilis_top_videos.csv", index=False)
    print(f"WROTE {OUTDIR / 'youtube_chilis_top_videos.csv'}")

    # Top creators
    creator_agg = rel.groupby(["channel", "channel_id"]).agg(
        videos=("video_id", "nunique"),
        total_views=("views", "sum"),
        total_likes=("likes", "sum"),
        first_upload=("date", "min"),
        last_upload=("date", "max"),
    ).reset_index().sort_values("total_views", ascending=False).head(50)
    creator_agg["notable_creator"] = creator_agg["channel"].apply(classify_creator)
    creator_agg.to_csv(OUTDIR / "youtube_chilis_creators.csv", index=False)
    print(f"WROTE {OUTDIR / 'youtube_chilis_creators.csv'}")

    # Summary
    print(f"\nSUMMARY:")
    print(f"  Videos collected: {len(rel)}")
    print(f"  Total views across all: {rel['views'].sum():,}")
    print(f"  Date range: {rel['date'].min()} → {rel['date'].max()}")
    if not cum_monthly.empty:
        peak_m = cum_monthly.loc[cum_monthly['month_uploads'].idxmax()]
        print(f"  Peak upload month: {peak_m['month']} ({int(peak_m['month_uploads'])} videos, {int(peak_m['month_views']):,} views)")
    notable_found = rel[rel["notable_creator"] != ""]
    if not notable_found.empty:
        print(f"  Notable creator videos found:")
        for label, grp in notable_found.groupby("notable_creator"):
            print(f"    {label}: {len(grp)} videos, {grp['views'].sum():,} views, first on {grp['date'].min()}")


if __name__ == "__main__":
    main()
