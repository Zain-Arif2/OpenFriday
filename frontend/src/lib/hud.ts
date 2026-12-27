/**
 * Pure helpers for the /friday sci-fi assistant HUD:
 * - Long/markdown reply splitter (main caption vs Details drawer)
 * - Speakable text builder (max 2 short sentences, zero markdown/URLs/emoji)
 * - State machine transitions and hotkey mapping
 * - Optional WebAudio UI blips (synthesized tones, OFF by default)
 */

export type HudCoreState =
  | 'idle'
  | 'listening'
  | 'thinking'
  | 'speaking'
  | 'approval'
  | 'error';

export type HudTheme = 'amber' | 'ice';
export type HudDensity = 'full' | 'minimal';

export interface HudStateSignals {
  error: boolean;
  approval: boolean;
  listening: boolean;
  speaking: boolean;
  thinking: boolean;
}

export function resolveHudState(signals: HudStateSignals): HudCoreState {
  if (signals.error) return 'error';
  if (signals.approval) return 'approval';
  if (signals.listening) return 'listening';
  if (signals.speaking) return 'speaking';
  if (signals.thinking) return 'thinking';
  return 'idle';
}

export interface HudReplySplit {
  caption: string;
  hasDetails: boolean;
  detailsMarkdown: string;
}

function stripThink(text: string): string {
  return (text || '')
    .replace(/<think>[\s\S]*?<\/think>\s*/gi, '')
    .replace(/^[\s\S]*?<\/think>\s*/i, '')
    .trim();
}

export function stripMarkdownPlain(text: string): string {
  return stripThink(text)
    .replace(/```[\s\S]*?```/g, ' ')
    .replace(/`([^`]*)`/g, '$1')
    .replace(/\[([^\]]+)\]\([^)]+\)/g, '$1')
    .replace(/https?:\/\/\S+/gi, '')
    .replace(/^\s{0,3}#{1,6}\s*/gm, '')
    .replace(/^\s*(?:[-*•]|\d+[.)])\s+/gm, '')
    .replace(/\*{1,3}|~~/g, '')
    .replace(/\|+/g, ' ')
    .replace(/[\p{Extended_Pictographic}]/gu, '')
    .replace(/\s+/g, ' ')
    .trim();
}

function splitSentences(text: string): string[] {
  const clean = text.trim();
  if (!clean) return [];
  const matches = clean.match(/[^.!?]+(?:[.!?]+|$)/g);
  return (matches ?? [clean]).map((s) => s.trim()).filter(Boolean);
}

/**
 * Split a reply into a concise clean-text HUD caption (1-2 sentences) and an
 * optional Details drawer markdown payload when the reply is long or structured.
 */
export function splitReplyForHud(rawText: string): HudReplySplit {
  const raw = stripThink(rawText);
  if (!raw) return { caption: '', hasDetails: false, detailsMarkdown: '' };

  const hasCode = /```[\s\S]*?```/.test(raw);
  const hasList = /^\s*(?:[-*•]|\d+[.)])\s+/m.test(raw);
  const hasTable = /^\s*\|.+\|\s*$/m.test(raw);
  const plain = stripMarkdownPlain(raw);
  const sentences = splitSentences(plain);
  const isLong = sentences.length > 3 || plain.length > 240;
  const hasDetails = hasCode || hasList || hasTable || isLong;

  if (!hasDetails) {
    return { caption: plain, hasDetails: false, detailsMarkdown: raw };
  }
  const short = sentences.slice(0, 2).join(' ').trim();
  const caption = short
    ? `${short} Details are on screen.`
    : 'Details are on screen.';
  return { caption, hasDetails: true, detailsMarkdown: raw };
}

/**
 * Build concise spoken text for browser TTS:
 * - Strips markdown, code blocks, URLs, emoji, and list markers
 * - Speaks at most the first 2 short sentences
 * - Appends "I've put the details on screen, {honorific}." if truncated/structured
 */
export function buildSpeakableHudText(rawText: string, honorific = 'sir'): string {
  const split = splitReplyForHud(rawText);
  const plain = stripMarkdownPlain(rawText);
  if (!plain && !split.hasDetails) return '';
  const sentences = splitSentences(plain).slice(0, 2);
  const base = sentences.join(' ').trim();
  if (split.hasDetails) {
    const suffix = `I've put the details on screen, ${honorific}.`;
    return base ? `${base} ${suffix}` : suffix;
  }
  return base;
}

export type HudHotkeyAction =
  | 'cancel'
  | 'toggle_mute'
  | 'toggle_details'
  | 'toggle_transcript'
  | 'toggle_hud'
  | 'toggle_fullscreen'
  | 'toggle_help'
  | null;

export function mapHudHotkey(
  key: string,
  options: { targetTag?: string; ctrl?: boolean; alt?: boolean; meta?: boolean } = {},
): HudHotkeyAction {
  const tag = (options.targetTag || '').toUpperCase();
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return null;
  if (options.ctrl || options.alt || options.meta) return null;
  if (key === 'Escape') return 'cancel';
  if (key === '?') return 'toggle_help';
  switch (key.toLowerCase()) {
    case 'm':
      return 'toggle_mute';
    case 'd':
      return 'toggle_details';
    case 't':
      return 'toggle_transcript';
    case 'h':
      return 'toggle_hud';
    case 'f':
      return 'toggle_fullscreen';
    default:
      return null;
  }
}

/**
 * Always call /v1/friday/command FIRST for every utterance; fall through to
 * LLM chat only when the router returns ``matched: false``.
 */
export async function dispatchFridayUtterance(
  text: string,
  deps: {
    runCommand: (text: string) => Promise<{ matched: boolean; reply?: string }>;
    sendChat: (text: string) => void;
  },
): Promise<'command' | 'chat'> {
  const trimmed = text.trim();
  if (!trimmed) return 'command';
  const result = await deps.runCommand(trimmed);
  if (result.matched) return 'command';
  deps.sendChat(trimmed);
  return 'chat';
}

export const BOOT_SEQUENCE_LINES = [
  'Voice subsystem ready',
  'Model routing online',
  'Security policy active',
  'Memory store connected',
] as const;

/** Optional tiny WebAudio UI blips (no external audio files). */
export function playUiBlip(kind: 'wake' | 'send' | 'error' | 'ok'): void {
  if (typeof window === 'undefined') return;
  const AudioCtx = window.AudioContext || (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
  if (!AudioCtx) return;
  try {
    const ctx = new AudioCtx();
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    const freqMap = { wake: 520, send: 680, ok: 780, error: 240 };
    osc.type = 'sine';
    osc.frequency.value = freqMap[kind];
    gain.gain.value = 0.03;
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start();
    osc.stop(ctx.currentTime + 0.08);
    window.setTimeout(() => void ctx.close().catch(() => {}), 140);
  } catch {
    // Audio feedback is best-effort only.
  }
}

