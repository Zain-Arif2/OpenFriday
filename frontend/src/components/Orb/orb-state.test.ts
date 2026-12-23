import { describe, expect, it } from 'vitest';
import { resolveOrbState, shouldAnimateOrb } from './orb-state';

const idle = { listening: false, thinking: false, speaking: false, error: false, offline: false };

describe('Friday orb state machine', () => {
  it('starts idle and follows recording, request, and TTS events', () => {
    expect(resolveOrbState(idle)).toBe('idle');
    expect(resolveOrbState({ ...idle, listening: true })).toBe('listening');
    expect(resolveOrbState({ ...idle, thinking: true })).toBe('thinking');
    expect(resolveOrbState({ ...idle, speaking: true })).toBe('speaking');
  });

  it('prioritizes an error and dims when voice is unavailable', () => {
    expect(resolveOrbState({ ...idle, error: true, thinking: true })).toBe('error');
    expect(resolveOrbState({ ...idle, offline: true })).toBe('offline');
  });

  it('keeps motion disabled for reduced-motion users and hidden tabs', () => {
    expect(shouldAnimateOrb(true, false)).toBe(false);
    expect(shouldAnimateOrb(false, true)).toBe(false);
    expect(shouldAnimateOrb(false, false)).toBe(true);
  });
});
