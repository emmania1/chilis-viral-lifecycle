"""
Brinker (EAT) Social Intelligence Dashboard generator.

Reads the CSVs produced by the fetchers in data/ and emits a single-page
self-contained index.html with Chart.js visualizations.

Inputs (all optional — dashboard renders whatever is available):
  data/eat_daily.csv            — EAT daily OHLCV
  data/eat_weekly.csv           — EAT weekly close
  data/eat_monthly.csv          — EAT monthly
  data/eat_key_events.csv       — curated earnings + event dates
  data/eat_earnings.csv         — earnings dates / EPS
  data/gtrends_chilis_weekly.csv   — long form [date, term, value, batch]
  data/gtrends_peers_weekly.csv
  data/gtrends_chilis_monthly.csv
  data/reddit_chilis_monthly_unique.csv  — month, unique_posts, avg_sentiment
  data/reddit_chilis_by_subreddit.csv
  data/reddit_chilis_top_posts.csv
  data/youtube_chilis_monthly.csv       — month, keyword, uploads, total_views
  data/youtube_chilis_cumulative.csv    — month, cum_videos, cum_views, month_uploads, month_views, view_velocity
  data/youtube_chilis_top_videos.csv
  data/youtube_chilis_creators.csv
  data/analytics_summary.json   — peak / inception / correlation summary

Output: index.html
"""

import json
from pathlib import Path
from datetime import datetime
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
OUT  = ROOT / "index.html"


def read(name, **kw):
    p = DATA / name
    if p.exists() and p.stat().st_size > 0:
        try:
            return pd.read_csv(p, **kw)
        except Exception as e:
            print(f"  WARN reading {name}: {e}")
    return pd.DataFrame()


def read_json(name):
    p = DATA / name
    if p.exists() and p.stat().st_size > 0:
        with open(p) as f:
            return json.load(f)
    return {}


def pivot_long_trends(df, value_col="value"):
    """Long [date, term, value] → wide dict {term: [{x: date, y: value}, ...]}."""
    if df.empty:
        return {}
    out = {}
    for term, grp in df.groupby("term"):
        grp = grp.sort_values("date")
        out[term] = [
            {"x": str(d), "y": float(v) if pd.notna(v) else None}
            for d, v in zip(grp["date"], grp[value_col])
        ]
    return out


def series_from(df, date_col, value_col):
    if df.empty or date_col not in df.columns or value_col not in df.columns:
        return []
    df = df.sort_values(date_col)
    return [
        {"x": str(d), "y": float(v) if pd.notna(v) else None}
        for d, v in zip(df[date_col], df[value_col])
    ]


def build_chart_data():
    """Assemble a dict that becomes window.__eat in the HTML."""
    data = {
        "generated_at": datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC"),
    }

    # --- EAT stock ---
    eat_daily   = read("eat_daily.csv")
    eat_weekly  = read("eat_weekly.csv")
    eat_monthly = read("eat_monthly.csv")
    events      = read("eat_key_events.csv")

    data["eat_daily"]   = series_from(eat_daily,   "date",    "close")
    data["eat_weekly"]  = series_from(eat_weekly,  "week_end","close")
    data["eat_monthly_close"] = series_from(eat_monthly, "month", "month_end_close")
    data["eat_monthly_ret"]   = series_from(eat_monthly, "month", "pct_change_mo")
    if not events.empty:
        data["events"] = events.to_dict(orient="records")
    else:
        data["events"] = []

    # --- Google Trends ---
    gt_chilis   = read("gtrends_chilis_weekly.csv")
    gt_peers    = read("gtrends_peers_weekly.csv")
    gt_monthly  = read("gtrends_chilis_monthly.csv")
    data["gtrends_chilis_weekly"]  = pivot_long_trends(gt_chilis)
    data["gtrends_peers_weekly"]   = pivot_long_trends(gt_peers)
    data["gtrends_chilis_monthly"] = pivot_long_trends(gt_monthly)

    # --- Reddit ---
    reddit_mo   = read("reddit_chilis_monthly_unique.csv")
    reddit_sub  = read("reddit_chilis_by_subreddit.csv")
    reddit_top  = read("reddit_chilis_top_posts.csv")
    if not reddit_mo.empty:
        data["reddit_monthly_posts"]     = series_from(reddit_mo, "month", "unique_posts")
        data["reddit_monthly_sentiment"] = series_from(reddit_mo, "month", "avg_sentiment")
        data["reddit_monthly_score"]     = series_from(reddit_mo, "month", "total_score")
    else:
        data["reddit_monthly_posts"]     = []
        data["reddit_monthly_sentiment"] = []
    data["reddit_by_sub"]  = reddit_sub.head(20).to_dict(orient="records") if not reddit_sub.empty else []
    data["reddit_top"]     = reddit_top.head(30).to_dict(orient="records") if not reddit_top.empty else []

    # --- YouTube ---
    yt_monthly  = read("youtube_chilis_cumulative.csv")
    yt_top      = read("youtube_chilis_top_videos.csv")
    yt_creators = read("youtube_chilis_creators.csv")
    yt_kw       = read("youtube_chilis_monthly.csv")  # month, keyword, uploads, total_views
    if not yt_monthly.empty:
        data["yt_month_uploads"]  = series_from(yt_monthly, "month", "month_uploads")
        data["yt_month_views"]    = series_from(yt_monthly, "month", "month_views")
        data["yt_cum_views"]      = series_from(yt_monthly, "month", "cum_views")
        data["yt_cum_videos"]     = series_from(yt_monthly, "month", "cum_videos")
        data["yt_view_velocity"]  = series_from(yt_monthly, "month", "view_velocity")
    else:
        for k in ["yt_month_uploads","yt_month_views","yt_cum_views","yt_cum_videos","yt_view_velocity"]:
            data[k] = []
    if not yt_kw.empty:
        data["yt_by_keyword"] = {}
        for kw, grp in yt_kw.groupby("keyword"):
            grp = grp.sort_values("month")
            data["yt_by_keyword"][kw] = {
                "uploads": [{"x": m, "y": int(u)} for m, u in zip(grp["month"], grp["uploads"])],
                "views":   [{"x": m, "y": int(v)} for m, v in zip(grp["month"], grp["total_views"])],
            }
    else:
        data["yt_by_keyword"] = {}
    data["yt_top_videos"] = yt_top.head(30).to_dict(orient="records") if not yt_top.empty else []
    data["yt_creators"]   = yt_creators.head(20).to_dict(orient="records") if not yt_creators.empty else []

    # --- Analytics summary ---
    data["analytics"] = read_json("analytics_summary.json")

    return data


