"""Offline production verifier tests."""
from hashlib import sha256
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path("scripts").resolve()))
import health


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for directory in ("config", "keyring", health.SUITE):
            (self.root / directory).mkdir(parents=True)
        self.config = "Origin: AKeeller\nArchitectures: amd64\n"
        (self.root / "config/distributions").write_text(self.config)
        (self.root / "keyring/control").write_text("Version: 2027.1\n")
        self.ring = ("Package: akeeller-archive-keyring\nVersion: 2027.1\nArchitecture: all\n"
                     "Filename: pool/main/a/akeeller-archive-keyring/akeeller-archive-keyring_2027.1_all.deb\n"
                     "Size: 1\nSHA256: " + "a" * 64)
        self.app = ("Package: app\nVersion: 1.0.0\nArchitecture: amd64\n"
                    "Filename: pool/main/a/app/app_1.0.0_amd64.deb\nSize: 2\nSHA256: " + "b" * 64)

    def verify(self, entries, corrupt=False):
        data = "\n\n".join(entries).encode()
        digest = sha256(data).hexdigest()
        sums = "".join(f" {digest} {len(data)} main/binary-amd64/{name}\n"
                       for name in ("Packages", "Release", "Packages.gz"))
        (self.root / health.SUITE / "Release").write_text(self.config + "SHA256:\n" + sums)

        def fetch(path, target):
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"x" * len(data) if corrupt else data)

        plan = "app\towner/app\t1.0.0\tamd64\t" + "b" * 64
        with patch.object(health, "fetch", fetch), patch.object(health.subprocess, "check_output", return_value=plan):
            return health.catalog(self.root, self.root)

    def test_inventory(self):
        self.assertEqual(len(self.verify([self.app, self.ring])), 2)
        for bad in ([self.app], [self.ring], [self.app, self.app, self.ring],
                    [self.app.replace("b"*64, "c"*64), self.ring],
                    [self.app.replace("/a/", "/../"), self.ring]):
            with self.assertRaises(ValueError):
                self.verify(bad)
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.verify([self.app, self.ring], corrupt=True)

    def test_signature_requires_exact_signer(self):
        (self.root / "config/signing-subkey").write_text("A" * 40)
        with patch.object(health, "fetch"), patch.object(health.subprocess, "check_output",
                return_value="[GNUPG:] VALIDSIG " + "B"*40 + " 2027"):
            with self.assertRaisesRegex(ValueError, "Unexpected signer"):
                health.signature(self.root, self.root)

    @patch("health.time.sleep")
    def test_transient_failure(self, sleep):
        with patch.object(health, "signature", side_effect=[OSError(), OSError(), True]) as op:
            self.assertTrue(health.retry(op))
        self.assertEqual(sleep.call_count, 2)
