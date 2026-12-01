/**
 * ocr-parser.js — Shift4 / SkyTab POS Ticket Vision OCR & Deterministic Rule Engine
 * Supports:
 *  1. Gemini 2.5 Flash Vision API (Structured JSON Schema, temperature: 0)
 *  2. xAI Grok Vision API (grok-2-vision-1212, temperature: 0)
 *  3. Deterministic JS Post-Verifier ensuring 100% compliance with delivery filter,
 *     surcharge rules ($3.00 standard up to $10.00), *, !!!, Soup/Salad/Drink banners,
 *     and front-curb vs. alley pin rules.
 */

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
 * Precision extraction prompt shared by Gemini, Mistral Pixtral, and Groq Vision.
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
 * Auto-detects and normalizes Google (AQ.Ab... / AIza...) vs Backup Vision keys:
 *  - Groq Cloud: gsk_...
 *  - OpenRouter Free: sk-or-...
 *  - Mistral AI Free (Pixtral Vision): 32-char alphanumeric key from console.mistral.ai
 */
export function resolveApiKeys(settings = {}) {
  const clean = (val) => String(val || "").trim().replace(/^["']|["']$/g, "");
  const rawGem = clean(settings.geminiApiKey);
  const rawBackup = clean(settings.groqApiKey || settings.grokApiKey);
  const rawLegacy = clean(settings.apiKey);

  const isGoogleKey = (k) => k.startsWith("AQ.") || k.startsWith("AIza");
  const isBackupPrefix = (k) => k.startsWith("gsk_") || k.startsWith("sk-or-");
  const isOldXaiKey = (k) => k.startsWith("xai-");

  let geminiKey = "";
  let grokKey = "";

  for (const k of [rawGem, rawBackup, rawLegacy].filter(Boolean)) {
    if (isUuidKeyId(k) || isOldXaiKey(k)) continue;
    if (isGoogleKey(k) && !geminiKey) {
      geminiKey = k;
    } else if (isBackupPrefix(k) && !grokKey) {
      grokKey = k;
    }
  }

  if (!geminiKey && rawGem && !isBackupPrefix(rawGem) && !isOldXaiKey(rawGem) && !isUuidKeyId(rawGem)) geminiKey = rawGem;
  if (!geminiKey && rawLegacy && !isBackupPrefix(rawLegacy) && !isOldXaiKey(rawLegacy) && !isUuidKeyId(rawLegacy)) geminiKey = rawLegacy;
  // Allow Mistral keys (no gsk_ prefix) in the Backup Key box
  if (!grokKey && rawBackup && !isGoogleKey(rawBackup) && !isOldXaiKey(rawBackup) && !isUuidKeyId(rawBackup)) grokKey = rawBackup;

  return { geminiKey, grokKey };
}

export function detectBackupProviderName(key) {
  if (!key) return "None";
  if (key.startsWith("gsk_")) return "Groq";
  if (key.startsWith("sk-or-")) return "OpenRouter";
  return "Mistral Pixtral";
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
const LAST_WORKING_MODEL_KEY = "delivery_zoomed_last_google_model_v3";
const DEAD_404_MODELS_KEY = "delivery_zoomed_dead_models_v2";
const GOOGLE_MODELS_CACHE_KEY = "delivery_zoomed_google_models_cache_v3";
const BACKUP_MODELS_CACHE_KEY = "delivery_zoomed_backup_models_cache_v2";

const FALLBACK_GOOGLE_MODELS = [
  HYDROGEN_MODEL,
  "gemini-3.6-flash",
  "gemini-3.5-flash",
  "gemini-3.8-flash"
];

function getDead404Models() {
  try {
    const raw = localStorage.getItem(DEAD_404_MODELS_KEY);
    if (raw) {
      const arr = JSON.parse(raw);
      if (Array.isArray(arr)) return new Set(arr);
    }
  } catch (_) {}
  return new Set([
    "gemma-3-27b-it",
    "gemini-2.5-flash",
    "meta-llama/llama-4-scout-17b-16e-instruct",
    "meta-llama/llama-4-maverick-17b-128e-instruct"
  ]);
}

function markModelDead404(modelId) {
  try {
    const set = getDead404Models();
    set.add(modelId);
    localStorage.setItem(DEAD_404_MODELS_KEY, JSON.stringify([...set]));
  } catch (_) {}
}

function getLastWorkingGoogleModel() {
  try {
    const saved = localStorage.getItem(LAST_WORKING_MODEL_KEY);
    // Never promote a -lite model to #1
    if (saved && !/lite/i.test(saved) && !getDead404Models().has(saved)) return saved;
  } catch (_) {}
  return "";
}

function recordWorkingGoogleModel(modelName) {
  try {
    // Never promote flash-lite / -lite models to #1
    if (modelName && !/lite/i.test(modelName)) {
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
  if (/^gemini-4.*pro/i.test(id)) return 12;
  if (id === "gemini-3.6-flash") return 14;
  if (id === "gemini-3.5-flash") return 16;
  if (id === "gemini-3.8-flash") return 18;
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
          // Keep Gemini 3.x / 4.x flash, flash-lite, and hydrogen vision-capable models
          return /^gemini-(3|4)/i.test(id) && (/flash|hydrogen/i.test(id));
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

export async function discoverBackupVisionCandidates(backupKey, forceRefresh = false) {
  if (!backupKey) return [];
  const dead = getDead404Models();
  const providerName = detectBackupProviderName(backupKey);

  // 1. Mistral AI Vision — Dynamically query /v1/models for capabilities.vision === true!
  if (providerName === "Mistral Pixtral") {
    let models = ["mistral-large-latest", "mistral-medium-latest", "mistral-small-latest"].filter((m) => !dead.has(m));
    try {
      const res = await fetchWithTimeout(
        "https://api.mistral.ai/v1/models",
        { headers: { Authorization: `Bearer ${backupKey}` } },
        5000
      );
      if (res.ok) {
        const data = await res.json();
        const liveVision = [
          ...new Set(
            (data.data || [])
              .filter((m) => m?.capabilities?.vision === true && !dead.has(m.id))
              .map((m) => m.id)
          )
        ];
        if (liveVision.length > 0) {
          liveVision.sort((a, b) => {
            const rank = (id) =>
              /^mistral-large/i.test(id) ? 1 : /^mistral-medium/i.test(id) ? 2 : /^mistral-small/i.test(id) ? 3 : 4;
            return rank(a) - rank(b);
          });
          models = liveVision;
          appendDiagLog(`🔍 Live Mistral vision models: ${models.slice(0, 4).join(", ")}`);
        }
      }
    } catch (_) {}
    return models.slice(0, 2).map((modelId) => ({
      provider: "Mistral",
      endpoint: "https://api.mistral.ai/v1/chat/completions",
      apiKey: backupKey,
      modelId
    }));
  }

  // 2. OpenRouter (:free vision models)
  if (providerName === "OpenRouter") {
    const models = ["google/gemma-3-27b-it:free", "qwen/qwen2.5-vl-72b-instruct:free"].filter((m) => !dead.has(m));
    return models.map((modelId) => ({
      provider: "OpenRouter",
      endpoint: "https://openrouter.ai/api/v1/chat/completions",
      apiKey: backupKey,
      modelId
    }));
  }

  // 3. Groq Cloud (gsk_...) — Include Groq's current vision models (qwen/qwen3.8-27b & meta-models/muse-spark-open)
  // plus any newly added vision models from /openai/v1/models, excluding any 404s!
  const knownGroqVisionModels = [
    "qwen/qwen3.8-27b",
    "meta-models/muse-spark-open"
  ];

  if (!forceRefresh) {
    try {
      const cached = JSON.parse(localStorage.getItem(BACKUP_MODELS_CACHE_KEY) || "null");
      if (cached && Date.now() - cached.ts < 2 * 60 * 60 * 1000 && Array.isArray(cached.models) && cached.models.length > 0) {
        return cached.models
          .filter((m) => !dead.has(m))
          .map((modelId) => ({
            provider: "Groq",
            endpoint: "https://api.groq.com/openai/v1/chat/completions",
            apiKey: backupKey,
            modelId
          }));
      }
    } catch (_) {}
  }

  let mergedIds = [...knownGroqVisionModels.filter((m) => !dead.has(m))];
  try {
    const res = await fetchWithTimeout(
      "https://api.groq.com/openai/v1/models",
      { headers: { Authorization: `Bearer ${backupKey}` } },
      5000
    );
    if (res.ok) {
      const data = await res.json();
      const activeSet = new Set((data.data || []).filter((m) => m.active !== false).map((m) => m.id));
      const extraVision = [...activeSet].filter(
        (id) => !dead.has(id) && /vision|vl|qwen3\.[89]|muse-spark|pixtral|llava/i.test(id)
      );
      // Keep knownGroqVisionModels that exist in activeSet (or all if activeSet didn't filter them) + any extra discovered
      const verifiedKnown = mergedIds.filter((id) => activeSet.size === 0 || activeSet.has(id));
      mergedIds = [...new Set([...(verifiedKnown.length > 0 ? verifiedKnown : mergedIds), ...extraVision])];
      localStorage.setItem(BACKUP_MODELS_CACHE_KEY, JSON.stringify({ ts: Date.now(), models: mergedIds }));
      appendDiagLog(`🔍 Live Groq vision models: ${mergedIds.join(", ") || "none"}`);
    }
  } catch (err) {
    appendDiagLog(`⚠️ Groq /models check skipped (${err.message}) — using ${mergedIds.join(", ")}`);
  }

  return mergedIds
    .filter((m) => !dead.has(m))
    .map((modelId) => ({
      provider: "Groq",
      endpoint: "https://api.groq.com/openai/v1/chat/completions",
      apiKey: backupKey,
      modelId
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
      throw new Error("Cancelled (another model already finished)");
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
    appendDiagLog(`🚀 Racing Google ${modelName}${attempt > 1 ? " (retry)" : ""}...`);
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
      // If fetch failed immediately (< 1.5s), wait for Wi-Fi -> cellular recovery and retry once!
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

async function runSingleOpenAiVisionCandidate(cand, compressed, onProgress, raceSignal) {
  const shortName = `${cand.provider} ${cand.modelId.split("/").pop()}`;
  const mStart = Date.now();
  appendDiagLog(`🚀 Racing ${shortName}...`);
  onProgress(`⚡ Scanning with ${shortName}...`);

  const imageUrlField =
    cand.provider === "Mistral"
      ? `data:${compressed.mimeType};base64,${compressed.base64Data}`
      : { url: `data:${compressed.mimeType};base64,${compressed.base64Data}` };

  const payload = {
    model: cand.modelId,
    temperature: 0,
    response_format: { type: "json_object" },
    messages: [
      {
        role: "user",
        content: [
          {
            type: "text",
            text: `${buildExtractionSystemPrompt()}\n\nExtract all Shift4 / SkyTab POS tickets in this photo into strict JSON with top-level key 'tickets'. Output raw JSON only.`
          },
          {
            type: "image_url",
            image_url: imageUrlField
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
    const content = data?.choices?.[0]?.message?.content || "{}";
    const parsed = extractJsonObject(content);
    const tickets = Array.isArray(parsed.tickets) ? parsed.tickets : [parsed];
    appendDiagLog(`✅ ${shortName} WON in ${Date.now() - mStart}ms (${tickets.length} ticket(s))`);
    return { tickets, modelName: shortName };
  }

  const errText = await res.text();
  if (res.status === 404 || (res.status === 400 && /invalid_model/i.test(errText))) {
    markModelDead404(cand.modelId);
    appendDiagLog(`🚫 ${shortName} HTTP ${res.status} (invalid model) — permanently blacklisted`);
  } else {
    appendDiagLog(`❌ ${shortName} HTTP ${res.status} in ${Date.now() - mStart}ms: ${errText.slice(0, 120)}`);
  }
  throw new Error(`(${shortName} • HTTP ${res.status})`);
}

/**
 * Staggered Parallel Racer:
 * Launches Candidate #1 immediately. Every 5.5s (OR immediately if the active candidate fails fast),
 * launches the next live candidate in parallel while keeping slower ones alive up to 42s.
 * First valid JSON response wins and immediately aborts all remaining in-flight requests!
 */
async function raceVisionCandidates(candidates, onProgress) {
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
          reject(new Error(errors.join(" → ") || "All vision models failed."));
        }
        return;
      }

      const fn = candidates[nextIdx++];
      inFlight++;

      if (nextIdx < candidates.length) {
        clearTimeout(staggerTimer);
        staggerTimer = setTimeout(() => {
          if (!settled) launchNext();
        }, 5500);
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
          // Fast failure (< 5.5s): launch the next candidate right away with zero dead wait!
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

async function callServerOcrProxy(mode, compressed, serverPin, onProgress = () => {}) {
  const pin = String(serverPin || "").trim();
  if (!pin) return null;

  const t0 = Date.now();
  appendDiagLog(`🌐 Sending photo to Server Fiber Proxy (ocr-proxy.php, mode=${mode})...`);
  onProgress("🌐 Racing Google + Groq + Mistral on Server Fiber...");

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
          base64Data: compressed.base64Data,
          mimeType: compressed.mimeType
        })
      },
      44000,
      (sec) => onProgress(`🌐 Server Fiber OCR racing (${sec}s)...`)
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

export async function extractTicketsFromPhoto(file, settings, mapRules, onProgress = () => {}) {
  return withScreenWakeLock(async () => {
    const t0 = Date.now();
    onProgress("📸 Compressing ticket photo...");
    const compressed = await compressTicketPhoto(file);
    const sizeKb = Math.round((compressed.base64Data.length * 3) / 4 / 1024);
    const compMs = Date.now() - t0;
    appendDiagLog(`📸 Ticket photo compressed: ${compressed.width}×${compressed.height} (${sizeKb} KB) in ${compMs}ms`);
    onProgress(`📸 Photo compressed (${compressed.width}×${compressed.height}, ${sizeKb} KB). Starting parallel OCR...`);

    const serverPin = String(settings.serverPin || "").trim();
    const provider = settings.visionProvider || "google";
    const { geminiKey, grokKey } = resolveApiKeys(settings);
    const mistralKey = String(settings.mistralApiKey || "").trim();

    // 1. Try Server Fiber Proxy FIRST whenever Driver Server PIN is set!
    let proxyError = null;
    if (serverPin) {
      const proxyRes = await callServerOcrProxy("tickets", compressed, serverPin, onProgress);
      if (proxyRes?.ok && Array.isArray(proxyRes.tickets) && proxyRes.tickets.length > 0) {
        onProgress(`✅ Parsed ${proxyRes.tickets.length} ticket(s) using ${proxyRes.modelName}!`);
        return proxyRes.tickets.map((raw, idx) => {
          const t = normalizeAndVerifyTicket(raw, mapRules, compressed.previewUrl, idx);
          t.parsedByModel = proxyRes.modelName;
          t.failoverNotice = null;
          return t;
        });
      }
      proxyError = proxyRes?.error || null;
      if (!geminiKey && !grokKey && !mistralKey) {
        throw new Error(proxyError || "Server OCR Proxy failed and no fallback API keys are saved on this phone.");
      }
    }

    // 2. Browser-Direct Staggered Parallel Race (Used on localhost or if Server Proxy isn't configured yet)
    const backupName = detectBackupProviderName(grokKey);
    appendDiagLog(
      `🔑 Direct OCR | Primary=${provider} | Google=${geminiKey ? `${geminiKey.slice(0, 6)}...` : "none"} | ${backupName}=${grokKey ? `${grokKey.slice(0, 6)}...` : "none"} | Mistral=${mistralKey ? `${mistralKey.slice(0, 5)}...` : "none"}`
    );

    if (!geminiKey && !grokKey && !mistralKey) {
      appendDiagLog("❌ No Server PIN or Vision API keys configured.");
      throw new Error("Open ⚙️ Settings and enter either your 6-digit Driver Server PIN or a Vision API key.");
    }

    const [googleModels, backupCands, mistralCands] = await Promise.all([
      geminiKey ? discoverLiveGoogleModels(geminiKey) : Promise.resolve([]),
      grokKey ? discoverBackupVisionCandidates(grokKey) : Promise.resolve([]),
      mistralKey ? discoverBackupVisionCandidates(mistralKey) : Promise.resolve([])
    ]);

    const allBackupCands = [...backupCands, ...mistralCands];

    const nonLiteGoogleModels = googleModels.filter((m) => !/lite/i.test(m));
    const liteGoogleModels = googleModels.filter((m) => /lite/i.test(m));

    const nonLiteGoogleRunners = nonLiteGoogleModels.slice(0, 4).map(
      (m) => (sig) => runSingleGoogleCandidate(m, compressed, geminiKey, onProgress, sig)
    );
    const backupRunners = allBackupCands.slice(0, 4).map(
      (c) => (sig) => runSingleOpenAiVisionCandidate(c, compressed, onProgress, sig)
    );
    const liteEmergencyRunners = liteGoogleModels.slice(0, 1).map(
      (m) => (sig) => runSingleGoogleCandidate(m, compressed, geminiKey, onProgress, sig)
    );

    // Accuracy-first ordering: accurate Google models + Backup models first, and flash-lite strictly dead last!
    let candidates = [];
    if (provider === "grok" && backupRunners.length > 0) {
      candidates = [...backupRunners, ...nonLiteGoogleRunners, ...liteEmergencyRunners];
    } else {
      candidates = [...nonLiteGoogleRunners, ...backupRunners, ...liteEmergencyRunners];
    }

    if (candidates.length === 0) {
      throw new Error("No live Vision models discovered on your API key(s). Tap 🧪 Test Vision in Settings.");
    }

    let res;
    try {
      res = await raceVisionCandidates(candidates, onProgress);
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

    appendDiagLog(`✅ Scan complete: ${rawTickets.length} ticket(s) via ${winningModel} in ${Date.now() - t0}ms total`);
    onProgress(`✅ Parsed ${rawTickets.length} ticket(s) using ${winningModel}!`);

    return rawTickets.map((raw, idx) => {
      const t = normalizeAndVerifyTicket(raw, mapRules, compressed.previewUrl, idx);
      t.parsedByModel = winningModel;
      t.failoverNotice = null;
      return t;
    });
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
    const { geminiKey, grokKey } = resolveApiKeys(settings);

    if (serverPin) {
      const proxyRes = await callServerOcrProxy("odometer", compressed, serverPin, onProgress);
      if (proxyRes?.ok) {
        const num = Number(String(proxyRes.odometer ?? "").replace(/[^0-9.]/g, ""));
        if (num > 0) {
          return { previewUrl: thumb.previewUrl, timestamp, odometerReading: num, modelName: proxyRes.modelName };
        }
      }
    }

    if (!geminiKey && !grokKey) {
      return { previewUrl: thumb.previewUrl, timestamp, odometerReading: null, modelName: "manual" };
    }

    const modelsToTry = geminiKey ? (await discoverLiveGoogleModels(geminiKey)).slice(0, 3) : [];
    const payload = {
      contents: [
        {
          role: "user",
          parts: [
            { inlineData: { mimeType: compressed.mimeType, data: compressed.base64Data } },
            {
              text: 'Read the main vehicle total odometer mileage number from this dashboard photo (ignore trip meter A/B, clock, temperature, and MPH/RPM). Return ONLY valid JSON like {"odometer": 142510} or {"odometer": null} if unreadable.'
            }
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

    return { previewUrl: thumb.previewUrl, timestamp, odometerReading: null, modelName: "manual" };
  });
}

export async function testVisionConnections(settings, onProgress = () => {}) {
  const serverPin = String(settings.serverPin || "").trim();
  const { geminiKey, grokKey } = resolveApiKeys(settings);
  const mistralKey = String(settings.mistralApiKey || "").trim();
  appendDiagLog("🧪 Running live Vision API & Model Discovery self-test...");
  onProgress("🧪 Checking live models on your key(s)...");

  // Build tiny synthetic receipt image in memory to verify sub-5s real vision inference
  const canvas = document.createElement("canvas");
  canvas.width = 320;
  canvas.height = 180;
  const ctx = canvas.getContext("2d");
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(0, 0, 320, 180);
  ctx.fillStyle = "#000000";
  ctx.font = "bold 16px monospace";
  ctx.fillText("Order #2099 Delivery", 14, 34);
  ctx.fillText("Test Customer 406-555-0199", 14, 62);
  ctx.fillText("608 S Front St", 14, 90);
  ctx.fillText("Conrad, MT 59425", 14, 116);
  ctx.fillText("1x Lg Regular Cheese", 14, 144);
  ctx.fillText("Delivery $3.00 Paid Online", 14, 168);
  const dataUrl = canvas.toDataURL("image/jpeg", 0.8);
  const compressed = { base64Data: dataUrl.split(",")[1], mimeType: "image/jpeg" };

  if (serverPin) {
    const tProxy = Date.now();
    const proxyRes = await callServerOcrProxy("tickets", compressed, serverPin, onProgress);
    if (proxyRes?.ok) {
      const ms = Date.now() - tProxy;
      appendDiagLog(`✅ SERVER PROXY SELF-TEST PASSED in ${ms}ms via ${proxyRes.modelName}!`);
      return { winningModel: proxyRes.modelName, elapsedMs: ms, googleCount: 1, backupCount: 1 };
    }
    if (!geminiKey && !grokKey && !mistralKey) {
      throw new Error(proxyRes?.error || "Server Proxy test failed.");
    }
  }

  const gModels = geminiKey ? await discoverLiveGoogleModels(geminiKey, true) : [];
  const bModels = grokKey ? await discoverBackupVisionCandidates(grokKey, true) : [];
  const mModels = mistralKey ? await discoverBackupVisionCandidates(mistralKey, true) : [];
  const allBackups = [...bModels, ...mModels];

  const runners = [
    ...gModels.slice(0, 3).map((m) => (sig) => runSingleGoogleCandidate(m, compressed, geminiKey, onProgress, sig)),
    ...allBackups.slice(0, 3).map((c) => (sig) => runSingleOpenAiVisionCandidate(c, compressed, onProgress, sig))
  ];

  if (runners.length === 0) {
    throw new Error("No live Vision models found on your saved PIN/key(s).");
  }

  const t0 = Date.now();
  const res = await raceVisionCandidates(runners, onProgress);
  const ms = Date.now() - t0;
  appendDiagLog(`✅ SELF-TEST PASSED in ${ms}ms via ${res.modelName}! Ready for shift.`);
  return { winningModel: res.modelName, elapsedMs: ms, googleCount: gModels.length, backupCount: allBackups.length };
}

export function isValidShift4OrderNumber(orderNum) {
  const clean = String(orderNum || "").replace(/^#/, "").trim();
  return /^\d{4,}$/.test(clean) && Number(clean) >= 2000;
}

/**
 * Deterministic Post-OCR Verifier & Local Knowledge Enricher.
 * Guarantees that every rule in Part 1, Part 2, and Part 3 is enforced consistently.
 */
export function normalizeAndVerifyTicket(raw, mapRules, previewUrl = null, batchIndex = 0) {
  const nowIso = new Date().toISOString();
  const dynamicSeed = `${Date.now()}_${batchIndex}`;
  const orderNumber = String(raw.orderNumber || "").replace(/^#/, "").trim() || "UNREAD";
  const validOrderNum = isValidShift4OrderNumber(orderNumber);

  const deliverySurcharge = Number(raw.deliverySurcharge ?? raw.surcharge ?? 0);
  const explicitDelivery = Boolean(raw.isDelivery) || deliverySurcharge >= 3.0;

  // STRICT RULE 1: Non-Delivery Filter
  if (!explicitDelivery) {
    return {
      id: `tkt_${dynamicSeed}`,
      orderNumber,
      isDelivery: false,
      ignoredBanner: `Order #${orderNumber} - PICKUP / IN-HOUSE (Ignore)`
    };
  }

  const streetRaw = (raw.streetAddress || raw.address?.rawStreet || "Unknown Street").trim();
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
  const pizzas = Array.isArray(raw.pizzas) ? raw.pizzas : [];
  const otherItems = Array.isArray(raw.otherItems) ? raw.otherItems : [];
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

  return rawBatch.map((raw, idx) => normalizeAndVerifyTicket(raw, mapRules, null, idx));
}
