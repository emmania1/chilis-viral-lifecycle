# chilis-viral-lifecycle

End-to-end social-intelligence pipeline that traces the lifecycle of the
Chili's "cheese pull" / Triple Dipper viral trend across four data sources
and correlates it with Brinker International (EAT) stock performance.

Built to answer two questions:

1. **Did the viral cheese-pull moment actually drive Chili's sales?**
2. **Is the online hype measurably fading?**

## What it pulls (all real API data, no modeling)

| Source | Library | Output |
|---|---|---|
| EAT stock daily OHLCV + earnings + dividends | `yfinance` | `data/eat_*.csv` |
| Google Trends weekly interest for 5 Chili's terms + 4 peer chains | `pytrends` (stitched 3 overlapping 5-year windows) | `data/gtrends_*.csv` |
| Reddit post archive across 13 food / viral / finance subreddits | Arctic Shift | `data/reddit_chilis_*.csv` |
| YouTube videos matching 5 cheese-pull queries × 7 years | YouTube Data API v3 | `data/youtube_chilis_*.csv` |

Ranges: **2020-01-01 → present**. ~1,500 daily stock bars, 1,600+ weekly Google Trends rows, **5,600+ Chili's-filtered Reddit posts**, **1,200+ Chili's-related YouTube videos with 300M+ aggregate views**.

## Method

1. Each fetcher writes raw + aggregated CSVs under `data/`.
2. `compute_analytics.py` runs peak detection on every metric:
   - Baseline = 2020-2022 mean & std deviation.
   - Inception = first sustained (2-period) crossing of baseline + 1σ, post-baseline.
   - Peak = global maximum of 4-period rolling mean.
   - Viral-era peak = same, but restricted to post-2023-06-01 (to distinguish the
     viral spike from pre-viral promotional peaks like the 2021 "3 for Me" launch).
   - Trend direction = sign of last-8-periods linear slope vs baseline std.
3. `generate_dashboard.py` consumes all CSVs + `analytics_summary.json` and
   produces a single self-contained `index.html` with Chart.js visualizations.

## Reproduce

```bash
# 1. Python 3.12+ environment
pip install pandas pytrends yfinance requests python-dotenv numpy

# 2. Put your YouTube Data API key in .env (see .env.example)
cp .env.example .env
$EDITOR .env

# 3. Pull everything (order matters only for analytics)
python scripts/fetch_eat_stock.py
python scripts/fetch_google_trends.py       # ~4 min, pytrends rate-limits
python scripts/fetch_reddit_chilis.py       # ~8 min, Arctic Shift paginated
python scripts/fetch_youtube_chilis.py      # ~3 min, uses ~4,600 YT quota units

# 4. Compute peak detection + correlations
python scripts/compute_analytics.py

# 5. Build the dashboard
python scripts/generate_dashboard.py
open index.html
```

## Headline findings (as of April 2026)

Platform sequence — inception dates (first elevated signal):
- Reddit + YouTube uploads: **January 2023** (community was first)
- Google Trends "Triple Dipper", "Chili's", and EAT stock: **May 2024** (mass-search + capital markets lagged by ~16 months)

Peak cascade:
- G-Trends "Triple Dipper": Nov 2024 (value 8, from baseline 0)
- YouTube uploads/month: Dec 2024 (67 videos)
- YouTube views/month: Jun 2025 (28.1M)
- **EAT stock: Jul 2025 ($182.77 close)**
- Reddit monthly posts: Oct 2025 (209)

Current decline from viral peak:
| Metric | Δ from peak |
|---|---|
| YouTube views/month | **−85%** |
| YouTube uploads/month | **−63%** |
| Reddit monthly posts | **−57%** |
| G-Trends "Triple Dipper" | **−50%** |
| G-Trends "Chili's" | **−22%** |
| EAT stock | **−13.5%** |

Interpretation: social signals are down 50–85%; stock has only given back 13%, so the lagging financial indicator has room to normalize.

## File map

```
scripts/
  fetch_eat_stock.py          yfinance OHLCV + earnings dates + curated events
  fetch_google_trends.py      pytrends, stitched 3-window weekly + monthly
  fetch_reddit_chilis.py      Arctic Shift, 13 subs × keyword queries
  fetch_youtube_chilis.py     YouTube Data API, 5 queries × 7 years
  compute_analytics.py        Peak detection, inception detection, correlations
  generate_dashboard.py       Writes index.html

data/                         All CSV outputs (raw + aggregates + analytics)
index.html                    Self-contained dashboard (Chart.js via CDN)
```

## Notes

- The `.env` file is gitignored — fetchers need a YouTube API key only.
- Arctic Shift is a free Reddit archive; no key needed, subreddit-scope required.
- Pytrends 4.9.2 has a urllib3 incompatibility with `retries=` — the fetcher
  works around it by disabling built-in retries.
- TikTok and Instagram are intentionally omitted: no stable free API.
  If you want to add them, manual weekly entry is the realistic path.

## License

Personal research. Not investment advice.
