"""Parse generated command blocks and package cards."""
from html.parser import HTMLParser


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
            self.card = {"links": [], "arches": [], "labels": [], "selected": []}
            self.cards.append(self.card)
        if self.card is not None:
            if tag == "input" and "checked" in attrs:
                self.card["selected"].append(attrs["value"])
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