STOCK_PEAK_EVENT_NOTE = "Peak close"


CSS = """
:root {
  --bg: #0d1117;
  --surface: #161b22;
  --surface2: #1c2128;
  --border: #30363d;
  --text: #e6edf3;
  --muted: #8b949e;
  --accent: #C41230;          /* Chili's red */
  --accent2: #FF5A5F;
  --green: #3fb950;
  --amber: #d29922;
  --blue: #58a6ff;
  --purple: #bc8cff;
}
* { box-sizing: border-box; }
body {
  margin: 0; padding: 0;
  background: var(--bg); color: var(--text);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  font-size: 14px;
}
.topbar {
  position: sticky; top: 0; z-index: 10;
  background: var(--surface); border-bottom: 1px solid var(--border);
  padding: 10px 20px; display: flex; gap: 16px; align-items: baseline;
  flex-wrap: wrap;
}
.topbar h1 { font-size: 16px; margin: 0; color: var(--text); font-weight: 600; }
.topbar .subtitle { color: var(--muted); font-size: 12px; }
.topbar nav { margin-left: auto; display: flex; gap: 4px; flex-wrap: wrap; }
.topbar nav a {
  color: var(--muted); text-decoration: none; font-size: 12px;
  padding: 4px 8px; border-radius: 4px;
}
.topbar nav a:hover { background: var(--surface2); color: var(--text); }
.container { max-width: 1400px; margin: 0 auto; padding: 20px; }
section { margin-bottom: 40px; }
h2 {
  font-size: 18px; margin: 0 0 6px 0; padding-bottom: 6px;
  border-bottom: 2px solid var(--accent);
  display: inline-block;
}
.section-desc { color: var(--muted); font-size: 13px; margin: 4px 0 16px 0; }

.stat-row {
  display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
  gap: 12px; margin-bottom: 16px;
}
.stat-card {
  background: var(--surface); border: 1px solid var(--border);
  padding: 12px 14px; border-radius: 6px;
}
.stat-label { color: var(--muted); font-size: 11px; text-transform: uppercase; letter-spacing: 0.5px; }
.stat-value { font-size: 22px; font-weight: 600; margin-top: 4px; color: var(--text); }
.stat-sub   { color: var(--muted); font-size: 11px; margin-top: 2px; }
.stat-up    { color: var(--green); }
.stat-down  { color: var(--accent2); }

.chart-grid { display: grid; gap: 12px; margin-bottom: 12px; }
.chart-grid-2 { grid-template-columns: 1fr 1fr; }
.chart-grid-3 { grid-template-columns: 1fr 1fr 1fr; }
@media (max-width: 900px) {
  .chart-grid-2, .chart-grid-3 { grid-template-columns: 1fr; }
}
.chart-card {
  background: var(--surface); border: 1px solid var(--border);
  border-radius: 6px; padding: 14px;
}
.chart-title { font-size: 13px; font-weight: 600; margin: 0 0 4px 0; }
.chart-sub   { font-size: 11px; color: var(--muted); margin-bottom: 8px; }
.chart-wrap  { position: relative; height: 280px; }
.chart-wrap-md { position: relative; height: 340px; }
.chart-wrap-lg { position: relative; height: 440px; }

table { width: 100%; border-collapse: collapse; font-size: 12px; }
th, td { padding: 6px 10px; border-bottom: 1px solid var(--border); text-align: left; }
th { color: var(--muted); font-weight: 500; text-transform: uppercase; font-size: 10px; letter-spacing: 0.5px; }
td.num { font-variant-numeric: tabular-nums; text-align: right; }
tr:hover td { background: var(--surface2); }
a { color: var(--blue); text-decoration: none; }
a:hover { text-decoration: underline; }

.badge {
  display: inline-block; padding: 2px 6px; border-radius: 3px;
  font-size: 10px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.5px;
}
.badge-peak    { background: rgba(255,90,95,0.2); color: var(--accent2); }
.badge-incept  { background: rgba(88,166,255,0.2); color: var(--blue); }
.badge-trend-rising  { background: rgba(63,185,80,0.2); color: var(--green); }
.badge-trend-falling { background: rgba(255,90,95,0.2); color: var(--accent2); }
.badge-trend-flat    { background: rgba(139,148,158,0.2); color: var(--muted); }
.badge-trend-unknown { background: rgba(139,148,158,0.2); color: var(--muted); }

.callout {
  background: rgba(196,18,48,0.08);
  border-left: 3px solid var(--accent);
  padding: 12px 16px; border-radius: 4px; margin: 12px 0;
  font-size: 13px;
}
.callout strong { color: var(--accent2); }
.footer { color: var(--muted); font-size: 11px; text-align: center; padding: 20px; }
.btn {
  background: var(--surface2); color: var(--text);
  border: 1px solid var(--border); padding: 6px 12px;
  border-radius: 4px; cursor: pointer; font-size: 12px;
  margin-right: 6px;
}
.btn:hover { background: var(--border); }
"""


