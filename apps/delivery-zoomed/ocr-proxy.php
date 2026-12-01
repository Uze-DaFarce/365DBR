<?php
/**
 * ocr-proxy.php — Server-Side Parallel Vision OCR Proxy for Delivery Zoomed
 *
 * Runs on your Apache/cPanel server over data-center fiber:
 *  1. Authenticates drivers via a simple 6-digit PIN (zero API keys needed on Grandma's or your phone).
 *  2. Loads secret API keys from EITHER:
 *       - Above web root (recommended): /home/<cpanel_user>/delivery-zoomed-secrets.json
 *       - Or protected dotfile in this folder: .ocr-secrets.json (blocked from web via .htaccess)
 *  3. Races Google Gemini + Groq (qwen/qwen3.8-27b, meta-models/muse-spark-open) + Mistral Pixtral
 *     in parallel using curl_multi_init() — first valid JSON response wins immediately!
 */

declare(strict_types=1);

header('Content-Type: application/json; charset=utf-8');
header('Cache-Control: no-store, no-cache, must-revalidate');

if ($_SERVER['REQUEST_METHOD'] !== 'POST') {
    http_response_code(405);
    echo json_encode(['ok' => false, 'error' => 'Method not allowed']);
    exit;
}

$rawBody = file_get_contents('php://input');
$req = json_decode($rawBody ?: '{}', true);
if (!is_array($req)) {
    http_response_code(400);
    echo json_encode(['ok' => false, 'error' => 'Invalid JSON request body']);
    exit;
}

// 1. Locate private secrets file (prefer above public_html, fallback to .htaccess-blocked .ocr-secrets.json)
$candidatePaths = [
    dirname(__DIR__, 2) . '/delivery-zoomed-secrets.json',
    dirname(__DIR__, 1) . '/delivery-zoomed-secrets.json',
    __DIR__ . '/.ocr-secrets.json',
];

$secrets = null;
foreach ($candidatePaths as $path) {
    if (is_readable($path)) {
        $parsed = json_decode((string) file_get_contents($path), true);
        if (is_array($parsed)) {
            $secrets = $parsed;
            break;
        }
    }
}

if (!$secrets) {
    http_response_code(503);
    echo json_encode([
        'ok' => false,
        'code' => 'SECRETS_NOT_CONFIGURED',
        'error' => 'Server secrets file (.ocr-secrets.json or ~/delivery-zoomed-secrets.json) not uploaded yet.'
    ]);
    exit;
}

// 2. Verify Driver PIN (constant-time comparison)
$submittedPin = trim((string) ($req['pin'] ?? ''));
$validPins = [];
if (!empty($secrets['driverPins']) && is_array($secrets['driverPins'])) {
    $validPins = array_map('strval', $secrets['driverPins']);
} elseif (!empty($secrets['driverPin'])) {
    $validPins = [(string) $secrets['driverPin']];
}

$pinMatched = false;
foreach ($validPins as $vp) {
    if ($vp !== '' && hash_equals($vp, $submittedPin)) {
        $pinMatched = true;
        break;
    }
}

if (!$pinMatched) {
    http_response_code(401);
    echo json_encode(['ok' => false, 'code' => 'INVALID_PIN', 'error' => 'Invalid or missing Driver Server PIN. Check ⚙️ Settings.']);
    exit;
}

// 3. Per-PIN Daily Rate Limit (protects your API quota if a PIN is ever shared too widely)
$dailyLimit = max(10, (int) ($secrets['dailyLimitPerPin'] ?? 200));
$rateFile = sys_get_temp_dir() . '/dz_rate_' . substr(hash('sha256', $submittedPin . date('Y-m-d')), 0, 16) . '.txt';
$usedToday = is_readable($rateFile) ? (int) file_get_contents($rateFile) : 0;
if ($usedToday >= $dailyLimit) {
    http_response_code(429);
    echo json_encode(['ok' => false, 'error' => "Daily scan limit ($dailyLimit) reached for this PIN."]);
    exit;
}
@file_put_contents($rateFile, (string) ($usedToday + 1));

