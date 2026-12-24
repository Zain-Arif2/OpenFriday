import { describe, expect, it } from 'vitest';
import { derivePageControls } from './BackgroundFridayCard';

describe('BackgroundFridayCard state logic', () => {
  it('disables page gestures when daemon owns camera and warns on double listening', () => {
    const res = derivePageControls({
      running: true,
      pid: 4242,
      voice_state: 'listening',
      gestures_enabled: true,
      camera_owner: 'daemon',
    });
    expect(res.daemonRunning).toBe(true);
    expect(res.pageGesturesDisabled).toBe(true);
    expect(res.pageGesturesNote).toContain('Background Friday');
    expect(res.pageHandsFreeDefaultOff).toBe(true);
    expect(res.handsFreeNote).toContain('already listening');
  });

  it('allows page gestures and hands-free when daemon is stopped', () => {
    const res = derivePageControls({
      running: false,
      pid: null,
      camera_owner: 'none',
    });
    expect(res.daemonRunning).toBe(false);
    expect(res.pageGesturesDisabled).toBe(false);
    expect(res.pageHandsFreeDefaultOff).toBe(false);
  });
});

