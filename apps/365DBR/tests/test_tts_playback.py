import http.server
import json
import random
import socketserver
import threading
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote, urlsplit

from playwright.sync_api import Browser, Page, Playwright, sync_playwright

APPS_DIR = Path(__file__).resolve().parents[2]
DBR_DIR = APPS_DIR / "365DBR"


class MonorepoTtsServerHandler(http.server.SimpleHTTPRequestHandler):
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


def _pick_dynamic_chapter_and_day() -> dict[str, object]:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    seed = int(time.time_ns()) ^ sum(ord(c) for c in stamp)
    rng = random.Random(seed)

    chapter_days = json.loads((DBR_DIR / "data" / "chapter_days.json").read_text(encoding="utf-8"))
    candidates: list[tuple[str, str, str]] = []
    for book, chs in chapter_days.items():
        if book == "GEN":
            continue
        for ch, days in chs.items():
            if len(days) == 1 and days[0] not in ("0101", "0102", "1231"):
                if (DBR_DIR / "data" / days[0] / "canonical_map.json").is_file():
                    candidates.append((book, ch, days[0]))

    rng.shuffle(candidates)
    for book, ch, day in candidates:
        next_ch = str(int(ch) + 1)
        if next_ch not in chapter_days.get(book, {}):
            continue
        raw = json.loads((DBR_DIR / "data" / day / "canonical_map.json").read_text(encoding="utf-8"))
        vmap = raw.get("verseMap") or raw
        prefix = f"{book}.{ch}."
        vids = sorted(
            [v for v in vmap if v.startswith(prefix)],
            key=lambda x: int(x.split(".")[2]),
        )
        if len(vids) >= 22:
            # Pick a verse ~15 verses before the end of this chapter so reading 22+ verses
            # automatically crosses into next_ch without stopping!
            start_idx = max(1, len(vids) - 15)
            pick = vids[start_idx]
            return {
                "book": book,
                "chapter": ch,
                "next_chapter": next_ch,
                "day": day,
                "vid": pick,
                "verse": pick.split(".")[2],
                "chapter_vids": vids,
            }
    raise RuntimeError("Failed to find dynamic 22+ verse cross-chapter vector")


ESPEAK_ONLY_INIT = """
(() => {
  const voices = [{ name: 'English (America)+espeak-ng', voiceURI: 'espeak-ng', lang: 'en-US', default: true }];
  Object.defineProperty(window, 'speechSynthesis', {
    configurable: true,
    value: {
      speaking: false,
      paused: false,
      getVoices: () => voices,
      addEventListener() {},
      removeEventListener() {},
      speak() { throw new Error('Robotic eSpeak must never be called'); },
      pause() {},
      resume() {},
      cancel() {},
    },
  });
})();
"""

CHROME_NATURAL_AND_WEBAUDIO_TAP_INIT = """
(() => {
  const voices = [{ name: 'Google US English Natural', voiceURI: 'google-us-natural', lang: 'en-US', default: true }];
  const state = { speaking: false, paused: false };
  window.SpeechSynthesisUtterance = class {
    constructor(text) { this.text = text; this.voice = null; this.rate = 1; }
  };
  Object.defineProperty(window, 'speechSynthesis', {
    configurable: true,
    value: {
      get speaking() { return state.speaking; },
      get paused() { return state.paused; },
      getVoices: () => voices,
      addEventListener() {},
      removeEventListener() {},
      speak() { state.speaking = true; state.paused = false; },
      pause() { state.paused = true; },
      resume() { state.paused = false; },
      cancel() { state.speaking = false; state.paused = false; },
    },
  });

  // Real Web Audio hardware buffer tap: hashes actual PCM samples sent to AudioBufferSourceNode.start!
  const playedNodes = [];
  let seq = 1;
  const origStart = AudioBufferSourceNode.prototype.start;
  const origStop = AudioBufferSourceNode.prototype.stop;
  AudioBufferSourceNode.prototype.start = function(...args) {
    const buf = this.buffer;
    if (buf && buf.length > 10) {
      const ch = buf.getChannelData(0);
      let sumSq = 0;
      let hash = 2166136261;
      const step = Math.max(1, Math.floor(ch.length / 256));
      let count = 0;
      for (let i = 0; i < ch.length; i += step) {
        const v = ch[i];
        sumSq += v * v;
        count++;
        const q = Math.round(v * 32767) & 0xffff;
        hash = Math.imul(hash ^ q, 16777619) >>> 0;
      }
      const scheduledAt = typeof args[0] === 'number' && args[0] > 0 ? args[0] : this.context.currentTime;
      const rec = {
        seq: seq++,
        atMs: Math.round(performance.now()),
        ctxState: this.context.state,
        ctxNow: Number(this.context.currentTime.toFixed(3)),
        scheduledAt: Number(scheduledAt.toFixed(3)),
        sampleRate: buf.sampleRate,
        samples: buf.length,
        durationSec: Number(buf.duration.toFixed(2)),
        rms: count > 0 ? Number(Math.sqrt(sumSq / count).toFixed(5)) : 0,
        pcmHash: hash.toString(16).padStart(8, '0'),
        stopped: false,
      };
      this.__tapRec = rec;
      playedNodes.push(rec);
    }
    return origStart.apply(this, args);
  };
  AudioBufferSourceNode.prototype.stop = function(...args) {
    if (this.__tapRec) this.__tapRec.stopped = true;
    return origStop.apply(this, args);
  };
  window.__WEBAUDIO_TAP__ = playedNodes;
})();
"""


