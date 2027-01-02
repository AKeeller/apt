"""Check the live archive against a checkout of the last successful Pages deployment."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile
import time

ORIGIN = "https://apt.amoruso.dev/"
KEY = "akeeller-archive-keyring"
RING = KEY + ".gpg"
SUITE = "dists/stable/"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def fetch(path, target):
    # Never follow redirects or use unvalidated paths supplied by the live site.
    require(re.fullmatch(r"[a-zA-Z0-9._+/~-]*", path) and
            ".." not in path.split("/") and not path.startswith("/"), "Invalid archive path")
    target.parent.mkdir(parents=True, exist_ok=True)
    status = subprocess.check_output([
        "curl", "-qfsS", "--proto", "=https", "--connect-timeout", "10",
        "--max-time", "90", "-o", target, "-w", "%{http_code}", ORIGIN + path
    ], text=True)
    require(status == "200", f"{path} returned HTTP {status}")


def signature(root, reference):
    ring = reference / "keys" / RING
    expected = (reference / "config/signing-subkey").read_text().strip()
    suite = root / SUITE
    for name in ("Release", "InRelease", "Release.gpg"):
        fetch(SUITE + name, suite / name)
    for args in (["--output", "verified", "InRelease"], ["Release.gpg", "Release"]):
        status = subprocess.check_output(
            ["gpgv", "--status-fd", "1", "--keyring", ring, *args], cwd=suite, text=True)
        signers = re.findall(r"^\[GNUPG:\] VALIDSIG (\S+)", status, re.M)
        require(signers == [expected], f"Unexpected signer in {args[-1]}")
        require(not re.search(r"^\[GNUPG:\] (EXPKEYSIG|EXPSIG|REVKEYSIG|KEYEXPIRED) ", status, re.M),
                "Expired or revoked signing material")
    require((suite / "verified").read_bytes() == (suite / "Release").read_bytes(),
            "Signed Release contents differ")


def fields(text):
    result = {}
    for line in text.splitlines():
        if line.startswith((" ", "\t")):
            continue
        key, sep, value = line.partition(":")
        require(sep and key and key not in result, "Invalid or duplicate control field")
        result[key] = value.strip()
    return result


def verified_file(root, path, digest, size):
    file = root / path
    fetch(path, file)
    require(file.stat().st_size == int(size), f"Incorrect size for {path}")
    with file.open("rb") as stream:
        checksum = sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            checksum.update(block)
    require(checksum.hexdigest() == digest, f"SHA-256 mismatch for {path}")
    return file


def catalog(root, reference):
    metadata = (root / SUITE / "Release").read_text()
    release = fields(metadata)
    config = fields((reference / "config/distributions").read_text())
    for key, value in config.items():
        require(release.get(key) == value, f"Release {key} mismatch")
    arches = config["Architectures"].split()
    pending = {f"main/binary-{arch}/{name}" for arch in arches
               for name in ("Packages", "Packages.gz", "Release")}
    section = metadata.split("\nSHA256:\n", 1)[1]
    for line in section.splitlines():
        if not line.startswith(" "):
            break
        digest, size, path = line.split()
        require(path in pending, f"Unexpected or duplicate index {path}")
        pending.remove(path)
        verified_file(root, SUITE + path, digest, size)
    require(not pending, f"Missing signed indexes {sorted(pending)}")

    plan = subprocess.check_output(["bash", "scripts/plan.sh"], cwd=reference, text=True)
    (root / "plan").write_text(plan)
    expected = {arch: {} for arch in arches}
    for line in plan.splitlines():
        name, _, version, arch, digest = line.split("\t")
        expected[arch][name] = (version, arch, digest)
    version = fields((reference / "keyring/control").read_text())["Version"]
    files = {}
    for arch, wanted in expected.items():
        wanted[KEY] = (version, "all", None)
        index = root / SUITE / f"main/binary-{arch}/Packages"
        for record in index.read_text().strip().split("\n\n"):
            entry = fields(record)
            name = entry["Package"]
            require(name in wanted, f"Unexpected or duplicate {name} on {arch}")
            ver, target, digest = wanted.pop(name)
            path = entry["Filename"]
            require(path.startswith("pool/main/") and ".." not in path.split("/")
                    and path.endswith(f"/{name}_{ver}_{target}.deb"),
                    f"Unexpected filename for {name} on {arch}")
            require((entry["Version"], entry["Architecture"]) == (ver, target),
                    f"Incorrect version or architecture for {name} on {arch}")
            if digest:
                require(digest == entry["SHA256"], f"Manifest mismatch for {name} on {arch}")
            else:
                require(path == f"pool/main/a/{KEY}/{KEY}_{version}_all.deb", "Keyring path mismatch")
            item = (name, ver, target, entry["SHA256"], entry["Size"])
            require(files.setdefault(path, item) == item, "Conflicting package entries")
        require(not wanted, f"Missing packages on {arch}: {sorted(wanted)}")
    return files


def download(root, path, item):
    name, version, arch, digest, size = item
    deb = verified_file(root, path, digest, size)
    control = fields(subprocess.check_output(["dpkg-deb", "-f", deb], text=True))
    require((control["Package"], control["Version"], control["Architecture"]) ==
            (name, version, arch), f"Debian metadata mismatch for {path}")
    return deb


def keyring(root, reference, files):
    fetch(RING, root / RING)
    trusted = (reference / "keys" / RING).read_bytes()
    require((root / RING).read_bytes() == trusted, "Public keyring differs from deployment")
    (path, item), = [(p, i) for p, i in files.items() if i[0] == KEY]
    deb = download(root, path, item)
    # Inspect the package without installing it or executing maintainer scripts.
    for flag, member, expected in [
            ("--fsys-tarfile", "./usr/share/keyrings/" + RING, trusted),
            ("--ctrl-tarfile", "./control", (reference / "keyring/control").read_bytes())]:
        with tempfile.TemporaryFile() as stream:
            subprocess.run(["dpkg-deb", flag, deb], stdout=stream, check=True)
            stream.seek(0)
            with tarfile.open(fileobj=stream) as archive:
                payload = [m for m in archive if not m.isdir()]
                require(len(payload) == 1 and payload[0].isfile() and payload[0].name == member
                        and archive.extractfile(payload[0]).read() == expected,
                        f"Unexpected keyring package contents in {flag}")
    return deb


def website(root, reference, files):
    # Re-render from the deployed templates and verified packages. Never execute web content.
    work = root / "render"
    work.mkdir()
    for folder in ("config", "web"):
        (work / folder).symlink_to(reference / folder)
    stage = work / "public"
    stage.mkdir()
    (stage / RING).symlink_to(root / RING)
    for path, (name, version, *_) in files.items():
        link = stage / path if name == KEY else work / "build/downloads" / name / version / Path(path).name
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(root / path)
    subprocess.run([sys.executable, "-B", reference / "scripts/generate-site.py", stage, root / "plan"],
                   cwd=work, check=True)
    for name in ("index.html", "style.css", "script.js", "favicon.svg"):
        fetch("" if name == "index.html" else name, root / name)
        require((root / name).read_bytes() == (stage / name).read_bytes(), f"Website differs: {name}")


def retry(operation):
    for delay in (0, 5, 20):
        if delay:
            print(f"Retrying after {delay}s", flush=True)
            time.sleep(delay)
        try:
            return operation()
        except (OSError, ValueError, LookupError, subprocess.SubprocessError, tarfile.TarError) as error:
            print(f"Check failed: {error}", flush=True)
            if delay == 20:
                raise


def archive(reference, result, full=False):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        stage = "signatures"
        try:
            signature(root, reference)
            result[stage] = "pass"
            stage = "indexes"
            files = catalog(root, reference)
            result[stage] = "pass"
            stage = "keyring"
            deb = keyring(root, reference, files)
            result[stage] = "pass"
            stage = "packages"
            for path, item in files.items():
                if item[0] != KEY:
                    print(f"Checking {path}", flush=True)
                    download(root, path, item)
            result[stage] = "pass"
            stage = "website"
            website(root, reference, files)
            result[stage] = "pass"
        except Exception:
            result[stage] = "fail"
            raise
        if full:
            from health_install import clients
            clients(reference, root, deb, result, retry)


def run(reference, full):
    result = {}

    def attempt():
        result.clear()
        archive(reference, result, full)

    try:
        retry(attempt)
    except (OSError, ValueError, LookupError, subprocess.SubprocessError, tarfile.TarError):
        if "fail" not in result.values():
            raise
    print(json.dumps(result))
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as summary:
            print("## Live APT checks", file=summary)
            for category, status in result.items():
                print(f"- {category.title()} — **{status}**", file=summary)
    if os.getenv("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as out:
            print("checks=" + json.dumps(result, separators=(",", ":")), file=out)
    return int("fail" in result.values())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", type=Path, default=Path.cwd())
    parser.add_argument("--full", action="store_true", help="Also test live installations in Docker")
    args = parser.parse_args()
    sys.exit(run(args.reference.resolve(), args.full))
