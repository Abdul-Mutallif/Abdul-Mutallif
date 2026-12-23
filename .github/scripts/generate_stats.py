"""Generate self-hosted Obsidian Glass telemetry SVGs for Abdul-Mutallif."""

import json
import os
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import datetime, timedelta, timezone
from html import escape

USERNAME = os.environ.get("GITHUB_USER", "Abdul-Mutallif")
TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()
OUT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "assets"))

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
    if TOKEN:
        headers["Authorization"] = f"Bearer {TOKEN}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_graphql_summary():
    if not TOKEN:
        return None
    query = """
    query($login: String!) {
      user(login: $login) {
        createdAt
        followers { totalCount }
        repositories(first: 100, ownerAffiliations: OWNER, isFork: false) {
          totalCount
          nodes {
            name
            stargazerCount
          }
        }
        contributionsCollection {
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
    body = json.dumps({"query": query, "variables": {"login": USERNAME}}).encode("utf-8")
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
        return json.loads(resp.read().decode("utf-8")).get("data", {}).get("user")


def collect_metrics():
    user = api_get(f"https://api.github.com/users/{USERNAME}")
    repos = api_get(f"https://api.github.com/users/{USERNAME}/repos?per_page=100&sort=pushed")
    own_repos = [r for r in repos if not r.get("fork")]

    lang_bytes = Counter()
    total_stars = 0
    hourly_counts = [0] * 24
    monthly_counts = Counter()
    seen_shas = set()

    for repo in own_repos:
        total_stars += repo.get("stargazerCount", repo.get("stargazers_count", 0))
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
                        monthly_counts[dt.strftime("%Y-%m")] += 1
                if len(commits) < 100:
                    break
        except Exception:
            pass

    gql = fetch_graphql_summary()
    now_ist = datetime.now(IST)
    months = []
    y, m = now_ist.year, now_ist.month
    for _ in range(12):
        months.append(f"{y:04d}-{m:02d}")
        m -= 1
        if m == 0:
            m = 12
            y -= 1
    months.reverse()

    if gql:
        cc = gql["contributionsCollection"]
        cal = cc["contributionCalendar"]
        year_contribs = cal["totalContributions"]
        gql_months = Counter()
        for w in cal["weeks"]:
            for d in w["contributionDays"]:
                gql_months[d["date"][:7]] += d["contributionCount"]
        month_series = [(ym, gql_months[ym]) for ym in months]
        total_commits_1y = cc["totalCommitContributions"] + cc["restrictedContributionsCount"]
        public_repos = gql["repositories"]["totalCount"]
        followers = gql["followers"]["totalCount"]
    else:
        month_series = [(ym, monthly_counts[ym]) for ym in months]
        year_contribs = sum(v for _, v in month_series)
        total_commits_1y = len(seen_shas)
        public_repos = user.get("public_repos", len(own_repos))
        followers = user.get("followers", 0)

    created_year = (user.get("created_at") or "2022")[:4]
    return {
        "public_repos": public_repos,
        "followers": followers,
        "total_stars": total_stars,
        "year_contribs": year_contribs,
        "total_commits_seen": max(len(seen_shas), total_commits_1y),
        "created_year": created_year,
        "lang_bytes": lang_bytes,
        "hourly_counts": hourly_counts,
        "month_series": month_series,
    }


def write_svg(name: str, content: str) -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    ET.fromstring(content.encode("utf-8"))
    with open(os.path.join(OUT_DIR, name), "w", encoding="utf-8", newline="\n") as f:
        f.write(content.strip() + "\n")


def render_overview(m: dict) -> None:
    rows = [
        ("Commits Indexed", str(m["total_commits_seen"]), "#22C57E"),
        ("12-Month Activity", str(m["year_contribs"]), "#38BDF8"),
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
    <linearGradient id="ovRing" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#22C57E"/>
      <stop offset="100%" stop-color="#38BDF8"/>
    </linearGradient>
  </defs>
  <rect x="0.8" y="0.8" width="493.4" height="193.4" rx="16" fill="url(#ovBg)" stroke="#1E293B" stroke-width="1.3"/>
  <rect x="0.8" y="0.8" width="493.4" height="193.4" rx="16" fill="url(#ovAura)"/>

  <text x="24" y="34" font-family="{SANS}" font-size="16" font-weight="800" fill="#6EE7B7">GitHub Overview</text>
  <rect x="406" y="17" width="66" height="22" rx="11" fill="#22C57E" fill-opacity="0.15" stroke="#22C57E" stroke-opacity="0.45" stroke-width="1"/>
  <text x="439" y="31.5" text-anchor="middle" font-family="{SANS}" font-size="10" font-weight="800" fill="#6EE7B7">LIVE SVG</text>
  <line x1="24" y1="47" x2="322" y2="47" stroke="#FFFFFF" stroke-opacity="0.08" stroke-width="1"/>

  {chr(10).join(row_svg)}

  <g transform="translate(410 112)">
    <circle cx="0" cy="0" r="42" fill="none" stroke="#1E293B" stroke-width="7"/>
    <circle cx="0" cy="0" r="42" fill="none" stroke="url(#ovRing)" stroke-width="7" stroke-linecap="round" stroke-dasharray="212 264" transform="rotate(-90)"/>
    <text x="0" y="-3" text-anchor="middle" font-family="{SANS}" font-size="23" font-weight="800" fill="#F8FAFC">{m["total_commits_seen"]}</text>
    <text x="0" y="15" text-anchor="middle" font-family="{SANS}" font-size="10" font-weight="700" fill="#7DD3FC">COMMITS</text>
  </g>
</svg>"""
    write_svg("live-overview.svg", svg)


