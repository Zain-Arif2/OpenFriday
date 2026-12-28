import { useState, useCallback, useRef, useEffect } from 'react';
import { toast } from 'sonner';
import { transcribeAudio, fetchSpeechHealth } from '../lib/api';
import {
  getSpeechRecognitionCtor,
  type BrowserSpeechRecognition,
  type BrowserSpeechRecognitionCtor,
  type BrowserSpeechRecognitionResultEvent,
} from '../lib/free-voice';

export type SpeechState = 'idle' | 'recording' | 'transcribing';

export const RECORDING_TOO_SHORT_MESSAGE = 'Recording too short, try again';
const MIN_RECORDING_DURATION_MS = 500;
const MIN_RECORDING_SIZE_BYTES = 1024;

export function isRecordingTooShort(
  blob: Blob,
  durationMs: number,
  speechDetected = true,
): boolean {
  return (
    !speechDetected
    || durationMs < MIN_RECORDING_DURATION_MS
    || blob.size < MIN_RECORDING_SIZE_BYTES
  );
}

export function shouldStopAfterSilence(
  hasSpeech: boolean,
  silenceStartedAt: number | null,
  now: number,
): boolean {
  return hasSpeech && silenceStartedAt !== null && now - silenceStartedAt >= 900;
}

function speechPreviewText(event: BrowserSpeechRecognitionResultEvent): string {
  const parts: string[] = [];
  for (let index = 0; index < event.results.length; index += 1) {
    const transcript = event.results[index]?.[0]?.transcript;
    if (transcript) parts.push(transcript);
  }
  return parts.join(' ').replace(/\s+/g, ' ').trim();
}

export function startBrowserSpeechPreview(
  Recognition: BrowserSpeechRecognitionCtor | null,
  onTranscript: (text: string) => void,
  language = typeof navigator === 'undefined' ? 'en-US' : navigator.language,
): () => void {
  if (!Recognition) return () => {};

  let recognition: BrowserSpeechRecognition;
  try {
    recognition = new Recognition();
  } catch {
    return () => {};
  }
  let active = true;
  recognition.lang = language;
  recognition.continuous = true;
  recognition.interimResults = true;
  recognition.onresult = (event) => {
    if (active) onTranscript(speechPreviewText(event));
  };
  recognition.onerror = () => {};
  try {
    recognition.start();
  } catch {
    active = false;
  }

  return () => {
    if (!active) return;
    active = false;
    try {
      recognition.stop();
    } catch {
      // The browser may already have stopped recognition.
    }
  };
}

