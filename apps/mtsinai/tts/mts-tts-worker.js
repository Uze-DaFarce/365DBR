/**
 * Mt. Sinai Shared Self-Hosted Neural TTS Web Worker (/tts/mts-tts-worker.js)
 *
 * Drives eSpeak-NG WASM (phonemizer@1.2.1) + ONNX Runtime Web (onnxruntime-web@1.31.1)
 * directly for:
 *   - Tier 2 (natural):       Piper VITS ONNX (CPU WASM SIMD, 22,050 Hz Float32 PCM)
 *   - Tier 3 (studio_q8):     Kokoro-82M q8 ONNX (CPU WASM SIMD, 24,000 Hz Float32 PCM)
 *   - Tier 4 (studio_webgpu): Kokoro-82M fp32 ONNX (WebGPU, 24,000 Hz Float32 PCM)
 *
 * Zero external CDNs. All runtime & model binaries are SHA-256 verified and persisted
 * in origin-wide CacheStorage ('mts-tts-v1') so 365DBR and Foundations share one copy.
 */

import {
  kokoroPhonemize,
  kokoroPhonemesToTokenIds,
  piperPhonemize,
  piperPhonemesToIds,
  splitIntoSentences,
} from './kokoro-phonemize.js';

const BASE_URL = new URL('./', self.location.href).href;

let manifestCache = null;
let phonemizeFn = null;
const ortModules = { wasm_cpu: null, webgpu: null };
let cachedKokoroVocab = null;
const cachedKokoroStyles = new Map(); // voiceId -> Float32Array

// Active loaded session cache (1 active model session in RAM at a time per worker)
let activeSession = null; // { key, tierId, voiceId, engine, ort, session, sampleRate, piperConfig, kokoroVocab, kokoroStyle }

// Serialized synthesis queue with high-priority preemption & monotonic generation floor
const synthQueue = [];
const cancelledJobIds = new Set();
let minValidGeneration = 0;
let queueRunning = false;
let sessionLoadMutex = Promise.resolve();

function withSessionLock(fn) {
  const next = sessionLoadMutex.then(fn, fn);
  sessionLoadMutex = next.catch(() => {});
  return next;
}

function resolveAssetUrl(relPath) {
  return new URL(relPath, BASE_URL).href;
}

async function sha256Hex(buffer) {
  const hashBuf = await crypto.subtle.digest('SHA-256', buffer);
  const bytes = new Uint8Array(hashBuf);
  let hex = '';
  for (let i = 0; i < bytes.length; i++) {
    hex += bytes[i].toString(16).padStart(2, '0');
  }
  return hex;
}

async function openTtsCache(cacheName = 'mts-tts-v1') {
  if (typeof caches === 'undefined') return null;
  try {
    return await caches.open(cacheName);
  } catch (_) {
    return null;
  }
}

async function getManifest() {
  if (manifestCache) return manifestCache;
  const url = resolveAssetUrl('manifest.json');
  const cache = await openTtsCache();
  try {
    const res = await fetch(url, { cache: 'no-cache' });
    if (res.ok) {
      if (cache) await cache.put(url, res.clone()).catch(() => {});
      manifestCache = await res.json();
      return manifestCache;
    }
  } catch (_) {}
  if (cache) {
    const cached = await cache.match(url);
    if (cached) {
      manifestCache = await cached.json();
      return manifestCache;
    }
  }
  throw new Error('Unable to load /tts/manifest.json');
}

function collectRequiredFiles(manifest, tierId, voiceId) {
  const tier = manifest.tiers?.[tierId];
  if (!tier) throw new Error(`Unknown TTS tier: ${tierId}`);
  const voice = tier.voices?.[voiceId || tier.defaultVoice];
  if (!voice) throw new Error(`Unknown voice "${voiceId}" for tier "${tierId}"`);

  const rt = manifest.runtimes?.[tier.runtime];
  if (!rt) throw new Error(`Unknown runtime "${tier.runtime}"`);

  const byPath = new Map();
  for (const f of rt.files || []) {
    byPath.set(f.path, f);
  }
  for (const f of tier.sharedFiles || []) {
    if (!f.clientOptional) byPath.set(f.path, f);
  }
  for (const f of voice.files || []) {
    if (!f.clientOptional) byPath.set(f.path, f);
  }
  return { tier, voice, files: Array.from(byPath.values()) };
}

