"""Test the privileged update boundary without GitHub credentials or network access."""
import base64
import copy
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path("scripts").resolve()))
import create_pr as writer
import update_history as history
import packages
from test_update_history import page, pull
import propose_update as pr


class ProposalTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        root = Path(work.name)
        self.enterContext(patch.object(packages, "PACKAGES", root))
        old = dict(name="example", repository="owner/project", version="1.0.0",
                   architectures={"amd64": "0" * 64})
        (root / "example.json").write_text(json.dumps(old))
        self.candidate = dict(package="example", current="1.0.0", version="1.1.0")
        manifest = dict(old, version="1.1.0", architectures={"amd64": "1" * 64, "arm64": "2" * 64})
        self.proposal = dict(current="1.0.0", manifest=manifest,
                             digest_sources={"amd64": ["github"], "arm64": ["checksums.txt"]})

    def test_description_and_single_manifest(self):
        pr.validate_proposal(self.candidate, self.proposal)
        message, addition, body = pr.describe(self.proposal, "https://github.com/owner/apt/actions/runs/42")
        self.assertEqual(message["headline"], "Update example to 1.1.0")
        self.assertEqual(addition["path"], "packages/example.json")
        self.assertEqual(json.loads(base64.b64decode(addition["contents"])), self.proposal["manifest"])
        for text in ("releases/tag/v1.1.0", "compare/v1.0.0...v1.1.0", "actions/runs/42",
                     "`amd64` | GitHub asset digest", "`arm64` | `checksums.txt`", "2" * 64):
            self.assertIn(text, body)

    def test_reject_untrusted_or_stale_proposals(self):
        for change in ({"current": "0.9.0"}, {"path": "other"}, {"digest_sources": {}},
                       {"digest_sources": {"amd64": [], "arm64": ["github"]}}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                pr.validate_proposal(self.candidate, {**self.proposal, **change})
        for change in ({"repository": "other/project"}, {"version": "1.2.0"},
                       {"architectures": {"arm64": "2" * 64}}, {"architectures": {"amd64": "bad"}},
                       {"name": "other"}):
            proposal = copy.deepcopy(self.proposal)
            proposal["manifest"].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                pr.validate_proposal(self.candidate, proposal)

    def test_reject_unsafe_branch_or_path(self):
        for name in ("../other", "example.lock", "a..b", "example."):
            with self.subTest(name=name), self.assertRaises(ValueError):
                pr.validate_proposal(dict(self.candidate, package=name), self.proposal)

    def simulate(self, width=40):
        self.base = "a" * width
        self.oid = "b" * width
        self.signature = dict(__typename="GpgSignature", state="VALID", isValid=True,
                              wasSignedByGitHub=True)
        self.initial = dict(id="repo", base={"target": {"oid": self.base}}, head=None)
        self.after = copy.deepcopy(self.initial)
        self.after["head"] = dict(id="ref", target=dict(oid=self.oid, signature=self.signature))
        self.pull = dict(state="OPEN", url="https://github.com/AKeeller/apt/pull/42", headRefOid=self.oid)
        self.api = Mock(side_effect=[
            dict(repository=self.initial), page(),
            dict(createRef={"ref": dict(id="ref", target={"oid": self.base})}),
            dict(createCommitOnBranch={"commit": {"oid": self.oid}}),
            dict(repository=self.after),
            dict(createPullRequest={"pullRequest": self.pull}),
        ])

    def publish(self):
        return writer.create_update(self.api, self.candidate, self.proposal, self.base, "42")

    def test_sha256_workflow_keeps_full_commit_ids(self):
        self.simulate(width=64)
        self.assertEqual(self.run_writer(), self.pull["url"])
        self.assertEqual(self.api.call_args_list[3].kwargs["input"]["expectedHeadOid"], self.base)
        self.assertIn(f"<!-- apt-update {self.oid} -->", self.api.call_args.kwargs["input"]["body"])

    def test_reject_partial_or_malformed_commit_ids(self):
        for oid in ("a" * 39, "a" * 41, "a" * 63, "a" * 65, "z" * 64):
            self.simulate()
            with self.subTest(oid=oid), self.assertRaisesRegex(ValueError, "base commit"):
                self.run_writer(GITHUB_SHA=oid)
            self.api.assert_not_called()

    def test_create_signed_commit_then_open_pr(self):
        self.simulate()
        self.assertEqual(self.publish(), self.pull["url"])
        calls = self.api.call_args_list
        self.assertEqual([c.args[0] for c in calls],
                         [writer.REFS, history.HISTORY, writer.CREATE_BRANCH, writer.COMMIT, writer.REFS, writer.OPEN_PR])
        self.assertEqual(calls[2].kwargs["input"], dict(repositoryId="repo", oid=self.base,
                                                      name="refs/heads/automation/update-example"))
        commit = calls[3].kwargs["input"]
        self.assertEqual(commit["expectedHeadOid"], self.base)
        self.assertEqual(commit["branch"], {"id": "ref"})
        self.assertEqual(set(commit["fileChanges"]), {"additions"})
        addition, = commit["fileChanges"]["additions"]
        self.assertEqual(addition["path"], "packages/example.json")
        self.assertEqual(json.loads(base64.b64decode(addition["contents"])), self.proposal["manifest"])
        pull = calls[5].kwargs["input"]
        self.assertEqual(pull["baseRefName"], "main")
        self.assertEqual(pull["headRefName"], "automation/update-example")
        self.assertIn("AKeeller/apt/actions/runs/42", pull["body"])

    def test_reject_invalid_proposal_before_github_access(self):
        self.simulate()
        self.proposal["current"] = "0.9.9"
        with self.assertRaisesRegex(ValueError, "Stale"):
            self.publish()
        self.api.assert_not_called()

    def test_reject_stale_main(self):
        self.simulate()
        self.initial["base"] = {"target": {"oid": self.oid}}
        with self.assertRaises(ValueError):
            self.publish()
        self.assertEqual(self.api.call_count, 1)

    def test_require_verified_github_gpg_signature_before_opening(self):
        for change in (None, {"__typename": "SshSignature"}, {"state": "INVALID"},
                       {"isValid": False}, {"wasSignedByGitHub": False}):
            self.simulate()
            self.after["head"]["target"]["signature"] = None if change is None else self.signature | change
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "GPG signature"):
                self.publish()
            self.assertEqual(self.api.call_count, 5)

    def test_detect_movement_before_and_during_pr_creation(self):
        for branch in ("base", "head"):
            self.simulate()
            self.after[branch]["target"]["oid"] = "c" * 40
            with self.assertRaisesRegex(ValueError, "Branch changed"):
                self.publish()
            self.assertEqual(self.api.call_count, 5)
        self.simulate()
        self.pull["headRefOid"] = "c" * 40
        with self.assertRaisesRegex(ValueError, "head changed"):
            self.publish()

    def existing(self, version="1.1.0", state="OPEN", marker=True):
        self.simulate()
        self.previous = "c" * 40
        self.existing_pr = pull(state, version, self.previous)
        if marker:
            self.existing_pr["body"] += f"\n<!-- apt-update {self.previous} -->"
        self.initial["head"] = dict(id="ref", target=dict(oid=self.previous, signature=self.signature))
        before = {"oid": "1" * 40, "object": {"text": json.dumps(packages.read_manifest("example"))}}
        after = {"oid": "2" * 40, "object": {"text": json.dumps(dict(self.proposal["manifest"], version=version))}}
        self.commit = dict(oid=self.previous, signature=self.signature, changedFilesIfAvailable=1,
                           author={"email": "41898282+github-actions[bot]@users.noreply.github.com"},
                           messageHeadline=f"Update example to {version}", file=after,
                           parents=dict(totalCount=1, nodes=[dict(oid=self.base, file=before)]))
        self.comparison = dict(baseTarget={"oid": self.base}, headTarget={"oid": self.previous},
                               aheadBy=1, commits={"nodes": [self.commit]})
        if version == self.candidate["version"]:
            self.after["head"]["target"]["oid"] = self.previous
            self.pull["headRefOid"] = self.previous
        self.records = [self.existing_pr] if state else []

        def respond(query, **variables):
            if query == writer.REFS:
                return dict(repository=self.initial if self.api.call_count == 1 else self.after)
            if query == history.HISTORY:
                return page(*self.records)
            if query == writer.COMPARE:
                return dict(repository={"ref": {"compare": self.comparison}})
            if query == writer.COMMIT:
                return dict(createCommitOnBranch={"commit": {"oid": self.oid}})
            key = {writer.OPEN_PR: "createPullRequest", writer.REOPEN_PR: "reopenPullRequest",
                   writer.EDIT_PR: "updatePullRequest"}[query]
            return {key: {"pullRequest": self.pull}}

        self.api = Mock(side_effect=respond)

    def mutations(self):
        return [call.args[0] for call in self.api.call_args_list if call.args[0].strip().startswith("mutation")]

    def test_existing_pr_same_proposal_is_a_noop(self):
        self.existing()
        self.assertEqual(self.publish(), self.existing_pr["url"])
        self.assertEqual(self.mutations(), [])

    def test_new_release_appends_to_verified_head_and_edits_same_pr(self):
        self.existing("1.0.5")
        self.publish()
        self.assertEqual(self.mutations(), [writer.COMMIT, writer.EDIT_PR])
        commit, = [c.kwargs["input"] for c in self.api.call_args_list if c.args[0] == writer.COMMIT]
        self.assertEqual(commit["expectedHeadOid"], self.previous)
        edit = self.api.call_args.kwargs["input"]
        self.assertEqual(edit["pullRequestId"], self.existing_pr["id"])
        self.assertEqual(edit["title"], "Update example to 1.1.0")
        self.assertIn(self.oid, edit["body"])

    def test_rejected_version_and_explicit_reconsideration(self):
        self.existing(state="CLOSED")
        self.assertIn("Skipped rejected", self.publish())
        self.assertEqual(self.mutations(), [])
        self.existing(state="CLOSED")
        writer.create_update(self.api, self.candidate, self.proposal, self.base, "42", retry=True)
        self.assertEqual(self.mutations(), [writer.REOPEN_PR])

    def test_newer_version_after_rejection(self):
        self.existing("1.0.4", "CLOSED")
        self.publish()
        self.assertEqual(self.mutations(), [writer.COMMIT, writer.OPEN_PR])

    def test_reuse_merged_ancestor_only_with_unchanged_pin(self):
        self.existing("1.0.0", "MERGED")
        self.comparison["aheadBy"] = 0
        self.comparison["commits"]["nodes"] = []
        entry = self.commit["parents"]["nodes"][0]["file"]
        self.comparison["headTarget"]["file"] = entry
        self.publish()
        self.assertEqual(self.mutations(), [writer.COMMIT, writer.OPEN_PR])

    def test_refresh_stale_report_with_earlier_head_still_in_history(self):
        self.existing()
        earlier = copy.deepcopy(self.commit)
        earlier["oid"] = "d" * 40
        earlier["messageHeadline"] = "Update example to 1.0.5"
        earlier["file"]["oid"] = "3" * 40
        earlier["file"]["object"]["text"] = json.dumps(dict(self.proposal["manifest"], version="1.0.5"))
        self.commit["parents"]["nodes"][0] = dict(oid=earlier["oid"], file=earlier["file"])
        self.comparison["aheadBy"] = 2
        self.comparison["commits"]["nodes"].append(earlier)
        self.existing_pr["body"] = f"<!-- apt-update {earlier['oid']} -->"
        self.publish()
        self.assertEqual(self.mutations(), [writer.EDIT_PR])

    def test_rejection_remains_effective_without_branch(self):
        self.existing(state="CLOSED")
        self.initial["head"] = None
        self.assertIn("Skipped rejected", self.publish())
        self.assertEqual(self.mutations(), [])

    def test_detect_reset_to_earlier_bot_commit(self):
        for width in (40, 64):
            self.existing("1.0.5")
            self.existing_pr["body"] = "<!-- apt-update " + "f" * width + " -->"
            with self.subTest(width=width), self.assertRaisesRegex(ValueError, "recorded PR head"):
                self.publish()
            self.assertEqual(self.mutations(), [])

    def test_recover_after_branch_creation(self):
        self.existing("1.0.5", None)
        self.initial["head"]["target"]["oid"] = self.base
        self.publish()
        self.assertEqual(self.mutations(), [writer.COMMIT, writer.OPEN_PR])

    def test_recover_after_commit_before_open_or_edit(self):
        for state, expected in ((None, writer.OPEN_PR), ("OPEN", writer.EDIT_PR)):
            self.existing(state=state, marker=False)
            self.publish()
            self.assertEqual(self.mutations(), [expected])

    def test_reject_foreign_changes_or_conflicting_versions(self):
        for change in ({"author": {"email": "user@example.org"}}, {"changedFilesIfAvailable": 2},
                       {"signature": None}, {"file": None}, {"parents": {"totalCount": 2}},
                       {"messageHeadline": "Manual change"}):
            self.existing("1.0.5")
            self.commit.update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.publish()
            self.assertEqual(self.mutations(), [])
        for version in ("1.1.0", "1.2.0"):
            self.existing(version)
            self.proposal["manifest"]["architectures"]["amd64"] = "3" * 64
            with self.assertRaisesRegex(ValueError, "conflicting"):
                self.publish()
            self.assertEqual(self.mutations(), [])

    def test_review_earlier_commits_and_incomplete_history(self):
        self.existing()
        self.comparison["aheadBy"] = 2
        with self.assertRaisesRegex(ValueError, "inspection limit"):
            self.publish()
        earlier = copy.deepcopy(self.commit)
        earlier["author"] = {"email": "user@example.org"}
        earlier["oid"] = "d" * 40
        self.commit["parents"]["nodes"][0]["oid"] = earlier["oid"]
        self.comparison["commits"]["nodes"].append(earlier)
        with self.assertRaisesRegex(ValueError, "Manual review"):
            self.publish()
        self.assertEqual(self.mutations(), [])

    def run_writer(self, **overrides):
        env = dict(GITHUB_REPOSITORY="AKeeller/apt", GITHUB_REF="refs/heads/main",
                   GITHUB_EVENT_NAME="schedule", GITHUB_TOKEN="dummy", GITHUB_SHA=self.base,
                   GITHUB_RUN_ID="42", UPDATE_CANDIDATE=json.dumps(self.candidate))
        with (patch.dict(os.environ, env | overrides, clear=True),
              patch.object(writer, "github", return_value=self.api),
              patch.object(sys, "stdin", io.StringIO(json.dumps(self.proposal))),
              patch.object(sys, "stdout", io.StringIO()) as result):
            writer.main()
            self.assertNotIn("GITHUB_TOKEN", os.environ)
            return result.getvalue().strip()

    def test_workflow_writer_handles_scheduled_and_manual_inputs(self):
        self.simulate()
        self.assertEqual(self.run_writer(), self.pull["url"])
        self.existing(state="CLOSED")
        self.run_writer(GITHUB_EVENT_NAME="workflow_dispatch", RECONSIDER_UPDATE="example@1.1.0")
        self.assertEqual(self.mutations(), [writer.REOPEN_PR])

    def test_workflow_writer_rejects_unexpected_context_before_api_access(self):
        for override in (dict(GITHUB_REPOSITORY="fork/apt"), dict(GITHUB_REF="refs/heads/feature"),
                         dict(GITHUB_EVENT_NAME="pull_request"), dict(GITHUB_TOKEN=""),
                         dict(RECONSIDER_UPDATE="example@1.1.0")):
            self.simulate()
            with self.subTest(override=override), self.assertRaises(ValueError):
                self.run_writer(**override)
            self.api.assert_not_called()

    def test_graphql_partial_error_is_not_success(self):
        response = dict(data={"repository": {}}, errors=[{"message": "refused"}])
        with patch.object(writer, "urlopen", return_value=io.BytesIO(json.dumps(response).encode())) as send:
            with self.assertRaisesRegex(ValueError, "CheckRefs"):
                writer.github("test-token")(writer.REFS, branch="refs/heads/test")
        request = send.call_args.args[0]
        self.assertEqual(request.get_header("Authorization"), "Bearer test-token")
        self.assertEqual(json.loads(request.data)["variables"], {"branch": "refs/heads/test"})


if __name__ == "__main__":
    unittest.main()
