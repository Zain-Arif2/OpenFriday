import { describe, expect, it, vi } from 'vitest';
import {
  buildSpeakableHudText,
  dispatchFridayUtterance,
  mapHudHotkey,
  resolveHudState,
  splitReplyForHud,
} from './hud';

describe('splitReplyForHud', () => {
  it('keeps short plain replies in the main caption without details', () => {
    const res = splitReplyForHud('All systems are steady, sir. How may I help?');
    expect(res.hasDetails).toBe(false);
    expect(res.caption).toBe('All systems are steady, sir. How may I help?');
  });

  it('moves markdown lists, code blocks, and long replies to details drawer', () => {
    const raw =
      'Here is your summary.\n- **Item one**\n- Item two\n```js\nconsole.log(1)\n```';
    const res = splitReplyForHud(raw);
    expect(res.hasDetails).toBe(true);
    expect(res.caption).toContain('Details are on screen.');
    expect(res.caption).not.toContain('**');
    expect(res.caption).not.toContain('```');
    expect(res.detailsMarkdown).toContain('```js');
  });
});

describe('buildSpeakableHudText', () => {
  it('strips markdown, URLs, emoji, limits to 2 sentences, and adds screen note', () => {
    const raw =
      '## Status 🚀\n**First sentence.** Second sentence! Third sentence? ' +
      'See https://example.com.\n- bullet item';
    const spoken = buildSpeakableHudText(raw, 'sir');
    expect(spoken).not.toContain('##');
    expect(spoken).not.toContain('**');
    expect(spoken).not.toContain('https://example.com');
    expect(spoken).not.toContain('Third sentence');
    expect(spoken).toContain("I've put the details on screen, sir.");
  });
});

describe('resolveHudState', () => {
  it('follows deterministic priority across all HUD states', () => {
    expect(
      resolveHudState({ error: true, approval: true, listening: true, speaking: true, thinking: true }),
    ).toBe('error');
    expect(
      resolveHudState({ error: false, approval: true, listening: true, speaking: false, thinking: false }),
    ).toBe('approval');
    expect(
      resolveHudState({ error: false, approval: false, listening: true, speaking: false, thinking: false }),
    ).toBe('listening');
    expect(
      resolveHudState({ error: false, approval: false, listening: false, speaking: true, thinking: false }),
    ).toBe('speaking');
    expect(
      resolveHudState({ error: false, approval: false, listening: false, speaking: false, thinking: true }),
    ).toBe('thinking');
    expect(
      resolveHudState({ error: false, approval: false, listening: false, speaking: false, thinking: false }),
    ).toBe('idle');
  });
});

describe('mapHudHotkey', () => {
  it('maps HUD hotkeys and ignores typing in inputs', () => {
    expect(mapHudHotkey('d')).toBe('toggle_details');
    expect(mapHudHotkey('T')).toBe('toggle_transcript');
    expect(mapHudHotkey('h')).toBe('toggle_hud');
    expect(mapHudHotkey('m')).toBe('toggle_mute');
    expect(mapHudHotkey('f')).toBe('toggle_fullscreen');
    expect(mapHudHotkey('?')).toBe('toggle_help');
    expect(mapHudHotkey('Escape')).toBe('cancel');
    expect(mapHudHotkey('d', { targetTag: 'INPUT' })).toBeNull();
    expect(mapHudHotkey('d', { ctrl: true })).toBeNull();
  });
});

describe('dispatchFridayUtterance', () => {
  it('calls /v1/friday/command first and skips chat when matched', async () => {
    const order: string[] = [];
    const runCommand = vi.fn(async () => {
      order.push('command');
      return { matched: true, reply: 'Opened chrome, sir.' };
    });
    const sendChat = vi.fn(() => {
      order.push('chat');
    });

    const route = await dispatchFridayUtterance('open chrome', { runCommand, sendChat });
    expect(route).toBe('command');
    expect(order).toEqual(['command']);
    expect(sendChat).not.toHaveBeenCalled();
  });

  it('falls through to chat only when command router returns matched: false', async () => {
    const order: string[] = [];
    const runCommand = vi.fn(async () => {
      order.push('command');
      return { matched: false };
    });
    const sendChat = vi.fn(() => {
      order.push('chat');
    });

    const route = await dispatchFridayUtterance('tell me a joke', { runCommand, sendChat });
    expect(route).toBe('chat');
    expect(order).toEqual(['command', 'chat']);
    expect(sendChat).toHaveBeenCalledWith('tell me a joke');
  });
});

