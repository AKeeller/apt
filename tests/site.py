"""Check rendered instructions and root URLs before testing the CI signer."""
from hashlib import sha256
from html.parser import HTMLParser
from pathlib import Path
import json
import subprocess
import sys

sys.path.insert(0, "/source/scripts")
from key_expiry import read_keys


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.cards = []
        self.card = None
        self.field = None
        self.blocks = {}
        self.local_urls = set()
        self.label = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "article":
            self.card = {"links": [], "arches": [], "labels": []}
            self.cards.append(self.card)
        if self.card is not None:
            if tag == "a":
                self.card["links"].append(attrs["href"])
            if tag in ("h3", "span") or (tag == "a" and attrs.get("class") == "version"):
                self.field = {"h3": "name", "a": "version", "span": "arch"}[tag]
            if "data-label" in attrs:
                self.card["labels"].append(attrs["data-label"])
        if "data-label" in attrs:
            assert attrs["data-label"] not in self.blocks, attrs["data-label"]
            self.label = attrs["data-label"]
            self.blocks[self.label] = ""
        for key in ("src", "href"):
            if attrs.get(key, "").startswith("/"):
                self.local_urls.add(attrs[key])

    def handle_data(self, text):
        if self.field == "arch":
            self.card["arches"].append(text)
        elif self.field:
            self.card[self.field] = text
        if self.label:
            self.blocks[self.label] += text

    def handle_endtag(self, tag):
        if tag == "article":
            self.card = None
        if tag in ("h3", "span", "a"):
            self.field = None
        if tag == "code":
            self.label = None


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
    assert card["labels"] == [f"install {name}"], name
    assert blocks[f"install {name}"] == f"sudo apt install {name}", name

featured = Path("/source/config/featured-package").read_text().strip()
assert featured in manifests, featured
steps = ["install key", "add source", "refresh packages", f"install {featured}"]
assert blocks["quick install"] == " &&\n".join(blocks[label] for label in steps)
for label, text in blocks.items():
    if not label.endswith(" fingerprint"):
        subprocess.run(["bash", "-n"], input=text, text=True, check=True)
print(f"Verified root URLs, fingerprints, package digest and installation commands for {len(page.cards)} package(s)")
