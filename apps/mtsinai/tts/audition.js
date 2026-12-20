import {
  createSpeechQueue,
  createTtsEngine,
  getSavedTierPref,
  getSavedVoicePref,
  resolveTtsBaseUrl,
  selectUsableEnglishVoice,
  setSavedTierPref,
  setSavedVoicePref,
} from './mts-tts.js';

const LEXICON_STRIP = [
  'Praise YHWH! Job walked blamelessly before God, and Melchizedek king of Salem blessed Abraham.',
  'Shadrach, Meshach, and Abednego stood firm before Nebuchadnezzar, while Sennacherib fell back.',
  'Jesus prayed in Gethsemane, offered Himself as our spotless Lamb, and conquered Sheol forever. Selah.',
];

const FOUNDATIONS_SAMPLE = [
  'Point 5. He is the Trinity—one God in essence, eternally existing in three distinct Persons: Father, Son, and Holy Spirit.',
  'Deuteronomy chapter 6, verse 4. Hear, O Israel! YHWH is our God, YHWH is one!',
  'John chapter 1, verse 1. In the beginning was the Word, and the Word was with God, and the Word was God.',
];

const textEl = document.getElementById('audition-text');
const statusEl = document.getElementById('status-line');
const perfEl = document.getElementById('perf-line');
const tiersEl = document.getElementById('tiers-container');
const btnPause = document.getElementById('btn-pause');
const btnResume = document.getElementById('btn-resume');
const btnStop = document.getElementById('btn-stop');

let activeTierId = getSavedTierPref() || 'natural';
let activeVoiceByTier = {};
let currentQueueItems = LEXICON_STRIP.slice();
let deviceVoice = null;

const engine = createTtsEngine({ baseUrl: resolveTtsBaseUrl() });

const queue = createSpeechQueue({
  engine,
  getTier: () => activeTierId,
  getVoice: (t) => activeVoiceByTier[t] || null,
  getDeviceVoice: () => deviceVoice,
  rate: 0.96,
  lookahead: 2,
  onStatusChange: (st) => {
    statusEl.textContent = `Status: ${st.toUpperCase()} (${activeTierId}${
      activeVoiceByTier[activeTierId] ? ' · ' + activeVoiceByTier[activeTierId] : ''
    })`;
    btnPause.disabled = st !== 'playing';
    btnResume.disabled = st !== 'paused';
    btnStop.disabled = st === 'stopped';
  },
  onItemStart: (item, idx) => {
    statusEl.textContent = `Playing segment ${idx + 1} of ${currentQueueItems.length}: "${String(
      item.text
    ).slice(0, 56)}…"`;
    updatePerfReadout();
  },
  onProgress: (p) => {
    statusEl.textContent = `Downloading ${p.voiceId}: ${p.percent}%`;
  },
  onPerformance: () => {
    updatePerfReadout();
  },
  onDone: () => {
    statusEl.textContent = 'Status: Finished cleanly ✓';
    updatePerfReadout();
  },
  onError: (err) => {
    statusEl.textContent = `Error: ${err?.message || err}`;
  },
});

// Expose on window for automated Playwright verification
window.__MTS_AUDITION__ = { engine, queue };

function updatePerfReadout() {
  const rtf = queue.metrics.lastRtf;
  const gap = queue.metrics.transitions.length
    ? `${queue.metrics.lastTransitionGapMs} ms`
    : '—';
  const speedStr = rtf > 0 ? `${rtf}x (${(1 / rtf).toFixed(1)}× real-time)` : '—';
  perfEl.textContent = `RTF: ${speedStr} · Last Transition Gap: ${gap}`;
}

function extractAstText(nodes) {
  if (!Array.isArray(nodes)) return '';
  let out = '';
  for (const n of nodes) {
    if (!n) continue;
    if (n.type === 'text') out += n.text || '';
    else if (Array.isArray(n.items)) out += extractAstText(n.items);
  }
  return out;
}

