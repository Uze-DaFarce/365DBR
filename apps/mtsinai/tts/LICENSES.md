# Third-Party Licenses & Attributions (`/tts/`)

All runtime libraries and voice models hosted under `/tts/` cost \$0 and run 100% client-side in the user's browser without external network calls.

---

## 1. ONNX Runtime Web (`vendor/ort-1.31.1/`)
- **Package:** `onnxruntime-web@1.31.1`
- **License:** MIT License
- **Copyright:** Copyright (c) Microsoft Corporation.
- **Source:** https://github.com/microsoft/onnxruntime

---

## 2. eSpeak NG WebAssembly Phonemizer (`vendor/phonemizer-1.2.1/phonemizer.js`)
- **Package:** `phonemizer@1.2.1` (compiled from `espeak-ng`)
- **License:** GNU General Public License v3.0 (GPL-3.0)
- **Upstream Source Code:**
  - Wrapper & WebAssembly build scripts: https://github.com/xenova/phonemizer.js (tag `1.2.1`)
  - Upstream eSpeak NG C source: https://github.com/espeak-ng/espeak-ng
- **Notice:** Distributed unmodified as an independent WebAssembly grapheme-to-phoneme module under the terms of the GNU General Public License v3.0 (https://www.gnu.org/licenses/gpl-3.0.txt).

---

## 3. Kokoro-82M v1.0 ONNX & Text Normalization (`voices/kokoro-v1/` & `kokoro-phonemize.js`)
- **Model Repository:** `onnx-community/Kokoro-82M-v1.0-ONNX` (commit `1939ad2a8e416c0acfeecc08a694d14ef25f2231`, weights derived from `hexgrad/Kokoro-82M`)
- **Normalization / Splitter Adaptation:** Adapted from `kokoro-js@1.2.1` (Joshua Lochner / Xenova)
- **License:** Apache License 2.0 (https://www.apache.org/licenses/LICENSE-2.0)

---

## 4. Piper Neural Voices (`voices/piper/`)
Fetched from `rhasspy/piper-voices` (commit `8906ee338f2b6ae9049217f711d93875525f4eb6`). Each voice directory retains its verbatim upstream `MODEL_CARD`:

1. **`en_GB-cori-medium`** (`voices/piper/en_GB-cori-medium/`)
   - **Dataset:** Hi-Fi Multi-Speaker English TTS Dataset (Cori Samuel, LibriVox reader 92, https://www.openslr.org/109/)
   - **Base Model:** `hifi_tts_92`
   - **License:** **CC BY 4.0** (Attribution: Cori Samuel / LibriVox & Hi-Fi Multi-Speaker English TTS Dataset, NVIDIA Corporation)

2. **`en_US-ryan-medium`** (`voices/piper/en_US-ryan-medium/`)
   - **Dataset:** RyanSpeech (https://www.kaggle.com/datasets/roholazandie/ryanspeech)
   - **Base Model:** `rdh` (`CC0`)
   - **License:** **CC BY-NC-SA 4.0** (Non-Commercial ShareAlike)

3. **`en_US-hfc_male-medium`** (`voices/piper/en_US-hfc_male-medium/`)
   - **Dataset:** Hi-Fi-CAPTAIN (https://ast-astrec.nict.go.jp/en/release/hi-fi-captain/, National Institute of Information and Communications Technology)
   - **Base Model:** `rdh` (`CC0`)
   - **License:** **CC BY-NC-SA 4.0** (Non-Commercial ShareAlike)
