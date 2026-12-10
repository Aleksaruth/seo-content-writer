"""Resolve HTML links offline unless exact network origins are explicitly allowed."""
import math
import socket
import urllib.error
import urllib.request
from urllib.parse import urldefrag, urljoin, urlsplit

from _common import emit, parse_html, parser, read, run


def origin(url, origin_only=False):
    s = urlsplit(url)
    if (
        s.scheme not in {"https", "http"} or not s.hostname or s.username is not None
        or s.password is not None or s.query or s.fragment or "\\" in url
        or any(ord(c) <= 32 for c in url)
        or (origin_only and s.path not in {"", "/"})
    ):
        raise ValueError("Разрешены HTTP(S) URL без учётных данных и query; origin указывается без пути.")
    return s.scheme, s.hostname.encode("idna").decode(), s.port or (443 if s.scheme == "https" else 80)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def probe(url, allowed, timeout, max_redirects):
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    history = []
    visited = set()
    current = url
    for depth in range(max_redirects + 1):
        try:
            permitted = origin(current) in allowed
        except ValueError:
            permitted = False
        if not permitted:
            return {"state": "blocked_redirect" if history else "outside_allowlist", "redirects": history}
        if current in visited:
            return {"state": "redirect_loop", "redirects": history}
        visited.add(current)
        try:
            # GET works on sites that do not implement HEAD. No body is read.
            with client.open(urllib.request.Request(current, headers={"User-Agent": "seo-content-writer-link-check/1"}), timeout=timeout) as response:
                return {"state": "ok", "status": response.status, "redirects": history}
        except urllib.error.HTTPError as response:
            with response:
                status, location = response.code, response.headers.get("Location")
            if status in {301, 302, 303, 307, 308} and location:
                history.append(status)
                if depth == max_redirects:
                    return {"state": "redirect_limit", "status": status, "redirects": history}
                try:
                    current = urldefrag(urljoin(current, location)).url
                except ValueError:
                    return {"state": "blocked_redirect", "redirects": history}
                continue
            return {"state": "access_error" if status in {401, 403, 407, 429} else "http_error",
                    "status": status, "redirects": history}
        except (TimeoutError, socket.timeout):
            return {"state": "timeout", "redirects": history}
        except urllib.error.URLError as exc:
            state = "timeout" if isinstance(exc.reason, (TimeoutError, socket.timeout)) else "network_error"
            return {"state": state, "redirects": history}
    raise AssertionError("Unreachable")


def check_links(links, base, allowed, timeout, max_redirects):
    results = []
    cache = {}
    for href in links:
        href = href.strip()
        if not href or href.startswith("#"):
            results.append({"href": href, "state": "skipped_fragment_or_empty"})
            continue
        try:
            scheme = urlsplit(href).scheme.lower()
            if scheme and scheme not in {"http", "https"}:
                results.append({"scheme": scheme, "state": "skipped_scheme"})
                continue
            target = urldefrag(urljoin(base or "", href)).url
            if not urlsplit(target).netloc:
                results.append({"state": "missing_base"})
                continue
            origin(target)
        except ValueError:
            results.append({"state": "unsafe_or_invalid_url"})
            continue
        if target not in cache:
            cache[target] = probe(target, allowed, timeout, max_redirects) if allowed else {"state": "not_checked"}
        results.append({"url": target, **cache[target]})
    return results


def main():
    p = parser(__doc__)
    p.add_argument("--base", help="Absolute HTTP(S) page URL for relative links")
    p.add_argument("--allow-origin", action="append", default=[], help="Exact scheme://host[:port]; repeat to allow more")
    p.add_argument("--timeout", type=float, default=5, help="Timeout in seconds per request (0 < t <= 30)")
    p.add_argument("--max-redirects", type=int, default=5)
    p.add_argument("--max-links", type=int, default=50)
    args = p.parse_args()
    if not math.isfinite(args.timeout) or not 0 < args.timeout <= 30 or not 0 <= args.max_redirects <= 10:
        raise ValueError("Недопустимый тайм-аут или лимит редиректов.")
    if not 1 <= args.max_links <= 200:
        raise ValueError("Лимит ссылок должен быть от 1 до 200.")
    if args.base:
        origin(args.base)
    allowed = {origin(url, origin_only=True) for url in args.allow_origin}
    links = list(dict.fromkeys(parse_html(read(args.input)).links))
    results = check_links(links[:args.max_links], args.base, allowed, args.timeout, args.max_redirects)
    emit({"network_enabled": bool(allowed), "total_links": len(links), "truncated": len(links) > args.max_links, "links": results})
    acceptable = {"ok", "not_checked", "skipped_fragment_or_empty", "skipped_scheme"}
    return int(len(links) > args.max_links or any(item["state"] not in acceptable for item in results))


if __name__ == "__main__":
    raise SystemExit(run(main))
