"""Prepare pinned Debian manifests from public GitHub releases inside the builder."""
import difflib
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

PACKAGES = Path("packages")
VERSION = r"[0-9]+\.[0-9]+\.[0-9]+"
NAME = r"[a-z0-9][a-z0-9+.-]+"
REPO = r"[A-Za-z0-9-]+/[A-Za-z0-9_][A-Za-z0-9_.-]*"


def require(pattern, value, field):
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise ValueError(f"Missing or invalid {field}: {value!r}")
    return value


def number(version):
    return tuple(map(int, version.split(".")))


def fetch(url, destination=None):
    cmd = ["curl", "-qfsSL", "--proto", "=https", "--retry", "3",
           "--connect-timeout", "15", "--max-time", "300", url]
    if destination:
        subprocess.run(cmd + ["-o", destination], check=True)
    else:
        return subprocess.check_output(cmd)


def releases(repo, endpoint):
    return json.loads(fetch(f"https://api.github.com/repos/{repo}/releases{endpoint}"))


def stable(release):
    return (not release["draft"] and not release["prerelease"]
            and re.fullmatch("v" + VERSION, release["tag_name"]) is not None)


def supported():
    for line in Path("config/distributions").read_text().splitlines():
        if line.startswith("Architectures:"):
            return line.split()[1:]
    raise ValueError("Missing Architectures in config/distributions")


def validate(manifest, name):
    try:
        subprocess.run(["jq", "-es", "--arg", "filename", name, "--argjson", "supported",
                        json.dumps(supported()), "-f", "scripts/manifest.jq"],
                       input=json.dumps(manifest), text=True, stdout=subprocess.DEVNULL,
                       stderr=subprocess.PIPE, check=True)
    except subprocess.CalledProcessError as error:
        raise ValueError(f"Invalid manifest for {name}") from error


def read_manifest(name):
    path = PACKAGES / f"{name}.json"
    manifest = json.loads(path.read_text())
    validate(manifest, name)
    return manifest


def select(assets, version, name):
    choices = {}
    architectures = supported()
    for filename in assets:
        match = re.fullmatch(rf"({NAME})_{re.escape(version)}_([a-z0-9-]+)\.deb", filename)
        if match and match[2] in architectures:
            choices.setdefault(match[1], {})[match[2]] = filename
    if not name and len(choices) > 1:
        raise ValueError("Choose PACKAGE from " + ", ".join(sorted(choices)))
    if not name and choices:
        name = next(iter(choices))
    if name not in choices:
        raise ValueError(f"No supported Debian packages for {name or 'this release'} {version}")
    return name, choices[name]


def verify(path, name, version, arch, checksums, github_digest, *, require_digest):
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if github_digest and github_digest != "sha256:" + digest:
        raise ValueError(f"GitHub digest mismatch for {path.name}")
    if checksums is not None:
        entries = re.findall(rf"^([0-9a-fA-F]{{64}}) [ *]{re.escape(path.name)}$",
                             checksums, re.MULTILINE)
        if len(entries) != 1 or entries[0].lower() != digest:
            raise ValueError(f"Missing, duplicate or incorrect checksum for {path.name}")
    elif not github_digest:
        if require_digest:
            raise ValueError(f"No upstream SHA-256 digest for {path.name}")
        print(f"Warning: no upstream digest for {path.name}. Verify {digest} independently.",
              file=sys.stderr)
    info = subprocess.check_output(["dpkg-deb", "--show",
        "--showformat=${Package} ${Version} ${Architecture}", path], text=True)
    if info != f"{name} {version} {arch}":
        raise ValueError(f"Unexpected metadata for {path.name}: {info!r}")
    return digest


