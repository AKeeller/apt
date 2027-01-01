"""Create a GitHub-signed manifest commit and a review-only update pull request."""
import json
import os
import re
import sys
from urllib.request import Request, urlopen

from packages import number, read_manifest, require, validate
from update_history import history, reconsider
from propose_update import describe, validate_proposal

REPOSITORY = "AKeeller/apt"
# Git repositories use full SHA-1 or SHA-256 object IDs.
OID = r"(?:[0-9a-f]{40}|[0-9a-f]{64})"

REFS = """
query CheckRefs($branch: String!) {
  repository(owner: "AKeeller", name: "apt") {
    id
    base: ref(qualifiedName: "refs/heads/main") { target { oid } }
    head: ref(qualifiedName: $branch) {
      id
      target {
        oid
        ... on Commit {
          signature { __typename isValid state wasSignedByGitHub }
        }
      }
    }
  }
}
"""
CREATE_BRANCH = """
mutation CreateBranch($input: CreateRefInput!) {
  createRef(input: $input) { ref { id target { oid } } }
}
"""
COMMIT = """
mutation UpdateManifest($input: CreateCommitOnBranchInput!) {
  createCommitOnBranch(input: $input) { commit { oid } }
}
"""
OPEN_PR = """
mutation OpenUpdate($input: CreatePullRequestInput!) {
  createPullRequest(input: $input) { pullRequest { url headRefOid state } }
}
"""


COMPARE = """
query CheckAutomationBranch($branch: String!, $path: String!) {
  repository(owner: "AKeeller", name: "apt") {
    ref(qualifiedName: "refs/heads/main") {
      compare(headRef: $branch) {
        baseTarget { oid }
        headTarget { oid ... on Commit { file(path: $path) { object { ... on Blob { text } } } } }
        aheadBy
        commits(first: 100) {
          nodes {
            oid messageHeadline changedFilesIfAvailable
            author { email }
            signature { __typename isValid state wasSignedByGitHub }
            file(path: $path) { oid object { ... on Blob { text } } }
            parents(first: 1) {
              totalCount
              nodes { oid file(path: $path) { oid object { ... on Blob { text } } } }
            }
          }
        }
      }
    }
  }
}
"""
EDIT_PR = """
mutation EditUpdate($input: UpdatePullRequestInput!) {
  updatePullRequest(input: $input) { pullRequest { url headRefOid state } }
}
"""
REOPEN_PR = """
mutation ReconsiderUpdate($input: ReopenPullRequestInput!) {
  reopenPullRequest(input: $input) { pullRequest { url headRefOid state } }
}
"""


def github(token):
    def execute(query, **variables):
        request = Request("https://api.github.com/graphql",
                          data=json.dumps(dict(query=query, variables=variables)).encode(),
                          headers={"Authorization": f"Bearer {token}",
                                   "Content-Type": "application/json"})
        with urlopen(request, timeout=30) as response:
            result = json.load(response)
        if result.get("errors") or not result.get("data"):
            # Never log the entire response, which may contain echoed input.
            raise ValueError(f"GitHub rejected {query.split()[1].split('(')[0]}")
        return result["data"]
    return execute


def check_head(repo, base, ref_id, oid):
    head = repo["head"]
    if (repo["base"]["target"]["oid"] != base or not head or head["id"] != ref_id
            or head["target"]["oid"] != oid):
        raise ValueError("Branch changed during commit creation. Review before retrying.")
    check_signature(head["target"])


def check_signature(commit):
    oid = commit["oid"]
    signature = commit.get("signature")
    if not (signature and signature["__typename"] == "GpgSignature"
            and signature["isValid"] is True and signature["state"] == "VALID"
            and signature["wasSignedByGitHub"] is True):
        raise ValueError(f"GitHub did not confirm a valid GitHub GPG signature for {oid}")


def existing_update(api, branch, name, base, head, opened, merged):
    """Prove that every branch-only commit changes just this package's manifest."""
    comparison = api(COMPARE, branch=branch, path=f"packages/{name}.json")["repository"]["ref"]["compare"]
    if (not comparison or comparison["baseTarget"]["oid"] != base
            or comparison["headTarget"]["oid"] != head):
        raise ValueError("Cannot confirm branch comparison against current main")
    commits = {c["oid"]: c for c in comparison["commits"]["nodes"]}
    if not opened and merged and merged["headRefOid"] == head and comparison["aheadBy"] == 0:
        # A regular merge can leave the old bot branch at an ancestor of main.
        # Append only if the pinned package still matches, without resetting the ref.
        if json.loads(comparison["headTarget"]["file"]["object"]["text"]) == read_manifest(name):
            return None
    if not commits or len(commits) != comparison["aheadBy"]:
        raise ValueError("Branch has no unique commits or exceeds the 100-commit inspection limit")

    if opened:
        # A stale report is recoverable only if its recorded head is still in the chain.
        recorded = re.search(rf"<!-- apt-update ({OID}) -->", opened["body"])
        if recorded and recorded[1] not in commits:
            raise ValueError("Update branch no longer contains the recorded PR head")

    # Walk back from the tip. A signed bot tip alone cannot vouch for earlier commits.
    oid = head
    while commits:
        commit = commits.pop(oid, None)
        if (not commit or commit["parents"]["totalCount"] != 1
                or commit["changedFilesIfAvailable"] != 1
                or (commit["author"] or {}).get("email") != "41898282+github-actions[bot]@users.noreply.github.com"):
            raise ValueError(f"Unexpected commit on {branch}. Manual review required.")
        check_signature(commit)
        parent = commit["parents"]["nodes"][0]
        if not commit["file"] or not parent["file"] or commit["file"]["oid"] == parent["file"]["oid"]:
            raise ValueError(f"Unexpected files changed on {branch}")
        manifest = json.loads(commit["file"]["object"]["text"])
        validate(manifest, name)
        if commit["messageHeadline"] != f"Update {name} to {manifest['version']}":
            raise ValueError(f"Unexpected update message on {branch}")
        if oid == head:
            tip = manifest
        oid = parent["oid"]
    if json.loads(parent["file"]["object"]["text"]) != read_manifest(name):
        raise ValueError(f"The base manifest for {branch} changed. Manual review required.")
    return tip