async function isBundleCached(tierId, voiceId) {
  const manifest = await getManifest();
  const cache = await openTtsCache(manifest.cacheName);
  if (!cache) return false;
  const { files } = collectRequiredFiles(manifest, tierId, voiceId);
  for (const f of files) {
    const hit = await cache.match(resolveAssetUrl(f.path));
    if (!hit) return false;
  }
  return true;
}

async function fetchAndCacheEntry(cache, entry, onChunkBytes) {
  const absUrl = resolveAssetUrl(entry.path);
  if (cache) {
    const existing = await cache.match(absUrl);
    if (existing) {
      const buf = await existing.arrayBuffer();
      if (buf.byteLength === entry.bytes) {
        if (onChunkBytes) onChunkBytes(buf.byteLength);
        return buf;
      }
      await cache.delete(absUrl).catch(() => {});
    }
  }

  const res = await fetch(absUrl);
  if (!res.ok) {
    throw new Error(`HTTP ${res.status} fetching ${entry.path}`);
  }

  let buffer;
  if (res.body && typeof res.body.getReader === 'function') {
    const reader = res.body.getReader();
    const chunks = [];
    let received = 0;
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      chunks.push(value);
      received += value.byteLength;
      if (onChunkBytes) onChunkBytes(value.byteLength);
    }
    const merged = new Uint8Array(received);
    let offset = 0;
    for (const c of chunks) {
      merged.set(c, offset);
      offset += c.byteLength;
    }
    buffer = merged.buffer;
  } else {
    buffer = await res.arrayBuffer();
    if (onChunkBytes) onChunkBytes(buffer.byteLength);
  }

  if (entry.bytes && buffer.byteLength !== entry.bytes) {
    throw new Error(`Byte size mismatch for ${entry.path} (expected ${entry.bytes}, got ${buffer.byteLength})`);
  }
  if (entry.sha256) {
    const digest = await sha256Hex(buffer);
    if (digest !== entry.sha256) {
      throw new Error(`SHA-256 verification failed for ${entry.path}`);
    }
  }

  if (cache) {
    const mime = entry.path.endsWith('.wasm')
      ? 'application/wasm'
      : entry.path.endsWith('.json')
      ? 'application/json'
      : entry.path.endsWith('.js') || entry.path.endsWith('.mjs')
      ? 'text/javascript'
      : 'application/octet-stream';
    await cache
      .put(
        absUrl,
        new Response(buffer.slice(0), {
          status: 200,
          headers: {
            'Content-Type': mime,
            'Content-Length': String(buffer.byteLength),
          },
        })
      )
      .catch(() => {});
  }
  return buffer;
}

async function downloadBundle(tierId, voiceId, reqId) {
  const manifest = await getManifest();
  const cache = await openTtsCache(manifest.cacheName);
  const { tier, voice, files } = collectRequiredFiles(manifest, tierId, voiceId);

  const totalBytes = files.reduce((sum, f) => sum + (f.bytes || 0), 0);
  let loadedBytes = 0;
  let lastPost = 0;

  const report = (force = false) => {
    const now = performance.now();
    if (!force && now - lastPost < 60) return;
    lastPost = now;
    const pct = totalBytes > 0 ? Math.min(100, Math.round((loadedBytes / totalBytes) * 100)) : 100;
    self.postMessage({
      type: 'progress',
      reqId,
      tierId: tier.id,
      voiceId: voice.id,
      loadedBytes,
      totalBytes,
      percent: pct,
    });
  };

  report(true);
  const buffers = new Map();
  for (const f of files) {
    const buf = await fetchAndCacheEntry(cache, f, (delta) => {
      loadedBytes += delta;
      report(false);
    });
    buffers.set(f.path, buf);
  }
  loadedBytes = totalBytes;
  report(true);
  return { manifest, tier, voice, buffers };
}

