"""Render the static website alongside an already verified APT archive."""
from hashlib import sha256
from html import escape
from pathlib import Path
from shutil import copyfile
from string import Template
from subprocess import check_output
import re
import sys

from key_expiry import read_keys

WEB = Path("web")
ORIGIN = "https://apt.amoruso.dev"
KEY = "akeeller-archive-keyring.gpg"
KEY_PATH = f"/usr/share/keyrings/{KEY}"
SOURCE = "/etc/apt/sources.list.d/akeeller.sources"


def block(label, text, style=""):
    return (f'<div class="command{style}" data-label="{escape(label)}">'
            f'<pre><code>{escape(text)}</code></pre></div>')


def key_metadata(keyring):
    signer = Path("config/signing-subkey").read_text().strip()
    metadata = {}
    for key in read_keys(keyring, signer):
        prefix = "primary" if key.role == "primary key" else "signing"
        groups = " ".join(key.fingerprint[i:i+4] for i in range(0, len(key.fingerprint), 4))
        metadata[prefix + "_fingerprint"] = block(f"{prefix} fingerprint", groups, " fingerprint")
        metadata[prefix + "_type"] = escape(key.algorithm)
        metadata[prefix + "_expiry"] = key.expires.strftime("%d %b %Y")
    return metadata


def package_cards(plan, setup):
    template = Template((WEB / "package.html").read_text())
    packages = {}
    for line in plan.read_text().splitlines():
        name, repo, version, arch, _digest = line.split("\t")
        packages.setdefault((name, repo, version), []).append(arch)

    featured = Path("config/featured-package").read_text().strip()
    if featured not in {name for name, _, _ in packages}:
        raise ValueError(f"Unknown package in config/featured-package: {featured!r}")
    cards = []
    for (name, repo, version), arches in sorted(packages.items(), key=lambda item: item[0][0] != featured):
        deb = Path("build/downloads") / name / version / f"{name}_{version}_{arches[0]}.deb"
        summary = check_output(["dpkg-deb", "-f", deb, "Description"], text=True).splitlines()[0]
        install = f"sudo apt install {name}"
        cards.append(template.substitute(
            name=escape(name), repository=f"https://github.com/{escape(repo)}",
            version=escape(version), description=escape(summary),
            architectures="".join(f"<span>{escape(a)}</span>" for a in arches),
            quick=block(f"first install {name}", f"{setup} &&\n{install}"),
            install=block(f"install {name}", install)))
    return "\n".join(cards)


def generate(archive, plan):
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
    cards = package_cards(plan, " &&\n".join([key, source, update]))
    page = Template((WEB / "index.html").read_text()).substitute(
        packages=cards, keyring_path=path, keyring_version=version,
        key=block("install key", key),
        source=block("add source", source), update=block("refresh packages", update),
        inspect=block("inspect key", f"gpg --show-keys --with-subkey-fingerprint {KEY_PATH}"),
        upgrade=block("upgrade packages", "sudo apt update && sudo apt upgrade"),
        remove=block("remove repository", f"sudo rm -f {SOURCE} &&\nsudo apt remove akeeller-archive-keyring &&\nsudo apt update"),
        **key_metadata(archive / KEY))
    for filename in ("style.css", "script.js", "favicon.svg"):
        copyfile(WEB / filename, archive / filename)
    (archive / "index.html").write_text(page)


if __name__ == "__main__":
    generate(Path(sys.argv[1]), Path(sys.argv[2]))
