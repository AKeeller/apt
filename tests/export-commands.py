"""Extract commands from a generated fixture page for execution in clean clients."""
from pathlib import Path
import sys

from site_page import Page

root = Path(sys.argv[1])
page = Page()
page.feed((root / "index.html").read_text())
assert page.blocks["signing fingerprint"].replace(" ", "") == sys.argv[2]
for label in ("quick install", "install key", "add source", "refresh packages",
              "upgrade packages", "remove repository"):
    command = page.blocks["first install example" if label == "quick install" else label]
    # Route only the archive origin to a local mirror. Keep Signed-By intact.
    if label in ("quick install", "add source"):
        assert "URIs: https://apt.amoruso.dev/" in command
    command = command.replace("URIs: https://apt.amoruso.dev/", "URIs: file:/archive/")
    (root / (label.replace(" ", "-") + ".sh")).write_text(command + "\n")