// 4. Validate input image & mode
$mode = (string) ($req['mode'] ?? 'tickets');
$base64Data = (string) ($req['base64Data'] ?? '');
$mimeType = (string) ($req['mimeType'] ?? 'image/jpeg');
if ($base64Data === '' || strlen($base64Data) > 6 * 1024 * 1024) {
    http_response_code(400);
    echo json_encode(['ok' => false, 'error' => 'Missing or oversized image payload.']);
    exit;
}

$geminiKey = trim((string) ($secrets['geminiApiKey'] ?? ''));
$groqKey = trim((string) ($secrets['groqApiKey'] ?? ''));
$mistralKey = trim((string) ($secrets['mistralApiKey'] ?? ''));

$isPlaceholder = static fn(string $k): bool => $k === '' || str_starts_with($k, 'PASTE_');
if ($isPlaceholder($geminiKey)) $geminiKey = '';
if ($isPlaceholder($groqKey)) $groqKey = '';
if ($isPlaceholder($mistralKey)) $mistralKey = '';

if ($geminiKey === '' && $groqKey === '' && $mistralKey === '') {
    http_response_code(503);
    echo json_encode(['ok' => false, 'error' => 'No API keys configured inside .ocr-secrets.json yet.']);
    exit;
}

$ticketSystemPrompt = <<<'PROMPT'
You are a precision POS thermal receipt OCR extractor for Shift4 / SkyTab POS tickets at Coach's Pizza in Conrad, MT 59425.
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

Return ONLY valid JSON with a top-level key "tickets" containing an array of extracted ticket objects.
PROMPT;

$odoPrompt = 'Read the main vehicle total odometer mileage number from this dashboard photo (ignore trip meter A/B, clock, temperature, and MPH/RPM). Return ONLY valid JSON like {"odometer": 142510} or {"odometer": null} if unreadable.';

// 5. Discover live Google Gemini models (cached 6h in /tmp) — ACCURACY FIRST, flash-lite DEAD LAST!
function discoverGoogleModelsServer(string $apiKey): array {
    if ($apiKey === '') return [];
    $cacheFile = sys_get_temp_dir() . '/dz_gmodels_v3_' . substr(md5($apiKey), 0, 10) . '.json';
    if (is_readable($cacheFile) && (time() - filemtime($cacheFile)) < 21600) {
        $cached = json_decode((string) file_get_contents($cacheFile), true);
        if (is_array($cached) && count($cached) > 0) return $cached;
    }

    $ch = curl_init('https://generativelanguage.googleapis.com/v1beta/models?key=' . urlencode($apiKey));
    curl_setopt_array($ch, [
        CURLOPT_RETURNTRANSFER => true,
        CURLOPT_TIMEOUT => 5,
        CURLOPT_CONNECTTIMEOUT => 3,
    ]);
    $resp = curl_exec($ch);
    $code = (int) curl_getinfo($ch, CURLINFO_HTTP_CODE);
    curl_close($ch);

    if ($code === 200 && is_string($resp)) {
        $data = json_decode($resp, true);
        $models = [];
        foreach (($data['models'] ?? []) as $m) {
            $methods = $m['supportedGenerationMethods'] ?? [];
            if (!in_array('generateContent', $methods, true)) continue;
            $id = preg_replace('#^models/#', '', (string) ($m['name'] ?? ''));
            if (preg_match('/embedding|imagen|veo|tts|audio|whisper|aqa|learnlm|robotics|computer-use|thinking/i', $id)) continue;
            if (preg_match('/^gemini-(3|4)/i', $id) && preg_match('/flash|pro|hydrogen/i', $id)) {
                $models[] = $id;
            }
        }
        usort($models, static function (string $a, string $b): int {
            $score = static function (string $id): int {
                // Banish ALL flash-lite / -lite models to absolute last-resort bottom (999)
                if (preg_match('/lite/i', $id)) return 999;
                if ($id === 'gemini-4-hydrogen') return 10;
                if (preg_match('/^gemini-4.*pro/i', $id)) return 11;
                if ($id === 'gemini-3.6-flash') return 14;
                if ($id === 'gemini-3.5-flash') return 16;
                if ($id === 'gemini-3.8-flash') return 18;
                if (preg_match('/^gemini-(3|4).*pro/i', $id)) return 20;
                if (preg_match('/^gemini-(3|4).*flash$/i', $id)) return 22;
                return 50;
            };
            return $score($a) <=> $score($b);
        });
        if (count($models) > 0) {
            @file_put_contents($cacheFile, json_encode($models));
            return $models;
        }
    }
    return ['gemini-4-hydrogen', 'gemini-3.6-flash', 'gemini-3.5-flash', 'gemini-3.8-flash'];
}

