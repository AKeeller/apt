"""Test the privileged update boundary without GitHub credentials or network access."""
import base64
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path("scripts").resolve()))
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


if __name__ == "__main__":
    unittest.main()
