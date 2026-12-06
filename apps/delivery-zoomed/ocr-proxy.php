<?php
/**
 * ocr-proxy.php — Server-Side Vision OCR Proxy for Delivery Zoomed
 *
 * Runs on your Apache/cPanel server over data-center fiber:
 *  1. Authenticates drivers via a simple 6-digit PIN (zero API keys needed on driver phones).
 *  2. Loads secret API keys from EITHER:
 *       - Above web root (recommended): /home/<cpanel_user>/delivery-zoomed-secrets.json
 *       - Or protected dotfile in this folder: .ocr-secrets.json (blocked from web via .htaccess)
 *  3. Enforces Accuracy-First 3-Way Provider Modes:
 *       - google_only (Default): ONLY full Google Gemini models (8s stagger, 42s timeout; -lite only if all full models fail).
 *       - backup_only_test: STRICTLY OpenRouter Free Vision models (skips Google completely for home testing).
 *       - google_then_backup: Full Google Gemini Primary first; launches OpenRouter Free Backup ONLY if all Google handles fail (0 active handles).
 */

declare(strict_types=1);

@set_time_limit(90);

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

// 3. Per-PIN Daily Rate Limit (protects API quota if a PIN is ever shared too widely)
$dailyLimit = max(10, (int) ($secrets['dailyLimitPerPin'] ?? 200));
$rateFile = sys_get_temp_dir() . '/dz_rate_' . substr(hash('sha256', $submittedPin . date('Y-m-d')), 0, 16) . '.txt';
$usedToday = is_readable($rateFile) ? (int) file_get_contents($rateFile) : 0;
if ($usedToday >= $dailyLimit) {
    http_response_code(429);
    echo json_encode(['ok' => false, 'error' => "Daily scan limit ($dailyLimit) reached for this PIN."]);
    exit;
}
@file_put_contents($rateFile, (string) ($usedToday + 1));

// 4. Validate input image, scan mode, & 3-way providerMode
$mode = (string) ($req['mode'] ?? 'tickets');
$providerMode = (string) ($req['providerMode'] ?? 'google_only');
if (!in_array($providerMode, ['google_only', 'backup_only_test', 'google_then_backup'], true)) {
    $providerMode = 'google_only';
}

$base64Data = (string) ($req['base64Data'] ?? '');
$mimeType = (string) ($req['mimeType'] ?? 'image/jpeg');
if ($base64Data === '' || strlen($base64Data) > 6 * 1024 * 1024) {
    http_response_code(400);
    echo json_encode(['ok' => false, 'error' => 'Missing or oversized image payload.']);
    exit;
}

$geminiKey = trim((string) ($secrets['geminiApiKey'] ?? ''));
$openrouterKey = trim((string) ($secrets['openrouterApiKey'] ?? ''));

$isPlaceholder = static fn(string $k): bool => $k === '' || str_starts_with($k, 'PASTE_');
if ($isPlaceholder($geminiKey)) $geminiKey = '';
if ($isPlaceholder($openrouterKey)) $openrouterKey = '';

if ($geminiKey === '' && $openrouterKey === '') {
    http_response_code(503);
    echo json_encode(['ok' => false, 'error' => 'No geminiApiKey or openrouterApiKey configured inside .ocr-secrets.json yet.']);
    exit;
}

if ($providerMode === 'google_only' && $geminiKey === '') {
    http_response_code(503);
    echo json_encode([
        'ok' => false,
        'code' => 'NO_GOOGLE_KEY_ON_SERVER',
        'error' => 'Google Only mode is active, but geminiApiKey is missing in .ocr-secrets.json.'
    ]);
    exit;
}

if ($providerMode === 'backup_only_test' && $openrouterKey === '') {
    http_response_code(503);
    echo json_encode([
        'ok' => false,
        'code' => 'NO_BACKUP_KEY_ON_SERVER',
        'error' => 'Backup Test mode is active, but openrouterApiKey is not configured in .ocr-secrets.json.'
    ]);
    exit;
}

