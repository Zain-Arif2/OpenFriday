import { describe, expect, it } from 'vitest';
import { derivePageControls } from './BackgroundFridayCard';

describe('BackgroundFridayCard state logic', () => {
  it('warns on double listening when daemon is running', () => {
    const res = derivePageControls({
      running: true,
      pid: 4242,
      voice_state: 'listening',
    });
    expect(res.daemonRunning).toBe(true);
    expect(res.pageHandsFreeDefaultOff).toBe(true);
    expect(res.handsFreeNote).toContain('already listening');
  });

  it('allows page hands-free when daemon is stopped', () => {
    const res = derivePageControls({
      running: false,
      pid: null,
    });
    expect(res.daemonRunning).toBe(false);
    expect(res.pageHandsFreeDefaultOff).toBe(false);
  });
});
