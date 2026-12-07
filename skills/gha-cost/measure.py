#!/usr/bin/env python3
"""Rounded GitHub Actions runner minutes per workflow and runner type.

Round each completed job up to a whole minute. Totals measure runner time
before allowances, pricing differences, or public-repository exemptions.
Needs the gh CLI, signed in. Reads only; changes nothing.

  python3 measure.py --since 2026-11-01                 # every repo you own
  python3 measure.py --since 2026-11-01 --repo me/site  # one repo
"""
import argparse
import collections
import datetime as dt
import json
import math
import subprocess
from concurrent.futures import ThreadPoolExecutor


def gh(path):
    return json.loads(subprocess.check_output(["gh", "api", path]))


def ts(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


def pages(path, key=None):
    page = 1
    while True:
        response = gh(f"{path}&per_page=100&page={page}")
        rows = response[key] if key else response
        yield from rows
        if len(rows) < 100:
            return
        page += 1


def runner_type(job):
    labels = [label.lower() for label in job.get("labels", [])]
    name = (job.get("runner_name") or "").lower()
    if "self-hosted" in labels or any(s.startswith("codebuild-") for s in [name, *labels]):
        return "self_hosted"
    if job.get("runner_group_name") == "GitHub Actions" or name.startswith("github actions "):
        return "hosted"
    return "unknown"


def job_seconds(repo, run):
    durations = collections.defaultdict(list)
    for job in pages(f"repos/{repo}/actions/runs/{run['id']}/jobs?filter=latest", "jobs"):
        if job.get("completed_at") and job.get("started_at") and job["conclusion"] != "skipped":
            seconds = (ts(job["completed_at"]) - ts(job["started_at"])).total_seconds()
            if seconds > 0:
                durations[runner_type(job)].append(seconds)
    return durations


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", required=True, help="YYYY-MM-DD")
    ap.add_argument("--repo", action="append", help="owner/name; repeat for more. Default: every repo you own.")
    a = ap.parse_args()
    repos = a.repo or [r["full_name"] for r in pages("user/repos?affiliation=owner")]

    totals = collections.Counter()
    for repo in repos:
        try:
            runs = list(pages(f"repos/{repo}/actions/runs?created=>={a.since}", "workflow_runs"))
        except subprocess.CalledProcessError:
            continue
        if not runs:
            continue
        with ThreadPoolExecutor(8) as pool:
            run_durations = list(pool.map(lambda r: job_seconds(repo, r), runs))
        wf = collections.defaultdict(collections.Counter)
        last_push = {}
        shas = collections.defaultdict(set)
        for run, durations in sorted(zip(runs, run_durations), key=lambda p: p[0]["created_at"]):
            if not durations:
                continue
            shas[run["head_sha"]].add(run["event"])
            w = wf[run["name"]]
            minutes = {kind: sum(math.ceil(s / 60) for s in seconds)
                       for kind, seconds in durations.items()}
            w.update(minutes)
            totals.update(minutes)
            billed = minutes.get("hosted", 0)
            if not billed:
                continue
            seconds = durations["hosted"]
            w["runs"] += 1
            w["one_job"] += math.ceil(sum(seconds) / 60)      # what the same work bills as a single job
            w["longest"] = max(w["longest"], math.ceil(max(seconds) / 60))
            if max(seconds) <= 600:
                w["slim_ok"] += billed                   # every job under 10 min: could run on ubuntu-slim (15 min limit)
            if run["conclusion"] in ("failure", "cancelled"):
                w["wasted"] += billed
            if run["event"] == "push":
                t = ts(run["created_at"])
                if run["name"] in last_push and (t - last_push[run["name"]]).total_seconds() < 300:
                    w["close_pushes"] += 1               # a push within 5 minutes of the one before
                last_push[run["name"]] = t
        twice = sum(1 for e in shas.values() if {"push", "pull_request"} <= e)
        print(f"\n{repo}")
        for name, w in sorted(wf.items(), key=lambda kv: -kv[1]["hosted"]):
            print(f"  {name[:38]:38} {w['hosted']:5} GitHub-hosted min  | self-hosted/CodeBuild {w['self_hosted']} min  | unknown {w['unknown']} min")
            if not w["runs"]:
                continue
            print(f"    GitHub-hosted: {w['runs']} runs  {w['hosted'] / w['runs']:.1f} min/run"
                  f"  | as one job {w['one_job']}  | failed or cancelled {w['wasted']}  | pushes within 5 min {w['close_pushes']}"
                  f"  | longest job {w['longest']} min  | fits 1-core runner {w['slim_ok']} min")
        if twice:
            print(f"  {twice} commits ran on both pull_request and push")
    print(f"\nTOTAL since {a.since} (rounded per job)")
    print(f"  GitHub-hosted: {totals['hosted']} min")
    print(f"  Self-hosted/CodeBuild: {totals['self_hosted']} min")
    print(f"  Unknown runner: {totals['unknown']} min")


if __name__ == "__main__":
    main()
