/**
 * ocr-parser.js — Shift4 / SkyTab POS Ticket Vision OCR & Deterministic Rule Engine
 * Supports:
 *  1. Google Gemini Full Vision API (gemini-4-hydrogen / 3.6-flash / 3.5-flash / 3.8-flash, temperature: 0)
 *  2. Optional OpenRouter Free Vision Backup (strictly isolated via 3-way providerMode)
 *  3. Deterministic JS Post-Verifier ensuring 100% compliance with delivery filter,
 *     phantom-ticket rejection, surcharge rules ($3.00 standard up to $10.00), *, !!!,
 *     Soup/Salad/Drink banners, and front-curb vs. alley pin rules.
 */

export const PROVIDER_MODES = ["google_only", "google_then_backup", "backup_only_test"];

export function normalizeProviderMode(val) {
  return PROVIDER_MODES.includes(val) ? val : "google_only";
}

export const TICKET_STATUSES = [
  "On Order",
  "Queued for multi-run",
  "Start Delivery",
  "Delivered",
  "Issue/Redelivery"
];

const SOUP_SALAD_DRINK_REGEX =
  /\b(salads?|side\s*sal|chef\s*sal|garden\s*sal|caesar|taco\s*sal|dressing|cole\s*slaw|coleslaw|soups?|cup\s+of\s+soup|bowl\s+of\s+soup|chilis?|chowders?|pepsis?|cokes?|colas?|sprites?|dr\.?\s*peppers?|mt\.?\s*dews?|mountain\s+dews?|root\s*beers?|lemonades?|iced\s*teas?|sweet\s*teas?|teas?|fanta|starry|sierra\s*mist|crush|gatorades?|powerades?|2-?liters?|2l|cans?|bottles?|drinks?|sodas?|waters?)\b/i;
const ALLEY_KEYWORD_REGEX = /\b(alley|back|rear)\b/i;

/**
 * Loads an image File/Blob into an HTMLImageElement using URL.createObjectURL first
 * (avoids Android Chrome FileReader "Failed to read image file" errors on content:// URIs),
 * falling back to FileReader if needed.
 */
function loadImageFromFile(file) {
  return new Promise((resolve, reject) => {
    if (!file) {
      reject(new Error("No image file selected."));
      return;
    }

    const tryFileReader = () => {
      const reader = new FileReader();
      reader.onerror = () => reject(new Error("Failed to read image file."));
      reader.onload = (e) => {
        const img = new Image();
        img.onerror = () => reject(new Error("Invalid image format."));
        img.onload = () => resolve(img);
        img.src = e.target.result;
      };
      reader.readAsDataURL(file);
    };

    if (typeof URL !== "undefined" && URL.createObjectURL) {
      const objUrl = URL.createObjectURL(file);
      const img = new Image();
      img.onload = () => {
        URL.revokeObjectURL(objUrl);
        resolve(img);
      };
      img.onerror = () => {
        URL.revokeObjectURL(objUrl);
        tryFileReader();
      };
      img.src = objUrl;
    } else {
      tryFileReader();
    }
  });
}

function renderImageToJpeg(img, maxDim = 1200, quality = 0.78) {
  let { width, height } = img;
  if (width > maxDim || height > maxDim) {
    if (width >= height) {
      height = Math.round((height * maxDim) / width);
      width = maxDim;
    } else {
      width = Math.round((width * maxDim) / height);
      height = maxDim;
    }
  }
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext("2d");
  ctx.drawImage(img, 0, 0, width, height);
  const dataUrl = canvas.toDataURL("image/jpeg", quality);
  const base64Data = dataUrl.split(",")[1];
  return { base64Data, mimeType: "image/jpeg", width, height, previewUrl: dataUrl };
}

const DIAG_LOG_KEY = "delivery_zoomed_diag_logs_v1";
const MAX_DIAG_LOGS = 100;

export function getDiagLogs() {
  try {
    const raw = localStorage.getItem(DIAG_LOG_KEY);
    if (raw) {
      const parsed = JSON.parse(raw);
      if (Array.isArray(parsed)) return parsed;
    }
  } catch (_) {}
  return [];
}

export function appendDiagLog(msg) {
  try {
    const now = new Date();
    const ts = `${now.toTimeString().slice(0, 8)}.${String(now.getMilliseconds()).padStart(3, "0")}`;
    const entry = `[${ts}] ${msg}`;
    console.log(entry);
    const logs = getDiagLogs();
    logs.unshift(entry);
    if (logs.length > MAX_DIAG_LOGS) logs.length = MAX_DIAG_LOGS;
    localStorage.setItem(DIAG_LOG_KEY, JSON.stringify(logs));
  } catch (_) {}
}

export function clearDiagLogs() {
  try {
    localStorage.removeItem(DIAG_LOG_KEY);
  } catch (_) {}
}

/**
 * Downscales a camera photo to maxDim (default 1600px) JPEG 0.85 so small thermal font digits
 * ("10 N Maryland" vs "110", phone digits) and slanted pen handwriting stay crisp!
 */
export async function compressTicketPhoto(file, maxDim = 1600, quality = 0.85) {
  const img = await loadImageFromFile(file);
  return renderImageToJpeg(img, maxDim, quality);
}

/**
 * Precision extraction prompt shared by Google Gemini and OpenRouter Free Vision.
 */
function buildExtractionSystemPrompt() {
  return `You are a precision POS thermal receipt OCR extractor for Shift4 / SkyTab POS tickets at Coach's Pizza in Conrad, MT 59425.
An image may contain 1 to 4 separate POS tickets side-by-side. Inspect EVERY ticket INDEPENDENTLY (the same customer name/phone may appear on 2 separate tickets going to 2 DIFFERENT addresses with different items — NEVER copy an address or items from one ticket to another).

ACCURACY & HANDWRITING / CROSSED-OUT TEXT RULES (CRITICAL):
- Read house numbers, directional prefixes (N, S, E, W), street names, and phone digits with 100% character-level precision (e.g., do NOT turn "10 N Maryland" into "110 S Maryland").
- CROSSED-OUT / HANDWRITTEN OVERRIDES: Staff sometimes cross out or scribble over printed address lines with pen and handwrite a new house number + street name nearby or at an angle in the margin (for example, crossing out "10 N Maryland" and "113" and handwriting "601" above "S Michigan").
  1. COMPLETELY IGNORE all printed words and digits that have pen lines/scribbles through them (never combine a leftover printed number like "113" with a handwritten street like "S Michigan").
  2. Read the COMPLETE handwritten house number + street name together as "streetAddress" (e.g., "601 S Michigan").
  3. Whenever pen scribbles or handwritten address text appear on a ticket, MUST add "⚠️ HANDWRITTEN ADDRESS EDIT — Verify against paper ticket!" to "rawAlertLines".
- TWO PRINTED STREET ADDRESSES ON ONE TICKET: SkyTab sometimes prints two different street addresses stacked above "Conrad, MT" (e.g., "Address: 10 N Maryland" on line 1 and "113 Solid Rd" on line 2, with neither crossed out). If both lines look like full street addresses (not an Apt #, Unit #, or delivery instruction), use the "Address:" line as "streetAddress", put the second line in "specialDeliveryInstructions", and MUST add "⚠️ TWO ADDRESSES PRINTED (<Line 1> vs <Line 2>) — Confirm destination!" to "rawAlertLines".

STRICT DELIVERY FILTER:
- A ticket is ONLY a valid delivery if it explicitly contains the word "Delivery" OR has a Delivery / Total Surcharge of $3.00 or more (typically $3.00 up to $10.00).
- If a ticket has NEITHER "Delivery" NOR a >= $3.00 surcharge, set:
  "isDelivery": false,
  "orderNumber": "<Order Number>",
  "ignoredOutput": "Order #<Number> - PICKUP / IN-HOUSE (Ignore)"
  and leave other fields empty.

FOR EVERY VALID DELIVERY TICKET, EXTRACT verbatim:
1. "orderNumber": string (Shift4 daily order numbers start at 2000 and count upward, e.g. "2001", "2002", "2018".)
2. "customerName": string
3. "customerPhone": string (exact digits printed, e.g. "(406) 470-2641", else "")
4. "streetAddress": string (the active street address — handwritten override if present, else primary printed street line)
5. "specialDeliveryInstructions": Any un-crossed text between the street address line and "Conrad, MT" (e.g. "in the alley", gate codes, door notes, apartment #). Output "None" if nothing extra is un-crossed.
6. "deliverySurcharge": number (default 3.00 if standard delivery, or exact dollar surcharge printed).
7. "paymentType": "PAID_ONLINE" if "Credit - st-online" or online pre-payment is shown; otherwise "COLLECT".
8. "totalDue": number (0.00 if paid online, or exact dollar total due if unpaid).
9. "onlineTip": number (any online/pre-authorized tip shown on receipt, else 0).
10. "pizzas": array of objects { "qty": number, "name": string, "size": "Sm"|"Med"|"Lg"|string, "crust": "Double Crust"|"Regular"|"Thin"|string, "optionsLines": [string] }
11. "otherItems": array of objects { "qty": number, "name": string, "modifierLines": [string] } (include burgers, poppers, wedges, tacos, salads, soups, drinks, etc.)
12. "rawAlertLines": array of verbatim lines from the ticket that:
    - start with an asterisk "*" (e.g., "* Mayo On Side", "* Salt The Fries :)")
    - start with "Pizza Options:" or contain any exclamation marks "!" (e.g., "Pie Cut!!!")
    - mention any Salad, Soup (including "Cup Of Soup"), or Drink
    - plus any handwritten-edit or dual-address warning required above.

Return ONLY valid JSON with a top-level key "tickets" containing an array of extracted ticket objects.`;
}