async function removeBundle(tierId, voiceId) {
  const manifest = await getManifest();
  const cache = await openTtsCache(manifest.cacheName);
  if (!cache) return;
  const tier = manifest.tiers?.[tierId];
  if (!tier) return;
  const voice = tier.voices?.[voiceId || tier.defaultVoice];

  // Delete voice-specific files; if no other cached voice in this tier remains, delete tier shared model too
  if (voice) {
    cachedKokoroStyles.delete(voice.id);
    for (const f of voice.files || []) {
      await cache.delete(resolveAssetUrl(f.path)).catch(() => {});
    }
  }

  let anyOtherVoiceCached = false;
  for (const [vid, vObj] of Object.entries(tier.voices || {})) {
    if (voice && vid === voice.id) continue;
    const firstFile = vObj.files?.[0];
    if (firstFile && (await cache.match(resolveAssetUrl(firstFile.path)))) {
      anyOtherVoiceCached = true;
      break;
    }
  }
  if (!anyOtherVoiceCached) {
    for (const f of tier.sharedFiles || []) {
      // Keep tokenizer.json if the sibling Kokoro tier still has its model cached
      if (f.role === 'tokenizer') continue;
      await cache.delete(resolveAssetUrl(f.path)).catch(() => {});
    }
  }

  if (activeSession && activeSession.tierId === tierId && (!voice || activeSession.voiceId === voice.id)) {
    try {
      await activeSession.session?.release?.();
    } catch (_) {}
    activeSession = null;
  }
}

async function ensurePhonemizer(cache, manifest) {
  if (phonemizeFn) return phonemizeFn;
  const phEntry = manifest.runtimes.wasm_cpu.files.find((f) => f.path.endsWith('phonemizer.js'));
  // Ensure phonemizer.js is in CacheStorage for SW offline interception, then import via URL
  if (phEntry) {
    await fetchAndCacheEntry(cache, phEntry, null);
  }
  const mod = await import(resolveAssetUrl('vendor/phonemizer-1.2.1/phonemizer.js'));
  phonemizeFn = mod.phonemize;
  return phonemizeFn;
}

async function ensureOrtRuntime(runtimeKey, buffers, cache, manifest) {
  if (ortModules[runtimeKey]) return ortModules[runtimeKey];

  const rtFiles = manifest.runtimes[runtimeKey].files;
  for (const f of rtFiles) {
    if (!buffers.has(f.path)) {
      buffers.set(f.path, await fetchAndCacheEntry(cache, f, null));
    }
  }

  const ortBaseDir = resolveAssetUrl('vendor/ort-1.31.1/');
  if (runtimeKey === 'webgpu') {
    const ort = await import(resolveAssetUrl('vendor/ort-1.31.1/ort.webgpu.min.mjs'));
    const wasmBuf = buffers.get('vendor/ort-1.31.1/ort-wasm-simd-threaded.asyncify.wasm');
    ort.env.wasm.numThreads = 1;
    ort.env.wasm.simd = true;
    ort.env.wasm.wasmPaths = ortBaseDir;
    if (wasmBuf) ort.env.wasm.wasmBinary = wasmBuf;
    ortModules.webgpu = ort;
    return ort;
  }

  const ort = await import(resolveAssetUrl('vendor/ort-1.31.1/ort.wasm.min.mjs'));
  const wasmBuf = buffers.get('vendor/ort-1.31.1/ort-wasm-simd-threaded.wasm');
  const hwCores = (self.navigator && self.navigator.hardwareConcurrency) || 4;
  ort.env.wasm.numThreads = self.crossOriginIsolated
    ? Math.min(4, Math.max(1, Math.floor(hwCores / 2)))
    : 1;
  ort.env.wasm.simd = true;
  ort.env.wasm.wasmPaths = ortBaseDir;
  if (wasmBuf) ort.env.wasm.wasmBinary = wasmBuf;
  ortModules.wasm_cpu = ort;
  return ort;
}

