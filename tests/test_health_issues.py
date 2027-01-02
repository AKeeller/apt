"""Issue lifecycle tests with no real GitHub writes."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path("scripts").resolve()))
import health_issues as alerts


class IncidentTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2027, 1, 2, tzinfo=timezone.utc)
        self.issue = {"number": 7, "body": "<!-- apt-health:installation -->",
                      "user": {"login": "github-actions[bot]"}}

    @patch("health_issues.request")
    @patch("health_issues.pages")
    def test_one_reminder_per_day_and_recovery(self, pages, write):
        pages.return_value = []
        checks = {"installation": "fail"}
        alerts.sync(checks, 123, self.now)
        self.issue.update(write.call_args.kwargs)
        write.reset_mock()
        pages.return_value = [self.issue]
        alerts.sync(checks, 124, self.now)
        alerts.sync({"website": "pass"}, 125, self.now)
        write.assert_not_called()
        tomorrow = self.now + timedelta(days=1)
        alerts.sync(checks, 126, tomorrow)
        self.assertEqual(write.call_args.args, ("/issues/7/comments", "POST"))
        comment = dict(write.call_args.kwargs, user=self.issue["user"])
        pages.side_effect = [[self.issue], [comment], [self.issue]]
        alerts.sync(checks, 127, tomorrow)
        write.assert_called_once()
        alerts.sync({"installation": "pass"}, 128, tomorrow)
        self.assertIn("Recovered", write.call_args_list[-2].kwargs["body"])
        write.assert_called_with("/issues/7", "PATCH", state="closed")

    @patch("health_issues.request")
    @patch("health_issues.pages")
    def test_ignore_unrelated_records(self, pages, write):
        pages.return_value = [dict(self.issue, user={"login": "visitor"}),
                              dict(self.issue, pull_request={}), dict(self.issue, body="key alert")]
        alerts.sync({"installation": "pass"}, 123, self.now)
        write.assert_not_called()

    @patch("health_issues.request")
    @patch("health_issues.pages")
    def test_unchecked_incident_remains_open(self, pages, write):
        pages.side_effect = [[self.issue], []]
        alerts.sync({"website": "pass"}, 123, self.now)
        write.assert_called_once()
        self.assertIn("did not retest", write.call_args.kwargs["body"])

    def test_validate_results(self):
        self.assertEqual(alerts.results("success", "", False), {})
        self.assertEqual(alerts.results("failure", "", False), {"monitor": "fail"})
        for raw in ('{"unknown":"pass"}', '{"website":"anything"}', '{"website":"fail"}'):
            with self.assertRaises(ValueError):
                alerts.results("success", raw, True)
