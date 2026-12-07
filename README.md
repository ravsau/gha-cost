# gha-cost

An agent skill that cuts a GitHub Actions bill. It measures billed minutes the way GitHub counts them, then applies fixes in order.

```bash
npx skills add ravsau/gha-cost
```

Then ask: `optimize my GitHub Actions cost for owner/repo since 2026-11-01`.

You need the [gh CLI](https://cli.github.com), signed in with `gh auth login`. The skill reads your runs through it.

## Why I built it

My Actions usage went from 132 minutes in October 2026 to 2,532 minutes in November. Coding agents were pushing many small commits, mostly to five private repos, and each push started a workflow.

## The rule most people miss

GitHub rounds every job up to a whole minute ([pricing docs](https://docs.github.com/en/billing/reference/actions-runner-pricing)).

- A 10-second job bills 1 minute.
- Three jobs of 1.4, 0.9 and 2.3 minutes bill 6 minutes. The same work in one job bills 4.

So the order is: fewer runs, then fewer jobs, then cheaper runners. Faster steps only pay when they cross a minute boundary.

Three more that surprised me: the 1-core runner (`ubuntu-slim`) costs a third of the standard one, a job with no `timeout-minutes` can run for 360 minutes, and `[skip ci]` in a commit message skips the run. The skill holds all 26 fixes with when each applies.

## What it did on my repos

Measured with the included `measure.py` and the GitHub billing API, November–December 2026.

| Fix | Before | After | Status |
|---|---|---|---|
| Three check jobs merged into one | 6 billed min per check run | 4 | Measured on 4 runs |
| Faster build and smoke steps, same job count | 6.19 min per run | 6.00 | Measured: almost nothing |
| Path filters and schedule trims on three static sites | 689 min | 584 min | Projected |
| `ubuntu-slim` on four static S3+CloudFront deploys | $0.006–$0.012/run | $0.002–$0.006/run | Measured live (-50% to -67% per run) |
| Skip duplicate check on merge via `HEAD^{tree}` marker | 4 min check re-run on merge | 0s check + 1 min slim plan | Measured live (saves 4 min per clean merge) |

Real monthly numbers after a full week of runs.

## What the skill does

1. Runs `measure.py` to get billed minutes per workflow, with jobs rounded up like the bill.
2. Ranks the workflows and works on the ones that hold 80% of the minutes.
3. Applies the fixes in order: fewer runs, fewer jobs, cheaper runners.
4. Opens a pull request per repo with before and after numbers.
5. Reports the floor when a workflow cannot get cheaper, and what sets it.

## Measure your own account first

No install needed. You need the [gh CLI](https://cli.github.com), signed in. The script only reads.

```bash
curl -sO https://raw.githubusercontent.com/ravsau/gha-cost/main/skills/gha-cost/measure.py
python3 measure.py --since 2026-11-01
```

Sample output, columns trimmed:

```
me/app
  CI               1149 min    97 runs  11.8 min/run  | as one job 1069  | failed or cancelled 42  | pushes within 5 min 4
me/site
  Deploy            315 min   200 runs  1.6 min/run   | as one job 315   | failed or cancelled 8   | pushes within 5 min 50
```

**as one job**: what the same work would bill if each run were a single job.

## Want a hosted version?

If you would use a hosted dashboard that tracks this for your org, add a thumbs-up to [this issue](https://github.com/ravsau/gha-cost/issues/1).
