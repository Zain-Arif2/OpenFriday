export type OrbState = 'idle' | 'listening' | 'thinking' | 'speaking' | 'error' | 'offline' | 'muted';

export interface OrbSignals {
  listening: boolean;
  thinking: boolean;
  speaking: boolean;
  error: boolean;
  offline: boolean;
}

export function resolveOrbState(signals: OrbSignals): OrbState {
  if (signals.error) return 'error';
  if (signals.listening) return 'listening';
  if (signals.speaking) return 'speaking';
  if (signals.thinking) return 'thinking';
  if (signals.offline) return 'offline';
  return 'idle';
}

export const ORB_LABELS: Record<OrbState, string> = {
  idle: 'Ready',
  listening: 'Listening',
  thinking: 'Thinking',
  speaking: 'Speaking',
  error: 'Something went wrong',
  offline: 'Voice unavailable',
  muted: 'Muted',
};

export function shouldAnimateOrb(reducedMotion: boolean, hidden: boolean): boolean {
  return !reducedMotion && !hidden;
}