export function useSpeech(
  enabled = true,
  onFallback?: (message: string) => void,
) {
  const [state, setState] = useState<SpeechState>('idle');
  const [error, setError] = useState<string | null>(null);
  const [available, setAvailable] = useState(false);
  const [audioLevel, setAudioLevel] = useState(0);
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const streamRef = useRef<MediaStream | null>(null);
  const recordingStartedAtRef = useRef<number | null>(null);
  const backendRef = useRef<string | undefined>(undefined);
  const noticeShownRef = useRef(false);
  const stopPreviewRef = useRef<(() => void) | null>(null);
  const speechDetectedRef = useRef(false);

  // Check whether server-side speech recognition is available before recording.
  useEffect(() => {
    if (!enabled) {
      setAvailable(false);
      return;
    }
    fetchSpeechHealth()
      .then((health) => {
        backendRef.current = health.backend;
        setAvailable(health.available);
        if (!health.available) {
          setError('Speech recognition is unavailable. Check your speech settings and try again.');
        }
      })
      .catch(() => {
        setAvailable(false);
        setError('Could not reach the server-side speech recognizer.');
      });
  }, [enabled]);

  const startRecording = useCallback(async (): Promise<void> => {
    setError(null);
    speechDetectedRef.current = false;

    if (backendRef.current === 'openrouter' && !noticeShownRef.current) {
      const accepted = window.confirm(
        'Your voice and replies are sent to OpenRouter and the selected provider for speech processing. Continue?',
      );
      if (!accepted) return;
      noticeShownRef.current = true;
    }

    stopPreviewRef.current?.();
    window.dispatchEvent(
      new CustomEvent('friday-mode-speech-preview', {
        detail: { text: '', state: 'listening' },
      }),
    );
    stopPreviewRef.current = startBrowserSpeechPreview(
      getSpeechRecognitionCtor(),
      (text) => {
        window.dispatchEvent(
          new CustomEvent('friday-mode-speech-preview', {
            detail: { text, state: 'listening' },
          }),
        );
      },
    );

    if (!navigator.mediaDevices?.getUserMedia) {
      stopPreviewRef.current?.();
      stopPreviewRef.current = null;
      setError('Microphone not supported in this browser');
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      streamRef.current = stream;

      let audioContext: AudioContext | null = null;
      let levelTimer: number | null = null;
      let recorder: MediaRecorder | null = null;
      let hasSpeech = false;
      let silenceStartedAt: number | null = null;
      let silenceNotified = false;
      try {
        audioContext = new AudioContext();
        const analyser = audioContext.createAnalyser();
        analyser.fftSize = 256;
        audioContext.createMediaStreamSource(stream).connect(analyser);
        const samples = new Uint8Array(analyser.fftSize);
        const sampleLevel = () => {
          analyser.getByteTimeDomainData(samples);
          let energy = 0;
          for (const sample of samples) energy += (sample - 128) ** 2;
          const level = Math.min(1, Math.sqrt(energy / samples.length) / 48);
          setAudioLevel(level);
          if (!recorder || recorder.state !== 'recording' || silenceNotified) return;
          if (level >= 0.06) {
            hasSpeech = true;
            speechDetectedRef.current = true;
            silenceStartedAt = null;
          } else if (hasSpeech) {
            silenceStartedAt ??= Date.now();
            if (shouldStopAfterSilence(hasSpeech, silenceStartedAt, Date.now())) {
              silenceNotified = true;
              window.dispatchEvent(new Event('speech-recording-silence'));
            }
          }
        };
        levelTimer = window.setInterval(sampleLevel, 90);
      } catch {
        // Voice capture remains usable when Web Audio analysis is unavailable.
      }

      recorder = new MediaRecorder(stream);
      chunksRef.current = [];

      recorder.ondataavailable = (e) => {
        if (e.data.size > 0) chunksRef.current.push(e.data);
      };

      recorder.start();
      recordingStartedAtRef.current = Date.now();
      mediaRecorderRef.current = recorder;
      recorder.addEventListener('stop', () => {
        if (levelTimer !== null) window.clearInterval(levelTimer);
        void audioContext?.close().catch(() => {});
        setAudioLevel(0);
      }, { once: true });
      setState('recording');
    } catch {
      stopPreviewRef.current?.();
      stopPreviewRef.current = null;
      setError('Microphone access denied');
      setState('idle');
    }
  }, []);

  const stopRecording = useCallback(async (): Promise<string> => {
    return new Promise((resolve, reject) => {
      const recorder = mediaRecorderRef.current;
      if (!recorder || recorder.state !== 'recording') {
        reject(new Error('Not recording'));
        return;
      }

      stopPreviewRef.current?.();
      stopPreviewRef.current = null;
      recorder.onstop = async () => {
        setState('transcribing');

        // Stop all audio tracks
        streamRef.current?.getTracks().forEach((track) => track.stop());
        streamRef.current = null;

        const blob = new Blob(chunksRef.current, { type: recorder.mimeType || 'audio/webm' });
        chunksRef.current = [];
        const recordingDurationMs =
          recordingStartedAtRef.current === null
            ? 0
            : Date.now() - recordingStartedAtRef.current;
        recordingStartedAtRef.current = null;

        const speechDetected = speechDetectedRef.current;
        speechDetectedRef.current = false;
        if (isRecordingTooShort(blob, recordingDurationMs, speechDetected)) {
          setState('idle');
          setError(RECORDING_TOO_SHORT_MESSAGE);
          reject(new Error(RECORDING_TOO_SHORT_MESSAGE));
          return;
        }

        try {
          const result = await transcribeAudio(blob);
          if (result.fallback_notice) {
            if (onFallback) onFallback(result.fallback_notice);
            else toast.warning(result.fallback_notice);
          }
          setState('idle');
          resolve(result.text);
        } catch {
          setState('idle');
          const message = 'Speech transcription failed. Please try again.';
          setError(message);
          reject(new Error(message));
        }
      };

      recorder.stop();
    });
  }, [onFallback]);

  const cancelRecording = useCallback(() => {
    stopPreviewRef.current?.();
    stopPreviewRef.current = null;
    const recorder = mediaRecorderRef.current;
    const finish = () => {
      streamRef.current?.getTracks().forEach((track) => track.stop());
      streamRef.current = null;
      mediaRecorderRef.current = null;
      chunksRef.current = [];
      recordingStartedAtRef.current = null;
      speechDetectedRef.current = false;
      setAudioLevel(0);
      setState('idle');
    };
    if (recorder?.state === 'recording') {
      recorder.onstop = finish;
      try {
        recorder.stop();
      } catch {
        finish();
      }
    } else {
      finish();
    }
  }, []);

  return {
    state,
    error,
    available,
    startRecording,
    stopRecording,
    cancelRecording,
    isRecording: state === 'recording',
    isTranscribing: state === 'transcribing',
    audioLevel,
  };
}
