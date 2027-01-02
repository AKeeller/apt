"""Synchronize public archive key warnings with GitHub Issues."""
from datetime import datetime, timezone
import json
import os
from urllib.request import Request, urlopen

from key_expiry import archive_keys, check

API = "https://api.github.com/repos/AKeeller/apt"
BOT = "github-actions[bot]"


def request(path, method="GET", **fields):
    data = json.dumps(fields).encode() if fields else None
    headers = {"Authorization": "Bearer " + os.environ["GITHUB_TOKEN"],
               "Content-Type": "application/json", "Accept": "application/vnd.github+json"}
    with urlopen(Request(API + path, data=data, headers=headers, method=method), timeout=30) as reply:
        return json.load(reply)


def pages(path):
    separator = "&" if "?" in path else "?"
    page = 1
    while True:
        batch = request(f"{path}{separator}per_page=100&page={page}")
        yield from batch
        if len(batch) < 100:
            return
        page += 1


def owned(item):
    return item["user"]["login"] == BOT and "pull_request" not in item


def sync(keys, now):
    # Snapshot all pages before closing anything, so pagination cannot skip issues.
    issues = [i for i in pages("/issues?state=open&creator=github-actions%5Bbot%5D") if owned(i)]
    for key in keys:
        marker = f"<!-- apt-expiry:{key.role}:"
        identity = f"{marker}{key.fingerprint}:{int(key.expires.timestamp())} -->"
        threshold = key.threshold(now)
        current = None
        for issue in issues:
            body = issue.get("body") or ""
            if body.startswith(identity):
                current = issue
            elif body.startswith(marker):
                request(f"/issues/{issue['number']}", "PATCH", state="closed")
        if threshold is None:
            continue

        reminder = f"<!-- apt-reminder:{threshold} -->"
        date = key.expires.strftime("%Y-%m-%d %H:%M UTC")
        status = "expired" if threshold == 0 else f"expires within {threshold} days"
        message = f"APT {key.role} **{status}**. Expiration time is {date}."
        if current is None:
            action = ("Renew the primary key locally and export the updated public keyring."
                      if key.role == "primary key" else
                      "Prepare a replacement signing subkey with the primary key offline. "
                      "Distribute the updated public keyring before switching "
                      "`config/signing-subkey` and the protected signing secret.")
            body = (f"{identity}\n{reminder}\n{message}\n\nFingerprint `{key.fingerprint}`\n\n"
                    f"{action} Verify the signed archive on an existing installation. "
                    "Keep private keys and recovery material out of GitHub Issues.\n\n"
                    "[Archive key documentation](https://github.com/AKeeller/apt/blob/main/"
                    "README.md#archive-keys)")
            request("/issues", "POST", title=f"APT {key.role} expiration on {date[:10]}", body=body)
        elif reminder not in current["body"]:
            path = f"/issues/{current['number']}/comments"
            if not any(owned(c) and (c.get("body") or "").startswith(reminder) for c in pages(path)):
                request(path, "POST", body=f"{reminder}\n{message}")


if __name__ == "__main__":
    keys = archive_keys()
    now = datetime.now(timezone.utc)
    expired = check(keys, now)
    # A queued or re-run workflow must never undo a newer rotation.
    if request("/git/ref/heads/main")["object"]["sha"] != os.environ["GITHUB_SHA"]:
        raise SystemExit("The main branch advanced. Run the check again on the latest commit.")
    sync(keys, now)
    raise SystemExit(int(expired))
