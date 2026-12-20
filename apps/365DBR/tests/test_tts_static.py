import json
import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
TTS_DIR = REPO_ROOT / "apps" / "mtsinai" / "tts"
ROOT_HTACCESS = REPO_ROOT / "apps" / "mtsinai" / ".htaccess"
DBR_HTACCESS = REPO_ROOT / "apps" / "365DBR" / ".htaccess"


def test_tts_manifest_schema_and_immutable_pins() -> None:
    manifest = json.loads((TTS_DIR / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["version"] == 1
    assert manifest["cacheName"] == "mts-tts-v1"

    tiers = manifest["tiers"]
    assert set(tiers.keys()) == {"natural", "studio_q8", "studio_webgpu"}
    assert tiers["studio_webgpu"]["requiresWebGPU"] is True

    sha_re = re.compile(r"^[0-9a-f]{64}$")
    for tb in manifest["npmTarballs"].values():
        assert sha_re.match(tb["sha256"])
        assert tb["bytes"] > 0

    for tier in tiers.values():
        all_files = list(tier.get("sharedFiles", []))
        for v in tier["voices"].values():
            all_files.extend(v["files"])
        for f in all_files:
            assert sha_re.match(f["sha256"]), f"Invalid sha256 in {f['path']}"
            assert f["bytes"] > 0
            assert "/resolve/main/" not in f["url"], f"Mutable URL forbidden: {f['url']}"


def test_tts_htaccess_scoped_security_and_caching() -> None:
    ht = (TTS_DIR / ".htaccess").read_text(encoding="utf-8")
    assert "AddType application/wasm .wasm" in ht
    assert "AddType application/octet-stream .onnx .bin" in ht
    assert '<Files "mts-tts-worker.js">' in ht
    assert "'wasm-unsafe-eval'" in ht
    assert "max-age=31536000, immutable" in ht
    assert "TTS_CORS" in ht

    # Ensure root and 365DBR .htaccess did NOT gain page-level 'wasm-unsafe-eval'
    assert "'wasm-unsafe-eval'" not in ROOT_HTACCESS.read_text(encoding="utf-8")
    assert "'wasm-unsafe-eval'" not in DBR_HTACCESS.read_text(encoding="utf-8")


def test_offline_asset_verification_and_gitignore() -> None:
    res = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "fetch_tts_assets.py"), "--verify"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert res.returncode == 0, f"fetch_tts_assets.py --verify failed:\n{res.stderr or res.stdout}"

    # Ensure large vendor/ and voices/ binaries are gitignored
    ig = subprocess.run(
        ["git", "check-ignore", "apps/mtsinai/tts/vendor/", "apps/mtsinai/tts/voices/"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=10,
    )
    assert ig.returncode == 0, "apps/mtsinai/tts/vendor/ and voices/ must be gitignored"
