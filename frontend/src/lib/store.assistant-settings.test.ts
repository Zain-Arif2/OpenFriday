import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

class MemoryStorage {
  private values = new Map<string, string>();
  getItem(key: string) { return this.values.get(key) ?? null; }
  setItem(key: string, value: string) { this.values.set(key, String(value)); }
}

beforeEach(() => {
  vi.resetModules();
  (globalThis as unknown as { localStorage: MemoryStorage }).localStorage = new MemoryStorage();
});

afterEach(() => {
  (globalThis as unknown as { localStorage?: MemoryStorage }).localStorage = undefined;
});

describe('assistant UI settings', () => {
  it('persists orb, push-to-talk, voice, and safety preferences locally', async () => {
    const { useAppStore } = await import('./store');
    useAppStore.getState().updateSettings({
      greetingEnabled: false,
      pushToTalkKey: 'Control+Alt',
      desktopLevel: 2,
      desktopAllowActions: true,
      desktopAskBeforeRisky: true,
    });

    const saved = JSON.parse(localStorage.getItem('openjarvis-settings') ?? '{}');
    expect(saved.greetingEnabled).toBe(false);
    expect(saved.pushToTalkKey).toBe('Control+Alt');
    expect(saved.desktopLevel).toBe(2);
    expect(saved.desktopAllowActions).toBe(true);
    expect(saved.desktopAskBeforeRisky).toBe(true);
  });

  it('forces risky-step confirmation on when loading old settings', async () => {
    localStorage.setItem('openjarvis-settings', JSON.stringify({ desktopAskBeforeRisky: false }));
    const { useAppStore } = await import('./store');
    expect(useAppStore.getState().settings.desktopAskBeforeRisky).toBe(true);
  });
});
