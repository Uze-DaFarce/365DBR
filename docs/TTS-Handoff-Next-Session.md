# Self-Hosted Neural TTS — Session Handoff (Increment C Bugfix -> Increment D)

## 1. Current Monorepo & Git State
- **Branch & Root:** `main` in `/home/uze/projects/monorepo`
- **Increment 0 (Playback Parity + Foundations SW Cache-Wipe Fix):** Completed, tested, and pushed to production.
- **Increment A & B (Static `/tts/` Assets + Shared Worker Engine):** Completed on disk (uncommitted):
  - `scripts/fetch_tts_assets.py` (`python3 scripts/fetch_tts_assets.py --verify` passes: 24 pinned files, `625.0 MB`, SHA-256 + license allowlist + zero-CDN JS audit).
  - `apps/mtsinai/tts/` (`manifest.json`, `.htaccess`, `LICENSES.md`, `README.md`, `kokoro-phonemize.js`, `mts-tts-worker.js`, `mts-tts.js`, `audition.html`, `audition.js`, plus gitignored `vendor/` and `voices/`).
- **Increment C (`365DBR` Integration — IN PROGRESS, 3 Live User Bugs Open):**
  - Added `apps/365DBR/src/use_voice_engine.js`, `apps/365DBR/src/VoicePicker.jsx`, wired `apps/365DBR/src/index.jsx`, `apps/365DBR/src/bible.jsx`, `apps/365DBR/src/speech_and_text.js`, `apps/365DBR/sw.js`, `apps/365DBR/kids.css`, `apps/365DBR/index.html`, and `apps/365DBR/bible.html`.
  - Built bundles via `python3 apps/365DBR/build_dbr.py`.
- **Increment D (`apps/foundations/` Book + Synchronized Scripture Reader Read-Along):** Not started yet — wait until Increment C is verified clean by the user.

## 2. Host Hardware Facts (Verified via `lscpu` & `free -h`)
- **CPU:** Intel Core i7-9700F @ 3.00 GHz (4.70 GHz boost, **8 physical cores**, AVX2 + FMA).
- **RAM:** 15 GiB total (~9.8 GiB available).
- **Critical Implication:** An 8-core AVX2 desktop i7-9700F is **NOT** a slow CPU! Showing `"Slow CPU detected — try Natural (Cori)"` on this machine was a **false claim** caused by our own architectural bottlenecks (single-threaded WASM `numThreads = 1` + spawning 2–3 cold `92 MB` Kokoro ONNX sessions on the fly during playback + premature `lastRtf > 1.08` threshold firing on cold session compile / unprimed worker spawn).

## 3. Open Bugs in Increment C (Must Fix & Prove with Real Audio/Timing Tests First!)

### Bug 1 — Studio AI (`studio_q8` Kokoro-82M) 10-Second Stalls & New Mid-Verse Halts
- **Symptoms reported by user:**
  - *"The chunking is even worse now, it is more common for it to take ten seconds, and now it sometimes even halts mid verse?"*
  - *"I do not think I have a 'Slow CPU detected', we need to be absolutely certain it is the truth and not our bugs before making such a truth claim."*
- **Root Causes in `apps/mtsinai/tts/mts-tts.js` & `apps/mtsinai/tts/mts-tts-worker.js`:**
  1. **Mid-verse halts:** `expandItemsForFastNeural()` in `mts-tts.js` splits a single verse on commas (`splitLongClauseByCommas`, `88–102` chars) into multiple queue items (`v1-s0`, `v1-s1`, `v1-s2`). Whenever chunk `s1` finishes synthesizing *later* than `s0`'s `audioBuf.duration` (~2.5–3.5s), playback literally **stops dead in the middle of a sentence/verse** waiting for `s1`! Furthermore, comma-splitting breaks Kokoro's prosody context and multiplies fixed per-call overhead (eSpeak WASM phonemization + ONNX graph setup).
  2. **Cold 3-Worker Pool Stampede (10s+ stalls):** `acquireWorker(..., { allowPool: true })` spawns Worker #2 and Worker #3 *lazily during active playback* (`requestPrefetch` for `cursor + 1`, `cursor + 2`). Each newly spawned worker has `activeSession = null`, so it reads `92.4 MB` (`model_quantized.onnx`) from CacheStorage, runs `SHA-256` (`crypto.subtle.digest` on 92 MB!) inside `fetchAndCacheEntry` or re-reads `existing.arrayBuffer()`, compiles `ort-wasm-simd-threaded.wasm`, and runs `ort.InferenceSession.create(92 MB)` — burning **several seconds of CPU & memory bandwidth** right while Worker #1 is trying to synthesize!
  3. **Redundant 92 MB `arrayBuffer()` + `SHA-256` & Model Reloads:** Look closely at `mts-tts-worker.js` lines 126–131 (`fetchAndCacheEntry` reads `existing.arrayBuffer()` for *every* required file on *every* `downloadBundle` call inside `ensureSessionLoaded`!). And in `mts-tts.js`, `cancelAll` calls `terminateEntry(entry)` whenever `isBusySynth` is true — **destroying the compiled 92 MB ONNX `InferenceSession` on every Stop, Pause->Jump, or Voice Switch**, forcing a full cold WASM + 92 MB ONNX re-compile next time!
  4. **Quantized `q8` Conv1D Bottleneck in ONNX Runtime Web WASM (`numThreads = 1`):** Benchmark `model_quantized.onnx` (`q8`, 92 MB) vs `model.onnx` (`fp32`, 326 MB) vs `fp16` on single-threaded ORT WASM SIMD! In ONNX Runtime Web WASM without native int8 VNNI (Coffee Lake i7-9700F has AVX2, *not* AVX-512 VNNI!), `DynamicQuantizeLinear` / `QLinearConv` in `q8` models is notoriously **2x–4x SLOWER on WASM CPU** than `fp32` SIMD float32 kernels! Measure actual wall-clock `session.run()` RTF for `fp32` vs `q8` in headless Chrome on this i7-9700F before guessing!
  5. **False `"Slow CPU detected"` Banner (`use_voice_engine.js` line 197):** `const slowCpuNotice = tierId === 'studio_q8' && lastRtf > 1.08;` triggers on a *single* chunk's RTF and never distinguishes our own cold-start/quantization overhead from actual hardware limits. Remove or strictly gate any hardware notice so we **never** make an unverified claim blaming the user's CPU.

