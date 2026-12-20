import http.server
import json
import math
import random
import socketserver
import threading
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote, urlsplit

from playwright.sync_api import Browser, Playwright, sync_playwright

APPS_DIR = Path(__file__).resolve().parents[2]
DBR_DIR = APPS_DIR / "365DBR"


class ProductionCspAppsHandler(http.server.SimpleHTTPRequestHandler):
    """Serves apps/ with the exact production CSP and MIME headers from tts/.htaccess."""

    protocol_version = "HTTP/1.1"
    extensions_map = {
        **http.server.SimpleHTTPRequestHandler.extensions_map,
        ".wasm": "application/wasm",
        ".mjs": "text/javascript",
        ".js": "text/javascript",
        ".onnx": "application/octet-stream",
        ".bin": "application/octet-stream",
        ".json": "application/json",
    }

    def log_message(self, format: str, *args: object) -> None:
        pass

    def end_headers(self) -> None:
        clean = unquote(urlsplit(self.path).path)
        if clean.endswith("/mts-tts-worker.js"):
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; script-src 'self' 'wasm-unsafe-eval'; connect-src 'self'; worker-src 'none'; base-uri 'none'",
            )
        elif clean.endswith("/audition.html"):
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self'; worker-src 'self'; base-uri 'self'",
            )
        self.send_header("X-Content-Type-Options", "nosniff")
        super().end_headers()

    def translate_path(self, path: str) -> str:
        clean = unquote(urlsplit(path).path)
        rel = clean.lstrip("/")
        target = (APPS_DIR / rel).resolve()
        if target.is_dir():
            return str(target / "index.html")
        return str(target)


class ThreadingTCPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    allow_reuse_address = True
    daemon_threads = True


def _launch_browser(p: Playwright) -> Browser:
    for launcher in (
        lambda: p.chromium.launch(headless=True, channel="chrome"),
        lambda: p.chromium.launch(headless=True),
        lambda: p.firefox.launch(headless=True),
    ):
        try:
            return launcher()
        except Exception:
            continue
    raise RuntimeError("No Playwright browser binary available")


def _extract_ast_text(nodes: object) -> str:
    if not isinstance(nodes, list):
        return ""
    parts: list[str] = []
    for n in nodes:
        if not isinstance(n, dict):
            continue
        if n.get("type") == "text":
            parts.append(str(n.get("text") or ""))
        elif isinstance(n.get("items"), list):
            parts.append(_extract_ast_text(n["items"]))
    return "".join(parts)


def _pick_dynamic_verse_pair() -> tuple[str, str]:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    seed = int(time.time_ns()) ^ sum(ord(c) for c in stamp)
    rng = random.Random(seed)

    chapter_days = json.loads((DBR_DIR / "data" / "chapter_days.json").read_text(encoding="utf-8"))
    pool: list[tuple[str, str, str]] = []
    for book, chs in chapter_days.items():
        if book == "GEN":
            continue
        for ch, days in chs.items():
            if len(days) == 1 and days[0] not in ("0101", "0102", "1231"):
                if (DBR_DIR / "data" / days[0] / "canonical_map.json").is_file():
                    pool.append((book, ch, days[0]))

    rng.shuffle(pool)
    for book, ch, day in pool:
        raw = json.loads((DBR_DIR / "data" / day / "canonical_map.json").read_text(encoding="utf-8"))
        vmap = raw.get("verseMap") or raw
        prefix = f"{book}.{ch}."
        vids = sorted(
            [v for v in vmap if v.startswith(prefix)],
            key=lambda x: int(x.split(".")[2]),
        )
        if len(vids) >= 4:
            idx = rng.randint(1, len(vids) - 2)
            texts: list[str] = []
            for vid in (vids[idx], vids[idx + 1]):
                verses = (vmap[vid] or {}).get("verses") or {}
                ast = verses.get("LSB") or verses.get("LSV") or verses.get("KJV") or verses.get("WEB")
                txt = " ".join(_extract_ast_text(ast).split())
                if txt:
                    # Keep test phrases concise (~90 chars) for fast CI execution while still real dynamic Scripture
                    short_clause = txt.split(";")[0].split(":")[0][:110].strip()
                    texts.append(short_clause)
            if len(texts) == 2:
                return texts[0], texts[1]
    raise RuntimeError("Could not pick dynamic verse pair")


