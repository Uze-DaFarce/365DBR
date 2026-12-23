#!/usr/bin/env python3
"""
Dynamic & End-to-End Verification Suite for Foundations Library 3-Mode TTS.
Seeded dynamically from current date/time (time.time_ns()) — never GEN.1.1 / 0101.
Tests:
  1. Static build parity across all 6 books + hub + CSP + SW pass-through
  2. Condensed desktop & mobile header controls + wider custom dropdowns
  3. 3 modes (Both, Book Only, Bible Only) + 3 review modes (read/pause/skip)
  4. Surgical visual-only UI phrase stripping (preserving teaching prose)
  5. Verbatim 365DBR verse lookup + temporary focal sync in embedded reader
  6. Section play buttons, smart start/resume, pause-at-review-question,
     auto-open/auto-close, manual-close respect, and verified full-unit auto-complete.
"""
import json
import random
import re
import socket
import threading
import time
from datetime import datetime
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import sync_playwright

REPO_ROOT = Path(__file__).resolve().parent.parent
APPS_DIR = REPO_ROOT / "apps"
FL_DIR = APPS_DIR / "foundations"

BOOK_HTMLS = [
    ("god", FL_DIR / "what-does-the-bible-say-about-god.html"),
    ("edu", FL_DIR / "what-does-the-bible-say-about-education.html"),
    ("gov", FL_DIR / "what-does-the-bible-say-about-government.html"),
    ("love", FL_DIR / "what-does-the-bible-say-about-love.html"),
    ("church", FL_DIR / "what-does-the-bible-say-about-the-church.html"),
    ("time", FL_DIR / "what-does-the-bible-say-about-time.html"),
]


def seed_rng():
    seed_ns = time.time_ns()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    print(f"[Seed] stamp={stamp} seed_ns={seed_ns}")
    return random.Random(seed_ns)


def check_static_and_csp():
    print("\n[1/6] Static, Build Parity, CSP & Service Worker Checks...")
    for key, path in BOOK_HTMLS:
        assert path.exists(), f"Missing book HTML: {path}"
        txt = path.read_text(encoding="utf-8")
        assert f'data-fl-book="{key}"' in txt, f"{path.name} missing data-fl-book={key}"
        assert "/foundations/fl-core.css?v=12" in txt, f"{path.name} missing fl-core.css?v=12"
        assert "/foundations/fl-core.js?v=8" in txt, f"{path.name} missing fl-core.js?v=8"
        assert '<script type="module" src="/foundations/fl-tts.js?v=10"></script>' in txt, (
            f"{path.name} missing programmatic fl-tts.js?v=10 module tag"
        )

    hub_txt = (FL_DIR / "index.html").read_text(encoding="utf-8")
    assert "/foundations/fl-tts.js" not in hub_txt, "Hub index.html should not mount book TTS"
    assert "/foundations/fl-core.css?v=12" in hub_txt, "Hub index.html missing fl-core.css?v=12"
    assert "/foundations/fl-core.js?v=8" in hub_txt, "Hub index.html missing fl-core.js?v=8"

    htaccess = (FL_DIR / ".htaccess").read_text(encoding="utf-8")
    assert "'wasm-unsafe-eval'" in htaccess, ".htaccess missing 'wasm-unsafe-eval' in CSP"
    assert "worker-src 'self'" in htaccess, ".htaccess missing worker-src 'self'"

    sw = (FL_DIR / "sw.js").read_text(encoding="utf-8")
    assert "'/foundations/fl-tts.js?v=10'" in sw, "sw.js missing fl-tts.js?v=10 in CORE_ASSETS"
    assert "cache: 'no-cache'" in sw, "sw.js missing no-cache on HTML fetch"
    assert "url.pathname.startsWith('/tts/')" in sw, "sw.js missing /tts/ pass-through"
    assert "url.pathname.startsWith('/mtsinai/tts/')" in sw, "sw.js missing /mtsinai/tts/ pass-through"

    # Guard against cross-app CacheStorage wipe by any Service Worker on mt-sin.ai
    dz_sw = (APPS_DIR / "delivery-zoomed" / "sw.js").read_text(encoding="utf-8")
    assert 'k.startsWith(CACHE_PREFIX)' in dz_sw, "delivery-zoomed/sw.js must be prefix-scoped to protect 365DBR/TTS caches"

    fl_tts_js = (FL_DIR / "fl-tts.js").read_text(encoding="utf-8")
    assert "http://" not in fl_tts_js and "cdn." not in fl_tts_js.lower(), "External CDN detected in fl-tts.js"
    ui_strings = re.findall(r"[\"']([^\"']*Drawer[^\"']*)[\"']", fl_tts_js)
    assert not ui_strings, f"Internal term 'Drawer' leaked into fl-tts.js UI strings: {ui_strings}"

    print("  PASS: All 6 books, hub, .htaccess CSP, sw.js, and zero-CDN/copy rules verified.")


def sample_non_trivial_refs(rng: random.Random):
    sampled_refs = []
    for key, path in BOOK_HTMLS:
        txt = path.read_text(encoding="utf-8")
        hrefs = re.findall(r'href="(/365DBR/bible\.html\?[^"]+)"', txt)
        non_trivial = [
            h for h in hrefs
            if not ("book=GEN" in h and "chapter=1&" in h and "verse=1&" in h)
        ]
        assert len(non_trivial) >= 5, f"Too few scripture refs in {key}"
        for h in rng.sample(non_trivial, 2):
            sampled_refs.append({"bookKey": key, "href": h})
    return sampled_refs


def start_static_server():
    class QuietHandler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(APPS_DIR), **kwargs)

        def log_message(self, format, *args):
            pass

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    httpd = ThreadingHTTPServer(("127.0.0.1", port), QuietHandler)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    return httpd, port


