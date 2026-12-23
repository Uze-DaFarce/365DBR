import React, { useState } from 'react';

/**
 * Ultra-compact icon-only Voice Picker trigger (zero topbar text badges)
 * + streamlined popover with a '?' toggle for help & offline storage management.
 */
export const VoicePicker = React.memo(function VoicePicker({
  tiers,
  tierId,
  voiceByTier,
  isOpen,
  setIsOpen,
  downloadState,
  ttsError,
  onSelectTierAndVoice,
  onDownloadAndPlay,
  onCancelDownload,
  onRemoveVoice,
}) {
  const [showHelp, setShowHelp] = useState(false);
  const handleCancelDownload = onCancelDownload || downloadState?.cancel;

  if (!tiers || tiers.length === 0) return null;

  const activeTier = tiers.find((t) => t.id === tierId) || tiers[0];
  const activeVoiceId =
    voiceByTier?.[activeTier.id] || activeTier.selectedVoiceId || activeTier.defaultVoice;
  const activeVoice =
    activeTier.voices?.find((v) => v.id === activeVoiceId) || activeTier.voices?.[0];

  const shortVoiceName = (label) => String(label || '').split('(')[0].trim();
  const shortSize = (sz) => String(sz || '').replace(/\s*MB/i, 'M');

  const cachedVoices = [];
  for (const t of tiers) {
    if (!t.isNeural) continue;
    for (const v of t.voices || []) {
      if (v.cached) cachedVoices.push({ tierId: t.id, tierLabel: t.label, voice: v });
    }
  }

  return (
    <div className="relative flex items-center ml-0.5 shrink-0 print:hidden">
      <button
        type="button"
        onClick={(e) => {
          e.currentTarget.blur();
          setIsOpen(!isOpen);
        }}
        aria-haspopup="true"
        aria-expanded={isOpen}
        aria-label="Voice Quality & Offline Audio Settings"
        title={`Voice: ${activeTier.label}${activeVoice ? ' · ' + shortVoiceName(activeVoice.label) : ''}`}
        className={`w-6 h-6 rounded-full flex items-center justify-center transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-500 border ${
          downloadState
            ? 'bg-amber-100 text-amber-700 border-amber-400 animate-pulse'
            : isOpen
            ? 'bg-stone-900 text-white border-stone-900'
            : 'bg-stone-100 hover:bg-stone-200 text-stone-700 border-stone-300'
        }`}
        style={{
          color: downloadState ? '#b45309' : isOpen ? '#ffffff' : '#292524',
          backgroundColor: downloadState ? undefined : isOpen ? '#1c1917' : '#f5f5f4',
          borderColor: downloadState ? undefined : isOpen ? '#1c1917' : '#d6d3d1',
        }}
      >
        <svg
          aria-hidden="true"
          xmlns="http://www.w3.org/2000/svg"
          width="14"
          height="14"
          style={{ width: '14px', height: '14px', display: 'block', flexShrink: 0 }}
          fill="none"
          viewBox="0 0 24 24"
          stroke={downloadState ? '#b45309' : isOpen ? '#ffffff' : '#292524'}
        >
          <path
            strokeLinecap="round"
            strokeLinejoin="round"
            strokeWidth={2.2}
            d="M15.536 8.464a5 5 0 010 7.072M11 5L6 9H2v6h4l5 4V5z"
          />
        </svg>
      </button>

      {isOpen && (
        <>
          <div className="fixed inset-0 z-40" onClick={() => setIsOpen(false)} />
          <div
            role="dialog"
            aria-label="Select Reading Voice"
            className="tts-voice-menu absolute right-0 top-full mt-1 w-64 max-w-[92vw] bg-white text-stone-900 border border-stone-200 rounded-lg shadow-xl p-2 z-50 space-y-1.5"
            style={{ width: '16rem', maxWidth: '92vw' }}
          >
            <div className="flex items-center justify-between px-1 pb-1 border-b border-stone-100">
              <span className="text-[10px] font-black uppercase tracking-wider text-stone-600">
                Voice
              </span>
              <button
                type="button"
                onClick={() => setShowHelp((v) => !v)}
                aria-expanded={showHelp}
                aria-label="Voice info and offline storage"
                title="Voice info & offline storage"
                className={`w-4 h-4 rounded-full text-[10px] font-black flex items-center justify-center border transition-colors ${
                  showHelp
                    ? 'bg-stone-900 text-white border-stone-900'
                    : 'bg-stone-100 text-stone-500 hover:text-stone-800 border-stone-300'
                }`}
                style={{
                  backgroundColor: showHelp ? '#1c1917' : '#f5f5f4',
                  color: showHelp ? '#ffffff' : '#57534e',
                  borderColor: showHelp ? '#1c1917' : '#d6d3d1',
                }}
              >
                ?
              </button>
            </div>

            {ttsError && (
              <div
                role="alert"
                data-tts-error="true"
                className="rounded bg-red-50 border border-red-200 px-2 py-1.5 text-[10px] text-red-800 leading-snug space-y-1 break-words"
                style={{ backgroundColor: '#fef2f2', borderColor: '#fecaca', color: '#991b1b', overflowWrap: 'anywhere' }}
              >
                <div className="font-semibold">{ttsError}</div>
                <div className="text-red-700/90" style={{ color: '#b91c1c' }}>
                  Try Natural or Standard voice. Add ?ttsdebug=1 to the URL to copy diagnostics.
                </div>
              </div>
            )}

            <div className="space-y-1">
              {tiers.map((tier) => {
                const selectedVid =
                  voiceByTier?.[tier.id] || tier.selectedVoiceId || tier.defaultVoice;
                const currentVoice =
                  tier.voices?.find((v) => v.id === selectedVid) || tier.voices?.[0];
                const isTierSelected = tier.id === activeTier.id;
                const isDownloadingThis =
                  downloadState &&
                  downloadState.tierId === tier.id &&
                  downloadState.voiceId === currentVoice?.id;
                const compactTierLabel =
                  tier.id === 'studio_webgpu'
                    ? 'Studio GPU'
                    : tier.id === 'studio_q8'
                    ? 'Studio AI'
                    : tier.id === 'natural'
                    ? 'Natural'
                    : 'Standard';

                return (
                  <div
                    key={tier.id}
                    data-tts-tier={tier.id}
                    className={`rounded-md border px-2 py-1.5 transition-colors ${
                      isTierSelected
                        ? 'border-amber-500 bg-amber-50/60'
                        : 'border-stone-200/80 bg-stone-50/40 hover:border-stone-300'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-1.5">
                      <div className="flex items-center gap-1.5 min-w-0 flex-1">
                        <span
                          className={`w-1.5 h-1.5 rounded-full shrink-0 ${
                            isTierSelected ? 'bg-amber-600' : 'bg-stone-300'
                          }`}
                        />
                        <span className="text-[11px] font-bold text-stone-900 shrink-0">
                          {compactTierLabel}
                        </span>
                        {tier.isNeural && tier.voices && tier.voices.length > 1 && (
                          <select
                            aria-label={`${tier.label} speaker`}
                            value={currentVoice?.id || ''}
                            onChange={(e) => {
                              const nextVid = e.target.value;
                              const nextObj = tier.voices.find((v) => v.id === nextVid);
                              onDownloadAndPlay(tier.id, nextVid, !!nextObj?.cached);
                            }}
                            className="min-w-0 flex-1 text-[10px] font-semibold bg-white text-stone-700 border border-stone-200 rounded px-1 py-0.5 focus:outline-none focus:ring-1 focus:ring-amber-500 truncate"
                          >
                            {tier.voices.map((v) => (
                              <option key={v.id} value={v.id}>
                                {shortVoiceName(v.label)}{v.cached ? ' ✓' : ''}
                              </option>
                            ))}
                          </select>
                        )}
                      </div>

                      <span
                        hidden
                        data-tts-cache-status={currentVoice?.cached ? 'cached' : 'uncached'}
                      />

                      {isDownloadingThis ? (
                        <button
                          type="button"
                          data-tts-cancel-download="true"
                          aria-label="Cancel voice download"
                          title="Cancel download"
                          onClick={() => handleCancelDownload?.()}
                          className="shrink-0 px-1.5 py-0.5 rounded text-[10px] font-black uppercase tracking-tight bg-red-600 text-white hover:bg-red-700 transition-colors"
                          style={{ backgroundColor: '#dc2626', color: '#ffffff' }}
                        >
                          {`✕ ${downloadState.percent}%`}
                        </button>
                      ) : currentVoice?.cached ? (
                        <button
                          type="button"
                          onClick={() => onDownloadAndPlay(tier.id, currentVoice.id, true)}
                          className={`shrink-0 px-2 py-0.5 rounded text-[10px] font-black uppercase tracking-tight transition-colors ${
                            isTierSelected
                              ? 'bg-stone-900 text-white'
                              : 'bg-stone-200 text-stone-700 hover:bg-stone-300'
                          }`}
                        >
                          {isTierSelected ? 'Play' : 'Use'}
                        </button>
                      ) : (
                        <button
                          type="button"
                          onClick={() => onDownloadAndPlay(tier.id, currentVoice.id, false)}
                          title={`One-time offline download (~${currentVoice?.sizeLabel})`}
                          className="shrink-0 px-1.5 py-0.5 rounded text-[10px] font-black uppercase tracking-tight bg-amber-600 text-white hover:bg-amber-700 transition-colors"
                        >
                          {`⬇ ${shortSize(currentVoice?.sizeLabel)}`}
                        </button>
                      )}
                    </div>

                    {isDownloadingThis && (
                      <div
                        className="mt-1 w-full h-1 bg-stone-200 rounded-full overflow-hidden"
                        style={{ height: '4px', backgroundColor: '#e7e5e4' }}
                      >
                        <div
                          className="h-full bg-amber-600 transition-all duration-100"
                          style={{ width: `${downloadState.percent}%`, height: '100%', backgroundColor: '#d97706' }}
                        />
                      </div>
                    )}
                  </div>
                );
              })}
            </div>

            {showHelp && (
              <div className="pt-1.5 border-t border-stone-200 text-[10px] text-stone-600 space-y-1.5 leading-snug">
                <p>
                  <strong>Natural</strong> (fast CPU) and <strong>Studio AI</strong> (audiobook quality) download once and work offline across 365DBR &amp; Foundations.
                </p>
                {cachedVoices.length > 0 && (
                  <div className="space-y-1">
                    <div className="font-bold text-stone-500 uppercase text-[9px]">
                      Saved Offline Voices
                    </div>
                    {cachedVoices.map(({ tierId: tId, tierLabel, voice }) => (
                      <div
                        key={`${tId}-${voice.id}`}
                        className="flex items-center justify-between bg-stone-50 rounded px-1.5 py-0.5"
                      >
                        <span className="truncate">
                          {shortVoiceName(voice.label)} ({tierLabel.replace(' Voice', '')})
                        </span>
                        <button
                          type="button"
                          disabled={!!downloadState}
                          onClick={() => onRemoveVoice(tId, voice.id)}
                          className="text-red-600 hover:underline font-bold ml-2 shrink-0"
                          style={{ color: '#dc2626' }}
                        >
                          Remove
                        </button>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>
        </>
      )}
    </div>
  );
});
