# Shared Self-Hosted Text-to-Speech (`/tts/`)

**Purpose:** Provide 100% self-hosted, zero-API-cost, zero-CDN neural Text-to-Speech across `mt-sin.ai` sub-applications (**365DBR**, **Foundations Library**, and **Day by Day Kids** via embedded `365DBR ?mode=kids`) on GoDaddy shared hosting.

Large WASM runtimes and `.onnx` / `.bin` voice weights under `vendor/` and `voices/` are gitignored and fetched deterministically with SHA-256 verification.

## 1. Fetch & Verify Locally

```bash
cd /home/uze/projects/monorepo

# Download all pinned runtimes & voices (or skip already-verified files)
python3 scripts/fetch_tts_assets.py

# Optional: skip the 325 MB WebGPU fp32 studio model on metered connections
python3 scripts/fetch_tts_assets.py --skip-fp32

# Offline SHA-256 + zero-CDN vendor audit
python3 scripts/fetch_tts_assets.py --verify
```

## 2. Local Dev Path Mapping

When running the monorepo local dev server from `apps/`:

```bash
cd /home/uze/projects/monorepo/apps
python3 -m http.server 8080
```

- `apps/mtsinai/tts/` is served locally at `http://localhost:8080/mtsinai/tts/`
- In production (`apps/mtsinai/` → `/public_html/`), it is served at `https://mt-sin.ai/tts/`
- `resolveTtsBaseUrl()` in `mts-tts.js` automatically selects `/mtsinai/tts/` on `localhost` / `127.0.0.1` and `/tts/` in production.

## 3. Publish to GoDaddy

Upload `apps/mtsinai/tts/` (including `.htaccess`, `manifest.json`, `mts-tts*.js`, `vendor/`, and `voices/`) to `/public_html/tts/` so `https://mt-sin.ai/tts/manifest.json` resolves cleanly.
