import { create } from 'zustand';
import { synthesizeFridaySpeech, synthesizeSpeech, fetchTtsHealth } from './api';
import { toSpeakableText } from './message-text';
import { loadBrowserVoices, selectPreferredVoice } from './free-voice';

export type TtsState = 'idle' | 'loading' | 'speaking';

/**
 * Voice output is a single shared resource: one utterance at a time, for the
 * whole app. The state lives in one store rather than per component, because a
 * per-component hook would give every message its own audio element -- two
 * replies would then talk over each other, and autoplay would make that the
 * normal case rather than the exception.
 */
interface TtsStore {
  state: TtsState;
  /** id of the message currently loading or speaking, if any. */
  speakingId: string | null;
  error: string | null;
  /** Message whose read-aloud attempt failed, if any. */
  errorId: string | null;
  /** null until the health probe has answered. */
  available: boolean | null;
  healthReason: string | null;
  audioLevel: number;
  /** Last message spoken by autoplay, so a re-render never repeats it. */
  autoSpokenId: string | null;
  speak: (id: string, text: string, options?: { friday?: boolean }) => Promise<string | null>;
  stop: () => void;
  ensureHealth: () => Promise<void>;
  markAutoSpoken: (id: string) => void;
}

// Playback handles are not render state -- keeping them out of the store avoids
// re-rendering every subscriber when an audio element is swapped.
let audio: HTMLAudioElement | null = null;
let objectUrl: string | null = null;
let controller: AbortController | null = null;
let token = 0;
let healthProbe: Promise<void> | null = null;
let playbackContext: AudioContext | null = null;
let levelFrame: number | null = null;

/** Only a stream ending in the active conversation may trigger autoplay. */
export function shouldAutoplayFinishedReply(
  previousStreamingConversationId: string | null,
  activeId: string | null,
  streamIsActive: boolean,
  lastMessage: { id: string; role: string } | undefined,
  autoSpokenId: string | null,
): boolean {
  return previousStreamingConversationId !== null
    && previousStreamingConversationId === activeId
    && !streamIsActive
    && lastMessage !== undefined
    && lastMessage.role === 'assistant'
    && lastMessage.id !== autoSpokenId;
}

function teardown(): void {
  if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
    try {
      window.speechSynthesis.cancel();
    } catch {
      // Ignore browser speech synthesis cancellation errors.
    }
  }
  if (levelFrame !== null) window.cancelAnimationFrame(levelFrame);
  levelFrame = null;
  if (playbackContext) {
    void playbackContext.close().catch(() => {});
    playbackContext = null;
  }
  if (audio) {
    // Detach first: clearing src re-runs the media load algorithm, which fails
    // on an empty source and dispatches an `error` event. With the handler
    // still attached that surfaces as a bogus "Playback failed" after every
    // successful utterance.
    audio.onended = null;
    audio.onerror = null;
    audio.pause();
    audio.src = '';
    audio = null;
  }
  if (objectUrl) {
    URL.revokeObjectURL(objectUrl);
    objectUrl = null;
  }
  if (controller) {
    controller.abort();
    controller = null;
  }
}

