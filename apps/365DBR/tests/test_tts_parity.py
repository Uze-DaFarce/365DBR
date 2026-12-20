import http.server
import json
import random
import socketserver
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from playwright.sync_api import Browser, Playwright, sync_playwright

APPS_DIR = Path(__file__).resolve().parents[2]
DBR_DIR = APPS_DIR / "365DBR"
FL_DIR = APPS_DIR / "foundations"


class MonorepoAppsHandler(http.server.SimpleHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: object) -> None:
        pass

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
        lambda: p.firefox.launch(headless=True, executable_path="/usr/bin/firefox"),
    ):
        try:
            return launcher()
        except Exception:
            continue
    raise RuntimeError("No Playwright browser binary available")


def _pick_dynamic_vectors() -> dict[str, Any]:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    seed = int(time.time_ns()) ^ sum(ord(c) for c in stamp)
    rng = random.Random(seed)

    chapter_days: dict[str, dict[str, list[str]]] = json.loads(
        (DBR_DIR / "data" / "chapter_days.json").read_text(encoding="utf-8")
    )

    candidates: list[tuple[str, str, str, list[str]]] = []
    for book, chs in chapter_days.items():
        if book == "GEN":
            continue
        for ch, days in chs.items():
            if len(days) != 1 or days[0] in ("0101", "0102", "1231"):
                continue
            cmap_path = DBR_DIR / "data" / days[0] / "canonical_map.json"
            if not cmap_path.exists():
                continue
            candidates.append((book, ch, days[0], []))

    rng.shuffle(candidates)
    chosen: list[tuple[str, str, str, list[str]]] = []
    for book, ch, day, _ in candidates:
        raw = json.loads((DBR_DIR / "data" / day / "canonical_map.json").read_text(encoding="utf-8"))
        verse_map = raw.get("verseMap") or raw
        prefix = f"{book}.{ch}."
        vids = sorted(
            [v for v in verse_map.keys() if v.startswith(prefix)],
            key=lambda x: int(x.split(".")[2]),
        )
        if len(vids) >= 6:
            chosen.append((book, ch, day, vids))
            if len(chosen) == 2:
                break

    assert len(chosen) == 2, "Expected at least 2 multi-verse non-trivial chapters on disk"
    b1, c1, d1, vids1 = chosen[0]
    b2, c2, d2, vids2 = chosen[1]
    start_idx = rng.randint(1, min(3, len(vids1) - 3))
    jump_idx = start_idx + 2
    v2_pick = vids2[rng.randint(1, len(vids2) - 1)]

    return {
        "stamp": stamp,
        "seed": seed,
        "day": d1,
        "book1": b1,
        "chapter1": c1,
        "start_vid": vids1[start_idx],
        "jump_vid": vids1[jump_idx],
        "book2": b2,
        "chapter2": c2,
        "nav_vid": v2_pick,
        "nav_verse_num": v2_pick.split(".")[2],
    }


SPEECH_MOCK_INIT = """
(() => {
  const mode = window.__TEST_VOICE_MODE || 'natural';
  const voices = mode === 'espeak'
    ? [{ name: 'English (America)+espeak-ng', voiceURI: 'espeak-ng-en', lang: 'en-US', default: true }]
    : [{ name: 'Google US English Natural', voiceURI: 'google-us-natural', lang: 'en-US', default: true }];

  const log = [];
  const state = { speaking: false, paused: false, log };
  window.__TTS_TEST = state;

  class MockUtterance {
    constructor(text) {
      this.text = text;
      this.voice = null;
      this.rate = 1;
      this.onend = null;
      this.onerror = null;
    }
  }
  window.SpeechSynthesisUtterance = MockUtterance;

  const synth = {
    get speaking() { return state.speaking; },
    get paused() { return state.paused; },
    getVoices() { return voices; },
    addEventListener() {},
    removeEventListener() {},
    speak(utt) {
      state.speaking = true;
      state.paused = false;
      log.push({ op: 'speak', text: utt.text });
    },
    pause() {
      if (state.speaking) {
        state.paused = true;
      }
      log.push({ op: 'pause' });
    },
    resume() {
      state.paused = false;
      log.push({ op: 'resume' });
    },
    cancel() {
      state.speaking = false;
      state.paused = false;
      log.push({ op: 'cancel' });
    },
  };

  Object.defineProperty(window, 'speechSynthesis', {
    configurable: true,
    value: synth,
  });
})();
"""


