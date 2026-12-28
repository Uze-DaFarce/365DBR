import argparse
import datetime
import http.server
import json
import math
import os
import re
import socketserver
import threading
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests
from bible_common import validate_safe_relative_path
from playwright.sync_api import sync_playwright

APP_DIR = Path(__file__).resolve().parent
REPO_ROOT = APP_DIR.parents[1]
DATA_DIR = str(APP_DIR / "data")
PRODUCTION_DATA_URL = "https://mt-sin.ai/365DBR/data"
BASE_SITE_URL = "https://mt-sin.ai"
SITEMAP_PATH = REPO_ROOT / "sitemap.xml"
MTSINAI_SITEMAP_PATH = REPO_ROOT / "apps" / "mtsinai" / "sitemap.xml"
TTS_DIR = REPO_ROOT / "apps" / "mtsinai" / "tts"
_NOOP_WORKER = b"/* static compile does not register a service worker */\n"
_WORKER_PATHS = frozenset({"/365DBR/dbr-pwa.js", "/365DBR/sw.js"})
_CONTENT_TYPES = {
    ".json": "application/json",
    ".js": "text/javascript",
    ".mjs": "text/javascript",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".webmanifest": "application/manifest+json",
    ".css": "text/css",
    ".html": "text/html",
    ".wasm": "application/wasm",
    ".onnx": "application/octet-stream",
}
_STALE_365_LOCS = frozenset({f"{BASE_SITE_URL}/365DBR/What_We_Know.html"})
_URL_BLOCK_RE = re.compile(r"[ \t]*<url>\n.*?\n[ \t]*</url>", re.DOTALL)
_LOC_RE = re.compile(r"<loc>([^<]+)</loc>")
_LASTMOD_RE = re.compile(r"<lastmod>[^<]*</lastmod>")
_DAY_LOC_RE = re.compile(rf"^{re.escape(BASE_SITE_URL)}/365DBR/data/(\d{{4}})/index\.html$")
WORDS_PER_MINUTE = 180
_SCRIPT_RE = re.compile(r"<script\b[^>]*>.*?</script>", re.IGNORECASE | re.DOTALL)
_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_MIN_READ_RE = re.compile(r"\d+ min read")


def strip_static_scripts(html: str) -> str:
    """Drop every script. A crawler that runs one would replace the saved reading."""
    stripped = _COMMENT_RE.sub("", _SCRIPT_RE.sub("", html))
    if re.search(r"<script\b", stripped, re.IGNORECASE):
        raise ValueError("script tag remained after strip")
    if "verse-block" not in stripped:
        raise ValueError("strip removed the reading")
    return stripped


def _extract_text(nodes: object) -> str:
    """Same walk as extractText() in src/index.jsx. Titles stay out of the count."""
    if not isinstance(nodes, list):
        return ""
    out = ""
    for node in nodes:
        if not isinstance(node, dict):
            continue
        if node.get("name") == "br":
            if out and not out[-1].isspace():
                out += " "
            continue
        if node.get("type") == "text":
            piece = str(node.get("text") or "")
        else:
            piece = _extract_text(node.get("items"))
        if not piece:
            continue
        if node.get("name") == "para" and out and not out[-1].isspace() and not piece[0].isspace():
            out += " "
        out += piece
    return out


def default_focal_code(canonical: dict[str, Any]) -> str:
    """Match the reader's fresh-load default: LSB, else LSV, else the first English slot."""
    for block in canonical.values():
        if not isinstance(block, dict):
            continue
        verses = block.get("verses")
        if not isinstance(verses, dict):
            continue
        keys = [str(key) for key in verses if str(key) != "HEB"]
        # Same branch as pickDefaultFocal() in src/index.jsx (fresh localStorage).
        if "lsb" in keys:
            return "lsb"
        if "lsv" in keys:
            return "lsv"
        return keys[0] if keys else ""
    return ""


def focal_reading_minutes(canonical: dict[str, Any]) -> int:
    code = default_focal_code(canonical)
    if not code:
        return 0
    words = 0
    for block in canonical.values():
        if not isinstance(block, dict):
            continue
        verses = block.get("verses")
        if not isinstance(verses, dict):
            continue
        text = _extract_text(verses.get(code)).strip()
        if text:
            words += len(text.split())
    if words <= 0:
        return 0
    return math.ceil(words / WORDS_PER_MINUTE)


