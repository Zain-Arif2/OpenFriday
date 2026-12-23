import { useState, useCallback, useRef, useEffect } from 'react';
import { transcribeAudio, fetchSpeechHealth } from '../lib/api';

export type SpeechState = 'idle' | 'recording' | 'transcribing';

export function useSpeech(enabled = true) {
  const [state, setState] = useState<SpeechState>('idle');
  const [error, setError] = useState<string | null>(null);
  const [available, setAvailable] = useState(false);
  const [audioLevel, setAudioLevel] = useState(0);
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const streamRef = useRef<MediaStream | null>(null);
  const backendRef = useRef<string | undefined>(undefined);
  const noticeShownRef = useRef(false);

  // Check if speech backend is available on mount (skipped when disabled,
  // e.g. in /friday mode which defaults to browser-native Web Speech API).
  useEffect(() => {
    if (!enabled) {
      setAvailable(false);
      return;
    }
    fetchSpeechHealth()
      .then((health) => {
        backendRef.current = health.backend;
        setAvailable(health.available);
      })
      .catch(() => setAvailable(false));
  }, [enabled]);

  const startRecording = useCallback(async (): Promise<void> => {
    setError(null);

    if (backendRef.current === 'openrouter' && !noticeShownRef.current) {
      const accepted = window.confirm(
        'Your voice and replies are sent to OpenRouter and the selected provider for speech processing. Continue?',
      );
      if (!accepted) return;
      noticeShownRef.current = true;
    }

    if (!navigator.mediaDevices?.getUserMedia) {
      setError('Microphone not supported in this browser');
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      streamRef.current = stream;

      let audioContext: AudioContext | null = null;
      let levelTimer: number | null = null;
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
          setAudioLevel(Math.min(1, Math.sqrt(energy / samples.length) / 48));
        };
        levelTimer = window.setInterval(sampleLevel, 90);
      } catch {
        // Voice capture remains usable when Web Audio analysis is unavailable.
      }

      const recorder = new MediaRecorder(stream);
      chunksRef.current = [];

      recorder.ondataavailable = (e) => {
        if (e.data.size > 0) chunksRef.current.push(e.data);
      };

      recorder.start();
      mediaRecorderRef.current = recorder;
      recorder.addEventListener('stop', () => {
        if (levelTimer !== null) window.clearInterval(levelTimer);
        void audioContext?.close().catch(() => {});
        setAudioLevel(0);
      }, { once: true });
      setState('recording');
    } catch (err) {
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

      recorder.onstop = async () => {
        setState('transcribing');

        // Stop all audio tracks
        streamRef.current?.getTracks().forEach((track) => track.stop());
        streamRef.current = null;

        const blob = new Blob(chunksRef.current, { type: recorder.mimeType || 'audio/webm' });
        chunksRef.current = [];

        try {
          const result = await transcribeAudio(blob);
          setState('idle');
          resolve(result.text);
        } catch (err) {
          setState('idle');
          const msg = err instanceof Error ? err.message : 'Transcription failed';
          setError(msg);
          reject(err);
        }
      };

      recorder.stop();
    });
  }, []);

  return {
    state,
    error,
    available,
    startRecording,
    stopRecording,
    isRecording: state === 'recording',
    isTranscribing: state === 'transcribing',
    audioLevel,
  };
}