def write_manifest(manifest, old):
    name = manifest["name"]
    path = PACKAGES / f"{name}.json"
    before = path.read_text() if old else ""
    after = json.dumps(manifest, indent=2) + "\n"
    if old and json.loads(before) != old:
        raise ValueError(f"{path} changed during download. Retry.")
    # Keep incomplete files outside the manifest glob on the same filesystem.
    with tempfile.TemporaryDirectory(dir=PACKAGES) as stage:
        candidate = Path(stage) / "manifest"
        candidate.write_text(after)
        if old:
            candidate.replace(path)
        else:
            os.link(candidate, path)
    print("".join(difflib.unified_diff(before.splitlines(True), after.splitlines(True),
                                       str(path) if old else "/dev/null", str(path))), end="")


def prepare(action, repo, name, version):
    old = None
    if action == "update-package":
        old = read_manifest(require(NAME, name, "PACKAGE"))
        repo = old["repository"]
    manifest, _ = build_manifest(repo, name, version, old, require_digest=False)
    write_manifest(manifest, old)


def verify_update(candidate):
    """Check one discovery result without granting it control of the repository or paths."""
    if not isinstance(candidate, dict) or set(candidate) != {"package", "current", "version"}:
        raise ValueError("Expected one discovery result with package, current and version")
    name = require(NAME, candidate["package"], "package")
    current = require(VERSION, candidate["current"], "current")
    version = require(VERSION, candidate["version"], "version")
    old = read_manifest(name)
    if old["version"] != current:
        raise ValueError(f"Stale discovery result for {name}: expected pin {current}")
    manifest, evidence = build_manifest(old["repository"], name, version, old, require_digest=True)
    if read_manifest(name) != old:
        raise ValueError(f"Manifest changed during verification for {name}")
    return {"current": current, "manifest": manifest, "digest_sources": evidence}


def build_manifest(repo, name, version, old, *, require_digest):
    require(VERSION, version, "VERSION (X.Y.Z)")
    if old and number(version) <= number(old["version"]):
        raise ValueError(f"VERSION must be newer than {old['version']}")
    if name:
        require(NAME, name, "PACKAGE")
    require(REPO, repo, "REPO (owner/repository)")
    tag = "v" + version
    release = releases(repo, "/tags/" + tag)
    if not stable(release) or release["tag_name"] != tag:
        raise ValueError(f"Expected a stable release tagged {tag}")
    assets = {asset["name"]: asset for asset in release["assets"]}
    if len(assets) != len(release["assets"]):
        raise ValueError(f"Duplicate asset names for {tag}")
    name, files = select(assets, version, name)
    if not old and (PACKAGES / f"{name}.json").exists():
        raise ValueError(f"{name} already exists. Use make update-package.")
    if old:
        missing = old["architectures"].keys() - files.keys()
        if missing:
            raise ValueError("Missing architectures: " + ", ".join(sorted(missing)))
    base = f"https://github.com/{repo}/releases/download/{tag}/"
    checksums = None
    if "checksums.txt" in assets:
        checksums = fetch(base + "checksums.txt").decode().replace("\r\n", "\n")
    digests = {}
    evidence = {}
    with tempfile.TemporaryDirectory() as work:
        for arch, filename in sorted(files.items()):
            path = Path(work) / filename
            fetch(base + filename, path)
            github_digest = assets[filename].get("digest")
            digests[arch] = verify(path, name, version, arch, checksums, github_digest,
                                   require_digest=require_digest)
            sources = []
            if github_digest:
                sources.append("github")
            if checksums is not None:
                sources.append("checksums.txt")
            evidence[arch] = sources
            if not require_digest:
                print(f"Verified {filename}")
    manifest = dict(name=name, repository=repo, version=version, architectures=digests)
    validate(manifest, name)
    return manifest, evidence


def latest_release(repo):
    """Tags can be published out of version order, including maintenance releases."""
    latest = None
    page = 1
    while True:
        batch = releases(repo, f"?per_page=100&page={page}")
        if not isinstance(batch, list):
            raise ValueError(f"Unexpected release list for {repo}")
        for release in batch:
            if not stable(release):
                continue
            if latest is None or number(release["tag_name"][1:]) > number(latest["tag_name"][1:]):
                latest = release
        if len(batch) < 100:
            return latest
        page += 1