def ensure_focal_min_read(html: str, minutes: int) -> str:
    """Static crawler HTML uses the default focal translation at 180 wpm."""
    label = f"{minutes} min read"
    if minutes <= 0:
        return re.sub(r'<span class="opacity-75"> · \d+ min read</span>', "", html, count=1)
    if label in html and all(item == label for item in _MIN_READ_RE.findall(html)):
        return html
    replaced, count = _MIN_READ_RE.subn(label, html, count=1)
    if count:
        return replaced
    needle = 'tracking-widest text-stone-400 max-w-xl mx-auto">'
    start = html.find(needle)
    if start == -1:
        raise ValueError("reading label span missing; cannot stamp min read")
    close = html.find("</span>", start)
    if close == -1:
        raise ValueError("reading label span unclosed")
    return html[:close] + f'<span class="opacity-75"> · {label}</span>' + html[close:]


def start_server(server_ready_event, port_container):
    try:
        app_dir = str(APP_DIR)

        class QuietHandler(http.server.SimpleHTTPRequestHandler):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, directory=app_dir, **kwargs)

            def log_message(self, format, *args):
                pass

        with socketserver.TCPServer(("", 0), QuietHandler) as httpd:
            port = httpd.server_address[1]
            port_container[0] = port
            server_ready_event.set()
            httpd.serve_forever()
    except Exception as e:
        print(f"Server error: {e}")
        server_ready_event.set()


def attach_failure_log(page) -> None:
    """Print the URL for every HTTP 4xx/5xx response and every transport failure."""

    def on_response(response) -> None:
        if response.status >= 400:
            print(f"  [HTTP {response.status}] {response.url}")

    def on_request_failed(request) -> None:
        print(f"  [Request Failed] {request.url} {request.failure or ''}")

    page.on("response", on_response)
    page.on("requestfailed", on_request_failed)


def _content_type(path: Path) -> str:
    return _CONTENT_TYPES.get(path.suffix.lower(), "application/octet-stream")


def _safe_file(root: Path, rel: str) -> Path | None:
    """Resolve rel under root. Reject traversal and anything that is not a file."""
    if not rel or rel.startswith(("/", "\\")) or not validate_safe_relative_path(rel):
        return None
    base = root.resolve()
    candidate = (base / rel).resolve()
    if candidate != base and base not in candidate.parents:
        return None
    if candidate.is_file():
        return candidate
    return None


def _is_loopback_query_api(hostname: str | None, port: int | None) -> bool:
    return port == 8765 and hostname in {"127.0.0.1", "localhost", "::1"}


def setup_data_interception(page, base_url):
    def handle_route(route):
        url = route.request.url
        parsed = urlparse(url)
        path = parsed.path

        # Word-study feature detection. Nothing is listening during a static compile.
        if _is_loopback_query_api(parsed.hostname, parsed.port):
            route.fulfill(status=200, body=b'{"ok":false}', content_type="application/json")
            return

        # The compile server root is the app directory, so /365DBR/... and /mtsinai/tts/... miss it.
        # Service worker registration fans out more of those absolute URLs, so answer it with a no-op.
        if path in _WORKER_PATHS:
            route.fulfill(status=200, body=_NOOP_WORKER, content_type="text/javascript")
            return
        if path == "/favicon.ico" or path.endswith("/favicon.ico"):
            route.fulfill(status=200, body=b"", content_type="image/x-icon")
            return

        if path.startswith("/365DBR/"):
            local = _safe_file(APP_DIR, path.removeprefix("/365DBR/"))
            if local is not None:
                route.fulfill(status=200, body=local.read_bytes(), content_type=_content_type(local))
                return

        if path.startswith("/mtsinai/tts/"):
            local = _safe_file(TTS_DIR, path.removeprefix("/mtsinai/tts/"))
            if local is not None:
                route.fulfill(status=200, body=local.read_bytes(), content_type=_content_type(local))
                return

        split_token = "/data/"
        if split_token in url:
            try:
                rel_path = url.split(split_token)[1]
                if not validate_safe_relative_path(rel_path):
                    print(f"  [Blocked] Unsafe path requested: {rel_path}")
                    route.abort("accessdenied")
                    return

                local_path = os.path.join(DATA_DIR, rel_path.replace("/", os.sep))
                if os.path.exists(local_path) and os.path.isfile(local_path):
                    print(f"  [Served Local] {rel_path}")
                    with open(local_path, "rb") as f:
                        route.fulfill(status=200, body=f.read(), content_type="application/json")
                        return

                if rel_path.endswith(".json"):
                    prod_url = f"{PRODUCTION_DATA_URL}/{rel_path}"
                    print(f"  [Fallback Prod] {prod_url}")
                    try:
                        resp = requests.get(prod_url, timeout=5)
                        if resp.status_code == 200:
                            route.fulfill(status=200, body=resp.content, content_type="application/json")
                            return
                    except Exception as e:
                        print(f"  [Fallback Error] {prod_url}: {e}")

            except Exception as e:
                print(f"Interceptor Error: {e}")

        route.continue_()

    page.route("**/*", handle_route)


