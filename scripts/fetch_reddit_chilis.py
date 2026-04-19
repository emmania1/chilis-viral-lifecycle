"""
Reddit historical fetcher for Chili's / Triple Dipper / cheese pull mentions.

Uses Arctic Shift (https://arctic-shift.photon-reddit.com) which archives
Reddit posts back to 2005. Unlike Reddit's own search API, Arctic Shift
returns ALL historical posts.

CRITICAL: Arctic Shift's `title=` / `selftext=` search params REQUIRE
scoping to a subreddit or author. You cannot search all of Reddit at once.

Strategy:
1. Loop over a curated list of food / viral / stock subreddits.
2. For each sub, search title matches for "Chili" (broad) and filter
   client-side for actual Chili's restaurant mentions.
3. r/Chilis is fetched ENTIRELY (no filter) — every post there is on-topic.
4. Dedup by post id across subreddits, aggregate to monthly.

Outputs:
- data/reddit_chilis_posts_raw.csv
- data/reddit_chilis_monthly.csv
- data/reddit_chilis_by_subreddit.csv
- data/reddit_chilis_top_posts.csv
- data/reddit_chilis_monthly_unique.csv
"""

import time
from pathlib import Path
from datetime import datetime, timezone
import requests
import pandas as pd

OUTDIR = Path(__file__).resolve().parent.parent / "data"
OUTDIR.mkdir(exist_ok=True)

BASE_URL   = "https://arctic-shift.photon-reddit.com/api/posts/search"
USER_AGENT = "brinker-demand-tracker"

START_TS = int(datetime(2020, 1, 1, tzinfo=timezone.utc).timestamp())

# Subreddits to search. Organized by signal strength.
# (subreddit, search_keyword_in_title, fetch_all_posts)
# When fetch_all_posts=True, no title filter — every post is on-topic
SUBREDDITS = [
    # Chili's-specific subs — fetch everything
    ("Chilis",         None,          True),
    # General food / restaurant subs
    ("food",           "chili",       False),
    ("FoodPorn",       "chili",       False),
    ("FastFood",       "chili",       False),
    ("Restaurants",    "chili",       False),
    ("mukbang",        "chili",       False),
    ("ChainFoodMains", "chili",       False),
    ("FastFoodHorrors","chili",       False),
    ("AmericanFood",   "chili",       False),
    ("eatsandwiches",  "chili",       False),
    ("cheese",         "chili",       False),
    # Viral / TikTok subs
    ("KeithLee",       "chili",       False),
    ("TikTok",         "chili",       False),
    ("tiktokgossip",   "chili",       False),
    ("tiktok_viralvideos", "chili",   False),
    ("videos",         "chili",       False),
    # Also try Triple Dipper as a distinct search
    ("food",           "triple dipper", False),
    ("FastFood",       "triple dipper", False),
    ("mukbang",        "triple dipper", False),
    ("KeithLee",       "triple dipper", False),
    # Stock/finance subs (for EAT discussion)
    ("stocks",         "chili",       False),
    ("wallstreetbets", "chili",       False),
    ("investing",      "chili",       False),
    ("stocks",         "brinker",     False),
    ("wallstreetbets", "brinker",     False),
    ("wallstreetbets", "EAT",         False),
    # Other general subs with food discussion
    ("unpopularopinion", "chili",     False),
    ("CasualConversation", "chili",   False),
    ("Deals",          "chili",       False),
]

# Simple sentiment lexicon
POSITIVE_WORDS = {
    "amazing", "awesome", "delicious", "love", "loved", "great", "best",
    "yum", "yummy", "tasty", "perfect", "incredible", "fire", "slaps",
    "bussin", "goated", "underrated", "bomb", "banger", "hit", "hits",
    "obsessed", "addicted", "recommend", "favorite", "10/10",
}
NEGATIVE_WORDS = {
    "terrible", "awful", "bad", "worst", "hate", "hated", "disgusting",
    "gross", "overrated", "disappointed", "disappointing", "mid", "trash",
    "garbage", "overpriced", "soggy", "cold", "raw", "burnt", "rude",
    "nasty", "dry", "bland", "stale", "skip", "avoid", "ruined",
}