CHART_JS_INIT = r"""
const D = window.__eat;
const TERM_COLORS = {
  "Chili's":                "#C41230",
  "Triple Dipper":          "#FF5A5F",
  "Chili's cheese pull":    "#d29922",
  "mozzarella sticks Chili's": "#bc8cff",
  "Chili's TikTok":         "#58a6ff",
  "Applebee's":             "#3fb950",
  "Olive Garden":           "#f85149",
  "Texas Roadhouse":        "#8b949e",
};
const KW_COLORS = {
  "Chili's cheese pull":      "#C41230",
  "Chili's Triple Dipper":    "#FF5A5F",
  "Chili's mukbang":          "#d29922",
  "Chili's review":           "#58a6ff",
  "Chili's TikTok":           "#bc8cff",
};
const FONT = { family: "-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif", size: 11 };

Chart.defaults.color = "#8b949e";
Chart.defaults.borderColor = "#30363d";
Chart.defaults.font = FONT;

function timeAxis(minY=null, label=null) {
  return {
    type: "time",
    time: { unit: "month", displayFormats: { month: "MMM yy" } },
    grid: { color: "#21262d" },
    ticks: { color: "#8b949e", maxRotation: 0 },
    title: label ? { display: true, text: label, color: "#8b949e" } : undefined,
  };
}
function linY(label=null, beginAtZero=true) {
  return {
    type: "linear",
    beginAtZero: beginAtZero,
    grid: { color: "#21262d" },
    ticks: { color: "#8b949e" },
    title: label ? { display: true, text: label, color: "#8b949e" } : undefined,
  };
}

function mkLine(term, pts, color) {
  return {
    label: term,
    data: pts,
    borderColor: color,
    backgroundColor: color + "33",
    borderWidth: 1.6,
    pointRadius: 0,
    pointHoverRadius: 3,
    tension: 0.2,
  };
}

// ============ STOCK CHART ============
if (D.eat_weekly && D.eat_weekly.length) {
  new Chart(document.getElementById("chartStock"), {
    type: "line",
    data: {
      datasets: [{
        label: "EAT weekly close ($)",
        data: D.eat_weekly,
        borderColor: "#C41230",
        backgroundColor: "#C4123022",
        fill: true,
        borderWidth: 1.6,
        pointRadius: 0,
        pointHoverRadius: 3,
        tension: 0.1,
      }],
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      interaction: { mode: "index", intersect: false },
      scales: {
        x: timeAxis(),
        y: linY("Close ($)", true),
      },
      plugins: {
        legend: { display: false },
        tooltip: { callbacks: { label: (c) => `$${c.parsed.y.toFixed(2)}` } },
      },
    },
  });
}

// ============ GOOGLE TRENDS — CHILI'S ============
if (D.gtrends_chilis_weekly) {
  const datasets = Object.entries(D.gtrends_chilis_weekly).map(([term, pts]) =>
    mkLine(term, pts, TERM_COLORS[term] || "#8b949e")
  );
  if (datasets.length) {
    new Chart(document.getElementById("chartGtrends"), {
      type: "line",
      data: { datasets },
      options: {
        responsive: true, maintainAspectRatio: false,
        interaction: { mode: "index", intersect: false },
        scales: { x: timeAxis(), y: linY("Interest (0-100)") },
        plugins: { legend: { position: "bottom", labels: { boxWidth: 10 } } },
      },
    });
  }
}

// ============ GOOGLE TRENDS — PEERS ============
if (D.gtrends_peers_weekly) {
  const datasets = Object.entries(D.gtrends_peers_weekly).map(([term, pts]) =>
    mkLine(term, pts, TERM_COLORS[term] || "#8b949e")
  );
  if (datasets.length) {
    new Chart(document.getElementById("chartGtrendsPeers"), {
      type: "line",
      data: { datasets },
      options: {
        responsive: true, maintainAspectRatio: false,
        interaction: { mode: "index", intersect: false },
        scales: { x: timeAxis(), y: linY("Interest (0-100)") },
        plugins: { legend: { position: "bottom", labels: { boxWidth: 10 } } },
      },
    });
  }
}

// ============ YOUTUBE MONTHLY UPLOADS + VIEWS ============
if (D.yt_month_uploads && D.yt_month_uploads.length) {
  new Chart(document.getElementById("chartYtMonthly"), {
    type: "bar",
    data: {
      datasets: [{
        label: "Monthly uploads",
        data: D.yt_month_uploads,
        backgroundColor: "#C4123088",
        borderColor: "#C41230",
        borderWidth: 0,
        yAxisID: "y",
      },{
        type: "line",
        label: "Monthly views",
        data: D.yt_month_views,
        borderColor: "#FF5A5F",
        backgroundColor: "#FF5A5F33",
        borderWidth: 1.6,
        pointRadius: 0,
        tension: 0.2,
        yAxisID: "y1",
      }],
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      interaction: { mode: "index", intersect: false },
      scales: {
        x: timeAxis(),
        y:  { ...linY("Uploads"), position: "left" },
        y1: { ...linY("Views"),   position: "right", grid: { drawOnChartArea: false } },
      },
      plugins: { legend: { position: "bottom", labels: { boxWidth: 10 } } },
    },
  });
}

// ============ YOUTUBE CUMULATIVE VIEWS ============
if (D.yt_cum_views && D.yt_cum_views.length) {
  new Chart(document.getElementById("chartYtCumViews"), {
    type: "line",
    data: {
      datasets: [{
        label: "Cumulative views",
        data: D.yt_cum_views,
        borderColor: "#FF5A5F",
        backgroundColor: "#FF5A5F33",
        fill: true,
        borderWidth: 1.6,
        pointRadius: 0,
        tension: 0.1,
      },{
        label: "Cumulative videos",
        data: D.yt_cum_videos,
        borderColor: "#58a6ff",
        backgroundColor: "#58a6ff22",
        fill: false,
        borderWidth: 1.6,
        pointRadius: 0,
        tension: 0.1,
        yAxisID: "y1",
      }],
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      interaction: { mode: "index", intersect: false },
      scales: {
        x: timeAxis(),
        y:  { ...linY("Cum views"), position: "left" },
        y1: { ...linY("Cum videos"), position: "right", grid: { drawOnChartArea: false } },
      },
      plugins: { legend: { position: "bottom", labels: { boxWidth: 10 } } },
    },
  });
}

// ============ YOUTUBE VIEW VELOCITY ============
if (D.yt_view_velocity && D.yt_view_velocity.length) {
  new Chart(document.getElementById("chartYtVelocity"), {
    type: "line",
    data: {
      datasets: [{
        label: "Views per upload",
        data: D.yt_view_velocity,
        borderColor: "#d29922",
        backgroundColor: "#d2992233",
        fill: true,
        borderWidth: 1.6,
        pointRadius: 0,
        tension: 0.2,
      }],
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      scales: { x: timeAxis(), y: linY("Views / upload") },
      plugins: { legend: { display: false } },
    },
  });
}

// ============ REDDIT MONTHLY POSTS ============
if (D.reddit_monthly_posts && D.reddit_monthly_posts.length) {
  new Chart(document.getElementById("chartReddit"), {
    type: "bar",
    data: {
      datasets: [{
        label: "Unique posts / month",
        data: D.reddit_monthly_posts,
        backgroundColor: "#C4123088",
        borderColor: "#C41230",
        borderWidth: 0,
        yAxisID: "y",
      },{
        type: "line",
        label: "Avg sentiment (−1 to +1)",
        data: D.reddit_monthly_sentiment,
        borderColor: "#3fb950",
        borderWidth: 1.6,
        pointRadius: 0,
        tension: 0.2,
        yAxisID: "y1",
      }],
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      interaction: { mode: "index", intersect: false },
      scales: {
        x: timeAxis(),
        y:  { ...linY("Posts"), position: "left" },
        y1: { type: "linear", position: "right", min: -1, max: 1,
              grid: { drawOnChartArea: false }, ticks: { color: "#8b949e" },
              title: { display: true, text: "Sentiment", color: "#8b949e" } },
      },
      plugins: { legend: { position: "bottom", labels: { boxWidth: 10 } } },
    },
  });
}

// ============ STOCK + SOCIAL OVERLAY ============
if (D.eat_weekly && D.eat_weekly.length && D.gtrends_chilis_weekly) {
  const chilisSeries = D.gtrends_chilis_weekly["Chili's"] || [];
  const datasets = [
    {
      label: "EAT close ($)",
      data: D.eat_weekly,
      borderColor: "#C41230",
      backgroundColor: "#C4123022",
      borderWidth: 1.6, pointRadius: 0, tension: 0.1, yAxisID: "y",
    },
  ];
  if (chilisSeries.length) {
    datasets.push({
      label: "'Chili\\'s' Google Trends",
      data: chilisSeries,
      borderColor: "#58a6ff",
      backgroundColor: "#58a6ff22",
      borderWidth: 1.4, pointRadius: 0, tension: 0.2, yAxisID: "y1",
    });
  }
  if (D.yt_month_uploads && D.yt_month_uploads.length) {
    datasets.push({
      type: "bar",
      label: "YouTube uploads",
      data: D.yt_month_uploads,
      backgroundColor: "#FF5A5F55",
      borderColor: "#FF5A5F",
      borderWidth: 0, yAxisID: "y2",
    });
  }
  new Chart(document.getElementById("chartMaster"), {
    type: "line",
    data: { datasets },
    options: {
      responsive: true, maintainAspectRatio: false,
      interaction: { mode: "index", intersect: false },
      scales: {
        x: timeAxis(),
        y:  { ...linY("EAT ($)"),            position: "left" },
        y1: { ...linY("Trends (0-100)"),     position: "right", grid: { drawOnChartArea: false } },
        y2: { ...linY("YT uploads"),         position: "right", display: false },
      },
      plugins: { legend: { position: "bottom", labels: { boxWidth: 10 } } },
    },
  });
}

// ============ DOWNLOAD HELPERS ============
function downloadChart(id, name) {
  const c = Chart.getChart(id);
  if (!c) return alert("Chart not ready");
  const a = document.createElement("a");
  a.href = c.toBase64Image("image/png", 1);
  a.download = (name || id) + ".png";
  a.click();
}
function downloadCSV(rows, name) {
  if (!rows || !rows.length) return alert("No data");
  const keys = Object.keys(rows[0]);
  const csv = [keys.join(",")].concat(
    rows.map(r => keys.map(k => JSON.stringify(r[k] ?? "")).join(","))
  ).join("\n");
  const blob = new Blob([csv], { type: "text/csv" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name + ".csv";
  a.click();
}
window.downloadChart = downloadChart;
window.downloadCSV = downloadCSV;
window.__eat = D;  // so users can inspect in console
"""


