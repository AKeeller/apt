"""Validate a verified APT proposal before handing it to the GitHub writer."""
import base64
import json

import packages


def validate_proposal(candidate, proposal):
    """Treat the verification job's output as data, never as paths or API inputs."""
    if not isinstance(candidate, dict) or set(candidate) != {"package", "current", "version"}:
        raise ValueError("Invalid discovery result")
    name = packages.require(packages.NAME, candidate["package"], "package")
    if ".." in name or name.endswith((".", ".lock")):
        raise ValueError("Package name cannot be used in a Git branch")
    current = packages.require(packages.VERSION, candidate["current"], "current")
    version = packages.require(packages.VERSION, candidate["version"], "version")
    if not isinstance(proposal, dict) or set(proposal) != {"current", "manifest", "digest_sources"}:
        raise ValueError("Invalid verification result")

    old = packages.read_manifest(name)
    if current != old["version"] or proposal["current"] != current:
        raise ValueError("Stale package proposal")
    manifest = proposal["manifest"]
    packages.validate(manifest, name)
    if manifest["version"] != version or packages.number(version) <= packages.number(current):
        raise ValueError("Expected the newer version selected by discovery")
    if manifest["repository"] != old["repository"]:
        raise ValueError("Update would change the upstream repository")
    arches = manifest["architectures"]
    if old["architectures"].keys() - arches.keys():
        raise ValueError("Update would drop architectures")
    evidence = proposal["digest_sources"]
    if not isinstance(evidence, dict) or evidence.keys() != arches.keys():
        raise ValueError("Digest evidence must cover exactly the proposed architectures")
    for sources in evidence.values():
        if sources not in (["github"], ["checksums.txt"], ["github", "checksums.txt"]):
            raise ValueError("Unknown or missing digest source")


def describe(proposal, run_url):
    manifest = proposal["manifest"]
    name = manifest["name"]
    version = manifest["version"]
    current = proposal["current"]
    repo = manifest["repository"]
    upstream = f"https://github.com/{repo}"
    title = f"Update {name} to {version}"
    path = f"packages/{name}.json"
    message = {
        "headline": title,
        "body": (f"Advance `{path}` from `{current}` to `{version}` using `{repo}`.\n\n"
                 "Verified the SHA-256, package name, version and architecture of each Debian asset. "
                 "All previously supported architectures are present.\n\n"
                 f"Verification run: {run_url}"),
    }
    encoded = base64.b64encode((json.dumps(manifest, indent=2) + "\n").encode()).decode()
    addition = {"path": path, "contents": encoded}
    rows = []
    for arch, digest in sorted(manifest["architectures"].items()):
        sources = proposal["digest_sources"][arch]
        labels = ["GitHub asset digest" if s == "github" else "`checksums.txt`" for s in sources]
        rows.append(f"| `{arch}` | {', '.join(labels)} | Matched | `{digest}` |")
    table = "\n".join(rows)
    body = f"""Update `{name}` from **{current}** to **{version}** in `{path}`.

[Upstream release]({upstream}/releases/tag/v{version}) · [Compare versions]({upstream}/compare/v{current}...v{version}) · [Verification run]({run_url})

## Package verification

All previous architectures are retained. Debian metadata checks cover the package name, version and architecture.

| Architecture | SHA-256 checked against | Debian metadata | SHA-256 |
| --- | --- | --- | --- |
{table}

## Review

- [ ] Review the release notes and confirm the upstream source.
- [ ] Inspect the manifest diff and pinned hashes.
- [ ] Approve the workflow run if prompted and confirm the archive checks pass.

After merging, publication requires separate approval of `apt-signing`."""
    return message, addition, body
