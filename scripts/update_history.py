"""Identify same-repository update PRs and remember unmerged closures by version."""

HISTORY = """
query UpdateHistory($branch: String!, $cursor: String) {
  repository(owner: "AKeeller", name: "apt") {
    pullRequests(headRefName: $branch, first: 50, after: $cursor,
                 orderBy: {field: CREATED_AT, direction: DESC}) {
      pageInfo { hasNextPage endCursor }
      nodes {
        id url state title body headRefOid baseRefName
        author { __typename login }
        headRepository { id }
        commits(last: 1) {
          nodes { commit { oid messageHeadline } }
        }
      }
    }
  }
}
"""


def history(api, repo_id, branch, name, version):
    """Use the last proposed commit, even if the PR title was edited or the ref deleted."""
    opened = rejected = merged = None
    cursor = None
    while True:
        page = api(HISTORY, branch=branch, cursor=cursor)["repository"]["pullRequests"]
        for pull in page["nodes"]:
            if (pull["headRepository"] or {}).get("id") != repo_id:
                continue
            author = pull["author"] or {}
            owned = (author.get("__typename") == "Bot"
                     and author.get("login") in ("github-actions", "github-actions[bot]")
                     and pull["baseRefName"] == "main")
            if pull["state"] == "OPEN":
                if not owned or opened:
                    raise ValueError(f"Unexpected open pull request for {branch}")
                opened = pull
            elif pull["state"] == "MERGED":
                if owned and merged is None:
                    merged = pull
            elif owned and rejected is None:
                commits = pull["commits"]["nodes"]
                if commits:
                    commit = commits[0]["commit"]
                    if (commit["oid"] == pull["headRefOid"]
                            and commit["messageHeadline"] == f"Update {name} to {version}"):
                        rejected = pull
        info = page["pageInfo"]
        if not info["hasNextPage"]:
            return opened, rejected, merged
        if not info["endCursor"] or info["endCursor"] == cursor:
            raise ValueError("Invalid pull request history cursor")
        cursor = info["endCursor"]


def reconsider(candidate, event, selection):
    """Manual override is restricted to one exact package and release."""
    if not selection:
        return False
    if event != "workflow_dispatch":
        raise ValueError("Only manual runs can reconsider a rejected version")
    return selection == f"{candidate['package']}@{candidate['version']}"
