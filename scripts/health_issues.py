"""Report only trusted category names and run links, never remote error text."""
from datetime import datetime, timezone
import json
import os

from key_alerts import owned, pages, request

CATEGORIES = {
    "monitor": "Monitoring workflow",
    "signatures": "Release availability or signature",
    "indexes": "Package indexes",
    "keyring": "Public keyring",
    "packages": "Package availability or integrity",
    "website": "Website or installation instructions",
    "dependencies": "Distribution mirror or container dependency",
    "installation": "Production installation",
}


def results(outcome, raw, stable):
    if not stable:
        if outcome != "success":
            return {"monitor": "fail"}
        return {}
    checks = json.loads(raw or "{}")
    if not checks or not set(checks) <= CATEGORIES.keys() - {"monitor"}:
        raise ValueError("Invalid check categories")
    if not all(value in ("pass", "fail") for value in checks.values()):
        raise ValueError("Unexpected health result")
    if ("fail" in checks.values()) != (outcome == "failure"):
        raise ValueError("Health result disagrees with job outcome")
    return {"monitor": "pass", **checks}


def sync(checks, run, now):
    if not checks:
        print("Publication in progress. Existing issues left unchanged.")
        return
    issues = [i for i in pages("/issues?state=open&creator=github-actions%5Bbot%5D") if owned(i)]
    date = now.date().isoformat()
    link = f"[Workflow logs](https://github.com/AKeeller/apt/actions/runs/{int(run)})"
    for category in CATEGORIES:
        result = checks.get(category, "skipped")
        marker = f"<!-- apt-health:{category} -->"
        issue = next((i for i in issues if (i.get("body") or "").startswith(marker)), None)
        if result != "fail" and issue is None:
            continue
        stamp = f"<!-- apt-health:{category}:{date} -->"
        if issue is None:
            request("/issues", "POST", title=f"APT health check failed · {CATEGORIES[category]}",
                    body=f"{marker}\n{stamp}\nDetected on {date} UTC. {link}\n\n"
                         "Review the failing step and the active Pages deployment. "
                         "Run the same check again after repairing the cause.")
            continue

        path = f"/issues/{issue['number']}"
        if result == "pass":
            request(path + "/comments", "POST",
                    body=f"Recovered at {now:%Y-%m-%d %H:%M} UTC. {link}")
            request(path, "PATCH", state="closed")
        elif stamp not in issue["body"]:
            if not any(owned(c) and (c.get("body") or "").startswith(stamp)
                       for c in pages(path + "/comments")):
                note = ("Still failing" if result == "fail" else
                        "Still open. This run did not retest this check. Run the full check to verify recovery")
                request(path + "/comments", "POST", body=f"{stamp}\n{date} UTC · {note}. {link}")


if __name__ == "__main__":
    checks = results(os.environ["OUTCOME"], os.environ["CHECKS"], os.environ["STABLE"] == "true")
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as summary:
        print("## Production health", file=summary)
        if not checks:
            print("Deployment in transition. Run again after propagation.", file=summary)
        for key, status in checks.items():
            print(f"- {CATEGORIES[key]} — **{status}**", file=summary)
    sync(checks, os.environ["GITHUB_RUN_ID"], datetime.now(timezone.utc))
