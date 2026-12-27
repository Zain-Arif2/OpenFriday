/**
 * Free, browser-native voice utilities for OpenFriday (/friday mode).
 * Zero paid API calls: uses Web Speech API SpeechSynthesis (TTS) and
 * SpeechRecognition / webkitSpeechRecognition (STT).
 */

export const OPENROUTER_402_MESSAGE =
  'OpenRouter audio needs paid credits - using free voice instead';

export interface VoicePrefs {
  speakerOn: boolean;
  voiceUri: string;
  rate: number;
  pitch: number;
  sttLang: string;
  useServerAudio: boolean;
}

export const DEFAULT_VOICE_PREFS: VoicePrefs = {
  speakerOn: true,
  voiceUri: '',
  rate: 1.0,
  pitch: 1.0,
  sttLang: 'en-IN',
  useServerAudio: false,
};

export function readVoicePref<T>(key: string, fallback: T): T {
  try {
    if (typeof window === 'undefined' || !window.localStorage) return fallback;
    const raw = window.localStorage.getItem(key);
    if (raw === null) return fallback;
    return JSON.parse(raw) as T;
  } catch {
    return fallback;
  }
}

export function writeVoicePref(key: string, value: unknown): void {
  try {
    if (typeof window === 'undefined' || !window.localStorage) return;
    window.localStorage.setItem(key, JSON.stringify(value));
  } catch {
    // Ignore storage quota or privacy-mode errors.
  }
}

export function isOpenRouter402Error(message: string): boolean {
  const lower = (message || '').toLowerCase();
  return (
    lower.includes('openrouter') &&
    (lower.includes('402') || lower.includes('no available credits') || lower.includes('paid credits') || lower.includes('$0.50'))
  );
}

export function toOpenRouterRoutedId(modelId: string): string {
  let raw = (modelId || '').trim();
  while (raw.startsWith('openrouter/openrouter/')) {
    raw = raw.slice('openrouter/'.length);
  }
  if (!raw || raw === 'openrouter/auto') return raw;
  const bare = raw.startsWith('openrouter/') ? raw.slice('openrouter/'.length) : raw;
  return `openrouter/${bare}`;
}

export function isProviderErrorText(text: string): boolean {
  const lower = (text || '').toLowerCase();
  if (!lower) return false;
  return (
    lower.includes('error during generation') ||
    lower.includes('client error') ||
    lower.includes('unauthorized') ||
    lower.includes('forbidden') ||
    lower.includes('401') ||
    lower.includes('402') ||
    lower.includes('403') ||
    lower.includes('404') ||
    lower.includes('429') ||
    lower.includes('503') ||
    lower.includes('sorry, an error') ||
    lower.includes('timed out') ||
    lower.includes('rate limit')
  );
}

export function mapProviderErrorForVoice(rawMessage: string): { short: string; details: string; shouldRotate: boolean } {
  const { details } = sanitizeVoiceError(rawMessage);
  const lower = String(rawMessage || '').toLowerCase();
  if (lower.includes('401') || lower.includes('403') || lower.includes('unauthorized') || lower.includes('forbidden')) {
    return {
      short: 'My connection to the model was refused, sir. Please check the API key.',
      details,
      shouldRotate: true,
    };
  }
  if (lower.includes('402') || lower.includes('no available credits') || lower.includes('paid credits')) {
    return {
      short: "That provider needs credits. I'm switching to a free model.",
      details,
      shouldRotate: true,
    };
  }
  if (lower.includes('404') || lower.includes('not found')) {
    return {
      short: "That model isn't available. Trying another free one.",
      details,
      shouldRotate: true,
    };
  }
  if (lower.includes('429') || lower.includes('503') || lower.includes('timed out') || lower.includes('rate limit')) {
    return {
      short: 'The free model is busy. Trying another.',
      details,
      shouldRotate: true,
    };
  }
  return {
    short: 'Something went wrong on my side. Details are on screen.',
    details,
    shouldRotate: false,
  };
}