def create_update(api, candidate, proposal, base, run_id, *, retry=False):
    validate_proposal(candidate, proposal)
    require(OID, base, "base commit")
    require(r"[1-9][0-9]*", run_id, "workflow run")
    run_url = f"https://github.com/{REPOSITORY}/actions/runs/{run_id}"
    message, addition, body = describe(proposal, run_url)
    name, version = candidate["package"], candidate["version"]
    branch = "automation/update-" + name
    ref = "refs/heads/" + branch
    repo = api(REFS, branch=ref)["repository"]
    if repo["base"]["target"]["oid"] != base:
        raise ValueError("Discovery commit is no longer the main branch tip")
    opened, rejected, merged = history(api, repo["id"], branch, name, version)
    head = repo["head"]
    if opened and (not head or opened["headRefOid"] != head["target"]["oid"]):
        raise ValueError("Open pull request and automation branch disagree")
    already_open = (opened and opened["commits"]["nodes"]
                    and opened["commits"]["nodes"][0]["commit"]["messageHeadline"] == message["headline"])
    if rejected and not retry and not already_open:
        return f"Skipped rejected {name} {version}: {rejected['url']}"

    if head is None:
        head = api(CREATE_BRANCH, input={
            "repositoryId": repo["id"], "name": ref, "oid": base,
        })["createRef"]["ref"]
        if head["target"]["oid"] != base:
            raise ValueError("Unexpected branch starting point")

    previous = head["target"]["oid"]
    if previous == base:
        if opened:
            raise ValueError("Open update branch was reset to main")
        # A previous run may have created the branch but not the commit.
        existing = None
    else:
        existing = existing_update(api, branch, name, base, previous, opened, merged)
        if existing and existing["repository"] != proposal["manifest"]["repository"]:
            raise ValueError("Unexpected repository on update branch")
        if existing and existing != proposal["manifest"] and number(existing["version"]) >= number(version):
            raise ValueError("Refusing to replace a newer or conflicting update")

    if existing == proposal["manifest"]:
        oid = previous
    else:
        commit = api(COMMIT, input={
            "branch": {"id": head["id"]},
            "expectedHeadOid": previous,
            "message": message,
            "fileChanges": {"additions": [addition]},
        })["createCommitOnBranch"]["commit"]
        oid = require(OID, commit["oid"], "new commit")
        if oid == previous:
            raise ValueError("GitHub did not create an update commit")
    check_head(api(REFS, branch=ref)["repository"], base, head["id"], oid)

    # A previous run may have committed successfully but failed to refresh the report.
    marker = f"<!-- apt-update {oid} -->"
    fields = {"title": message["headline"], "body": body + "\n\n" + marker}
    if opened:
        if existing == proposal["manifest"] and marker in opened["body"]:
            return opened["url"]
        pull = api(EDIT_PR, input={"pullRequestId": opened["id"], **fields})["updatePullRequest"]["pullRequest"]
    elif retry and rejected and rejected["headRefOid"] == oid:
        pull = api(REOPEN_PR, input={"pullRequestId": rejected["id"]})["reopenPullRequest"]["pullRequest"]
    else:
        pull = api(OPEN_PR, input={
            "repositoryId": repo["id"], "baseRefName": "main", "headRefName": branch, **fields,
        })["createPullRequest"]["pullRequest"]
    if pull["headRefOid"] != oid or pull["state"] != "OPEN":
        raise ValueError(f"Pull request head changed. Review {pull['url']} before merging.")
    return pull["url"]


def main():
    if os.environ.get("GITHUB_REPOSITORY") != REPOSITORY or os.getenv("GITHUB_REF") != "refs/heads/main":
        raise ValueError("Expected the AKeeller/apt main workflow")
    if os.getenv("GITHUB_EVENT_NAME") not in ("schedule", "workflow_dispatch"):
        raise ValueError("Expected scheduled or manual discovery")
    # Keep the job token out of the environment inherited by validation tools.
    token = os.environ.pop("GITHUB_TOKEN")
    if not token:
        raise ValueError("Missing GITHUB_TOKEN")
    candidate = json.loads(os.environ["UPDATE_CANDIDATE"])
    retry = reconsider(candidate, os.getenv("GITHUB_EVENT_NAME"), os.getenv("RECONSIDER_UPDATE"))
    print(create_update(github(token), candidate, json.load(sys.stdin),
                        os.environ["GITHUB_SHA"], os.environ["GITHUB_RUN_ID"], retry=retry))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, OSError) as error:
        sys.exit(f"Update proposal failed: {error}")
