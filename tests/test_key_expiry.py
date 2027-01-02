"""Exercise expiration boundaries without accessing any private keys."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path("scripts").resolve()))
from key_expiry import Key, parse_keys

SIGNER = "B" * 40
LISTING = f"""pub:-:4096:1:123:100:2000000000:::::scSC:
fpr:::::::::{"A" * 40}:
sub:e:4096:1:456:100:500:::::s:
fpr:::::::::{"C" * 40}:
sub:-:4096:1:789:100:1900000000:::::s:
fpr:::::::::{SIGNER}:
"""


class ExpiryTests(unittest.TestCase):
    def test_calendar_days_and_exact_expiry(self):
        expires = datetime(2027, 12, 27, 15, tzinfo=timezone.utc)
        key = Key("signing subkey", SIGNER, expires)
        for days, expected in [(91, None), (90, 90), (61, 90), (60, 60), (31, 60),
                               (30, 30), (14, 14), (8, 14), (7, 7), (0, 7)]:
            now = expires.replace(hour=0) - timedelta(days=days)
            self.assertEqual(key.threshold(now), expected)
        self.assertEqual(key.threshold(expires), 0)
        self.assertEqual(key.threshold(expires + timedelta(days=1)), 0)

    def test_rotation_ignores_retired_subkey(self):
        primary, active = parse_keys(LISTING, SIGNER)
        self.assertEqual(primary.fingerprint, "A" * 40)
        self.assertEqual(active.fingerprint, SIGNER)
        self.assertEqual(active.expires.timestamp(), 1900000000)
        self.assertEqual(parse_keys(LISTING, "C" * 40)[1].expires.timestamp(), 500)

    def test_display_algorithm_follows_selected_subkey(self):
        listing = LISTING.replace("4096:1:789", "255:22:789")
        primary, active = parse_keys(listing, SIGNER)
        self.assertEqual(primary.algorithm, "RSA 4096")
        self.assertEqual(active.algorithm, "EdDSA 255")
        unknown = listing.replace("255:22:789", "255:99:789")
        self.assertEqual(parse_keys(unknown, SIGNER)[1].algorithm, "OpenPGP")

    def test_invalid_keyring(self):
        for listing in ("", LISTING * 2, LISTING.replace(SIGNER, "D" * 40),
                        LISTING.replace("1900000000", ""), LISTING.replace("sub:-", "sub:r"),
                        LISTING.replace(":::::s:", ":::::e:")):
            with self.assertRaises(ValueError):
                parse_keys(listing, SIGNER)