/**
 * Call Gemini 2.5 Flash Vision API with temperature 0 and JSON output.
 */
const UUID_REGEX = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export function isUuidKeyId(str) {
  return UUID_REGEX.test(String(str || "").trim());
}

/**
 * Auto-detects and normalizes Google (AQ.Ab... / AIza...) vs optional OpenRouter Free key (sk-or-...).
 * Strips any legacy xai- / 3-letter-underscore / UUID keys automatically.
 */
export function resolveApiKeys(settings = {}) {
  const clean = (val) => String(val || "").trim().replace(/^["']|["']$/g, "");
  const rawGem = clean(settings.geminiApiKey);
  const rawLegacy = clean(settings.apiKey);
  const rawOr = clean(settings.openrouterApiKey);

  const isGoogleKey = (k) => k.startsWith("AQ.") || k.startsWith("AIza");
  const isOpenRouterKey = (k) => k.startsWith("sk-or-");
  const isBannedLegacyKey = (k) => k.startsWith("xai-") || /^[a-z]{3}_/i.test(k) || isUuidKeyId(k);

  let geminiKey = "";
  let openrouterKey = "";

  for (const k of [rawGem, rawLegacy, rawOr].filter(Boolean)) {
    if (isBannedLegacyKey(k)) continue;
    if (isGoogleKey(k) && !geminiKey) {
      geminiKey = k;
    } else if (isOpenRouterKey(k) && !openrouterKey) {
      openrouterKey = k;
    }
  }

  if (!geminiKey && rawGem && !isOpenRouterKey(rawGem) && !isBannedLegacyKey(rawGem)) {
    geminiKey = rawGem;
  }
  if (!geminiKey && rawLegacy && !isOpenRouterKey(rawLegacy) && !isBannedLegacyKey(rawLegacy)) {
    geminiKey = rawLegacy;
  }
  if (!openrouterKey && rawOr && !isGoogleKey(rawOr) && !isBannedLegacyKey(rawOr)) {
    openrouterKey = rawOr;
  }

  return { geminiKey, openrouterKey };
}

async function withScreenWakeLock(fn) {
  let wakeLock = null;
  try {
    if (typeof navigator !== "undefined" && navigator.wakeLock?.request) {
      wakeLock = await navigator.wakeLock.request("screen");
    }
  } catch (_) {}
  try {
    return await fn();
  } finally {
    try {
      if (wakeLock) await wakeLock.release();
    } catch (_) {}
  }
}

async function waitForNetworkRecoveryIfNeeded() {
  if (typeof navigator !== "undefined" && navigator.onLine === false) {
    appendDiagLog("📡 Phone network offline (Wi-Fi/cell handoff) — waiting up to 4s for connection...");
    await new Promise((resolve) => {
      const done = () => {
        window.removeEventListener("online", done);
        resolve();
      };
      window.addEventListener("online", done, { once: true });
      setTimeout(done, 4000);
    });
  } else {
    // Brief settle delay when fetch() threw TypeError during radio switch
    await new Promise((r) => setTimeout(r, 1800));
  }
}

const HYDROGEN_MODEL = "gemini-4-hydrogen";
const LAST_WORKING_MODEL_KEY = "delivery_zoomed_last_google_model_v4";
const DEAD_404_MODELS_KEY = "delivery_zoomed_dead_models_v4";
const GOOGLE_MODELS_CACHE_KEY = "delivery_zoomed_google_models_cache_v4";
const OPENROUTER_MODELS_CACHE_KEY = "delivery_zoomed_openrouter_models_cache_v3";

const FALLBACK_GOOGLE_MODELS = [
  HYDROGEN_MODEL,
  "gemini-3.6-flash",
  "gemini-3.5-flash",
  "gemini-3.8-flash"
];

const ALLOWED_GOOGLE_WINNERS = new Set(FALLBACK_GOOGLE_MODELS);

function getDead404Models() {
  try {
    const raw = localStorage.getItem(DEAD_404_MODELS_KEY);
    if (raw) {
      const arr = JSON.parse(raw);
      if (Array.isArray(arr)) return new Set(arr);
    }
  } catch (_) {}
  return new Set(["gemma-3-27b-it", "gemini-2.5-flash"]);
}

function markModelDead404(modelId) {
  if (!modelId || modelId === "openrouter/free") return;
  try {
    const set = getDead404Models();
    set.add(modelId);
    localStorage.setItem(DEAD_404_MODELS_KEY, JSON.stringify([...set]));
  } catch (_) {}
}

function isAllowedGoogleWinner(modelName) {
  if (!modelName || /lite/i.test(modelName)) return false;
  return ALLOWED_GOOGLE_WINNERS.has(modelName);
}

function getLastWorkingGoogleModel() {
  try {
    const saved = localStorage.getItem(LAST_WORKING_MODEL_KEY);
    if (saved && isAllowedGoogleWinner(saved) && !getDead404Models().has(saved)) {
      return saved;
    }
  } catch (_) {}
  return "";
}

function recordWorkingGoogleModel(modelName) {
  try {
    // Strictly allow ONLY full non-lite Google Gemini models to be promoted
    if (isAllowedGoogleWinner(modelName)) {
      localStorage.setItem(LAST_WORKING_MODEL_KEY, modelName);
    }
  } catch (_) {}
}

function recordFailedGoogleModel(modelName) {
  try {
    if (getLastWorkingGoogleModel() === modelName) {
      localStorage.removeItem(LAST_WORKING_MODEL_KEY);
    }
  } catch (_) {}
}

function scoreGoogleModelPriority(id) {
  // ACCURACY FIRST: Move ALL flash-lite / -lite models to absolute bottom (999)
  if (/lite/i.test(id)) return 999;
  if (id === HYDROGEN_MODEL) return 10;
  if (id === "gemini-3.6-flash") return 12;
  if (id === "gemini-3.5-flash") return 14;
  if (id === "gemini-3.8-flash") return 16;
  if (/^gemini-4.*pro/i.test(id)) return 18;
  if (/^gemini-(3|4).*pro/i.test(id)) return 20;
  if (/^gemini-(3|4).*flash$/i.test(id)) return 22;
  return 60;
}

export async function discoverLiveGoogleModels(apiKey, forceRefresh = false) {
  const dead = getDead404Models();
  if (!forceRefresh) {
    try {
      const cached = JSON.parse(localStorage.getItem(GOOGLE_MODELS_CACHE_KEY) || "null");
      if (cached && Date.now() - cached.ts < 6 * 60 * 60 * 1000 && Array.isArray(cached.models) && cached.models.length > 0) {
        const filtered = cached.models.filter((m) => !dead.has(m));
        if (filtered.length > 0) return orderGoogleModelsWithWinner(filtered);
      }
    } catch (_) {}
  }

  try {
    const res = await fetchWithTimeout(
      `https://generativelanguage.googleapis.com/v1beta/models?key=${encodeURIComponent(apiKey)}`,
      { method: "GET" },
      6000
    );
    if (res.ok) {
      const data = await res.json();
      const discovered = (data.models || [])
        .filter((m) => {
          const methods = m.supportedGenerationMethods || [];
          if (!methods.includes("generateContent")) return false;
          const id = String(m.name || "").replace(/^models\//, "");
          if (dead.has(id)) return false;
          if (/embedding|imagen|veo|tts|audio|whisper|aqa|learnlm|robotics|computer-use|thinking/i.test(id)) return false;
          return /^gemini-(3|4)/i.test(id) && (/flash|pro|hydrogen/i.test(id));
        })
        .map((m) => String(m.name || "").replace(/^models\//, ""));

      if (discovered.length > 0) {
        discovered.sort((a, b) => scoreGoogleModelPriority(a) - scoreGoogleModelPriority(b));
        localStorage.setItem(GOOGLE_MODELS_CACHE_KEY, JSON.stringify({ ts: Date.now(), models: discovered }));
        appendDiagLog(`🔍 Live Google models (${discovered.length}): ${discovered.slice(0, 6).join(", ")}`);
        return orderGoogleModelsWithWinner(discovered);
      }
    }
  } catch (err) {
    appendDiagLog(`⚠️ Google /models list skipped (${err.message}) — using fallback list`);
  }

  const base = FALLBACK_GOOGLE_MODELS.filter((m) => !dead.has(m));
  return orderGoogleModelsWithWinner(base.length > 0 ? base : FALLBACK_GOOGLE_MODELS);
}

function orderGoogleModelsWithWinner(models) {
  const lastGood = getLastWorkingGoogleModel();
  if (lastGood && models.includes(lastGood)) {
    return [lastGood, ...models.filter((m) => m !== lastGood)];
  }
  return models;
}

function scoreOpenRouterFreeModel(id) {
  let base = 24;
  const m = String(id).match(/(?:^|[^0-9])(\d{1,3})b(?:[^a-z0-9]|$)/i);
  if (m) {
    const b = Number(m[1]);
    if (b >= 70) base = 10;
    else if (b >= 30) base = 14;
    else if (b >= 20) base = 18;
    else if (b >= 12) base = 24;
    else if (b >= 7) base = 34;
    else base = 55;
  }
  if (/vl|vision|qwen|internvl|kimi/i.test(id)) {
    base -= 4;
  }
  return base;
}

export async function discoverBackupVisionCandidates({ openrouterKey = "" } = {}, forceRefresh = false) {
  if (!openrouterKey) return [];
  const dead = getDead404Models();
  let discovered = null;

  if (!forceRefresh) {
    try {
      const cached = JSON.parse(localStorage.getItem(OPENROUTER_MODELS_CACHE_KEY) || "null");
      if (cached && Date.now() - cached.ts < 60 * 60 * 1000 && Array.isArray(cached.models) && cached.models.length > 0) {
        const alive = cached.models.filter((m) => !dead.has(m));
        if (alive.length > 0) discovered = alive;
      }
    } catch (_) {}
  }

  if (!discovered) {
    try {
      const res = await fetchWithTimeout(
        "https://openrouter.ai/api/v1/models?input_modalities=image",
        { headers: { Authorization: `Bearer ${openrouterKey}` } },
        6000
      );
      if (res.ok) {
        const data = await res.json();
        const nonReasoning = [];
        const reasoningFallback = [];

        for (const m of data.data || []) {
          const id = String(m?.id || "");
          if (!id || id === "openrouter/free" || dead.has(id)) continue;
          const inMods = m?.architecture?.input_modalities || [];
          const modStr = String(m?.architecture?.modality || "");
          const hasImage =
            (Array.isArray(inMods) && inMods.includes("image")) || /image/i.test(modStr);
          if (!hasImage) continue;
          const pPrice = String(m?.pricing?.prompt ?? "1");
          const cPrice = String(m?.pricing?.completion ?? "1");
          const isZero =
            (pPrice === "0" || Number(pPrice) === 0) && (cPrice === "0" || Number(cPrice) === 0);
          if (!id.endsWith(":free") || !isZero) continue;

          if (/reasoning|thinking|-r1\b|-qwq\b/i.test(id)) {
            reasoningFallback.push(id);
          } else {
            nonReasoning.push(id);
          }
        }

        const freeVision = [
          ...new Set(nonReasoning.length > 0 ? nonReasoning : reasoningFallback)
        ];

        if (freeVision.length > 0) {
          freeVision.sort((a, b) => scoreOpenRouterFreeModel(a) - scoreOpenRouterFreeModel(b));
          localStorage.setItem(OPENROUTER_MODELS_CACHE_KEY, JSON.stringify({ ts: Date.now(), models: freeVision }));
          discovered = freeVision;
        }
      }
    } catch (err) {
      appendDiagLog(`⚠️ OpenRouter /models lookup skipped (${err.message}) — using openrouter/free`);
    }
  }

  const finalIds = Array.isArray(discovered) && discovered.length > 0
    ? discovered.slice(0, 9)
    : ["openrouter/free"];
  appendDiagLog(`🔍 OpenRouter non-reasoning vision pool (${finalIds.length}): ${finalIds.join(", ")}`);

  const chunks = [];
  for (let i = 0; i < finalIds.length; i += 3) {
    chunks.push(finalIds.slice(i, i + 3));
  }

  return chunks.map((chunk) => ({
    provider: "OpenRouter",
    endpoint: "https://openrouter.ai/api/v1/chat/completions",
    apiKey: openrouterKey,
    modelId: chunk[0],
    modelsFallback: chunk
  }));
}

function extractJsonObject(rawText) {
  const cleaned = String(rawText || "")
    .trim()
    .replace(/^```(?:json)?\s*/i, "")
    .replace(/\s*```$/i, "")
    .trim();
  try {
    return JSON.parse(cleaned);
  } catch (_) {
    const firstBrace = cleaned.indexOf("{");
    const lastBrace = cleaned.lastIndexOf("}");
    if (firstBrace !== -1 && lastBrace > firstBrace) {
      return JSON.parse(cleaned.slice(firstBrace, lastBrace + 1));
    }
    throw new Error("Model did not return valid JSON.");
  }
}

async function fetchWithTimeout(url, options, timeoutMs = 42000, onTick = null, externalSignal = null) {
  const controller = new AbortController();
  const start = Date.now();
  const onExtAbort = () => controller.abort();
  if (externalSignal) {
    if (externalSignal.aborted) controller.abort();
    else externalSignal.addEventListener("abort", onExtAbort, { once: true });
  }
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  const ticker = onTick
    ? setInterval(() => {
        const elapsed = Math.round((Date.now() - start) / 1000);
        onTick(elapsed);
      }, 1000)
    : null;

  try {
    return await fetch(url, { ...options, signal: controller.signal });
  } catch (err) {
    if (externalSignal?.aborted) {
      throw new Error("Cancelled (another model in same phase finished)");
    }
    if (err.name === "AbortError") {
      throw new Error(`Timed out after ${Math.round(timeoutMs / 1000)}s`);
    }
    throw err;
  } finally {
    clearTimeout(timer);
    if (ticker) clearInterval(ticker);
    if (externalSignal) externalSignal.removeEventListener("abort", onExtAbort);
  }
}

function buildGooglePayloadForModel(modelName, compressed) {
  return {
    systemInstruction: {
      parts: [{ text: buildExtractionSystemPrompt() }]
    },
    contents: [
      {
        role: "user",
        parts: [
          {
            inlineData: {
              mimeType: compressed.mimeType,
              data: compressed.base64Data
            }
          },
          {
            text: "Extract all Shift4 / SkyTab POS tickets in this photo into the strict JSON format."
          }
        ]
      }
    ],
    generationConfig: {
      temperature: 0,
      responseMimeType: "application/json"
    }
  };
}

async function runSingleGoogleCandidate(modelName, compressed, apiKey, onProgress, raceSignal) {
  const endpoint = `https://generativelanguage.googleapis.com/v1beta/models/${encodeURIComponent(modelName)}:generateContent?key=${encodeURIComponent(apiKey)}`;
  const payload = buildGooglePayloadForModel(modelName, compressed);
  const timeoutMs = 42000;

  for (let attempt = 1; attempt <= 2; attempt++) {
    if (raceSignal?.aborted) throw new Error("Cancelled");
    const mStart = Date.now();
    appendDiagLog(`🚀 Launching Google ${modelName}${attempt > 1 ? " (retry)" : ""}...`);
    onProgress(`⚡ Scanning with ${modelName}...`);

    let res;
    try {
      res = await fetchWithTimeout(
        endpoint,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload)
        },
        timeoutMs,
        (sec) => {
          if (!raceSignal?.aborted) onProgress(`⚡ Scanning (${modelName} • ${sec}s)...`);
        },
        raceSignal
      );
    } catch (err) {
      if (raceSignal?.aborted) throw err;
      const elapsed = Date.now() - mStart;
      appendDiagLog(`⏱️ Google ${modelName} network/timeout in ${elapsed}ms: ${err.message}`);
      if (attempt === 1 && /failed to fetch|network/i.test(err.message)) {
        await waitForNetworkRecoveryIfNeeded();
        continue;
      }
      recordFailedGoogleModel(modelName);
      throw new Error(`(${modelName}): ${err.message}`);
    }

    if (res.ok) {
      const data = await res.json();
      const text = data?.candidates?.[0]?.content?.parts?.[0]?.text || "{}";
      const parsed = extractJsonObject(text);
      const tickets = Array.isArray(parsed.tickets) ? parsed.tickets : [parsed];
      recordWorkingGoogleModel(modelName);
      appendDiagLog(`✅ Google ${modelName} WON in ${Date.now() - mStart}ms (${tickets.length} ticket(s))`);
      return { tickets, modelName };
    }

    const elapsed = Date.now() - mStart;
    const errText = await res.text();
    if (res.status === 404) {
      markModelDead404(modelName);
      recordFailedGoogleModel(modelName);
      appendDiagLog(`🚫 Google ${modelName} HTTP 404 — permanently blacklisted`);
      throw new Error(`(${modelName} • 404)`);
    }
    if (res.status === 503 && attempt === 1 && elapsed < 4000 && !raceSignal?.aborted) {
      appendDiagLog(`⚠️ Google ${modelName} HTTP 503 in ${elapsed}ms — quick retry...`);
      await new Promise((r) => setTimeout(r, 1200));
      continue;
    }
    recordFailedGoogleModel(modelName);
    appendDiagLog(`❌ Google ${modelName} HTTP ${res.status} in ${elapsed}ms: ${errText.slice(0, 120)}`);
    throw new Error(`(${modelName} • HTTP ${res.status})`);
  }
  throw new Error(`(${modelName}): exhausted`);
}

async function runSingleOpenAiVisionCandidate(cand, compressed, onProgress, raceSignal, customPrompt = null) {
  const chunk = Array.isArray(cand.modelsFallback) && cand.modelsFallback.length > 0 ? cand.modelsFallback : [cand.modelId];
  const shortParts = chunk.map((m) => (m === "openrouter/free" ? "openrouter/free" : m.split("/").pop()));
  const shortName = `${cand.provider} [${shortParts.join(" → ")}]`;
  const mStart = Date.now();
  appendDiagLog(`🚀 Launching ${shortName}...`);
  onProgress(`⚡ Scanning with ${shortName}...`);

  const promptText =
    customPrompt ||
    `${buildExtractionSystemPrompt()}\n\nExtract all Shift4 / SkyTab POS tickets in this photo into strict JSON with top-level key 'tickets'. Output raw JSON only.`;

  const payload = {
    model: chunk[0],
    ...(chunk.length > 1 ? { models: chunk } : {}),
    temperature: 0,
    max_tokens: 2200,
    reasoning: { exclude: true },
    messages: [
      {
        role: "user",
        content: [
          {
            type: "text",
            text: promptText
          },
          {
            type: "image_url",
            image_url: { url: `data:${compressed.mimeType};base64,${compressed.base64Data}` }
          }
        ]
      }
    ]
  };

  const res = await fetchWithTimeout(
    cand.endpoint,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${cand.apiKey}`
      },
      body: JSON.stringify(payload)
    },
    28000,
    (sec) => {
      if (!raceSignal?.aborted) onProgress(`⚡ Scanning (${shortName} • ${sec}s)...`);
    },
    raceSignal
  );

  if (res.ok) {
    const data = await res.json();
    if (data?.error) {
      const upMsg = data.error?.message || JSON.stringify(data.error);
      appendDiagLog(`❌ ${shortName} upstream error in ${Date.now() - mStart}ms: ${String(upMsg).slice(0, 120)}`);
      throw new Error(`(${shortName}: ${String(upMsg).slice(0, 80)})`);
    }
    const content = data?.choices?.[0]?.message?.content || "{}";
    const parsed = extractJsonObject(content);
    const tickets = Array.isArray(parsed.tickets) ? parsed.tickets : [parsed];
    const resolvedName = data?.model ? `${cand.provider} ${data.model}` : shortName;
    appendDiagLog(`✅ ${resolvedName} WON in ${Date.now() - mStart}ms (${tickets.length} ticket(s))`);
    return { tickets, parsed, modelName: resolvedName };
  }

  const errText = await res.text();
  const isDataPolicy404 = res.status === 404 && /data policy/i.test(errText);
  if (chunk.length === 1 && !isDataPolicy404 && (res.status === 404 || (res.status === 400 && /invalid_model/i.test(errText)))) {
    markModelDead404(cand.modelId);
    appendDiagLog(`🚫 ${shortName} HTTP ${res.status} (retired/invalid model) — permanently blacklisted`);
  } else {
    const policyHint = isDataPolicy404 ? " [Enable free endpoints at openrouter.ai/settings/privacy]" : "";
    appendDiagLog(`❌ ${shortName} HTTP ${res.status} in ${Date.now() - mStart}ms: ${errText.slice(0, 120)}${policyHint}`);
  }
  throw new Error(`(${shortName} • HTTP ${res.status})`);
}

/**
 * Staggered Racer Within a Single Phase:
 * Launches Candidate #1 immediately. Every 8.0s (OR immediately if an active candidate fails fast),
 * launches the next candidate in the SAME phase while keeping slower ones alive up to 42s.
 */
async function raceVisionCandidates(candidates, onProgress, staggerMs = 8000) {
  const raceController = new AbortController();
  let settled = false;
  let nextIdx = 0;
  let inFlight = 0;
  const errors = [];

  return new Promise((resolve, reject) => {
    let staggerTimer = null;

    const launchNext = () => {
      if (settled || nextIdx >= candidates.length) {
        if (!settled && inFlight === 0) {
          reject(new Error(errors.join(" → ") || "All vision models in phase failed."));
        }
        return;
      }

      const fn = candidates[nextIdx++];
      inFlight++;

      if (nextIdx < candidates.length) {
        clearTimeout(staggerTimer);
        staggerTimer = setTimeout(() => {
          if (!settled) launchNext();
        }, staggerMs);
      }

      fn(raceController.signal)
        .then((res) => {
          if (settled) return;
          settled = true;
          clearTimeout(staggerTimer);
          raceController.abort();
          resolve(res);
        })
        .catch((err) => {
          inFlight--;
          if (settled) return;
          errors.push(err.message || String(err));
          clearTimeout(staggerTimer);
          if (nextIdx < candidates.length) {
            launchNext();
          } else if (inFlight === 0) {
            reject(new Error(errors.join(" → ")));
          }
        });
    };

    launchNext();
  });
}

/**
 * Strict Sequential Phase Runner:
 * Never launches the next phase until EVERY in-flight request in the current phase has failed (inFlight === 0).
 */
async function runPhasedVisionCandidates(phases, onProgress) {
  const nonEmpty = phases.filter((p) => Array.isArray(p.runners) && p.runners.length > 0);
  if (nonEmpty.length === 0) {
    throw new Error("No live Vision models discovered for the selected provider mode.");
  }

  const phaseErrors = [];
  for (const phase of nonEmpty) {
    try {
      return await raceVisionCandidates(phase.runners, onProgress, phase.staggerMs ?? 8000);
    } catch (err) {
      appendDiagLog(`⚠️ Phase [${phase.name}] exhausted: ${err.message}`);
      phaseErrors.push(`${phase.name}: ${err.message}`);
    }
  }
  throw new Error(phaseErrors.join(" | "));
}

async function callServerOcrProxy(mode, compressed, serverPin, providerMode = "google_only", onProgress = () => {}) {
  const pin = String(serverPin || "").trim();
  if (!pin) return null;

  const normalizedMode = normalizeProviderMode(providerMode);
  const modeLabel =
    normalizedMode === "backup_only_test"
      ? "Backup Test (OpenRouter Free)"
      : normalizedMode === "google_then_backup"
      ? "Google Gemini Primary → OpenRouter Backup"
      : "Google Gemini Only";

  const t0 = Date.now();
  appendDiagLog(`🌐 Sending photo to Server Fiber Proxy (ocr-proxy.php, mode=${mode}, providerMode=${normalizedMode})...`);
  onProgress(`🌐 Scanning on Server Fiber (${modeLabel})...`);

  let res;
  try {
    res = await fetchWithTimeout(
      "./ocr-proxy.php",
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          pin,
          mode,
          providerMode: normalizedMode,
          base64Data: compressed.base64Data,
          mimeType: compressed.mimeType
        })
      },
      75000,
      (sec) => onProgress(`🌐 Server Fiber OCR (${modeLabel} • ${sec}s)...`)
    );
  } catch (err) {
    appendDiagLog(`⚠️ Server Proxy unreachable in ${Date.now() - t0}ms (${err.message}) — checking phone fallback`);
    return { ok: false, error: err.message, unavailable: true };
  }

  const rawText = await res.text();
  // Detect local Python http.server returning raw PHP source code or 404/501
  if (rawText.trimStart().startsWith("<?php") || res.status === 404 || res.status === 405 || res.status === 501) {
    appendDiagLog("ℹ️ Local static dev server detected (PHP not active) — falling back to direct browser OCR.");
    return { ok: false, error: "PHP not active on local static server", unavailable: true };
  }

  let data = null;
  try {
    data = JSON.parse(rawText);
  } catch (_) {
    appendDiagLog(`⚠️ Server Proxy returned non-JSON (HTTP ${res.status})`);
    return { ok: false, error: `Server proxy HTTP ${res.status}` };
  }

  if (Array.isArray(data?.trace)) {
    for (const line of data.trace) {
      appendDiagLog(`[Server] ${line}`);
    }
  }

  if (res.ok && data?.ok) {
    appendDiagLog(`✅ Server Proxy finished in ${Date.now() - t0}ms via ${data.modelName}`);
    return data;
  }

  const errMsg = data?.error || `Server proxy HTTP ${res.status}`;
  appendDiagLog(`❌ Server Proxy error: ${errMsg}`);
  return { ok: false, code: data?.code, error: errMsg };
}

function buildPhasesForProviderMode(providerMode, nonLiteGoogleRunners, liteEmergencyRunners, backupRunners) {
  if (providerMode === "backup_only_test") {
    return [{ name: "Backup Test Only", runners: backupRunners, staggerMs: 8000 }];
  }
  if (providerMode === "google_then_backup") {
    return [
      { name: "Google Primary", runners: nonLiteGoogleRunners, staggerMs: 8000 },
      { name: "Sequential Backup", runners: backupRunners, staggerMs: 8000 },
      { name: "Google Lite Emergency", runners: liteEmergencyRunners, staggerMs: 8000 }
    ];
  }
  // Default: google_only (Zero backup providers permitted)
  return [
    { name: "Google Full", runners: nonLiteGoogleRunners, staggerMs: 8000 },
    { name: "Google Lite Emergency", runners: liteEmergencyRunners, staggerMs: 8000 }
  ];
}

function hasDirectKeysForMode(providerMode, geminiKey, openrouterKey) {
  if (providerMode === "google_only") return Boolean(geminiKey);
  if (providerMode === "backup_only_test") return Boolean(openrouterKey);
  return Boolean(geminiKey || openrouterKey);
}

function canFallbackAfterProxyFailure(proxyRes) {
  if (!proxyRes) return true;
  if (proxyRes.unavailable) return true;
  return ["SECRETS_NOT_CONFIGURED", "NO_GOOGLE_KEY_ON_SERVER", "NO_BACKUP_KEY_ON_SERVER"].includes(proxyRes.code);
}

export async function extractTicketsFromPhoto(file, settings, mapRules, onProgress = () => {}) {
  return withScreenWakeLock(async () => {
    const t0 = Date.now();
    onProgress("📸 Compressing ticket photo...");
    const compressed = await compressTicketPhoto(file);
    const sizeKb = Math.round((compressed.base64Data.length * 3) / 4 / 1024);
    const compMs = Date.now() - t0;
    appendDiagLog(`📸 Ticket photo compressed: ${compressed.width}×${compressed.height} (${sizeKb} KB) in ${compMs}ms`);
    onProgress(`📸 Photo compressed (${compressed.width}×${compressed.height}, ${sizeKb} KB). Starting OCR...`);

    const serverPin = String(settings.serverPin || "").trim();
    const providerMode = normalizeProviderMode(settings.visionProvider);
    const { geminiKey, openrouterKey } = resolveApiKeys(settings);

    // 1. Try Server Fiber Proxy FIRST whenever Driver Server PIN is set!
    let proxyError = null;
    if (serverPin) {
      const proxyRes = await callServerOcrProxy("tickets", compressed, serverPin, providerMode, onProgress);
      if (proxyRes?.ok && Array.isArray(proxyRes.tickets) && proxyRes.tickets.length > 0) {
        const verifiedProxyTickets = proxyRes.tickets
          .map((raw, idx) => {
            const t = normalizeAndVerifyTicket(raw, mapRules, compressed.previewUrl, idx);
            if (!t) return null;
            t.parsedByModel = proxyRes.modelName;
            t.failoverNotice = null;
            return t;
          })
          .filter(Boolean);

        if (verifiedProxyTickets.length === 0) {
          throw new Error("Vision extraction returned only empty/unreadable ticket objects. Please re-snap clearly.");
        }
        onProgress(`✅ Parsed ${verifiedProxyTickets.length} ticket(s) using ${proxyRes.modelName}!`);
        return verifiedProxyTickets;
      }
      proxyError = proxyRes?.error || null;
      if (!canFallbackAfterProxyFailure(proxyRes) || !hasDirectKeysForMode(providerMode, geminiKey, openrouterKey)) {
        throw new Error(
          proxyError || `Server OCR Proxy failed (${providerMode}) and no matching fallback API key is saved on this phone.`
        );
      }
    }

    // 2. Browser-Direct Phased Execution (Honors exact 3-way providerMode)
    appendDiagLog(
      `🔑 Direct OCR | Mode=${providerMode} | Google=${geminiKey ? `${geminiKey.slice(0, 6)}...` : "none"} | OpenRouter=${openrouterKey ? `${openrouterKey.slice(0, 8)}...` : "none"}`
    );

    if (!hasDirectKeysForMode(providerMode, geminiKey, openrouterKey)) {
      appendDiagLog(`❌ Missing required key(s) for mode=${providerMode}.`);
      if (providerMode === "backup_only_test") {
        throw new Error("Backup Test Mode requires an OpenRouter API key (sk-or-...) in .ocr-secrets.json or ⚙️ Settings.");
      }
      throw new Error("Open ⚙️ Settings and enter either your 6-digit Driver Server PIN or a Google Gemini API key.");
    }

    const needGoogle = providerMode !== "backup_only_test" && Boolean(geminiKey);
    const needBackup = providerMode !== "google_only" && Boolean(openrouterKey);

    const [googleModels, backupCands] = await Promise.all([
      needGoogle ? discoverLiveGoogleModels(geminiKey) : Promise.resolve([]),
      needBackup ? discoverBackupVisionCandidates({ openrouterKey }) : Promise.resolve([])
    ]);

    const nonLiteGoogleModels = googleModels.filter((m) => !/lite/i.test(m));
    const liteGoogleModels = googleModels.filter((m) => /lite/i.test(m));

    const nonLiteGoogleRunners = nonLiteGoogleModels.slice(0, 4).map(
      (m) => (sig) => runSingleGoogleCandidate(m, compressed, geminiKey, onProgress, sig)
    );
    const liteEmergencyRunners = liteGoogleModels.slice(0, 1).map(
      (m) => (sig) => runSingleGoogleCandidate(m, compressed, geminiKey, onProgress, sig)
    );
    const backupRunners = backupCands.slice(0, 4).map(
      (c) => (sig) => runSingleOpenAiVisionCandidate(c, compressed, onProgress, sig)
    );

    const phases = buildPhasesForProviderMode(providerMode, nonLiteGoogleRunners, liteEmergencyRunners, backupRunners);

    let res;
    try {
      res = await runPhasedVisionCandidates(phases, onProgress);
    } catch (err) {
      appendDiagLog(`❌ Scan failed after ${Date.now() - t0}ms: ${err.message}`);
      throw new Error(`Vision scan failed: ${err.message}`);
    }

    const rawTickets = res.tickets;
    const winningModel = res.modelName;
    if (!rawTickets || rawTickets.length === 0) {
      appendDiagLog(`❌ Empty ticket list after ${Date.now() - t0}ms`);
      throw new Error("Vision extraction returned no tickets.");
    }

    const verifiedTickets = rawTickets
      .map((raw, idx) => {
        const t = normalizeAndVerifyTicket(raw, mapRules, compressed.previewUrl, idx);
        if (!t) return null;
        t.parsedByModel = winningModel;
        t.failoverNotice = null;
        return t;
      })
      .filter(Boolean);

    if (verifiedTickets.length === 0) {
      appendDiagLog(`❌ All extracted objects were empty/phantom after ${Date.now() - t0}ms`);
      throw new Error("Vision extraction returned no valid tickets. Please re-snap clearly.");
    }

    appendDiagLog(`✅ Scan complete: ${verifiedTickets.length} valid ticket(s) via ${winningModel} in ${Date.now() - t0}ms total`);
    onProgress(`✅ Parsed ${verifiedTickets.length} ticket(s) using ${winningModel}!`);

    return verifiedTickets;
  });
}

export async function extractOdometerFromPhoto(file, settings, onProgress = () => {}) {
  return withScreenWakeLock(async () => {
    onProgress("📸 Compressing odometer photo...");
    const img = await loadImageFromFile(file);
    const compressed = renderImageToJpeg(img, 1000, 0.8);
    const thumb = renderImageToJpeg(img, 420, 0.6);
    const timestamp = new Date().toISOString();
    const serverPin = String(settings.serverPin || "").trim();
    const providerMode = normalizeProviderMode(settings.visionProvider);
    const { geminiKey, openrouterKey } = resolveApiKeys(settings);

    const odoPrompt =
      'Read the main vehicle total odometer mileage number from this dashboard photo (ignore trip meter A/B, clock, temperature, and MPH/RPM). Return ONLY valid JSON like {"odometer": 142510} or {"odometer": null} if unreadable.';

    if (serverPin) {
      const proxyRes = await callServerOcrProxy("odometer", compressed, serverPin, providerMode, onProgress);
      if (proxyRes?.ok) {
        const num = Number(String(proxyRes.odometer ?? "").replace(/[^0-9.]/g, ""));
        if (num > 0) {
          return { previewUrl: thumb.previewUrl, timestamp, odometerReading: num, modelName: proxyRes.modelName };
        }
      }
      if (!canFallbackAfterProxyFailure(proxyRes)) {
        return { previewUrl: thumb.previewUrl, timestamp, odometerReading: null, modelName: "manual" };
      }
    }

    if (!hasDirectKeysForMode(providerMode, geminiKey, openrouterKey)) {
      return { previewUrl: thumb.previewUrl, timestamp, odometerReading: null, modelName: "manual" };
    }

    if (providerMode !== "backup_only_test" && geminiKey) {
      const allG = await discoverLiveGoogleModels(geminiKey);
      const nonLite = allG.filter((m) => !/lite/i.test(m)).slice(0, 3);
      const lite = allG.filter((m) => /lite/i.test(m)).slice(0, 1);
      const modelsToTry = providerMode === "google_only" ? [...nonLite, ...lite] : nonLite;
      const payload = {
        contents: [
          {
            role: "user",
            parts: [
              { inlineData: { mimeType: compressed.mimeType, data: compressed.base64Data } },
              { text: odoPrompt }
            ]
          }
        ],
        generationConfig: {
          temperature: 0,
          responseMimeType: "application/json"
        }
      };

      for (const modelName of modelsToTry) {
        const endpoint = `https://generativelanguage.googleapis.com/v1beta/models/${encodeURIComponent(modelName)}:generateContent?key=${encodeURIComponent(geminiKey)}`;
        try {
          onProgress(`⚡ Reading odometer with ${modelName}...`);
          const res = await fetchWithTimeout(
            endpoint,
            {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify(payload)
            },
            18000
          );
          if (res.ok) {
            const data = await res.json();
            const text = data?.candidates?.[0]?.content?.parts?.[0]?.text || "{}";
            const parsed = extractJsonObject(text);
            const num = Number(String(parsed.odometer ?? "").replace(/[^0-9.]/g, ""));
            recordWorkingGoogleModel(modelName);
            if (num > 0) {
              return { previewUrl: thumb.previewUrl, timestamp, odometerReading: num, modelName };
            }
            break;
          }
          if (res.status === 404) markModelDead404(modelName);
          recordFailedGoogleModel(modelName);
        } catch (_) {
          recordFailedGoogleModel(modelName);
        }
      }
    }

    if (providerMode !== "google_only" && openrouterKey) {
      const backupCands = await discoverBackupVisionCandidates({ openrouterKey });
      for (const cand of backupCands.slice(0, 2)) {
        try {
          const res = await runSingleOpenAiVisionCandidate(cand, compressed, onProgress, null, odoPrompt);
          const num = Number(String(res.parsed?.odometer ?? "").replace(/[^0-9.]/g, ""));
          if (num > 0) {
            return { previewUrl: thumb.previewUrl, timestamp, odometerReading: num, modelName: res.modelName };
          }
        } catch (_) {}
      }
    }

    return { previewUrl: thumb.previewUrl, timestamp, odometerReading: null, modelName: "manual" };
  });
}