def compile_readings(browser, readings, base_url, limit=None) -> list[str]:
    print("Compiling Daily Readings...")
    written: list[str] = []
    total = len(readings)
    if limit:
        readings = readings[:limit]
        total = limit

    page = browser.new_page()

    # 🔴 DIAGNOSTIC LISTENERS 🔴
    page.on("console", lambda msg: print(f"  [React Console]: {msg.text}"))
    page.on("pageerror", lambda err: print(f"  [JS CRASH!]: {err}"))
    attach_failure_log(page)

    setup_data_interception(page, base_url)

    for i, day in enumerate(readings):
        if i > 0 and i % 60 == 0:
            page.close()
            page = browser.new_page()
            page.on("console", lambda msg: print(f"  [React Console]: {msg.text}"))
            page.on("pageerror", lambda err: print(f"  [JS CRASH!]: {err}"))
            attach_failure_log(page)
            setup_data_interception(page, base_url)

        mmdd = day["day"]
        day_dir = os.path.join(DATA_DIR, mmdd)
        os.makedirs(day_dir, exist_ok=True)
        output_file = os.path.join(day_dir, "index.html")

        url = f"{base_url}/index.html?startDate={mmdd}&static=true"
        print(f"\n[{i + 1}/{total}] Processing {mmdd}...")

        try:
            response = page.goto(url, wait_until="networkidle", timeout=15000)
            if not response or response.status != 200:
                raise RuntimeError(f"Status {response.status if response else 'None'}")

            page.wait_for_selector(".verse-block", timeout=6000)
            try:
                page.wait_for_selector("text=/\\d+ min read/", timeout=3000)
            except Exception:
                print("  [Warn] min read not painted; stamping from the focal translation")

            canonical_url = f"{BASE_SITE_URL}/365DBR/data/{mmdd}/index.html"
            page.evaluate(
                """(canonUrl) => {
                document.querySelectorAll('a[href*="bible.html"]').forEach(link => link.remove());
                let link = document.querySelector('link[rel="canonical"]');
                if (!link) {
                    link = document.createElement('link');
                    link.setAttribute('rel', 'canonical');
                    document.head.appendChild(link);
                }
                link.setAttribute('href', canonUrl);
            }""",
                canonical_url,
            )

            map_path = os.path.join(day_dir, "canonical_map.json")
            with open(map_path, encoding="utf-8") as map_file:
                payload = json.load(map_file)
            if not isinstance(payload, dict):
                raise ValueError(f"{mmdd} canonical_map.json is not an object")
            minutes = focal_reading_minutes(payload)
            html = ensure_focal_min_read(strip_static_scripts(page.content()), minutes)

            with open(output_file, "w", encoding="utf-8") as f:
                f.write(html)
            written.append(mmdd)

        except Exception as e:
            print(f"  [Error]: {e}")
            continue

    page.close()
    print("\nDaily Readings Compilation Complete.")
    return written


def _day_url_block(day: str, today: str) -> str:
    return (
        "  <url>\n"
        f"    <loc>{BASE_SITE_URL}/365DBR/data/{day}/index.html</loc>\n"
        f"    <lastmod>{today}</lastmod>\n"
        "    <changefreq>monthly</changefreq>\n"
        "    <priority>0.8</priority>\n"
        "  </url>"
    )