def fmt_pct(v):
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return "—"
    return f"{v:+.1f}%"


def fmt_num(v):
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return "—"
    if isinstance(v, (int, float)) and v >= 1_000_000:
        return f"{v/1_000_000:.1f}M"
    if isinstance(v, (int, float)) and v >= 1_000:
        return f"{v/1_000:.1f}K"
    return str(v)


def build_peaks_table(analytics):
    peaks = (analytics or {}).get("peaks", {})
    if not peaks:
        return "<p class='section-desc'>No analytics available — run <code>compute_analytics.py</code>.</p>"
    rows = []
    for metric, p in peaks.items():
        if not p or p.get("status") != "signal":
            continue
        trend = p.get("trend_direction", "unknown")
        viral_peak = p.get("viral_peak_date") or p.get("peak_date")
        viral_val  = p.get("viral_peak_value", p.get("peak_value"))
        decline    = p.get("pct_decline_from_viral_peak", p.get("pct_decline_from_peak", 0))
        rows.append(f"""
          <tr>
            <td>{metric}</td>
            <td>{p.get('inception_date') or '—'}</td>
            <td>{p.get('peak_date') or '—'}<br><span style="color:var(--muted);font-size:10px">{p.get('peak_value','')}</span></td>
            <td>{viral_peak or '—'}<br><span style="color:var(--muted);font-size:10px">{viral_val if viral_val is not None else ''}</span></td>
            <td class='num'>{p.get('current_value', '—')}</td>
            <td class='num {"stat-down" if decline < 0 else "stat-up"}'>{decline:+.1f}%</td>
            <td class='num'>{p.get('weeks_since_viral_peak', p.get('weeks_since_peak', '—'))}</td>
            <td><span class='badge badge-trend-{trend}'>{trend}</span></td>
          </tr>
        """)
    return f"""
    <table>
      <thead>
        <tr>
          <th>Metric</th><th>Inception</th><th>All-time peak</th>
          <th>Viral-era peak</th><th>Current</th><th>Δ from viral peak</th>
          <th>Wks since</th><th>Trend</th>
        </tr>
      </thead>
      <tbody>{"".join(rows)}</tbody>
    </table>
    """


