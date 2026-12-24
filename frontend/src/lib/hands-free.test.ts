import { describe, expect, it } from 'vitest';
import {
  HANDS_FREE_PREFS_KEY,
  HandsFreeController,
  loadHandsFreeEnabled,
  matchBrowserWakeWord,
  saveHandsFreeEnabled,
} from './hands-free';

describe('matchBrowserWakeWord', () => {
  it('matches friday and rejects false positives and jarvis by default', () => {
    expect(matchBrowserWakeWord('Friday')).toEqual({
      triggered: true,
      command: '',
      wakeOnly: true,
      reason: 'wake_only',
    });
    expect(matchBrowserWakeWord('Friday tell me the weather of Lahore today').command).toBe(
      'tell me the weather of Lahore today',
    );
    expect(matchBrowserWakeWord('फ्राइडे मौसम बताओ').triggered).toBe(true);
    expect(matchBrowserWakeWord("it's Friday").triggered).toBe(false);
    expect(matchBrowserWakeWord('Friday night').triggered).toBe(false);
    expect(matchBrowserWakeWord('Jarvis open chrome').triggered).toBe(false);
  });
});

describe('HandsFreeController', () => {
  it('pauses during TTS, opens 20s follow-up, and stops on voice command', () => {
    const ctrl = new HandsFreeController(20000);
    ctrl.setEnabled(true);
    expect(ctrl.shouldRecognize()).toBe(true);

    // Bare wake word opens follow-up window
    const wake = ctrl.handleUtterance('Friday', 1000);
    expect(wake).toEqual({ action: 'wake_prompt', reply: 'Yes, sir?' });
    expect(ctrl.mode(2000)).toBe('LISTENING');
    expect(ctrl.handleUtterance('weather in Lahore', 5000)).toEqual({
      action: 'command',
      command: 'weather in Lahore',
      via: 'follow_up',
    });

    // Paused during TTS
    ctrl.setSpeaking(true, 6000);
    expect(ctrl.shouldRecognize()).toBe(false);
    expect(ctrl.handleUtterance('Friday open chrome', 6500).action).toBe('ignored');
    ctrl.setSpeaking(false, 7000);
    expect(ctrl.shouldRecognize()).toBe(true);

    // After follow-up expires, bare utterance ignored
    expect(ctrl.handleUtterance('open chrome', 30000).action).toBe('ignored');

    // "stop listening" disables hands-free
    expect(ctrl.handleUtterance('stop listening', 31000)).toEqual({ action: 'sleep' });
    expect(ctrl.mode(32000)).toBe('OFF');
  });

  it('guards against double handling when background daemon is running', () => {
    const ctrl = new HandsFreeController();
    ctrl.setDaemonRunning(true);
    expect(ctrl.shouldKeepPageOffByDefault()).toBe(true);
    expect(ctrl.getDaemonNotice()).toContain('Background Friday is already listening');
  });

  it('persists toggle safely in localStorage', () => {
    const store = new Map<string, string>();
    const prev = (globalThis as Record<string, unknown>).window;
    (globalThis as Record<string, unknown>).window = {
      localStorage: {
        getItem: (k: string) => store.get(k) ?? null,
        setItem: (k: string, v: string) => {
          store.set(k, v);
        },
        removeItem: (k: string) => {
          store.delete(k);
        },
      },
    };
    try {
      store.delete(HANDS_FREE_PREFS_KEY);
      expect(loadHandsFreeEnabled()).toBe(false);
      saveHandsFreeEnabled(true);
      expect(loadHandsFreeEnabled()).toBe(true);
    } finally {
      if (prev === undefined) delete (globalThis as Record<string, unknown>).window;
      else (globalThis as Record<string, unknown>).window = prev;
    }
  });
});