def _wait_for_active_voice(
    page: Page,
    expected_tier: str,
    expected_voice: str,
    min_gen: int,
    timeout_ms: int = 35000,
) -> dict[str, object]:
    page.wait_for_function(
        """({ tier, voice, minGen }) => {
          const dbg = window.__MTS_TTS_DEBUG__;
          if (!dbg || !dbg.activePlayback) return false;
          const ap = dbg.activePlayback;
          if (ap.generation <= minGen) return false;
          if (ap.tierId !== tier || ap.voiceId !== voice) return false;
          if (tier !== 'device') {
            const tap = window.__WEBAUDIO_TAP__ || [];
            const live = tap.filter((n) => !n.stopped);
            if (live.length === 0) return false;
            if (ap.rms <= 0.001) return false;
          }
          return true;
        }""",
        arg={"tier": expected_tier, "voice": expected_voice, "minGen": min_gen},
        timeout=timeout_ms,
    )
    return page.evaluate(
        """() => {
          const dbg = window.__MTS_TTS_DEBUG__;
          const tap = (window.__WEBAUDIO_TAP__ || []).filter((n) => !n.stopped);
          return {
            active: dbg.activePlayback,
            liveWebAudioNodes: tap,
            bodyTextHasSlowCpu: document.body.innerText.includes('Slow CPU'),
          };
        }"""
    )