def build_platform_seq_table(analytics):
    seq = (analytics or {}).get("platform_sequence", [])
    if not seq:
        return "<p class='section-desc'>No sequence data available.</p>"
    rows = []
    for r in seq:
        rows.append(f"""
          <tr>
            <td class='num'>{r.get('inception_date') or '—'}</td>
            <td>{r.get('metric')}</td>
            <td class='num'>{r.get('peak_date') or '—'}</td>
            <td class='num'>{r.get('peak_value', '—')}</td>
            <td class='num'>{r.get('pct_decline_from_peak', 0):+.1f}%</td>
          </tr>
        """)
    return f"""
    <table>
      <thead>
        <tr><th>Inception</th><th>Metric</th><th>Peak</th><th>Peak val</th><th>Δ from peak</th></tr>
      </thead>
      <tbody>{"".join(rows)}</tbody>
    </table>
    """


def build_top_videos_table(videos):
    if not videos:
        return "<p class='section-desc'>No YouTube data.</p>"
    rows = []
    for v in videos[:20]:
        title = (v.get("title") or "").replace("<", "&lt;")
        chan  = v.get("channel") or ""
        url   = v.get("url") or f"https://youtube.com/watch?v={v.get('video_id','')}"
        rows.append(f"""
          <tr>
            <td class='num'>{v.get('date','')}</td>
            <td><a href="{url}" target="_blank">{title[:80]}</a></td>
            <td>{chan[:40]}</td>
            <td class='num'>{fmt_num(v.get('views', 0))}</td>
            <td class='num'>{fmt_num(v.get('likes', 0))}</td>
          </tr>
        """)
    return f"""
    <table>
      <thead><tr><th>Date</th><th>Title</th><th>Channel</th><th>Views</th><th>Likes</th></tr></thead>
      <tbody>{"".join(rows)}</tbody>
    </table>
    """


