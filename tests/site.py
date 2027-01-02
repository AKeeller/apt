"""Check rendered instructions and root URLs before testing the CI signer."""
from hashlib import sha256
from pathlib import Path
import json
import subprocess
import sys

sys.path.insert(0, "/source/scripts")
from key_expiry import read_keys
from site_page import Page

root = Path("/source/public")
page = Page()
html = (root / "index.html").read_text()
page.feed(html)
for url in page.local_urls:
    assert (root / url.lstrip("/")).exists(), url

blocks = page.blocks
signer = Path("/source/config/signing-subkey").read_text().strip()
primary, active = read_keys(root / "akeeller-archive-keyring.gpg", signer)
for label, key in [("primary", primary), ("signing", active)]:
    assert blocks[label + " fingerprint"].replace(" ", "") == key.fingerprint
    assert f"{key.algorithm} · Expires {key.expires:%d %b %Y}" in html
assert "--with-subkey-fingerprint /usr/share/keyrings/akeeller-archive-keyring.gpg" in blocks["inspect key"]
deb, = root.glob("pool/main/a/akeeller-archive-keyring/*.deb")
install = blocks["install key"]
assert sha256(deb.read_bytes()).hexdigest() in install
assert "https://apt.amoruso.dev/" + str(deb.relative_to(root)) in install
assert "/" + str(deb.relative_to(root)) in page.local_urls
assert install.index("sha256sum -c -") < install.index("sudo dpkg --refuse-downgrade -i")
assert "URIs: https://apt.amoruso.dev/" in blocks["add source"]
assert "Signed-By: /usr/share/keyrings/akeeller-archive-keyring.gpg" in blocks["add source"]
assert "sudo apt remove akeeller-archive-keyring" in blocks["remove repository"]
assert "/usr/share/keyrings" not in blocks["remove repository"]

manifests = {p.stem: json.loads(p.read_text()) for p in Path("/source/packages").glob("*.json")}
assert sorted(card["name"] for card in page.cards) == sorted(manifests), page.cards
for card in page.cards:
    name = card["name"]
    package = manifests[name]
    version = "v" + package["version"]
    repo = "https://github.com/" + package["repository"]
    assert card["version"] == version, name
    assert sorted(card["links"]) == sorted([repo, f"{repo}/releases/tag/{version}"]), name
    assert sorted(card["arches"]) == sorted(package["architectures"]), name
    assert card["labels"] == [f"first install {name}", f"install {name}"], name
    assert card["selected"] == ["added"], name
    steps = ["install key", "add source", "refresh packages", f"install {name}"]
    assert blocks[f"first install {name}"] == " &&\n".join(blocks[label] for label in steps)
    assert blocks[f"install {name}"] == f"sudo apt install {name}", name

featured = Path("/source/config/featured-package").read_text().strip()
assert page.cards[0]["name"] == featured
for label, text in blocks.items():
    if not label.endswith(" fingerprint"):
        subprocess.run(["bash", "-n"], input=text, text=True, check=True)
print(f"Verified root URLs, fingerprints, package digest and installation commands for {len(page.cards)} package(s)")