async function ensureSessionLoaded(tierId, voiceId, reqId) {
  const manifest = await getManifest();
  const tier = manifest.tiers?.[tierId];
  if (!tier) throw new Error(`Unknown TTS tier: ${tierId}`);
  const resolvedVoiceId = voiceId || tier.defaultVoice;
  const sessionKey = `${tierId}::${resolvedVoiceId}`;

  if (activeSession && activeSession.key === sessionKey) {
    return activeSession;
  }

  // If switching voices INSIDE the same Kokoro tier, reuse the heavy ONNX InferenceSession and swap the 522 KB style vector (<1ms if cached in RAM)
  if (
    activeSession &&
    activeSession.tierId === tierId &&
    tier.engine === 'kokoro' &&
    activeSession.session
  ) {
    const voice = tier.voices[resolvedVoiceId];
    if (!voice) throw new Error(`Unknown Kokoro voice: ${resolvedVoiceId}`);
    let styleFloats = cachedKokoroStyles.get(resolvedVoiceId);
    if (!styleFloats) {
      const cache = await openTtsCache(manifest.cacheName);
      const styleEntry = voice.files.find((f) => f.role === 'style');
      const styleBuf = await fetchAndCacheEntry(cache, styleEntry, null);
      styleFloats = new Float32Array(styleBuf);
      cachedKokoroStyles.set(resolvedVoiceId, styleFloats);
    }
    activeSession = {
      ...activeSession,
      key: sessionKey,
      voiceId: resolvedVoiceId,
      voiceMeta: voice,
      kokoroStyle: styleFloats,
    };
    return activeSession;
  }

  // Release any previous ONNX session before allocating a new one
  if (activeSession?.session) {
    try {
      await activeSession.session.release?.();
    } catch (_) {}
    activeSession = null;
  }

  const { voice, buffers } = await downloadBundle(tierId, resolvedVoiceId, reqId);
  const cache = await openTtsCache(manifest.cacheName);
  await ensurePhonemizer(cache, manifest);
  const ort = await ensureOrtRuntime(tier.runtime, buffers, cache, manifest);

  if (tier.engine === 'piper') {
    const modelEntry = voice.files.find((f) => f.role === 'model');
    const cfgEntry = voice.files.find((f) => f.role === 'config');
    const modelBytes = new Uint8Array(buffers.get(modelEntry.path));
    const cfgText = new TextDecoder('utf-8').decode(buffers.get(cfgEntry.path));
    const piperConfig = JSON.parse(cfgText);

    const session = await ort.InferenceSession.create(modelBytes, {
      executionProviders: ['wasm'],
      graphOptimizationLevel: 'all',
    });

    activeSession = {
      key: sessionKey,
      tierId,
      voiceId: resolvedVoiceId,
      voiceMeta: voice,
      engine: 'piper',
      ort,
      session,
      sampleRate: piperConfig.audio?.sample_rate || voice.sampleRate || 22050,
      piperConfig,
    };
    return activeSession;
  }

  // Kokoro-82M (q8 WASM or fp32 WebGPU)
  if (tier.requiresWebGPU) {
    if (!self.navigator?.gpu) {
      throw new Error('WebGPU is not available in this browser.');
    }
    const adapter = await self.navigator.gpu.requestAdapter();
    if (!adapter) {
      throw new Error('No compatible WebGPU adapter found on this device.');
    }
  }

  const modelEntry = tier.sharedFiles.find((f) => f.role === 'model');
  const tokEntry = tier.sharedFiles.find((f) => f.role === 'tokenizer');
  const styleEntry = voice.files.find((f) => f.role === 'style');

  const modelBytes = new Uint8Array(buffers.get(modelEntry.path));
  if (!cachedKokoroVocab) {
    const tokJson = JSON.parse(new TextDecoder('utf-8').decode(buffers.get(tokEntry.path)));
    cachedKokoroVocab = tokJson.model?.vocab || {};
  }
  const styleFloats = new Float32Array(buffers.get(styleEntry.path));
  cachedKokoroStyles.set(resolvedVoiceId, styleFloats);

  const provider = tier.requiresWebGPU ? 'webgpu' : 'wasm';
  const session = await ort.InferenceSession.create(modelBytes, {
    executionProviders: [provider],
    graphOptimizationLevel: 'all',
  });

  activeSession = {
    key: sessionKey,
    tierId,
    voiceId: resolvedVoiceId,
    voiceMeta: voice,
    engine: 'kokoro',
    backend: provider,
    ort,
    session,
    sampleRate: tier.sampleRate || 24000,
    kokoroVocab: cachedKokoroVocab,
    kokoroStyle: styleFloats,
  };
  return activeSession;
}