def build_creators_table(creators):
    if not creators:
        return "<p class='section-desc'>No creator data.</p>"
    rows = []
    for c in creators[:15]:
        rows.append(f"""
          <tr>
            <td>{(c.get('channel') or '')[:40]}</td>
            <td class='num'>{int(c.get('videos', 0))}</td>
            <td class='num'>{fmt_num(c.get('total_views', 0))}</td>
            <td class='num'>{fmt_num(c.get('total_likes', 0))}</td>
            <td class='num'>{c.get('first_upload', '')}</td>
          </tr>
        """)
    return f"""
    <table>
      <thead><tr><th>Channel</th><th>Videos</th><th>Views</th><th>Likes</th><th>First upload</th></tr></thead>
      <tbody>{"".join(rows)}</tbody>
    </table>
    """


def build_reddit_sub_table(rows):
    if not rows:
        return "<p class='section-desc'>No Reddit data.</p>"
    rs = []
    for r in rows[:15]:
        sent = r.get("avg_sentiment", 0)
        rs.append(f"""
          <tr>
            <td>r/{r.get('subreddit','')}</td>
            <td class='num'>{int(r.get('posts',0))}</td>
            <td class='num'>{fmt_num(r.get('total_score',0))}</td>
            <td class='num {"stat-up" if sent>0 else ("stat-down" if sent<0 else "")}'>{sent:+.2f}</td>
          </tr>
        """)
    return f"""
    <table>
      <thead><tr><th>Subreddit</th><th>Posts</th><th>Score</th><th>Sentiment</th></tr></thead>
      <tbody>{"".join(rs)}</tbody>
    </table>
    """


def build_reddit_top_table(rows):
    if not rows:
        return "<p class='section-desc'>No Reddit posts.</p>"
    rs = []
    for r in rows[:15]:
        title = (r.get("title") or "").replace("<","&lt;")
        link  = r.get("permalink","")
        rs.append(f"""
          <tr>
            <td class='num'>{r.get('date','')}</td>
            <td>r/{r.get('subreddit','')}</td>
            <td><a href="{link}" target="_blank">{title[:80]}</a></td>
            <td class='num'>{fmt_num(r.get('score',0))}</td>
            <td class='num'>{fmt_num(r.get('num_comments',0))}</td>
          </tr>
        """)
    return f"""
    <table>
      <thead><tr><th>Date</th><th>Sub</th><th>Title</th><th>Score</th><th>Comments</th></tr></thead>
      <tbody>{"".join(rs)}</tbody>
    </table>
    """


