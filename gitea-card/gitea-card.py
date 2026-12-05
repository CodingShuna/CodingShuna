#!/usr/bin/env python3
"""Builds one combined stats card + contribution snake (SVG) from GitHub + Gitea and uploads it to the GitHub profile repo.

Runs locally; Gitea only needs to be reachable from this machine.
Config: ~/.config/gitea-card/config.env (see config.env.example)
Usage: gitea-card.py [--dry-run OUTPUT.svg]
"""
import base64
import datetime as dt
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from xml.sax.saxutils import escape

CONFIG_PATH = os.path.expanduser("~/.config/gitea-card/config.env")

# Tokyo Night
BG, FG, MUTED, ACCENT = "#1a1b27", "#c0caf5", "#a9b1d6", "#7aa2f7"
HEAT = ["#24283b", "#2f3f6b", "#3d59a1", "#5a7ecf", "#7aa2f7"]
LANG_COLORS = {
    "TypeScript": "#3178c6", "JavaScript": "#f1e05a", "Python": "#3572A5",
    "PHP": "#4F5D95", "Java": "#b07219", "Lua": "#5b6cf0", "HTML": "#e34c26",
    "CSS": "#663399", "SCSS": "#c6538c", "Shell": "#89e051", "Go": "#00ADD8",
    "Rust": "#dea584", "C#": "#178600", "C++": "#f34b7d", "C": "#8a8f98",
    "Vue": "#41b883", "Svelte": "#ff3e00", "Kotlin": "#A97BFF", "Dart": "#00B4AB",
    "Dockerfile": "#5c8a9e", "GDScript": "#355570", "Ruby": "#c94a4a",
}
FALLBACK = ["#bb9af7", "#9ece6a", "#e0af68", "#f7768e", "#7dcfff", "#ff9e64"]


def load_config():
    cfg = {}
    if os.path.exists(CONFIG_PATH):
        with open(CONFIG_PATH) as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    cfg[k.strip()] = v.strip().strip('"').strip("'")
    cfg.update({k: v for k, v in os.environ.items() if k.startswith(("GITEA_", "GITHUB_", "CARD_"))})
    for key in ("GITEA_URL", "GITEA_USER"):
        if not cfg.get(key):
            sys.exit(f"Missing in {CONFIG_PATH}: {key}")
    cfg["GITEA_URL"] = cfg["GITEA_URL"].rstrip("/")
    cfg.setdefault("GITHUB_REPO", "CodingShuna/CodingShuna")
    cfg.setdefault("CARD_PATH", "metrics/stats.svg")
    cfg.setdefault("CARD_IGNORE_LANGS", "")
    cfg.setdefault("CARD_LANG_IGNORE_REPOS", "")
    cfg.setdefault("CARD_WAIT_SECONDS", "300")
    return cfg


def gitea(cfg, path, params=None):
    url = f"{cfg['GITEA_URL']}/api/v1{path}"
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    if cfg.get("GITEA_TOKEN"):
        req.add_header("Authorization", f"token {cfg['GITEA_TOKEN']}")
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


def wait_for_gitea(cfg):
    """Network may not be up right after boot - wait a few minutes."""
    deadline = time.time() + int(cfg["CARD_WAIT_SECONDS"])
    while True:
        try:
            gitea(cfg, "/version")
            return
        except (urllib.error.URLError, OSError) as e:
            if time.time() > deadline:
                sys.exit(f"Gitea not reachable ({e}) - giving up.")
            time.sleep(15)


def collect_gitea(cfg):
    user = cfg["GITEA_USER"]
    repos, page = [], 1
    while True:
        if cfg.get("GITEA_TOKEN"):
            batch = gitea(cfg, "/user/repos", {"page": page, "limit": 50})
        else:
            batch = gitea(cfg, f"/users/{user}/repos", {"page": page, "limit": 50})
        if not batch:
            break
        repos += batch
        page += 1
    owners = {user.lower()}
    if cfg.get("GITEA_TOKEN"):
        try:
            owners |= {o["username"].lower() for o in gitea(cfg, "/user/orgs", {"limit": 50})}
        except urllib.error.HTTPError:
            pass
    out = []
    for r in repos:
        if r["owner"]["login"].lower() not in owners or r.get("fork") or r.get("mirror"):
            continue
        langs = {}
        if not r.get("empty"):
            try:
                langs = gitea(cfg, f"/repos/{r['owner']['login']}/{r['name']}/languages")
            except urllib.error.HTTPError:
                pass
        out.append({"name": r["name"], "stars": r.get("stars_count", 0),
                    "forks": r.get("forks_count", 0), "langs": langs})

    try:
        heat_raw = gitea(cfg, f"/users/{user}/heatmap")
    except urllib.error.HTTPError:
        heat_raw = []
    days = {}
    for e in heat_raw:
        d = dt.date.fromtimestamp(e["timestamp"]).isoformat()
        days[d] = days.get(d, 0) + e["contributions"]
    return out, days