export function sanitizeVoiceError(rawMessage: string): { short: string; details: string } {
  const raw = String(rawMessage || 'Voice error').trim();
  if (isOpenRouter402Error(raw)) {
    return {
      short: OPENROUTER_402_MESSAGE,
      details: OPENROUTER_402_MESSAGE,
    };
  }
  const cleaned = raw
    .replace(/;\s*response headers:.*$/i, '')
    .replace(/\b(?:cf-ray|x-generation-id|x-request-id)\s*=\s*[^\s,;]+/gi, '')
    .replace(/https?:\/\/[^\s'"<>]+/gi, '[redacted-url]')
    .replace(/bearer\s+[a-z0-9._~+/-]+=*/gi, 'Bearer [redacted]')
    .replace(/\b(?:sk-or|sk|or-v1)-[a-z0-9_-]{8,}/gi, '[redacted-key]')
    .replace(/\s+/g, ' ')
    .trim();
  const safe = cleaned || 'Voice request failed.';
  const short = safe.length > 120 ? `${safe.slice(0, 117).trimEnd()}...` : safe;
  return { short, details: safe };
}

/**
 * Split a reply into sentence-sized chunks suitable for browser SpeechSynthesis.
 * Long sentences are further split on commas/spaces so Chrome never hits its
 * ~15-second utterance cutoff bug.
 */
export function splitIntoSentences(text: string, maxChunkLength = 180): string[] {
  const normalized = (text || '').replace(/\r\n/g, '\n').replace(/\n+/g, ' ').trim();
  if (!normalized) return [];
  const rawSentences = normalized.match(/[^.!?]+(?:[.!?]+|$)/g) ?? [normalized];
  const chunks: string[] = [];

  for (const part of rawSentences) {
    const sentence = part.trim();
    if (!sentence) continue;
    if (sentence.length <= maxChunkLength) {
      chunks.push(sentence);
      continue;
    }
    let current = '';
    for (const word of sentence.split(/\s+/)) {
      if (current && current.length + word.length + 1 > maxChunkLength) {
        chunks.push(current);
        current = word;
      } else {
        current = current ? `${current} ${word}` : word;
      }
    }
    if (current) chunks.push(current);
  }
  return chunks;
}

export interface MinimalVoice {
  voiceURI: string;
  name: string;
  lang: string;
  gender?: string;
}

const FEMALE_VOICE_HINTS = [
  'female',
  'woman',
  'aria',
  'jenny',
  'libby',
  'sonia',
  'ava',
  'zira',
  'samantha',
  'victoria',
  'karen',
  'tessa',
  'amelie',
  'serena',
  'susan',
  'allison',
  'olivia',
  'helen',
  'lisa',
  'catherine',
  'fiona',
  'moira',
  'kate',
  'salli',
  'joanna',
  'kimberly',
  'ivy',
  'kendra',
  'nicole',
  'emma',
  'amy',
  'raveena',
];

export function isFemaleVoice(voice: MinimalVoice): boolean {
  const gender = voice.gender?.toLowerCase() ?? '';
  const name = voice.name.toLowerCase();
  return gender === 'female' || FEMALE_VOICE_HINTS.some((hint) => name.includes(hint));
}

/**
 * Pick a female English voice; never fall back to an unknown-gender or male voice.
 */
export function selectPreferredVoice<T extends MinimalVoice>(
  voices: T[],
  preferredUri = '',
): T | null {
  if (!voices.length) return null;
  if (preferredUri) {
    const exact = voices.find((v) => v.voiceURI === preferredUri && isFemaleVoice(v));
    if (exact) return exact;
  }
  const isEnGb = (v: T) => v.lang.toLowerCase().replace('_', '-').startsWith('en-gb');
  const isEn = (v: T) => v.lang.toLowerCase().startsWith('en');

  return (
    voices.find((v) => isFemaleVoice(v) && isEnGb(v)) ??
    voices.find((v) => isFemaleVoice(v) && isEn(v)) ??
    voices.find(isFemaleVoice) ??
    null
  );
}

export function hasBrowserSpeechSynthesis(): boolean {
  return (
    typeof window !== 'undefined' &&
    'speechSynthesis' in window &&
    typeof SpeechSynthesisUtterance !== 'undefined'
  );
}

export function loadBrowserVoices(): Promise<SpeechSynthesisVoice[]> {
  if (!hasBrowserSpeechSynthesis()) return Promise.resolve([]);
  const existing = window.speechSynthesis.getVoices();
  if (existing.length > 0) return Promise.resolve(existing);

  return new Promise((resolve) => {
    let settled = false;
    const finish = () => {
      if (settled) return;
      settled = true;
      window.speechSynthesis.removeEventListener('voiceschanged', onChanged);
      window.clearTimeout(timer);
      resolve(window.speechSynthesis.getVoices());
    };
    const onChanged = () => finish();
    const timer = window.setTimeout(finish, 1200);
    window.speechSynthesis.addEventListener('voiceschanged', onChanged);
  });
}

export interface BrowserSpeechRecognitionResultEvent {
  resultIndex: number;
  results: ArrayLike<{
    isFinal: boolean;
    length: number;
    [index: number]: { transcript: string };
  }>;
}

export interface BrowserSpeechRecognition {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  onresult: ((event: BrowserSpeechRecognitionResultEvent) => void) | null;
  onerror: ((event: { error?: string }) => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
  abort: () => void;
}

export type BrowserSpeechRecognitionCtor = new () => BrowserSpeechRecognition;

export function getSpeechRecognitionCtor(): BrowserSpeechRecognitionCtor | null {
  if (typeof window === 'undefined') return null;
  const win = window as unknown as {
    SpeechRecognition?: BrowserSpeechRecognitionCtor;
    webkitSpeechRecognition?: BrowserSpeechRecognitionCtor;
  };
  return win.SpeechRecognition || win.webkitSpeechRecognition || null;
}

export interface SpeakOptions {
  voiceUri?: string;
  rate?: number;
  pitch?: number;
  onStart?: () => void;
  onEnd?: () => void;
  onBoundary?: () => void;
  onUnavailable?: (note: string) => void;
}

let activeSpeakToken = 0;
let keepAliveTimer: number | null = null;

export function stopBrowserSpeech(): void {
  activeSpeakToken += 1;
  if (keepAliveTimer !== null) {
    window.clearInterval(keepAliveTimer);
    keepAliveTimer = null;
  }
  if (hasBrowserSpeechSynthesis()) {
    try {
      window.speechSynthesis.cancel();
    } catch {
      // Ignore cancel errors from browsers with inactive speech queues.
    }
  }
}

export async function speakWithBrowser(
  text: string,
  options: SpeakOptions = {},
): Promise<void> {
  if (!hasBrowserSpeechSynthesis()) {
    options.onUnavailable?.('Browser speech synthesis is unavailable in this browser.');
    options.onEnd?.();
    return;
  }
  const chunks = splitIntoSentences(text);
  if (!chunks.length) {
    options.onEnd?.();
    return;
  }

  stopBrowserSpeech();
  const mine = activeSpeakToken;
  const voices = await loadBrowserVoices();
  if (mine !== activeSpeakToken) return;
  if (!voices.length) {
    options.onUnavailable?.('No browser voices are installed on this device.');
  }
  const selectedVoice = selectPreferredVoice(voices, options.voiceUri);
  if (!selectedVoice) {
    options.onUnavailable?.('No female browser voice is available on this device.');
    return;
  }

  // Chrome pauses long utterances after ~15s; periodic resume prevents cutoffs.
  keepAliveTimer = window.setInterval(() => {
    if (mine !== activeSpeakToken) {
      if (keepAliveTimer !== null) window.clearInterval(keepAliveTimer);
      keepAliveTimer = null;
      return;
    }
    try {
      if (window.speechSynthesis.speaking && !window.speechSynthesis.paused) {
        window.speechSynthesis.pause();
        window.speechSynthesis.resume();
      }
    } catch {
      // Keep-alive is best-effort.
    }
  }, 10000);

  options.onStart?.();
  try {
    for (const chunk of chunks) {
      if (mine !== activeSpeakToken) return;
      await new Promise<void>((resolve) => {
        const utterance = new SpeechSynthesisUtterance(chunk);
        if (selectedVoice) {
          utterance.voice = selectedVoice;
          utterance.lang = selectedVoice.lang;
        } else {
          utterance.lang = 'en-GB';
        }
        utterance.rate = Math.max(0.5, Math.min(2, options.rate ?? 1.0));
        utterance.pitch = Math.max(0.5, Math.min(2, options.pitch ?? 1.0));
        utterance.onboundary = () => options.onBoundary?.();
        utterance.onend = () => resolve();
        utterance.onerror = () => resolve();
        window.speechSynthesis.speak(utterance);
      });
    }
  } finally {
    if (mine === activeSpeakToken) {
      if (keepAliveTimer !== null) {
        window.clearInterval(keepAliveTimer);
        keepAliveTimer = null;
      }
      options.onEnd?.();
    }
  }
}

