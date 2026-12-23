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
SLOW_FP32_DOWNLOAD = False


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

    def copyfile(self, source, outputfile) -> None:  # type: ignore[no-untyped-def]
        clean = unquote(urlsplit(self.path).path)
        try:
            if SLOW_FP32_DOWNLOAD and clean.endswith(".onnx"):
                while SLOW_FP32_DOWNLOAD:
                    chunk = source.read(65536)
                    if not chunk:
                        break
                    outputfile.write(chunk)
                    outputfile.flush()
                    time.sleep(0.15)
                return
            super().copyfile(source, outputfile)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def end_headers(self) -> None:
        clean = unquote(urlsplit(self.path).path)
        if clean.endswith("/mts-tts-worker.js"):
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self' 'wasm-unsafe-eval' 'unsafe-eval'; connect-src 'self'; worker-src 'self'; child-src 'self'; base-uri 'self'",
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
                idx_listen.click()  # Pause
                page.wait_for_function(
                    "() => document.querySelector('header button[aria-keyshortcuts=\"k\"]')?.textContent.trim().toUpperCase() === 'RESUME'",
                    timeout=5000,
                )
                page.wait_for_timeout(300)
                idx_listen.click()  # Resume
                page.wait_for_function(
                    """() => {
                      const vid = window.__MTS_TTS_DEBUG__?.activePlayback?.vid;
                      if (!vid) return false;
                      const el = document.getElementById('verse-' + vid);
                      if (!el) return false;
                      const r = el.getBoundingClientRect();
                      return r.bottom > 40 && r.top < window.innerHeight;
                    }""",
                    timeout=5000,
                )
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

                # Regression check for Pause stability during Studio AI background lookahead synthesis:
                # Clicking Pause must IMMEDIATELY suspend AudioContext AND stay suspended (0.00s clock drift,
                # 0 newly scheduled nodes) across 3.5+ seconds while lookahead workers finish in-flight synthesis!
                page.locator('button[aria-keyshortcuts="k"]').click()  # Pause
                page.wait_for_function(
                    "() => document.querySelector('button[aria-keyshortcuts=\"k\"]')?.textContent.trim().toUpperCase() === 'RESUME'",
                    timeout=5000,
                )
                page.wait_for_timeout(120)
                snap_t0 = page.evaluate(
                    """() => ({
                      audio: window.__MTS_TTS_DEBUG__?.getAudioState?.(),
                      tapCount: (window.__WEBAUDIO_TAP__ || []).length,
                    })"""
                )
                assert snap_t0["audio"]["state"] == "suspended", f"Expected suspended AudioContext on pause, got {snap_t0}"
                page.wait_for_timeout(3500)
                snap_t1 = page.evaluate(
                    """() => ({
                      audio: window.__MTS_TTS_DEBUG__?.getAudioState?.(),
                      tapCount: (window.__WEBAUDIO_TAP__ || []).length,
                      btn: document.querySelector('button[aria-keyshortcuts=\"k\"]')?.textContent.trim().toUpperCase(),
                    })"""
                )
                assert snap_t1["btn"] == "RESUME", f"Pause self-resumed UI state: {snap_t1}"
                assert snap_t1["audio"]["state"] == "suspended", f"Pause self-resumed AudioContext after worker finished: {snap_t1}"
                assert abs(float(snap_t1["audio"]["currentTime"]) - float(snap_t0["audio"]["currentTime"])) < 0.02, (
                    f"AudioContext clock advanced while paused: {snap_t0} -> {snap_t1}"
                )
                assert snap_t1["tapCount"] == snap_t0["tapCount"], (
                    f"New AudioBufferSourceNodes scheduled while paused: {snap_t0} -> {snap_t1}"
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
                ctx.close()

                # 3. Mobile / Phone Emulation (mobile UA + touch + deviceMemory = undefined):
                #    - studio_q8 (CPU Studio AI) hidden by default on mobile (3.3x–7.3x RTF on 1 mobile core), shown with ?ttsdebug=1
                #    - studio_webgpu (Studio GPU) SHOWN on mobile whenever WebGPU adapter exists (e.g. HTTPS on S21 / modern iPhone)
                #    - Slow in-flight voice download shows clickable '✕ %' cancel button and can be cancelled cleanly without trapping UI
                #    - ?ttsdebug=1 renders #mts-tts-debug with Copy button and logs mobile:true
                #    - Natural (Piper) downloads & plays non-silent PCM with 1 worker and zero page errors
                ctx_mobile = browser.new_context(
                    user_agent=(
                        "Mozilla/5.0 (iPhone; CPU iPhone OS 18_2 like Mac OS X) "
                        "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.2 Mobile/15E148 Safari/604.1"
                    ),
                    viewport={"width": 390, "height": 844},
                    is_mobile=True,
                    has_touch=True,
                )
                ctx_mobile.add_init_script(CHROME_NATURAL_AND_WEBAUDIO_TAP_INIT)
                ctx_mobile.add_init_script(
                    """
                    (() => {
                      Object.defineProperty(navigator, 'deviceMemory', {
                        configurable: true,
                        get: () => undefined,
                      });
                      Object.defineProperty(navigator, 'userAgentData', {
                        configurable: true,
                        get: () => undefined,
                      });
                      Object.defineProperty(navigator, 'maxTouchPoints', {
                        configurable: true,
                        get: () => 5,
                      });
                      Object.defineProperty(navigator, 'gpu', {
                        configurable: true,
                        value: { requestAdapter: async () => ({}) },
                      });
                    })();
                    """
                )
                p_mob = ctx_mobile.new_page()
                p_mob.on(
                    "request",
                    lambda req: external_urls.append(req.url)
                    if not req.url.startswith(base)
                    and not req.url.startswith("data:")
                    and req.url != "http://127.0.0.1:8765/health"
                    and "fonts.googleapis.com" not in req.url
                    and "fonts.gstatic.com" not in req.url
                    else None,
                )
                p_mob.on("pageerror", lambda err: page_errors.append(str(err)))

                # 3A. Default mobile load (no ?ttsdebug=1): studio_q8 (CPU AI) hidden, studio_webgpu (GPU) & natural shown!
                p_mob.goto(
                    f"{base}/365DBR/bible.html?book={vec['book']}&chapter={vec['chapter']}&verse={vec['verse']}",
                    wait_until="networkidle",
                )
                p_mob.wait_for_selector(f"#verse-{str(vec['vid']).replace('.', '\\.')}", timeout=15000)
                assert p_mob.locator("#mts-tts-debug").count() == 0
                mob_picker = p_mob.locator('button[aria-label="Voice Quality & Offline Audio Settings"]')
                mob_picker.click()
                mob_menu = p_mob.locator(".tts-voice-menu")
                mob_menu.wait_for(timeout=10000)
                p_mob.wait_for_selector('.tts-voice-menu [data-tts-tier="studio_webgpu"]', timeout=5000)
                assert mob_menu.locator('[data-tts-tier="studio_q8"]').count() == 0, (
                    "studio_q8 (CPU Studio AI) must be hidden by default on mobile phones"
                )
                assert mob_menu.locator('[data-tts-tier="natural"]').count() == 1
                assert "Slow CPU" not in mob_menu.inner_text()

                # Test slow download cancellation ('✕ %' button) without trapping the user!
                global SLOW_FP32_DOWNLOAD
                SLOW_FP32_DOWNLOAD = True
                try:
                    mob_menu.locator('[data-tts-tier="natural"] button').click()
                    cancel_btn = mob_menu.locator('[data-tts-cancel-download="true"]')
                    cancel_btn.wait_for(timeout=10000)
                    # Ensure other tier buttons are NOT disabled while a voice is downloading!
                    assert mob_menu.locator('[data-tts-tier="device"] button').is_enabled() is True
                    cancel_btn.click()
                    p_mob.wait_for_function(
                        "() => !document.querySelector('[data-tts-cancel-download=\"true\"]')",
                        timeout=5000,
                    )
                    assert mob_menu.locator('[data-tts-error="true"]').count() == 0, (
                        "User-cancelled download must not display a red error alert"
                    )
                finally:
                    SLOW_FP32_DOWNLOAD = False

                # 3B. Mobile with ?ttsdebug=1: renders #mts-tts-debug + Copy button + logs mobile:true + shows studio_q8 for diagnostics
                p_mob.goto(
                    f"{base}/365DBR/bible.html?book={vec['book']}&chapter={vec['chapter']}&verse={vec['verse']}&ttsdebug=1",
                    wait_until="networkidle",
                )
                p_mob.wait_for_selector(f"#verse-{str(vec['vid']).replace('.', '\\.')}", timeout=15000)
                dbg_panel = p_mob.locator("#mts-tts-debug")
                dbg_panel.wait_for(timeout=5000)
                assert dbg_panel.locator("button", has_text="Copy").count() == 1
                dbg_text = dbg_panel.inner_text()
                assert '"mobile":true' in dbg_text, f"Expected mobile:true in #mts-tts-debug, got: {dbg_text}"

                mob_picker.click()
                mob_menu.wait_for(timeout=10000)
                p_mob.wait_for_selector('.tts-voice-menu [data-tts-tier="studio_q8"]', timeout=5000)
                p_mob.wait_for_selector('.tts-voice-menu [data-tts-tier="studio_webgpu"]', timeout=5000)

                # 3C. Download & play Natural (Piper) cold on mobile: non-silent PCM, 1 worker cap, zero page errors
                mob_menu.locator('[data-tts-tier="natural"] button').click()
                s_mob_piper = _wait_for_active_voice(
                    p_mob, "natural", "en_GB-cori-medium", 0, timeout_ms=45000
                )
                assert s_mob_piper["active"]["sampleRate"] == 22050  # type: ignore[index]
                assert float(s_mob_piper["active"]["rms"]) > 0.001  # type: ignore[index]
                mob_logs = p_mob.evaluate("() => window.__MTS_TTS_LOG__ || []")
                synth_logs = [line for line in mob_logs if " synth " in line]
                assert len(synth_logs) >= 1, f"Expected synth log lines, got {mob_logs}"
                assert all('"workers":1' in line for line in synth_logs), (
                    f"Mobile must strictly cap TTS pool at 1 worker, got: {synth_logs}"
                )
                assert any("worker-wasm-mem-cap" in line and '"toPages":16384' in line for line in mob_logs), (
                    f"Mobile worker must cap ORT 4GB shared WebAssembly.Memory to <=16384 pages (1GB) for iOS Safari/WKWebView: {mob_logs}"
                )
                p_mob.keyboard.press("Escape")

                # Verify ?ttsdebug=0 cleanly turns debug mode back off
                p_mob.goto(
                    f"{base}/365DBR/bible.html?book={vec['book']}&chapter={vec['chapter']}&verse={vec['verse']}&ttsdebug=0",
                    wait_until="networkidle",
                )
                p_mob.wait_for_selector(f"#verse-{str(vec['vid']).replace('.', '\\.')}", timeout=15000)
                assert p_mob.locator("#mts-tts-debug").count() == 0
                ctx_mobile.close()

                assert external_urls == [], f"Unexpected external TTS requests: {external_urls}"
                assert page_errors == [], f"Unexpected page errors: {page_errors}"
            finally:
                browser.close()

            # 4. Real WebGPU End-to-End Synthesis Verification (Mobile Android UA + Classic Worker + NCHW + ConvTranspose CPU offload):
            #    Executes a real 82M-param fp32 WebGPU forward pass so Conv_token_163 shape bugs or Adreno static regressions cannot ship!
            webgpu_browser = None
            try:
                webgpu_browser = p.chromium.launch(
                    headless=False,
                    channel="chrome",
                    args=[
                        "--headless=new",
                        "--no-sandbox",
                        "--enable-unsafe-webgpu",
                        "--enable-features=Vulkan",
                        "--ignore-gpu-blocklist",
                    ],
                )
            except Exception:
                webgpu_browser = None

            if webgpu_browser is not None:
                try:
                    ctx_gpu = webgpu_browser.new_context(
                        user_agent=(
                            "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 "
                            "(KHTML, like Gecko) Chrome/159.0.0.0 Mobile Safari/537.36"
                        )
                    )
                    p_gpu = ctx_gpu.new_page()
                    p_gpu.on("pageerror", lambda err: page_errors.append(str(err)))
                    p_gpu.goto(f"{base}/mtsinai/tts/audition.html?ttsdebug=1", wait_until="networkidle")
                    gpu_res = p_gpu.evaluate(
                        """async () => {
                          const adapter = navigator.gpu ? await navigator.gpu.requestAdapter() : null;
                          if (!adapter) return { skipped: true };
                          const { engine } = window.__MTS_AUDITION__;
                          const out = await engine.synthesize('Amen.', {
                            tierId: 'studio_webgpu',
                            voiceId: 'bm_george',
                          });
                          let mx = 0, sq = 0, zc = 0;
                          for (let i = 0; i < out.pcm.length; i++) {
                            const v = out.pcm[i];
                            const a = Math.abs(v);
                            if (a > mx) mx = a;
                            sq += v * v;
                            if (i > 0 && ((v >= 0 && out.pcm[i - 1] < 0) || (v < 0 && out.pcm[i - 1] >= 0))) zc++;
                          }
                          return {
                            skipped: false,
                            samples: out.pcm.length,
                            maxAbs: mx,
                            rms: Math.sqrt(sq / out.pcm.length),
                            zcr: zc / out.pcm.length,
                          };
                        }"""
                    )
                    if not gpu_res.get("skipped"):
                        assert int(gpu_res["samples"]) > 5000, f"Expected real WebGPU audio samples: {gpu_res}"
                        assert 0.05 < float(gpu_res["maxAbs"]) < 1.5, f"WebGPU peak out of speech range: {gpu_res}"
                        assert float(gpu_res["rms"]) > 0.02, f"WebGPU output silent: {gpu_res}"
                        assert float(gpu_res["zcr"]) < 0.25, f"WebGPU output resembles high-ZCR static: {gpu_res}"
                    assert page_errors == [], f"Unexpected WebGPU page errors: {page_errors}"
                    ctx_gpu.close()
                finally:
                    webgpu_browser.close()
        httpd.shutdown()