GH_REPOS_QUERY = """query($cursor: String) { viewer { repositories(first: 50, after: $cursor, isFork: false,
  ownerAffiliations: [OWNER, ORGANIZATION_MEMBER]) { pageInfo { hasNextPage endCursor }
  nodes { name stargazerCount forkCount languages(first: 20) { edges { size node { name } } } } } } }"""
GH_CAL_QUERY = """{ viewer { login contributionsCollection { contributionCalendar {
  weeks { contributionDays { date contributionCount } } } } } }"""


def gh_graphql(cfg, query, cursor=None):
    args = ["graphql", "-f", f"query={query}"]
    if cursor:
        args += ["-f", f"cursor={cursor}"]
    res = gh_api(args, cfg.get("GITHUB_TOKEN"))
    if res.returncode != 0:
        sys.exit(f"GitHub query failed: {res.stderr or res.stdout}")
    return json.loads(res.stdout)["data"]["viewer"]


def collect_github(cfg):
    repos, cursor = [], None
    while True:
        page = gh_graphql(cfg, GH_REPOS_QUERY, cursor)["repositories"]
        for n in page["nodes"]:
            repos.append({"name": n["name"], "stars": n["stargazerCount"], "forks": n["forkCount"],
                          "langs": {e["node"]["name"]: e["size"] for e in n["languages"]["edges"]}})
        if not page["pageInfo"]["hasNextPage"]:
            break
        cursor = page["pageInfo"]["endCursor"]
    viewer = gh_graphql(cfg, GH_CAL_QUERY)
    days = {d["date"]: d["contributionCount"]
            for w in viewer["contributionsCollection"]["contributionCalendar"]["weeks"]
            for d in w["contributionDays"]}
    return viewer["login"], repos, days


def collect(cfg):
    gt_repos, gt_days = collect_gitea(cfg)
    gh_user, gh_repos, gh_days = collect_github(cfg)

    # Count repos with the same name on both platforms only once
    merged = {}
    for r in gh_repos + gt_repos:
        key = r["name"].lower()
        old = merged.get(key)
        if not old or sum(r["langs"].values()) > sum(old["langs"].values()):
            if old:
                r = dict(r, stars=max(r["stars"], old["stars"]), forks=max(r["forks"], old["forks"]))
            merged[key] = r
        else:
            old["stars"], old["forks"] = max(r["stars"], old["stars"]), max(r["forks"], old["forks"])

    ignore = {l.strip().lower() for l in cfg["CARD_IGNORE_LANGS"].split(",") if l.strip()}
    skip = {n.strip().lower() for n in cfg["CARD_LANG_IGNORE_REPOS"].split(",") if n.strip()}
    langs = {}
    for key, r in merged.items():
        if key in skip:
            continue
        for name, size in r["langs"].items():
            if name.lower() not in ignore:
                langs[name] = langs.get(name, 0) + size

    days = {}
    for src in (gh_days, gt_days):
        for d, n in src.items():
            days[d] = days.get(d, 0) + n

    return {
        "user": gh_user,
        "repos": len(merged), "repos_gh": len(gh_repos), "repos_gt": len(gt_repos),
        "stars": sum(r["stars"] for r in merged.values()),
        "langs": langs,
        "days": days, "days_gh": gh_days, "days_gt": gt_days,
    }


def streaks(days, today):
    cur, d = 0, today
    if not days.get(d.isoformat()):
        d -= dt.timedelta(days=1)  # no activity yet today does not break the streak
    while days.get(d.isoformat()):
        cur += 1
        d -= dt.timedelta(days=1)
    best = run = 0
    for i in range(365, -1, -1):
        if days.get((today - dt.timedelta(days=i)).isoformat()):
            run += 1
            best = max(best, run)
        else:
            run = 0
    return cur, best


