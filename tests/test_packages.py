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
        self.path = self.root / "example.json"
        self.asset = "example_1.2.3_arm64.deb"
        self.release = dict(tag_name="v1.2.3", draft=False, prerelease=False,
                            assets=[dict(name=self.asset), dict(name="checksums.txt")])
        self.enterContext(patch.object(packages, "PACKAGES", self.root))
        self.enterContext(patch.object(packages, "releases", return_value=self.release))
        self.enterContext(patch.object(packages, "fetch", side_effect=self.fetch))
        self.enterContext(redirect_stdout(io.StringIO()))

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

    def test_check_fails_without_stable_releases(self):
        self.pin()
        packages.releases.return_value = []
        with self.assertRaisesRegex(ValueError, "No stable"):
            packages.check_updates()


if __name__ == "__main__":
    unittest.main()