function getServerDeadModels(): array {
    $f = sys_get_temp_dir() . '/dz_dead_models_v1.json';
    if (is_readable($f)) {
        $arr = json_decode((string) file_get_contents($f), true);
        if (is_array($arr)) return $arr;
    }
    return ['pixtral-large-latest', 'pixtral-12b-2409', 'gemma-3-27b-it', 'gemini-2.5-flash'];
}

function markServerModelDead(string $modelId): void {
    $f = sys_get_temp_dir() . '/dz_dead_models_v1.json';
    $arr = getServerDeadModels();
    if (!in_array($modelId, $arr, true)) {
        $arr[] = $modelId;
        @file_put_contents($f, json_encode($arr));
    }
}

function discoverMistralModelsServer(string $apiKey): array {
    if ($apiKey === '') return [];
    $dead = getServerDeadModels();
    $cacheFile = sys_get_temp_dir() . '/dz_mmodels_v2_' . substr(md5($apiKey), 0, 10) . '.json';
    if (is_readable($cacheFile) && (time() - filemtime($cacheFile)) < 21600) {
        $cached = json_decode((string) file_get_contents($cacheFile), true);
        if (is_array($cached) && count($cached) > 0) {
            return array_values(array_diff($cached, $dead));
        }
    }

    $ch = curl_init('https://api.mistral.ai/v1/models');
    curl_setopt_array($ch, [
        CURLOPT_RETURNTRANSFER => true,
        CURLOPT_HTTPHEADER => ['Authorization: Bearer ' . $apiKey],
        CURLOPT_TIMEOUT => 5,
        CURLOPT_CONNECTTIMEOUT => 3,
    ]);
    $resp = curl_exec($ch);
    $code = (int) curl_getinfo($ch, CURLINFO_HTTP_CODE);
    curl_close($ch);

    if ($code === 200 && is_string($resp)) {
        $data = json_decode($resp, true);
        $models = [];
        foreach (($data['data'] ?? []) as $m) {
            $id = (string) ($m['id'] ?? '');
            if ($id === '' || in_array($id, $dead, true)) continue;
            $hasVision = (bool) ($m['capabilities']['vision'] ?? false);
            if ($hasVision) {
                $models[] = $id;
            }
        }
        $models = array_values(array_unique($models));
        usort($models, static function (string $a, string $b): int {
            $score = static function (string $id): int {
                if (preg_match('/^mistral-large-latest$|^mistral-large-4/i', $id)) return 10;
                if (preg_match('/^mistral-large/i', $id)) return 12;
                if (preg_match('/^mistral-medium/i', $id)) return 16;
                if (preg_match('/^mistral-small/i', $id)) return 20;
                if (preg_match('/^ministral-14b/i', $id)) return 25;
                return 40;
            };
            return $score($a) <=> $score($b);
        });
        if (count($models) > 0) {
            @file_put_contents($cacheFile, json_encode($models));
            return $models;
        }
    }

    return array_values(array_diff(['mistral-large-latest', 'mistral-medium-latest', 'mistral-small-latest'], $dead));
}

function extractJsonFromModelText(string $raw): ?array {
    $clean = trim($raw);
    $clean = preg_replace('/^```(?:json)?\s*/i', '', $clean);
    $clean = preg_replace('/\s*```$/', '', $clean);
    $decoded = json_decode(trim($clean), true);
    if (is_array($decoded)) return $decoded;
    $first = strpos($clean, '{');
    $last = strrpos($clean, '}');
    if ($first !== false && $last !== false && $last > $first) {
        $sub = substr($clean, $first, $last - $first + 1);
        $decoded2 = json_decode($sub, true);
        if (is_array($decoded2)) return $decoded2;
    }
    return null;
}

// 6. Build Candidate Descriptors across Groq + Mistral + Google
$candidates = [];
$promptForOpenAi = ($mode === 'odometer')
    ? $odoPrompt
    : ($ticketSystemPrompt . "\n\nExtract all Shift4 / SkyTab POS tickets in this photo into strict JSON with top-level key 'tickets'. Output raw JSON only.");

