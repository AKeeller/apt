"""Identify the active Pages revision independently of pending commits on main."""
from datetime import datetime, timezone
import json
import os
import re
import sys
import time
from urllib.request import Request, urlopen

from health import retry

API = "https://api.github.com/repos/AKeeller/apt/deployments"


def read(path):
    headers = {"Accept": "application/vnd.github+json"}
    if os.getenv("GITHUB_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
    with urlopen(Request(API + path, headers=headers), timeout=20) as response:
        return json.load(response)


def revision(now, request=read):
    # A failed deployment leaves the previous successful release serving traffic.
    deployments = request("?environment=github-pages&per_page=100")
    for item in deployments:
        status = request(f"/{int(item['id'])}/statuses?per_page=1")
        latest = status[0] if status else item
        state = latest.get("state", "pending")
        age = (now - datetime.fromisoformat(latest["created_at"].replace("Z", "+00:00"))).total_seconds()
        if state in ("failure", "error", "inactive"):
            continue
        if state != "success":
            if age > 1800:
                raise ValueError("Pages deployment has not settled within 30 minutes")
            return None
        if item["ref"] not in ("main", "refs/heads/main") or not re.fullmatch(
                r"[a-f0-9]{40}(?:[a-f0-9]{24})?", item["sha"]):
            raise ValueError("Unexpected Pages deployment source")
        # Give Pages caches time to converge after a successful publication.
        return item["sha"] if age >= 180 else None
    raise ValueError("No active successful Pages deployment found")


def main():
    before = sys.argv[1] if len(sys.argv) > 1 else None
    current = retry(lambda: revision(datetime.now(timezone.utc)))
    if not before and current is None:
        print("Waiting for Pages propagation", flush=True)
        for _ in range(7):
            time.sleep(30)
            current = retry(lambda: revision(datetime.now(timezone.utc)))
            if current:
                break
    if not current or (before and current != before):
        print("::warning::Deployment in transition. Defer incidents and rerun after publication.")
        return
    print(f"Active Pages commit {current}")
    if os.getenv("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as out:
            print("revision=" + current, file=out)


if __name__ == "__main__":
    main()