export async function testVisionConnections(settings, onProgress = () => {}) {
  const serverPin = String(settings.serverPin || "").trim();
  const providerMode = normalizeProviderMode(settings.visionProvider);
  const { geminiKey, openrouterKey } = resolveApiKeys(settings);
  appendDiagLog(`🧪 Running live Vision self-test (mode=${providerMode})...`);
  onProgress(`🧪 Testing live models (${providerMode})...`);

  // Build synthetic receipt image in memory with dynamic timestamp-seeded order # (>= 2000)
  const dynOrder = 2000 + (Date.now() % 899);
  const canvas = document.createElement("canvas");
  canvas.width = 320;
  canvas.height = 180;
  const ctx = canvas.getContext("2d");
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(0, 0, 320, 180);
  ctx.fillStyle = "#000000";
  ctx.font = "bold 16px monospace";
  ctx.fillText(`Order #${dynOrder} Delivery`, 14, 34);
  ctx.fillText("Test Customer 406-555-0199", 14, 62);
  ctx.fillText("608 S Front St", 14, 90);
  ctx.fillText("Conrad, MT 59425", 14, 116);
  ctx.fillText("1x Lg Regular Cheese", 14, 144);
  ctx.fillText("Delivery $3.00 Paid Online", 14, 168);
  const dataUrl = canvas.toDataURL("image/jpeg", 0.8);
  const compressed = { base64Data: dataUrl.split(",")[1], mimeType: "image/jpeg" };

  if (serverPin) {
    const tProxy = Date.now();
    const proxyRes = await callServerOcrProxy("tickets", compressed, serverPin, providerMode, onProgress);
    if (proxyRes?.ok) {
      const ms = Date.now() - tProxy;
      appendDiagLog(`✅ SERVER PROXY SELF-TEST PASSED in ${ms}ms via ${proxyRes.modelName}!`);
      return { winningModel: proxyRes.modelName, elapsedMs: ms, googleCount: 1, backupCount: 1 };
    }
    if (!canFallbackAfterProxyFailure(proxyRes) || !hasDirectKeysForMode(providerMode, geminiKey, openrouterKey)) {
      throw new Error(proxyRes?.error || `Server Proxy test failed (${providerMode}).`);
    }
  }

  const needGoogle = providerMode !== "backup_only_test" && Boolean(geminiKey);
  const needBackup = providerMode !== "google_only" && Boolean(openrouterKey);

  const gModels = needGoogle ? await discoverLiveGoogleModels(geminiKey, true) : [];
  const allBackups = needBackup ? await discoverBackupVisionCandidates({ openrouterKey }, true) : [];

  const nonLiteRunners = gModels
    .filter((m) => !/lite/i.test(m))
    .slice(0, 4)
    .map((m) => (sig) => runSingleGoogleCandidate(m, compressed, geminiKey, onProgress, sig));
  const liteRunners = gModels
    .filter((m) => /lite/i.test(m))
    .slice(0, 1)
    .map((m) => (sig) => runSingleGoogleCandidate(m, compressed, geminiKey, onProgress, sig));
  const backupRunners = allBackups
    .slice(0, 4)
    .map((c) => (sig) => runSingleOpenAiVisionCandidate(c, compressed, onProgress, sig));

  const phases = buildPhasesForProviderMode(providerMode, nonLiteRunners, liteRunners, backupRunners);

  const t0 = Date.now();
  const res = await runPhasedVisionCandidates(phases, onProgress);
  const ms = Date.now() - t0;
  appendDiagLog(`✅ SELF-TEST PASSED in ${ms}ms via ${res.modelName}! Ready for shift.`);
  return { winningModel: res.modelName, elapsedMs: ms, googleCount: gModels.length, backupCount: allBackups.length };
}

