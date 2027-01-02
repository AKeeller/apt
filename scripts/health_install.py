"""Run production APT checks in fresh clients with only public, read-only mounts."""
from pathlib import Path
import subprocess

IMAGES = ("debian:bookworm-slim", "debian:trixie-slim", "ubuntu:24.04", "ubuntu:26.04")
TESTS = Path(__file__).resolve().parents[1] / "tests"


def client(reference, image, package, deb):
    name, version, digest = package
    print(f"Testing {name} {version} on {image}", flush=True)
    subprocess.run([
        "docker", "run", "--rm", "--pull=missing",
        "-v", f"{TESTS}:/tests:ro",
        "-v", f"{deb}:/keyring.deb:ro",
        "-v", f"{reference}/keys/akeeller-archive-keyring.gpg:/trusted.gpg:ro",
        image, "bash", "/tests/install.sh", name, version, digest, "production",
    ], check=True, timeout=300)


def clients(reference, root, deb, result, retry):
    arch = retry(lambda: subprocess.check_output([
        "docker", "run", "--rm", "--network", "none", IMAGES[0], "dpkg", "--print-architecture"
    ], text=True, timeout=120).strip())
    packages = []
    for line in (root / "plan").read_text().splitlines():
        name, _, version, target, digest = line.split("\t")
        if target == arch:
            packages.append((name, version, digest))
    if not packages:
        print(f"No applicable packages for {arch}")
        result["installation"] = "fail"
        return
    failed = set()
    for image in IMAGES:
        for package in packages:
            try:
                retry(lambda: client(reference, image, package, deb))
            except subprocess.CalledProcessError as error:
                if error.returncode in (42, 125):
                    failed.add("dependencies")
                    break
                failed.add("installation")
            except subprocess.TimeoutExpired:
                failed.add("installation")
    for category in ("installation", "dependencies"):
        if category in failed:
            result[category] = "fail"
        elif not failed:
            result[category] = "pass"