function concatPcmChunks(chunks, silenceSamplesBetween = 0) {
  if (chunks.length === 0) return new Float32Array(0);
  if (chunks.length === 1) return chunks[0];
  let total = 0;
  for (let i = 0; i < chunks.length; i++) {
    total += chunks[i].length;
    if (i < chunks.length - 1) total += silenceSamplesBetween;
  }
  const out = new Float32Array(total);
  let offset = 0;
  for (let i = 0; i < chunks.length; i++) {
    out.set(chunks[i], offset);
    offset += chunks[i].length;
    if (i < chunks.length - 1) offset += silenceSamplesBetween;
  }
  return out;
}

function trimSilenceEdges(pcm, threshold = 0.0015, padSamples = 480) {
  let start = 0;
  let end = pcm.length;
  while (start < end && Math.abs(pcm[start]) < threshold) start++;
  while (end > start && Math.abs(pcm[end - 1]) < threshold) end--;
  if (start >= end) return new Float32Array(0);
  const s = Math.max(0, start - padSamples);
  const e = Math.min(pcm.length, end + padSamples);
  return pcm.slice(s, e);
}

async function synthesizePiper(ctx, text, rate, shouldAbort) {
  const { ort, session, piperConfig, sampleRate } = ctx;
  const espeakVoice = piperConfig.espeak?.voice || 'en-us';
  const pmap = piperConfig.phoneme_id_map;
  const inf = piperConfig.inference || {};
  const noiseScale = typeof inf.noise_scale === 'number' ? inf.noise_scale : 0.667;
  const baseLen = typeof inf.length_scale === 'number' ? inf.length_scale : 1.0;
  const noiseW = typeof inf.noise_w === 'number' ? inf.noise_w : 0.8;
  const lengthScale = baseLen / Math.max(0.5, Math.min(2.0, rate || 1.0));

  const sentences = splitIntoSentences(text, 420);
  const pcmChunks = [];

  for (const sentence of sentences) {
    await new Promise((r) => setTimeout(r, 0));
    if (shouldAbort()) return null;
    const ipa = await piperPhonemize(phonemizeFn, sentence, espeakVoice);
    if (!ipa) continue;
    const ids = piperPhonemesToIds(ipa, pmap);
    if (ids.length <= 3) continue;

    const inputBig = new BigInt64Array(ids.length);
    for (let i = 0; i < ids.length; i++) inputBig[i] = BigInt(ids[i]);

    const feeds = {
      input: new ort.Tensor('int64', inputBig, [1, ids.length]),
      input_lengths: new ort.Tensor('int64', new BigInt64Array([BigInt(ids.length)]), [1]),
      scales: new ort.Tensor('float32', new Float32Array([noiseScale, lengthScale, noiseW]), [3]),
    };
    if (session.inputNames.includes('sid')) {
      feeds.sid = new ort.Tensor('int64', new BigInt64Array([0n]), [1]);
    }

    const results = await session.run(feeds);
    const outTensor = results[session.outputNames[0]];
    const raw = outTensor.data instanceof Float32Array ? outTensor.data : Float32Array.from(outTensor.data);
    const trimmed = trimSilenceEdges(raw, 0.0012, Math.round(sampleRate * 0.02));
    if (trimmed.length > 0) pcmChunks.push(trimmed);
  }

  // ~130ms natural breath pause between sentences
  return concatPcmChunks(pcmChunks, Math.round(sampleRate * 0.13));
}

