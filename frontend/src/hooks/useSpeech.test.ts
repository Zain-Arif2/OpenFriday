import { describe, expect, it } from 'vitest';
import { shouldStopAfterSilence } from './useSpeech';

describe('shouldStopAfterSilence', () => {
  it('does not stop before speech or before the silence threshold', () => {
    expect(shouldStopAfterSilence(false, 0, 1000)).toBe(false);
    expect(shouldStopAfterSilence(true, null, 1000)).toBe(false);
    expect(shouldStopAfterSilence(true, 200, 1099)).toBe(false);
  });

  it('stops only after 900ms of silence following speech', () => {
    expect(shouldStopAfterSilence(true, 200, 1100)).toBe(true);
  });
});