def utc_month(ts):
    return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m")


def score_sentiment(text):
    if not text:
        return 0, 0, 0.0
    words = text.lower().split()
    pos = sum(1 for w in words if w.strip(".,!?\"'()[]") in POSITIVE_WORDS)
    neg = sum(1 for w in words if w.strip(".,!?\"'()[]") in NEGATIVE_WORDS)
    total = pos + neg
    score = (pos - neg) / total if total > 0 else 0.0
    return pos, neg, round(score, 3)


def post_matches_chilis(title, body, subreddit):
    """
    Filter out false positives.
    'chili' often means chili con carne / chili peppers, not Chili's restaurant.
    """
    if subreddit.lower() == "chilis":
        return True  # dedicated sub, always on-topic

    t = (title or "").lower()
    b = (body or "").lower()
    combined = t + " " + b

    # Definite matches
    if "chili's" in t or "chili's" in b:
        return True
    if " chilis " in f" {t} " or " chilis " in f" {b} ":
        return True
    if "triple dipper" in combined:
        return True
    # Context-based
    restaurant_context = {
        "molten lava cake", "presidente margarita", "3 for me",
        "chili's grill", "chilis grill", "brinker international",
        "eat stock", "$eat ", "ticker eat",
    }
    if any(ctx in combined for ctx in restaurant_context):
        return True
    # In food subs, "chili restaurant" or "at chili" is clearly on-topic
    if subreddit.lower() in {"food", "fastfood", "restaurants", "mukbang",
                              "chainfoodmains", "fastfoodhorrors"}:
        if " chili " in f" {t} " and ("restaurant" in combined or "meal" in combined
                                        or "order" in combined or "dinner" in combined
                                        or "lunch" in combined or "menu" in combined):
            return True
    return False


def fetch_subreddit(subreddit, keyword, fetch_all):
    """Paginate all matching posts in one subreddit."""
    rows = []
    cursor = START_TS
    page = 0
    consecutive_errors = 0

    while True:
        page += 1
        params = {
            "subreddit": subreddit,
            "limit":     100,
            "sort":      "asc",
            "after":     cursor,
        }
        if not fetch_all:
            params["title"] = keyword
        try:
            r = requests.get(BASE_URL, params=params,
                             headers={"User-Agent": USER_AGENT}, timeout=30)
            if r.status_code == 429:
                print(f"    rate limited, sleep 30s")
                time.sleep(30)
                continue
            r.raise_for_status()
            data = r.json().get("data") or []
        except Exception as e:
            consecutive_errors += 1
            print(f"    r/{subreddit} page {page} error: {e}")
            if consecutive_errors >= 3:
                break
            time.sleep(5)
            continue
        consecutive_errors = 0

        if not data:
            break

        newest_ts = None
        for post in data:
            ts = int(post.get("created_utc") or 0)
            newest_ts = max(newest_ts or 0, ts)
            rows.append({
                "keyword":   keyword or "all",
                "id":        post.get("id"),
                "subreddit": post.get("subreddit"),
                "created_utc": ts,
                "date":      datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d"),
                "month":     utc_month(ts),
                "title":     post.get("title", ""),
                "selftext":  (post.get("selftext") or "")[:500],
                "score":     post.get("score", 0),
                "num_comments": post.get("num_comments", 0),
                "author":    post.get("author"),
                "url":       post.get("url", ""),
                "permalink": f"https://reddit.com{post.get('permalink', '')}" if post.get("permalink") else "",
            })

        if newest_ts and newest_ts > cursor:
            cursor = newest_ts + 1
        else:
            break

        if page % 5 == 0:
            print(f"    r/{subreddit} [{keyword or 'all'}] page {page}, cursor={datetime.fromtimestamp(cursor, tz=timezone.utc).strftime('%Y-%m-%d')}, rows={len(rows)}")

        time.sleep(0.3)

    return rows


