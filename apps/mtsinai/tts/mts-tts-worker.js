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

const BASE_URL = new URL('./', self.location.href).href;
const IS_MOBILE_WORKER = /Android|iPhone|iPad|iPod|Mobile/i.test(self.navigator?.userAgent || '');

// Kokoro-82M ISTFTNet vocoder ConvTranspose nodes that trigger mobile WebGPU (Adreno) float-overflow static.
// Keeping preferredLayout: 'NCHW' + graphOptimizationLevel: 'all' avoids NHWC _token_163 shape breaks!
const KOKORO_MOBILE_WEBGPU_CPU_NODES = [
  '/decoder/decoder/generator/ups.0/ConvTranspose',
  '/decoder/decoder/generator/ups.1/ConvTranspose',
  '/decoder/decoder/generator/istft/stft/ConvTranspose',
];

let phonemizeHelpers = null;

function postWorkerStep(step, detail = undefined) {
  try {
    self.postMessage({ type: 'worker-step', step, detail });
  } catch (_) {}
}

self.addEventListener('error', (ev) => {
  postWorkerStep('uncaught-error', {
    message: ev?.message || 'unknown',
    file: ev?.filename || '',
    line: ev?.lineno || 0,
  });
});

self.addEventListener('unhandledrejection', (ev) => {
  const r = ev?.reason;
  postWorkerStep('unhandled-rejection', r?.message || String(r || 'unknown'));
});

// iOS Safari & WKWebView (e.g. Google App GSA on iPhone) hard-kill Web Workers when ort-wasm-simd-threaded
// requests maximum: 65536 pages (a 4.0 GB SharedArrayBuffer virtual memory cage). Cap shared WASM maximum
// on mobile workers (16384 = 1 GB -> 12288 = 768 MB -> 8192 = 512 MB), which satisfies the WASM spec's
// memory import limits matching (min=256, max<=65536) without blowing iOS Jetsam virtual address limits.
if (IS_MOBILE_WORKER && typeof WebAssembly !== 'undefined' && typeof WebAssembly.Memory === 'function') {
  const OrigMemory = WebAssembly.Memory;
  const WrappedMemory = function (desc) {
    if (desc && desc.shared && typeof desc.maximum === 'number' && desc.maximum > 16384) {
      for (const capPages of [16384, 12288, 8192]) {
        if (capPages < (desc.initial || 0)) continue;
        try {
          const mem = new OrigMemory({ ...desc, maximum: capPages });
          postWorkerStep('wasm-mem-cap', { fromPages: desc.maximum, toPages: capPages });
          return mem;
        } catch (_) {}
      }
    }
    return new OrigMemory(desc);
  };
  WrappedMemory.prototype = OrigMemory.prototype;
  Object.setPrototypeOf(WrappedMemory, OrigMemory);
  try {
    WebAssembly.Memory = WrappedMemory;
  } catch (_) {}
}

postWorkerStep('boot', { mobile: IS_MOBILE_WORKER });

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

const STEP_TAG_RE = /^\[(download|cache|phonemizer|runtime|model-load|webgpu|synth)\]\s/;

function formatBrowserError(err) {
  if (!err) return 'Error: unknown error';
  if (typeof err === 'string') return err;
  const name = err.name || 'Error';
  const msg = err.message || String(err);
  if (STEP_TAG_RE.test(msg)) return msg;
  return msg.startsWith(`${name}:`) ? msg : `${name}: ${msg}`;
}

function tagStepError(step, err, context = '') {
  const raw = typeof err === 'string' ? err : err?.message || '';
  if (STEP_TAG_RE.test(raw)) {
    return err instanceof Error ? err : new Error(raw);
  }
  const detail = formatBrowserError(err);
  return new Error(context ? `[${step}] ${context} (${detail})` : `[${step}] ${detail}`);
}

async function sha256Hex(buffer) {
  if (!self.crypto?.subtle) return null;
  const hashBuf = await self.crypto.subtle.digest('SHA-256', buffer);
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
    try {
      const cached = await cache.match(url);
      if (cached) {
        manifestCache = await cached.json();
        return manifestCache;
      }
    } catch (err) {
      throw tagStepError('cache', err, 'Failed reading cached /tts/manifest.json');
    }
  }
  throw new Error('[download] Error: Unable to load /tts/manifest.json');
}

