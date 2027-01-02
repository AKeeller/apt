"""Exercise package management with real Debian metadata and no network."""
from contextlib import redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path("scripts").resolve()))
import packages


class PackageTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.repo = "owner/project"
        self.candidate = dict(package="example", current="1.2.2", version="1.2.3")
        self.path = self.root / "example.json"
        self.asset = "example_1.2.3_arm64.deb"
        self.release = dict(tag_name="v1.2.3", draft=False, prerelease=False,
                            assets=[dict(name=self.asset), dict(name="checksums.txt")])
        self.enterContext(patch.object(packages, "PACKAGES", self.root))
        self.enterContext(patch.object(packages, "releases", return_value=self.release))
        self.enterContext(patch.object(packages, "fetch", side_effect=self.fetch))
        self.enterContext(redirect_stdout(io.StringIO()))

    def test_upstream_cannot_replace_the_archive_keyring(self):
        name = "akeeller-archive-keyring"
        manifest = dict(name=name, repository=self.repo, version="1.2.3",
                        architectures={"arm64": "a" * 64})
        with self.assertRaises(ValueError):
            packages.validate(manifest, name)

    def build(self, architecture="arm64"):
        control = self.root / "pkg/DEBIAN/control"
        control.parent.mkdir(parents=True)
        control.write_text(f"""Package: example
Version: 1.2.3
Architecture: {architecture}
Maintainer: Test <test@example.invalid>
Description: Temporary test package
""")
        subprocess.run(["dpkg-deb", "--root-owner-group", "--build", self.root / "pkg", self.root / self.asset],
                       stdout=subprocess.DEVNULL, check=True)
        self.data = (self.root / self.asset).read_bytes()
        self.digest = hashlib.sha256(self.data).hexdigest()
        self.checksum = f"{self.digest}  {self.asset}\n".encode()

    def fetch(self, url, destination=None):
        if destination is None:
            self.assertTrue(url.endswith("/checksums.txt"))
            return self.checksum
        self.assertTrue(url.endswith("/" + self.asset))
        destination.write_bytes(self.data)

    def pin(self, version="1.2.2", arch="arm64"):
        self.path.write_text(json.dumps(dict(name="example", repository=self.repo,
                                             version=version, architectures={arch: "0" * 64})))
        return self.path.read_bytes()

    def add(self):
        packages.prepare("add-package", self.repo, "", "1.2.3")

    def update(self):
        packages.prepare("update-package", "", "example", "1.2.3")

    def test_add_and_reject_duplicate(self):
        self.build()
        self.add()
        self.assertEqual(packages.read_manifest("example")["architectures"], {"arm64": self.digest})
        with self.assertRaisesRegex(ValueError, "already exists"):
            self.add()

    def test_update_without_checksum_file(self):
        self.pin()
        self.build()
        self.release["assets"] = [dict(name=self.asset, digest="sha256:" + self.digest)]
        self.update()
        self.assertEqual(packages.read_manifest("example")["version"], "1.2.3")

    def test_verify_update_records_sources_without_writing(self):
        original = self.pin()
        self.build()
        asset = dict(name=self.asset, digest="sha256:" + self.digest)
        sums = dict(name="checksums.txt")
        for assets, sources in (([asset], ["github"]),
                                ([dict(name=self.asset), sums], ["checksums.txt"]),
                                ([asset, sums], ["github", "checksums.txt"])):
            with self.subTest(sources=sources):
                self.release["assets"] = assets
                result = packages.verify_update(self.candidate)
                self.assertEqual(result["current"], "1.2.2")
                self.assertEqual(result["manifest"], dict(name="example", repository=self.repo,
                                 version="1.2.3", architectures={"arm64": self.digest}))
                self.assertEqual(result["digest_sources"], {"arm64": sources})
                self.assertEqual(self.path.read_bytes(), original)
        packages.releases.assert_called_with(self.repo, "/tags/v1.2.3")

    def test_automation_requires_digest_but_manual_update_warns(self):
        original = self.pin()
        self.build()
        self.release["assets"] = [dict(name=self.asset, digest=None)]
        with self.assertRaisesRegex(ValueError, "No upstream SHA-256"):
            packages.verify_update(self.candidate)
        self.assertEqual(self.path.read_bytes(), original)
        with patch("sys.stderr", new_callable=io.StringIO) as warnings:
            self.update()
        self.assertIn("no upstream digest", warnings.getvalue())
        self.assertEqual(packages.read_manifest("example")["version"], "1.2.3")

    def test_new_architecture_also_requires_a_digest(self):
        original = self.pin()
        self.build()
        other = "example_1.2.3_i386.deb"
        self.release["assets"] = [dict(name=self.asset, digest="sha256:" + self.digest),
                                  dict(name=other)]
        packages.fetch.side_effect = lambda url, destination: destination.write_bytes(self.data)
        with self.assertRaisesRegex(ValueError, "No upstream SHA-256 digest for " + other):
            packages.verify_update(self.candidate)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(sys.stdout.getvalue(), "")

    def test_reject_stale_or_invalid_discovery_before_lookup(self):
        self.pin()
        for change in ({"current": "1.2.1"}, {"version": "1.2.2"}, {"package": "../example"},
                       {"version": None}, {"repository": "other/repo"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                packages.verify_update({**self.candidate, **change})
        packages.releases.assert_not_called()
        packages.fetch.assert_not_called()

    def test_reject_manifest_change_during_verification(self):
        self.pin()
        self.build()

        def change_pin(url, destination=None):
            self.pin(version="1.2.4")
            return self.fetch(url, destination)

        packages.fetch.side_effect = change_pin
        with self.assertRaisesRegex(ValueError, "Manifest changed"):
            packages.verify_update(self.candidate)
        self.assertEqual(packages.read_manifest("example")["version"], "1.2.4")

    def test_reject_conflicting_evidence_and_metadata(self):
        original = self.pin()
        self.build("amd64")
        asset = self.release["assets"][0]
        asset["digest"] = "sha256:" + "0" * 64
        with self.assertRaisesRegex(ValueError, "GitHub digest mismatch"):
            packages.verify_update(self.candidate)
        asset["digest"] = "sha256:" + self.digest
        with patch.object(self, "checksum", b""), self.assertRaisesRegex(ValueError, "checksum"):
            packages.verify_update(self.candidate)
        with self.assertRaisesRegex(ValueError, "metadata"):
            packages.verify_update(self.candidate)
        self.release["assets"].append(asset)
        with self.assertRaisesRegex(ValueError, "Duplicate asset"):
            packages.verify_update(self.candidate)
        self.assertEqual(self.path.read_bytes(), original)

    def test_failed_checks_preserve_pin(self):
        original = self.pin()
        self.build("amd64")
        for checksum in (b"", self.checksum * 2, b"0" * 64 + self.checksum[64:]):
            with patch.object(self, "checksum", checksum), self.assertRaisesRegex(ValueError, "checksum"):
                self.update()
        with self.assertRaisesRegex(ValueError, "metadata"):
            self.update()
        self.release["assets"][0]["digest"] = "sha256:" + "0" * 64
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            self.update()
        self.assertEqual(self.path.read_bytes(), original)

    def test_no_downgrades_or_dropped_architectures(self):
        for version in ("1.2.3", "1.2.10"):
            self.pin(version)
            with self.assertRaisesRegex(ValueError, "newer"):
                self.update()
        self.pin(arch="amd64")
        with self.assertRaisesRegex(ValueError, "Missing architectures"):
            self.update()

    def test_ambiguous_release_requires_package(self):
        assets = [self.asset, "other_1.2.3_amd64.deb", "other_1.2.3_all.deb"]
        with self.assertRaisesRegex(ValueError, "Choose PACKAGE"):
            packages.select(assets, "1.2.3", "")
        self.assertEqual(packages.select(assets, "1.2.3", "other"),
                         ("other", {"amd64": assets[1]}))

    def test_reject_unstable_and_invalid_inputs(self):
        for field in ("draft", "prerelease"):
            with patch.dict(self.release, {field: True}), self.assertRaisesRegex(ValueError, "stable"):
                self.add()
        with self.assertRaisesRegex(ValueError, "PACKAGE"):
            packages.prepare("update-package", "", "../example", "1.2.3")
        with self.assertRaisesRegex(ValueError, "REPO"):
            packages.prepare("add-package", "../repo", "", "1.2.3")

    def test_check_paginates_and_ignores_unstable_tags(self):
        original = self.pin()
        stable = dict(self.release, tag_name="v1.2.10", assets=[dict(name="example_1.2.10_arm64.deb")])
        first = [self.release] * 97 + [dict(stable, tag_name="v3.0.0", draft=True),
                                     dict(stable, tag_name="v2.0.0", prerelease=True),
                                     dict(stable, tag_name="v4.0.0-rc.1")]
        with patch.object(packages, "releases", side_effect=[first, [stable]]) as api:
            packages.check_updates()
            api.assert_called_with(self.repo, "?per_page=100&page=2")
        self.assertIn("make update-package PACKAGE=example VERSION=1.2.10", sys.stdout.getvalue())
        self.assertEqual(self.path.read_bytes(), original)
        packages.fetch.assert_not_called()

    def test_check_reports_missing_architectures_and_shares_repo_lookup(self):
        self.pin(arch="amd64")
        other = dict(packages.read_manifest("example"), name="other", version="1.2.3")
        (self.root / "other.json").write_text(json.dumps(other))
        packages.releases.return_value = [self.release]
        packages.check_updates()
        packages.releases.assert_called_once()
        self.assertIn("missing amd64", sys.stdout.getvalue())
        self.assertIn("other 1.2.3: no newer", sys.stdout.getvalue())
        self.assertNotIn("make update-package", sys.stdout.getvalue())

    def test_summary_lists_current_incomplete_and_available_releases(self):
        self.pin()
        for name, arch, version in (("current", "arm64", "1.2.3"), ("partial", "amd64", "1.2.2")):
            manifest = dict(packages.read_manifest("example"), name=name, version=version,
                            architectures={arch: "0" * 64})
            (self.root / f"{name}.json").write_text(json.dumps(manifest))
        packages.releases.return_value = [self.release]
        report = self.root / "summary.md"
        output = self.root / "outputs"
        packages.check_updates(report, output)
        fields = dict(line.split("=", 1) for line in output.read_text().splitlines())
        self.assertEqual(fields["has_updates"], "true")
        self.assertEqual(json.loads(fields["updates"]), [
            {"package": "example", "current": "1.2.2", "version": "1.2.3"}
        ])
        text = report.read_text()
        self.assertIn("[v1.2.3](https://github.com/owner/project/releases/tag/v1.2.3)", text)
        self.assertIn("| Current |", text)
        self.assertIn("Incomplete release. Missing amd64", text)
        self.assertIn("make update-package PACKAGE=example VERSION=1.2.3", text)
        self.assertEqual(text.count("make update-package"), 1)
        packages.fetch.assert_not_called()

    def test_failed_lookup_reports_other_results_and_fails_the_run(self):
        self.pin()
        other = dict(packages.read_manifest("example"), name="other", repository="owner/other")
        (self.root / "other.json").write_text(json.dumps(other))
        packages.releases.side_effect = [OSError("lookup failed"), [self.release]]
        report = self.root / "summary.md"
        output = self.root / "outputs"
        with self.assertRaisesRegex(ValueError, "example: lookup failed"):
            packages.check_updates(report, output)
        self.assertFalse(output.exists())
        text = report.read_text()
        self.assertIn("Check failed", text)
        self.assertIn("other", text)
        self.assertNotIn("lookup failed", text)

    def test_empty_update_list(self):
        self.pin("1.2.3")
        packages.releases.return_value = [self.release]
        output = self.root / "outputs"
        packages.check_updates(output=output)
        self.assertEqual(output.read_text().splitlines(), ["has_updates=false", "updates=[]"])

    def test_one_candidate_per_package_in_shared_release(self):
        self.pin()
        other = dict(packages.read_manifest("example"), name="other")
        (self.root / "other.json").write_text(json.dumps(other))
        self.release["assets"].append(dict(name="other_1.2.3_arm64.deb"))
        packages.releases.return_value = [self.release]
        output = self.root / "outputs"
        packages.check_updates(output=output)
        fields = dict(line.split("=", 1) for line in output.read_text().splitlines())
        self.assertEqual([u["package"] for u in json.loads(fields["updates"])], ["example", "other"])
        packages.releases.assert_called_once()

    def test_manual_retry_selects_only_the_named_eligible_release(self):
        self.pin()
        other = dict(packages.read_manifest("example"), name="other")
        (self.root / "other.json").write_text(json.dumps(other))
        self.release["assets"].append(dict(name="other_1.2.3_arm64.deb"))
        packages.releases.return_value = [self.release]
        output = self.root / "outputs"
        summary = self.root / "summary"
        packages.check_updates(summary, output, "other@1.2.3")
        fields = dict(line.split("=", 1) for line in output.read_text().splitlines())
        self.assertEqual(json.loads(fields["updates"]), [
            {"package": "other", "current": "1.2.2", "version": "1.2.3"}
        ])
        self.assertIn("limited to `other@1.2.3`", summary.read_text())

    def test_unknown_or_ineligible_retry_never_falls_back_to_all_updates(self):
        self.pin()
        packages.releases.return_value = [self.release]
        output = self.root / "outputs"
        for selection in ("example", "other@1.2.3", "example@1.2.2", "example@1.2.4"):
            with self.subTest(selection=selection), self.assertRaisesRegex(ValueError, "exact package"):
                packages.check_updates(output=output, selection=selection)
            self.assertFalse(output.exists())

    def test_check_fails_without_stable_releases(self):
        self.pin()
        packages.releases.return_value = []
        with self.assertRaisesRegex(ValueError, "No stable"):
            packages.check_updates()


if __name__ == "__main__":
    unittest.main()
