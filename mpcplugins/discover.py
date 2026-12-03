"""Finds MPC plugin repos on GitHub by searching, then confirms each one by its releases.

Search uses GitHub's public repository search (10 searches a minute without a sign-in,
30 on GitHub's servers). A repo only counts as a plugin when a release actually carries
an MPC build (see releases.build_of).
"""
import time
from urllib.parse import quote

from .net import fetch_json

# Wide net: names, descriptions, README text and topics MPC plugin makers use.
QUERIES = [
    "mpc-vst in:name",
    "mpc-addin in:name",
    "mpc-plugin in:name",
    "mpc vst in:name,description",
    "mpc vst2 in:name,description,readme",
    "akai mpc plugin in:name,description,readme",
    "akai force plugin in:name,description,readme",
    "mpc os plugin in:description,readme",
    "mpc live plugin in:description,readme",
    "mpc one plugin in:description,readme",
    "mpc-armv7 in:readme",
    "mpc-aarch64 in:readme",
    "MPC Plugin SDK in:readme",
    "pluginList-arm in:readme",
    "VST2 Plugins MPC in:readme",
    "topic:akai-mpc",
    "topic:akai-force",
    "topic:mpc-plugin",
    "topic:mpc-vst",
    "topic:akai",
    "topic:mpc",
]


def search_repos(query, max_pages=10, pause=None):
    """All repos for one search query: {full_name: info}."""
    import os
    if pause is None:
        pause = 2.2 if os.environ.get("GITHUB_TOKEN") else 6.5   # stay under the search limit
    found = {}
    for page in range(1, max_pages + 1):
        url = "https://api.github.com/search/repositories?q=%s&per_page=100&page=%d" % (quote(query), page)
        status, data, _ = fetch_json(url)
        time.sleep(pause)
        if status != 200 or not data:
            break
        for item in data.get("items", []):
            found[item["full_name"]] = {
                "repo": item["full_name"],
                "owner": item["owner"]["login"],
                "description": item.get("description") or "",
                "topics": item.get("topics") or [],
                "stars": item.get("stargazers_count", 0),
                "fork": item.get("fork", False),
                "archived": item.get("archived", False),
                "pushed": item.get("pushed_at"),
                "homepage": item.get("homepage") or "",
                "license": (item.get("license") or {}).get("spdx_id"),
            }
        if len(data.get("items", [])) < 100:
            break
    return found


def candidates(extra_queries=(), log=print):
    """Every repo any search turns up."""
    pool = {}
    for q in list(QUERIES) + list(extra_queries):
        hits = search_repos(q)
        new = [r for r in hits if r not in pool]
        pool.update(hits)
        log("  search %-48s %4d hits, %4d new" % (q, len(hits), len(new)))
    return pool


STRONG = {"mpc-vst in:name", "mpc-addin in:name", "mpc-plugin in:name", "mpc vst in:name,description",
          "mpc vst2 in:name,description,readme", "akai mpc plugin in:name,description,readme",
          "akai force plugin in:name,description,readme", "mpc-armv7 in:readme", "mpc-aarch64 in:readme",
          "MPC Plugin SDK in:readme", "pluginList-arm in:readme", "VST2 Plugins MPC in:readme",
          "topic:akai-mpc", "topic:akai-force", "topic:mpc-plugin", "topic:mpc-vst"}


def ranked_candidates(known_owners, log=print):
    """Every search hit, best first: makers we already list, then the strong searches, then the wide ones;
    newest activity first inside each group. Forks and archived repos are left out."""
    rank = {}
    found = {}
    for q in QUERIES:
        hits = search_repos(q)
        log("  search %-48s %4d hits" % (q, len(hits)))
        for r, info in hits.items():
            found.setdefault(r, info)
            rank[r] = min(rank.get(r, 9), 1 if q in STRONG else 2)
    for base in SWEEPS:
        for field, days in (("created", SWEEP_CREATED_DAYS), ("pushed", SWEEP_PUSHED_DAYS)):
            for r, info in date_sweep(base, field, days, log=log).items():
                found.setdefault(r, info)
                rank[r] = min(rank.get(r, 9), 2)
    for r, info in owner_sweep(known_owners, log=log).items():
        found.setdefault(r, info)
        rank[r] = 0
    keep = [r for r, i in found.items() if not i.get("fork") and not i.get("archived")]
    keep.sort(key=lambda r: (rank[r], -(_ts(found[r].get("pushed")))))
    return [(r, found[r]) for r in keep]


# DATE SWEEPS: "mpc" appears in ~18,000 repo names and GitHub only returns the first 1,000 hits of any search,
# so new plugins with plain names (e.g. NoireNext/mpc-folder-sync) never showed up. Searching one date window at a
# time (split smaller whenever a window has more than 1,000 hits) reaches every repo. Every hit still has to pass the
# release check (an MPC build in its downloads), and search_seen.json means each repo is only checked again when it changes.
SWEEPS = ["mpc in:name,description", "akai in:name,description"]
SWEEP_CREATED_DAYS = 120      # new repos from the last ~4 months
SWEEP_PUSHED_DAYS = 10        # older repos that were updated lately (a first MPC build can come later)


def _count(query):
    from urllib.parse import quote
    status, data, _ = fetch_json("https://api.github.com/search/repositories?q=%s&per_page=1" % quote(query))
    return (data or {}).get("total_count", 0) if status == 200 else 0


def date_sweep(base, field, days, log=print):
    """Every repo matching `base` whose `field` (created / pushed) is in the last `days` days, split into windows under 1,000 hits."""
    import datetime, os
    pause = 2.2 if os.environ.get("GITHUB_TOKEN") else 6.5
    end = datetime.date.today(); start = end - datetime.timedelta(days=days); pool = {}
    windows = [(start, end)]
    while windows:
        a, b = windows.pop()
        q = "%s %s:%s..%s" % (base, field, a.isoformat(), b.isoformat())
        n = _count(q); time.sleep(pause)
        if n > 1000 and (b - a).days >= 1:
            mid = a + (b - a) // 2
            windows += [(a, mid), (mid + datetime.timedelta(days=1), b)]
            continue
        if n:
            pool.update(search_repos(q, max_pages=10))
    log("  sweep %-40s %-8s last %3d days: %4d repos" % (base, field, days, len(pool)))
    return pool


def _ts(iso):
    """'2026-11-18T10:00:00Z' -> a sortable number (0 if missing)."""
    return int("".join(ch for ch in (iso or "")[:19] if ch.isdigit()) or 0)


def owner_sweep(owners, log=print):
    """Every repo of the given makers (catches plugins with unusual names)."""
    pool = {}
    for owner in sorted(owners):
        hits = search_repos("user:%s" % owner, max_pages=3)
        pool.update(hits)
        log("  maker %-30s %4d repos" % (owner, len(hits)))
    return pool