async function synthesizeKokoro(ctx, text, rate, shouldAbort) {
  const { ort, session, kokoroVocab, kokoroStyle, voiceMeta, sampleRate } = ctx;
  const accentCode = voiceMeta?.accentCode || (voiceMeta?.id?.startsWith('b') ? 'b' : 'a');
  const speed = Math.max(0.5, Math.min(2.0, rate || 1.0));

  const sentences = splitIntoSentences(text, 300);
  const pcmChunks = [];

  for (const sentence of sentences) {
    await new Promise((r) => setTimeout(r, 0));
    if (shouldAbort()) return null;
    const ipa = await kokoroPhonemize(phonemizeFn, sentence, accentCode);
    if (!ipa) continue;
    const fullTokens = kokoroPhonemesToTokenIds(ipa, kokoroVocab);
    if (fullTokens.length === 0) continue;

    // Enforce <= 510 inner tokens per Kokoro forward pass
    for (let offset = 0; offset < fullTokens.length; offset += 500) {
      if (shouldAbort()) return null;
      const slice = fullTokens.slice(offset, offset + 510);
      const paddedLen = slice.length + 2;
      const inputBig = new BigInt64Array(paddedLen);
      inputBig[0] = 0n;
      for (let i = 0; i < slice.length; i++) inputBig[i + 1] = BigInt(slice[i]);
      inputBig[paddedLen - 1] = 0n;

      const styleIdx = Math.min(Math.max(slice.length, 0), 509) * 256;
      const styleVec = kokoroStyle.slice(styleIdx, styleIdx + 256);

      const feeds = {
        input_ids: new ort.Tensor('int64', inputBig, [1, paddedLen]),
        style: new ort.Tensor('float32', styleVec, [1, 256]),
        speed: new ort.Tensor('float32', new Float32Array([speed]), [1]),
      };

      const results = await session.run(feeds);
      const outTensor = results[session.outputNames[0]];
      const raw = outTensor.data instanceof Float32Array ? outTensor.data : Float32Array.from(outTensor.data);
      const trimmed = trimSilenceEdges(raw, 0.001, Math.round(sampleRate * 0.02));
      if (trimmed.length > 0) pcmChunks.push(trimmed);
    }
  }

  return concatPcmChunks(pcmChunks, Math.round(sampleRate * 0.14));
}

async function processQueue() {
  if (queueRunning) return;
  queueRunning = true;
  try {
    while (synthQueue.length > 0) {
      // High-priority jobs (active verse N) run ahead of lookahead prefetch jobs (N+1)
      synthQueue.sort((a, b) => b.priority - a.priority);
      const job = synthQueue.shift();
      if (!job) continue;

      const shouldAbort = () =>
        job.generation < minValidGeneration || cancelledJobIds.has(job.id);

      if (shouldAbort()) {
        cancelledJobIds.delete(job.id);
        self.postMessage({ type: 'cancelled', id: job.id });
        continue;
      }

      try {
        const ctx = await withSessionLock(() =>
          ensureSessionLoaded(job.tierId, job.voiceId, job.id)
        );
        if (shouldAbort()) {
          cancelledJobIds.delete(job.id);
          self.postMessage({ type: 'cancelled', id: job.id });
          continue;
        }

        const t0 = performance.now();
        const pcm =
          ctx.engine === 'piper'
            ? await synthesizePiper(ctx, job.text, job.rate, shouldAbort)
            : await synthesizeKokoro(ctx, job.text, job.rate, shouldAbort);
        const elapsedSec = (performance.now() - t0) / 1000;

        if (!pcm || shouldAbort()) {
          cancelledJobIds.delete(job.id);
          self.postMessage({ type: 'cancelled', id: job.id });
          continue;
        }

        const audioSec = pcm.length / ctx.sampleRate;
        const rtf = audioSec > 0.05 ? Number((elapsedSec / audioSec).toFixed(3)) : 0;

        self.postMessage(
          {
            type: 'audio',
            id: job.id,
            tierId: ctx.tierId,
            voiceId: ctx.voiceId,
            sampleRate: ctx.sampleRate,
            pcmBuffer: pcm.buffer,
            samples: pcm.length,
            durationSec: audioSec,
            synthSec: elapsedSec,
            rtf,
          },
          [pcm.buffer]
        );
      } catch (err) {
        self.postMessage({
          type: 'error',
          id: job.id,
          message: err?.message || String(err),
        });
      } finally {
        cancelledJobIds.delete(job.id);
      }
    }
  } finally {
    queueRunning = false;
  }
}