$deadServerModels = getServerDeadModels();

if ($groqKey !== '') {
    foreach (['qwen/qwen3.8-27b', 'meta-models/muse-spark-open'] as $gModel) {
        if (in_array($gModel, $deadServerModels, true)) continue;
        $candidates[] = [
            'label' => 'Groq ' . basename($gModel),
            'modelId' => $gModel,
            'tier' => 3,
            'kind' => 'openai',
            'url' => 'https://api.groq.com/openai/v1/chat/completions',
            'headers' => ['Content-Type: application/json', 'Authorization: Bearer ' . $groqKey],
            'body' => json_encode([
                'model' => $gModel,
                'temperature' => 0,
                'response_format' => ['type' => 'json_object'],
                'messages' => [[
                    'role' => 'user',
                    'content' => [
                        ['type' => 'text', 'text' => $promptForOpenAi],
                        ['type' => 'image_url', 'image_url' => ['url' => "data:$mimeType;base64,$base64Data"]]
                    ]
                ]]
            ])
        ];
    }
}

if ($mistralKey !== '') {
    $mistralModels = array_slice(discoverMistralModelsServer($mistralKey), 0, 2);
    foreach ($mistralModels as $mIdx => $mModel) {
        $candidates[] = [
            'label' => 'Mistral ' . $mModel,
            'modelId' => $mModel,
            'tier' => $mIdx === 0 ? 2 : 3,
            'kind' => 'openai',
            'url' => 'https://api.mistral.ai/v1/chat/completions',
            'headers' => ['Content-Type: application/json', 'Authorization: Bearer ' . $mistralKey],
            'body' => json_encode([
                'model' => $mModel,
                'temperature' => 0,
                'response_format' => ['type' => 'json_object'],
                'messages' => [[
                    'role' => 'user',
                    'content' => [
                        ['type' => 'text', 'text' => $promptForOpenAi],
                        ['type' => 'image_url', 'image_url' => "data:$mimeType;base64,$base64Data"]
                    ]
                ]]
            ])
        ];
    }
}

$googleModels = array_values(array_diff(discoverGoogleModelsServer($geminiKey), $deadServerModels));
$nonLiteGoogle = array_values(array_filter($googleModels, static fn(string $m): bool => !preg_match('/lite/i', $m)));
$liteGoogle = array_values(array_filter($googleModels, static fn(string $m): bool => (bool) preg_match('/lite/i', $m)));
$selectedGoogle = array_merge(array_slice($nonLiteGoogle, 0, 4), array_slice($liteGoogle, 0, 1));

foreach ($selectedGoogle as $idx => $gm) {
    $isLite = (bool) preg_match('/lite/i', $gm);
    $gPayload = ($mode === 'odometer')
        ? [
            'contents' => [[
                'role' => 'user',
                'parts' => [
                    ['inlineData' => ['mimeType' => $mimeType, 'data' => $base64Data]],
                    ['text' => $odoPrompt]
                ]
            ]],
            'generationConfig' => ['temperature' => 0, 'responseMimeType' => 'application/json']
        ]
        : [
            'systemInstruction' => ['parts' => [['text' => $ticketSystemPrompt]]],
            'contents' => [[
                'role' => 'user',
                'parts' => [
                    ['inlineData' => ['mimeType' => $mimeType, 'data' => $base64Data]],
                    ['text' => 'Extract all Shift4 / SkyTab POS tickets in this photo into the strict JSON format.']
                ]
            ]],
            'generationConfig' => ['temperature' => 0, 'responseMimeType' => 'application/json']
        ];

    $candidates[] = [
        'label' => 'Google ' . $gm,
        'modelId' => $gm,
        'tier' => $isLite ? 99 : ($idx === 0 ? 1 : 2),
        'kind' => 'google',
        'url' => 'https://generativelanguage.googleapis.com/v1beta/models/' . rawurlencode($gm) . ':generateContent?key=' . rawurlencode($geminiKey),
        'headers' => ['Content-Type: application/json'],
        'body' => json_encode($gPayload)
    ];
}

