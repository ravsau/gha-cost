import contextlib
import io
import unittest
from unittest.mock import call, patch

import measure


class MeasureTest(unittest.TestCase):
    def test_default_scans_repositories_past_first_page(self):
        repos = [{"full_name": f"me/repo{i}"} for i in range(101)]
        responses = [repos[:100], repos[100:]] + [{"workflow_runs": []}] * 101
        with patch.object(measure, "gh", side_effect=responses) as api, \
                patch("sys.argv", ["measure", "--since", "2026-11-29"]), \
                contextlib.redirect_stdout(io.StringIO()):
            measure.main()
        self.assertEqual(api.call_args_list[:2], [
            call("user/repos?affiliation=owner&per_page=100&page=1"),
            call("user/repos?affiliation=owner&per_page=100&page=2"),
        ])
        self.assertEqual(api.call_args_list[-1], call(
            "repos/me/repo100/actions/runs?created=>=2026-11-29&per_page=100&page=1"
        ))

    def test_mixed_runner_totals_and_hosted_diagnostics(self):
        run = dict(id=1, name="Build", created_at="2026-12-01T00:00:00Z",
                   head_sha="abc", event="push", conclusion="failure")
        job = dict(started_at=run["created_at"], completed_at="2026-12-01T00:01:01Z",
                   conclusion="success")
        jobs = [
            dict(job, runner_group_name="GitHub Actions"),
            dict(job, runner_name="GitHub Actions 7"),
            dict(job, labels=["codebuild-project-1-1"], runner_name="uuid"),
            dict(job, labels=["self-hosted", "ubuntu-24.04"]),
            dict(job, runner_name="codebuild-project-1"),
            dict(job, labels=["custom"]),
            dict(job, conclusion="skipped"),
            dict(job, completed_at=None),
        ]
        stdout = io.StringIO()
        with patch.object(measure, "gh", side_effect=[{"workflow_runs": [run]}, {"jobs": jobs}]), \
                patch("sys.argv", ["measure", "--since", "2026-11-29", "--repo", "me/site"]), \
                contextlib.redirect_stdout(stdout):
            measure.main()
        report = stdout.getvalue()
        self.assertIn("GitHub-hosted: 4 min", report)
        self.assertIn("Self-hosted/CodeBuild: 6 min", report)
        self.assertIn("Unknown runner: 2 min", report)
        self.assertIn("as one job 3  | failed or cancelled 4", report)