def test_foundations_sw_preserves_other_app_caches() -> None:
    sw_text = (FL_DIR / "sw.js").read_text(encoding="utf-8")
    build_text = (FL_DIR / "build_fl.py").read_text(encoding="utf-8")
    expected = "k.startsWith('fl-v-') && k !== CACHE_NAME"
    assert expected in sw_text, "apps/foundations/sw.js must only delete stale fl-v-* caches"
    assert expected in build_text, "apps/foundations/build_fl.py template must only delete stale fl-v-* caches"


def test_dbr_playback_parity_and_fl_embed() -> None:
    vec = _pick_dynamic_vectors()

    with ThreadingTCPServer(("127.0.0.1", 0), MonorepoAppsHandler) as httpd:
        port = httpd.server_address[1]
        base = f"http://127.0.0.1:{port}"
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()

        with sync_playwright() as p:
            browser = _launch_browser(p)
            try:
                # 1. Robotic eSpeak-only browser must hide Tier-1 Device Voice inside VoicePicker
                #    and open VoicePicker (never speaking robotic eSpeak!) when Listen is clicked uncached.
                ctx_robo = browser.new_context()
                ctx_robo.add_init_script("window.__TEST_VOICE_MODE = 'espeak';\n" + SPEECH_MOCK_INIT)
                page_robo = ctx_robo.new_page()
                start_v = vec["start_vid"].split(".")[2]
                page_robo.goto(
                    f"{base}/365DBR/bible.html?book={vec['book1']}&chapter={vec['chapter1']}&verse={start_v}",
                    wait_until="networkidle",
                )
                page_robo.wait_for_selector(f"#verse-{vec['start_vid'].replace('.', '\\.')}", timeout=15000)
                robo_listen = page_robo.locator('button[aria-keyshortcuts="k"]')
                robo_listen.wait_for(timeout=10000)
                robo_listen.click()
                page_robo.wait_for_selector(".tts-voice-menu", timeout=10000)
                assert page_robo.locator('[data-tts-tier="device"]').count() == 0, (
                    "Tier 1 device voice must be hidden when only robotic eSpeak exists"
                )
                assert page_robo.locator('[data-tts-tier="natural"]').count() == 1
                assert page_robo.locator('[data-tts-tier="studio_q8"]').count() == 1
                assert page_robo.evaluate("window.__TTS_TEST.log.filter(e => e.op === 'speak').length") == 0
                ctx_robo.close()

                # 2. bible.html full Pause / mid-verse Resume / click-jump Resume / Escape / Stop / Restart parity
                ctx = browser.new_context()
                ctx.add_init_script("window.__TEST_VOICE_MODE = 'natural';\n" + SPEECH_MOCK_INIT)
                page = ctx.new_page()
                page.goto(
                    f"{base}/365DBR/bible.html?book={vec['book1']}&chapter={vec['chapter1']}&verse={start_v}",
                    wait_until="networkidle",
                )
                page.wait_for_selector(f"#verse-{vec['start_vid'].replace('.', '\\.')}", timeout=15000)

                listen_btn = page.locator('button[aria-keyshortcuts="k"]')
                stop_btn = page.locator('button[aria-label="Stop Playback"]')
                assert listen_btn.inner_text().strip().upper() == "LISTEN"
                assert stop_btn.count() == 0

                # Start playback
                listen_btn.click()
                assert listen_btn.inner_text().strip().upper() == "PAUSE"
                assert stop_btn.count() == 1
                speaks_after_start = page.evaluate("window.__TTS_TEST.log.filter(e => e.op === 'speak').length")
                assert speaks_after_start >= 1

                # Pause -> Resume without moving verse must call resume() mid-utterance, NOT re-speak
                listen_btn.click()
                assert listen_btn.inner_text().strip().upper() == "RESUME"
                listen_btn.click()
                assert listen_btn.inner_text().strip().upper() == "PAUSE"
                last_op = page.evaluate("window.__TTS_TEST.log[window.__TTS_TEST.log.length - 1].op")
                assert last_op == "resume", f"Expected mid-utterance resume, got {last_op}"

                # Pause -> click a different verse -> Resume must jump cleanly to the clicked verse
                listen_btn.click()
                assert listen_btn.inner_text().strip().upper() == "RESUME"
                jump_sel = f"#verse-{vec['jump_vid'].replace('.', '\\.')}"
                page.locator(jump_sel).click()
                speaks_before_jump = page.evaluate("window.__TTS_TEST.log.filter(e => e.op === 'speak').length")
                listen_btn.click()
                assert listen_btn.inner_text().strip().upper() == "PAUSE"
                speaks_after_jump = page.evaluate("window.__TTS_TEST.log.filter(e => e.op === 'speak').length")
                assert speaks_after_jump > speaks_before_jump, "Expected new speak() call after clicking another verse while paused"

                # Escape stops playback and hides Stop button
                page.keyboard.press("Escape")
                assert listen_btn.inner_text().strip().upper() == "LISTEN"
                assert stop_btn.count() == 0

                # Restart via 'k' shortcut and stop via '✕' Stop button
                page.keyboard.press("k")
                assert listen_btn.inner_text().strip().upper() == "PAUSE"
                assert stop_btn.count() == 1
                stop_btn.click()
                assert listen_btn.inner_text().strip().upper() == "LISTEN"
                assert stop_btn.count() == 0

                # 3. index.html parity: Pause -> mid-verse Resume (no section-intro repeat) -> click-jump -> Escape
                page.goto(f"{base}/365DBR/index.html?d={vec['day']}", wait_until="networkidle")
                page.wait_for_selector(f"#verse-{vec['start_vid'].replace('.', '\\.')}", timeout=15000)
                page.evaluate("window.__TTS_TEST.log.length = 0")

                idx_listen = page.locator('header button[aria-keyshortcuts="k"]')
                idx_stop = page.locator('header button[aria-label="Stop Playback"]')
                idx_listen.click()
                assert idx_listen.inner_text().strip().upper() == "PAUSE"
                assert idx_stop.count() == 1

                # Pause & Resume on same verse -> resumes mid-utterance without repeating section intro
                idx_listen.click()
                assert idx_listen.inner_text().strip().upper() == "RESUME"
                idx_listen.click()
                assert idx_listen.inner_text().strip().upper() == "PAUSE"
                assert page.evaluate("window.__TTS_TEST.log[window.__TTS_TEST.log.length - 1].op") == "resume"

                # Pause -> click jump_vid -> Resume jumps immediately to jump_vid
                idx_listen.click()
                page.locator(jump_sel).click()
                cnt_before = page.evaluate("window.__TTS_TEST.log.filter(e => e.op === 'speak').length")
                idx_listen.click()
                cnt_after = page.evaluate("window.__TTS_TEST.log.filter(e => e.op === 'speak').length")
                assert cnt_after > cnt_before

                page.keyboard.press("Escape")
                assert idx_listen.inner_text().strip().upper() == "LISTEN"
                assert idx_stop.count() == 0

                # 4. Foundations embedded Scripture Reader (?fullverse=1 in iframe):
                #    - Hides inner bible.html Listen button
                #    - Glides smoothly across chapters via same-origin postMessage('dbr-navigate')
                page.goto(f"{base}/foundations/what-does-the-bible-say-about-god.html", wait_until="networkidle")
                embed_url = (
                    f"/365DBR/bible.html?book={vec['book1']}&chapter={vec['chapter1']}"
                    f"&verse={start_v}&fullverse=1"
                )
                page.evaluate(
                    """(u) => {
                      const f = document.getElementById('bible-frame');
                      f.setAttribute('src', u);
                    }""",
                    embed_url,
                )
                bible_frame = page.frame_locator("#bible-frame")
                bible_frame.locator(f"#verse-{vec['start_vid'].replace('.', '\\.')}").wait_for(timeout=15000)
                assert bible_frame.locator('button[aria-keyshortcuts="k"]').count() == 0, (
                    "Embedded Foundations Scripture Reader must hide inner bible.html Listen button"
                )

                # Glide to second dynamic chapter/verse via postMessage without changing iframe src
                page.evaluate(
                    """(target) => {
                      const f = document.getElementById('bible-frame');
                      f.contentWindow.postMessage(
                        { type: 'dbr-navigate', book: target.book, chapter: target.chapter, verse: target.verse },
                        window.location.origin
                      );
                    }""",
                    {"book": vec["book2"], "chapter": vec["chapter2"], "verse": vec["nav_verse_num"]},
                )
                bible_frame.locator(f"#verse-{vec['nav_vid'].replace('.', '\\.')}").wait_for(timeout=15000)

                ctx.close()
            finally:
                browser.close()
        httpd.shutdown()
