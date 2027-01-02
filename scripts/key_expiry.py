"""Check the archive's public primary key and configured signing subkey offline."""
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

THRESHOLDS = (7, 14, 30, 60, 90)


@dataclass(frozen=True)
class Key:
    role: str
    fingerprint: str
    expires: datetime
    algorithm: str = "OpenPGP"

    def threshold(self, now):
        if now >= self.expires:
            return 0
        # Warn by UTC calendar day, but only report expiry at the exact instant.
        days = (self.expires.date() - now.date()).days
        return next((limit for limit in THRESHOLDS if days <= limit), None)


def parse_keys(listing, signer):
    """Ignore retired and future subkeys during a planned rotation."""
    records = iter(line.split(":") for line in listing.splitlines())
    keys = {}
    for row in records:
        if row[0] not in ("pub", "sub"):
            continue
        fingerprint = next(records, [])
        if (len(row) < 12 or len(fingerprint) < 10 or fingerprint[0] != "fpr"
                or not re.fullmatch("[A-F0-9]{40}", fingerprint[9])):
            raise ValueError("Invalid archive key record")
        primary = row[0] == "pub"
        if not primary and fingerprint[9] != signer:
            continue
        role = "primary key" if primary else "signing subkey"
        if role in keys or row[1] in ("r", "d", "i") or "D" in row[11]:
            raise ValueError(f"Duplicate or unusable {role}")
        if not primary and "s" not in row[11]:
            raise ValueError("Configured subkey cannot sign")
        if not row[6].isdigit() or int(row[6]) == 0:
            raise ValueError(f"Missing expiration for {role}")
        # GnuPG colon output identifies the public-key algorithm and size.
        algorithm = {"1": "RSA", "3": "RSA", "17": "DSA", "19": "ECDSA",
                     "22": "EdDSA", "27": "Ed25519", "28": "Ed448"}.get(row[3])
        # A new algorithm must not interrupt expiration notifications.
        label = f"{algorithm} {row[2]}" if algorithm and row[2].isdigit() else "OpenPGP"
        keys[role] = Key(role, fingerprint[9], datetime.fromtimestamp(int(row[6]), timezone.utc),
                         label)
    if len(keys) != 2:
        raise ValueError("Expected one primary key and the configured signing subkey")
    return list(keys.values())


def read_keys(keyring, signer):
    with TemporaryDirectory() as home:
        listing = subprocess.check_output([
            "gpg", "--no-options", "--batch", "--homedir", home, "--with-colons",
            "--show-keys", keyring,
        ], text=True)
    return parse_keys(listing, signer)


def archive_keys():
    return read_keys("keys/akeeller-archive-keyring.gpg", Path("config/signing-subkey").read_text().strip())


def check(keys, now):
    expired = False
    for key in keys:
        threshold = key.threshold(now)
        status = "expired" if threshold == 0 else (f"within {threshold} days" if threshold else "OK")
        print(f"{key.role} {key.fingerprint} · {key.expires.isoformat()} · {status}")
        expired |= threshold == 0
    return expired


if __name__ == "__main__":
    raise SystemExit(int(check(archive_keys(), datetime.now(timezone.utc))))
