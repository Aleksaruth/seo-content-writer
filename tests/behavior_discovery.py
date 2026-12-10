"""Confirm global skill discovery via the installed Codex app-server protocol."""

import argparse
import json
from pathlib import Path
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor, TimeoutError


def read_reply(stream, request_id):
    for line in stream:
        if line.startswith("{"):
            event = json.loads(line)
            if event.get("id") == request_id:
                return event
    return {"error": "App server closed stdout before sending a reply"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--installation", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    expected = (args.installation / "SKILL.md").resolve()
    with tempfile.TemporaryDirectory(prefix="seo-content-writer-discovery-") as directory:
        root = Path(directory)
        cwds = [root / "project-one", root / "project-two"]
        for cwd in cwds:
            cwd.mkdir()
        messages = [
            {"id": 1, "method": "initialize", "params": {
                "clientInfo": {"name": "seo-content-writer-check", "version": "1.0"},
                "capabilities": {"experimentalApi": True},
            }},
            {"method": "initialized"},
            {"id": 2, "method": "skills/list", "params": {
                "cwds": [str(cwd) for cwd in cwds], "forceReload": True,
            }},
        ]
        with subprocess.Popen(["codex", "app-server"], cwd=root, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              encoding="utf-8", errors="replace") as process:
            with ThreadPoolExecutor(max_workers=1) as reader:
                try:
                    process.stdin.write(json.dumps(messages[0]) + "\n")
                    process.stdin.flush()
                    initialized = reader.submit(read_reply, process.stdout, 1).result(timeout=45)
                    if "error" in initialized:
                        reply = initialized
                    else:
                        process.stdin.write("".join(json.dumps(x) + "\n" for x in messages[1:]))
                        process.stdin.flush()
                        reply = reader.submit(read_reply, process.stdout, 2).result(timeout=45)
                except TimeoutError:
                    reply = {"error": "App server did not reply within 45 seconds"}
                finally:
                    process.terminate()
        entries = reply.get("result", {}).get("data", [])
        found = [
            {"project": entry["cwd"], "matches": [
                {k: skill.get(k) for k in ("name", "path", "scope", "enabled", "interface")}
                for skill in entry.get("skills", [])
                if skill.get("name") == "seo-content-writer"
            ]}
            for entry in entries
        ]
        passed = len(found) == len(cwds) and all(
            any(Path(skill["path"]).resolve() == expected and skill.get("enabled") is not False
                for skill in item["matches"])
            for item in found
        )
        args.output.write_text(json.dumps({"projects": found, "passed": passed,
                                          "error": reply.get("error")},
                                         ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Global discovery in {len(found)} temporary projects: {passed}")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
