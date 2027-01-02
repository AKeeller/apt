"""Render the static website alongside an already verified APT archive."""
from datetime import datetime, timezone
from hashlib import sha256
from html import escape
from pathlib import Path
from shutil import copyfile
from string import Template
from subprocess import check_output
from tempfile import TemporaryDirectory
import re
import sys

WEB = Path("web")
ORIGIN = "https://apt.amoruso.dev"
KEY = "akeeller-archive-keyring.gpg"
KEY_PATH = f"/usr/share/keyrings/{KEY}"
SOURCE = "/etc/apt/sources.list.d/akeeller.sources"


def block(label, text, style=""):
    return (f'<div class="command{style}" data-label="{escape(label)}">'
            f'<pre><code>{escape(text)}</code></pre></div>')


def key_metadata(keyring):
    with TemporaryDirectory() as home:
        data = check_output(["gpg", "--no-options", "--batch", "--homedir", home,
                             "--with-colons", "--show-keys", keyring], text=True)
    records = [line.split(":") for line in data.splitlines()]
    primary = next(row for row in records if row[0] == "pub")
    fingerprint = next(row[9] for row in records if row[0] == "fpr")
    expiry = datetime.fromtimestamp(int(primary[6]), timezone.utc)
    return {
        "fingerprint": block("primary fingerprint", " ".join(
            fingerprint[i:i+4] for i in range(0, len(fingerprint), 4)), " fingerprint"),
        "key_type": f"RSA {primary[2]}" if primary[3] == "1" else "OpenPGP",
        "expiry": expiry.strftime("%d %b %Y"),
    }


def package_cards(plan):
    template = Template((WEB / "package.html").read_text())
    packages = {}
    for line in plan.read_text().splitlines():
        name, repo, version, arch, _digest = line.split("\t")
        packages.setdefault((name, repo, version), []).append(arch)

    cards = []
    for (name, repo, version), arches in packages.items():
        deb = Path("build/downloads") / name / version / f"{name}_{version}_{arches[0]}.deb"
        summary = check_output(["dpkg-deb", "-f", deb, "Description"], text=True).splitlines()[0]
        cards.append(template.substitute(
            name=escape(name), repository=f"https://github.com/{escape(repo)}",
            version=escape(version), description=escape(summary),
            architectures="".join(f"<span>{escape(a)}</span>" for a in arches),
            install=block(f"install {name}", f"sudo apt install {name}")))
    featured = Path("config/featured-package").read_text().strip()
    if featured not in {name for name, _, _ in packages}:
        raise ValueError(f"Unknown package in config/featured-package: {featured!r}")
    return featured, "\n".join(cards)


def generate(archive, plan):
    featured, cards = package_cards(plan)
    deb, = (archive / "pool/main/a/akeeller-archive-keyring").glob("akeeller-archive-keyring_*_all.deb")
    version = check_output(["dpkg-deb", "-f", deb, "Version"], text=True).strip()
    if not re.fullmatch(r"[0-9]+[.][0-9]+", version) or deb.name != f"akeeller-archive-keyring_{version}_all.deb":
        raise ValueError(f"Unexpected keyring package: {deb.name}")
    path = "/" + deb.relative_to(archive).as_posix()
    digest = sha256(deb.read_bytes()).hexdigest()
    key = f"""(
  keyring=$(mktemp --suffix=.deb) || exit 1
  trap 'rm -f -- "$keyring"' EXIT
  curl -fsSL --proto '=https' {ORIGIN}{path} -o "$keyring" &&
  echo "{digest}  $keyring" | sha256sum -c - &&
  sudo dpkg --refuse-downgrade -i "$keyring"
)"""
    fields = ["Types: deb", f"URIs: {ORIGIN}/", "Suites: stable",
              "Components: main", f"Signed-By: {KEY_PATH}"]
    source = "printf '%s\\n' " + " \\\n  ".join(f"'{field}'" for field in fields)
    source += f" |\n  sudo tee {SOURCE} >/dev/null"
    update = "sudo apt-get --error-on=any update"
    quick = " &&\n".join([key, source, update, f"sudo apt install {featured}"])
    page = Template((WEB / "index.html").read_text()).substitute(
        featured=escape(featured), packages=cards, keyring_path=path, keyring_version=version,
        quick=block("quick install", quick), key=block("install key", key),
        source=block("add source", source), update=block("refresh packages", update),
        inspect=block("inspect key", f"gpg --show-keys --with-fingerprint {KEY}"),
        upgrade=block("upgrade packages", "sudo apt update && sudo apt upgrade"),
        remove=block("remove repository", f"sudo rm -f {SOURCE} &&\nsudo apt remove akeeller-archive-keyring &&\nsudo apt update"),
        **key_metadata(archive / KEY))
    for filename in ("style.css", "script.js", "favicon.svg"):
        copyfile(WEB / filename, archive / filename)
    (archive / "index.html").write_text(page)


if __name__ == "__main__":
    generate(Path(sys.argv[1]), Path(sys.argv[2]))
