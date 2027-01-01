"""Test the privileged update boundary without GitHub credentials or network access."""
import base64
import copy
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path("scripts").resolve()))
import create_pr as writer
import packages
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

    def simulate(self):
        self.base = "a" * 40
        self.oid = "b" * 40
        self.signature = dict(__typename="GpgSignature", state="VALID", isValid=True,
                              wasSignedByGitHub=True)
        self.initial = dict(id="repo", base={"target": {"oid": self.base}}, head=None)
        self.after = copy.deepcopy(self.initial)
        self.after["head"] = dict(id="ref", target=dict(oid=self.oid, signature=self.signature))
        self.pull = dict(url="https://github.com/AKeeller/apt/pull/42", headRefOid=self.oid)
        self.api = Mock(side_effect=[
            dict(repository=self.initial),
            dict(createRef={"ref": dict(id="ref", target={"oid": self.base})}),
            dict(createCommitOnBranch={"commit": {"oid": self.oid}}),
            dict(repository=self.after),
            dict(createPullRequest={"pullRequest": self.pull}),
        ])

    def publish(self):
        return writer.create_update(self.api, self.candidate, self.proposal, self.base, "42")

    def test_create_signed_commit_then_open_pr(self):
        self.simulate()
        self.assertEqual(self.publish(), self.pull["url"])
        calls = self.api.call_args_list
        self.assertEqual([c.args[0] for c in calls],
                         [writer.REFS, writer.CREATE_BRANCH, writer.COMMIT, writer.REFS, writer.OPEN_PR])
        self.assertEqual(calls[1].kwargs["input"], dict(repositoryId="repo", oid=self.base,
                                                      name="refs/heads/automation/update-example"))
        commit = calls[2].kwargs["input"]
        self.assertEqual(commit["expectedHeadOid"], self.base)
        self.assertEqual(commit["branch"], {"id": "ref"})
        self.assertEqual(set(commit["fileChanges"]), {"additions"})
        addition, = commit["fileChanges"]["additions"]
        self.assertEqual(addition["path"], "packages/example.json")
        self.assertEqual(json.loads(base64.b64decode(addition["contents"])), self.proposal["manifest"])
        pull = calls[4].kwargs["input"]
        self.assertEqual(pull["baseRefName"], "main")
        self.assertEqual(pull["headRefName"], "automation/update-example")
        self.assertIn("AKeeller/apt/actions/runs/42", pull["body"])

    def test_reject_invalid_proposal_before_github_access(self):
        self.simulate()
        self.proposal["current"] = "0.9.9"
        with self.assertRaisesRegex(ValueError, "Stale"):
            self.publish()
        self.api.assert_not_called()

    def test_never_replace_existing_branch_or_use_stale_main(self):
        for changed in ("head", "base"):
            self.simulate()
            self.initial[changed] = {"target": {"oid": self.oid}}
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
            self.assertEqual(self.api.call_count, 4)

    def test_detect_movement_before_and_during_pr_creation(self):
        for branch in ("base", "head"):
            self.simulate()
            self.after[branch]["target"]["oid"] = "c" * 40
            with self.assertRaisesRegex(ValueError, "Branch changed"):
                self.publish()
            self.assertEqual(self.api.call_count, 4)
        self.simulate()
        self.pull["headRefOid"] = "c" * 40
        with self.assertRaisesRegex(ValueError, "head changed"):
            self.publish()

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
