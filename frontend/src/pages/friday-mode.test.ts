import { describe, expect, it } from 'vitest';
import {
  FRIDAY_MODE_ROUTE,
  fridayModeExitPath,
  resolveFridayModeState,
  shouldAnimateFridayMode,
  shouldOpenFridayModeAtStartup,
  truncateReply,
  waveformHeights,
} from './friday-mode';

const idle = { listening: false, thinking: false, speaking: false, error: false, offline: false, muted: false };

describe('Friday mode view helpers', () => {
  it('maps real UI events to the matching assistant state', () => {
    expect(resolveFridayModeState(idle)).toBe('idle');
    expect(resolveFridayModeState({ ...idle, listening: true })).toBe('listening');
    expect(resolveFridayModeState({ ...idle, thinking: true })).toBe('thinking');
    expect(resolveFridayModeState({ ...idle, speaking: true })).toBe('speaking');
    expect(resolveFridayModeState({ ...idle, offline: true })).toBe('offline');
    expect(resolveFridayModeState({ ...idle, muted: true })).toBe('muted');
    expect(resolveFridayModeState({ ...idle, error: true, thinking: true })).toBe('error');
  });

  it('maps levels to a fixed count of bounded waveform bars', () => {
    const quiet = waveformHeights(0, 28);
    const loud = waveformHeights(1, 28);
    expect(quiet).toHaveLength(28);
    expect(Math.max(...loud)).toBeGreaterThan(Math.max(...quiet));
    expect(waveformHeights(5, 2)).toEqual(waveformHeights(1, 2));
  });

  it('truncates long replies at a line boundary', () => {
    expect(truncateReply('one\ntwo\nthree\nfour')).toEqual({
      text: 'one\ntwo\nthree',
      truncated: true,
    });
    expect(truncateReply('one\ntwo').truncated).toBe(false);
    expect(truncateReply('word '.repeat(100)).truncated).toBe(true);
  });

  it('enters from the root only when the default setting is enabled and exits to chat', () => {
    expect(shouldOpenFridayModeAtStartup('/', true)).toBe(true);
    expect(shouldOpenFridayModeAtStartup('/', false)).toBe(false);
    expect(shouldOpenFridayModeAtStartup('/settings', true)).toBe(false);
    expect(FRIDAY_MODE_ROUTE).toBe('/friday');
    expect(fridayModeExitPath()).toBe('/');
  });

  it('keeps reduced-motion preference explicit for static visual updates', () => {
    expect(shouldAnimateFridayMode(true, false)).toBe(false);
    expect(shouldAnimateFridayMode(false, true)).toBe(false);
    expect(shouldAnimateFridayMode(false, false)).toBe(true);
    expect(waveformHeights(0.5, 8, true)).toEqual(waveformHeights(0.5, 8, true));
  });
});