async function loadSeededScripture() {
  try {
    const now = new Date();
    const stampSeed =
      now.getFullYear() * 1000000 +
      (now.getMonth() + 1) * 10000 +
      now.getDate() * 100 +
      now.getHours() * 37 +
      now.getMinutes() * 13 +
      now.getSeconds();

    const chRes = await fetch('/365DBR/data/chapter_days.json');
    if (!chRes.ok) throw new Error('chapter_days.json unavailable');
    const chapterDays = await chRes.json();

    const pool = [];
    for (const [book, chs] of Object.entries(chapterDays)) {
      if (book === 'GEN') continue;
      for (const [ch, days] of Object.entries(chs)) {
        if (Array.isArray(days) && days.length === 1 && days[0] !== '0101') {
          pool.push({ book, ch, day: days[0] });
        }
      }
    }
    const pick = pool[stampSeed % pool.length];
    const mapRes = await fetch(`/365DBR/data/${pick.day}/canonical_map.json`);
    if (!mapRes.ok) throw new Error('canonical_map unavailable');
    const raw = await mapRes.json();
    const verseMap = raw.verseMap || raw;
    const prefix = `${pick.book}.${pick.ch}.`;
    const vids = Object.keys(verseMap)
      .filter((v) => v.startsWith(prefix))
      .sort((a, b) => parseInt(a.split('.')[2], 10) - parseInt(b.split('.')[2], 10));

    const startIdx = vids.length > 5 ? (stampSeed % (vids.length - 3)) + 1 : 0;
    const chosenVids = vids.slice(startIdx, startIdx + 3);
    const segments = chosenVids
      .map((vid) => {
        const block = verseMap[vid];
        const verses = block?.verses || {};
        const tr = verses.LSB || verses.LSV || verses.KJV || verses.WEB;
        const txt = extractAstText(tr).replace(/\s+/g, ' ').trim();
        return txt ? `${vid.replace(/\./g, ' ')}: ${txt}` : '';
      })
      .filter(Boolean);

    if (segments.length >= 2) {
      setQueueSegments(segments);
      return;
    }
  } catch (_) {}
  setQueueSegments(LEXICON_STRIP);
}

function setQueueSegments(segments) {
  currentQueueItems = segments.slice();
  textEl.value = segments.join('\n\n');
}

function syncTextareaToSegments() {
  const blocks = textEl.value
    .split(/\n{2,}/)
    .map((s) => s.trim())
    .filter(Boolean);
  currentQueueItems = blocks.length > 0 ? blocks : [textEl.value.trim()].filter(Boolean);
}