def build_stat_cards(data):
    analytics = data.get("analytics") or {}
    peaks = analytics.get("peaks", {})

    # Stock stats
    eat_daily = data.get("eat_daily") or []
    latest = eat_daily[-1]["y"] if eat_daily else None
    stock_peak = peaks.get("stock:eat_close", {})
    stock_peak_date = stock_peak.get("peak_date", "—")
    stock_peak_val  = stock_peak.get("peak_value", "—")
    stock_decline   = stock_peak.get("pct_decline_from_peak", 0)

    # Inception from platform sequence — first metric to cross baseline
    seq = analytics.get("platform_sequence", [])
    first_platform = seq[0] if seq else None

    # YouTube peak
    yt_peak = peaks.get("youtube:month_uploads", {})
    reddit_peak = peaks.get("reddit:monthly_posts", {})

    return f"""
    <div class="stat-row">
      <div class="stat-card">
        <div class="stat-label">EAT close (latest)</div>
        <div class="stat-value">${latest:.2f}</div>
        <div class="stat-sub">Peak {stock_peak_date} @ ${stock_peak_val}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">EAT Δ from peak</div>
        <div class="stat-value {"stat-down" if stock_decline<0 else "stat-up"}">{stock_decline:+.1f}%</div>
        <div class="stat-sub">{stock_peak.get('weeks_since_peak', '—')} wks since peak</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">Trend inception (first platform)</div>
        <div class="stat-value" style="font-size:16px">{first_platform['metric'] if first_platform else '—'}</div>
        <div class="stat-sub">{first_platform['inception_date'] if first_platform else ''}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">YouTube peak month</div>
        <div class="stat-value" style="font-size:16px">{yt_peak.get('peak_date', '—')}</div>
        <div class="stat-sub">{yt_peak.get('peak_value','—')} uploads • trend {yt_peak.get('trend_direction','—')}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">Reddit peak month</div>
        <div class="stat-value" style="font-size:16px">{reddit_peak.get('peak_date', '—')}</div>
        <div class="stat-sub">{reddit_peak.get('peak_value','—')} posts • trend {reddit_peak.get('trend_direction','—')}</div>
      </div>
    </div>
    """


def build_html(data):
    chart_json = json.dumps(data, default=str)
    stat_cards = build_stat_cards(data)
    peaks_table = build_peaks_table(data.get("analytics"))
    seq_table   = build_platform_seq_table(data.get("analytics"))
    top_videos  = build_top_videos_table(data.get("yt_top_videos"))
    creators    = build_creators_table(data.get("yt_creators"))
    reddit_subs = build_reddit_sub_table(data.get("reddit_by_sub"))
    reddit_top  = build_reddit_top_table(data.get("reddit_top"))

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Brinker (EAT) Social Intelligence — Cheese Pull Viral Lifecycle</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.0/dist/chart.umd.min.js"></script>
<script src="https://cdn.jsdelivr.net/npm/chartjs-adapter-date-fns@3.0.0/dist/chartjs-adapter-date-fns.bundle.min.js"></script>
<style>{CSS}</style>
</head>
<body>
<div class="topbar">
  <h1>Brinker (EAT) — Cheese Pull Viral Lifecycle</h1>
  <div class="subtitle">Generated {data.get('generated_at', '')}</div>
  <nav>
    <a href="#overview">Overview</a>
    <a href="#trends">Trends</a>
    <a href="#youtube">YouTube</a>
    <a href="#reddit">Reddit</a>
    <a href="#financial">Financial</a>
    <a href="#analytics">Analytics</a>
  </nav>
</div>

<div class="container">

<section id="overview">
  <h2>Overview</h2>
  <p class="section-desc">
    Peak detection across EAT stock, Google Trends, YouTube, and Reddit. All metrics are actual API data (not modeled).
  </p>
  {stat_cards}
  <div class="chart-card">
    <div class="chart-title">Master timeline — stock + social</div>
    <div class="chart-sub">EAT close vs Google Trends index + YouTube monthly uploads</div>
    <div class="chart-wrap-lg"><canvas id="chartMaster"></canvas></div>
    <button class="btn" onclick="downloadChart('chartMaster','master_timeline')">Download PNG</button>
  </div>
</section>

