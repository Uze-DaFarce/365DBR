import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  createSpeechQueue,
  createTtsEngine,
  getSavedTierPref,
  getSavedVoicePref,
  resolveTtsBaseUrl,
  selectUsableEnglishVoice,
  setSavedTierPref,
  setSavedVoicePref,
  supportsNeuralTts,
} from '../../mtsinai/tts/mts-tts.js';

/**
 * Shared React hook driving Tier 1 (non-robotic OS voice) and Tiers 2–4
 * (self-hosted Piper WASM, Kokoro-82M q8 WASM, Kokoro-82M fp32 WebGPU)
 * with gapless N+1 lookahead synthesis across 365DBR index.jsx and bible.jsx.
 */
export function useVoiceEngine({ onVerseStart, onPlaybackEnd, getNextItems = null, disabled = false } = {}) {
  const [usableDeviceVoice, setUsableDeviceVoice] = useState(() =>
    typeof window !== 'undefined' && window.speechSynthesis
      ? selectUsableEnglishVoice(window.speechSynthesis.getVoices())
      : null
  );
  const usableDeviceVoiceRef = useRef(usableDeviceVoice);
  useEffect(() => {
    usableDeviceVoiceRef.current = usableDeviceVoice;
  }, [usableDeviceVoice]);

  const [tiers, setTiers] = useState([]);
  const [tierId, setTierId] = useState(() => getSavedTierPref() || '');
  const tierIdRef = useRef(tierId);
  useEffect(() => {
    tierIdRef.current = tierId;
  }, [tierId]);

  const [voiceByTier, setVoiceByTier] = useState({});
  const voiceByTierRef = useRef(voiceByTier);
  useEffect(() => {
    voiceByTierRef.current = voiceByTier;
  }, [voiceByTier]);

  const [playbackStatus, setPlaybackStatus] = useState('stopped'); // 'stopped' | 'loading' | 'playing' | 'paused'
  const playbackStatusRef = useRef(playbackStatus);
  useEffect(() => {
    playbackStatusRef.current = playbackStatus;
  }, [playbackStatus]);

  const [isPickerOpen, setIsPickerOpen] = useState(false);
  const [downloadState, setDownloadState] = useState(null); // { tierId, voiceId, percent }
  const [lastRtf, setLastRtf] = useState(0);
  const [ttsError, setTtsError] = useState(null);

  const onVerseStartRef = useRef(onVerseStart);
  const onPlaybackEndRef = useRef(onPlaybackEnd);
  const getNextItemsRef = useRef(getNextItems);
  useEffect(() => {
    onVerseStartRef.current = onVerseStart;
    onPlaybackEndRef.current = onPlaybackEnd;
    getNextItemsRef.current = getNextItems;
  }, [onVerseStart, onPlaybackEnd, getNextItems]);

  const engineRef = useRef(null);
  const queueRef = useRef(null);

  if (!engineRef.current && !disabled && typeof window !== 'undefined') {
    engineRef.current = createTtsEngine({ baseUrl: resolveTtsBaseUrl() });
  }

  if (!queueRef.current && !disabled && typeof window !== 'undefined') {
    queueRef.current = createSpeechQueue({
      engine: engineRef.current,
      getTier: () => tierIdRef.current || (usableDeviceVoiceRef.current ? 'device' : 'studio_q8'),
      getVoice: (t) => voiceByTierRef.current[t] || getSavedVoicePref(t, null),
      getDeviceVoice: () => usableDeviceVoiceRef.current,
      getNextItems: (lastItem) =>
        typeof getNextItemsRef.current === 'function' ? getNextItemsRef.current(lastItem) : null,
      rate: 0.95,
      lookahead: 2,
      onStatusChange: (next) => {
        setPlaybackStatus(next);
        if (next === 'stopped') {
          onPlaybackEndRef.current?.();
        }
      },
      onItemStart: (item) => {
        if (item?.vid) {
          onVerseStartRef.current?.(item.vid, item);
        }
      },
      onPerformance: ({ rtf }) => {
        if (rtf > 0) setLastRtf(rtf);
      },
      onDone: () => {
        onPlaybackEndRef.current?.();
      },
      onError: (err) => {
        if (err?.message && err.message !== 'cancelled') {
          setTtsError(err.message);
        }
      },
    });
  }

  // Sync browser device voices (rejects robotic Linux eSpeak-NG)
  useEffect(() => {
    if (disabled || typeof window === 'undefined' || !window.speechSynthesis) return undefined;
    const synth = window.speechSynthesis;
    const sync = () => setUsableDeviceVoice(selectUsableEnglishVoice(synth.getVoices()));
    sync();
    synth.addEventListener?.('voiceschanged', sync);
    return () => synth.removeEventListener?.('voiceschanged', sync);
  }, [disabled]);

  const refreshCatalog = useCallback(async (probeGpu = false) => {
    if (disabled || !engineRef.current) return [];
    const list = await engineRef.current.getTierCatalog(usableDeviceVoiceRef.current, {
      probeWebGPU: probeGpu,
    });
    setTiers(list);

    const nextVoices = {};
    for (const t of list) {
      const savedV = getSavedVoicePref(t.id, t.selectedVoiceId || t.defaultVoice);
      const validV = t.voices?.some((v) => v.id === savedV)
        ? savedV
        : t.selectedVoiceId || t.defaultVoice;
      nextVoices[t.id] = validV;
    }
    voiceByTierRef.current = nextVoices;
    setVoiceByTier(nextVoices);

    setTierId((current) => {
      const saved = current || getSavedTierPref();
      if (saved && list.some((t) => t.id === saved)) return saved;
      // Prefer an already-cached neural tier if present
      const cachedNeural =
        list.find((t) => t.id === 'studio_webgpu' && t.cached) ||
        list.find((t) => t.id === 'studio_q8' && t.cached) ||
        list.find((t) => t.id === 'natural' && t.cached);
      if (cachedNeural) return cachedNeural.id;
      if (list.some((t) => t.id === 'device')) return 'device';
      return list.find((t) => t.id === 'studio_q8')?.id || list[0]?.id || '';
    });

    return list;
  }, []);

  useEffect(() => {
    if (!disabled) refreshCatalog(false);
  }, [disabled, usableDeviceVoice, refreshCatalog]);

  useEffect(() => {
    if (!disabled && isPickerOpen) {
      refreshCatalog(true);
    }
  }, [disabled, isPickerOpen, refreshCatalog]);

  useEffect(() => {
    const onStorage = (e) => {
      if (!e.key || e.key.startsWith('mts.tts.')) {
        refreshCatalog();
      }
    };
    window.addEventListener('storage', onStorage);
    return () => window.removeEventListener('storage', onStorage);
  }, [refreshCatalog]);

  useEffect(() => {
    return () => {
      queueRef.current?.dispose();
      engineRef.current?.dispose();
    };
  }, []);

  const activeTierObj = useMemo(
    () => tiers.find((t) => t.id === tierId) || tiers[0] || null,
    [tiers, tierId]
  );

  const activeVoiceId = useMemo(() => {
    if (!activeTierObj) return null;
    return voiceByTier[activeTierObj.id] || activeTierObj.selectedVoiceId || activeTierObj.defaultVoice;
  }, [activeTierObj, voiceByTier]);

  const activeVoiceObj = useMemo(() => {
    if (!activeTierObj) return null;
    return (
      activeTierObj.voices?.find((v) => v.id === activeVoiceId) ||
      activeTierObj.voices?.[0] ||
      null
    );
  }, [activeTierObj, activeVoiceId]);

  const isActiveVoiceCached = useMemo(() => {
    if (!activeTierObj) return false;
    if (!activeTierObj.isNeural) return true;
    return !!activeVoiceObj?.cached;
  }, [activeTierObj, activeVoiceObj]);

  const canListen = Boolean(usableDeviceVoice || (supportsNeuralTts() && tiers.length > 0));

  const selectTierAndVoice = useCallback((nextTierId, nextVoiceId) => {
    const prevTier = tierIdRef.current;
    const prevVoice = prevTier ? voiceByTierRef.current[prevTier] : null;
    const isChangingVoice =
      prevTier !== nextTierId || (nextVoiceId && prevVoice && prevVoice !== nextVoiceId);

    setTtsError(null);
    tierIdRef.current = nextTierId;
    setTierId(nextTierId);
    setSavedTierPref(nextTierId);
    if (nextVoiceId) {
      const nextMap = { ...voiceByTierRef.current, [nextTierId]: nextVoiceId };
      voiceByTierRef.current = nextMap;
      setVoiceByTier(nextMap);
      setSavedVoicePref(nextTierId, nextVoiceId);
    }
    // Tear down any playing/paused Web Audio buffers from the old speaker immediately
    if (isChangingVoice && playbackStatusRef.current !== 'stopped') {
      queueRef.current?.stop();
    }
  }, []);

  const downloadVoice = useCallback(
    async (targetTierId, targetVoiceId) => {
      if (!engineRef.current) return false;
      // Synchronously unlock Web Audio on user gesture before multi-second download await
      queueRef.current?.unlockAudio?.();
      // Stop any playing or paused buffers from the previous voice before downloading the new one
      if (playbackStatusRef.current !== 'stopped') {
        queueRef.current?.stop();
      }
      selectTierAndVoice(targetTierId, targetVoiceId);
      setTtsError(null);
      setDownloadState({ tierId: targetTierId, voiceId: targetVoiceId, percent: 0 });
      try {
        await engineRef.current.download(targetTierId, targetVoiceId, (pr) => {
          setDownloadState({
            tierId: targetTierId,
            voiceId: targetVoiceId,
            percent: pr.percent ?? 0,
          });
        });
        await refreshCatalog();
        return true;
      } catch (err) {
        setTtsError(err?.message || 'Voice download failed');
        return false;
      } finally {
        setDownloadState(null);
      }
    },
    [refreshCatalog, selectTierAndVoice]
  );

  const removeVoice = useCallback(
    async (targetTierId, targetVoiceId) => {
      if (!engineRef.current) return;
      if (
        playbackStatusRef.current !== 'stopped' &&
        tierIdRef.current === targetTierId &&
        voiceByTierRef.current[targetTierId] === targetVoiceId
      ) {
        queueRef.current?.stop();
      }
      await engineRef.current.remove(targetTierId, targetVoiceId);
      await refreshCatalog();
    },
    [refreshCatalog]
  );

  // Background warm-load of already-cached neural voice 900ms after mount (only when idle!)
  useEffect(() => {
    if (
      disabled ||
      downloadState ||
      playbackStatus !== 'stopped' ||
      !activeTierObj?.isNeural ||
      !isActiveVoiceCached ||
      !activeVoiceId
    ) {
      return undefined;
    }
    const timer = setTimeout(() => {
      if (playbackStatusRef.current === 'stopped') {
        engineRef.current?.load(activeTierObj.id, activeVoiceId).catch(() => {});
      }
    }, 900);
    return () => clearTimeout(timer);
  }, [disabled, downloadState, playbackStatus, activeTierObj, isActiveVoiceCached, activeVoiceId]);

  const playItems = useCallback((items, startIndex = 0, overrides = null) => {
    setTtsError(null);
    queueRef.current?.playFrom(items, startIndex, overrides);
  }, []);

  const pause = useCallback(() => {
    queueRef.current?.pause();
  }, []);

  const resume = useCallback(() => {
    queueRef.current?.resume();
  }, []);

  const stop = useCallback(() => {
    queueRef.current?.stop();
  }, []);

  return {
    canListen,
    tiers,
    tierId: activeTierObj?.id || tierId,
    activeTierObj,
    activeVoiceId,
    activeVoiceObj,
    voiceByTier,
    isActiveVoiceCached,
    playbackStatus,
    playbackStatusRef,
    isPickerOpen,
    setIsPickerOpen,
    downloadState,
    lastRtf,
    ttsError,
    selectTierAndVoice,
    downloadVoice,
    removeVoice,
    playItems,
    pause,
    resume,
    stop,
    metrics: queueRef.current?.metrics || null,
  };
}
