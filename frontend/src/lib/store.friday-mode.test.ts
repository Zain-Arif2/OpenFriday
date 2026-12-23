import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

class MemoryStorage {
  private store = new Map<string, string>();
  getItem(key: string): string | null { return this.store.get(key) ?? null; }
  setItem(key: string, value: string): void { this.store.set(key, String(value)); }
  removeItem(key: string): void { this.store.delete(key); }
}

beforeEach(() => {
  vi.resetModules();
  (globalThis as unknown as { localStorage: MemoryStorage }).localStorage = new MemoryStorage();
});

afterEach(() => {
  (globalThis as unknown as { localStorage?: MemoryStorage }).localStorage = undefined;
});

describe('Friday voice transcript privacy', () => {
  it('keeps voice turns visible in the shared session but omits them from localStorage', async () => {
    const { useAppStore } = await import('./store');
    const store = useAppStore.getState();
    const conversationId = store.createConversation('qwen3.5:0.8b');
    store.addMessage(conversationId, {
      id: 'voice-user', role: 'user', content: 'private spoken phrase', timestamp: 1, ephemeral: true,
    });
    store.addMessage(conversationId, {
      id: 'voice-assistant', role: 'assistant', content: '', timestamp: 2, ephemeral: true,
    });
    useAppStore.getState().updateLastAssistant(conversationId, 'private voice reply');

    expect(useAppStore.getState().messages.map((message) => message.content)).toEqual([
      'private spoken phrase',
      'private voice reply',
    ]);
    expect(localStorage.getItem('openjarvis-conversations')).not.toContain('private spoken phrase');
    expect(localStorage.getItem('openjarvis-conversations')).not.toContain('private voice reply');

    useAppStore.getState().selectConversation(conversationId);
    expect(useAppStore.getState().messages).toHaveLength(2);
  });
});