def render(data, today=None):
    today = today or dt.date.today()
    W, H, PAD = 800, 362, 28
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
        'font-family="Segoe UI, Ubuntu, Helvetica, Arial, sans-serif">',
        f'<rect width="{W}" height="{H}" rx="10" fill="{BG}"/>',
        f'<text x="{PAD}" y="42"><tspan font-size="20" font-weight="700" fill="{ACCENT}">Coding Stats</tspan>'
        f'<tspan dx="12" font-size="14" fill="{MUTED}">GitHub + Gitea · incl. private repos</tspan></text>',
    ]

    # Key figures
    since = (today - dt.timedelta(days=364)).isoformat()
    def year(src):
        return sum(v for k, v in src.items() if k >= since)
    cur, best = streaks(data["days"], today)
    stats = [
        ("Repos", data["repos"], f"GitHub {data['repos_gh']} · Gitea {data['repos_gt']}"),
        ("Contributions (12 mo.)", year(data["days"]), f"GitHub {year(data['days_gh'])} · Gitea {year(data['days_gt'])}"),
        ("Current streak", f"{cur} {'day' if cur == 1 else 'days'}", f"Longest: {best} {'day' if best == 1 else 'days'}"),
        ("Stars", data["stars"], "across all repos"),
    ]
    col = (W - 2 * PAD) / len(stats)
    for i, (label, val, sub) in enumerate(stats):
        x = PAD + i * col
        out.append(f'<text x="{x:.0f}" y="84" font-size="24" font-weight="700" fill="{FG}">{val}</text>')
        out.append(f'<text x="{x:.0f}" y="104" font-size="12" fill="{MUTED}">{escape(label)}</text>')
        out.append(f'<text x="{x:.0f}" y="121" font-size="11" fill="#565f89">{escape(sub)}</text>')

    # Language bar
    total = sum(data["langs"].values())
    top = sorted(data["langs"].items(), key=lambda kv: -kv[1])[:6]
    rest = total - sum(v for _, v in top)
    if rest > 0:
        top.append(("Other", rest))
    bar_w, y = W - 2 * PAD, 145
    out.append(f'<clipPath id="bar"><rect x="{PAD}" y="{y}" width="{bar_w}" height="10" rx="5"/></clipPath>')
    out.append(f'<rect x="{PAD}" y="{y}" width="{bar_w}" height="10" rx="5" fill="{HEAT[0]}"/>')
    x, fb = PAD, 0
    colors = []
    for name, size in top:
        if name in LANG_COLORS:
            c = LANG_COLORS[name]
        elif name == "Other":
            c = "#565f89"
        else:
            c = FALLBACK[fb % len(FALLBACK)]
            fb += 1
        colors.append(c)
        w = bar_w * size / total if total else 0
        out.append(f'<rect clip-path="url(#bar)" x="{x:.2f}" y="{y}" width="{w + 0.5:.2f}" height="10" fill="{c}"/>')
        x += w
    lcol = (W - 2 * PAD) / 4
    for i, ((name, size), c) in enumerate(zip(top, colors)):
        lx, ly = PAD + (i % 4) * lcol, 179 + (i // 4) * 20
        pct = 100 * size / total if total else 0
        out.append(f'<circle cx="{lx + 5:.0f}" cy="{ly - 4}" r="5" fill="{c}"/>')
        out.append(f'<text x="{lx + 16:.0f}" y="{ly}" font-size="12" fill="{FG}">{escape(name)} '
                   f'<tspan fill="{MUTED}">{pct:.1f}%</tspan></text>')
    if not top:
        out.append(f'<text x="{PAD}" y="179" font-size="12" fill="{MUTED}">No language data</text>')

    # Heatmap: 53 weeks, columns start on Monday
    cell, gap = 11, 3
    grid_w = 53 * (cell + gap) - gap
    gx, gy = (W - grid_w) / 2, 235
    first = today - dt.timedelta(days=today.weekday() + 52 * 7)
    peak = max([v for k, v in data["days"].items() if k >= first.isoformat()] or [0])
    last_month = None
    for w in range(53):
        for d in range(7):
            day = first + dt.timedelta(days=w * 7 + d)
            if day > today:
                continue
            n = data["days"].get(day.isoformat(), 0)
            lvl = 0 if n == 0 or peak == 0 else min(4, 1 + int(3 * n / peak))
            out.append(f'<rect x="{gx + w * (cell + gap):.0f}" y="{gy + d * (cell + gap)}" width="{cell}" '
                       f'height="{cell}" rx="2" fill="{HEAT[lvl]}"><title>{day:%b %d, %Y}: {n}</title></rect>')
            if d == 0 and day.month != last_month and w < 51:
                last_month = day.month
                mon = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][day.month - 1]
                out.append(f'<text x="{gx + w * (cell + gap):.0f}" y="{gy - 6}" font-size="10" fill="{MUTED}">{mon}</text>')

    out.append(f'<text x="{W - PAD}" y="{H - 10}" font-size="10" fill="#565f89" text-anchor="end">'
               f'updated {today:%b %d, %Y}</text>')
    out.append("</svg>")
    return "\n".join(out) + "\n"


def gh_api(args, token=None, stdin=None):
    env = dict(os.environ)
    if token:
        env["GH_TOKEN"] = token
    return subprocess.run(["gh", "api", *args], input=stdin, capture_output=True, text=True, env=env)