function collectRequiredFiles(manifest, tierId, voiceId) {
  const tier = manifest.tiers?.[tierId];
  if (!tier) throw new Error(`[model-load] Error: Unknown TTS tier "${tierId}"`);
  const voice = tier.voices?.[voiceId || tier.defaultVoice];
  if (!voice) throw new Error(`[model-load] Error: Unknown voice "${voiceId}" for tier "${tierId}"`);

  const rt = manifest.runtimes?.[tier.runtime];
  if (!rt) throw new Error(`[runtime] Error: Unknown runtime "${tier.runtime}"`);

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
    try {
      const existing = await cache.match(absUrl);
      if (existing) {
        const buf = await existing.arrayBuffer();
        if (!entry.bytes || buf.byteLength === entry.bytes) {
          if (onChunkBytes) onChunkBytes(buf.byteLength);
          return buf;
        }
        await cache.delete(absUrl).catch(() => {});
      }
    } catch (_) {
      await cache.delete(absUrl).catch(() => {});
    }
  }

  let res;
  try {
    res = await fetch(absUrl);
  } catch (err) {
    throw tagStepError('download', err, `Failed fetching ${entry.path}`);
  }
  if (!res.ok) {
    throw new Error(`[download] Error: HTTP ${res.status} fetching ${entry.path}`);
  }

  let buffer;
  try {
    if (res.body && typeof res.body.getReader === 'function') {
      const reader = res.body.getReader();
      if (entry.bytes > 0) {
        let merged = new Uint8Array(entry.bytes);
        let chunks = null;
        let received = 0;
        while (true) {
          const { done, value } = await reader.read();
          if (done) break;
          if (!chunks && received + value.byteLength <= merged.length) {
            merged.set(value, received);
          } else {
            if (!chunks) {
              chunks = received > 0 ? [merged.subarray(0, received)] : [];
              merged = null;
            }
            chunks.push(value);
          }
          received += value.byteLength;
          if (onChunkBytes) onChunkBytes(value.byteLength);
        }
        if (chunks) {
          const fallback = new Uint8Array(received);
          let offset = 0;
          for (const c of chunks) {
            fallback.set(c, offset);
            offset += c.byteLength;
          }
          chunks.length = 0;
          buffer = fallback.buffer;
        } else {
          buffer =
            received === merged.byteLength ? merged.buffer : merged.slice(0, received).buffer;
        }
      } else {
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
        chunks.length = 0;
        buffer = merged.buffer;
      }
    } else {
      buffer = await res.arrayBuffer();
      if (onChunkBytes) onChunkBytes(buffer.byteLength);
    }
  } catch (err) {
    throw tagStepError('download', err, `Stream read failed for ${entry.path}`);
  }

  if (entry.bytes && buffer.byteLength !== entry.bytes) {
    throw new Error(
      `[download] Error: Byte size mismatch for ${entry.path} (expected ${entry.bytes}, got ${buffer.byteLength})`
    );
  }
  if (entry.sha256 && self.crypto?.subtle) {
    let digest;
    try {
      digest = await sha256Hex(buffer);
    } catch (err) {
      throw tagStepError('download', err, `SHA-256 digest failed for ${entry.path}`);
    }
    if (digest && digest !== entry.sha256) {
      throw new Error(`[download] Error: SHA-256 verification failed for ${entry.path}`);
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
    try {
      await cache.put(
        absUrl,
        new Response(buffer, {
          status: 200,
          headers: {
            'Content-Type': mime,
            'Content-Length': String(buffer.byteLength),
          },
        })
      );
    } catch (_) {
      // Still play from RAM if CacheStorage rejects large files due to mobile storage quota
    }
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
  if (phonemizeFn && phonemizeHelpers) return phonemizeFn;
  try {
    if (!phonemizeHelpers) {
      phonemizeHelpers = await import(resolveAssetUrl('kokoro-phonemize.js?v=20261223_2'));
    }
    const phEntry = manifest.runtimes.wasm_cpu.files.find((f) => f.path.endsWith('phonemizer.js'));
    // Ensure phonemizer.js is in CacheStorage for SW offline interception, then import via URL
    if (phEntry) {
      await fetchAndCacheEntry(cache, phEntry, null);
    }
    const mod = await import(resolveAssetUrl('vendor/phonemizer-1.2.1/phonemizer.js'));
    if (typeof mod?.phonemize !== 'function') {
      throw new Error('phonemizer module did not export phonemize()');
    }
    phonemizeFn = mod.phonemize;
    return phonemizeFn;
  } catch (err) {
    throw tagStepError('phonemizer', err, 'Failed loading eSpeak-NG phonemizer');
  }
}

async function ensureOrtRuntime(runtimeKey, buffers, cache, manifest) {
  if (ortModules[runtimeKey]) return ortModules[runtimeKey];

  try {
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
  } catch (err) {
    throw tagStepError('runtime', err, `Failed initializing ONNX Runtime (${runtimeKey})`);
  }
}

async function ensureSessionLoaded(tierId, voiceId, reqId) {
  const manifest = await getManifest();
  const tier = manifest.tiers?.[tierId];
  if (!tier) throw new Error(`[model-load] Error: Unknown TTS tier "${tierId}"`);
  const resolvedVoiceId = voiceId || tier.defaultVoice;
  const sessionKey = `${tierId}::${resolvedVoiceId}`;

  if (activeSession && activeSession.key === sessionKey) {
    return activeSession;
  }

  // Fail fast (<1ms, 0 bytes downloaded) if WebGPU is required on mobile or unavailable in this worker/origin
  if (tier.requiresWebGPU) {
    if (IS_MOBILE_WORKER) {
      throw new Error(
        '[webgpu] Studio GPU is disabled on mobile devices. Use Natural or Standard voice.'
      );
    }
    if (!self.isSecureContext && !self.navigator?.gpu) {
      throw new Error(
        '[webgpu] Browser disabled WebGPU on this non-HTTPS URL (isSecureContext=false). Use localhost on desktop or HTTPS in production.'
      );
    }
    let adapter = null;
    if (self.navigator?.gpu) {
      try {
        adapter = await self.navigator.gpu.requestAdapter();
      } catch (err) {
        throw tagStepError('webgpu', err, 'navigator.gpu.requestAdapter() failed');
      }
    }
    if (!adapter) {
      throw new Error(
        '[webgpu] Browser did not provide a WebGPU adapter (navigator.gpu unavailable or returned null). Try Natural or Standard voice.'
      );
    }
  }

  // If switching voices INSIDE the same Kokoro tier, reuse the heavy ONNX InferenceSession and swap the 522 KB style vector (<1ms if cached in RAM)
  if (
    activeSession &&
    activeSession.tierId === tierId &&
    tier.engine === 'kokoro' &&
    activeSession.session
  ) {
    const voice = tier.voices[resolvedVoiceId];
    if (!voice) throw new Error(`[model-load] Error: Unknown Kokoro voice "${resolvedVoiceId}"`);
    let styleFloats = cachedKokoroStyles.get(resolvedVoiceId);
    if (!styleFloats) {
      let cache;
      try {
        cache = await openTtsCache(manifest.cacheName);
      } catch (err) {
        throw tagStepError('cache', err, 'Failed opening CacheStorage');
      }
      const styleEntry = voice.files.find((f) => f.role === 'style');
      const styleBuf = await fetchAndCacheEntry(cache, styleEntry, null);
      try {
        styleFloats = new Float32Array(styleBuf);
        cachedKokoroStyles.set(resolvedVoiceId, styleFloats);
      } catch (err) {
        throw tagStepError('model-load', err, `Failed parsing style vector for ${resolvedVoiceId}`);
      }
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
  postWorkerStep('dl-done', { tierId, voiceId: resolvedVoiceId });
  try {
    let cache;
    try {
      cache = await openTtsCache(manifest.cacheName);
    } catch (err) {
      throw tagStepError('cache', err, 'Failed opening CacheStorage');
    }
    // Delete phonemizer.js from in-memory buffers map if already cached so we don't hold duplicate copies on mobile
    buffers.delete('vendor/phonemizer-1.2.1/phonemizer.js');
    await ensurePhonemizer(cache, manifest);
    postWorkerStep('phonemizer-ok');
    const ort = await ensureOrtRuntime(tier.runtime, buffers, cache, manifest);
    buffers.delete('vendor/ort-1.31.1/ort-wasm-simd-threaded.wasm');
    buffers.delete('vendor/ort-1.31.1/ort-wasm-simd-threaded.asyncify.wasm');
    postWorkerStep('ort-ok', tier.runtime);
    // WebGPU requires graphOptimizationLevel: 'all' so dynamic Conv shapes resolve cleanly without Conv_token_163 {0} errors
    const graphOpt = tier.requiresWebGPU || !IS_MOBILE_WORKER ? 'all' : 'basic';

    if (tier.engine === 'piper') {
      let session;
      let piperConfig;
      try {
        const modelEntry = voice.files.find((f) => f.role === 'model');
        const cfgEntry = voice.files.find((f) => f.role === 'config');
        const cfgText = new TextDecoder('utf-8').decode(buffers.get(cfgEntry.path));
        buffers.delete(cfgEntry.path);
        piperConfig = JSON.parse(cfgText);
        let modelBytes = new Uint8Array(buffers.get(modelEntry.path));
        buffers.clear();

        session = await ort.InferenceSession.create(modelBytes, {
          executionProviders: ['wasm'],
          graphOptimizationLevel: graphOpt,
        });
        modelBytes = null;
        if (ort.env?.wasm) ort.env.wasm.wasmBinary = null;
      } catch (err) {
        throw tagStepError('model-load', err, `Failed creating Piper session (${resolvedVoiceId})`);
      }
      postWorkerStep('session-ok', sessionKey);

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

    // Kokoro-82M (q8 WASM or fp32 WebGPU — WebGPU adapter already verified above before download)
    const provider = tier.requiresWebGPU ? 'webgpu' : 'wasm';
    const epConfig =
      provider === 'webgpu' && IS_MOBILE_WORKER
        ? {
            name: 'webgpu',
            preferredLayout: 'NCHW',
            enableMatmulFp32Accumulation: true,
            forceCpuNodeNames: KOKORO_MOBILE_WEBGPU_CPU_NODES,
          }
        : provider;
    let session;
    let styleFloats;
    try {
      const modelEntry = tier.sharedFiles.find((f) => f.role === 'model');
      const tokEntry = tier.sharedFiles.find((f) => f.role === 'tokenizer');
      const styleEntry = voice.files.find((f) => f.role === 'style');

      if (!cachedKokoroVocab) {
        const tokJson = JSON.parse(new TextDecoder('utf-8').decode(buffers.get(tokEntry.path)));
        cachedKokoroVocab = tokJson.model?.vocab || {};
      }
      buffers.delete(tokEntry.path);
      styleFloats = new Float32Array(buffers.get(styleEntry.path));
      buffers.delete(styleEntry.path);
      cachedKokoroStyles.set(resolvedVoiceId, styleFloats);

      let modelBytes = new Uint8Array(buffers.get(modelEntry.path));
      buffers.clear();

      session = await ort.InferenceSession.create(modelBytes, {
        executionProviders: [epConfig],
        graphOptimizationLevel: graphOpt,
      });
      modelBytes = null;
      if (ort.env?.wasm) ort.env.wasm.wasmBinary = null;
    } catch (err) {
      throw tagStepError(
        'model-load',
        err,
        `Failed creating Kokoro ${provider} session (${resolvedVoiceId})`
      );
    }
    postWorkerStep('session-ok', sessionKey);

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
  } finally {
    buffers.clear();
  }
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

function assertCleanSpeechPcm(pcm, backend) {
  if (backend !== 'webgpu' || !pcm || pcm.length < 256) return;
  let maxAbs = 0;
  let clipped = 0;
  let zeroCross = 0;
  let sumSq = 0;
  let prev = pcm[0];
  const len = pcm.length;
  for (let i = 0; i < len; i++) {
    const v = pcm[i];
    if (!Number.isFinite(v)) {
      throw new Error(
        '[webgpu] GPU shader produced NaN/Infinity audio samples. Switch to Natural or Standard voice on this device.'
      );
    }
    const av = v < 0 ? -v : v;
    if (av > maxAbs) maxAbs = av;
    if (av >= 0.99) clipped++;
    sumSq += v * v;
    if (i > 0 && ((v >= 0 && prev < 0) || (v < 0 && prev >= 0))) zeroCross++;
    prev = v;
  }
  const rms = Math.sqrt(sumSq / len);
  const clipRatio = clipped / len;
  const zcr = zeroCross / len;
  if (maxAbs > 4.0 || clipRatio > 0.18 || (zcr > 0.42 && rms > 0.12)) {
    throw new Error(
      `[webgpu] GPU driver produced corrupted static instead of speech (peak=${maxAbs.toFixed(2)}, clip=${(clipRatio * 100).toFixed(1)}%, zcr=${zcr.toFixed(2)}). Switch to Natural or Standard voice on this device.`
    );
  }
}

async function synthesizePiper(ctx, text, rate, shouldAbort) {
  const { piperPhonemize, piperPhonemesToIds, splitIntoSentences } = phonemizeHelpers;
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

    let results = null;
    try {
      results = await session.run(feeds);
      const outTensor = results[session.outputNames[0]];
      const raw = outTensor.data instanceof Float32Array ? outTensor.data : Float32Array.from(outTensor.data);
      const trimmed = trimSilenceEdges(raw, 0.0012, Math.round(sampleRate * 0.02));
      if (trimmed.length > 0) pcmChunks.push(trimmed);
    } finally {
      for (const t of Object.values(feeds)) {
        try { t?.dispose?.(); } catch (_) {}
      }
      if (results) {
        for (const t of Object.values(results)) {
          try { t?.dispose?.(); } catch (_) {}
        }
      }
    }
  }

  // ~130ms natural breath pause between sentences
  return concatPcmChunks(pcmChunks, Math.round(sampleRate * 0.13));
}

async function synthesizeKokoro(ctx, text, rate, shouldAbort) {
  const { kokoroPhonemize, kokoroPhonemesToTokenIds, splitIntoSentences } = phonemizeHelpers;
  const { ort, session, kokoroVocab, kokoroStyle, voiceMeta, sampleRate } = ctx;
  const accentCode = voiceMeta?.accentCode || (voiceMeta?.id?.startsWith('b') ? 'b' : 'a');
  const speed = Math.max(0.5, Math.min(2.0, rate || 1.0));

  // Cap WebGPU chunks to <= 155 chars so slower voices stay safely under WebGPU's 128 MB maxStorageBufferBindingSize
  const sentences = splitIntoSentences(text, ctx.backend === 'webgpu' ? 155 : 300);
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

      let results = null;
      try {
        results = await session.run(feeds);
        const outTensor = results[session.outputNames[0]];
        const raw = outTensor.data instanceof Float32Array ? outTensor.data : Float32Array.from(outTensor.data);
        const trimmed = trimSilenceEdges(raw, 0.001, Math.round(sampleRate * 0.02));
        if (trimmed.length > 0) pcmChunks.push(trimmed);
      } finally {
        for (const t of Object.values(feeds)) {
          try { t?.dispose?.(); } catch (_) {}
        }
        if (results) {
          for (const t of Object.values(results)) {
            try { t?.dispose?.(); } catch (_) {}
          }
        }
      }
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
        let pcm;
        try {
          pcm =
            ctx.engine === 'piper'
              ? await synthesizePiper(ctx, job.text, job.rate, shouldAbort)
              : await synthesizeKokoro(ctx, job.text, job.rate, shouldAbort);
        } catch (err) {
          throw tagStepError('synth', err, `Synthesis failed (${ctx.voiceId})`);
        }
        const elapsedSec = (performance.now() - t0) / 1000;

        if (!pcm || shouldAbort()) {
          cancelledJobIds.delete(job.id);
          self.postMessage({ type: 'cancelled', id: job.id });
          continue;
        }

        assertCleanSpeechPcm(pcm, ctx.backend);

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
        const tagged = tagStepError('synth', err);
        self.postMessage({
          type: 'error',
          id: job.id,
          message: tagged.message,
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
    const fallbackStep = msg.type === 'remove' || msg.type === 'status' ? 'cache' : 'model-load';
    const tagged = tagStepError(fallbackStep, err);
    self.postMessage({
      type: 'error',
      reqId: msg.reqId,
      id: msg.id,
      message: tagged.message,
    });
  }
});
