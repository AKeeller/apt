"""Check routing of production installation failures without Docker."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path("scripts").resolve()))
import health_install


class ClientTests(unittest.TestCase):
    def run_clients(self, arch, failure=None):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            (root / "plan").write_text("app\towner/app\t1.0.0\tarm64\tdigest\n")
            result = {}
            with patch.object(health_install.subprocess, "check_output", return_value=arch), \
                    patch.object(health_install, "client", side_effect=failure) as call:
                health_install.clients(root, root, root, result, lambda operation: operation())
            return result, call.call_count

    def test_native_architecture(self):
        result, calls = self.run_clients("arm64")
        self.assertEqual(calls, 4)
        self.assertEqual(result, {"installation": "pass", "dependencies": "pass"})

    def test_empty_matrix_cannot_pass(self):
        self.assertEqual(self.run_clients("darwin-arm64"), ({"installation": "fail"}, 0))

    def test_bootstrap_failure_cannot_resolve_install_incident(self):
        for code, category in ((42, "dependencies"), (125, "dependencies"), (1, "installation")):
            result, _ = self.run_clients("arm64", subprocess.CalledProcessError(code, "docker"))
            self.assertEqual(result, {category: "fail"})