self.addEventListener('message', async (event) => {
  const msg = event.data;
  if (!msg || typeof msg !== 'object') return;

  try {
    switch (msg.type) {
      case 'status': {
        const manifest = await getManifest();
        const cachedMap = {};
        for (const [tierId, tier] of Object.entries(manifest.tiers || {})) {
          cachedMap[tierId] = {};
          for (const voiceId of Object.keys(tier.voices || {})) {
            cachedMap[tierId][voiceId] = await isBundleCached(tierId, voiceId);
          }
        }
        self.postMessage({
          type: 'status-result',
          reqId: msg.reqId,
          manifest,
          cachedMap,
        });
        break;
      }

      case 'download': {
        await withSessionLock(() => ensureSessionLoaded(msg.tierId, msg.voiceId, msg.reqId));
        self.postMessage({
          type: 'download-complete',
          reqId: msg.reqId,
          tierId: msg.tierId,
          voiceId: msg.voiceId,
        });
        break;
      }

      case 'load': {
        const ctx = await withSessionLock(() =>
          ensureSessionLoaded(msg.tierId, msg.voiceId, msg.reqId)
        );
        self.postMessage({
          type: 'loaded',
          reqId: msg.reqId,
          tierId: ctx.tierId,
          voiceId: ctx.voiceId,
          sampleRate: ctx.sampleRate,
        });
        break;
      }

      case 'remove': {
        await withSessionLock(() => removeBundle(msg.tierId, msg.voiceId));
        self.postMessage({
          type: 'removed',
          reqId: msg.reqId,
          tierId: msg.tierId,
          voiceId: msg.voiceId,
        });
        break;
      }

      case 'synth': {
        const jobGen = typeof msg.generation === 'number' ? msg.generation : minValidGeneration;
        if (jobGen > minValidGeneration) {
          minValidGeneration = jobGen;
        }
        synthQueue.push({
          id: msg.id,
          generation: jobGen,
          tierId: msg.tierId,
          voiceId: msg.voiceId,
          text: msg.text,
          rate: msg.rate || 1.0,
          priority: msg.priority || 0,
        });
        processQueue();
        break;
      }

      case 'cancel': {
        if (msg.all) {
          if (typeof msg.generation === 'number' && msg.generation > 0) {
            minValidGeneration = Math.max(minValidGeneration, msg.generation);
          } else {
            minValidGeneration += 1;
          }
          while (synthQueue.length > 0) {
            const dropped = synthQueue.shift();
            if (dropped?.id) self.postMessage({ type: 'cancelled', id: dropped.id });
          }
          cancelledJobIds.clear();
        } else if (Array.isArray(msg.ids)) {
          for (const id of msg.ids) cancelledJobIds.add(id);
          for (let i = synthQueue.length - 1; i >= 0; i--) {
            if (cancelledJobIds.has(synthQueue[i].id)) {
              const [dropped] = synthQueue.splice(i, 1);
              if (dropped?.id) self.postMessage({ type: 'cancelled', id: dropped.id });
            }
          }
        }
        break;
      }
    }
  } catch (err) {
    self.postMessage({
      type: 'error',
      reqId: msg.reqId,
      id: msg.id,
      message: err?.message || String(err),
    });
  }
});
