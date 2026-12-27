import { describe, expect, it } from 'vitest';
import {
  OPENROUTER_402_MESSAGE,
  isOpenRouter402Error,
  isProviderErrorText,
  mapProviderErrorForVoice,
  sanitizeVoiceError,
  selectPreferredVoice,
  splitIntoSentences,
  toOpenRouterRoutedId,
} from './free-voice';

describe('splitIntoSentences', () => {
  it('splits normal sentences in order', () => {
    const result = splitIntoSentences("Good afternoon, I'm Friday. How can I help? Let's build!");
    expect(result).toEqual([
      "Good afternoon, I'm Friday.",
      'How can I help?',
      "Let's build!",
    ]);
  });

  it('chunks very long sentences for Chrome 15s cutoff safety', () => {
    const long = Array.from({ length: 60 }, (_, i) => `word${i}`).join(' ');
    const chunks = splitIntoSentences(long, 60);
    expect(chunks.length).toBeGreaterThan(2);
    expect(chunks.every((c) => c.length <= 60)).toBe(true);
    expect(chunks.join(' ')).toBe(long);
  });

  it('returns empty array for blank input', () => {
    expect(splitIntoSentences('   \n  ')).toEqual([]);
  });
});

describe('selectPreferredVoice', () => {
  const voices = [
    { voiceURI: 'fr', name: 'Amelie', lang: 'fr-FR' },
    { voiceURI: 'en-us-f', name: 'Microsoft Jenny Online', lang: 'en-US' },
    { voiceURI: 'en-gb-f', name: 'Microsoft Libby Online', lang: 'en-GB' },
    { voiceURI: 'en-gb-m', name: 'Google UK English Male', lang: 'en-GB' },
  ];

  it('prefers explicit voiceURI when present', () => {
    expect(selectPreferredVoice(voices, 'en-us-f')?.voiceURI).toBe('en-us-f');
  });

  it('prefers en-GB female voice and never selects a male voice', () => {
    expect(selectPreferredVoice(voices)?.voiceURI).toBe('en-gb-f');
  });

  it('ignores a selected male voice and falls back only to a known female voice', () => {
    expect(selectPreferredVoice(voices, 'en-gb-m')?.voiceURI).toBe('en-gb-f');
    const maleOnly = voices.filter((v) => v.voiceURI === 'en-gb-m');
    expect(selectPreferredVoice(maleOnly)).toBeNull();
  });

  it('returns null when list is empty', () => {
    expect(selectPreferredVoice([])).toBeNull();
  });
});

describe('sanitizeVoiceError and 402 detection', () => {
  it('maps OpenRouter 402 errors to the short free-voice message', () => {
    const raw =
      'OpenRouter has no available credits (402): This request requires at least $0.50; response headers: cf-ray=abc123, x-generation-id=gen-xyz';
    expect(isOpenRouter402Error(raw)).toBe(true);
    const cleaned = sanitizeVoiceError(raw);
    expect(cleaned.short).toBe(OPENROUTER_402_MESSAGE);
    expect(cleaned.details).not.toContain('cf-ray');
    expect(cleaned.details).not.toContain('gen-xyz');
  });

  it('strips headers, ray ids, tokens, and truncates long errors', () => {
    const raw =
      'Provider error at https://example.com/audio?token=secret123 cf-ray=999 x-generation-id=gen-1 ' +
      'x'.repeat(180) +
      '; response headers: content-type=application/json';
    const cleaned = sanitizeVoiceError(raw);
    expect(cleaned.details).not.toContain('secret123');
    expect(cleaned.details).not.toContain('cf-ray');
    expect(cleaned.details).not.toContain('response headers');
    expect(cleaned.short.length).toBeLessThanOrEqual(120);
  });

  it('normalizes OpenRouter routed ids while preserving :free', () => {
    expect(toOpenRouterRoutedId('nvidia/nemotron-3-ultra-550b-a55b:free')).toBe(
      'openrouter/nvidia/nemotron-3-ultra-550b-a55b:free',
    );
    expect(toOpenRouterRoutedId('openrouter/openrouter/google/gemma:free')).toBe(
      'openrouter/google/gemma:free',
    );
  });

  it('maps raw provider errors and strips URLs so they are never spoken verbatim', () => {
    const raw =
      "Client error '401 Unauthorized' for url 'https://integrate.api.nvidia.com/v1/chat/completions'";
    expect(isProviderErrorText(raw)).toBe(true);
    const mapped = mapProviderErrorForVoice(raw);
    expect(mapped.short).toBe(
      'My connection to the model was refused, sir. Please check the API key.',
    );
    expect(mapped.details).not.toContain('integrate.api.nvidia.com');
    expect(mapped.shouldRotate).toBe(true);
  });
});

