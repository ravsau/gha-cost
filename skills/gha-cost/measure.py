#!/usr/bin/env python3
"""Billed GitHub Actions minutes per workflow, the way GitHub counts them.

GitHub rounds every job up to a whole minute, so this script does too.
Needs the gh CLI, signed in. Reads only; changes nothing.

  python3 measure.py --since 2026-11-01                 # every repo you own
  python3 measure.py --since 2026-11-01 --repo me/site  # one repo
"""
import argparse, collections, datetime as dt, json, math, subprocess
from concurrent.futures import ThreadPoolExecutor

def gh(path):
    return json.loads(subprocess.check_output(["gh", "api", path]))

def ts(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))

def runs_of(repo, since):
    out, page = [], 1
    while True:
        got = gh(f"repos/{repo}/actions/runs?created=>={since}&per_page=100&page={page}")["workflow_runs"]
        out += got
        page += 1
        if len(got) < 100:
            return out

def job_seconds(repo, run):
    jobs = gh(f"repos/{repo}/actions/runs/{run['id']}/jobs?per_page=100")["jobs"]
    return [(ts(j["completed_at"]) - ts(j["started_at"])).total_seconds()
            for j in jobs if j.get("completed_at") and j.get("started_at") and j["conclusion"] != "skipped"]

ap = argparse.ArgumentParser()
ap.add_argument("--since", required=True, help="YYYY-MM-DD")
ap.add_argument("--repo", action="append", help="owner/name; repeat for more. Default: every repo you own.")
a = ap.parse_args()
repos = a.repo or [r["full_name"] for r in gh("user/repos?affiliation=owner&per_page=100")]

total = 0
for repo in repos:
    try:
        runs = runs_of(repo, a.since)
    except subprocess.CalledProcessError:
        continue
    if not runs:
        continue
    with ThreadPoolExecutor(8) as pool:
        secs = list(pool.map(lambda r: job_seconds(repo, r), runs))
    wf = collections.defaultdict(lambda: collections.Counter())
    last_push = {}
    shas = collections.defaultdict(set)
    for run, js in sorted(zip(runs, secs), key=lambda p: p[0]["created_at"]):
        billed = sum(math.ceil(s / 60) for s in js if s > 0)
        if not billed:
            continue
        w = wf[run["name"]]
        w["runs"] += 1
        w["billed"] += billed
        w["one_job"] += math.ceil(sum(js) / 60)      # what the same work bills as a single job
        w["longest"] = max(w["longest"], math.ceil(max(js) / 60))
        if max(js) <= 600:
            w["slim_ok"] += billed                   # every job under 10 min: could run on ubuntu-slim (15 min limit)
        if run["conclusion"] in ("failure", "cancelled"):
            w["wasted"] += billed
        shas[run["head_sha"]].add(run["event"])
        if run["event"] == "push":
            t = ts(run["created_at"])
            if run["name"] in last_push and (t - last_push[run["name"]]).total_seconds() < 300:
                w["close_pushes"] += 1               # a push within 5 minutes of the one before
            last_push[run["name"]] = t
    twice = sum(1 for e in shas.values() if {"push", "pull_request"} <= e)
    print(f"\n{repo}")
    for name, w in sorted(wf.items(), key=lambda kv: -kv[1]["billed"]):
        total += w["billed"]
        print(f"  {name[:38]:38} {w['billed']:5} min  {w['runs']:4} runs  {w['billed'] / w['runs']:.1f} min/run"
              f"  | as one job {w['one_job']}  | failed or cancelled {w['wasted']}  | pushes within 5 min {w['close_pushes']}"
              f"  | longest job {w['longest']} min  | fits 1-core runner {w['slim_ok']} min")
    if twice:
        print(f"  {twice} commits ran on both pull_request and push")
print(f"\nTOTAL {total} billed minutes since {a.since}")