const ALLOWED_GOOGLE_WINNERS = [
    'gemini-4-hydrogen',
    'gemini-3.6-flash',
    'gemini-3.5-flash',
    'gemini-3.8-flash',
];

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

// 5. Discover live Google Gemini models (cached 6h in /tmp v4) — ACCURACY FIRST, flash-lite DEAD LAST!
function discoverGoogleModelsServer(string $apiKey): array {
    if ($apiKey === '') return [];
    $cacheFile = sys_get_temp_dir() . '/dz_gmodels_v4_' . substr(md5($apiKey), 0, 10) . '.json';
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
                if ($id === 'gemini-3.6-flash') return 12;
                if ($id === 'gemini-3.5-flash') return 14;
                if ($id === 'gemini-3.8-flash') return 16;
                if (preg_match('/^gemini-4.*pro/i', $id)) return 18;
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
    return ALLOWED_GOOGLE_WINNERS;
}

function getServerDeadModels(): array {
    $f = sys_get_temp_dir() . '/dz_dead_models_v3.json';
    if (is_readable($f)) {
        $arr = json_decode((string) file_get_contents($f), true);
        if (is_array($arr)) return $arr;
    }
    return ['gemma-3-27b-it', 'gemini-2.5-flash'];
}

function markServerModelDead(string $modelId): void {
    if ($modelId === '' || $modelId === 'openrouter/free') return;
    $f = sys_get_temp_dir() . '/dz_dead_models_v3.json';
    $arr = getServerDeadModels();
    if (!in_array($modelId, $arr, true)) {
        $arr[] = $modelId;
        @file_put_contents($f, json_encode($arr));
    }
}

/**
 * Dynamically discovers currently active $0 :free NON-REASONING vision models on OpenRouter
 * via GET https://openrouter.ai/api/v1/models?input_modalities=image (cached 1h in /tmp),
 * ranked largest parameter count first, grouped for OpenRouter's native 3-model fallback router.
 */