### Bug 2 — Switching Voices Still Loads the New Voice and Plays the Previous Voice
- **Symptom reported by user:**
  - *"Also, I emptied cache and hard reset and switching voices still loads the new voice and continues playing the previous voice."*
  - Earlier detail: *"Even when paused Switching to different voices in the same category loads the new voice, but keeps playing the previous voice after loading, until you pause it again, open the popup again, and click 'play' after loading a new voice it should use the new voice without requiring them to select it a second time."*
- **Exact Reproduction Paths to Trace & Test End-to-End (Inspect Actual Synthesized Audio / Worker `voiceId`, NOT Just `localStorage`!):**
  1. **Stale Closure in `handleDownloadAndPlay` / `VoicePicker` / `useVoiceEngine`:**
     - Check `apps/365DBR/src/index.jsx` (`Header` is wrapped in `React.memo`! Look at `Header`'s props and whether `Header` re-renders or holds stale `voicePickerProps` / `handleDownloadAndPlay` / `handleToggle`!).
     - Check `mts-tts-worker.js` lines 335–354 (`ensureSessionLoaded` fast-path for switching Kokoro voices) AND `piper` voice switching AND `mts-tts.js` `getVoice: (t) => voiceByTierRef.current[t] || getSavedVoicePref(t, null)`.
     - Check what happens in **both** UI flows:
       - **Flow A:** User is playing or paused on `George (✓)`. Opens popover, changes `<select>` to `Heart` (uncached — no `✓`) or `Michael`. Notice in `VoicePicker.jsx` vs cached bundle: does `mts-tts-worker.js` fetched `mts-tts.js` come from **`365DBR/sw.js` cache** (`mts-tts-v1` fallback or browser HTTP module cache because `/mtsinai/tts/mts-tts.js` is dynamically/statically imported or cached)?
       - **CRITICAL CHECK:** `index.bundle.js` bundles `mts-tts.js`, **enhances/spawns** `new Worker('/mtsinai/tts/mts-tts-worker.js', { type: 'module' })` without a `?v=` cache-buster query string! And inspect what `engine.synthesize(...)` actually returns (`result.voiceId`, `result.tierId`, and PCM waveform difference between `bm_george` and `af_heart`, and between `en_GB-cori-medium` and `en_US-ryan-medium`)!
       - **Flow B:** User clicks the `⬇ 99M` button vs changing `<select>` vs clicking `Play`/`Use`, while **playing**, while **paused**, and while **stopped**, in both `index.html` AND `bible.html`!
  2. **Why Previous Tests Missed Both Bugs:**
     - `test_tts_playback.py` only asserted `localStorage.getItem('mts.tts.voice.studio_q8') == 'af_heart'` and button text `=== 'PAUSE'` — it **never verified which voice's PCM audio was actually playing out of `AudioContext`**, never tested `bible.html` for same-category switching, and tested `createSpeechQueue` in isolation instead of real user clicks across multi-verse readings!

## 4. Strict Guardrails for Next Session
1. **Multi-Agent Isolation:** Do **NOT** touch root `temp/task.py`, `temp/out.txt`, `db/review/*`, or `docs/SI/*` (used by another agent). Put any scratch benchmark/diagnostic scripts in `apps/365DBR/temp/`.
2. **Benchmark Before Coding Fixes:** Run a headless Chrome benchmark on this machine comparing:
   - Kokoro `q8` vs `fp32` (and `ort.env.wasm` settings) single-pass RTF on short, medium, and 220-char Bible verses.
   - Worker keep-alive (never terminating warm worker on normal stop/jump; cooperative sentence/chunk cancel instead) vs cold worker respawn.
3. **Behavioral Audio Verification in Playwright:** Instrument `createSpeechQueue` / `window.__MTS_TTS_DEBUG__` (or Web Audio buffer tap in tests) so Playwright asserts:
   - The **exact `tierId` + `voiceId` + non-zero PCM hash/RMS** of the audio buffer currently playing in `AudioContext` immediately after switching voices while playing, while paused, and after cold download — in both `index.html` and `bible.html`.
   - Zero mid-verse dead-air gaps (`gapMs` between chunks of the same verse `< 80ms`, and inter-verse gaps `< 250ms`) across 6+ consecutive real Scripture verses.
4. **Confirm Plan Before Production Edits:** Present the short root-cause & benchmark findings + exact fix plan first per Global Rules, get user confirmation (or execute if explicitly instructed in prompt), and keep token usage ultra-lean.