def render_languages(m: dict) -> None:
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
    <clipPath id="barClip">
      <rect x="24" y="58" width="447" height="10" rx="5"/>
    </clipPath>
  </defs>
  <rect x="0.8" y="0.8" width="493.4" height="193.4" rx="16" fill="url(#lgBg)" stroke="#1E293B" stroke-width="1.3"/>
  <text x="24" y="34" font-family="{SANS}" font-size="16" font-weight="800" fill="#6EE7B7">Most Used Languages</text>
  <rect x="374" y="17" width="97" height="22" rx="11" fill="#38BDF8" fill-opacity="0.14" stroke="#38BDF8" stroke-opacity="0.4" stroke-width="1"/>
  <text x="422.5" y="31.5" text-anchor="middle" font-family="{SANS}" font-size="10" font-weight="800" fill="#7DD3FC">CODE RATIO</text>

  <rect x="24" y="58" width="447" height="10" rx="5" fill="#1E293B"/>
  <g clip-path="url(#barClip)">{"".join(segs)}</g>

  {chr(10).join(legends)}
</svg>"""
    write_svg("live-languages.svg", svg)


def render_hourly(m: dict) -> None:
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
    <linearGradient id="barPeak" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="#6EE7B7"/>
      <stop offset="100%" stop-color="#22C57E"/>
    </linearGradient>
  </defs>
  <rect x="0.8" y="0.8" width="493.4" height="193.4" rx="16" fill="url(#hrBg)" stroke="#1E293B" stroke-width="1.3"/>
  <text x="24" y="34" font-family="{SANS}" font-size="16" font-weight="800" fill="#6EE7B7">Commit Rhythm (IST)</text>
  <rect x="348" y="17" width="123" height="22" rx="11" fill="#A78BFA" fill-opacity="0.16" stroke="#A78BFA" stroke-opacity="0.45" stroke-width="1"/>
  <text x="409.5" y="31.5" text-anchor="middle" font-family="{SANS}" font-size="10" font-weight="800" fill="#DDD6FE">PEAK · {peak_hr:02d}:00 IST</text>

  <line x1="24" y1="152" x2="471" y2="152" stroke="#FFFFFF" stroke-opacity="0.09" stroke-width="1"/>
  {"".join(bars)}
  {"".join(labels)}
</svg>"""
    write_svg("live-hourly.svg", svg)


def render_activity(m: dict) -> None:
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

    # Smooth Catmull-Rom-like cubic path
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
  <rect x="0.8" y="0.8" width="1198.4" height="218.4" rx="20" fill="url(#acBg)" stroke="#1E293B" stroke-width="1.3"/>
  <text x="36" y="36" font-family="{SANS}" font-size="16" font-weight="800" fill="#6EE7B7">12-Month Contribution Velocity</text>
  <rect x="974" y="18" width="194" height="26" rx="13" fill="#22C57E" fill-opacity="0.14" stroke="#22C57E" stroke-opacity="0.45" stroke-width="1"/>
  <text x="1071" y="35" text-anchor="middle" font-family="{SANS}" font-size="11.5" font-weight="800" fill="#B7F4D8">{total_v} COMMITS · LAST 12M</text>

  <g stroke="#FFFFFF" stroke-opacity="0.07" stroke-width="1" stroke-dasharray="4 4">
    <line x1="56" y1="62" x2="1164" y2="62"/>
    <line x1="56" y1="118" x2="1164" y2="118"/>
    <line x1="56" y1="174" x2="1164" y2="174"/>
  </g>
  <text x="44" y="66" text-anchor="end" font-family="{MONO}" font-size="10.5" fill="#64748B">{max_v}</text>
  <text x="44" y="122" text-anchor="end" font-family="{MONO}" font-size="10.5" fill="#64748B">{max_v // 2}</text>
  <text x="44" y="178" text-anchor="end" font-family="{MONO}" font-size="10.5" fill="#64748B">0</text>

  <path d="{area_d}" fill="url(#acFill)"/>
  <path d="{path_d}" fill="none" stroke="url(#acLine)" stroke-width="2.8" stroke-linecap="round"/>
  {"".join(dots)}
  {"".join(xlabels)}
</svg>"""
    write_svg("live-activity.svg", svg)


if __name__ == "__main__":
    metrics = collect_metrics()
    render_overview(metrics)
    render_languages(metrics)
    render_hourly(metrics)
    render_activity(metrics)
    print("Generated live SVGs:", metrics["total_commits_seen"], "commits,", dict(metrics["lang_bytes"].most_common(4)))