function discoverOpenRouterFreeVisionServer(string $apiKey, array &$trace): array {
    if ($apiKey === '') return [];
    $dead = getServerDeadModels();
    $cacheFile = sys_get_temp_dir() . '/dz_ormodels_v3_' . substr(md5($apiKey), 0, 10) . '.json';

    $discovered = null;
    if (is_readable($cacheFile) && (time() - filemtime($cacheFile)) < 3600) {
        $cached = json_decode((string) file_get_contents($cacheFile), true);
        if (is_array($cached) && count($cached) > 0) {
            $alive = array_values(array_diff($cached, $dead));
            if (count($alive) > 0) {
                $discovered = $alive;
            }
        }
    }

    if ($discovered === null) {
        $ch = curl_init('https://openrouter.ai/api/v1/models?input_modalities=image');
        curl_setopt_array($ch, [
            CURLOPT_RETURNTRANSFER => true,
            CURLOPT_HTTPHEADER => ['Authorization: Bearer ' . $apiKey],
            CURLOPT_TIMEOUT => 6,
            CURLOPT_CONNECTTIMEOUT => 3,
        ]);
        $resp = curl_exec($ch);
        $code = (int) curl_getinfo($ch, CURLINFO_HTTP_CODE);
        curl_close($ch);

        if ($code === 200 && is_string($resp)) {
            $data = json_decode($resp, true);
            $nonReasoning = [];
            $reasoningFallback = [];

            foreach (($data['data'] ?? []) as $m) {
                $id = (string) ($m['id'] ?? '');
                if ($id === '' || $id === 'openrouter/free' || in_array($id, $dead, true)) continue;

                $inMods = $m['architecture']['input_modalities'] ?? [];
                $modStr = (string) ($m['architecture']['modality'] ?? '');
                $hasImage = (is_array($inMods) && in_array('image', $inMods, true)) || stripos($modStr, 'image') !== false;
                if (!$hasImage) continue;

                $pPrice = (string) ($m['pricing']['prompt'] ?? '1');
                $cPrice = (string) ($m['pricing']['completion'] ?? '1');
                $isZeroCost = ($pPrice === '0' || (float) $pPrice === 0.0) && ($cPrice === '0' || (float) $cPrice === 0.0);
                if (!str_ends_with($id, ':free') || !$isZeroCost) continue;

                // Exclude slow chain-of-thought reasoning models that burn 40s+ before emitting JSON
                if (preg_match('/reasoning|thinking|-r1\b|-qwq\b/i', $id)) {
                    $reasoningFallback[] = $id;
                } else {
                    $nonReasoning[] = $id;
                }
            }

            $models = count($nonReasoning) > 0
                ? array_values(array_unique($nonReasoning))
                : array_values(array_unique($reasoningFallback));

            usort($models, static function (string $a, string $b): int {
                $score = static function (string $id): int {
                    $base = 24;
                    if (preg_match('/(?:^|[^0-9])(\d{1,3})b(?:[^a-z0-9]|$)/i', $id, $mm)) {
                        $b = (int) $mm[1];
                        if ($b >= 70) $base = 10;
                        elseif ($b >= 30) $base = 14;
                        elseif ($b >= 20) $base = 18;
                        elseif ($b >= 12) $base = 24;
                        elseif ($b >= 7) $base = 34;
                        else $base = 55;
                    }
                    // Prefer dedicated VL / vision models that aren't globally 429-hammered
                    if (preg_match('/vl|vision|qwen|internvl|kimi/i', $id)) {
                        $base -= 4;
                    }
                    return $base;
                };
                return $score($a) <=> $score($b);
            });

            if (count($models) > 0) {
                @file_put_contents($cacheFile, json_encode($models));
                $discovered = $models;
            }
        }
    }

    $finalList = is_array($discovered) && count($discovered) > 0
        ? array_slice($discovered, 0, 9)
        : ['openrouter/free'];
    $trace[] = '🔍 OpenRouter non-reasoning vision pool (' . count($finalList) . '): ' . implode(', ', $finalList);
    return $finalList;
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

function isAllowedGoogleWinnerModel(string $modelId): bool {
    if ($modelId === '' || preg_match('/lite/i', $modelId)) return false;
    return in_array($modelId, ALLOWED_GOOGLE_WINNERS, true);
}

function getServerLastWinner(): string {
    $f = sys_get_temp_dir() . '/dz_last_winner_v2.txt';
    if (is_readable($f) && (time() - filemtime($f)) < 1800) {
        $raw = trim((string) file_get_contents($f));
        $modelId = (string) preg_replace('/^Google\s+/i', '', $raw);
        if (isAllowedGoogleWinnerModel($modelId)) {
            return 'Google ' . $modelId;
        }
    }
    return '';
}

function setServerLastWinner(string $modelId): void {
    $f = sys_get_temp_dir() . '/dz_last_winner_v2.txt';
    if ($modelId === '') {
        @unlink($f);
        return;
    }
    // Strictly allow ONLY full non-lite Google Gemini models to be saved as winner
    if (isAllowedGoogleWinnerModel($modelId)) {
        @file_put_contents($f, 'Google ' . $modelId);
    }
}

function isProviderInBillingCooldown(string $prefix): bool {
    $f = sys_get_temp_dir() . '/dz_provider_cooldown_v3.json';
    if (!is_readable($f)) return false;
    $map = json_decode((string) file_get_contents($f), true);
    if (!is_array($map) || empty($map[$prefix])) return false;
    return time() < (int) $map[$prefix];
}

function setProviderBillingCooldown(string $prefix, int $seconds = 3600): void {
    $f = sys_get_temp_dir() . '/dz_provider_cooldown_v3.json';
    $map = is_readable($f) ? json_decode((string) file_get_contents($f), true) : [];
    if (!is_array($map)) $map = [];
    $map[$prefix] = time() + $seconds;
    @file_put_contents($f, json_encode($map));
}

function filterCooldownWithFallback(array $cands): array {
    if (count($cands) === 0) return [];
    $active = array_values(array_filter(
        $cands,
        static fn(array $c): bool => !isProviderInBillingCooldown(explode(' ', (string) $c['label'])[0])
    ));
    return count($active) > 0 ? $active : array_values($cands);
}

// 6. Build Phase-Separated Candidate Lists
$tStart = microtime(true);
$trace = ["⚙️ Mode={$providerMode}"];

$deadServerModels = getServerDeadModels();
$lastWinnerLabel = getServerLastWinner();

$fullGoogleCandidates = [];
$liteGoogleCandidates = [];
$backupCandidates = [];

if ($providerMode !== 'backup_only_test' && $geminiKey !== '') {
    $googleModels = array_values(array_diff(discoverGoogleModelsServer($geminiKey), $deadServerModels));
    $nonLiteGoogle = array_values(array_filter($googleModels, static fn(string $m): bool => !preg_match('/lite/i', $m)));
    $liteGoogle = array_values(array_filter($googleModels, static fn(string $m): bool => (bool) preg_match('/lite/i', $m)));

    if (count($nonLiteGoogle) === 0) {
        $nonLiteGoogle = array_values(array_diff(ALLOWED_GOOGLE_WINNERS, $deadServerModels));
        if (count($nonLiteGoogle) === 0) {
            $nonLiteGoogle = ALLOWED_GOOGLE_WINNERS;
        }
    }

    $buildGoogleDescriptor = static function (string $gm, int $tier) use ($mode, $mimeType, $base64Data, $odoPrompt, $ticketSystemPrompt, $geminiKey): array {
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

        return [
            'label' => 'Google ' . $gm,
            'modelId' => $gm,
            'tier' => $tier,
            'kind' => 'google',
            'url' => 'https://generativelanguage.googleapis.com/v1beta/models/' . rawurlencode($gm) . ':generateContent?key=' . rawurlencode($geminiKey),
            'headers' => ['Content-Type: application/json'],
            'body' => json_encode($gPayload)
        ];
    };

    foreach (array_slice($nonLiteGoogle, 0, 4) as $idx => $gm) {
        $cand = $buildGoogleDescriptor($gm, $idx === 0 ? 1 : 2);
        if ($lastWinnerLabel !== '' && $cand['label'] === $lastWinnerLabel && isAllowedGoogleWinnerModel($gm)) {
            $cand['tier'] = 0;
        }
        $fullGoogleCandidates[] = $cand;
    }
    usort($fullGoogleCandidates, static fn(array $a, array $b): int => ($a['tier'] <=> $b['tier']));
    $fullGoogleCandidates = filterCooldownWithFallback($fullGoogleCandidates);

    foreach (array_slice($liteGoogle, 0, 1) as $liteGm) {
        $liteGoogleCandidates[] = $buildGoogleDescriptor($liteGm, 99);
    }
}

if ($providerMode !== 'google_only' && $openrouterKey !== '') {
    $promptForOpenAi = ($mode === 'odometer')
        ? $odoPrompt
        : ($ticketSystemPrompt . "\n\nExtract all Shift4 / SkyTab POS tickets in this photo into strict JSON with top-level key 'tickets'. Output raw JSON only.");

    $orModels = (!empty($secrets['openrouterModels']) && is_array($secrets['openrouterModels']))
        ? array_values(array_diff(array_map('strval', $secrets['openrouterModels']), $deadServerModels))
        : discoverOpenRouterFreeVisionServer($openrouterKey, $trace);

    // Group up to 9 non-reasoning free vision models into chunks of 3 using OpenRouter's native 'models' fallback array!
    // When model #1 in a chunk hits HTTP 429 upstream, OpenRouter instantaneously falls through to #2 and #3 in the SAME call.
    $orChunks = array_chunk(array_slice($orModels, 0, 9), 3);
    foreach ($orChunks as $cIdx => $chunk) {
        $primaryOr = $chunk[0];
        $shortNames = array_map(static fn(string $m): string => $m === 'openrouter/free' ? 'openrouter/free' : basename($m), $chunk);
        $label = 'OpenRouter [' . implode(' → ', $shortNames) . ']';
        $orBody = [
            'model' => $primaryOr,
            'temperature' => 0,
            'max_tokens' => 2200,
            'reasoning' => ['exclude' => true],
            'messages' => [[
                'role' => 'user',
                'content' => [
                    ['type' => 'text', 'text' => $promptForOpenAi],
                    ['type' => 'image_url', 'image_url' => ['url' => "data:$mimeType;base64,$base64Data"]]
                ]
            ]]
        ];
        if (count($chunk) > 1) {
            $orBody['models'] = $chunk;
        }
        $backupCandidates[] = [
            'label' => $label,
            'modelId' => count($chunk) === 1 ? $primaryOr : '',
            'tier' => 10 + $cIdx,
            'kind' => 'openai',
            'url' => 'https://openrouter.ai/api/v1/chat/completions',
            'headers' => [
                'Content-Type: application/json',
                'Authorization: Bearer ' . $openrouterKey,
                'HTTP-Referer: https://mtsinaillc.com/delivery-zoomed/',
                'X-Title: Delivery Zoomed'
            ],
            'body' => json_encode($orBody)
        ];
    }

    $backupCandidates = filterCooldownWithFallback($backupCandidates);
}

// 7. Assemble Strict Sequential Phases for the Selected providerMode
// A later phase ONLY begins when the previous phase returned null AND count($activeHandles) === 0!
$phases = [];
if ($providerMode === 'google_only') {
    $phases[] = ['name' => 'Google Full', 'candidates' => $fullGoogleCandidates, 'staggerSec' => 8.0, 'timeoutSec' => 42];
    $phases[] = ['name' => 'Google Lite Emergency', 'candidates' => $liteGoogleCandidates, 'staggerSec' => 8.0, 'timeoutSec' => 42];
} elseif ($providerMode === 'backup_only_test') {
    $phases[] = ['name' => 'Backup Test Only', 'candidates' => $backupCandidates, 'staggerSec' => 6.0, 'timeoutSec' => 28];
} else {
    // google_then_backup: Google Primary runs to full completion/failure BEFORE any backup handle can launch!
    $phases[] = ['name' => 'Google Primary', 'candidates' => $fullGoogleCandidates, 'staggerSec' => 8.0, 'timeoutSec' => 42];
    $phases[] = ['name' => 'Sequential Backup', 'candidates' => $backupCandidates, 'staggerSec' => 6.0, 'timeoutSec' => 28];
    $phases[] = ['name' => 'Google Lite Emergency', 'candidates' => $liteGoogleCandidates, 'staggerSec' => 8.0, 'timeoutSec' => 42];
}

$winner = null;

$runPhase = static function (array $phase) use (&$trace, $tStart, $lastWinnerLabel): ?array {
    $phaseCandidates = array_values($phase['candidates']);
    if (count($phaseCandidates) === 0) {
        return null;
    }

    $staggerSec = (float) $phase['staggerSec'];
    $timeoutSec = (int) $phase['timeoutSec'];
    $phaseName = (string) $phase['name'];

    $mh = curl_multi_init();
    $activeHandles = [];
    $nextIdx = 0;
    $lastLaunchAt = 0.0;
    $phaseWinner = null;

    $launchInPhase = static function (int $idx) use (&$phaseCandidates, &$mh, &$activeHandles, &$trace, $tStart, $timeoutSec, $phaseName): void {
        $cand = $phaseCandidates[$idx];
        $ch = curl_init($cand['url']);
        curl_setopt_array($ch, [
            CURLOPT_POST => true,
            CURLOPT_HTTPHEADER => $cand['headers'],
            CURLOPT_POSTFIELDS => $cand['body'],
            CURLOPT_RETURNTRANSFER => true,
            CURLOPT_TIMEOUT => $timeoutSec,
            CURLOPT_CONNECTTIMEOUT => 6,
        ]);
        curl_multi_add_handle($mh, $ch);
        $activeHandles[(int) $ch] = ['ch' => $ch, 'cand' => $cand, 'startedAt' => microtime(true)];
        $relMs = (int) round((microtime(true) - $tStart) * 1000);
        $trace[] = "+{$relMs}ms 🚀 [{$phaseName}] launched {$cand['label']}";
    };

    $launchInPhase($nextIdx++);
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

            if ($curlErr === '' && $httpCode === 200 && trim($rawResp) !== '') {
                $outer = json_decode($rawResp, true);
                if (is_array($outer) && !empty($outer['error'])) {
                    $upErr = is_array($outer['error'])
                        ? (string) ($outer['error']['message'] ?? json_encode($outer['error']))
                        : (string) $outer['error'];
                    $trace[] = "❌ {$cand['label']} upstream error in {$elapsedMs}ms: " . substr($upErr, 0, 120);
                } else {
                    $modelText = ($cand['kind'] === 'google')
                        ? (string) ($outer['candidates'][0]['content']['parts'][0]['text'] ?? '')
                        : (string) ($outer['choices'][0]['message']['content'] ?? '');
                    $parsedJson = extractJsonFromModelText($modelText);

                    if (is_array($parsedJson)) {
                        if ($cand['kind'] === 'google' && isAllowedGoogleWinnerModel((string) $cand['modelId'])) {
                            setServerLastWinner((string) $cand['modelId']);
                        }
                        $winLabel = (string) $cand['label'];
                        if ($cand['kind'] === 'openai' && !empty($outer['model'])) {
                            $winLabel = 'OpenRouter ' . (string) $outer['model'];
                        }
                        $trace[] = "✅ {$winLabel} WON in {$elapsedMs}ms!";
                        $phaseWinner = ['modelName' => $winLabel . ' (Server Fiber)', 'parsed' => $parsedJson];
                        break 2;
                    }
                    $trace[] = "⚠️ {$cand['label']} returned invalid JSON in {$elapsedMs}ms";
                }
            } else {
                if ($lastWinnerLabel !== '' && $cand['label'] === $lastWinnerLabel) {
                    setServerLastWinner('');
                }
                if (in_array($httpCode, [401, 402, 403], true)) {
                    $provPrefix = explode(' ', (string) $cand['label'])[0];
                    setProviderBillingCooldown($provPrefix, 3600);
                }
                $isDataPolicy404 = ($httpCode === 404 && stripos($rawResp, 'data policy') !== false);
                if (
                    !$isDataPolicy404 &&
                    ($httpCode === 404 || ($httpCode === 400 && stripos($rawResp, 'invalid_model') !== false)) &&
                    !empty($cand['modelId'])
                ) {
                    markServerModelDead((string) $cand['modelId']);
                }
                $snippet = $curlErr !== '' ? $curlErr : substr(preg_replace('/\s+/', ' ', $rawResp), 0, 110);
                if ($isDataPolicy404) {
                    $snippet .= ' [Fix: enable free endpoints at openrouter.ai/settings/privacy]';
                }
                $statusTag = $curlErr !== '' ? 'TIMEOUT/NET' : "HTTP {$httpCode}";
                $trace[] = "❌ {$cand['label']} {$statusTag} in {$elapsedMs}ms: {$snippet}";
            }

            // Fast failover within the CURRENT phase only
            if ($nextIdx < count($phaseCandidates)) {
                $launchInPhase($nextIdx++);
                $lastLaunchAt = microtime(true);
            }
        }

        // Stagger launch next candidate within the CURRENT phase after 8.0s without a winner
        if ($phaseWinner === null && $nextIdx < count($phaseCandidates) && (microtime(true) - $lastLaunchAt) >= $staggerSec) {
            $launchInPhase($nextIdx++);
            $lastLaunchAt = microtime(true);
        }

        if ($phaseWinner === null && count($activeHandles) > 0) {
            curl_multi_select($mh, 0.2);
        }
    } while ($phaseWinner === null && (count($activeHandles) > 0 || $nextIdx < count($phaseCandidates)));

    foreach ($activeHandles as $rem) {
        curl_multi_remove_handle($mh, $rem['ch']);
        curl_close($rem['ch']);
    }
    curl_multi_close($mh);

    return $phaseWinner;
};

foreach ($phases as $phase) {
    $winner = $runPhase($phase);
    if ($winner !== null) {
        break;
    }
}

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
    'error' => 'All vision candidates failed (' . $providerMode . '): ' . implode(' | ', $trace),
    'elapsedMs' => $totalMs,
    'trace' => $trace
]);
