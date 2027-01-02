"""Run the daily alert lifecycle against an in-memory GitHub API."""
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path("scripts").resolve()))
import key_alerts
from key_expiry import Key, check


class AlertTests(unittest.TestCase):
    def setUp(self):
        self.issues = []
        self.comments = {}
        self.now = datetime(2027, 1, 1, tzinfo=timezone.utc)
        self.key = Key("signing subkey", "A" * 40, self.now + timedelta(days=90))
        client = patch.object(key_alerts, "request", side_effect=self.api)
        client.start()
        self.addCleanup(client.stop)

    def api(self, path, method="GET", **fields):
        route = path.split("?")[0]
        if method == "GET":
            if route == "/issues":
                return [i for i in self.issues if i["state"] == "open"]
            return self.comments[route]
        if method == "PATCH":
            self.issues[int(route.split("/")[2]) - 1].update(fields)
            return
        self.assertEqual(method, "POST")
        fields["user"] = {"login": key_alerts.BOT}
        if route == "/issues":
            number = len(self.issues) + 1
            self.issues.append(dict(fields, number=number, state="open"))
            self.comments[f"/issues/{number}/comments"] = []
        else:
            self.comments[route].append(fields)

    def test_daily_run_and_retries(self):
        key_alerts.sync([self.key], self.now - timedelta(days=1))
        self.assertFalse(self.issues)
        for day in range(93):
            for _ in range(2):
                key_alerts.sync([self.key], self.now + timedelta(days=day))
        self.assertEqual(len(self.issues), 1)
        comments = self.comments["/issues/1/comments"]
        self.assertEqual(len(comments), 5)
        for item, limit in zip(comments, [60, 30, 14, 7, 0]):
            self.assertIn(f"apt-reminder:{limit} ", item["body"])
        self.assertIn("expired", comments[-1]["body"])
        self.assertTrue(check([self.key], self.key.expires))

    def test_renewal_and_rotation_only_close_own_issues(self):
        primary = replace(self.key, role="primary key", fingerprint="B" * 40)
        key_alerts.sync([self.key, primary], self.now)
        issue = self.issues[0]
        self.issues.extend([dict(issue, number=3, user={"login": "someone"}),
                            dict(issue, number=4, pull_request={})])
        later = self.now + timedelta(days=365)
        key_alerts.sync([replace(self.key, fingerprint="C" * 40, expires=later),
                         replace(primary, expires=later)], self.now)
        self.assertEqual([i["state"] for i in self.issues], ["closed", "closed", "open", "open"])

    def test_missed_runs_and_untrusted_comments(self):
        key_alerts.sync([self.key], self.key.expires - timedelta(days=13))
        self.assertIn("within 14 days", self.issues[0]["body"])
        comments = self.comments["/issues/1/comments"]
        comments.append(dict(user={"login": "someone"}, body="<!-- apt-reminder:7 -->"))
        key_alerts.sync([self.key], self.key.expires - timedelta(days=6))
        self.assertEqual(len(comments), 2)