function getServerLastWinner(): string {
    $f = sys_get_temp_dir() . '/dz_last_winner_v1.txt';
    if (is_readable($f) && (time() - filemtime($f)) < 1800) {
        return trim((string) file_get_contents($f));
    }
    return '';
}

function setServerLastWinner(string $label): void {
    $f = sys_get_temp_dir() . '/dz_last_winner_v1.txt';
    if ($label === '') {
        @unlink($f);
    } else {
        @file_put_contents($f, $label);
    }
}

function isProviderInBillingCooldown(string $prefix): bool {
    $f = sys_get_temp_dir() . '/dz_provider_cooldown_v1.json';
    if (!is_readable($f)) return false;
    $map = json_decode((string) file_get_contents($f), true);
    if (!is_array($map) || empty($map[$prefix])) return false;
    return time() < (int) $map[$prefix];
}

function setProviderBillingCooldown(string $prefix, int $seconds = 3600): void {
    $f = sys_get_temp_dir() . '/dz_provider_cooldown_v1.json';
    $map = is_readable($f) ? json_decode((string) file_get_contents($f), true) : [];
    if (!is_array($map)) $map = [];
    $map[$prefix] = time() + $seconds;
    @file_put_contents($f, json_encode($map));
}

// Tag Groq candidates as Tier 3 & filter out any provider currently in 401/402/403 billing cooldown
$lastWinnerLabel = getServerLastWinner();
$filteredCandidates = [];
foreach ($candidates as $cItem) {
    $prefix = explode(' ', $cItem['label'])[0];
    if (isProviderInBillingCooldown($prefix)) continue;
    if (!isset($cItem['tier'])) {
        $cItem['tier'] = 3;
    }
    // Promote last non-lite winner to tier 0 (+0ms immediate launch) for 30 mins during busy spikes
    if ($lastWinnerLabel !== '' && $cItem['label'] === $lastWinnerLabel && $cItem['tier'] < 99) {
        $cItem['tier'] = 0;
    }
    $filteredCandidates[] = $cItem;
}

// Sort strictly by accuracy tier so fast/weak models ( especially flash-lite = tier 99 ) NEVER preempt accurate models!
usort($filteredCandidates, static fn(array $a, array $b): int => ($a['tier'] <=> $b['tier']));
$interleaved = array_values($filteredCandidates);

// 7. Accuracy-First Staggered Race:
// Launch #1 most accurate model immediately at t=0s; only add the next candidate every 7s (or immediately on HTTP 429/503/error)!
$tStart = microtime(true);
$mh = curl_multi_init();
$activeHandles = [];
$nextIdx = 0;
$lastLaunchAt = 0.0;
$trace = [];
$winner = null;

$launchCandidate = static function (int $idx) use (&$interleaved, &$mh, &$activeHandles, &$trace, $tStart): void {
    $cand = $interleaved[$idx];
    $ch = curl_init($cand['url']);
    curl_setopt_array($ch, [
        CURLOPT_POST => true,
        CURLOPT_HTTPHEADER => $cand['headers'],
        CURLOPT_POSTFIELDS => $cand['body'],
        CURLOPT_RETURNTRANSFER => true,
        CURLOPT_TIMEOUT => 38,
        CURLOPT_CONNECTTIMEOUT => 6,
    ]);
    curl_multi_add_handle($mh, $ch);
    $activeHandles[(int) $ch] = ['ch' => $ch, 'cand' => $cand, 'startedAt' => microtime(true)];
    $relMs = (int) round((microtime(true) - $tStart) * 1000);
    $trace[] = "+{$relMs}ms 🚀 Server launched {$cand['label']} (tier {$cand['tier']})";
};

if (count($interleaved) > 0) {
    $launchCandidate($nextIdx++);
}
$lastLaunchAt = microtime(true);

