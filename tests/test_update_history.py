"""Offline fixtures for pull request history and update retries."""
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path("scripts").resolve()))
import update_history as history


def pull(state="OPEN", version="1.1.0", oid="b" * 40):
    commit = dict(oid=oid, messageHeadline=f"Update example to {version}")
    return dict(id="pr", url="https://github.com/AKeeller/apt/pull/42", state=state,
                title=commit["messageHeadline"], body="report", headRefOid=oid,
                baseRefName="main", author={"__typename": "Bot", "login": "github-actions"},
                headRepository={"id": "repo"}, commits={"nodes": [{"commit": commit}]})


def page(*nodes, cursor=None):
    info = dict(hasNextPage=cursor is not None, endCursor=cursor)
    return {"repository": {"pullRequests": dict(nodes=nodes, pageInfo=info)}}


class HistoryTests(unittest.TestCase):
    def lookup(self, api):
        return history.history(api, "repo", "automation/update-example", "example", "1.1.0")

    def test_paginated_rejection_survives_title_edit(self):
        closed = pull("CLOSED")
        closed["title"] = "Declined by maintainer"
        api = Mock(side_effect=[page(pull("CLOSED", "1.0.1"), cursor="next"), page(closed)])
        self.assertEqual(self.lookup(api), (None, closed, None))
        self.assertEqual(api.call_args.kwargs["cursor"], "next")

    def test_merged_other_versions_and_forks_do_not_block(self):
        fork = dict(pull(), headRepository={"id": "fork"})
        api = Mock(return_value=page(fork, pull("MERGED"), pull("CLOSED", "1.0.9")))
        self.assertEqual(self.lookup(api), (None, None, pull("MERGED")))

    def test_protect_human_or_retargeted_pr(self):
        for other in (dict(pull(), author={"__typename": "User", "login": "github-actions"}),
                      dict(pull(), baseRefName="other")):
            with self.assertRaisesRegex(ValueError, "Unexpected open"):
                self.lookup(Mock(return_value=page(other)))

    def test_reconsider_only_on_manual_exact_match(self):
        candidate = {"package": "example", "version": "1.1.0"}
        for selection in ("", "example@1.2.0", "different@1.1.0"):
            self.assertFalse(history.reconsider(candidate, "workflow_dispatch", selection))
        self.assertTrue(history.reconsider(candidate, "workflow_dispatch", "example@1.1.0"))
        with self.assertRaises(ValueError):
            history.reconsider(candidate, "schedule", "example@1.1.0")
