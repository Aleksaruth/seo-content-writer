"""Editorial hints, not an authorship detector."""
import json
import re
from pathlib import Path

from _common import emit, parser, read, run, source_text

DEFAULT = Path(__file__).resolve().parents[1] / "assets" / "ai-patterns-ru.json"


def find_patterns(text, dictionary):
    if not isinstance(dictionary, dict) or dictionary.get("version") != 1:
        raise ValueError("Ожидается словарь версии 1.")
    patterns = dictionary.get("patterns")
    if not isinstance(patterns, list):
        raise ValueError("Ожидается массив patterns.")
    ids = set()
    matches = []
    for item in patterns:
        keys = {"id", "category", "pattern", "note"}
        if not isinstance(item, dict) or not all(isinstance(item.get(key), str) and item[key] for key in keys):
            raise ValueError("Элемент patterns должен иметь id, category, pattern и note.")
        if item["id"] in ids:
            raise ValueError("Повторяющийся идентификатор шаблона.")
        ids.add(item["id"])
        for match in re.finditer(item["pattern"], text, re.IGNORECASE):
            start, end = match.span()
            if start == end:
                raise ValueError(f"Шаблон {item['id']} находит пустую строку.")
            matches.append({
                "id": item["id"], "category": item["category"], "note": item["note"],
                "start": start, "end": end, "match": match.group(),
                "context": text[max(0, start - 60):end + 60],
            })
    return sorted(matches, key=lambda match: (match["start"], match["id"]))


def main():
    p = parser(__doc__)
    p.add_argument("--format", choices=("auto", "text", "html"), default="auto")
    p.add_argument("--dictionary", type=Path, default=DEFAULT, help="Trusted local JSON dictionary")
    args = p.parse_args()
    raw = read(args.input)
    parsed = source_text(raw, args.input, args.format)
    text = parsed.text if parsed is not None else raw
    emit({"matches": find_patterns(text, json.loads(read(args.dictionary))), "authorship_inference": False})
    return 0


if __name__ == "__main__":
    raise SystemExit(run(main))
