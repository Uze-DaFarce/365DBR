import sys; sys.stdout.reconfigure(encoding="utf-8")
from datetime import datetime
import http.server
import json
from pathlib import Path
import random
import socketserver
import threading
import time
from typing import Any
from urllib.parse import unquote, urlsplit
from playwright.sync_api import Browser, Playwright, sync_playwright

APP_DIR = Path(__file__).resolve().parent.parent


class SubAppHandler(http.server.SimpleHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    stall_network = False

    def log_message(self, format: str, *args: object) -> None:
        pass

    def translate_path(self, path: str) -> str:
        clean = unquote(urlsplit(path).path)
        if clean == "/365DBR":
            rel = ""
        elif clean.startswith("/365DBR/"):
            rel = clean[len("/365DBR/"):]
        else:
            rel = "__unmapped__"
        target = (APP_DIR / rel).resolve()
        if rel == "" or target == APP_DIR:
            return str(APP_DIR / "index.html")
        return str(target)

    def do_GET(self) -> None:
        if SubAppHandler.stall_network:
            time.sleep(4.5)
            try:
                self.send_error(504, "Simulated dead-air timeout")
            except Exception:
                pass
            return
        super().do_GET()


class ThreadingTCPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    allow_reuse_address = True
    daemon_threads = True


def _launch_chromium(p: Playwright) -> Browser:
    try:
        return p.chromium.launch(headless=True, channel="chrome")
    except Exception:
        return p.chromium.launch(headless=True)


def _pick_dynamic_vectors() -> tuple[str, int, list[dict[str, str]]]:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    seed = int(time.time_ns()) ^ sum(ord(c) for c in stamp)
    rng = random.Random(seed)

    readings: list[dict[str, Any]] = json.loads(
        (APP_DIR / "data" / "readings.json").read_text(encoding="utf-8")
    )
    chapter_days: dict[str, dict[str, list[str]]] = json.loads(
        (APP_DIR / "data" / "chapter_days.json").read_text(encoding="utf-8")
    )

    single_day_chapters: list[tuple[str, str, str]] = []
    for book, chs in chapter_days.items():
        if book == "GEN":
            continue
        for ch, days in chs.items():
            if len(days) == 1 and days[0] not in ("0101", "0102", "1231"):
                day = days[0]
                if (APP_DIR / "data" / day / "canonical_map.json").exists():
                    single_day_chapters.append((day, book, str(ch)))

    rng.shuffle(single_day_chapters)
    picked: list[dict[str, str]] = []
    used_day_indices: set[int] = set()

    for day, book, ch in single_day_chapters:
        day_idx = next((i for i, r in enumerate(readings) if r["day"] == day), -1)
        if day_idx <= 2 or day_idx >= len(readings) - 3:
            continue
        if any(abs(day_idx - u) < 5 for u in used_day_indices):
            continue
        cmap: dict[str, Any] = json.loads(
            (APP_DIR / "data" / day / "canonical_map.json").read_text(encoding="utf-8")
        )
        prefix = f"{book}.{ch}."
        vids = [v for v in cmap.keys() if v.startswith(prefix)]
        if len(vids) >= 4:
            chosen_vid = vids[min(2, len(vids) - 1)]
            verse_num = chosen_vid.split(".")[2]
            picked.append(
                {
                    "day": day,
                    "book": book,
                    "chapter": ch,
                    "verse": verse_num,
                    "vid": chosen_vid,
                }
            )
            used_day_indices.add(day_idx)
        if len(picked) == 3:
            break

    if len(picked) < 3:
        raise RuntimeError("Could not pick 3 distinct dynamic test chapters")
    return stamp, seed, picked


def test_offline_pwa_resilience() -> None:
    """Verify offline Verse View lookup, replaceState reload, dead-air timeout, Aa hiding, and auto-reconnect."""
    stamp, seed, picks = _pick_dynamic_vectors()
    vec_a, vec_b, vec_c = picks
    print(f"[Seed] stamp={stamp} seed={seed} picks={[v['vid'] for v in picks]}")

    httpd = ThreadingTCPServer(("127.0.0.1", 0), SubAppHandler)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}/365DBR"

    try:
        with sync_playwright() as p:
            browser = _launch_chromium(p)
            context = browser.new_context(service_workers="allow")
            page = context.new_page()

            # 1. Visit only index.html online for Day A; verify SW control, precached index JSONs, and online Aa buttons
            page.goto(f"{base}/index.html?startDate={vec_a['day']}", wait_until="domcontentloaded")
            page.wait_for_selector(".verse-block", timeout=10000)
            page.evaluate("""async () => {
                await navigator.serviceWorker.ready;
                if (!navigator.serviceWorker.controller) {
                    await new Promise((res) => {
                        navigator.serviceWorker.addEventListener('controllerchange', () => res(), { once: true });
                        setTimeout(res, 2000);
                    });
                }
            }""")
            assert page.evaluate("() => !!navigator.serviceWorker.controller"), "Service worker did not claim client"
            page.wait_for_selector("button[title='Word study']", timeout=5000)
            assert page.locator("button[title='Word study']").count() > 0

            caches_snapshot: dict[str, list[str]] = page.evaluate("""async () => {
                const names = await caches.keys();
                const dc = await caches.open('365dbr-static');
                const dkeys = (await dc.keys()).map(r => new URL(r.url).pathname);
                return { names, dkeys };
            }""")
            assert "/365DBR/data/readings.json" in caches_snapshot["dkeys"]
            assert "/365DBR/data/chapter_days.json" in caches_snapshot["dkeys"]
            assert all(not k.startswith("/365DBR/ws/") for k in caches_snapshot["dkeys"])

            # 2. Go offline and open bible.html?... for VecA (neighbor days never visited!)
            context.set_offline(True)
            page.goto(
                f"{base}/bible.html?book={vec_a['book']}&chapter={vec_a['chapter']}&verse={vec_a['verse']}",
                wait_until="domcontentloaded",
                timeout=10000,
            )
            page.wait_for_selector(".verse-block", timeout=5000)
            assert "Bible Browser" in page.title(), f"Expected bible.html, got '{page.title()}'"
            assert page.locator(f"[id='verse-{vec_a['vid']}']").count() == 1
            assert page.locator("button[title='Word study']").count() == 0, "Aa buttons must hide offline"

            # 3. Go online, view VecB in bible.html (history.replaceState), then reload offline
            context.set_offline(False)
            page.goto(f"{base}/bible.html?book={vec_b['book']}&chapter={vec_b['chapter']}&verse={vec_b['verse']}")
            page.wait_for_selector(f"[id='verse-{vec_b['vid']}']", timeout=8000)
            page.wait_for_timeout(650)

            context.set_offline(True)
            page.reload(wait_until="domcontentloaded", timeout=10000)
            page.wait_for_selector(f"[id='verse-{vec_b['vid']}']", timeout=5000)
            assert "Bible Browser" in page.title()

            # 4. Classroom dead air (navigator.onLine === true, packets stalling >4.5s)
            context.set_offline(False)
            SubAppHandler.stall_network = True
            t0 = time.monotonic()
            page.goto(
                f"{base}/bible.html?book={vec_a['book']}&chapter={vec_a['chapter']}&verse={vec_a['verse']}",
                wait_until="domcontentloaded",
                timeout=10000,
            )
            page.wait_for_selector(f"[id='verse-{vec_a['vid']}']", timeout=5000)
            elapsed = time.monotonic() - t0
            assert elapsed < 3.8, f"Dead-air navigation took too long: {elapsed:.3f}s"
            page.wait_for_timeout(1700)
            assert page.locator("button[title='Word study']").count() == 0, "Aa buttons must hide during dead air"
            SubAppHandler.stall_network = False

            # 5. Uncached chapter offline -> clean Retry button -> automatic recovery on 'online'
            context.set_offline(True)
            page.goto(
                f"{base}/bible.html?book={vec_c['book']}&chapter={vec_c['chapter']}&verse={vec_c['verse']}",
                wait_until="domcontentloaded",
            )
            page.wait_for_selector("button:has-text('Retry')", timeout=5000)
            context.set_offline(False)
            page.evaluate("() => window.dispatchEvent(new Event('online'))")
            page.wait_for_selector(f"[id='verse-{vec_c['vid']}']", timeout=8000)

            browser.close()
    finally:
        SubAppHandler.stall_network = False
        httpd.shutdown()


if __name__ == "__main__":
    test_offline_pwa_resilience()
    print("test_offline_pwa_resilience PASSED.")
