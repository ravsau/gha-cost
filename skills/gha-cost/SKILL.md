---
name: gha-cost
description: "Cut a GitHub Actions bill. Measures billed minutes per workflow the way GitHub counts them (every job rounded up to a whole minute), ranks the waste, then applies fixes in order: fewer runs, fewer jobs, cheaper runners. Use when Actions minutes or the Actions bill are growing, when coding agents push many small commits, or when asked to optimize CI cost."
argument-hint: "[owner/repo, or nothing for every repo you own] [since YYYY-MM-DD]"
---

# GitHub Actions cost

Input: a repo (or every repo the user owns) and a start date.
Output: billed minutes per workflow, the fixes that apply ranked by minutes saved, a pull request per repo, and a before/after number.

## The two billing rules that decide everything

1. **Every job is rounded up to a whole minute.** "GitHub rounds the minutes and partial minutes each job uses up to the nearest whole minute." ([runner pricing](https://docs.github.com/en/billing/reference/actions-runner-pricing)) A 10-second job bills 1 minute. Three jobs of 1.4, 0.9 and 2.3 minutes bill 2 + 1 + 3 = 6. The same work in one job bills 4, because the setup steps also run once instead of three times.
2. **So a run can never bill less than 1 minute per job.** 108 one-minute deploys bill 108 minutes. No step tuning lowers that. Only fewer runs do.

Order of work follows from this: fewer runs, then fewer jobs, then cheaper runners. Faster steps only pay when they cross a minute boundary.

## Steps

1. **Measure.** Run `python3 measure.py --since <date>` (add `--repo owner/name` to limit). It needs the `gh` CLI and only reads. Save the output as the baseline.
2. **Rank.** Work on the workflows that hold 80% of the minutes. Ignore the rest.
3. **Apply the fixes below in order.** Stop at the first one that does not apply and move to the next.
4. **Open a pull request per repo** with the before and after billed minutes per run. Never push workflow changes straight to the default branch of a repo that deploys.
5. **Re-measure** after a week of real runs and report the real number, not the projection.

## Fixes, in order

Each fix names the `measure.py` column that tells you whether it applies. Source tags: **[measured]** = tested on the author's repos, numbers at the bottom. **[docs]** = from GitHub's documentation, linked.

### 1. Fewer runs

| Fix | When it applies | How |
|---|---|---|
| Batch pushes **[measured]** | "pushes within 5 min" is high. Coding agents and bots that commit one change at a time are the usual cause. | Merge locally and push once per batch. |
| Skip runs for commits that cannot change the build **[docs]** | Commits touch only logs, notes, screenshots or agent state files. | Put `[skip ci]` in the commit message. Also accepted: `[ci skip]`, `[no ci]`, `[skip actions]`, `[actions skip]`. Works for `push` and `pull_request` only. ([skip runs](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/skip-workflow-runs)) |
| Path filters **[measured]** | The build does not read every folder. | `paths` or `paths-ignore` on the trigger. For a required check, use a job-level `if:` instead: a skipped job reports "Success", a skipped workflow stays "Pending". |
| Do not test the same commit twice **[measured]** | "commits ran on both pull_request and push" is above zero, or every merged PR re-runs the full check job on `main`. | Limit `on: push` to the default branch. After all tests pass on a `pull_request`, upload build artifacts (1-day retention) plus a tiny `checked-tree-<HEAD^{tree}>` marker. On `push` to `main`, a 1-min `ubuntu-slim` plan job checks whether a successful `pull_request` run already stamped that exact `HEAD^{tree}` with live artifacts; if yes, skip the check job and deploy those artifacts via `actions/download-artifact@v4` (`run-id` + `github-token`). Any diff or missing artifact falls back to a full check. |
| Cancel superseded PR runs **[measured]** | "failed or cancelled" is low but PRs get several pushes. | `concurrency` with `cancel-in-progress: ${{ github.event_name == 'pull_request' }}`. |
| Skip draft PRs **[docs]** | Drafts get pushed to often. | `if: github.event.pull_request.draft == false` on the job. |
| Trim schedules **[measured]** | Any `cron`. Twice daily is 60 runs a month before a single push. | Run less often, or exit in the first step when the input has not changed. |
| Re-run only what failed **[docs]** | A flaky job makes people re-run whole workflows. | `gh run rerun <id> --failed`. Fix or quarantine the flaky test. |
| Group dependency PRs **[docs]** | Dependabot or Renovate opens many PRs. | Use grouped updates so ten bumps are one run. |

A merge queue does not cut runs by itself: "Merge limits do not combine `merge_group` builds." ([merge queue](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/configuring-pull-request-merges/managing-a-merge-queue))

### 2. Fewer jobs

| Fix | When it applies | How |
|---|---|---|
| Merge jobs that repeat setup **[measured]** | "as one job" is below billed minutes, or several jobs each do checkout and install. | One job. Run independent suites side by side (snippet below). |
| Fold tiny jobs into steps **[docs]** | Jobs for lint, labels, notifications or gates that take seconds. | Each one bills a full minute. Make them steps of a job that already runs. |
| Shrink the matrix **[docs]** | A matrix on pull requests. Every cell is a job, rounded up on its own. | One version on PRs, the full matrix on the default branch or nightly. Keep `fail-fast: true` (the default). |
| Do not shard to save money **[docs]** | Tests split across parallel jobs. | Sharding cuts wall time and raises billed minutes. Shard only when people are waiting. |
| Skip unused artifacts **[measured]** | Artifacts uploaded on runs where nothing downloads them. | Upload only on the runs that deploy. |

```yaml
- run: |
    (cd backend && python -m pytest tests/) > "$RUNNER_TEMP/pytest.log" 2>&1 &
    pid=$!
    npm test || fe=$?
    wait "$pid" || be=$?
    cat "$RUNNER_TEMP/pytest.log"
    exit $(( ${fe:-0} + ${be:-0} ))
```

### 3. Cheaper minutes

Prices per minute from GitHub's [price table](https://docs.github.com/en/billing/reference/actions-runner-pricing): Linux 1-core $0.002, Linux arm64 $0.005, Linux x64 $0.006, Windows $0.010, macOS $0.062. The included amount is in dollars ($12 a month on Free), so a cheaper runner stretches it.

| Fix | When it applies | How |
|---|---|---|
| 1-core runner **[measured]** | "fits 1-core runner" is high and the job needs no Docker or preinstalled Chrome. At $0.002/min (a third of `ubuntu-latest`), it stretches the $12 Free tier from 2,000 to 6,000 minutes and wins unless the job gets more than 3x slower. | `runs-on: ubuntu-slim`. 1 CPU, 5 GB RAM, container runner, 15-minute job limit. Preinstalled: Node, Python, AWS CLI, git, bash; minimal container may lack `zip` (use `python3 -m zipfile`). Test on one workflow and compare billed cost before rolling out. ([runners](https://docs.github.com/en/actions/reference/runners/github-hosted-runners)) |
| arm64 runner **[docs]** | Nothing in the job is x64-only. | Use GitHub's Linux arm64 runner label. About 17% cheaper per minute. |
| Keep work off macOS and Windows **[docs]** | Any job on those runners that could run on Linux. | macOS costs about 10x Linux. Move it to Linux or to a nightly run. |
| Leave Actions for the simplest deploys **[docs]** | A static site whose "deploy" is a file sync. | Deploy from the machine that already built it, or use the host's own build. Zero Actions minutes. |
| Self-hosted runner **[docs]** | High volume and a machine you trust with deploy credentials. | Does not draw on the included amount. Last resort for a solo account. |

### 4. Seconds, only where they cross a minute

| Fix | How |
|---|---|
| Cache dependencies **[docs]** | `cache:` on `setup-node` / `setup-python`. Caches unused for 7 days are deleted; 10 GB per repo. |
| Cache browsers and big downloads **[measured]** | Cache the Puppeteer or Playwright browser, keyed on the lockfile. |
| Shallow checkout **[docs]** | Remove `fetch-depth: 0` unless the build reads git history. |
| Fail early | Put the fastest check first so a broken commit stops in seconds. |

Check each change against the minute boundary. A job that goes from 2:50 to 2:10 still bills 3.

### 5. Safety nets

- **Set `timeout-minutes` on every job [docs].** The default is 360. One hung job can bill six hours. Use about twice the "longest job" value from `measure.py`.
- **Set a budget that stops usage [docs].** In billing settings, tick "Stop usage when budget limit is reached". ([budgets](https://docs.github.com/en/billing/how-tos/set-up-budgets))
- **Set `retention-days` on artifacts [docs].** The default is 90 days and storage is billed at $0.25 per GB a month past the included amount.

### 6. Find the floor, then stop

Floor for a workflow = runs × the whole minutes needed for checkout, install and build alone. When billed minutes are near the floor, step tuning is wasted effort. Report the floor and what sets it. Past that point the levers are fewer runs, a cheaper runner, or leaving Actions.

## Guardrails

- Never set `cancel-in-progress: true` on a deploy. A cancelled upload can leave a site half deployed.
- Keep every test command that runs today. Merging jobs must not drop a suite; make the merged step fail when any suite fails, and test that with a stand-in failing command.
- A path filter can skip a deploy the site needed. Check what the build actually reads before adding one.
- A workflow skipped by a path or branch filter leaves its required checks "Pending" ([workflow syntax](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax)). Do not path-filter a workflow that is a required check.
- Do not make a private repository public to get free minutes.
- `ubuntu-slim` runs in a container with a 15-minute limit. Do not move a job that needs Docker or runs close to 15 minutes.

## What the fixes did on the author's repos

Measured with `measure.py` and the GitHub billing API in November and December 2026, on private repos.

| Fix | Before | After | Status |
|---|---|---|---|
| Three check jobs merged into one (Vite + Python app) | 6 billed min per check run | 4 | Measured on 4 runs |
| Same workflow, November's runs replayed | 726 min | 542 min | Projected |
| Faster build and smoke steps, same job count (static tool site) | 6.19 min per run | 6.00 | Measured: almost nothing |
| Path filters and schedule trims (three static sites) | 689 min | 584 min | Projected |
| One-minute deploy, 108 runs | 108 min | 108 min | At the floor; only fewer runs or a cheaper runner help |
| `ubuntu-slim` on 4 static S3+CloudFront deploys (Astro, Python, Bash) | $0.006–$0.012/run (`ubuntu-latest`) | $0.002–$0.006/run (26–121s) | Measured live on 4 repos (-50% to -67% per run) |
| Skip duplicate check on merge via `HEAD^{tree}` marker (Vite + Python app) | 4 min check (`$0.024`) re-run on merge | 0s check (skipped) + 1 min `ubuntu-slim` plan (`$0.002`) | Measured live on merge (saves 4 min / $0.022 per clean merge) |

The lesson in the third row is the reason for the order above: making steps faster without crossing a minute boundary saves nothing.
