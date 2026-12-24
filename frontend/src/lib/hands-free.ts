/**
 * Shared browser hands-free wake-word logic for the /friday page.
 *
 * Mirrors `src/openjarvis/daemon/wake_word.py`:
 * - Only "friday" (plus Hindi spellings फ्राइडे / फ्रायडे) by default.
 * - Rejects incidental phrases ("it's Friday", "Friday night", "see you on Friday").
 * - "Friday" alone triggers `wake_only=true` ("Yes, sir?" + 20s follow-up window).
 * - Pauses recognition while TTS is speaking.
 * - Guards against double handling when the background daemon is already running.
 */

export type HandsFreeMode = 'OFF' | 'ON' | 'LISTENING';

export interface WakeMatchResult {
  triggered: boolean;
  command: string;
  wakeOnly: boolean;
  reason: string;
}

export const HANDS_FREE_PREFS_KEY = 'openfriday.handsFree.v1';

const LEADING_GREETING_RE = /^(?:hey|hello|hi|ok|okay|yo|हे|हेलो|ओके)[\s,;:!.\-।]+/i;
const FALSE_POSITIVE_AFTER = new Set([
  'night',
  'nights',
  'morning',
  'afternoon',
  'evening',
  'weekend',
  'sale',
  'deals',
  'mood',
  'is',
  'was',
  'will',
  'को',
  'का',
  'की',
  'के',
]);
const SLEEP_PHRASES = new Set(['stop listening', 'go to sleep', 'sleep mode']);

export function matchBrowserWakeWord(transcript: string): WakeMatchResult {
  const cleaned = (transcript || '')
    .replace(/\s+/g, ' ')
    .replace(/^[\s,;:!.\-।]+|[\s,;:!.\-।]+$/g, '');
  if (!cleaned) return { triggered: false, command: '', wakeOnly: false, reason: 'empty' };

  const candidate = cleaned.replace(LEADING_GREETING_RE, '').trim();
  const match = /^(friday|फ्राइडे|फ्रायडे)(?:[\s,;:!.\-।]+(.*))?$/i.exec(candidate);
  if (!match) return { triggered: false, command: '', wakeOnly: false, reason: 'not_at_start' };

  const rest = (match[2] || '').replace(/^[\s,;:!.\-।]+|[\s,;:!.\-।]+$/g, '').trim();
  if (!rest) return { triggered: true, command: '', wakeOnly: true, reason: 'wake_only' };

  const first = rest.split(/\s+/)[0].toLowerCase().replace(/[,.;:!?।]/g, '');
  if (FALSE_POSITIVE_AFTER.has(first)) {
    return { triggered: false, command: '', wakeOnly: false, reason: 'false_positive' };
  }

  return { triggered: true, command: rest, wakeOnly: false, reason: 'command' };
}

export function isSleepPhrase(text: string): boolean {
  const norm = (text || '')
    .trim()
    .toLowerCase()
    .replace(/[.!?,;:।]+$/g, '');
  return SLEEP_PHRASES.has(norm);
}

export function loadHandsFreeEnabled(): boolean {
  try {
    return window.localStorage.getItem(HANDS_FREE_PREFS_KEY) === 'true';
  } catch {
    return false;
  }
}

export function saveHandsFreeEnabled(enabled: boolean): void {
  try {
    window.localStorage.setItem(HANDS_FREE_PREFS_KEY, enabled ? 'true' : 'false');
  } catch {
    // Ignore storage errors in private mode.
  }
}

export class HandsFreeController {
  private enabled = false;
  private speaking = false;
  private followUpUntilMs = -Infinity;
  private readonly followUpMs: number;
  private daemonRunning = false;

  constructor(followUpMs = 20000) {
    this.followUpMs = followUpMs;
  }

  setDaemonRunning(running: boolean): void {
    this.daemonRunning = running;
  }

  shouldKeepPageOffByDefault(): boolean {
    return this.daemonRunning;
  }

  getDaemonNotice(): string {
    return this.daemonRunning ? 'Background Friday is already listening' : '';
  }

  setEnabled(enabled: boolean): void {
    this.enabled = enabled;
    if (!enabled) this.followUpUntilMs = -Infinity;
  }

  setSpeaking(speaking: boolean, nowMs: number): void {
    this.speaking = speaking;
    if (!speaking && this.enabled) {
      this.followUpUntilMs = nowMs + this.followUpMs;
    }
  }

  shouldRecognize(): boolean {
    return this.enabled && !this.speaking;
  }

  mode(nowMs: number): HandsFreeMode {
    if (!this.enabled) return 'OFF';
    if (nowMs < this.followUpUntilMs && !this.speaking) return 'LISTENING';
    return 'ON';
  }

  handleUtterance(
    transcript: string,
    nowMs: number,
  ):
    | { action: 'ignored'; reason: string }
    | { action: 'sleep' }
    | { action: 'wake_prompt'; reply: string }
    | { action: 'command'; command: string; via: 'wake_word' | 'follow_up' } {
    if (!this.enabled) return { action: 'ignored', reason: 'disabled' };
    if (this.speaking) return { action: 'ignored', reason: 'speaking_paused' };
    if (isSleepPhrase(transcript)) {
      this.setEnabled(false);
      return { action: 'sleep' };
    }
    if (nowMs < this.followUpUntilMs) {
      const cmd = transcript.trim();
      if (!cmd) return { action: 'ignored', reason: 'empty' };
      return { action: 'command', command: cmd, via: 'follow_up' };
    }
    const res = matchBrowserWakeWord(transcript);
    if (!res.triggered) return { action: 'ignored', reason: res.reason };
    if (res.wakeOnly) {
      this.followUpUntilMs = nowMs + this.followUpMs;
      return { action: 'wake_prompt', reply: 'Yes, sir?' };
    }
    return { action: 'command', command: res.command, via: 'wake_word' };
  }
}

