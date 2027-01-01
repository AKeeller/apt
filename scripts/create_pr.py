"""Create a GitHub-signed manifest commit and a review-only update pull request."""
import json
import os
import sys
from urllib.request import Request, urlopen

from packages import require
from propose_update import describe, validate_proposal

REPOSITORY = "AKeeller/apt"
OID = r"[0-9a-f]{40}"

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
  createPullRequest(input: $input) { pullRequest { url headRefOid } }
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
    signature = head["target"].get("signature")
    if not (signature and signature["__typename"] == "GpgSignature"
            and signature["isValid"] is True and signature["state"] == "VALID"
            and signature["wasSignedByGitHub"] is True):
        raise ValueError(f"GitHub did not confirm a valid GitHub GPG signature for {oid}")


def create_update(api, candidate, proposal, base, run_id):
    validate_proposal(candidate, proposal)
    require(OID, base, "base commit")
    require(r"[1-9][0-9]*", run_id, "workflow run")
    run_url = f"https://github.com/{REPOSITORY}/actions/runs/{run_id}"
    message, addition, body = describe(proposal, run_url)
    branch = "automation/update-" + candidate["package"]
    ref = "refs/heads/" + branch
    repo = api(REFS, branch=ref)["repository"]
    if repo["base"]["target"]["oid"] != base:
        raise ValueError("Discovery commit is no longer the main branch tip")
    if repo["head"] is not None:
        raise ValueError(f"Refusing to overwrite existing branch {branch}")

    created = api(CREATE_BRANCH, input={
        "repositoryId": repo["id"], "name": ref, "oid": base,
    })["createRef"]["ref"]
    if created["target"]["oid"] != base:
        raise ValueError("Unexpected branch starting point")

    # GitHub supplies the bot identity and GPG signature. Never force-push.
    commit = api(COMMIT, input={
        "branch": {"id": created["id"]},
        "expectedHeadOid": base,
        "message": message,
        "fileChanges": {"additions": [addition]},
    })["createCommitOnBranch"]["commit"]
    oid = require(OID, commit["oid"], "new commit")
    if oid == base:
        raise ValueError("GitHub did not create an update commit")
    check_head(api(REFS, branch=ref)["repository"], base, created["id"], oid)

    pull = api(OPEN_PR, input={
        "repositoryId": repo["id"], "baseRefName": "main", "headRefName": branch,
        "title": message["headline"], "body": body,
    })["createPullRequest"]["pullRequest"]
    if pull["headRefOid"] != oid:
        raise ValueError(f"Pull request head changed. Review {pull['url']} before merging.")
    return pull["url"]


def main():
    if os.environ.get("GITHUB_REPOSITORY") != REPOSITORY or os.getenv("GITHUB_REF") != "refs/heads/main":
        raise ValueError("Expected the AKeeller/apt main workflow")
    # Keep the job token out of the environment inherited by validation tools.
    token = os.environ.pop("GITHUB_TOKEN")
    if not token:
        raise ValueError("Missing GITHUB_TOKEN")
    candidate = json.loads(os.environ["UPDATE_CANDIDATE"])
    print(create_update(github(token), candidate, json.load(sys.stdin),
                        os.environ["GITHUB_SHA"], os.environ["GITHUB_RUN_ID"]))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, OSError) as error:
        sys.exit(f"Update proposal failed: {error}")
