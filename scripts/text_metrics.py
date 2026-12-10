"""Computed metrics, without morphological inference."""
import collections
import re
import unicodedata

from _common import emit, parser, read, run, source_text

TOKEN = re.compile(r"[^\W_]+(?:[-‐‑’'][^\W_]+)*", re.UNICODE)


def normalized(text):
    return " ".join(unicodedata.normalize("NFC", text).split())


def repeated(values):
    return [
        {"text": text, "count": count}
        for text, count in sorted(collections.Counter(values).items(), key=lambda item: (-item[1], item[0]))
        if count > 1
    ][:25]


def metrics(raw, phrases=(), title=None, description=None, case_sensitive=False):
    text = normalized(raw)
    tokens = TOKEN.findall(text.casefold())
    comparison = text if case_sensitive else text.casefold()
    counts = []
    for phrase in phrases:
        term = normalized(phrase)
        if not term:
            raise ValueError("Пустая фраза недопустима.")
        if not case_sensitive:
            term = term.casefold()
        pattern = rf"(?<!\w){re.escape(term)}(?!\w)"
        counts.append({"phrase": phrase, "count": len(list(re.finditer(pattern, comparison)))})
    return {
        "words": len(tokens),
        "characters": len(text),
        "characters_without_whitespace": sum(not c.isspace() for c in text),
        "exact_matches": counts,
        "meta_length": {
            "title": len(normalized(title)) if title is not None else None,
            "description": len(normalized(description)) if description is not None else None,
        },
        "repeated_words": repeated(tokens),
        "repeated_phrases": repeated(" ".join(tokens[i:i + 3]) for i in range(len(tokens) - 2)),
    }


def main():
    p = parser(__doc__)
    p.add_argument("--format", choices=("auto", "text", "html"), default="auto")
    p.add_argument("--phrase", action="append", default=[])
    p.add_argument("--case-sensitive", action="store_true")
    p.add_argument("--title")
    p.add_argument("--description")
    args = p.parse_args()
    raw = read(args.input)
    parsed = source_text(raw, args.input, args.format)
    title, description = args.title, args.description
    if parsed is not None:
        if title is None and parsed.title:
            title = "".join(parsed.title)
        if description is None:
            description = parsed.description
    emit(metrics(parsed.text if parsed is not None else raw, args.phrase, title, description, args.case_sensitive))
    return 0


if __name__ == "__main__":
    raise SystemExit(run(main))