do {
    $status = curl_multi_exec($mh, $running);

    while ($info = curl_multi_info_read($mh)) {
        $ch = $info['handle'];
        $key = (int) $ch;
        if (!isset($activeHandles[$key])) continue;

        $meta = $activeHandles[$key];
        unset($activeHandles[$key]);
        $cand = $meta['cand'];
        $elapsedMs = (int) round((microtime(true) - $meta['startedAt']) * 1000);
        $httpCode = (int) curl_getinfo($ch, CURLINFO_HTTP_CODE);
        $rawResp = (string) curl_multi_getcontent($ch);
        $curlErr = curl_error($ch);

        curl_multi_remove_handle($mh, $ch);
        curl_close($ch);

        if ($httpCode === 200 && $rawResp !== '') {
            $outer = json_decode($rawResp, true);
            $modelText = ($cand['kind'] === 'google')
                ? (string) ($outer['candidates'][0]['content']['parts'][0]['text'] ?? '')
                : (string) ($outer['choices'][0]['message']['content'] ?? '');
            $parsedJson = extractJsonFromModelText($modelText);

            if (is_array($parsedJson)) {
                if (($cand['tier'] ?? 3) < 99) {
                    setServerLastWinner((string) $cand['label']);
                }
                $trace[] = "✅ {$cand['label']} WON in {$elapsedMs}ms!";
                $winner = ['modelName' => $cand['label'] . ' (Server Fiber)', 'parsed' => $parsedJson];
                break 2;
            }
            $trace[] = "⚠️ {$cand['label']} returned invalid JSON in {$elapsedMs}ms";
        } else {
            if ($lastWinnerLabel !== '' && $cand['label'] === $lastWinnerLabel) {
                setServerLastWinner('');
            }
            if (in_array($httpCode, [401, 402, 403], true)) {
                $provPrefix = explode(' ', (string) $cand['label'])[0];
                setProviderBillingCooldown($provPrefix, 3600);
            }
            if (($httpCode === 404 || ($httpCode === 400 && stripos($rawResp, 'invalid_model') !== false)) && !empty($cand['modelId'])) {
                markServerModelDead((string) $cand['modelId']);
            }
            $snippet = $curlErr !== '' ? $curlErr : substr(preg_replace('/\s+/', ' ', $rawResp), 0, 110);
            $trace[] = "❌ {$cand['label']} HTTP {$httpCode} in {$elapsedMs}ms: {$snippet}";
        }

        // Immediately launch next backup candidate when one errors fast (never launch tier 99 lite while any higher-tier handle is still running!)
        if ($nextIdx < count($interleaved)) {
            $nextTier = $interleaved[$nextIdx]['tier'] ?? 3;
            if ($nextTier < 99 || count($activeHandles) === 0) {
                $launchCandidate($nextIdx++);
                $lastLaunchAt = microtime(true);
            }
        }
    }

    // Stagger launch next candidate if 7.0s passed without a winner (never launch tier 99 lite unless all higher tiers already launched & no higher tier is still running!)
    if ($winner === null && $nextIdx < count($interleaved) && (microtime(true) - $lastLaunchAt) >= 7.0) {
        $nextTier = $interleaved[$nextIdx]['tier'] ?? 3;
        if ($nextTier < 99 || count($activeHandles) === 0) {
            $launchCandidate($nextIdx++);
            $lastLaunchAt = microtime(true);
        }
    }

    if ($winner === null && count($activeHandles) > 0) {
        curl_multi_select($mh, 0.2);
    }
} while ($winner === null && (count($activeHandles) > 0 || $nextIdx < count($interleaved)));

// Clean up any remaining in-flight handles immediately once winner is found
foreach ($activeHandles as $rem) {
    curl_multi_remove_handle($mh, $rem['ch']);
    curl_close($rem['ch']);
}
curl_multi_close($mh);

$totalMs = (int) round((microtime(true) - $tStart) * 1000);

if ($winner !== null) {
    $parsed = $winner['parsed'];
    if ($mode === 'odometer') {
        echo json_encode([
            'ok' => true,
            'modelName' => $winner['modelName'],
            'odometer' => $parsed['odometer'] ?? null,
            'elapsedMs' => $totalMs,
            'trace' => $trace
        ]);
    } else {
        $tickets = isset($parsed['tickets']) && is_array($parsed['tickets']) ? $parsed['tickets'] : [$parsed];
        echo json_encode([
            'ok' => true,
            'modelName' => $winner['modelName'],
            'tickets' => $tickets,
            'elapsedMs' => $totalMs,
            'trace' => $trace
        ]);
    }
    exit;
}

http_response_code(502);
echo json_encode([
    'ok' => false,
    'error' => 'All server vision providers failed: ' . implode(' | ', $trace),
    'elapsedMs' => $totalMs,
    'trace' => $trace
]);
