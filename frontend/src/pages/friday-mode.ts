import type { OrbState } from '../components/Orb/orb-state';

export const FRIDAY_MODE_ROUTE = '/friday';

export interface FridayModeSignals {
  listening: boolean;
  thinking: boolean;
  speaking: boolean;
  error: boolean;
  offline: boolean;
  muted: boolean;
}

export function resolveFridayModeState(signals: FridayModeSignals): OrbState {
  if (signals.error) return 'error';
  if (signals.listening) return 'listening';
  if (signals.speaking) return 'speaking';
  if (signals.thinking) return 'thinking';
  if (signals.offline) return 'offline';
  if (signals.muted) return 'muted';
  return 'idle';
}

export function truncateReply(text: string, maxLines = 3, lineLength = 78): { text: string; truncated: boolean } {
  const wrapped = text.trim().split(/\r?\n/).flatMap((paragraph) => {
    const words = paragraph.split(/\s+/).filter(Boolean);
    const lines: string[] = [];
    let line = '';
    for (const word of words) {
      if (line && line.length + word.length + 1 > lineLength) {
        lines.push(line);
        line = word;
      } else {
        line = line ? `${line} ${word}` : word;
      }
    }
    if (line) lines.push(line);
    return lines;
  });
  if (wrapped.length <= maxLines) return { text: text.trim(), truncated: false };
  return { text: wrapped.slice(0, maxLines).join('\n'), truncated: true };
}

export function waveformHeights(level: number, bars = 28, reducedMotion = false): number[] {
  const bounded = Math.max(0, Math.min(1, level));
  return Array.from({ length: bars }, (_, index) => {
    const shape = 0.18 + Math.abs(Math.sin((index + 1) * 0.61)) * 0.82;
    const height = 5 + bounded * 25 * shape;
    return reducedMotion ? Math.round(height) : height;
  });
}

export function shouldOpenFridayModeAtStartup(pathname: string, enabled: boolean): boolean {
  return enabled && (pathname === '/' || pathname === '');
}

export function fridayModeExitPath(): string {
  return '/';
}

export function shouldAnimateFridayMode(reducedMotion: boolean, hidden: boolean): boolean {
  return !reducedMotion && !hidden;
}