def _stamp_day_lastmod(block: str, today: str) -> str:
    stamped, count = _LASTMOD_RE.subn(f"<lastmod>{today}</lastmod>", block, count=1)
    if count != 1:
        raise ValueError("day sitemap entry is missing <lastmod>")
    return stamped


def update_sitemap(updated_days: list[str]) -> None:
    """Stamp lastmod only on daily pages this run wrote, and mirror both copies.

    What_We_Know.html is removed. Every other URL is copied through unchanged,
    including 365DBR pages this run did not write.
    """
    today = datetime.date.today().isoformat()
    day_set: set[str] = set()
    for day in updated_days:
        if not re.fullmatch(r"\d{4}", day):
            raise ValueError(f"Invalid reading day: {day}")
        day_set.add(day)

    source = SITEMAP_PATH.read_text(encoding="utf-8")
    matches = list(_URL_BLOCK_RE.finditer(source))
    if not matches:
        raise ValueError(f"{SITEMAP_PATH} has no <url> entries")

    pieces: list[str] = []
    cursor = 0
    seen_days: set[str] = set()
    for match in matches:
        block = match.group(0)
        loc_match = _LOC_RE.search(block)
        if loc_match is None:
            raise ValueError("sitemap <url> is missing <loc>")
        loc = loc_match.group(1).strip()
        if loc in _STALE_365_LOCS:
            start = match.start()
            if start > cursor and source[start - 1] == "\n":
                start -= 1
            pieces.append(source[cursor:start])
            cursor = match.end()
            continue
        day_match = _DAY_LOC_RE.fullmatch(loc)
        if day_match:
            day = day_match.group(1)
            seen_days.add(day)
            if day in day_set:
                block = _stamp_day_lastmod(block, today)
        pieces.append(source[cursor : match.start()])
        pieces.append(block)
        cursor = match.end()
    pieces.append(source[cursor:])
    updated = "".join(pieces)

    missing = [day for day in updated_days if day not in seen_days]
    if missing:
        extra = "\n".join(_day_url_block(day, today) for day in missing)
        close = updated.rfind("</urlset>")
        if close == -1:
            raise ValueError("sitemap is missing </urlset>")
        updated = f"{updated[:close]}{extra}\n{updated[close:]}"

    if not updated.endswith("\n"):
        updated += "\n"

    for path in (SITEMAP_PATH, MTSINAI_SITEMAP_PATH):
        print(f"Updating {path}...")
        path.write_text(updated, encoding="utf-8")


def validate_args(args):
    if args.day and not re.match(r"^(\d{4}|\d{4}-\d{4})$", args.day):
        raise ValueError("Invalid day format.")
    if args.month and not re.match(r"^(\d{2}|\d{2}-\d{2})$", args.month):
        raise ValueError("Invalid month format.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--day")
    parser.add_argument("--month")
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--sitemap-only", action="store_true")
    parser.add_argument("--no-sitemap", action="store_true", help="Compile HTML without writing sitemap.xml.")
    args = parser.parse_args()

    try:
        validate_args(args)
    except ValueError as e:
        return print(e)

    with open(os.path.join(DATA_DIR, "readings.json"), encoding="utf-8") as f:
        all_readings = json.load(f)

    if args.sitemap_only:
        return update_sitemap([])

    server_ready = threading.Event()
    port_container = [0]
    threading.Thread(target=start_server, args=(server_ready, port_container), daemon=True).start()
    server_ready.wait()
    if port_container[0] == 0:
        return print("Failed to start server.")

    base_url = f"http://localhost:{port_container[0]}"
    targets = all_readings
    if args.day:
        if "-" in args.day:
            targets = [r for r in all_readings if args.day.split("-")[0] <= r["day"] <= args.day.split("-")[1]]
        else:
            targets = [r for r in all_readings if r["day"] == args.day]

    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(headless=True)
        except Exception as launch_error:
            print(f"Bundled Chromium unavailable ({launch_error}); using system Chrome.")
            browser = p.chromium.launch(headless=True, channel="chrome")
        written = compile_readings(browser, targets, base_url, limit=args.limit)
        browser.close()

    if not args.no_sitemap:
        update_sitemap(written)


if __name__ == "__main__":
    main()