export function isValidShift4OrderNumber(orderNum) {
  const clean = String(orderNum || "").replace(/^#/, "").trim();
  return /^\d{4,}$/.test(clean) && Number(clean) >= 2000;
}

function hasValidStreetString(str) {
  const s = String(str || "").trim();
  if (s.replace(/[^a-z0-9]/gi, "").length < 3) return false;
  return !/^(unknown(\s+street)?|none|n\/?a|null|undefined|see\s+ticket|-+)$/i.test(s);
}

export function isPhantomTicket(ticket) {
  if (!ticket || typeof ticket !== "object") return true;
  if (!ticket.isDelivery) {
    return (!ticket.orderNumber || ticket.orderNumber === "UNREAD") && !ticket.ignoredBanner;
  }
  const hasValidAddr = hasValidStreetString(ticket.address?.rawStreet);
  const totalItems =
    Number(ticket.orderSummary?.pizzaCount || 0) + Number(ticket.orderSummary?.otherItemCount || 0);
  return !hasValidAddr && totalItems === 0;
}

/**
 * Deterministic Post-OCR Verifier & Local Knowledge Enricher.
 * Guarantees that every rule in Part 1, Part 2, and Part 3 is enforced consistently,
 * and filters out empty/phantom hallucinated ticket objects (missing both valid address and items).
 */
export function normalizeAndVerifyTicket(raw, mapRules, previewUrl = null, batchIndex = 0) {
  if (!raw || typeof raw !== "object") {
    return null;
  }

  const nowIso = new Date().toISOString();
  const dynamicSeed = `${Date.now()}_${batchIndex}`;
  const orderNumber = String(raw.orderNumber || "").replace(/^#/, "").trim() || "UNREAD";
  const validOrderNum = isValidShift4OrderNumber(orderNumber);

  const validRawPizzas = (Array.isArray(raw.pizzas) ? raw.pizzas : []).filter((p) => {
    if (!p || typeof p !== "object") return false;
    if (p.qty !== undefined && Number(p.qty) <= 0) return false;
    const nm = String(p.name || "").trim();
    return nm.length > 0 && !/^(none|n\/?a|null|undefined)$/i.test(nm);
  });

  const validRawOtherItems = (Array.isArray(raw.otherItems) ? raw.otherItems : []).filter((it) => {
    if (!it || typeof it !== "object") return false;
    if (it.qty !== undefined && Number(it.qty) <= 0) return false;
    const nm = String(it.name || "").trim();
    return nm.length > 0 && !/^(none|n\/?a|null|undefined)$/i.test(nm);
  });

  const hasValidItems = validRawPizzas.length > 0 || validRawOtherItems.length > 0;
  const rawStreetCandidate = String(raw.streetAddress || raw.address?.rawStreet || "").trim();
  const hasValidAddr = hasValidStreetString(rawStreetCandidate);

  const deliverySurcharge = Number(raw.deliverySurcharge ?? raw.surcharge ?? 0);
  const explicitDelivery = Boolean(raw.isDelivery) || deliverySurcharge >= 3.0;

  // STRICT RULE 1: Non-Delivery Filter (ignore completely empty {} phantom objects)
  if (!explicitDelivery) {
    const rawName = String(raw.customerName || "").trim();
    const hasPickupSignal =
      orderNumber !== "UNREAD" ||
      (rawName !== "" && !/^valued customer$/i.test(rawName)) ||
      hasValidItems ||
      Boolean(String(raw.ignoredOutput || "").trim());
    if (!hasPickupSignal) {
      appendDiagLog("⚠️ Filtered empty non-delivery phantom object");
      return null;
    }
    return {
      id: `tkt_${dynamicSeed}`,
      orderNumber,
      isDelivery: false,
      ignoredBanner: `Order #${orderNumber} - PICKUP / IN-HOUSE (Ignore)`
    };
  }

  // SANITY GUARD: Reject phantom hallucinated delivery objects missing BOTH valid address and items
  if (!hasValidAddr && !hasValidItems) {
    appendDiagLog(`⚠️ Filtered phantom delivery ticket (#${orderNumber}) — missing both valid address and items`);
    return null;
  }

  const streetRaw = hasValidAddr ? rawStreetCandidate : "Unknown Street";
  const normalizedStreetKey = streetRaw.toUpperCase().replace(/[.,#]/g, "").replace(/\s+/g, " ").trim();

  // Match against local-map-rules.json
  const matchedRule = findMatchingAddressRule(normalizedStreetKey, raw.customerName || "", mapRules);

  // Rule #3: Special Delivery Instructions between street line and "Conrad, MT"
  const specialInstructions =
    raw.specialDeliveryInstructions &&
    String(raw.specialDeliveryInstructions).trim() !== "" &&
    String(raw.specialDeliveryInstructions).trim().toLowerCase() !== "none"
      ? String(raw.specialDeliveryInstructions).trim()
      : "None";

  // Part 2 Rule: Never snap to an alley or rear parking lot UNLESS Rule #3 contains "alley" or "back"
  const allowAlleyAccess = ALLEY_KEYWORD_REGEX.test(specialInstructions);

  // Payment & Total Due formatting
  const isPaidOnline =
    raw.paymentType === "PAID_ONLINE" ||
    /st-online|paid online|online/i.test(String(raw.paymentMethod || raw.paymentType || ""));
  const totalDue = isPaidOnline ? 0.0 : Number(raw.totalDue ?? 0);
  const onlineTip = Number(raw.onlineTip ?? 0);

  const paymentBanner = isPaidOnline
    ? `CC (Paid Online) — $0.00 Due`
    : `COLLECT PAYMENT (Cash or In-Person CC) — $${totalDue.toFixed(2)} Due`;

  // Order Summary & Deterministic Alert Scanner
  const pizzas = validRawPizzas;
  const otherItems = validRawOtherItems;
  const pizzaTotalCount = pizzas.reduce((sum, p) => sum + Number(p.qty || 1), 0);
  const otherTotalCount = otherItems.reduce((sum, item) => sum + Number(item.qty || 1), 0);

  const specialAlerts = buildSpecialAlerts(pizzas, otherItems, raw.rawAlertLines || [], matchedRule);
  if (!validOrderNum) {
    specialAlerts.unshift({
      category: "SOUP_SALAD_DRINK",
      isOrderNumWarning: true,
      bannerText: `INVALID ORDER # (#${orderNumber}) — Expected #2000+. Ticket clipped on board? Re-snap or tap ✏️ Edit!`
    });
  }

  // Fee & Distance Check:
  // Actual delivery fee ($3.00 standard up to $10.00+)
  const actualFee = deliverySurcharge >= 3.0 ? deliverySurcharge : 3.0;
  const extraFeeOverStandard = Math.max(0, Number((actualFee - 3.0).toFixed(2)));
  const isExtendedZone = Boolean(matchedRule?.isExtendedDistance);
  // Capture cases where we SHOULD charge more (extended distance) but surcharge was NOT over $3.00
  const underchargedDistanceFlag = isExtendedZone && actualFee <= 3.0;

  // Resolve Navigation Coordinates (Custom Override Pin vs Front Street Curb vs Alley Allowed)
  const routing = resolveTicketCoordinates(streetRaw, matchedRule, allowAlleyAccess, mapRules);

  const rawPhoneCandidate =
    raw.customerPhone ||
    raw.phone ||
    raw.phoneNumber ||
    raw.customerPhoneNumber ||
    "";
  const fallbackPhoneMatch = !rawPhoneCandidate
    ? `${raw.specialDeliveryInstructions || ""} ${raw.streetAddress || ""}`.match(/(?:\+?1[-.\s]?)?(?:\(?\d{3}\)?[-.\s]?)?\d{3}[-.\s]?\d{4}/)
    : null;
  const resolvedPhone = String(rawPhoneCandidate || fallbackPhoneMatch?.[0] || "").trim();

  return {
    id: `tkt_${dynamicSeed}`,
    orderNumber,
    createdAt: nowIso,
    previewUrl,
    isDelivery: true,
    ignoredBanner: null,
    customerName: (raw.customerName || "Valued Customer").trim(),
    customerPhone: resolvedPhone,
    address: {
      rawStreet: streetRaw,
      normalizedKey: matchedRule ? matchedRule.normalizedKey : normalizedStreetKey,
      city: mapRules?.defaultCity || "Conrad",
      state: mapRules?.defaultState || "MT",
      zip: mapRules?.defaultZip || "59425",
      fullFormatted: `${streetRaw}, ${mapRules?.defaultCity || "Conrad"}, ${mapRules?.defaultState || "MT"} ${mapRules?.defaultZip || "59425"}`
    },
    specialInstructions,
    allowAlleyAccess,
    routing,
    payment: {
      status: isPaidOnline ? "PAID_ONLINE" : "COLLECT",
      amountDue: totalDue,
      onlineTip,
      displayBanner: paymentBanner
    },
    deliveryFee: {
      chargedAmount: actualFee,
      standardBase: 3.0,
      extraOverStandard: extraFeeOverStandard,
      isExtendedZone,
      recommendedFee: matchedRule?.recommendedFee || 3.0,
      underchargedWarning: underchargedDistanceFlag
    },
    orderSummary: {
      pizzaCount: pizzaTotalCount,
      pizzas: pizzas.map((p) => ({
        qty: Number(p.qty || 1),
        name: p.name || "Pizza",
        size: p.size || "Lg",
        crust: p.crust || "Regular",
        optionsLines: Array.isArray(p.optionsLines) ? p.optionsLines : []
      })),
      otherItemCount: otherTotalCount,
      otherItems: otherItems.map((it) => ({
        qty: Number(it.qty || 1),
        name: it.name || "Item",
        modifierLines: Array.isArray(it.modifierLines) ? it.modifierLines : []
      }))
    },
    specialAlerts,
    status: "On Order",
    selectedForRun: false,
    runId: null,
    smsPreDepartureSent: false,
    metrics: {
      mileageMiles: null,
      driveTimeMinutes: null,
      startDeliveryAt: null,
      endDeliveryAt: null,
      deliveredAt: null
    },
    postRushReview: {
      flagged: false,
      orderNumber,
      note: ""
    },
    financials: {
      driverDeliveryFeeEarned: actualFee,
      cashCollected: 0,
      onlineTip,
      cashTip: 0
    }
  };
}

export function applyMapRulesToTicket(ticket, mapRules) {
  if (!ticket || !mapRules) return ticket;
  const streetRaw = (ticket.address?.rawStreet || "").trim();
  const normalizedStreetKey = streetRaw.toUpperCase().replace(/[.,#]/g, "").replace(/\s+/g, " ").trim();
  const matchedRule = findMatchingAddressRule(normalizedStreetKey, ticket.customerName || "", mapRules);
  const allowAlleyAccess = Boolean(ticket.allowAlleyAccess) || ALLEY_KEYWORD_REGEX.test(ticket.specialInstructions || "");
  const routing = resolveTicketCoordinates(streetRaw, matchedRule, allowAlleyAccess, mapRules);

  ticket.routing = {
    ...(ticket.routing || {}),
    ...routing
  };
  if (ticket.address) {
    ticket.address.normalizedKey = matchedRule ? matchedRule.normalizedKey : normalizedStreetKey;
  }
  if (ticket.deliveryFee) {
    ticket.deliveryFee.isExtendedZone = Boolean(matchedRule?.isExtendedDistance);
    ticket.deliveryFee.recommendedFee = matchedRule?.recommendedFee || 3.0;
    if (ticket.deliveryFee.isExtendedZone && Number(ticket.deliveryFee.chargedAmount || 3) <= 3.0) {
      ticket.deliveryFee.underchargedWarning = true;
    }
  }
  ticket.specialAlerts = (ticket.specialAlerts || []).filter((al) => al.category !== "BUILDING_RULE");
  if (matchedRule?.driverNotes?.permanentAlert) {
    ticket.specialAlerts.push({
      category: "BUILDING_RULE",
      bannerText: matchedRule.driverNotes.permanentAlert
    });
  }
  return ticket;
}

function findMatchingAddressRule(normalizedStreetKey, customerName, mapRules) {
  const rules = mapRules?.addressRules || [];
  const upperCustomer = (customerName || "").toUpperCase();
  for (const rule of rules) {
    if (rule.normalizedKey === normalizedStreetKey) return rule;
    if (Array.isArray(rule.matchPatterns)) {
      for (const pat of rule.matchPatterns) {
        const upPat = pat.toUpperCase();
        if (normalizedStreetKey.includes(upPat) || upperCustomer.includes(upPat)) {
          return rule;
        }
      }
    }
  }
  return null;
}

export function buildSpecialAlerts(pizzas, otherItems, rawAlertLines, matchedRule) {
  const alerts = [];
  const seen = new Set();

  // Normalizes "DON'T FORGET: 1x CUP OF SOUP" and "DON'T FORGET: CUP OF SOUP" to the same dedupe key
  const normalizeAlertKey = (category, text) => {
    const core = String(text || "")
      .toUpperCase()
      .replace(/^DON'T FORGET:\s*/i, "")
      .replace(/^\d+\s*X?\s+/i, "")
      .replace(/[^A-Z0-9]/g, "");
    return `${category}::${core}`;
  };

  const pushUnique = (category, bannerText) => {
    const key = normalizeAlertKey(category, bannerText);
    if (!seen.has(key)) {
      seen.add(key);
      alerts.push({ category, bannerText });
    }
  };

  // 1. Check Pizzas for "Pizza Options:", "!", "*", or a misplaced salad/soup/drink
  for (const p of pizzas) {
    const pName = String(p.name || "").trim();
    if (SOUP_SALAD_DRINK_REGEX.test(pName)) {
      pushUnique("SOUP_SALAD_DRINK", `DON'T FORGET: ${p.qty || 1}x ${pName.toUpperCase()}`);
    }
    for (const opt of p.optionsLines || []) {
      const trimmed = String(opt).trim();
      if (!trimmed) continue;
      if (/pizza options/i.test(trimmed) || trimmed.includes("!")) {
        pushUnique("PIZZA_OPTION", trimmed.startsWith("Pizza Options") ? trimmed : `Pizza Options: ${trimmed}`);
      } else if (trimmed.startsWith("*")) {
        pushUnique("ASTERISK_NOTE", trimmed);
      } else if (SOUP_SALAD_DRINK_REGEX.test(trimmed)) {
        pushUnique("SOUP_SALAD_DRINK", `DON'T FORGET: ${trimmed.toUpperCase()}`);
      }
    }
  }

  // 2. Check Other Items for Salads, Soups ("Cup Of Soup"), Drinks, or "*" modifiers.
  // Aggregate quantities across multiple lines of the same item (e.g. two separate "1x Cup Of Soup" lines -> "2x CUP OF SOUP").
  const aggregatedFoodAlerts = new Map();
  for (const item of otherItems) {
    const name = String(item.name || "").trim();
    const qty = Number(item.qty || 1);
    const parentMatchedFoodAlert = SOUP_SALAD_DRINK_REGEX.test(name);
    if (parentMatchedFoodAlert) {
      const coreKey = name.toUpperCase().replace(/[^A-Z0-9]/g, "");
      const existing = aggregatedFoodAlerts.get(coreKey) || { qty: 0, label: name.toUpperCase(), mods: [] };
      existing.qty += qty;
      for (const mod of item.modifierLines || []) {
        const tm = String(mod || "").trim();
        if (tm && !tm.startsWith("*") && !tm.includes("!") && !existing.mods.includes(tm)) {
          existing.mods.push(tm);
        }
      }
      aggregatedFoodAlerts.set(coreKey, existing);
    }
    for (const mod of item.modifierLines || []) {
      const trimmed = String(mod).trim();
      if (!trimmed) continue;
      if (trimmed.startsWith("*")) {
        pushUnique("ASTERISK_NOTE", trimmed);
      } else if (trimmed.includes("!")) {
        pushUnique("PIZZA_OPTION", trimmed);
      } else if (!parentMatchedFoodAlert && SOUP_SALAD_DRINK_REGEX.test(trimmed)) {
        const label = `${name.toUpperCase()} (${trimmed.toUpperCase()})`;
        const coreKey = label.replace(/[^A-Z0-9]/g, "");
        const existing = aggregatedFoodAlerts.get(coreKey) || { qty: 0, label, mods: [] };
        existing.qty += qty;
        aggregatedFoodAlerts.set(coreKey, existing);
      }
    }
  }

  for (const entry of aggregatedFoodAlerts.values()) {
    const modSuffix = entry.mods.length > 0 ? ` (${entry.mods.join(", ")})` : "";
    const banner = `DON'T FORGET: ${entry.qty}x ${entry.label}${modSuffix}`;
    // Register both the bare item key and the full banner key so rawAlertLines won't duplicate it
    seen.add(normalizeAlertKey("SOUP_SALAD_DRINK", entry.label));
    pushUnique("SOUP_SALAD_DRINK", banner);
  }

  // 3. Scan rawAlertLines for handwritten/dual-address warnings, "*", "!", or Soup/Salad/Drink
  for (const line of rawAlertLines) {
    const trimmed = String(line || "").trim();
    if (!trimmed) continue;
    if (/handwritten|two addresses/i.test(trimmed)) {
      pushUnique("SOUP_SALAD_DRINK", trimmed);
    } else if (trimmed.startsWith("*")) {
      pushUnique("ASTERISK_NOTE", trimmed);
    } else if (/pizza options/i.test(trimmed) || trimmed.includes("!")) {
      pushUnique("PIZZA_OPTION", trimmed);
    } else if (SOUP_SALAD_DRINK_REGEX.test(trimmed)) {
      pushUnique("SOUP_SALAD_DRINK", `DON'T FORGET: ${trimmed.toUpperCase()}`);
    }
  }

  // 4. Attach Building Pre-Departure Alert if applicable
  if (matchedRule?.driverNotes?.permanentAlert) {
    pushUnique("BUILDING_RULE", matchedRule.driverNotes.permanentAlert);
  }

  return alerts;
}

function resolveTicketCoordinates(streetRaw, matchedRule, allowAlleyAccess, mapRules) {
  if (matchedRule) {
    const geo = matchedRule.geofence || {};
    const destPin =
      geo.snapPolicy === "CUSTOM_PIN" && geo.customOverridePin
        ? geo.customOverridePin
        : geo.frontCurbPin || null;

    return {
      ruleMatched: matchedRule.displayName,
      trackSide: matchedRule.trackSide || "SHOP_SIDE",
      snapMode: allowAlleyAccess ? "ALLEY_EXPLICITLY_REQUESTED" : geo.snapPolicy || "FRONT_CURB_CENTERLINE",
      destinationPin: destPin,
      approachWaypoint: geo.approachWaypoint || null,
      requireSmsBeforeStart: Boolean(matchedRule.preDepartureRule?.requireSmsBeforeStart),
      smsButtonLabel: matchedRule.preDepartureRule?.buttonLabel || null,
      smsTemplate: matchedRule.preDepartureRule?.smsTemplate || null,
      driverNotes: matchedRule.driverNotes || null,
      tipHistory: matchedRule.tipHistory || null
    };
  }

  // Default Conrad front-street curb geocoding heuristic (no alley snapping unless Rule #3 says alley/back)
  // Note: Hwy 91 is Main St on SHOP_SIDE — never mark Hwy 91 as across tracks!
  const isWestOfTracks = /\b(bench|west|w\s+|RR|rural)\b/i.test(streetRaw);
  const isApartment = /\b(apt|apartment|unit)\b/i.test(streetRaw);
  return {
    ruleMatched: null,
    trackSide: isWestOfTracks ? "ACROSS_TRACKS" : "SHOP_SIDE",
    snapMode: allowAlleyAccess ? "ALLEY_EXPLICITLY_REQUESTED" : "FRONT_CURB_CENTERLINE (No Alley)",
    destinationPin: null,
    approachWaypoint: null,
    requireSmsBeforeStart: isApartment,
    smsButtonLabel: isApartment ? "📱 Text Customer Before Leaving Shop (Apartment)" : null,
    smsTemplate: isApartment
      ? "Hi! This is your Coach's Pizza driver. I'm heading out from the shop now and will arrive at your apartment in about 5-7 minutes!"
      : null,
    driverNotes: null,
    tipHistory: null
  };
}

/**
 * Generates a realistic multi-ticket Shift4 / SkyTab test batch seeded dynamically from Date.now()
 * (Never uses static 0101 / trivial IDs).
 */
export function generateDynamicShiftBatch(mapRules) {
  const seedBase = Number(String(Date.now()).slice(-3));
  const rawBatch = [
    {
      // Ticket 1: Tamarack Apartments, Paid Online with generous pre-tip, Cup of Soup + Pie Cut!!! + * Salt The Fries :)
      orderNumber: String(seedBase + 11),
      isDelivery: true,
      customerName: " Sarah Jenkins",
      customerPhone: "406-278-5512",
      streetAddress: "600 S Main St (Tamarack Apartments)",
      specialDeliveryInstructions: "Apt 204 - call or text on way",
      deliverySurcharge: 3.00,
      paymentType: "PAID_ONLINE",
      paymentMethod: "Credit - st-online",
      totalDue: 0.00,
      onlineTip: 6.50,
      pizzas: [
        {
          qty: 1,
          name: "Coach's Special",
          size: "Lg",
          crust: "Double Crust",
          optionsLines: ["Pizza Options: Pie Cut!!!"]
        }
      ],
      otherItems: [
        { qty: 1, name: "Cup Of Soup", modifierLines: [] },
        { qty: 1, name: "Seasoned Fries", modifierLines: ["* Salt The Fries :)"] }
      ],
      rawAlertLines: ["Pizza Options: Pie Cut!!!", "* Salt The Fries :)", "Cup Of Soup"]
    },
    {
      // Ticket 2: The Lodge (Custom GPS Entry Pin Override + Unpaid Cash/CC Collect + 2-Liter Pepsi + Garden Salad)
      orderNumber: String(seedBase + 14),
      isDelivery: true,
      customerName: "Walt Miller",
      customerPhone: "406-278-9940",
      streetAddress: "310 S Virginia St - The Lodge",
      specialDeliveryInstructions: "None",
      deliverySurcharge: 3.00,
      paymentType: "COLLECT",
      totalDue: 34.50,
      onlineTip: 0,
      pizzas: [
        {
          qty: 1,
          name: "Pepperoni & Mushroom",
          size: "Med",
          crust: "Regular",
          optionsLines: []
        },
        {
          qty: 1,
          name: "Canadian Bacon",
          size: "Sm",
          crust: "Thin",
          optionsLines: ["* Well Done Crust!"]
        }
      ],
      otherItems: [
        { qty: 1, name: "Garden Salad", modifierLines: ["* Extra Ranch on side"] },
        { qty: 1, name: "2-Liter Pepsi", modifierLines: [] }
      ],
      rawAlertLines: ["* Well Done Crust!", "* Extra Ranch on side", "Garden Salad", "2-Liter Pepsi"]
    },
    {
      // Ticket 3: Extended Distance Across Tracks where surcharge was NOT over $3.00 (Should trigger Post-Rush Review prompt)
      orderNumber: String(seedBase + 18),
      isDelivery: true,
      customerName: "Dave Larson",
      customerPhone: "406-278-3319",
      streetAddress: "1480 W Bench Rd",
      specialDeliveryInstructions: "Park by red shop in the back alley",
      deliverySurcharge: 3.00,
      paymentType: "PAID_ONLINE",
      paymentMethod: "Credit - st-online",
      totalDue: 0.00,
      onlineTip: 5.00,
      pizzas: [
        {
          qty: 2,
          name: "Meat Lovers",
          size: "Lg",
          crust: "Double Crust",
          optionsLines: []
        }
      ],
      otherItems: [],
      rawAlertLines: []
    },
    {
      // Ticket 4: Non-Delivery Pickup Ticket (Must be filtered out strictly as PICKUP / IN-HOUSE (Ignore))
      orderNumber: String(seedBase + 19),
      isDelivery: false,
      deliverySurcharge: 0.00,
      customerName: "Walk-In Pickup"
    }
  ];

  return rawBatch.map((raw, idx) => normalizeAndVerifyTicket(raw, mapRules, null, idx)).filter(Boolean);
}