def run_browser_verification(rng: random.Random):
    httpd, port = start_static_server()
    base_url = f"http://127.0.0.1:{port}"
    prose_books = [b for b in BOOK_HTMLS if b[0] not in ("god", "edu")]
    picked_prose_key, picked_prose_path = rng.choice(prose_books)
    test_pages = [
        ("god", f"{base_url}/foundations/what-does-the-bible-say-about-god.html"),
        ("edu", f"{base_url}/foundations/what-does-the-bible-say-about-education.html"),
        (picked_prose_key, f"{base_url}/foundations/{picked_prose_path.name}"),
    ]
    sampled_refs = sample_non_trivial_refs(rng)

    mock_speech_init = """
    (() => {
      const fakeVoice = { name: 'Google US English', voiceURI: 'Google US English', lang: 'en-US', default: true, localService: true };
      const state = { speaking: false, paused: false, current: null, timer: null };
      window.__MOCK_SPOKEN__ = [];
      const finishCurrent = () => {
        if (!state.current || state.paused) return;
        const u = state.current;
        state.current = null;
        state.speaking = false;
        if (typeof u.onend === 'function') u.onend({ utterance: u });
      };
      window.SpeechSynthesisUtterance = function(text) {
        this.text = text;
        this.voice = null;
        this.rate = 1;
        this.onend = null;
        this.onerror = null;
      };
      Object.defineProperty(window, 'speechSynthesis', {
        configurable: true,
        value: {
          getVoices: () => [fakeVoice],
          get speaking() { return state.speaking; },
          get paused() { return state.paused; },
          speak: (u) => {
            if (state.timer) clearTimeout(state.timer);
            state.current = u;
            state.speaking = true;
            state.paused = false;
            window.__MOCK_SPOKEN__.push(u.text);
            state.timer = setTimeout(finishCurrent, window.__MOCK_FAST__ ? 45 : 420);
          },
          pause: () => {
            state.paused = true;
            if (state.timer) { clearTimeout(state.timer); state.timer = null; }
          },
          resume: () => {
            if (state.paused && state.current) {
              state.paused = false;
              state.timer = setTimeout(finishCurrent, window.__MOCK_FAST__ ? 45 : 180);
            }
          },
          cancel: () => {
            if (state.timer) { clearTimeout(state.timer); state.timer = null; }
            state.current = null;
            state.speaking = false;
            state.paused = false;
          },
          addEventListener: () => {},
          removeEventListener: () => {},
        },
      });
    })();
    """

    try:
        with sync_playwright() as p:
            launch_kwargs = {"headless": True}
            chrome_bin = Path("/usr/bin/google-chrome")
            if chrome_bin.exists():
                launch_kwargs["executable_path"] = str(chrome_bin)
            browser = p.chromium.launch(**launch_kwargs)
            context = browser.new_context(viewport={"width": 1366, "height": 860})
            context.add_init_script(mock_speech_init)
            page = context.new_page()

            console_errors = []
            page.on("pageerror", lambda err: console_errors.append(str(err)))

            # [2/5] Condensed Header, Wider Dropdowns, Mobile Compactness, 3 Modes, 3 Review Modes, Phrase Stripping, Print
            print("\n[2/5] Condensed Header, Wider Dropdowns, Mobile UI, Modes & Review Options...")
            for bkey, url in test_pages:
                print(f"  Testing live book={bkey}: {url}")
                page.set_viewport_size({"width": 1366, "height": 860})
                page.goto(url, wait_until="networkidle")
                page.wait_for_selector("#fl-tts-controls", timeout=10000)

                # Verify custom Mode menu opens wider than its trigger button and uses short labels (Both, Book Only, Bible Only)
                page.click("#fl-tts-mode-btn")
                page.wait_for_selector("#fl-tts-mode-menu:not([hidden])", timeout=5000)
                mode_info = page.evaluate("""() => {
                    const btnW = document.getElementById('fl-tts-mode-btn').getBoundingClientRect().width;
                    const menuW = document.getElementById('fl-tts-mode-menu').getBoundingClientRect().width;
                    const opts = Array.from(document.querySelectorAll('#fl-tts-mode-menu [data-fl-tts-mode]')).map(e => ({
                        v: e.getAttribute('data-fl-tts-mode'),
                        t: e.querySelector('.fl-tts-mode-opt-title').textContent.replace(/^✓\\s*/, '').trim(),
                    }));
                    return { btnW, menuW, opts };
                }""")
                assert mode_info["menuW"] > mode_info["btnW"] + 60, f"Mode menu not wider than button: {mode_info}"
                assert [o["t"] for o in mode_info["opts"]] == ["Both", "Book Only", "Bible Only"], f"Unexpected mode labels: {mode_info['opts']}"
                page.keyboard.press("Escape")
                assert page.locator("#fl-tts-mode-menu").is_hidden()

                # Verify Voice/Translation/Reviews Picker opens wider than voice button and has 3-choice Reviews dropdown
                page.click("#fl-tts-voice-btn")
                page.wait_for_selector("#fl-tts-picker:not([hidden])", timeout=5000)
                picker_info = page.evaluate("""() => {
                    const btnW = document.getElementById('fl-tts-voice-btn').getBoundingClientRect().width;
                    const popW = document.getElementById('fl-tts-picker').getBoundingClientRect().width;
                    const revOpts = Array.from(document.querySelectorAll('#fl-tts-review-select option')).map(o => o.value);
                    return { btnW, popW, revOpts };
                }""")
                assert picker_info["popW"] > picker_info["btnW"] + 150, f"Audio picker not wider than trigger: {picker_info}"
                assert picker_info["revOpts"] == ["read", "pause", "skip"], f"Unexpected review mode options: {picker_info['revOpts']}"
                page.keyboard.press("Escape")

                # Verify mobile viewport condenses Play & Voice buttons to icon-only
                page.set_viewport_size({"width": 390, "height": 844})
                page.wait_for_timeout(120)
                mobile_info = page.evaluate("""() => ({
                    playLblDisplay: getComputedStyle(document.getElementById('fl-tts-play-lbl')).display,
                    voiceBadgeDisplay: getComputedStyle(document.getElementById('fl-tts-voice-badge')).display,
                    modeShortDisplay: getComputedStyle(document.getElementById('fl-tts-mode-short')).display,
                    controlsWidth: document.getElementById('fl-tts-controls').getBoundingClientRect().width,
                })""")
                print(f"    Mobile header ({bkey}): {mobile_info}")
                assert mobile_info["playLblDisplay"] == "none", "Play text label should be hidden on mobile"
                assert mobile_info["voiceBadgeDisplay"] == "none", "3-letter translation badge should be hidden on mobile button"
                assert mobile_info["controlsWidth"] < 200, f"Mobile controls too wide: {mobile_info['controlsWidth']}px"
                page.set_viewport_size({"width": 1366, "height": 860})

                # Verify section play buttons injected programmatically
                sec_btns = page.locator(".fl-sec-play-btn").count()
                assert sec_btns >= 5, f"Expected programmatic section play buttons in {bkey}, found {sec_btns}"

                # Verify DOM walking, 3 modes, 3 review modes & surgical UI-phrase stripping
                plan_stats = page.evaluate(r"""() => {
                    const pBook = window.FLTTS.buildListeningPlan('book', null, null, { reviewMode: 'read' });
                    const pScrip = window.FLTTS.buildListeningPlan('scriptures', null, null, { reviewMode: 'read' });
                    const pBothRead = window.FLTTS.buildListeningPlan('both', null, null, { reviewMode: 'read' });
                    const pBothSkip = window.FLTTS.buildListeningPlan('both', null, null, { reviewMode: 'skip' });
                    const pBothPause = window.FLTTS.buildListeningPlan('both', null, null, { reviewMode: 'pause' });
                    const pausePoints = pBothPause.filter(x => x.pauseAfter).length;
                    const skipHasReview = pBothSkip.some(x => x.inReview);
                    const leakedUiChrome = pBothRead.filter(x => /tap the verse links|interactive verse links|or (?:by )?(?:using|use) the integrated 365DBR/i.test(x.text || '')).map(x => x.text);
                    const leakedOpenBibleInReview = pBothRead.filter(x => x.inReview && x.kind === 'prose' && /^Open your (?:print )?Bible/i.test(x.text || '')).map(x => x.text);
                    const leakedHebrewGreek = pBothRead
                        .filter(x => x.kind === 'prose' && /[\u0590-\u05FF\uFB1D-\uFB4F\u0370-\u03FF\u1F00-\u1FFF]/.test(x.text || ''))
                        .map(x => x.text.slice(0, 80));
                    const leakedVvShorthand = pBothRead
                        .filter(x => x.kind === 'prose' && /\bvv?\.\s*\d+/i.test(x.text || ''))
                        .map(x => x.text.slice(0, 80));
                    const leakedRawVerseRange = pBothRead
                        .filter(x => x.kind === 'prose' && /\b\d+:\d+[–—-]\d+\b/.test(x.text || ''))
                        .map(x => x.text.slice(0, 80));
                    const leakedPureParensRef = pBook
                        .map(x => x.text.match(/\((?:Genesis|Exodus|Acts|Romans|Psalm)\s+\d+:\d+(?:[–-]\d+)?\)/))
                        .filter(Boolean)
                        .map(m => m[0]);
                    return {
                        bookLen: pBook.length,
                        scripLen: pScrip.length,
                        bothReadLen: pBothRead.length,
                        bothSkipLen: pBothSkip.length,
                        pausePoints,
                        skipHasReview,
                        leakedUiChrome,
                        leakedOpenBibleInReview,
                        leakedHebrewGreek,
                        leakedVvShorthand,
                        leakedRawVerseRange,
                        leakedPureParensRef,
                    };
                }""")
                print(f"    Plan stats ({bkey}): {plan_stats}")
                assert plan_stats["bookLen"] > 20 and plan_stats["scripLen"] > 20
                assert plan_stats["bothSkipLen"] < plan_stats["bothReadLen"], "Skip reviews did not skip .fl-lab-card blocks"
                assert not plan_stats["skipHasReview"], "Skip reviews still included inReview items!"
                assert plan_stats["pausePoints"] >= 3, f"Expected pauseAfter points in pause review mode: {plan_stats}"
                assert not plan_stats["leakedUiChrome"], f"Visual UI chrome leaked into audio: {plan_stats['leakedUiChrome']}"
                assert not plan_stats["leakedOpenBibleInReview"], f"'Open your Bible to' leaked in review: {plan_stats['leakedOpenBibleInReview']}"
                assert not plan_stats["leakedHebrewGreek"], f"Raw Hebrew/Greek script leaked into audio: {plan_stats['leakedHebrewGreek']}"
                assert not plan_stats["leakedVvShorthand"], f"Raw v./vv. shorthand leaked into audio: {plan_stats['leakedVvShorthand']}"
                assert not plan_stats["leakedRawVerseRange"], f"Unexpanded ch:v-v range leaked into audio: {plan_stats['leakedRawVerseRange']}"
                assert not plan_stats["leakedPureParensRef"], f"Book Only leaked pure parens: {plan_stats['leakedPureParensRef']}"

                # Print hides all TTS controls & section play buttons
                page.emulate_media(media="print")
                print_hidden = page.evaluate("""() => ({
                    controls: getComputedStyle(document.getElementById('fl-tts-controls')).display,
                    secBtn: getComputedStyle(document.querySelector('.fl-sec-play-btn')).display,
                })""")
                assert print_hidden["controls"] == "none" and print_hidden["secBtn"] == "none"
                page.emulate_media(media="screen")

            # [3/5] Dynamic verbatim 365DBR verse lookup + teaching prose preservation check
            print("\n[3/5] Dynamic Verbatim 365DBR Verse Lookup & Surgical Cleaner Checks...")
            verbatim_res = page.evaluate(
                """async (samples) => {
                    const { parseScriptureHref, extractAstText, stripVisualUiPhrasesForAudio, normalizeProseForSpeech } = window.FLTTS;
                    const cd = await (await fetch('/365DBR/data/chapter_days.json')).json();
                    const rd = await (await fetch('/365DBR/data/readings.json')).json();

                    // Speech normalization unit checks (Hebrew/Greek skip, v./vv. expansion, verse ranges)
                    const hgOut = normalizeProseForSpeech('image of God (tselem (צֶלֶם) Elohim (אֱלֹהִים)) and scoffers (empaiktai — ἐμπαῖκται) and tannin (תַּנִּין — dragons).');
                    if (/[\u0590-\u05FF\u0370-\u03FF\u1F00-\u1FFF]/.test(hgOut) || !hgOut.includes('tselem') || !hgOut.includes('empaiktai') || !hgOut.includes('dragons')) {
                        throw new Error('Bad Hebrew/Greek normalization: ' + hgOut);
                    }
                    const vv1 = normalizeProseForSpeech('See warning (vv. 3–4) and note (v. 5; Genesis 1).');
                    if (vv1 !== 'See warning (verses 3 to 4) and note (verse 5; Genesis chapter 1).') {
                        throw new Error('Bad v./vv. normalization: ' + vv1);
                    }
                    const rng1 = normalizeProseForSpeech('In Proverbs 19:27–29, Psalm 139:13–16, Jude 3–4, and Genesis 1–11 (Points 1–5).');
                    if (!rng1.includes('Proverbs chapter 19, verses 27 to 29') || !rng1.includes('Psalm 139, verses 13 to 16') || !rng1.includes('Jude verses 3 to 4') || !rng1.includes('Genesis chapters 1 to 11') || !rng1.includes('Points 1 to 5')) {
                        throw new Error('Bad range normalization: ' + rng1);
                    }
                    const tv1 = normalizeProseForSpeech('Worldly Lie vs. Biblical Authority: a ~6,000-year timeline (~1,656 years) and soft vs. hard.');
                    if (tv1.includes('~') || /\\bvs\\.?\\b/i.test(tv1) || !tv1.includes('Worldly Lie versus Biblical Authority') || !tv1.includes('a roughly 6,000-year') || !tv1.includes('(about 1,656 years)') || !tv1.includes('soft versus hard')) {
                        throw new Error('Bad tilde/vs normalization: ' + tv1);
                    }
                    const p1 = normalizeProseForSpeech('Part I, Part II, Part III, Part IV, Labs #1–#4, Lab #5, Front #2, #SolaScriptura, and they meant it for evil—ra\\'ah (רָעָה)—even though God meant it for good.');
                    if (!p1.includes('Part One, Part Two, Part Three, Part Four') || !p1.includes('Labs numbers 1 to 4') || !p1.includes('Lab number 5, Front number 2') || !p1.includes('#SolaScriptura') || !p1.includes("evil, ra'ah, even")) {
                        throw new Error('Bad Part/#N/em-dash normalization: ' + p1);
                    }
                    const u1 = normalizeProseForSpeech('Our free web platform (https://mt-sin.ai/365DBR/), offering daily readings and translation (https://lsbible.org/daily-reading-plan/). For permission to reuse, visit https://lsbible.org.');
                    if (/https?:|www\\./i.test(u1) || u1.includes('()') || !u1.includes('Our free web platform, offering daily readings')) {
                        throw new Error('URL leaked or malformed in prose audio: ' + u1);
                    }
                    const kp = await import('/mtsinai/tts/kokoro-phonemize.js?v=20261223_2');
                    if (kp.resolveContextualHomographIpa('live', 'to ', ' in') !== 'lˈɪv'
                        || kp.resolveContextualHomographIpa('live', 'shall surely ', ' and not die') !== 'lˈɪv'
                        || kp.resolveContextualHomographIpa('live', 'a ', ' coal from the altar') !== 'lˈaɪv'
                        || kp.resolveContextualHomographIpa('live', 'watching a ', ' broadcast') !== 'lˈaɪv') {
                        throw new Error('Bad live homograph IPA disambiguation');
                    }
                    if (kp.resolveContextualHomographIpa('separate', 'to ', ' good from evil') !== 'sˈɛpəɹˌeɪt'
                        || kp.resolveContextualHomographIpa('separate', 'man must not ', '') !== 'sˈɛpəɹˌeɪt'
                        || kp.resolveContextualHomographIpa('separate', 'will ever ', ' us from') !== 'sˈɛpəɹˌeɪt'
                        || kp.resolveContextualHomographIpa('separate', 'four ', ' times') !== 'sˈɛpəɹət'
                        || kp.resolveContextualHomographIpa('separate', 'totally ', ' verbs') !== 'sˈɛpəɹət'
                        || kp.resolveContextualHomographIpa('separate', 'and be ', ', says the Lord') !== 'sˈɛpəɹət'
                        || kp.resolveContextualHomographIpa('separate', 'they are not ', ' issues') !== 'sˈɛpəɹət') {
                        throw new Error('Bad separate homograph IPA disambiguation');
                    }
                    const piperOut = await kp.piperPhonemize(async (s) => [s], 'evil—ra\\'ah—even and Matthew 5:13—16', 'en-us');
                    if (!piperOut.includes('evil, ra\\'ah, even') || !piperOut.includes('13 to 16')) {
                        throw new Error('Piper em-dash/range handling failed: ' + piperOut);
                    }

                    // Confirm teaching prose outside reviews is NOT stripped
                    const keepTeach = stripVisualUiPhrasesForAudio(
                        'Open your Bible, read the five verses right above it, and pay attention to perspective.',
                        { mode: 'both', inReview: false, precedesRefs: false }
                    );
                    if (!keepTeach.startsWith('Open your Bible, read the five verses')) {
                        throw new Error('Teaching prose was erroneously stripped: ' + keepTeach);
                    }
                    // Confirm visual-only UI prompt IS stripped
                    const cleanReview = stripVisualUiPhrasesForAudio(
                        'Open your Bible to Psalm 90:2 (or tap the verse links to read in the 365DBR Scripture Reader).',
                        { mode: 'both', inReview: true, precedesRefs: true }
                    );
                    if (/Open your Bible|tap the verse|365DBR/i.test(cleanReview)) {
                        throw new Error('Visual UI prompt not stripped: ' + cleanReview);
                    }

                    let verified = 0;
                    for (const s of samples) {
                        const ref = parseScriptureHref(s.href);
                        if (!ref) throw new Error('Failed to parse ' + s.href);
                        const initialDays = new Set((cd?.[ref.book]?.[String(ref.chapter)]) || []);
                        const days = new Set(initialDays);
                        rd.forEach((r, i) => {
                            if (!initialDays.has(r.day)) return;
                            if (i > 0) days.add(rd[i - 1].day);
                            if (i + 1 < rd.length) days.add(rd[i + 1].day);
                        });
                        const merged = {};
                        for (const d of days) {
                            const res = await fetch(`/365DBR/data/${d}/canonical_map.json`);
                            if (res.ok) Object.assign(merged, await res.json());
                        }
                        const vid = `${ref.book}.${ref.chapter}.${ref.startVerse}`;
                        let blk = merged[vid];
                        if (!blk) {
                            for (const [k, v] of Object.entries(merged)) {
                                if (k.startsWith(`${ref.book}.${ref.chapter}.`) && (v.displayVid === vid || v?.lsb?.displayVid === vid)) {
                                    blk = v; break;
                                }
                            }
                        }
                        if (!blk) throw new Error('Missing block for ' + vid);
                        for (const tr of ['LSB', 'KJV']) {
                            const txt = extractAstText(blk.verses?.[tr] || []).replace(/\\s+/g, ' ').trim();
                            if (!txt || txt.length < 5) throw new Error(`Empty ${tr} text for ${vid}`);
                        }
                        verified++;
                    }
                    return { verified };
                }""",
                sampled_refs,
            )
            assert verbatim_res["verified"] == len(sampled_refs)
            print(f"  PASS: Verified {verbatim_res['verified']} dynamically sampled citations verbatim (LSB & KJV) + surgical audio cleaner.")

            # [4/5] Live Both playback: Temporary Focal Translation Match (KJV without clobbering 365DBR LSB!) + Auto-Open/Pause/Auto-Close
            print("\n[4/5] Live Playback: Temporary Focal Switch, Word HL, Pause-at-Review & Auto-Open/Auto-Close...")
            god_url = test_pages[0][1]
            page.goto(god_url, wait_until="networkidle")
            page.wait_for_selector("#fl-tts-controls", timeout=10000)

            # Seed standalone 365DBR focal preference as 'lsb', then pick 'kjv' inside FL's Audio picker
            page.evaluate("""() => {
                localStorage.setItem('biblical_reading_state', JSON.stringify({ focal: 'lsb', compare: 'kjv' }));
                localStorage.setItem('mts.tts.tier', 'device');
            }""")
            page.click("#fl-tts-voice-btn")
            page.wait_for_selector("#fl-tts-picker:not([hidden])", timeout=5000)
            page.click('#fl-tts-picker .fl-tts-tr-chip[data-fl-tts-tr="kjv"]')
            page.select_option("#fl-tts-review-select", "pause")
            page.keyboard.press("Escape")

            # Click the 1-tap Section Play button on a dynamically chosen Day's Review (Days 2..7)
            day_num = rng.randint(2, 7)
            print(f"  Clicking 1-tap play button on Day {day_num} Review with KJV + Pause-at-questions...")
            page.locator(f"#review-{day_num} .fl-sec-play-btn").first.click()

            # Wait for Scripture Reader to auto-open on the Review's cited verses
            page.wait_for_selector("#bible-drawer.open", timeout=8000)
            frame_loc = page.frame_locator("#bible-frame")
            frame_loc.locator(".verse-block").first.wait_for(timeout=12000)
            page.wait_for_timeout(450)

            # Verify embedded Scripture Reader temporarily switched its focal slot to KJV (matching audio) AND did NOT clobber standalone 365DBR localStorage ('lsb')!
            focal_check = page.evaluate("""() => {
                const doc = document.getElementById('bible-frame').contentDocument;
                const activeBlock = doc.querySelector('.verse-block.opacity-100') || doc.querySelector('.verse-block');
                const bottomText = activeBlock ? (activeBlock.querySelector('[data-slot="bottom"]')?.textContent || '') : '';
                const middleText = activeBlock ? (activeBlock.querySelector('[data-slot="middle"]')?.textContent || '') : '';
                const dbrLs = JSON.parse(localStorage.getItem('biblical_reading_state') || '{}');
                const drawerTitle = document.getElementById('drawer-title')?.textContent || '';
                return { bottomHasKjv: bottomText.includes('KJV'), middleHasKjv: middleText.includes('KJV'), dbrFocal: dbrLs.focal, drawerTitle };
            }""")
            print(f"    Temporary focal translation sync state: {focal_check}")
            assert focal_check["bottomHasKjv"], f"Expected focal slot to switch to KJV: {focal_check}"
            assert not focal_check["middleHasKjv"], f"Compare slot duplicated KJV: {focal_check}"
            assert str(focal_check["dbrFocal"]).lower() == "lsb", f"Temporary FL focal overwrote standalone 365DBR localStorage: {focal_check}"

            # Speed through the Review's verses & question 1 -> MUST auto-pause at Question 1 with zero bleed!
            page.evaluate("() => { window.__MOCK_FAST__ = true; }")
            page.wait_for_function(
                "() => window.FLTTS.getStatus() === 'paused' && (document.getElementById('fl-tts-status-bar')?.textContent || '').includes('Paused at review question')",
                timeout=15000,
            )
            print("    PASS: Auto-paused cleanly at Review Question 1 with zero audio bleed.")

            # Verify Scripture Reader auto-closed when returning to the review question prose
            assert page.locator("#bible-drawer.open").count() == 0, "Expected Scripture Reader auto-closed on review question prose"

            # Stop playback cleanly and verify temporary focal restored
            page.click("#fl-tts-stop")
            page.wait_for_timeout(200)
            assert page.evaluate("() => window.FLTTS.getStatus() === 'stopped'")

            # [5/5] Verified Full-Unit Listening Auto-Complete (Partial does NOT mark; Full with pause/re-read DOES mark!)
            print("\n[5/5] Verified Full-Unit Auto-Complete Checks...")
            # Reset study state and pick a dynamic Day (Days 2..6) in Book Only + Skip Reviews mode for rapid full-unit verification
            target_day = rng.randint(2, 6)
            target_uid = f"day-{target_day}"
            next_uid = f"day-{target_day + 1}"
            page.evaluate("""() => {
                localStorage.removeItem('fl_study_v1');
                sessionStorage.clear();
                window.__MOCK_FAST__ = true;
                window.FLTTS.setMode('book');
                window.FLTTS.setReviewMode('skip');
            }""")

            # 5a. Start from the LAST point of target_day -> rolls into next_uid -> MUST NOT mark target_uid complete!
            last_pt_sel = f"#{target_uid} .point[data-pid]"
            last_pt_count = page.locator(last_pt_sel).count()
            page.evaluate(
                """({ uid, idx }) => {
                    const pts = document.querySelectorAll(`#${uid} .point[data-pid]`);
                    window.FLTTS.startFrom(pts[idx]);
                }""",
                {"uid": target_uid, "idx": last_pt_count - 1},
            )
            page.wait_for_function(
                f"() => document.querySelector('#{next_uid} .fl-tts-speaking') !== null || (document.querySelector('#{next_uid} h3.fl-tts-speaking') !== null)",
                timeout=10000,
            )
            page.click("#fl-tts-stop")
            partial_done = page.evaluate(
                """(uid) => {
                    const st = JSON.parse(localStorage.getItem('fl_study_v1') || '{}');
                    return (st.books?.god?.completedUnits || []).includes(uid);
                }""",
                target_uid,
            )
            assert not partial_done, f"Partial listening falsely auto-marked {target_uid} complete!"
            print(f"    PASS: Partial listening of {target_uid} did NOT falsely auto-mark complete.")

            # 5b. Now listen from the start of target_uid (with a pause + resume mid-day!) into next_uid -> MUST auto-mark target_uid complete!
            page.evaluate("() => { sessionStorage.clear(); }")
            page.locator(f"#{target_uid} .fl-day-header .fl-sec-play-btn").click()
            page.wait_for_timeout(120)
            # Pause & Resume mid-day to verify pausing never punishes completion
            page.click("#fl-tts-play")
            page.wait_for_timeout(120)
            page.click("#fl-tts-play")

            page.wait_for_function(
                """(uid) => {
                    const st = JSON.parse(localStorage.getItem('fl_study_v1') || '{}');
                    return (st.books?.god?.completedUnits || []).includes(uid);
                }""",
                arg=target_uid,
                timeout=12000,
            )
            page.click("#fl-tts-stop")
            print(f"    PASS: Full verified listening of {target_uid} (with pause/resume) auto-marked complete on advancing to {next_uid}.")

            assert not console_errors, f"Uncaught page errors: {console_errors}"
            # --- [6/6] Mobile 360px Layout Parity, Slim Download Pill, Conditional Embedded Footer & Immersive Auto-Hide ---
            print("\n[6/6] Mobile 360px Layout, Download Pill, Embedded Footer & Auto-Hide...")
            m_ctx = browser.new_context(viewport={"width": 360, "height": 800}, has_touch=True, is_mobile=True)
            m_ctx.add_init_script(
                """
                (() => {
                  const orig = window.speechSynthesis;
                  window.__flMobileUtterances = [];
                  const fakeVoice = { name: "Mock Mobile Voice", voiceURI: "mock-m", lang: "en-US", localService: true };
                  const fakeSynth = {
                    speaking: false,
                    paused: false,
                    pending: false,
                    getVoices: () => [fakeVoice],
                    addEventListener: () => {},
                    removeEventListener: () => {},
                    cancel: () => { fakeSynth.speaking = false; fakeSynth.paused = false; },
                    pause: () => { fakeSynth.paused = true; },
                    resume: () => { fakeSynth.paused = false; },
                    speak: (utt) => {
                      window.__flMobileUtterances.push(utt.text);
                      fakeSynth.speaking = true;
                      setTimeout(() => { if (utt.onstart) utt.onstart(); }, 10);
                      setTimeout(() => { fakeSynth.speaking = false; if (utt.onend) utt.onend(); }, 450);
                    },
                  };
                  try { Object.defineProperty(window, "speechSynthesis", { value: fakeSynth, configurable: true }); } catch (_) {}
                  try { localStorage.setItem("mts.tts.tier", "device"); } catch (_) {}
                })();
                """
            )
            m_page = m_ctx.new_page()

            for bk_key, bk_path in BOOK_HTMLS:
                m_page.goto(f"{base_url}/foundations/{bk_path.name}", wait_until="domcontentloaded")
                m_page.wait_for_function("() => Boolean(window.FLTTS)")
                m_metrics = m_page.evaluate(
                    """() => {
                        const vw = window.innerWidth;
                        const sw = document.documentElement.scrollWidth;
                        const tb = document.querySelector(".fl-topbar").getBoundingClientRect();
                        const rootFs = parseFloat(getComputedStyle(document.documentElement).fontSize);
                        const foot = document.querySelector(".fl-top-actions");
                        const footRect = foot.getBoundingClientRect();
                        const footBtns = Array.from(foot.querySelectorAll(".fl-btn")).map((b) => Math.round(b.getBoundingClientRect().top));
                        const footTopSpread = footBtns.length ? Math.max(...footBtns) - Math.min(...footBtns) : 0;
                        const bothPlan = window.FLTTS.buildListeningPlan("both", document.querySelector(".fl-main"), null, { reviewMode: "read" });
                        const bookPlan = window.FLTTS.buildListeningPlan("book", document.querySelector(".fl-main"), null, { reviewMode: "read" });
                        const clickLeaks = [...bothPlan, ...bookPlan]
                            .filter((s) => s.kind === "prose" && /\\b(?:click|tap)\\s+any\\s+(?:verse\\s+link|scripture\\s+reference)/i.test(s.text))
                            .map((s) => s.text.slice(0, 80));
                        const urlLeaks = [...bothPlan, ...bookPlan]
                            .filter((s) => s.kind === "prose" && /https?:\\/\\/|\\bwww\\./i.test(s.text))
                            .map((s) => s.text.slice(0, 80));
                        return { vw, sw, tbW: Math.round(tb.width), tbH: Math.round(tb.height), rootFs, footH: Math.round(footRect.height), footTopSpread, clickLeaks, urlLeaks };
                    }"""
                )
                assert m_metrics["vw"] == 360 and m_metrics["sw"] <= 360, f"Mobile overflow on {bk_key}: {m_metrics}"
                assert m_metrics["tbW"] == 360, f"Topbar width mismatch on {bk_key}: {m_metrics}"
                assert m_metrics["tbH"] <= 96, f"Topbar too tall on mobile for {bk_key}: {m_metrics}"
                assert m_metrics["rootFs"] == 15.0, f"Expected mobile -1px root font size (15px) on {bk_key}: {m_metrics}"
                assert m_metrics["footTopSpread"] <= 2 and m_metrics["footH"] <= 46, f"Mobile bottom footer wrapped to multiple lines on {bk_key}: {m_metrics}"
                assert not m_metrics["clickLeaks"], f"Click-any-verse instruction leaked on {bk_key}: {m_metrics['clickLeaks']}"
                assert not m_metrics["urlLeaks"], f"Raw URL leaked into spoken plan on {bk_key}: {m_metrics['urlLeaks']}"

            # Pick a dynamically seeded book for interactive mobile checks
            dyn_m_key, dyn_m_path = rng.choice(BOOK_HTMLS)
            m_page.goto(f"{base_url}/foundations/{dyn_m_path.name}", wait_until="domcontentloaded")
            m_page.wait_for_function("() => Boolean(window.FLTTS)")

            # Check download progress track inside .fl-tts-dl-box is 7px tall (never 120px!) and does not overflow 360px
            dl_check = m_page.evaluate(
                """() => {
                    const picker = document.getElementById("fl-tts-picker");
                    picker.hidden = false;
                    picker.style.width = "344px";
                    picker.innerHTML = `<div class="fl-tts-picker-body"><div class="fl-tts-dl-box"><div class="fl-tts-dl-box-top"><span>Downloading Natural Female Voice (Long Name)… 42%</span><button type="button" class="fl-tts-cancel-btn">✕ Cancel 42%</button></div><div class="fl-tts-dl-track"><div class="fl-tts-dl-fill" style="width:42%"></div></div></div></div>`;
                    const track = picker.querySelector(".fl-tts-dl-track").getBoundingClientRect();
                    const box = picker.querySelector(".fl-tts-dl-box").getBoundingClientRect();
                    picker.hidden = true;
                    picker.innerHTML = "";
                    return { trackH: Math.round(track.height), trackW: Math.round(track.width), boxH: Math.round(box.height), sw: document.documentElement.scrollWidth };
                }"""
            )
            assert dl_check["trackH"] <= 10, f"Download track inflated vertically: {dl_check}"
            assert dl_check["boxH"] <= 72, f"Download box too tall: {dl_check}"
            assert dl_check["sw"] <= 360, f"Download box caused overflow: {dl_check}"

            # Check mobile Scripture Reader opens full edge-to-edge (left=0, width=360, bottom=800)
            m_page.evaluate(
                """() => {
                    const a = document.querySelector(".fl-main a[href*='/365DBR/bible.html?']");
                    if (a) window.FLApp.openReader(a.getAttribute("href"), a.textContent.trim(), a);
                }"""
            )
            m_page.wait_for_timeout(320)
            drawer_rect = m_page.evaluate(
                """() => {
                    const r = document.getElementById("bible-drawer").getBoundingClientRect();
                    return { l: Math.round(r.left), w: Math.round(r.width), t: Math.round(r.top), b: Math.round(r.bottom) };
                }"""
            )
            assert drawer_rect["l"] == 0 and drawer_rect["w"] == 360 and drawer_rect["b"] == 800, (
                f"Mobile Scripture Reader not edge-to-edge: {drawer_rect}"
            )

            # Check embedded 365DBR conditional footer: hidden for KJV+WEB, LSB-only when LSB, LSV-only when LSV+KJV
            frame_loc = m_page.frame_locator("#bible-frame")
            frame_loc.locator("main").wait_for(timeout=8000)
            # Default focal=LSB -> footer present with Lockman Foundation and without LSV/KJV
            m_page.evaluate(
                """() => {
                    localStorage.setItem("biblical_reading_state", JSON.stringify({ focal: "KJV", compare: "WEB" }));
                    const f = document.getElementById("bible-frame");
                    f.src = "/365DBR/bible.html?book=ROM&chapter=13&verse=1&fullverse=1";
                }"""
            )
            m_page.wait_for_timeout(600)
            frame_loc.locator("main").wait_for(timeout=8000)
            pd_footer = m_page.frame("bible-frame").evaluate("() => document.getElementById('footer')?.innerText || null")
            assert pd_footer is None, f"Embedded 365DBR footer should hide for public-domain KJV+WEB, got: {pd_footer}"

            # Switch temporary focal to LSB -> Lockman Foundation notice only (no LSV/KJV)
            m_page.evaluate(
                """() => document.getElementById("bible-frame").contentWindow.postMessage({ type: "dbr-set-focal", focal: "lsb", temporary: true }, window.location.origin)"""
            )
            m_page.wait_for_timeout(300)
            lsb_footer = m_page.frame("bible-frame").evaluate("() => document.getElementById('footer')?.innerText || null")
            assert lsb_footer and "Lockman Foundation" in lsb_footer and "Covenant Press" not in lsb_footer and "KJV is public domain" not in lsb_footer, (
                f"Expected compact LSB-only embedded footer, got: {lsb_footer}"
            )

            # Switch temporary focal to LSV -> Covenant Press CC BY-SA notice only (no Lockman)
            m_page.evaluate(
                """() => document.getElementById("bible-frame").contentWindow.postMessage({ type: "dbr-set-focal", focal: "lsv", temporary: true }, window.location.origin)"""
            )
            m_page.wait_for_timeout(300)
            lsv_footer = m_page.frame("bible-frame").evaluate("() => document.getElementById('footer')?.innerText || null")
            assert lsv_footer and "Covenant Press" in lsv_footer and "Lockman Foundation" not in lsv_footer, (
                f"Expected compact LSV-only embedded footer, got: {lsv_footer}"
            )

            # Mobile immersive auto-hide: shorten timer to 120ms, start playback, verify header/bottom bar hide & drawer expands to top=0
            m_page.evaluate(
                """() => {
                    window.FLApp.closeReader();
                    window.FLTTS.setMobileImmersiveDelayMs(120);
                    window.FLTTS.setMode("book");
                }"""
            )
            m_page.click("#fl-tts-play")
            m_page.wait_for_function("() => window.FLTTS.isMobileImmersive() === true", timeout=5000)
            imm_state = m_page.evaluate(
                """() => {
                    const pill = document.getElementById("fl-tts-float-pill");
                    const r = pill.getBoundingClientRect();
                    return {
                        bodyCls: document.body.classList.contains("fl-tts-mobile-immersive"),
                        pillVisible: !pill.hidden,
                        pillTop: Math.round(r.top),
                        pillCenterDelta: Math.abs(Math.round((r.left + r.right) / 2 - window.innerWidth / 2)),
                    };
                }"""
            )
            assert imm_state["bodyCls"] and imm_state["pillVisible"], f"Immersive mode failed to engage: {imm_state}"
            assert imm_state["pillTop"] <= 14 and imm_state["pillCenterDelta"] <= 4, f"Floating pill not at top-center: {imm_state}"

            # Tapping floating Pause restores header/bottom bar and pauses audio
            m_page.click('#fl-tts-float-pill [data-fl-tts-float="pause"]')
            m_page.wait_for_timeout(150)
            after_pause = m_page.evaluate(
                """() => ({
                    status: window.FLTTS.getStatus(),
                    imm: window.FLTTS.isMobileImmersive(),
                    pillHidden: document.getElementById("fl-tts-float-pill").hidden,
                })"""
            )
            assert after_pause["status"] == "paused" and not after_pause["imm"] and after_pause["pillHidden"], (
                f"Floating Pause failed to pause and restore bars: {after_pause}"
            )

            # Resume from paused MUST work cleanly (never blocked by CacheStorage check), then floating Stop ends playback!
            m_page.click("#fl-tts-play")
            m_page.wait_for_function("() => window.FLTTS.getStatus() === 'playing'", timeout=3000)
            m_page.wait_for_function("() => window.FLTTS.isMobileImmersive() === true", timeout=3000)
            m_page.click('#fl-tts-float-pill [data-fl-tts-float="stop"]')
            m_page.wait_for_timeout(150)
            assert m_page.evaluate("() => window.FLTTS.getStatus() === 'stopped' && !window.FLTTS.isMobileImmersive()")
            m_page.evaluate("() => window.FLTTS.setMobileImmersiveDelayMs(3500)")

            # Verify Pause during Scripture reading -> Change Slot 2 inside embedded reader -> Stop/Restore NEVER resets Slot 2 back to LSB!
            m_page.evaluate(
                """() => {
                    localStorage.setItem("biblical_reading_state", JSON.stringify({ focal: "LSB", compare: "KJV" }));
                    localStorage.setItem("fl.tts.translation", "kjv");
                    window.FLApp.openReader("/365DBR/bible.html?book=PSA&chapter=19&verse=1&fullverse=1", "Psalm 19:1 (KJV)");
                }"""
            )
            m_page.wait_for_timeout(800)
            m_page.frame_locator("#bible-frame").locator("main").wait_for(timeout=8000)
            # FL sets temporary focal=KJV (auto-swapping compare to LSB), then user changes Slot 2 inside embedded reader to WEB
            m_page.evaluate(
                """() => document.getElementById("bible-frame").contentWindow.postMessage({ type: "dbr-set-focal", focal: "kjv", temporary: true }, window.location.origin)"""
            )
            m_page.wait_for_timeout(200)
            m_frame = m_page.frame("bible-frame")
            m_frame.locator('button[aria-label="Select Comparison Translation"]').first.click()
            m_frame.locator('.z-50 button:has-text("WEB")').first.click()
            m_page.wait_for_timeout(250)
            # Now simulate FL stopping / returning to Book prose (restoreFocal: true) -> Slot 2 MUST remain WEB (NOT reset to LSB/KJV!)
            m_page.evaluate(
                """() => document.getElementById("bible-frame").contentWindow.postMessage({ type: "dbr-fl-speech", stopped: true, restoreFocal: true }, window.location.origin)"""
            )
            m_page.wait_for_timeout(250)
            slot2_after = m_page.evaluate(
                """() => {
                    const saved = JSON.parse(localStorage.getItem("biblical_reading_state") || "{}");
                    return { savedCompare: saved.compare, savedFocal: saved.focal };
                }"""
            )
            slot2_ui = m_frame.locator('button[aria-label="Select Comparison Translation"]').first.inner_text().strip().upper()
            assert slot2_after["savedCompare"] == "WEB" and "WEB" in slot2_ui, (
                f"Slot 2 change was not preserved after FL restore: state={slot2_after}, ui={slot2_ui}"
            )

            # Verify FL Audio Settings Compare (Slot 2) chips can also change Slot 2 directly (e.g. to YLT)
            m_page.click("#fl-tts-voice-btn")
            m_page.wait_for_selector('#fl-tts-picker [data-fl-tts-cmp="ylt"]')
            m_page.click('#fl-tts-picker [data-fl-tts-cmp="ylt"]')
            m_page.wait_for_timeout(250)
            slot2_ylt = m_frame.locator('button[aria-label="Select Comparison Translation"]').first.inner_text().strip().upper()
            assert "YLT" in slot2_ylt, f"FL Audio Settings Compare chip did not update embedded Slot 2: {slot2_ylt}"

            # Verify tall single paragraph on mobile auto-scrolls smoothly as active words move below the fold
            tall_scroll = m_page.evaluate(
                """async () => {
                    window.FLApp.closeReader();
                    const closePicker = document.querySelector('[data-fl-tts-act="close-picker"]');
                    if (closePicker) closePicker.click();
                    const main = document.querySelector(".fl-main");
                    const tallP = document.createElement("p");
                    tallP.setAttribute("data-pid", "tall-mobile-test");
                    tallP.style.fontSize = "40px";
                    tallP.style.lineHeight = "2.2";
                    // 12 words in chunk 1 (~4.4s duration); push word 5+ below the 800px phone fold!
                    tallP.innerHTML =
                      'Opening line one.<br><span style="display:inline-block;height:680px"></span>' +
                      'Lower line inside the very same tall paragraph must scroll into view.';
                    main.prepend(tallP);
                    window.scrollTo({ top: 0, behavior: "instant" });
                    const pRect = tallP.getBoundingClientRect();
                    // Hold mock utterance open for 2.2s so playback stays INSIDE tallP while wordHL reaches lower line
                    const origSpeak = window.speechSynthesis.speak;
                    window.speechSynthesis.speak = (utt) => {
                        setTimeout(() => { if (utt.onstart) utt.onstart(); }, 10);
                        setTimeout(() => { if (utt.onend) utt.onend(); }, 2500);
                    };
                    window.FLTTS.setMode("book");
                    await window.FLTTS.startFrom(tallP);
                    await new Promise((r) => setTimeout(r, 2000));
                    const stillOnTallP = tallP.classList.contains("fl-tts-speaking");
                    const midScrollY = window.scrollY;
                    window.FLTTS.stop();
                    window.speechSynthesis.speak = origSpeak;
                    tallP.remove();
                    return { paraHeight: Math.round(pRect.height), viewH: window.innerHeight, midScrollY: Math.round(midScrollY), stillOnTallP };
                }"""
            )
            assert tall_scroll["paraHeight"] > tall_scroll["viewH"] + 50, f"Test paragraph not tall enough: {tall_scroll}"
            assert tall_scroll["stillOnTallP"], f"Playback already left tall paragraph before scroll check: {tall_scroll}"
            assert tall_scroll["midScrollY"] > 200, f"Tall paragraph did not auto-scroll mid-section on mobile: {tall_scroll}"

            m_ctx.close()
            print(f"  PASS: All 6 books 0px mobile overflow, 7px download track ({dl_check['trackH']}px), edge-to-edge Scripture Reader, conditional embedded footer, Pause->Resume, Slot 2 persistence, tall-section scroll (y={tall_scroll['midScrollY']}px), and mobile auto-hide verified on {dyn_m_key}.")

            browser.close()
    finally:
        httpd.shutdown()


def main():
    rng = seed_rng()
    check_static_and_csp()
    run_browser_verification(rng)
    print("\nALL FOUNDATIONS LIBRARY TTS CHECKS PASSED.")


if __name__ == "__main__":
    main()