<section id="trends">
  <h2>Google Trends</h2>
  <p class="section-desc">Weekly search interest (0-100, relative). Data stitched from 3 overlapping pytrends windows.</p>
  <div class="chart-grid chart-grid-2">
    <div class="chart-card">
      <div class="chart-title">Chili's-related search terms</div>
      <div class="chart-wrap-md"><canvas id="chartGtrends"></canvas></div>
    </div>
    <div class="chart-card">
      <div class="chart-title">vs peer casual dining chains</div>
      <div class="chart-wrap-md"><canvas id="chartGtrendsPeers"></canvas></div>
    </div>
  </div>
</section>

<section id="youtube">
  <h2>YouTube Creator Ecosystem</h2>
  <p class="section-desc">{len(data.get('yt_top_videos') or [])} tracked top videos, {fmt_num(sum(v.get('views',0) for v in (data.get('yt_top_videos') or [])))} views in top-30 alone.</p>
  <div class="chart-grid chart-grid-2">
    <div class="chart-card">
      <div class="chart-title">Monthly uploads + total views</div>
      <div class="chart-wrap-md"><canvas id="chartYtMonthly"></canvas></div>
    </div>
    <div class="chart-card">
      <div class="chart-title">Cumulative views + videos</div>
      <div class="chart-wrap-md"><canvas id="chartYtCumViews"></canvas></div>
    </div>
  </div>
  <div class="chart-card">
    <div class="chart-title">View velocity (views per upload)</div>
    <div class="chart-sub">Higher = each new video gets more views. Captures audience saturation / trend maturation.</div>
    <div class="chart-wrap"><canvas id="chartYtVelocity"></canvas></div>
  </div>

  <div class="chart-grid chart-grid-2" style="margin-top:12px">
    <div class="chart-card">
      <div class="chart-title">Top videos by views</div>
      {top_videos}
    </div>
    <div class="chart-card">
      <div class="chart-title">Top creators</div>
      {creators}
    </div>
  </div>
</section>

<section id="reddit">
  <h2>Reddit Community Intelligence</h2>
  <p class="section-desc">Arctic Shift archive, subreddit-scoped title search. Sentiment = positive/negative word ratio (lexicon heuristic, not NLP).</p>
  <div class="chart-card">
    <div class="chart-title">Monthly mentions + sentiment</div>
    <div class="chart-wrap-md"><canvas id="chartReddit"></canvas></div>
  </div>
  <div class="chart-grid chart-grid-2" style="margin-top:12px">
    <div class="chart-card">
      <div class="chart-title">Top subreddits</div>
      {reddit_subs}
    </div>
    <div class="chart-card">
      <div class="chart-title">Top posts</div>
      {reddit_top}
    </div>
  </div>
</section>

<section id="financial">
  <h2>EAT Stock Price</h2>
  <p class="section-desc">Daily close from yfinance. Key events (earnings, CEO changes, Keith Lee moment) marked in events CSV.</p>
  <div class="chart-card">
    <div class="chart-title">EAT weekly close ($)</div>
    <div class="chart-wrap-md"><canvas id="chartStock"></canvas></div>
  </div>
</section>

<section id="analytics">
  <h2>Peak Detection & Analytics</h2>
  <p class="section-desc">Peak = rolling-mean maximum. Inception = first sustained crossing of baseline+1σ (baseline is 2020-2022 mean).</p>
  <div class="chart-card">
    <div class="chart-title">Metric-by-metric peak table</div>
    {peaks_table}
  </div>
  <div class="chart-card" style="margin-top:12px">
    <div class="chart-title">Platform sequence — who started the trend first?</div>
    {seq_table}
  </div>
</section>

<div class="footer">
  Brinker (EAT) social intelligence dashboard • Generated {data.get('generated_at','')} •
  Data: yfinance, YouTube Data API, Google Trends (pytrends), Reddit (Arctic Shift)
</div>

</div>

<script>
window.__eat = {chart_json};
{CHART_JS_INIT}
</script>

</body>
</html>
"""


def main():
    data = build_chart_data()
    html = build_html(data)
    OUT.write_text(html)
    size_kb = OUT.stat().st_size / 1024
    print(f"WROTE {OUT} ({size_kb:.1f} KB)")

    # Summary of what data was available
    print("\nData availability:")
    print(f"  EAT daily:      {len(data.get('eat_daily') or [])}")
    print(f"  EAT weekly:     {len(data.get('eat_weekly') or [])}")
    print(f"  G-Trends terms: {len(data.get('gtrends_chilis_weekly') or {})}")
    print(f"  G-Peers terms:  {len(data.get('gtrends_peers_weekly') or {})}")
    print(f"  Reddit months:  {len(data.get('reddit_monthly_posts') or [])}")
    print(f"  YouTube months: {len(data.get('yt_month_uploads') or [])}")
    print(f"  Analytics peaks: {len(((data.get('analytics') or {}).get('peaks') or {}))}")


if __name__ == "__main__":
    main()