def test_neural_piper_and_kokoro_synthesis_and_gapless_queue() -> None:
    v_text_1, v_text_2 = _pick_dynamic_verse_pair()
    external_urls: list[str] = []
    page_errors: list[str] = []

    with ThreadingTCPServer(("127.0.0.1", 0), ProductionCspAppsHandler) as httpd:
        port = httpd.server_address[1]
        origin = f"http://127.0.0.1:{port}"
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()

        with sync_playwright() as p:
            browser = _launch_browser(p)
            try:
                ctx = browser.new_context()
                page = ctx.new_page()
                page.on(
                    "request",
                    lambda req: external_urls.append(req.url)
                    if not req.url.startswith(origin) and not req.url.startswith("data:")
                    else None,
                )
                page.on("pageerror", lambda err: page_errors.append(str(err)))

                page.goto(f"{origin}/mtsinai/tts/audition.html", wait_until="networkidle")
                page.wait_for_selector('[data-tier-id="natural"]', timeout=15000)
                page.wait_for_selector('[data-tier-id="studio_q8"]', timeout=15000)

                # 1. Synthesize dynamic Scripture with Tier 2 Piper UK default (en_GB-cori-medium) + US (en_US-ryan-medium)
                piper_stats = page.evaluate(
                    """async (phrase) => {
                      const { engine } = window.__MTS_AUDITION__;
                      const progressEvents = [];
                      await engine.download('natural', 'en_GB-cori-medium', (pr) => progressEvents.push(pr.percent));
                      const cachedAfter = await engine.isCached('natural', 'en_GB-cori-medium');
                      const resGb = await engine.synthesize(phrase, {
                        tierId: 'natural',
                        voiceId: 'en_GB-cori-medium',
                        rate: 1.0,
                      });
                      const resUs = await engine.synthesize('YHWH is our Shepherd; Job trusted Him.', {
                        tierId: 'natural',
                        voiceId: 'en_US-ryan-medium',
                        rate: 1.0,
                      });
                      const calcRms = (arr) => {
                        let sum = 0, nanCount = 0;
                        for (let i = 0; i < arr.length; i++) {
                          if (Number.isNaN(arr[i])) nanCount++;
                          else sum += arr[i] * arr[i];
                        }
                        return { rms: Math.sqrt(sum / Math.max(1, arr.length)), nanCount };
                      };
                      return {
                        progressCount: progressEvents.length,
                        lastPercent: progressEvents[progressEvents.length - 1],
                        cachedAfter,
                        usSamples: resUs.pcm.length,
                        usRate: resUs.sampleRate,
                        usRtf: resUs.rtf,
                        usAudio: calcRms(resUs.pcm),
                        gbSamples: resGb.pcm.length,
                        gbAudio: calcRms(resGb.pcm),
                      };
                    }""",
                    v_text_1,
                )

                assert piper_stats["cachedAfter"] is True
                assert piper_stats["lastPercent"] == 100
                assert piper_stats["usRate"] == 22050
                assert piper_stats["usSamples"] > 11000, f"Piper US output too short: {piper_stats}"
                assert piper_stats["usAudio"]["nanCount"] == 0
                assert piper_stats["usAudio"]["rms"] > 0.01, f"Piper US audio near-silent: {piper_stats}"
                assert piper_stats["gbSamples"] > 11000, f"Piper GB output too short: {piper_stats}"
                assert piper_stats["gbAudio"]["nanCount"] == 0
                assert piper_stats["gbAudio"]["rms"] > 0.01

                # 2. Synthesize dynamic Scripture with Tier 3 Kokoro-82M q8 default (bm_george)
                kokoro_stats = page.evaluate(
                    """async (phrase) => {
                      const { engine } = window.__MTS_AUDITION__;
                      await engine.download('studio_q8', 'bm_george');
                      const cachedAfter = await engine.isCached('studio_q8', 'bm_george');
                      const res = await engine.synthesize(phrase, {
                        tierId: 'studio_q8',
                        voiceId: 'bm_george',
                        rate: 1.0,
                      });
                      let sum = 0, nanCount = 0;
                      for (let i = 0; i < res.pcm.length; i++) {
                        if (Number.isNaN(res.pcm[i])) nanCount++;
                        else sum += res.pcm[i] * res.pcm[i];
                      }
                      return {
                        cachedAfter,
                        samples: res.pcm.length,
                        sampleRate: res.sampleRate,
                        rtf: res.rtf,
                        rms: Math.sqrt(sum / Math.max(1, res.pcm.length)),
                        nanCount,
                      };
                    }""",
                    v_text_2,
                )

                assert kokoro_stats["cachedAfter"] is True
                assert kokoro_stats["sampleRate"] == 24000
                assert kokoro_stats["samples"] > 12000, f"Kokoro output too short: {kokoro_stats}"
                assert kokoro_stats["nanCount"] == 0
                assert kokoro_stats["rms"] > 0.01, f"Kokoro audio near-silent: {kokoro_stats}"

                # 3. Verify 2-item lookahead gapless queue transition (< 50 ms)
                queue_stats = page.evaluate(
                    """async () => {
                      const { engine } = window.__MTS_AUDITION__;
                      const { createSpeechQueue } = await import('./mts-tts.js');
                      return await new Promise((resolve, reject) => {
                        const started = [];
                        const q = createSpeechQueue({
                          engine,
                          getTier: () => 'natural',
                          getVoice: () => 'en_GB-cori-medium',
                          rate: 1.35,
                          interItemGapSec: 0.005,
                          onItemStart: (item, idx) => started.push(idx),
                          onDone: () => resolve({
                            started,
                            transitions: q.metrics.transitions,
                            lastGapMs: q.metrics.lastTransitionGapMs,
                          }),
                          onError: (e) => reject(e),
                        });
                        q.playFrom([{ text: 'Grace to you.' }, { text: 'Peace from God.' }], 0);
                      });
                    }"""
                )

                assert queue_stats["started"] == [0, 1]
                assert len(queue_stats["transitions"]) == 1
                assert math.isfinite(queue_stats["lastGapMs"])
                assert queue_stats["lastGapMs"] < 50.0, (
                    f"Expected < 50 ms gapless lookahead transition, got {queue_stats['lastGapMs']} ms"
                )

                assert external_urls == [], f"Unexpected external network requests: {external_urls}"
                assert page_errors == [], f"Unexpected page / CSP errors: {page_errors}"

                ctx.close()
            finally:
                browser.close()
        httpd.shutdown()
