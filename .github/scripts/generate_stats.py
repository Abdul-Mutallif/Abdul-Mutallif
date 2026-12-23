"""Generate self-hosted Obsidian Glass telemetry SVGs for Abdul-Mutallif."""

import argparse
import json
import os
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from html import escape

USERNAME = os.environ.get("GITHUB_USER", "Abdul-Mutallif")
TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()
DEFAULT_OUT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "assets"))

IST = timezone(timedelta(hours=5, minutes=30))
SANS = "system-ui, -apple-system, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif"
MONO = "'JetBrains Mono', 'Fira Code', ui-monospace, SFMono-Regular, Consolas, monospace"

LANG_COLORS = {
    "Java": "#F59E0B",
    "JavaScript": "#38BDF8",
    "TypeScript": "#60A5FA",
    "PHP": "#A78BFA",
    "CSS": "#22C57E",
    "Python": "#4ADE80",
    "C++": "#FB7185",
    "C": "#94A3B8",
    "Shell": "#34D399",
}


def api_get(url: str):
    headers = {
        "User-Agent": "Abdul-Mutallif-Profile-Generator",
        "Accept": "application/vnd.github+json",
    }
    if TOKEN and "api.github.com" in url:
        headers["Authorization"] = f"Bearer {TOKEN}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def graphql_query(query: str, variables: dict):
    body = json.dumps({"query": query, "variables": variables}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=body,
        headers={
            "Authorization": f"Bearer {TOKEN}",
            "User-Agent": "Abdul-Mutallif-Profile-Generator",
            "Content-Type": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8")).get("data", {})


def fetch_contribution_days(created_year: int):
    today_ist = datetime.now(IST).date()
    day_counts: dict[str, int] = {}
    commit_contribs_1y = 0
    total_contribs_1y = 0

    if TOKEN:
        user_q = """
        query($login: String!, $from: DateTime!, $to: DateTime!) {
          user(login: $login) {
            contributionsCollection(from: $from, to: $to) {
              totalCommitContributions
              restrictedContributionsCount
              contributionCalendar {
                totalContributions
                weeks {
                  contributionDays {
                    date
                    contributionCount
                  }
                }
              }
            }
          }
        }
        """
        for yr in range(created_year, today_ist.year + 1):
            d_from = f"{yr:04d}-01-01T00:00:00Z"
            d_to = f"{yr:04d}-12-31T23:59:59Z"
            data = graphql_query(user_q, {"login": USERNAME, "from": d_from, "to": d_to})
            cc = (data.get("user") or {}).get("contributionsCollection") or {}
            cal = cc.get("contributionCalendar") or {}
            for w in cal.get("weeks", []):
                for d in w.get("contributionDays", []):
                    if d["date"] <= today_ist.isoformat():
                        day_counts[d["date"]] = d["contributionCount"]

        # Rolling 12 months
        one_year_ago = (datetime.now(timezone.utc) - timedelta(days=364)).strftime("%Y-%m-%dT00:00:00Z")
        now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        data_1y = graphql_query(user_q, {"login": USERNAME, "from": one_year_ago, "to": now_utc})
        cc_1y = (data_1y.get("user") or {}).get("contributionsCollection") or {}
        total_contribs_1y = (cc_1y.get("contributionCalendar") or {}).get("totalContributions", 0)
        commit_contribs_1y = cc_1y.get("totalCommitContributions", 0) + cc_1y.get("restrictedContributionsCount", 0)
        return day_counts, total_contribs_1y, commit_contribs_1y

    # Local fallback (unauthenticated)
    try:
        cal_data = api_get(f"https://github-contributions-api.jogruber.de/v4/{USERNAME}")
        for entry in cal_data.get("contributions", []):
            ds = entry.get("date", "")
            if ds and ds <= today_ist.isoformat():
                day_counts[ds] = int(entry.get("count", 0))
        cutoff = (today_ist - timedelta(days=364)).isoformat()
        total_contribs_1y = sum(v for k, v in day_counts.items() if k >= cutoff)
    except Exception:
        pass
    return day_counts, total_contribs_1y, commit_contribs_1y


def compute_streaks(day_counts: dict[str, int], today_ist: date, created_str: str):
    if not day_counts:
        return {
            "total": 0,
            "current": 0,
            "curr_range": "No recent streak",
            "longest": 0,
            "long_range": "—",
            "since_label": created_str,
        }

    sorted_days = sorted((date.fromisoformat(k), v) for k, v in day_counts.items() if date.fromisoformat(k) <= today_ist)
    total = sum(v for _, v in sorted_days)

    # First active day for clean range subtitle
    first_active = next((d for d, v in sorted_days if v > 0), sorted_days[0][0])
    since_label = f"{first_active.strftime('%b %d, %Y')} – Present"

    # Longest streak
    best_len, best_start, best_end = 0, None, None
    run_len, run_start, prev_d = 0, None, None
    for d, v in sorted_days:
        if v > 0:
            if run_len == 0 or prev_d is None or (d - prev_d).days != 1:
                run_len = 1
                run_start = d
            else:
                run_len += 1
            if run_len >= best_len:
                best_len = run_len
                best_start = run_start
                best_end = d
        else:
            run_len = 0
            run_start = None
        prev_d = d

    # Current streak (gracefully anchor on yesterday if today has 0 commits yet)
    lookup = dict(sorted_days)
    anchor = today_ist if lookup.get(today_ist, 0) > 0 else (today_ist - timedelta(days=1))
    curr_len = 0
    curr_start = None
    curr_end = anchor if lookup.get(anchor, 0) > 0 else None
    cursor = anchor
    while lookup.get(cursor, 0) > 0:
        curr_len += 1
        curr_start = cursor
        cursor -= timedelta(days=1)

    def fmt_range(s: date | None, e: date | None) -> str:
        if not s or not e:
            return "No active streak"
        if s == e:
            return s.strftime("%b %d")
        if s.year == e.year:
            return f"{s.strftime('%b %d')} – {e.strftime('%b %d')}"
        return f"{s.strftime('%b %d, %y')} – {e.strftime('%b %d, %y')}"

    return {
        "total": total,
        "current": curr_len,
        "curr_range": fmt_range(curr_start, curr_end),
        "longest": best_len,
        "long_range": fmt_range(best_start, best_end),
        "since_label": since_label,
    }


def collect_metrics():
    user = api_get(f"https://api.github.com/users/{USERNAME}")
    repos = api_get(f"https://api.github.com/users/{USERNAME}/repos?per_page=100&sort=pushed")
    own_repos = [r for r in repos if not r.get("fork")]

    lang_bytes = Counter()
    hourly_counts = [0] * 24
    monthly_commits = Counter()
    seen_shas = set()

    for repo in own_repos:
        rname = repo["name"]
        try:
            langs = api_get(f"https://api.github.com/repos/{USERNAME}/{rname}/languages")
            for k, v in langs.items():
                if k.lower() != "html":
                    lang_bytes[k] += v
        except Exception:
            pass

        try:
            for page in (1, 2, 3):
                commits = api_get(
                    f"https://api.github.com/repos/{USERNAME}/{rname}/commits?per_page=100&page={page}"
                )
                if not commits:
                    break
                for c in commits:
                    sha = c.get("sha")
                    if not sha or sha in seen_shas:
                        continue
                    author_login = (c.get("author") or {}).get("login", "")
                    committer_name = (c.get("commit", {}).get("author") or {}).get("name", "")
                    if author_login and author_login.lower() != USERNAME.lower():
                        continue
                    if not author_login and "mutallif" not in committer_name.lower():
                        continue
                    seen_shas.add(sha)
                    dt_str = (c.get("commit", {}).get("author") or {}).get("date")
                    if dt_str:
                        dt = datetime.fromisoformat(dt_str.replace("Z", "+00:00")).astimezone(IST)
                        hourly_counts[dt.hour] += 1
                        monthly_commits[dt.strftime("%Y-%m")] += 1
                if len(commits) < 100:
                    break
        except Exception:
            pass

    created_iso = user.get("created_at") or "2022-10-01T00:00:00Z"
    created_year = int(created_iso[:4])
    created_dt = datetime.fromisoformat(created_iso.replace("Z", "+00:00"))
    created_label = created_dt.strftime("%b %d, %Y") + " – Present"

    today_ist = datetime.now(IST).date()
    day_counts, contribs_1y, commit_contribs_1y = fetch_contribution_days(created_year)
    streaks = compute_streaks(day_counts, today_ist, created_label)

    # 12-month series (prefer full calendar contribution counts when available)
    months = []
    y, m = today_ist.year, today_ist.month
    for _ in range(12):
        months.append(f"{y:04d}-{m:02d}")
        m -= 1
        if m == 0:
            m = 12
            y -= 1
    months.reverse()

    if day_counts:
        cal_months = Counter()
        for ds, cnt in day_counts.items():
            cal_months[ds[:7]] += cnt
        month_series = [(ym, cal_months[ym]) for ym in months]
    else:
        month_series = [(ym, monthly_commits[ym]) for ym in months]

    return {
        "public_repos": user.get("public_repos", len(own_repos)),
        "followers": user.get("followers", 0),
        "created_year": str(created_year),
        "year_contribs": contribs_1y or sum(v for _, v in month_series),
        "total_commits_display": max(len(seen_shas), commit_contribs_1y, contribs_1y),
        "streaks": streaks,
        "lang_bytes": lang_bytes,
        "hourly_counts": hourly_counts,
        "month_series": month_series,
    }


def write_svg(out_dir: str, name: str, content: str) -> None:
    os.makedirs(out_dir, exist_ok=True)
    ET.fromstring(content.encode("utf-8"))
    with open(os.path.join(out_dir, name), "w", encoding="utf-8", newline="\n") as f:
        f.write(content.strip() + "\n")


def render_streak(out_dir: str, m: dict) -> None:
    s = m["streaks"]
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 495 195" width="495" height="195">
  <defs>
    <linearGradient id="stBg" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#0E1525"/>
      <stop offset="100%" stop-color="#080C15"/>
    </linearGradient>
    <radialGradient id="stAura" cx="50%" cy="48%" r="48%">
      <stop offset="0%" stop-color="#22C57E" stop-opacity="0.16"/>
      <stop offset="100%" stop-color="#22C57E" stop-opacity="0"/>
    </radialGradient>
    <linearGradient id="stRim" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#FFFFFF" stop-opacity="0.42"/>
      <stop offset="32%" stop-color="#22C57E" stop-opacity="0.36"/>
      <stop offset="68%" stop-color="#FFFFFF" stop-opacity="0.10"/>
      <stop offset="100%" stop-color="#38BDF8" stop-opacity="0.28"/>
    </linearGradient>
    <linearGradient id="stRing" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#22C57E"/>
      <stop offset="100%" stop-color="#38BDF8"/>
    </linearGradient>
  </defs>
  <rect x="0.8" y="0.8" width="493.4" height="193.4" rx="16" fill="url(#stBg)" stroke="url(#stRim)" stroke-width="1.35"/>
  <rect x="0.8" y="0.8" width="493.4" height="193.4" rx="16" fill="url(#stAura)"/>

  <!-- Dividers -->
  <line x1="165" y1="30" x2="165" y2="165" stroke="#FFFFFF" stroke-opacity="0.09" stroke-width="1"/>
  <line x1="330" y1="30" x2="330" y2="165" stroke="#FFFFFF" stroke-opacity="0.09" stroke-width="1"/>

  <!-- Left: Total Contributions -->
  <text x="82.5" y="76" text-anchor="middle" font-family="{SANS}" font-size="30" font-weight="800" fill="#F8FAFC">{s["total"]}</text>
  <text x="82.5" y="114" text-anchor="middle" font-family="{SANS}" font-size="12.5" font-weight="700" fill="#CBD5E1">Total Contributions</text>
  <text x="82.5" y="138" text-anchor="middle" font-family="{SANS}" font-size="10.5" font-weight="500" fill="#64748B">{escape(s["since_label"])}</text>

  <!-- Center: Current Streak Ring -->
  <circle cx="247.5" cy="76" r="40" fill="none" stroke="#1E293B" stroke-width="5.5"/>
  <circle cx="247.5" cy="76" r="40" fill="none" stroke="url(#stRing)" stroke-width="5.5" stroke-linecap="round" stroke-dasharray="212 252" stroke-dashoffset="0" transform="rotate(-68 247.5 76)">
    <animate attributeName="stroke-dashoffset" from="212" to="0" begin="0s" dur="1.1s" fill="freeze"/>
  </circle>
  <circle cx="247.5" cy="36" r="10.5" fill="#0B101C"/>
  <path d="M247.5 27.5 C250.5 31.2 252.5 34.2 252.5 37 C252.5 40 250.2 42 247.5 42 C244.8 42 242.5 40 242.5 37 C242.5 35.2 243.5 33.4 244.8 32 C245.1 33.8 246.1 34.6 246.8 34.6 C246.4 32 246.9 29.8 247.5 27.5 Z" fill="#38BDF8">
    <animate attributeName="opacity" values="1;0.7;1" dur="2.6s" repeatCount="indefinite"/>
  </path>
  <text x="247.5" y="86" text-anchor="middle" font-family="{SANS}" font-size="28" font-weight="800" fill="#F8FAFC">{s["current"]}</text>
  <text x="247.5" y="141" text-anchor="middle" font-family="{SANS}" font-size="13" font-weight="800" fill="#6EE7B7">Current Streak</text>
  <text x="247.5" y="162" text-anchor="middle" font-family="{SANS}" font-size="10.5" font-weight="500" fill="#64748B">{escape(s["curr_range"])}</text>

  <!-- Right: Longest Streak -->
  <text x="412.5" y="76" text-anchor="middle" font-family="{SANS}" font-size="30" font-weight="800" fill="#F8FAFC">{s["longest"]}</text>
  <text x="412.5" y="114" text-anchor="middle" font-family="{SANS}" font-size="12.5" font-weight="700" fill="#CBD5E1">Longest Streak</text>
  <text x="412.5" y="138" text-anchor="middle" font-family="{SANS}" font-size="10.5" font-weight="500" fill="#64748B">{escape(s["long_range"])}</text>
</svg>"""
    write_svg(out_dir, "live-streak.svg", svg)


def render_overview(out_dir: str, m: dict) -> None:
    rows = [
        ("12-Month Contributions", str(m["year_contribs"]), "#22C57E"),
        ("Lifetime Contributions", str(m["streaks"]["total"]), "#38BDF8"),
        ("Public Repositories", str(m["public_repos"]), "#A78BFA"),
        ("Member Since", f"{m['created_year']} · Followers {m['followers']}", "#F5A623"),
    ]
    row_svg = []
    for i, (k, v, col) in enumerate(rows):
        y = 66 + i * 29
        row_svg.append(
            f'<circle cx="28" cy="{y - 4}" r="4" fill="{col}"/>'
            f'<text x="42" y="{y}" font-family="{SANS}" font-size="13" font-weight="600" fill="#CBD5E1">{escape(k)}</text>'
            f'<text x="312" y="{y}" text-anchor="end" font-family="{MONO}" font-size="13.5" font-weight="700" fill="#F8FAFC">{escape(v)}</text>'
        )

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 495 195" width="495" height="195">
  <defs>
    <linearGradient id="ovBg" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#0E1525"/>
      <stop offset="100%" stop-color="#080C15"/>
    </linearGradient>
    <radialGradient id="ovAura" cx="85%" cy="55%" r="55%">
      <stop offset="0%" stop-color="#22C57E" stop-opacity="0.16"/>
      <stop offset="100%" stop-color="#22C57E" stop-opacity="0"/>
    </radialGradient>
    <linearGradient id="ovRim" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#FFFFFF" stop-opacity="0.42"/>
      <stop offset="32%" stop-color="#22C57E" stop-opacity="0.36"/>
      <stop offset="68%" stop-color="#FFFFFF" stop-opacity="0.10"/>
      <stop offset="100%" stop-color="#38BDF8" stop-opacity="0.28"/>
    </linearGradient>
    <linearGradient id="ovRing" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#22C57E"/>
      <stop offset="100%" stop-color="#38BDF8"/>
    </linearGradient>
  </defs>
  <rect x="0.8" y="0.8" width="493.4" height="193.4" rx="16" fill="url(#ovBg)" stroke="url(#ovRim)" stroke-width="1.35"/>
  <rect x="0.8" y="0.8" width="493.4" height="193.4" rx="16" fill="url(#ovAura)"/>

  <text x="24" y="34" font-family="{SANS}" font-size="16" font-weight="800" fill="#6EE7B7">GitHub Overview</text>
  <rect x="406" y="17" width="66" height="22" rx="11" fill="#22C57E" fill-opacity="0.15" stroke="#22C57E" stroke-opacity="0.45" stroke-width="1"/>
  <text x="439" y="31.5" text-anchor="middle" font-family="{SANS}" font-size="10" font-weight="800" fill="#6EE7B7">LIVE SVG</text>
  <line x1="24" y1="47" x2="322" y2="47" stroke="#FFFFFF" stroke-opacity="0.08" stroke-width="1"/>

  {chr(10).join(row_svg)}

  <g transform="translate(410 112)">
    <circle cx="0" cy="0" r="42" fill="none" stroke="#1E293B" stroke-width="7"/>
    <circle cx="0" cy="0" r="42" fill="none" stroke="url(#ovRing)" stroke-width="7" stroke-linecap="round" stroke-dasharray="212 264" stroke-dashoffset="0" transform="rotate(-90)">
      <animate attributeName="stroke-dashoffset" from="212" to="0" begin="0s" dur="1.15s" fill="freeze"/>
    </circle>
    <text x="0" y="-3" text-anchor="middle" font-family="{SANS}" font-size="23" font-weight="800" fill="#F8FAFC">{m["year_contribs"]}</text>
    <text x="0" y="15" text-anchor="middle" font-family="{SANS}" font-size="10" font-weight="700" fill="#7DD3FC">1Y PULSE</text>
  </g>
</svg>"""
    write_svg(out_dir, "live-overview.svg", svg)


def render_languages(out_dir: str, m: dict) -> None:
    items = m["lang_bytes"].most_common(6)
    total = sum(v for _, v in items) or 1
    bar_x = 24.0
    bar_w = 447.0
    segs = []
    legends = []

    row_step = 34 if len(items) <= 4 else 30
    top_y = 104 if len(items) <= 4 else 96
    for i, (lang, val) in enumerate(items):
        pct = (val / total) * 100.0
        col = LANG_COLORS.get(lang, "#94A3B8")
        sw = max(4.0, (val / total) * bar_w)
        segs.append(f'<rect x="{bar_x:.1f}" y="58" width="{sw:.1f}" height="10" fill="{col}"/>')
        bar_x += sw

        col_idx = i % 2
        row_idx = i // 2
        lx = 24 + col_idx * 232
        ly = top_y + row_idx * row_step
        legends.append(
            f'<circle cx="{lx + 6}" cy="{ly - 4}" r="5" fill="{col}"/>'
            f'<text x="{lx + 19}" y="{ly}" font-family="{SANS}" font-size="13" font-weight="700" fill="#E2E8F0">{escape(lang)}</text>'
            f'<text x="{lx + 212}" y="{ly}" text-anchor="end" font-family="{MONO}" font-size="12.5" font-weight="600" fill="#94A3B8">{pct:.1f}%</text>'
        )

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 495 195" width="495" height="195">
  <defs>
    <linearGradient id="lgBg" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#0E1525"/>
      <stop offset="100%" stop-color="#080C15"/>
    </linearGradient>
    <linearGradient id="lgRim" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#FFFFFF" stop-opacity="0.42"/>
      <stop offset="32%" stop-color="#38BDF8" stop-opacity="0.34"/>
      <stop offset="68%" stop-color="#FFFFFF" stop-opacity="0.10"/>
      <stop offset="100%" stop-color="#22C57E" stop-opacity="0.26"/>
    </linearGradient>
    <clipPath id="barClip">
      <rect x="24" y="58" width="447" height="10" rx="5"/>
    </clipPath>
  </defs>
  <rect x="0.8" y="0.8" width="493.4" height="193.4" rx="16" fill="url(#lgBg)" stroke="url(#lgRim)" stroke-width="1.35"/>
  <text x="24" y="34" font-family="{SANS}" font-size="16" font-weight="800" fill="#6EE7B7">Most Used Languages</text>
  <rect x="366" y="17" width="106" height="22" rx="11" fill="#38BDF8" fill-opacity="0.14" stroke="#38BDF8" stroke-opacity="0.4" stroke-width="1"/>
  <text x="419.0" y="31.5" text-anchor="middle" font-family="{SANS}" font-size="10" font-weight="800" fill="#7DD3FC">CODE RATIO</text>

  <rect x="24" y="58" width="447" height="10" rx="5" fill="#1E293B"/>
  <g clip-path="url(#barClip)">{"".join(segs)}</g>

  {chr(10).join(legends)}
</svg>"""
    write_svg(out_dir, "live-languages.svg", svg)


def render_hourly(out_dir: str, m: dict) -> None:
    counts = m["hourly_counts"]
    peak_val = max(counts) or 1
    peak_hr = counts.index(peak_val)
    bars = []
    labels = []

    chart_x = 26
    chart_y = 60
    chart_h = 92
    step = 18.8
    bar_w = 12.0

    for hr, val in enumerate(counts):
        x = chart_x + hr * step
        bh = max(4.0, (val / peak_val) * chart_h) if val > 0 else 3.0
        by = chart_y + chart_h - bh
        fill = "url(#barPeak)" if val >= peak_val * 0.65 and val > 0 else ("#38BDF8" if val > 0 else "#1E293B")
        op = "1" if val > 0 else "0.65"
        bars.append(f'<rect x="{x:.1f}" y="{by:.1f}" width="{bar_w}" height="{bh:.1f}" rx="3.5" fill="{fill}" fill-opacity="{op}"/>')
        if hr in (0, 6, 12, 18, 23):
            labels.append(
                f'<text x="{x + bar_w / 2:.1f}" y="174" text-anchor="middle" font-family="{MONO}" font-size="10.5" font-weight="600" fill="#64748B">{hr:02d}</text>'
            )

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 495 195" width="495" height="195">
  <defs>
    <linearGradient id="hrBg" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#0E1525"/>
      <stop offset="100%" stop-color="#080C15"/>
    </linearGradient>
    <linearGradient id="hrRim" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#FFFFFF" stop-opacity="0.42"/>
      <stop offset="32%" stop-color="#A78BFA" stop-opacity="0.36"/>
      <stop offset="68%" stop-color="#FFFFFF" stop-opacity="0.10"/>
      <stop offset="100%" stop-color="#22C57E" stop-opacity="0.28"/>
    </linearGradient>
    <linearGradient id="barPeak" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="#6EE7B7"/>
      <stop offset="100%" stop-color="#22C57E"/>
    </linearGradient>
  </defs>
  <rect x="0.8" y="0.8" width="493.4" height="193.4" rx="16" fill="url(#hrBg)" stroke="url(#hrRim)" stroke-width="1.35"/>
  <text x="24" y="34" font-family="{SANS}" font-size="16" font-weight="800" fill="#6EE7B7">Commit Rhythm (IST)</text>
  <rect x="336" y="17" width="136" height="22" rx="11" fill="#A78BFA" fill-opacity="0.16" stroke="#A78BFA" stroke-opacity="0.45" stroke-width="1"/>
  <text x="404.0" y="31.5" text-anchor="middle" font-family="{SANS}" font-size="10" font-weight="800" fill="#DDD6FE">PEAK · {peak_hr:02d}:00 IST</text>

  <line x1="24" y1="152" x2="471" y2="152" stroke="#FFFFFF" stroke-opacity="0.09" stroke-width="1"/>
  {"".join(bars)}
  {"".join(labels)}
</svg>"""
    write_svg(out_dir, "live-hourly.svg", svg)


def render_activity(out_dir: str, m: dict) -> None:
    series = m["month_series"]
    max_v = max(v for _, v in series) or 1
    total_v = sum(v for _, v in series)

    x0, y0 = 64.0, 62.0
    gw, gh = 1090.0, 112.0
    pts = []
    for i, (ym, val) in enumerate(series):
        x = x0 + (i / (len(series) - 1)) * gw
        y = y0 + gh - (val / max_v) * gh
        pts.append((x, y, ym, val))

    path_d = f"M {pts[0][0]:.1f} {pts[0][1]:.1f}"
    for i in range(len(pts) - 1):
        x1, y1 = pts[i][0], pts[i][1]
        x2, y2 = pts[i + 1][0], pts[i + 1][1]
        cx = (x1 + x2) / 2.0
        path_d += f" C {cx:.1f} {y1:.1f}, {cx:.1f} {y2:.1f}, {x2:.1f} {y2:.1f}"

    area_d = path_d + f" L {pts[-1][0]:.1f} {y0 + gh:.1f} L {pts[0][0]:.1f} {y0 + gh:.1f} Z"
    dots = []
    xlabels = []
    for x, y, ym, val in pts:
        mon = datetime.strptime(ym, "%Y-%m").strftime("%b '%y")
        if val == max_v and val > 0:
            dots.append(
                f'<circle cx="{x:.1f}" cy="{y:.1f}" r="6.5" fill="#22C57E" fill-opacity="0.24">'
                f'<animate attributeName="r" values="4.5;8;4.5" dur="2.5s" repeatCount="indefinite"/>'
                f'<animate attributeName="fill-opacity" values="0.35;0.08;0.35" dur="2.5s" repeatCount="indefinite"/>'
                f'</circle>'
            )
        dots.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4" fill="#0B101C" stroke="#6EE7B7" stroke-width="2"/>')
        xlabels.append(
            f'<text x="{x:.1f}" y="198" text-anchor="middle" font-family="{MONO}" font-size="11" font-weight="600" fill="#64748B">{escape(mon)}</text>'
        )

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 220" width="1200" height="220">
  <defs>
    <linearGradient id="acBg" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#0E1525"/>
      <stop offset="100%" stop-color="#080C15"/>
    </linearGradient>
    <linearGradient id="acRim" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#FFFFFF" stop-opacity="0.44"/>
      <stop offset="30%" stop-color="#22C57E" stop-opacity="0.36"/>
      <stop offset="70%" stop-color="#FFFFFF" stop-opacity="0.10"/>
      <stop offset="100%" stop-color="#38BDF8" stop-opacity="0.32"/>
    </linearGradient>
    <linearGradient id="acFill" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="#22C57E" stop-opacity="0.38"/>
      <stop offset="100%" stop-color="#38BDF8" stop-opacity="0.02"/>
    </linearGradient>
    <linearGradient id="acLine" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="#38BDF8"/>
      <stop offset="50%" stop-color="#22C57E"/>
      <stop offset="100%" stop-color="#6EE7B7"/>
    </linearGradient>
  </defs>
  <rect x="0.8" y="0.8" width="1198.4" height="218.4" rx="20" fill="url(#acBg)" stroke="url(#acRim)" stroke-width="1.35"/>
  <text x="36" y="36" font-family="{SANS}" font-size="16" font-weight="800" fill="#6EE7B7">12-Month Contribution Velocity</text>
  <rect x="920" y="18" width="248" height="26" rx="13" fill="#22C57E" fill-opacity="0.14" stroke="#22C57E" stroke-opacity="0.45" stroke-width="1"/>
  <text x="1044" y="35" text-anchor="middle" font-family="{SANS}" font-size="11.5" font-weight="800" fill="#B7F4D8">{total_v} CONTRIBUTIONS · 12M</text>

  <g stroke="#FFFFFF" stroke-opacity="0.07" stroke-width="1" stroke-dasharray="4 4">
    <line x1="56" y1="62" x2="1164" y2="62"/>
    <line x1="56" y1="118" x2="1164" y2="118"/>
    <line x1="56" y1="174" x2="1164" y2="174"/>
  </g>
  <text x="44" y="66" text-anchor="end" font-family="{MONO}" font-size="10.5" fill="#64748B">{max_v}</text>
  <text x="44" y="122" text-anchor="end" font-family="{MONO}" font-size="10.5" fill="#64748B">{max_v // 2}</text>
  <text x="44" y="178" text-anchor="end" font-family="{MONO}" font-size="10.5" fill="#64748B">0</text>

  <path d="{area_d}" fill="url(#acFill)"/>
  <path d="{path_d}" fill="none" stroke="url(#acLine)" stroke-width="2.8" stroke-linecap="round" stroke-dasharray="1600" stroke-dashoffset="0">
    <animate attributeName="stroke-dashoffset" from="1600" to="0" begin="0s" dur="1.25s" fill="freeze"/>
  </path>
  {"".join(dots)}
  {"".join(xlabels)}
</svg>"""
    write_svg(out_dir, "live-activity.svg", svg)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", default=DEFAULT_OUT)
    args = parser.parse_args()
    metrics = collect_metrics()
    render_streak(args.out_dir, metrics)
    render_overview(args.out_dir, metrics)
    render_languages(args.out_dir, metrics)
    render_hourly(args.out_dir, metrics)
    render_activity(args.out_dir, metrics)
    print(
        "Generated 5 live SVGs into",
        args.out_dir,
        "| streak:",
        metrics["streaks"],
        "| 1Y:",
        metrics["year_contribs"],
    )
