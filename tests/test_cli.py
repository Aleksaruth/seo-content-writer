import contextlib
import hashlib
import json
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"


class Replies(BaseHTTPRequestHandler):
    def do_GET(self):
        paths = {
            "/ok": (200, None), "/moved": (301, "/found"), "/found": (302, "/ok"),
            "/gone": (404, None), "/error": (500, None), "/access": (403, None),
            "/outside": (302, "http://example.invalid/"), "/loop": (301, "/loop"),
            "/private-query": (302, "/ok?test=dummy"), "/slow": (200, None),
        }
        code, destination = paths[self.path]
        if self.path == "/slow":
            time.sleep(0.45)
        self.send_response(code)
        if destination:
            self.send_header("Location", destination)
        self.end_headers()

    def log_message(self, *args):
        pass


@contextlib.contextmanager
def server():
    with ThreadingHTTPServer(("127.0.0.1", 0), Replies) as httpd:
        worker = threading.Thread(target=httpd.serve_forever, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{httpd.server_port}"
        finally:
            httpd.shutdown()
            worker.join(timeout=2)


class CLITests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)

    def file(self, name, data):
        path = self.base / name
        if isinstance(data, bytes):
            path.write_bytes(data)
        else:
            path.write_text(data, encoding="utf-8")
        return path

    def invoke(self, script, file, *options, code=0):
        before = hashlib.sha256(file.read_bytes()).hexdigest() if file.exists() else None
        reply = subprocess.run(
            [sys.executable, str(SCRIPTS / (script + ".py")), str(file), *map(str, options)],
            capture_output=True, encoding="utf-8", timeout=12, check=False,
        )
        self.assertEqual(reply.returncode, code, reply.stdout + reply.stderr)
        if before is not None:
            self.assertEqual(hashlib.sha256(file.read_bytes()).hexdigest(), before)
        return json.loads(reply.stdout)

    def test_cyrillic_entities_metadata_and_counts(self):
        path = self.file("body.html", '<head><title>Ёж &amp; кот</title><meta name="description" content="А Б"></head>'
                                    '<p>Ёж&nbsp;и кот.</p><p>ёж и кот</p><script>кот</script>')
        out = self.invoke("text_metrics", path, "--phrase", "Ёж и кот", "--phrase", "ёж", "--phrase", "ё")
        self.assertEqual(out["words"], 6)
        self.assertEqual(out["characters"], 18)
        self.assertEqual(out["characters_without_whitespace"], 13)
        self.assertEqual([r["count"] for r in out["exact_matches"]], [2, 2, 0])
        self.assertEqual(out["meta_length"], {"title": 8, "description": 3})
        self.assertEqual(out["repeated_phrases"], [{"text": "ёж и кот", "count": 2}])
        exact = self.invoke("text_metrics", path, "--phrase", "Ёж", "--case-sensitive")
        self.assertEqual(exact["exact_matches"][0]["count"], 1)

    def test_empty_and_invalid_inputs(self):
        empty = self.file("empty.txt", "\ufeff")
        self.assertEqual(self.invoke("text_metrics", empty)["words"], 0)
        self.assertIn("error", self.invoke("text_metrics", empty, "--phrase", " ", code=2))
        self.assertIn("error", self.invoke("text_metrics", self.file("bad.txt", b"\xff"), code=2))
        self.assertIn("error", self.invoke("check_html", self.base / "missing.html", code=2))
        self.assertEqual(self.invoke("check_links", empty)["links"], [])
        self.assertIn("error", self.invoke("check_links", empty, "--timeout", "nan", code=2))
        self.assertIn("error", self.invoke("text_metrics", empty, "--format", "bad", code=2))

    def test_html_clean_and_cms_h1(self):
        valid = self.file("valid.html", "<h1>Тема</h1><h2>Условия</h2><p><strong>Детали</strong></p>"
                                      '<table><tbody><tr><th scope="col">Цены</th></tr></tbody></table>')
        self.assertEqual(self.invoke("check_html", valid)["issues"], [])
        no_h1 = self.file("cms.html", "<h2>Условия</h2><p>Детали</p>")
        self.assertEqual(self.invoke("check_html", no_h1, "--h1", "none")["issues"], [])
        self.assertIn("h1_count", {r["code"] for r in self.invoke("check_html", no_h1, code=1)["issues"]})

    def test_html_issues_and_preservation(self):
        path = self.file("issues.html", '<h1>Заголовок</h1><h3>Скачок</h3><ul>Текст<p>Абзац</ul>'
                                      '<!--комментарий--><div class="hero"><a href="java&#9;script:x">Ссылка</a>')
        issues = {r["code"] for r in self.invoke("check_html", path, code=1)["issues"]}
        self.assertTrue({"heading_jump", "invalid_nesting", "invalid_text_parent", "unclosed_tag", "comment",
                         "attribute_not_allowed", "tag_not_allowed", "unsafe_link_scheme"} <= issues)
        original = self.file("layout.html", '<!doctype html><div id="panel"><p class="important">Текст</p></div>')
        self.assertEqual(self.invoke("check_html", original, "--profile", "preserve")["issues"], [])

    def test_ai_dictionary_case_forms_and_context(self):
        fixture = self.file("dictionary.json", json.dumps({
            "version": 1, "patterns": [{
                "id": "example", "category": "test", "pattern": r"\bданн(?:ый|ого)\b", "note": "Проверить контекст.",
            }],
        }))
        path = self.file("body.html", "<p>ДАННЫЙ образец и свойства данного образца. Переданный файл.</p><script>данный</script>")
        out = self.invoke("check_ai_patterns", path, "--dictionary", fixture)
        self.assertEqual([m["match"] for m in out["matches"]], ["ДАННЫЙ", "данного"])
        self.assertTrue(all("образец" in m["context"] for m in out["matches"]))
        self.assertFalse(out["authorship_inference"])
        self.assertEqual(self.invoke("check_ai_patterns", self.file("empty.txt", ""), "--dictionary", fixture)["matches"], [])
        bad = self.file("bad.json", '{"version": 1, "patterns": [null]}')
        self.assertIn("error", self.invoke("check_ai_patterns", path, "--dictionary", bad, code=2))

    def test_default_dictionary(self):
        path = self.file("default.txt", "В СОВРЕМЕННОМ МИРЕ стоит отметить этот факт.")
        self.assertGreaterEqual(len(self.invoke("check_ai_patterns", path)["matches"]), 2)

    def test_link_offline_allowlist_and_sensitive_query(self):
        path = self.file("links.html", '<a href="leaf#x">a</a><a href="/other?token=dummy">b</a>'
                                      '<a href="https://user:pass@example.com/">c</a><a href="mailto:test@example.com">d</a>')
        out = self.invoke("check_links", path, "--base", "https://example.com/parent/", code=1)
        self.assertFalse(out["network_enabled"])
        self.assertEqual(out["links"][0], {"url": "https://example.com/parent/leaf", "state": "not_checked"})
        self.assertEqual([r["state"] for r in out["links"][1:]], ["unsafe_or_invalid_url", "unsafe_or_invalid_url", "skipped_scheme"])
        self.assertNotIn("dummy", json.dumps(out))
        self.assertNotIn("pass", json.dumps(out))

    def test_link_http_status_redirect_and_timeout(self):
        path = self.file("local.html", "".join(f'<a href="{url}">link</a>' for url in
                         ("ok", "moved", "gone", "error", "access", "outside", "loop", "private-query", "slow")))
        with server() as base:
            out = self.invoke("check_links", path, "--base", base + "/", "--allow-origin", base, "--timeout", ".2", code=1)
        rows = out["links"]
        self.assertEqual([r.get("status") for r in rows[:5]], [200, 200, 404, 500, 403])
        self.assertEqual(rows[1]["redirects"], [301, 302])
        self.assertEqual([r["state"] for r in rows[4:]], ["access_error", "blocked_redirect", "redirect_loop", "blocked_redirect", "timeout"])
        self.assertNotIn("dummy", json.dumps(out))


if __name__ == "__main__":
    unittest.main()