export const useTtsStore = create<TtsStore>((set, get) => ({
  state: 'idle',
  speakingId: null,
  error: null,
  errorId: null,
  available: null,
  healthReason: null,
  audioLevel: 0,
  autoSpokenId: null,

  ensureHealth: () => {
    if (healthProbe) return healthProbe;
    healthProbe = fetchTtsHealth()
      .then((health) => {
        set({ available: health.available, healthReason: health.reason ?? null });
        if (!health.available) healthProbe = null;
      })
      .catch(() => {
        set({ available: false, healthReason: 'Could not reach the speech server.' });
        healthProbe = null;
      });
    return healthProbe;
  },

  markAutoSpoken: (id: string) => set({ autoSpokenId: id }),

  speak: async (id: string, text: string, options = {}) => {
    const trimmed = toSpeakableText(text);
    if (!trimmed) return null;
    const friday = Boolean(options.friday);

    // Bump before teardown so a synthesis still in flight is both aborted and
    // fenced off by the token, even if the abort loses the race.
    token += 1;
    const mine = token;
    teardown();
    set({ state: 'loading', speakingId: id, error: null, errorId: null });

    const ac = new AbortController();
    controller = ac;

    try {
      const synthesis = friday
        ? await synthesizeFridaySpeech(trimmed, { signal: ac.signal })
        : { audio: await synthesizeSpeech(trimmed, { signal: ac.signal }), fallbackNotice: null };
      if (mine !== token) return null;

      const url = URL.createObjectURL(synthesis.audio);
      objectUrl = url;
      const el = new Audio(url);
      audio = el;

      try {
        playbackContext = new AudioContext();
        const analyser = playbackContext.createAnalyser();
        analyser.fftSize = 256;
        playbackContext.createMediaElementSource(el).connect(analyser);
        analyser.connect(playbackContext.destination);
        const samples = new Uint8Array(analyser.fftSize);
        const sampleLevel = () => {
          if (!playbackContext || document.hidden) {
            levelFrame = null;
            return;
          }
          analyser.getByteTimeDomainData(samples);
          let energy = 0;
          for (const sample of samples) energy += (sample - 128) ** 2;
          set({ audioLevel: Math.min(1, Math.sqrt(energy / samples.length) / 48) });
          levelFrame = window.requestAnimationFrame(sampleLevel);
        };
        levelFrame = window.requestAnimationFrame(sampleLevel);
      } catch {
        // Playback uses the orb's procedural ripple when audio analysis is unavailable.
      }

      el.onended = () => {
        if (mine !== token) return;
        teardown();
        set({ state: 'idle', speakingId: null, audioLevel: 0 });
      };
      el.onerror = () => {
        if (mine !== token) return;
        teardown();
        set({ state: 'idle', speakingId: null, audioLevel: 0, error: 'Playback failed', errorId: id });
      };

      if (playbackContext?.state === 'suspended') await playbackContext.resume();
      await el.play();
      if (mine === token) set({ state: 'speaking', speakingId: id });
      return synthesis.fallbackNotice;
    } catch (err) {
      if (mine !== token) return null;
      if (err instanceof DOMException && err.name === 'AbortError') return null;
      // Free browser fallback when no server/cloud TTS backend is available.
      if (typeof window !== 'undefined' && 'speechSynthesis' in window && typeof SpeechSynthesisUtterance !== 'undefined') {
        try {
          const utterance = new SpeechSynthesisUtterance(trimmed);
          const voice = selectPreferredVoice(await loadBrowserVoices());
          if (!voice) throw new Error('No female browser voice is available.');
          utterance.voice = voice;
          utterance.onend = () => {
            if (mine !== token) return;
            set({ state: 'idle', speakingId: null, audioLevel: 0 });
          };
          utterance.onerror = () => {
            if (mine !== token) return;
            set({ state: 'idle', speakingId: null, audioLevel: 0, error: 'Browser speech synthesis failed', errorId: id });
          };
          set({ state: 'speaking', speakingId: id, error: null, errorId: null });
          window.speechSynthesis.cancel();
          window.speechSynthesis.speak(utterance);
          return friday
            ? 'Online speech is unavailable; using a female browser voice.'
            : null;
        } catch {
          // Fall through to reporting the original error.
        }
      }
      teardown();
      set({
        state: 'idle',
        speakingId: null,
        audioLevel: 0,
        error: err instanceof Error ? err.message : 'Speech synthesis failed',
        errorId: id,
      });
      return null;
    }
  },

  stop: () => {
    token += 1;
    teardown();
    set({ state: 'idle', speakingId: null, audioLevel: 0, error: null, errorId: null });
  },
}));

/** Test seam: reset module-level playback handles between cases. */
export function __resetTtsForTests(): void {
  teardown();
  token = 0;
  healthProbe = null;
  useTtsStore.setState({
    state: 'idle',
    speakingId: null,
    error: null,
    errorId: null,
    available: null,
    healthReason: null,
    audioLevel: 0,
    autoSpokenId: null,
  });
}