def upload(cfg, path, svg, digest, message):
    repo, token = cfg["GITHUB_REPO"], cfg.get("GITHUB_TOKEN")
    cur = gh_api([f"repos/{repo}/contents/{path}"], token)
    sha = None
    if cur.returncode == 0:
        info = json.loads(cur.stdout)
        sha = info["sha"]
        old = base64.b64decode(info.get("content", "")).decode(errors="ignore")
        if f"data:{digest}" in old:
            print(f"No changes - {path} not uploaded.")
            return
    body = {"message": message, "content": base64.b64encode(svg.encode()).decode()}
    if sha:
        body["sha"] = sha
    res = gh_api(["-X", "PUT", f"repos/{repo}/contents/{path}", "--input", "-"], token, json.dumps(body))
    if res.returncode != 0:
        sys.exit(f"Upload failed: {res.stderr or res.stdout}")
    print(f"Uploaded: {repo}/{path}")


# Snake colors: empty cell first, then the four activity levels
SNAKE_OUTPUTS = {
    "snake-dark.svg": "color_dots=#1f2335,#2f3f6b,#3d59a1,#5a7ecf,#7aa2f7&color_snake=#bb9af7&color_dot_border=#00000000",
    "snake-light.svg": "color_dots=#ebedf0,#c6d4f5,#93abe6,#5a7ecf,#3d59a1&color_snake=#9d7cd8&color_dot_border=#1b1f230a",
}


def snake_cells(days, today):
    """GitHub-style grid: 53 week columns, rows Sunday..Saturday, levels by quartiles."""
    start = today - dt.timedelta(days=364)
    start -= dt.timedelta(days=(start.weekday() + 1) % 7)  # back to Sunday
    window = [start + dt.timedelta(days=i) for i in range((today - start).days + 1)]
    counts = sorted(days.get(d.isoformat(), 0) for d in window if days.get(d.isoformat(), 0) > 0)
    q = [counts[int(len(counts) * f)] for f in (0.25, 0.5, 0.75)] if counts else [0, 0, 0]
    cells = []
    for i, d in enumerate(window):
        n = days.get(d.isoformat(), 0)
        level = 0 if n == 0 else 1 + sum(n > t for t in q)
        cells.append({"x": i // 7, "y": (d.weekday() + 1) % 7, "date": d.isoformat(), "count": n, "level": level})
    return cells


def render_snakes(cells):
    """Runs the locally bundled snk renderer; returns {filename: svg} or {} if unavailable."""
    bundle = os.path.expanduser("~/.local/share/gitea-card/snake.mjs")
    if not os.path.exists(bundle):
        print("Snake renderer not installed (run install.sh) - skipping snake.")
        return {}
    with tempfile.TemporaryDirectory() as tmp:
        cells_file = os.path.join(tmp, "cells.json")
        with open(cells_file, "w") as f:
            json.dump(cells, f)
        outs = [f"{os.path.join(tmp, name)}?{opts}" for name, opts in SNAKE_OUTPUTS.items()]
        res = subprocess.run(["node", bundle, cells_file, *outs], capture_output=True, text=True, timeout=300)
        if res.returncode != 0:
            print(f"Snake rendering failed: {res.stderr.strip()[-500:]}")
            return {}
        result = {}
        for name in SNAKE_OUTPUTS:
            with open(os.path.join(tmp, name)) as f:
                result[name] = f.read()
        return result


def main():
    cfg = load_config()
    wait_for_gitea(cfg)
    data = collect(cfg)
    today = dt.date.today()
    # Hash only the data, so the date alone never triggers a commit
    digest = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()[:16]
    files = {cfg["CARD_PATH"]: render(data, today).replace("</svg>", f"<!-- data:{digest} -->\n</svg>")}

    cells = snake_cells(data["days"], today)
    snake_digest = hashlib.sha256(json.dumps(cells).encode()).hexdigest()[:16]
    snake_dir = os.path.dirname(cfg["CARD_PATH"])
    for name, svg in render_snakes(cells).items():
        files[os.path.join(snake_dir, name)] = svg.replace("</svg>", f"<!-- data:{snake_digest} -->\n</svg>")

    if len(sys.argv) == 3 and sys.argv[1] == "--dry-run":
        os.makedirs(sys.argv[2], exist_ok=True)
        for path, svg in files.items():
            out = os.path.join(sys.argv[2], os.path.basename(path))
            with open(out, "w") as f:
                f.write(svg)
            print(f"Written: {out}")
        return
    for path, svg in files.items():
        is_snake = "snake" in os.path.basename(path)
        upload(cfg, path, svg, snake_digest if is_snake else digest,
               "Update contribution snake" if is_snake else "Update stats card")


if __name__ == "__main__":
    main()
