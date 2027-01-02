"""Deployment selection must not follow unpublished commits."""
from datetime import datetime, timezone
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path("scripts").resolve()))
from pages_revision import revision


class PagesTests(unittest.TestCase):
    now = datetime(2027, 1, 2, 1, tzinfo=timezone.utc)

    def choose(self, states, ref="main"):
        deployments = [dict(id=i, ref=ref, sha=str(i)*64) for i in range(len(states))]
        statuses = [[dict(state=state, created_at="2027-01-02T" + time + "Z")]
                    for state, time in states]
        return revision(self.now, Mock(side_effect=[deployments, *statuses]))

    def test_failed_release_leaves_last_success_active(self):
        self.assertEqual(self.choose([("failure", "00:55:00"), ("success", "00:00:00")]), "1"*64)

    def test_transition_defers_monitoring(self):
        for state in ("in_progress", "success"):
            self.assertIsNone(self.choose([(state, "00:59:00")]))

    def test_unknown_or_stuck_deployment_fails(self):
        for state, ref in [("in_progress", "main"), ("inactive", "main"), ("success", "other")]:
            with self.assertRaises(ValueError):
                self.choose([(state, "00:01:00")], ref)