async function renderCatalog() {
  if (typeof window !== 'undefined' && window.speechSynthesis) {
    deviceVoice = selectUsableEnglishVoice(window.speechSynthesis.getVoices());
  }

  const catalog = await engine.getTierCatalog(deviceVoice, { probeWebGPU: true });
  tiersEl.replaceChildren();

  if (!deviceVoice) {
    const note = document.createElement('div');
    note.className = 'panel';
    note.dataset.testid = 'tier1-hidden-banner';
    note.textContent =
      'Robotic Voice Guard Active: No natural OS voice detected (eSpeak / speechd rejected), so Tier 1 Device Voice is hidden.';
    tiersEl.appendChild(note);
  }

  for (const tier of catalog) {
    const savedV = getSavedVoicePref(tier.id, tier.defaultVoice);
    activeVoiceByTier[tier.id] = savedV;

    const panel = document.createElement('div');
    panel.className = 'panel';
    panel.dataset.tierId = tier.id;

    const hdr = document.createElement('div');
    hdr.className = 'row-between';

    const titleBox = document.createElement('div');
    const h2 = document.createElement('h2');
    h2.className = 'tier-title';
    h2.textContent = tier.label;
    const pSub = document.createElement('p');
    pSub.className = 'tier-sub';
    pSub.textContent = tier.subtitle;
    titleBox.append(h2, pSub);

    const hwBadge = document.createElement('span');
    hwBadge.className = `badge ${tier.requiresWebGPU ? 'gpu' : ''}`;
    hwBadge.textContent = `${tier.hardwareLabel} · ${tier.sizeLabel}`;
    hdr.append(titleBox, hwBadge);
    panel.appendChild(hdr);

    const grid = document.createElement('div');
    grid.className = 'voice-grid';

    for (const voice of tier.voices) {
      const card = document.createElement('div');
      const isSelected = getSavedTierPref() === tier.id && savedV === voice.id;
      card.className = `voice-card ${isSelected ? 'active' : ''}`;
      card.dataset.voiceId = voice.id;

      const top = document.createElement('div');
      top.className = 'row-between';
      const vName = document.createElement('div');
      vName.className = 'voice-name';
      vName.textContent = voice.label;

      const cacheBadge = document.createElement('span');
      cacheBadge.className = `badge ${voice.cached ? 'ok' : ''}`;
      cacheBadge.dataset.role = 'cache-badge';
      cacheBadge.textContent = voice.cached
        ? tier.isNeural
          ? 'Saved offline ✓'
          : 'Built-in ✓'
        : `${voice.sizeLabel} download`;
      top.append(vName, cacheBadge);

      const meta = document.createElement('div');
      meta.className = 'voice-meta';
      meta.textContent = `ID: ${voice.id} · License: ${voice.license}`;

      const progWrap = document.createElement('div');
      progWrap.className = 'progress-bar';
      progWrap.hidden = true;
      const progFill = document.createElement('div');
      progFill.className = 'progress-fill';
      progWrap.appendChild(progFill);

      const actions = document.createElement('div');
      actions.className = 'row';

      const playBtn = document.createElement('button');
      playBtn.type = 'button';
      playBtn.className = 'primary';
      playBtn.dataset.action = 'play';
      playBtn.textContent = '▶ Audition';
      playBtn.addEventListener('click', async () => {
        syncTextareaToSegments();
        activeTierId = tier.id;
        activeVoiceByTier[tier.id] = voice.id;
        if (tier.isNeural && !voice.cached) {
          progWrap.hidden = false;
          playBtn.disabled = true;
          try {
            await engine.download(tier.id, voice.id, (pr) => {
              progFill.style.width = `${pr.percent}%`;
              cacheBadge.textContent = `Downloading ${pr.percent}%`;
            });
            voice.cached = true;
            cacheBadge.className = 'badge ok';
            cacheBadge.textContent = 'Saved offline ✓';
          } catch (err) {
            statusEl.textContent = `Download error: ${err?.message || err}`;
            playBtn.disabled = false;
            return;
          } finally {
            progWrap.hidden = true;
            playBtn.disabled = false;
          }
        }
        queue.playFrom(
          currentQueueItems.map((txt, idx) => ({
            id: `${voice.id}-${idx}`,
            text: txt.replace(/^[A-Z0-9]{3}\s+\d+\s+\d+:\s*/, ''),
          })),
          0
        );
      });
      actions.appendChild(playBtn);

      const pickBtn = document.createElement('button');
      pickBtn.type = 'button';
      pickBtn.textContent = isSelected ? '★ Selected Default' : 'Use in 365DBR / FL';
      if (isSelected) pickBtn.classList.add('accent');
      pickBtn.addEventListener('click', () => {
        setSavedTierPref(tier.id);
        setSavedVoicePref(tier.id, voice.id);
        activeTierId = tier.id;
        activeVoiceByTier[tier.id] = voice.id;
        renderCatalog();
      });
      actions.appendChild(pickBtn);

      if (tier.isNeural && voice.cached) {
        const rmBtn = document.createElement('button');
        rmBtn.type = 'button';
        rmBtn.className = 'danger';
        rmBtn.textContent = 'Remove';
        rmBtn.addEventListener('click', async () => {
          queue.stop();
          await engine.remove(tier.id, voice.id);
          await renderCatalog();
        });
        actions.appendChild(rmBtn);
      }

      card.append(top, meta, progWrap, actions);
      grid.appendChild(card);
    }

    panel.appendChild(grid);
    tiersEl.appendChild(panel);
  }
}

document.getElementById('preset-seeded').addEventListener('click', () => loadSeededScripture());
document.getElementById('preset-lexicon').addEventListener('click', () => setQueueSegments(LEXICON_STRIP));
document.getElementById('preset-fl').addEventListener('click', () => setQueueSegments(FOUNDATIONS_SAMPLE));

btnPause.addEventListener('click', () => queue.pause());
btnResume.addEventListener('click', () => queue.resume());
btnStop.addEventListener('click', () => queue.stop());

if (typeof window !== 'undefined' && window.speechSynthesis) {
  window.speechSynthesis.addEventListener?.('voiceschanged', () => renderCatalog());
}

loadSeededScripture().then(() => renderCatalog());