def main():
    all_rows = []
    for sub, kw, fetch_all in SUBREDDITS:
        print(f"\n=== r/{sub} [{kw or 'ALL POSTS'}] ===")
        rows = fetch_subreddit(sub, kw, fetch_all)
        print(f"  {len(rows)} posts")
        all_rows.extend(rows)
        time.sleep(0.5)

    if not all_rows:
        print("NO DATA returned")
        return

    df = pd.DataFrame(all_rows)
    print(f"\nTotal raw posts: {len(df)}")

    # Filter
    df["is_chilis"] = df.apply(
        lambda r: post_matches_chilis(r["title"], r["selftext"], r["subreddit"]), axis=1
    )
    chilis_df = df[df["is_chilis"]].copy()
    print(f"Chili's-filtered: {len(chilis_df)}")

    # Dedup by post id
    chilis_df = chilis_df.sort_values("score", ascending=False).drop_duplicates("id", keep="first")
    print(f"After dedup by id: {len(chilis_df)}")

    # Sentiment
    sent = chilis_df.apply(
        lambda r: pd.Series(
            score_sentiment(f"{r['title']} {r['selftext']}"),
            index=["pos_words", "neg_words", "sentiment"],
        ),
        axis=1,
    )
    chilis_df = pd.concat([chilis_df, sent], axis=1)

    chilis_df.to_csv(OUTDIR / "reddit_chilis_posts_raw.csv", index=False)
    print(f"WROTE reddit_chilis_posts_raw.csv")

    # Monthly by keyword (using raw rows pre-dedup so we count mention volume)
    matched = df[df["is_chilis"]].copy()
    monthly = matched.groupby(["month", "keyword"]).agg(
        posts=("id", "nunique"),
        total_score=("score", "sum"),
        total_comments=("num_comments", "sum"),
    ).reset_index()
    monthly.to_csv(OUTDIR / "reddit_chilis_monthly.csv", index=False)
    print(f"WROTE reddit_chilis_monthly.csv")

    # Monthly unique
    monthly_u = chilis_df.groupby("month").agg(
        unique_posts=("id", "nunique"),
        total_score=("score", "sum"),
        total_comments=("num_comments", "sum"),
        avg_sentiment=("sentiment", "mean"),
    ).reset_index()
    monthly_u["avg_sentiment"] = monthly_u["avg_sentiment"].round(3)
    monthly_u.to_csv(OUTDIR / "reddit_chilis_monthly_unique.csv", index=False)
    print(f"WROTE reddit_chilis_monthly_unique.csv")

    # Subreddit breakdown
    sub_agg = chilis_df.groupby("subreddit").agg(
        posts=("id", "nunique"),
        total_score=("score", "sum"),
        avg_sentiment=("sentiment", "mean"),
    ).reset_index().sort_values("posts", ascending=False)
    sub_agg["avg_sentiment"] = sub_agg["avg_sentiment"].round(3)
    sub_agg.to_csv(OUTDIR / "reddit_chilis_by_subreddit.csv", index=False)
    print(f"WROTE reddit_chilis_by_subreddit.csv")

    # Top posts
    top = chilis_df.sort_values("score", ascending=False).head(100)[
        ["date", "subreddit", "title", "score", "num_comments", "sentiment", "permalink"]
    ]
    top.to_csv(OUTDIR / "reddit_chilis_top_posts.csv", index=False)
    print(f"WROTE reddit_chilis_top_posts.csv")

    print(f"\nSUMMARY:")
    print(f"  Unique Chili's posts: {len(chilis_df)}")
    print(f"  Date range: {chilis_df['date'].min()} → {chilis_df['date'].max()}")
    if not monthly_u.empty:
        peak = monthly_u.loc[monthly_u['unique_posts'].idxmax()]
        print(f"  Peak month: {peak['month']} ({peak['unique_posts']} posts)")
        print(f"  Total mentions: {monthly_u['unique_posts'].sum()}")
    print(f"  Top 5 subs:")
    for _, r in sub_agg.head(5).iterrows():
        print(f"    r/{r['subreddit']}: {r['posts']} posts (sentiment {r['avg_sentiment']:+.2f})")


if __name__ == "__main__":
    main()
