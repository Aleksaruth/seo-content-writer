"""Standard-library helpers for read-only text checks."""
import argparse
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

BLOCKS = frozenset("p div section article h1 h2 h3 h4 h5 h6 br ul ol li table tr th td blockquote pre".split())
SKIP = frozenset("head script style template".split())


class CLIParser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def parser(description):
    p = CLIParser(description=description)
    p.add_argument("input", type=Path, help="UTF-8 file (optional BOM)")
    return p


def read(path):
    return path.read_text(encoding="utf-8-sig")


def emit(result):
    print(json.dumps(result, ensure_ascii=False, indent=2))


def run(main):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        return main()
    except (OSError, ValueError, re.error) as exc:
        emit({"error": str(exc), "kind": type(exc).__name__})
        return 2


class Content(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.skipped = []
        self.in_title = False
        self.title = []
        self.description = None
        self.links = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in SKIP:
            self.skipped.append(tag)
        if tag in BLOCKS and not self.skipped:
            self.parts.append(" ")
        if tag == "title":
            self.in_title = True
        if tag == "meta" and (attrs.get("name") or "").casefold() == "description":
            self.description = attrs.get("content")
        if tag == "a" and "href" in attrs and not self.skipped:
            self.links.append(attrs.get("href") or "")

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False
        if self.skipped and tag == self.skipped[-1]:
            self.skipped.pop()
        if tag in BLOCKS and not self.skipped:
            self.parts.append(" ")

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_data(self, data):
        if self.in_title:
            self.title.append(data)
        elif not self.skipped:
            self.parts.append(data)

    @property
    def text(self):
        return "".join(self.parts)


def parse_html(text):
    content = Content()
    content.feed(text)
    content.close()
    return content


def source_text(raw, file, format):
    is_html = format == "html" or (format == "auto" and file.suffix.lower() in {".html", ".htm"})
    return parse_html(raw) if is_html else None
