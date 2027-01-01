"""Check rendered instructions and root URLs before testing the CI signer."""
from hashlib import sha256
from html.parser import HTMLParser
from pathlib import Path
import subprocess


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.blocks = {}
        self.local_urls = set()
        self.label = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "data-label" in attrs:
            self.label = attrs["data-label"]
            self.blocks[self.label] = ""
        for key in ("src", "href"):
            if attrs.get(key, "").startswith("/"):
                self.local_urls.add(attrs[key])

    def handle_data(self, text):
        if self.label:
            self.blocks[self.label] += text

    def handle_endtag(self, tag):
        if tag == "code":
            self.label = None


root = Path("/source/public")
page = Page()
page.feed((root / "index.html").read_text())
for url in page.local_urls:
    assert (root / url.lstrip("/")).exists(), url

blocks = page.blocks
key = root / "akeeller-archive-keyring.gpg"
assert sha256(key.read_bytes()).hexdigest() in blocks["install key"]
assert "https://apt.amoruso.dev/" + key.name in blocks["install key"]
assert "URIs: https://apt.amoruso.dev/" in blocks["add source"]
assert "Signed-By: /etc/apt/keyrings/akeeller.gpg" in blocks["add source"]
steps = ["install key", "add source", "refresh packages", "install smarthealth"]
assert blocks["quick install"] == " &&\n".join(blocks[label] for label in steps)
for label, text in blocks.items():
    if label != "primary fingerprint":
        subprocess.run(["bash", "-n"], input=text, text=True, check=True)
print("Verified root URLs, key digest and installation commands")