def check_updates(summary=None, output=None, selection=""):
    cache = {}
    updates = []
    rows = []
    errors = []
    paths = sorted(PACKAGES.glob("*.json"))
    if not paths:
        errors.append("No package manifests found")
    for path in paths:
        name = path.stem
        try:
            package = read_manifest(name)
            repo = package["repository"]
            current = package["version"]
            if repo not in cache:
                cache[repo] = latest_release(repo)
            latest = cache[repo]
            if latest is None:
                raise ValueError(f"No stable vX.Y.Z releases found for {repo}")
            version = latest["tag_name"][1:]
            assets = {asset["name"] for asset in latest["assets"]}
        except (ValueError, KeyError, TypeError, OSError, subprocess.CalledProcessError) as error:
            errors.append(f"{name}: {error}")
            # Never include arbitrary error text or unvalidated filenames in Markdown.
            label = f"`{name}`" if re.fullmatch(NAME, name) else "Invalid manifest"
            rows.append(f"| {label} | — | — | Check failed. See job log. |")
            continue

        missing = [arch for arch in package["architectures"]
                   if f"{name}_{version}_{arch}.deb" not in assets]
        if number(version) <= number(current):
            print(f"{name} {current}: no newer stable release (latest: {version})")
            result = "Current" if version == current else "No newer release"
        elif missing:
            detail = ", ".join(missing)
            print(f"{name} {current} -> {version}: incomplete release, missing {detail}")
            result = f"Incomplete release. Missing {detail}"
        else:
            # Downstream jobs must re-read the manifest and verify the actual downloads.
            updates.append({"package": name, "current": current, "version": version})
            command = f"make update-package PACKAGE={name} VERSION={version}"
            print(f"{name} {current} -> {version}: {command}")
            result = f"Update available · `{command}`"
        link = f"https://github.com/{repo}/releases/tag/v{version}"
        rows.append(f"| `{name}` | {current} | [v{version}]({link}) | {result} |")

    if selection and not errors:
        updates = [item for item in updates if selection == f"{item['package']}@{item['version']}"]
        if not updates:
            errors.append("Reconsideration requires an exact package@version from the available updates")

    if summary:
        with Path(summary).open("a") as report:
            print("## APT release discovery\n", file=report)
            print("| Package | Pinned | Latest stable | Result |", file=report)
            print("| --- | --- | --- | --- |", file=report)
            print("\n".join(rows), file=report)
            if errors:
                print("\n**Discovery failed.** Check the job log before updating.", file=report)
            if selection and not errors:
                print(f"\nManual reconsideration is limited to `{selection}`.", file=report)
            print("\nDiscovery checks release metadata only. Follow the "
                  "[update guide](https://github.com/AKeeller/apt/blob/main/CONTRIBUTING.md#update-a-package) "
                  "to verify packages and review changes.", file=report)
    if errors:
        raise ValueError("\n".join(errors))

    # Publish only a complete scan. Keep release text and download URLs out of job outputs.
    if output:
        with Path(output).open("a") as stream:
            print("has_updates=" + ("true" if updates else "false"), file=stream)
            print("updates=" + json.dumps(updates, separators=(",", ":")), file=stream)


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["check-updates"]:
            check_updates(os.getenv("GITHUB_STEP_SUMMARY"), os.getenv("GITHUB_OUTPUT"),
                          os.getenv("RECONSIDER_UPDATE", ""))
        elif sys.argv[1:] == ["verify-update"]:
            # Standard output is reserved for the fully verified proposal.
            print(json.dumps(verify_update(json.load(sys.stdin)), separators=(",", ":")))
        elif sys.argv[1:] in (["add-package"], ["update-package"]):
            prepare(sys.argv[1], os.getenv("REPO", ""), os.getenv("PACKAGE", ""),
                    os.getenv("VERSION", ""))
        else:
            sys.exit("Expected add-package, update-package, check-updates or verify-update")
    except (ValueError, KeyError, OSError, subprocess.CalledProcessError) as error:
        sys.exit(f"Package error: {error}")
