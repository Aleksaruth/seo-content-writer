"""Check editorial HTML with a limited parser, not a browser validator."""
import re
from html.parser import HTMLParser
from urllib.parse import urlsplit

from _common import emit, parser, read, run

VOID = set("area base br col embed hr img input link meta param source track wbr".split())
FRAGMENT = set("h1 h2 h3 h4 h5 h6 p ul ol li table caption thead tbody tfoot tr th td strong em a".split())
RESTRICTED = {
    "ul": {"li"}, "ol": {"li"}, "table": {"caption", "thead", "tbody", "tfoot", "tr"},
    "thead": {"tr"}, "tbody": {"tr"}, "tfoot": {"tr"}, "tr": {"td", "th"},
}
REQUIRED_PARENT = {
    "li": {"ul", "ol"}, "tr": {"table", "thead", "tbody", "tfoot"}, "td": {"tr"}, "th": {"tr"},
    "thead": {"table"}, "tbody": {"table"}, "tfoot": {"table"}, "caption": {"table"},
}
INLINE = {"strong", "em", "a"}
ATTRIBUTES = {"a": {"href", "title"}, "th": {"scope", "colspan", "rowspan"}, "td": {"colspan", "rowspan"}}


class Checker(HTMLParser):
    def __init__(self, profile, h1, first_heading):
        super().__init__(convert_charrefs=True)
        self.profile = profile
        self.h1 = h1
        self.previous = first_heading - 1
        self.stack = []
        self.issues = []
        self.headings = []

    def issue(self, code, detail):
        line, column = self.getpos()
        self.issues.append({"code": code, "detail": detail, "line": line, "column": column + 1})

    def handle_starttag(self, tag, attrs):
        if self.stack and any(t in {"script", "style", "template"} for t in self.stack):
            if tag not in VOID:
                self.stack.append(tag)
            return
        parent = self.stack[-1] if self.stack else None
        if self.profile == "fragment" and tag not in FRAGMENT:
            self.issue("tag_not_allowed", tag)
        if self.profile == "fragment" and (
            (tag in REQUIRED_PARENT and parent not in REQUIRED_PARENT[tag])
            or (parent in RESTRICTED and tag not in RESTRICTED[parent])
            or (any(x in self.stack for x in INLINE | {"p"} | {f"h{i}" for i in range(1, 7)})
                and tag in FRAGMENT - INLINE)
            or (tag == "a" and tag in self.stack)
        ):
            self.issue("invalid_nesting", f"{tag} in {parent}")
        for name, value in attrs:
            if self.profile == "fragment" and name not in ATTRIBUTES.get(tag, set()):
                self.issue("attribute_not_allowed", f"{tag}.{name}")
            if name == "href" and value and self.profile == "fragment":
                compact = re.sub(r"[\x00-\x20]+", "", value)
                scheme = urlsplit(compact).scheme.lower()
                if scheme and scheme not in {"http", "https", "mailto", "tel"}:
                    self.issue("unsafe_link_scheme", scheme)
        if re.fullmatch(r"h[1-6]", tag):
            level = int(tag[1])
            self.headings.append(level)
            if self.h1 != "ignore" and level > self.previous + 1:
                self.issue("heading_jump", f"H{self.previous} → H{level}")
            self.previous = level
        if tag not in VOID:
            self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID:
            self.issue("nonvoid_self_closing", tag)
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if tag not in self.stack:
            self.issue("unexpected_close", tag)
            return
        while self.stack[-1] != tag:
            self.issue("unclosed_tag", self.stack.pop())
        self.stack.pop()

    def handle_comment(self, data):
        if self.profile == "fragment":
            self.issue("comment", "Комментарий внутри публикуемого фрагмента.")

    def handle_decl(self, decl):
        if self.profile == "fragment":
            self.issue("declaration", decl)

    def handle_data(self, data):
        if self.profile == "fragment" and data.strip() and self.stack and self.stack[-1] in RESTRICTED:
            self.issue("invalid_text_parent", self.stack[-1])

    def result(self):
        for tag in reversed(self.stack):
            self.issue("unclosed_tag", tag)
        count = self.headings.count(1)
        if (self.h1 == "one" and count != 1) or (self.h1 == "none" and count):
            self.issue("h1_count", f"Получено {count}, режим {self.h1}.")
        return {"profile": self.profile, "headings": self.headings, "issues": self.issues}


def check(text, profile="fragment", h1=None):
    h1 = h1 or ("one" if profile == "fragment" else "ignore")
    checker = Checker(profile, h1, first_heading=2 if h1 == "none" else 1)
    checker.feed(text)
    checker.close()
    return checker.result()


def main():
    p = parser(__doc__)
    p.add_argument("--profile", choices=("fragment", "preserve"), default="fragment")
    p.add_argument("--h1", choices=("one", "none", "ignore"))
    args = p.parse_args()
    result = check(read(args.input), args.profile, args.h1)
    emit(result)
    return int(bool(result["issues"]))


if __name__ == "__main__":
    raise SystemExit(run(main))
