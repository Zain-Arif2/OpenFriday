import { describe, expect, it } from 'vitest';
import {
  shouldStopAfterSilence,
  startBrowserSpeechPreview,
} from './useSpeech';
import type {
  BrowserSpeechRecognition,
  BrowserSpeechRecognitionResultEvent,
} from '../lib/free-voice';

describe('shouldStopAfterSilence', () => {
  it('does not stop before speech or before the silence threshold', () => {
    expect(shouldStopAfterSilence(false, 0, 1000)).toBe(false);
    expect(shouldStopAfterSilence(true, null, 1000)).toBe(false);
    expect(shouldStopAfterSilence(true, 200, 1099)).toBe(false);
  });

  describe('startBrowserSpeechPreview', () => {
    it('starts interim recognition and forwards the current preview', () => {
      let recognition: BrowserSpeechRecognition | undefined;
      class MockRecognition implements BrowserSpeechRecognition {
        lang = '';
        continuous = false;
        interimResults = false;
        onresult: ((event: BrowserSpeechRecognitionResultEvent) => void) | null = null;
        onerror: ((event: { error?: string }) => void) | null = null;
        onend: (() => void) | null = null;
        start = () => {};
        stop = () => {};
        abort = () => {};

        constructor() {
          recognition = this;
        }
      }
      const previews: string[] = [];

      const stop = startBrowserSpeechPreview(MockRecognition, (text) => previews.push(text), 'en-US');
      recognition?.onresult?.({
        resultIndex: 0,
        results: [
          { isFinal: true, length: 1, 0: { transcript: 'hello' } },
          { isFinal: false, length: 1, 0: { transcript: 'Friday' } },
        ],
      });

      expect(recognition?.lang).toBe('en-US');
      expect(recognition?.continuous).toBe(true);
      expect(recognition?.interimResults).toBe(true);
      expect(previews).toEqual(['hello Friday']);
      stop();
      recognition?.onresult?.({
        resultIndex: 0,
        results: [{ isFinal: false, length: 1, 0: { transcript: 'late result' } }],
      });
      expect(previews).toEqual(['hello Friday']);
    });

    it('does not require browser recognition support', () => {
      expect(() => startBrowserSpeechPreview(null, () => {})).not.toThrow();
    });
  });

  it('stops only after 900ms of silence following speech', () => {
    expect(shouldStopAfterSilence(true, 200, 1100)).toBe(true);
  });
});