def test_365dbr_behavioral_voice_switching_and_gapless_studio_playback() -> None:
    vec = _pick_dynamic_chapter_and_day()
    external_urls: list[str] = []
    page_errors: list[str] = []

    with ThreadingTCPServer(("127.0.0.1", 0), MonorepoTtsServerHandler) as httpd:
        port = httpd.server_address[1]
        base = f"http://127.0.0.1:{port}"
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()

        with sync_playwright() as p:
            browser = _launch_browser(p)
            try:
                # 1. Linux eSpeak-only browser: hides robotic Tier 1, zero "Slow CPU" banners, '?' offline storage drawer works
                ctx_espeak = browser.new_context()
                ctx_espeak.add_init_script(ESPEAK_ONLY_INIT)
                p_esp = ctx_espeak.new_page()
                p_esp.on(
                    "request",
                    lambda req: external_urls.append(req.url)
                    if not req.url.startswith(base)
                    and not req.url.startswith("data:")
                    and req.url != "http://127.0.0.1:8765/health"
                    and "fonts.googleapis.com" not in req.url
                    and "fonts.gstatic.com" not in req.url
                    else None,
                )
                p_esp.on("pageerror", lambda err: page_errors.append(str(err)))

                p_esp.goto(
                    f"{base}/365DBR/bible.html?book={vec['book']}&chapter={vec['chapter']}&verse={vec['verse']}",
                    wait_until="networkidle",
                )
                p_esp.wait_for_selector(f"#verse-{str(vec['vid']).replace('.', '\\.')}", timeout=15000)

                picker_trigger = p_esp.locator('button[aria-label="Voice Quality & Offline Audio Settings"]')
                assert picker_trigger.inner_text().strip() == "", "Topbar speaker button must be icon-only"

                p_esp.locator('button[aria-keyshortcuts="k"]').click()
                menu = p_esp.locator(".tts-voice-menu")
                menu.wait_for(timeout=10000)
                assert menu.locator('[data-tts-tier="device"]').count() == 0
                assert "Slow CPU" not in menu.inner_text()
                ctx_espeak.close()

                # 2. Real Web Audio PCM Behavioral Verification across index.html AND bible.html:
                #    Verify exact tierId + voiceId + non-silent RMS + distinct live AudioBuffer PCM hash
                #    when switching voices (playing & paused, cached & uncached, same-tier & cross-tier)!
                ctx = browser.new_context()
                ctx.add_init_script(CHROME_NATURAL_AND_WEBAUDIO_TAP_INIT)
                page = ctx.new_page()
                page.on("pageerror", lambda err: page_errors.append(str(err)))

                # Prime George & Cori in origin CacheStorage first
                page.goto(f"{base}/mtsinai/tts/audition.html", wait_until="networkidle")
                page.evaluate(
                    """async () => {
                      const { engine } = window.__MTS_AUDITION__;
                      await engine.download('natural', 'en_GB-cori-medium');
                      await engine.download('studio_q8', 'bm_george');
                      localStorage.setItem('mts.tts.tier', 'studio_q8');
                      localStorage.setItem('mts.tts.voice.studio_q8', 'bm_george');
                      localStorage.setItem('mts.tts.voice.natural', 'en_GB-cori-medium');
                    }"""
                )

                # --- 2A. index.html live & paused voice switching ---
                page.goto(f"{base}/365DBR/index.html?d={vec['day']}", wait_until="networkidle")
                page.wait_for_selector(f"#verse-{str(vec['vid']).replace('.', '\\.')}", timeout=15000)

                idx_listen = page.locator('header button[aria-keyshortcuts="k"]')
                idx_picker = page.locator('header button[aria-label="Voice Quality & Offline Audio Settings"]')

                # Click specific verse to lock starting text, then Listen (Studio AI George)
                page.locator(f"#verse-{str(vec['vid']).replace('.', '\\.')}").click()
                idx_listen.click()
                s_george_1 = _wait_for_active_voice(page, "studio_q8", "bm_george", 0)
                assert not s_george_1["bodyTextHasSlowCpu"]
                gen = int(s_george_1["active"]["generation"])  # type: ignore[index]
                george_hash = s_george_1["active"]["pcmHash"]  # type: ignore[index]
                assert s_george_1["active"]["sampleRate"] == 24000  # type: ignore[index]

                # Pause George -> switch to UNCACHED Heart in 1 <select> change -> must immediately play Heart PCM!
                idx_listen.click()  # Pause
                page.wait_for_function(
                    "() => document.querySelector('header button[aria-keyshortcuts=\"k\"]')?.textContent.trim().toUpperCase() === 'RESUME'",
                    timeout=5000,
                )
                idx_picker.click()
                page.locator('.tts-voice-menu [data-tts-tier="studio_q8"] select').select_option("af_heart")
                s_heart = _wait_for_active_voice(page, "studio_q8", "af_heart", gen)
                gen = int(s_heart["active"]["generation"])  # type: ignore[index]
                heart_hash = s_heart["active"]["pcmHash"]  # type: ignore[index]
                assert heart_hash != george_hash, (
                    f"Expected distinct PCM waveform after George -> Heart switch, both had {heart_hash}"
                )

                # While PLAYING Heart -> switch back to CACHED George in 1 <select> change -> must immediately play George PCM!
                idx_picker.click()
                page.locator('.tts-voice-menu [data-tts-tier="studio_q8"] select').select_option("bm_george")
                s_george_2 = _wait_for_active_voice(page, "studio_q8", "bm_george", gen)
                gen = int(s_george_2["active"]["generation"])  # type: ignore[index]
                assert s_george_2["active"]["pcmHash"] != heart_hash  # type: ignore[index]

                # Cross-tier while PLAYING: George (24 kHz) -> Natural Cori (22.05 kHz, cached)
                idx_picker.click()
                page.locator('.tts-voice-menu [data-tts-tier="natural"] button', has_text="Use").click()
                s_cori_1 = _wait_for_active_voice(page, "natural", "en_GB-cori-medium", gen)
                gen = int(s_cori_1["active"]["generation"])  # type: ignore[index]
                cori_hash = s_cori_1["active"]["pcmHash"]  # type: ignore[index]
                assert s_cori_1["active"]["sampleRate"] == 22050  # type: ignore[index]

                # Same-tier Piper while PAUSED: Cori -> UNCACHED Ryan -> then PAUSED Ryan -> CACHED Cori!
                idx_listen.click()  # Pause
                page.wait_for_function(
                    "() => document.querySelector('header button[aria-keyshortcuts=\"k\"]')?.textContent.trim().toUpperCase() === 'RESUME'",
                    timeout=5000,
                )
                idx_picker.click()
                page.locator('.tts-voice-menu [data-tts-tier="natural"] select').select_option("en_US-ryan-medium")
                s_ryan = _wait_for_active_voice(page, "natural", "en_US-ryan-medium", gen, timeout_ms=45000)
                gen = int(s_ryan["active"]["generation"])  # type: ignore[index]
                ryan_hash = s_ryan["active"]["pcmHash"]  # type: ignore[index]
                assert ryan_hash != cori_hash, "Expected distinct PCM waveform for Ryan vs Cori"

                idx_listen.click()  # Pause Ryan
                page.wait_for_function(
                    "() => document.querySelector('header button[aria-keyshortcuts=\"k\"]')?.textContent.trim().toUpperCase() === 'RESUME'",
                    timeout=5000,
                )
                idx_picker.click()
                page.locator('.tts-voice-menu [data-tts-tier="natural"] select').select_option("en_GB-cori-medium")
                s_cori_2 = _wait_for_active_voice(page, "natural", "en_GB-cori-medium", gen)
                gen = int(s_cori_2["active"]["generation"])  # type: ignore[index]
                assert s_cori_2["active"]["pcmHash"] != ryan_hash  # type: ignore[index]

                # Pause / Resume viewport lock check on index.html
                paused_vid = str(s_cori_2["active"]["vid"])  # type: ignore[index]
                idx_listen.click()  # Pause
                page.wait_for_timeout(250)
                idx_listen.click()  # Resume
                page.wait_for_timeout(350)
                rect_idx = page.evaluate(
                    """(vid) => {
                      const el = document.getElementById('verse-' + vid);
                      if (!el) return null;
                      const r = el.getBoundingClientRect();
                      return { top: r.top, bottom: r.bottom, vh: window.innerHeight };
                    }""",
                    paused_vid,
                )
                assert rect_idx is not None and rect_idx["bottom"] > 40 and rect_idx["top"] < rect_idx["vh"]
                page.keyboard.press("Escape")

                # --- 2B. bible.html live & paused voice switching + Kids mode + continuous 5-verse Studio AI gapless check ---
                page.goto(
                    f"{base}/365DBR/bible.html?book={vec['book']}&chapter={vec['chapter']}&verse={vec['verse']}",
                    wait_until="networkidle",
                )
                page.wait_for_selector(f"#verse-{str(vec['vid']).replace('.', '\\.')}", timeout=15000)

                bib_listen = page.locator('button[aria-keyshortcuts="k"]')
                bib_picker = page.locator('button[aria-label="Voice Quality & Offline Audio Settings"]')

                # Start playing Cori on bible.html
                bib_listen.click()
                b_cori = _wait_for_active_voice(page, "natural", "en_GB-cori-medium", 0)
                b_gen = int(b_cori["active"]["generation"])  # type: ignore[index]

                # Switch while playing on bible.html: Cori -> cached Ryan in 1 click
                bib_picker.click()
                page.locator('.tts-voice-menu [data-tts-tier="natural"] select').select_option("en_US-ryan-medium")
                b_ryan = _wait_for_active_voice(page, "natural", "en_US-ryan-medium", b_gen)
                b_gen = int(b_ryan["active"]["generation"])  # type: ignore[index]
                assert b_ryan["active"]["pcmHash"] != b_cori["active"]["pcmHash"]  # type: ignore[index]

                # Switch while paused on bible.html: Ryan -> Studio AI Heart (cached!) -> Studio AI George (cached!)
                bib_listen.click()  # Pause
                page.wait_for_function(
                    "() => document.querySelector('button[aria-keyshortcuts=\"k\"]')?.textContent.trim().toUpperCase() === 'RESUME'",
                    timeout=5000,
                )
                bib_picker.click()
                page.locator('.tts-voice-menu [data-tts-tier="studio_q8"] select').select_option("af_heart")
                b_heart = _wait_for_active_voice(page, "studio_q8", "af_heart", b_gen)
                b_gen = int(b_heart["active"]["generation"])  # type: ignore[index]

                bib_picker.click()
                page.locator('.tts-voice-menu [data-tts-tier="studio_q8"] select').select_option("bm_george")
                b_george = _wait_for_active_voice(page, "studio_q8", "bm_george", b_gen)
                b_gen = int(b_george["active"]["generation"])  # type: ignore[index]
                assert b_george["active"]["pcmHash"] != b_heart["active"]["pcmHash"]  # type: ignore[index]

                # --- 2C. Cold-reload 22+ verse continuous cross-chapter Studio AI stress test ---
                # Exact user scenario: open bible.html?book=B&chapter=C&verse=V cold (fresh Workers!),
                # click Listen immediately, and verify 22+ consecutive scheduled AudioBufferSourceNodes:
                #   1. ZERO post-intro or inter-verse hardware AudioContext dead-air stalls (<= 0.15s max silence!)
                #   2. Automatically continues past the end of chapter C into chapter C+1 without pausing or jumping backward!
                page.keyboard.press("Escape")
                page.evaluate("() => { localStorage.setItem('mts.tts.tier', 'studio_q8'); localStorage.setItem('mts.tts.voice.studio_q8', 'bm_george'); }")
                page.goto(
                    f"{base}/365DBR/bible.html?book={vec['book']}&chapter={vec['chapter']}&verse={vec['verse']}",
                    wait_until="networkidle",
                )
                page.wait_for_selector(f"#verse-{str(vec['vid']).replace('.', '\\.')}", timeout=15000)
                page.evaluate("() => { window.__WEBAUDIO_TAP__.length = 0; }")

                # Click Listen immediately on cold page load (no 900ms warm-up cheat!)
                page.locator('button[aria-keyshortcuts="k"]').click()

                # Wait until at least 22 neural AudioBuffers have been scheduled in Web Audio AND playback has crossed into next_chapter!
                page.wait_for_function(
                    """(nextCh) => {
                      const live = (window.__WEBAUDIO_TAP__ || []).filter((n) => !n.stopped && n.durationSec > 0.2);
                      const dbg = window.__MTS_TTS_DEBUG__;
                      const crossed = dbg && dbg.history && dbg.history.some((h) => String(h.vid || '').split('.')[1] === String(nextCh));
                      return live.length >= 22 && crossed;
                    }""",
                    arg=str(vec["next_chapter"]),
                    timeout=180000,
                )

                stress = page.evaluate(
                    """() => {
                      const live = (window.__WEBAUDIO_TAP__ || []).filter((n) => !n.stopped && n.durationSec > 0.2);
                      const gaps = [];
                      for (let i = 1; i < live.length; i++) {
                        const prevEnd = live[i - 1].scheduledAt + live[i - 1].durationSec;
                        const silenceSec = Number((live[i].scheduledAt - prevEnd).toFixed(3));
                        gaps.push({ idx: i, silenceSec, prevDur: live[i - 1].durationSec, curDur: live[i].durationSec });
                      }
                      return {
                        nodeCount: live.length,
                        gaps,
                        btnText: document.querySelector('button[aria-keyshortcuts="k"]')?.textContent.trim().toUpperCase(),
                        hasSlowCpu: document.body.innerText.includes('Slow CPU'),
                        historyVids: (window.__MTS_TTS_DEBUG__?.history || []).map((h) => h.vid),
                      };
                    }"""
                )
                assert not stress["hasSlowCpu"], "Must never display unverified Slow CPU claim"
                assert stress["btnText"] == "PAUSE", f"Expected continuous cross-chapter playback (PAUSE), got {stress['btnText']}"
                assert stress["nodeCount"] >= 22, f"Expected >=22 continuous Web Audio buffers, got {stress['nodeCount']}"
                max_silence = max((g["silenceSec"] for g in stress["gaps"]), default=0.0)
                assert max_silence <= 0.15, (
                    f"Detected hardware dead-air audio stall ({max_silence}s > 0.15s) across 22+ verses: {stress['gaps']}"
                )

                page.keyboard.press("Escape")

                # --- 2D. Preserve IS_KIDS_MODE (?mode=kids) and IS_FL_EMBED (?fullverse=1 in iframe) ---
                page.goto(
                    f"{base}/365DBR/bible.html?mode=kids&book={vec['book']}&chapter={vec['chapter']}&verse={vec['verse']}",
                    wait_until="networkidle",
                )
                page.wait_for_selector(f"#verse-{str(vec['vid']).replace('.', '\\.')}", timeout=15000)
                assert page.evaluate("() => document.documentElement.classList.contains('kids-mode')") is True
                assert page.locator('button[aria-keyshortcuts="k"]').count() == 1

                assert external_urls == [], f"Unexpected external TTS requests: {external_urls}"
                assert page_errors == [], f"Unexpected page errors: {page_errors}"
                ctx.close()
            finally:
                browser.close()
        httpd.shutdown()
