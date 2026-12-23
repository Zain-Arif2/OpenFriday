import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ArrowLeft, Mic, MicOff, Settings2, Volume2, VolumeX, X } from 'lucide-react';
import { useNavigate } from 'react-router';
import { Orb } from '../components/Orb/Orb';
import { InputArea } from '../components/Chat/InputArea';
import {
  fetchSpeechHealth,
  getCloudKeyStatus,
  getOpenRouterFreeModels,
  runFridayCommand,
} from '../lib/api';
import { shouldAutoplayFinishedReply, useTtsStore } from '../lib/tts';
import { useAppStore } from '../lib/store';
import { stripThinkTags } from '../lib/message-text';
import { getGreeting, pickPersonaGreeting } from '../lib/greeting';
import {
  DEFAULT_VOICE_PREFS,
  OPENROUTER_402_MESSAGE,
  getSpeechRecognitionCtor,
  hasBrowserSpeechSynthesis,
  isOpenRouter402Error,
  loadBrowserVoices,
  readVoicePref,
  sanitizeVoiceError,
  speakWithBrowser,
  stopBrowserSpeech,
  writeVoicePref,
  type BrowserSpeechRecognition,
  type VoicePrefs,
} from '../lib/free-voice';
import {
  fridayModeExitPath,
  resolveFridayModeState,
  truncateReply,
  waveformHeights,
} from './friday-mode';
import './friday-mode.css';

const PREFS_KEY = 'openfriday.voice.prefs.v1';
const APPROVAL_TIMEOUT_MS = 20_000;
const REPLY_TIMEOUT_MS = 30_000;

interface ErrorToast {
  short: string;
  details: string;
  expanded: boolean;
}

interface PendingApproval {
  text: string;
  prompt: string;
  actionLog: string;
}

function isTinyLocalModel(model: string): boolean {
  const folded = (model || '').trim().toLowerCase();
  if (!folded || folded.includes('/')) return false;
  return folded.includes(':0.5b') || folded.includes(':0.6b') || folded.includes(':0.8b') || folded.includes(':1b');
}

export function FridayMode() {
  const navigate = useNavigate();
  const messages = useAppStore((state) => state.messages);
  const activeId = useAppStore((state) => state.activeId);
  const stream = useAppStore((state) => state.streamState);
  const settings = useAppStore((state) => state.settings);
  const selectedModel = useAppStore((state) => state.selectedModel);
  const updateSettings = useAppStore((state) => state.updateSettings);
  const orbListening = useAppStore((state) => state.orbListening);
  const orbLevel = useAppStore((state) => state.orbLevel);
  const ttsState = useTtsStore((state) => state.state);
  const ttsLevel = useTtsStore((state) => state.audioLevel);
  const ttsError = useTtsStore((state) => state.error);
  const ensureTtsHealth = useTtsStore((state) => state.ensureHealth);

  const [prefs, setPrefs] = useState<VoicePrefs>(() =>
    ({ ...DEFAULT_VOICE_PREFS, ...readVoicePref<Partial<VoicePrefs>>(PREFS_KEY, {}) }),
  );
  const [awake, setAwake] = useState(false);
  const [browserSpeaking, setBrowserSpeaking] = useState(false);
  const [browserListening, setBrowserListening] = useState(false);
  const [interimTranscript, setInterimTranscript] = useState('');
  const [voices, setVoices] = useState<SpeechSynthesisVoice[]>([]);
  const [voiceNote, setVoiceNote] = useState('');
  const [toast, setToast] = useState<ErrorToast | null>(null);
  const [popoverOpen, setPopoverOpen] = useState(false);
  const [forcedFreeSession, setForcedFreeSession] = useState(false);
  const [serverSpeechAvailable, setServerSpeechAvailable] = useState<boolean | null>(null);
  const [actionLog, setActionLog] = useState('');
  const [localReply, setLocalReply] = useState('');
  const [modelHint, setModelHint] = useState('');
  const [pendingApproval, setPendingApproval] = useState<PendingApproval | null>(null);
  const [expanded, setExpanded] = useState(false);
  const [reducedMotion, setReducedMotion] = useState(false);
  const [pageHidden, setPageHidden] = useState(document.hidden);

  const setSelectedModel = useAppStore((state) => state.setSelectedModel);
  const approvalTimerRef = useRef<number | null>(null);
  const replyTimerRef = useRef<number | null>(null);

  const previousStream = useRef<string | null>(null);
  const recognitionRef = useRef<BrowserSpeechRecognition | null>(null);
  const pendingTranscriptRef = useRef('');
  const toastTimerRef = useRef<number | null>(null);
  const autoSpokenRef = useRef<string | null>(null);
  const spaceHeldRef = useRef(false);

  const speechEnabled = settings.speechEnabled;
  const useServerAudio = prefs.useServerAudio && !forcedFreeSession;
  const hasWebSpeechStt = getSpeechRecognitionCtor() !== null;
  const hasBrowserTts = hasBrowserSpeechSynthesis();
  const speakerOn = prefs.speakerOn;

  const lastAssistant = [...messages].reverse().find((m) => m.role === 'assistant');
  const lastUser = [...messages].reverse().find((m) => m.role === 'user');
  const isStreaming = stream.isStreaming && stream.conversationId === activeId;
  const assistantText = isStreaming ? stream.content : (lastAssistant?.content ?? '');
  const cleanedReply = stripThinkTags(assistantText);
  const reply = useMemo(() => truncateReply(cleanedReply), [cleanedReply]);

  const updatePrefs = useCallback((patch: Partial<VoicePrefs>) => {
    setPrefs((prev) => {
      const next = { ...prev, ...patch };
      writeVoicePref(PREFS_KEY, next);
      return next;
    });
  }, []);

  const showErrorToast = useCallback((rawMessage: string) => {
    if (isOpenRouter402Error(rawMessage)) {
      setForcedFreeSession(true);
    }
    const { short, details } = sanitizeVoiceError(rawMessage);
    setToast({ short, details, expanded: false });
    if (toastTimerRef.current !== null) window.clearTimeout(toastTimerRef.current);
    toastTimerRef.current = window.setTimeout(() => setToast(null), 6000);
  }, []);

  useEffect(() => {
    return () => {
      if (toastTimerRef.current !== null) window.clearTimeout(toastTimerRef.current);
      stopBrowserSpeech();
      recognitionRef.current?.abort();
    };
  }, []);

  useEffect(() => { setExpanded(false); }, [lastAssistant?.id]);

  // Load browser voices asynchronously (waits for voiceschanged).
  useEffect(() => {
    if (!hasBrowserTts) {
      setVoiceNote('Browser speech synthesis is unavailable in this browser.');
      return;
    }
    let cancelled = false;
    void loadBrowserVoices().then((loaded) => {
      if (cancelled) return;
      setVoices(loaded);
      if (!loaded.length) {
        setVoiceNote('No browser voices are installed on this device.');
      }
    });
    const onVoicesChanged = () => {
      const updated = window.speechSynthesis.getVoices();
      setVoices(updated);
      if (updated.length) setVoiceNote('');
    };
    window.speechSynthesis.addEventListener('voiceschanged', onVoicesChanged);
    return () => {
      cancelled = true;
      window.speechSynthesis.removeEventListener('voiceschanged', onVoicesChanged);
    };
  }, [hasBrowserTts]);

  // Only probe /v1/speech/* when the user explicitly enabled server audio
  // OR when browser Web Speech API STT is unsupported (faster-whisper fallback).
  useEffect(() => {
    if (!useServerAudio && hasWebSpeechStt) return;
    let cancelled = false;
    void fetchSpeechHealth().then((health) => {
      if (!cancelled) setServerSpeechAvailable(health.available);
    }).catch(() => {
      if (!cancelled) setServerSpeechAvailable(false);
    });
    if (useServerAudio) void ensureTtsHealth();
    return () => { cancelled = true; };
  }, [ensureTtsHealth, hasWebSpeechStt, useServerAudio]);

  useEffect(() => {
    const media = window.matchMedia('(prefers-reduced-motion: reduce)');
    const sync = () => setReducedMotion(media.matches);
    sync();
    media.addEventListener('change', sync);
    const visibility = () => setPageHidden(document.hidden);
    document.addEventListener('visibilitychange', visibility);
    return () => {
      media.removeEventListener('change', sync);
      document.removeEventListener('visibilitychange', visibility);
    };
  }, []);

  const speakText = useCallback((text: string) => {
    if (!speakerOn) return;
    const clean = stripThinkTags(text).trim();
    if (!clean) return;
    if (useServerAudio) {
      void useTtsStore.getState().speak(`friday-${Date.now()}`, clean);
      return;
    }
    void speakWithBrowser(clean, {
      voiceUri: prefs.voiceUri,
      rate: prefs.rate,
      pitch: prefs.pitch,
      onStart: () => setBrowserSpeaking(true),
      onEnd: () => setBrowserSpeaking(false),
      onUnavailable: (note) => setVoiceNote(note),
    });
  }, [prefs.pitch, prefs.rate, prefs.voiceUri, speakerOn, useServerAudio]);

  const stopAllSpeech = useCallback(() => {
    stopBrowserSpeech();
    setBrowserSpeaking(false);
    useTtsStore.getState().stop();
  }, []);

  // Route server TTS errors through the single sanitized toast (never duplicate).
  useEffect(() => {
    if (!ttsError) return;
    if (isOpenRouter402Error(ttsError)) {
      setForcedFreeSession(true);
      showErrorToast(OPENROUTER_402_MESSAGE);
      useTtsStore.getState().stop();
      return;
    }
    showErrorToast(ttsError);
    useTtsStore.getState().stop();
  }, [showErrorToast, ttsError]);

  // Wake Friday on first user interaction so Chrome permits speechSynthesis.
  const wakeFriday = useCallback(() => {
    if (awake) return;
    setAwake(true);
    if (speakerOn && settings.greetingEnabled) {
      speakText(pickPersonaGreeting());
    }
  }, [awake, settings.greetingEnabled, speakText, speakerOn]);

  useEffect(() => {
    if (awake) return;
    const onFirstPointer = () => wakeFriday();
    const onFirstKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') return;
      wakeFriday();
    };
    window.addEventListener('pointerdown', onFirstPointer, { once: true });
    window.addEventListener('keydown', onFirstKey, { once: true });
    return () => {
      window.removeEventListener('pointerdown', onFirstPointer);
      window.removeEventListener('keydown', onFirstKey);
    };
  }, [awake, wakeFriday]);

  // Speak every completed assistant reply when speaker is on.
  useEffect(() => {
    const last = messages[messages.length - 1];
    const justFinished = shouldAutoplayFinishedReply(
      previousStream.current,
      activeId,
      isStreaming,
      last,
      autoSpokenRef.current,
    );
    previousStream.current = isStreaming ? activeId : null;
    if (!justFinished || !speakerOn || !last || last.role !== 'assistant') return;
    if (autoSpokenRef.current === last.id) return;
    autoSpokenRef.current = last.id;
    speakText(last.content);
  }, [activeId, isStreaming, messages, speakText, speakerOn]);

  // Auto-select a fast tool-capable free OpenRouter model when available,
  // avoiding the tiny 0.8B local model that stalls /friday.
  useEffect(() => {
    let cancelled = false;
    void Promise.all([
      getCloudKeyStatus().catch(() => ({} as Record<string, boolean>)),
      getOpenRouterFreeModels({ toolsOnly: true }).catch(() => ({ source: 'none', models: [] })),
    ]).then(([keys, free]) => {
      if (cancelled) return;
      const hasOpenRouterKey = Boolean(keys.OPENROUTER_API_KEY);
      if (hasOpenRouterKey && isTinyLocalModel(selectedModel) && free.models.length > 0) {
        const picked = free.models[0].id;
        const fullId = picked.startsWith('openrouter/') ? picked : `openrouter/${picked}`;
        setSelectedModel(fullId);
        setModelHint('');
        return;
      }
      if (isTinyLocalModel(selectedModel)) {
        setModelHint('Local model is slow; set a free cloud model with `friday cloud use <id>`.');
      } else {
        setModelHint('');
      }
    });
    return () => { cancelled = true; };
  }, [selectedModel, setSelectedModel]);

  // 30s guard so the orb never stays stuck on "Thinking...".
  useEffect(() => {
    if (!isStreaming) {
      if (replyTimerRef.current !== null) {
        window.clearTimeout(replyTimerRef.current);
        replyTimerRef.current = null;
      }
      return;
    }
    replyTimerRef.current = window.setTimeout(() => {
      useAppStore.getState().resetStream();
      showErrorToast('Reply timed out after 30s. Try a faster free cloud model.');
    }, REPLY_TIMEOUT_MS);
    return () => {
      if (replyTimerRef.current !== null) {
        window.clearTimeout(replyTimerRef.current);
        replyTimerRef.current = null;
      }
    };
  }, [isStreaming, showErrorToast]);

  const resolveApproval = useCallback(async (approved: boolean) => {
    const current = pendingApproval;
    setPendingApproval(null);
    if (approvalTimerRef.current !== null) {
      window.clearTimeout(approvalTimerRef.current);
      approvalTimerRef.current = null;
    }
    if (!current) return;
    if (!approved) {
      const denied = 'Cancelled, sir.';
      setActionLog(`${current.actionLog.split(':')[0] || 'open_app'}: denied`);
      setLocalReply(denied);
      speakText(denied);
      return;
    }
    try {
      const res = await runFridayCommand(current.text, { approved: true });
      if (res.action_log) setActionLog(res.action_log);
      if (res.reply) {
        setLocalReply(res.reply);
        speakText(res.reply);
      }
    } catch (err) {
      showErrorToast(err instanceof Error ? err.message : 'Action failed.');
    }
  }, [pendingApproval, showErrorToast, speakText]);

  const dispatchToChat = useCallback((trimmed: string) => {
    window.dispatchEvent(new CustomEvent('friday-mode-send-text', { detail: { text: trimmed } }));
    const textarea = document.querySelector<HTMLTextAreaElement>('textarea[data-friday-input], .friday-mode textarea');
    if (textarea) {
      const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')?.set;
      setter?.call(textarea, trimmed);
      textarea.dispatchEvent(new Event('input', { bubbles: true }));
      textarea.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }));
    }
  }, []);

  const sendTranscriptToChat = useCallback(async (transcript: string) => {
    const trimmed = transcript.trim();
    if (!trimmed) return;

    // Handle spoken yes/no while an approval card is visible.
    if (pendingApproval) {
      const answer = trimmed.toLowerCase().replace(/[.!?]+$/, '');
      if (answer === 'yes' || answer === 'allow' || answer === 'haan') {
        void resolveApproval(true);
        return;
      }
      if (answer === 'no' || answer === 'deny' || answer === 'cancel' || answer === 'nahi') {
        void resolveApproval(false);
        return;
      }
    }

    // Fast deterministic intent router (English + Roman Urdu) before the LLM.
    try {
      const cmd = await runFridayCommand(trimmed);
      if (cmd.matched) {
        if (cmd.action_log) setActionLog(cmd.action_log);
        if (cmd.needs_approval) {
          setPendingApproval({
            text: trimmed,
            prompt: cmd.approval_prompt || 'Allow this action?',
            actionLog: cmd.action_log || 'awaiting approval',
          });
          if (approvalTimerRef.current !== null) window.clearTimeout(approvalTimerRef.current);
          approvalTimerRef.current = window.setTimeout(() => {
            setPendingApproval(null);
            setActionLog('approval timed out: denied');
          }, APPROVAL_TIMEOUT_MS);
          speakText(cmd.approval_prompt || 'Shall I proceed with that, sir?');
          return;
        }
        if (cmd.reply) {
          setLocalReply(cmd.reply);
          speakText(cmd.reply);
        }
        return;
      }
    } catch (err) {
      showErrorToast(err instanceof Error ? err.message : 'Command router failed.');
    }

    setLocalReply('');
    dispatchToChat(trimmed);
  }, [dispatchToChat, pendingApproval, resolveApproval, showErrorToast, speakText]);

  const startBrowserListening = useCallback(() => {
    const Ctor = getSpeechRecognitionCtor();
    if (!Ctor) return false;
    stopAllSpeech();
    pendingTranscriptRef.current = '';
    setInterimTranscript('');
    try {
      const recognition = new Ctor();
      recognition.lang = prefs.sttLang || 'en-US';
      recognition.continuous = true;
      recognition.interimResults = true;
      recognition.onresult = (event) => {
        let finalText = '';
        let interim = '';
        for (let i = 0; i < event.results.length; i += 1) {
          const item = event.results[i];
          const text = item[0]?.transcript ?? '';
          if (item.isFinal) finalText += `${text} `;
          else interim += text;
        }
        const combined = `${finalText}${interim}`.trim();
        pendingTranscriptRef.current = combined;
        setInterimTranscript(combined);
      };
      recognition.onerror = (event) => {
        setBrowserListening(false);
        setInterimTranscript('');
        if (event.error && event.error !== 'no-speech' && event.error !== 'aborted') {
          showErrorToast(`Microphone error: ${event.error}`);
        }
      };
      recognition.onend = () => {
        setBrowserListening(false);
        const toSend = pendingTranscriptRef.current.trim();
        pendingTranscriptRef.current = '';
        setInterimTranscript('');
        if (toSend) sendTranscriptToChat(toSend);
      };
      recognitionRef.current = recognition;
      recognition.start();
      setBrowserListening(true);
      return true;
    } catch (err) {
      setBrowserListening(false);
      showErrorToast(err instanceof Error ? err.message : 'Could not start speech recognition.');
      return false;
    }
  }, [prefs.sttLang, sendTranscriptToChat, showErrorToast, stopAllSpeech]);

  const stopBrowserListening = useCallback(() => {
    const rec = recognitionRef.current;
    if (!rec) return;
    recognitionRef.current = null;
    try {
      rec.stop();
    } catch {
      setBrowserListening(false);
    }
  }, []);

  const holdToTalk = useCallback((held: boolean) => {
    if (!speechEnabled) return;
    if (held) {
      if (!awake) setAwake(true);
      stopAllSpeech();
      if (!useServerAudio && hasWebSpeechStt) {
        startBrowserListening();
        return;
      }
      window.dispatchEvent(new Event('friday-mode-push-to-talk-start'));
    } else {
      if (recognitionRef.current) {
        stopBrowserListening();
        return;
      }
      window.dispatchEvent(new Event('friday-mode-push-to-talk-stop'));
    }
  }, [awake, hasWebSpeechStt, speechEnabled, startBrowserListening, stopAllSpeech, stopBrowserListening, useServerAudio]);

  // Hold Space for push-to-talk when using browser Web Speech STT.
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        holdToTalk(false);
        setPopoverOpen(false);
        navigate(fridayModeExitPath());
        return;
      }
      if (event.code === 'Space' && !event.repeat && !useServerAudio && hasWebSpeechStt) {
        const tag = (event.target as HTMLElement | null)?.tagName;
        if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || tag === 'BUTTON') return;
        event.preventDefault();
        spaceHeldRef.current = true;
        holdToTalk(true);
      }
    };
    const onKeyUp = (event: KeyboardEvent) => {
      if (event.code === 'Space' && spaceHeldRef.current) {
        event.preventDefault();
        spaceHeldRef.current = false;
        holdToTalk(false);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    window.addEventListener('keyup', onKeyUp);
    return () => {
      window.removeEventListener('keydown', onKeyDown);
      window.removeEventListener('keyup', onKeyUp);
    };
  }, [hasWebSpeechStt, holdToTalk, navigate, useServerAudio]);

  const handleSpeechError = useCallback((message: string) => {
    showErrorToast(message);
  }, [showErrorToast]);

  const isListening = browserListening || orbListening;
  const isSpeaking = browserSpeaking || ttsState === 'speaking';
  const state = resolveFridayModeState({
    listening: isListening,
    thinking: isStreaming || ttsState === 'loading',
    speaking: isSpeaking,
    // Always return orb to idle after an error (error is shown in single toast).
    error: false,
    offline: !hasWebSpeechStt && serverSpeechAvailable === false && speechEnabled,
    muted: !speechEnabled && !speakerOn,
  });
  const level = state === 'speaking' ? (browserSpeaking ? 0.45 : ttsLevel) : (browserListening ? 0.55 : orbLevel);
  const statusLabel = !awake
    ? 'Click anywhere or press Space to wake Friday'
    : state === 'thinking' ? 'Thinking'
      : state === 'speaking' ? 'Friday is speaking'
        : state === 'listening' ? 'Listening'
          : state === 'muted' ? 'Microphone and voice replies are off'
            : !speechEnabled ? 'Microphone is muted'
              : 'Ready';
  const waveform = waveformHeights(level || (state === 'speaking' ? 0.25 : 0), 28, reducedMotion);

  const toggleMicrophone = () => {
    if (speechEnabled) holdToTalk(false);
    updateSettings({ speechEnabled: !speechEnabled });
  };

  const toggleSpeaker = () => {
    const enabled = !speakerOn;
    updatePrefs({ speakerOn: enabled });
    updateSettings({ voiceOutputEnabled: enabled, voiceAutoplay: enabled });
    if (!enabled) stopAllSpeech();
  };

  return (
    <main className={`friday-mode${pageHidden ? ' friday-mode-hidden' : ''}${reducedMotion ? ' friday-mode-reduced' : ''}`}>
      <header className="friday-mode-topbar">
        <div className="friday-mode-brand"><span className="friday-mode-mark">F</span><span>OpenFriday</span></div>
        <div className="friday-mode-top-status">
          <span className="friday-model" title={selectedModel}>
            {selectedModel || 'No model selected'}
          </span>
          <span className={`friday-mode-status-dot friday-mode-status-${state}`} aria-hidden="true" />
          <span>{statusLabel}</span>
        </div>
        <nav className="friday-mode-controls" aria-label="Friday mode controls">
          <button type="button" className="friday-mode-icon-button" onClick={toggleMicrophone} aria-label={speechEnabled ? 'Mute microphone' : 'Unmute microphone'} aria-pressed={speechEnabled} title={speechEnabled ? 'Mute microphone' : 'Unmute microphone'}>
            {speechEnabled ? <Mic size={17} /> : <MicOff size={17} />}
          </button>
          <button type="button" className="friday-mode-icon-button" onClick={toggleSpeaker} aria-label={speakerOn ? 'Turn voice replies off' : 'Turn voice replies on'} aria-pressed={speakerOn} title={speakerOn ? 'Turn voice replies off' : 'Turn voice replies on'}>
            {speakerOn ? <Volume2 size={17} /> : <VolumeX size={17} />}
          </button>
          <button type="button" className="friday-mode-icon-button" onClick={() => setPopoverOpen((v) => !v)} aria-label="Voice settings" aria-expanded={popoverOpen} title="Voice settings">
            <Settings2 size={17} />
          </button>
          <button type="button" className="friday-mode-icon-button" onClick={() => { holdToTalk(false); navigate(fridayModeExitPath()); }} aria-label="Exit Friday mode" title="Exit Friday mode (Esc)">
            <ArrowLeft size={17} />
          </button>
        </nav>
      </header>

      {popoverOpen && (
        <div className="friday-voice-popover" role="dialog" aria-label="Voice settings">
          <div className="friday-voice-popover-header">
            <span>Voice settings</span>
            <button type="button" onClick={() => setPopoverOpen(false)} aria-label="Close voice settings"><X size={14} /></button>
          </div>
          <label>
            <span>Voice</span>
            <select
              value={prefs.voiceUri}
              onChange={(e) => updatePrefs({ voiceUri: e.target.value })}
            >
              <option value="">Auto (English male preferred)</option>
              {voices.map((v) => (
                <option key={v.voiceURI} value={v.voiceURI}>
                  {v.name} ({v.lang})
                </option>
              ))}
            </select>
          </label>
          <label>
            <span>Rate: {prefs.rate.toFixed(1)}x</span>
            <input
              type="range"
              min="0.7"
              max="1.5"
              step="0.1"
              value={prefs.rate}
              onChange={(e) => updatePrefs({ rate: Number(e.target.value) })}
            />
          </label>
          <label>
            <span>Pitch: {prefs.pitch.toFixed(1)}</span>
            <input
              type="range"
              min="0.7"
              max="1.4"
              step="0.1"
              value={prefs.pitch}
              onChange={(e) => updatePrefs({ pitch: Number(e.target.value) })}
            />
          </label>
          <label>
            <span>Mic language</span>
            <select
              value={prefs.sttLang}
              onChange={(e) => updatePrefs({ sttLang: e.target.value })}
            >
              <option value="en-US">English (US)</option>
              <option value="en-IN">English (India)</option>
              <option value="ur-PK">Urdu (Pakistan)</option>
            </select>
          </label>
          <label className="friday-voice-checkbox">
            <input
              type="checkbox"
              checked={prefs.useServerAudio}
              onChange={(e) => {
                setForcedFreeSession(false);
                updatePrefs({ useServerAudio: e.target.checked });
              }}
            />
            <span>Use server audio (optional, may need paid credits)</span>
          </label>
        </div>
      )}

      <section className="friday-mode-center" aria-label="Friday voice assistant">
        {!awake && (
          <p className="friday-mode-wake-pill" role="status">
            Click anywhere or press Space to wake Friday
          </p>
        )}

        <button
          type="button"
          className={`friday-mode-orb-button${isListening ? ' is-listening' : ''}`}
          disabled={!speechEnabled || isStreaming}
          onPointerDown={(event) => {
            if (event.button !== 0) return;
            event.currentTarget.setPointerCapture(event.pointerId);
            holdToTalk(true);
          }}
          onPointerUp={() => holdToTalk(false)}
          onPointerCancel={() => holdToTalk(false)}
          onLostPointerCapture={() => holdToTalk(false)}
          aria-label={isListening ? 'Release to send voice message' : 'Hold to speak'}
          aria-describedby="friday-mode-control-hint"
        >
          <Orb state={state} level={level} size="large" showLabel={false} />
        </button>

        <div className="friday-mode-transcript" aria-live="polite" aria-atomic="false">
          {(interimTranscript || lastUser?.content) && (
            <p className="friday-mode-user-line">{interimTranscript || lastUser?.content}</p>
          )}
          <div className="friday-mode-reply-block">
            <p className={`friday-mode-reply${expanded ? ' friday-mode-reply-expanded' : ''}`}>
              {localReply || (expanded ? cleanedReply : reply.text || (isStreaming ? 'Thinking…' : settings.greetingEnabled ? `${getGreeting()}, I’m Friday.` : 'Hold Space or hold the orb to talk.'))}
            </p>
            {actionLog && <p className="friday-action-log" role="status">{actionLog}</p>}
            {reply.truncated && !expanded && !localReply && (
              <button type="button" className="friday-mode-expand" onClick={() => setExpanded(true)}>Show full reply</button>
            )}
            {expanded && reply.truncated && !localReply && (
              <button type="button" className="friday-mode-expand" onClick={() => setExpanded(false)}>Show less</button>
            )}
          </div>
        </div>

        {pendingApproval && (
          <div className="friday-approval-card" role="alertdialog" aria-label="Action approval">
            <p>{pendingApproval.prompt}</p>
            <div className="friday-approval-actions">
              <button type="button" className="friday-btn-allow" onClick={() => void resolveApproval(true)}>Allow</button>
              <button type="button" className="friday-btn-deny" onClick={() => void resolveApproval(false)}>Deny</button>
            </div>
          </div>
        )}

        <div className={`friday-mode-waveform${state === 'speaking' ? ' friday-mode-waveform-speaking' : ''}${state === 'listening' ? ' friday-mode-waveform-listening' : ''}`} role="img" aria-label={state === 'listening' ? 'Microphone audio level' : state === 'speaking' ? 'Friday voice audio level' : 'Audio level idle'}>
          {waveform.map((height, index) => <span key={index} style={{ height: `${height}px` }} />)}
        </div>

        {modelHint && <p className="friday-mode-help" role="status">{modelHint}</p>}
        {voiceNote && <p className="friday-mode-help" role="status">{voiceNote}</p>}
      </section>

      {toast && (
        <div className="friday-error-toast" role="alert">
          <div className="friday-error-toast-row">
            <span>{toast.short}</span>
            <div className="friday-error-toast-actions">
              {toast.details !== toast.short && (
                <button
                  type="button"
                  onClick={() => setToast((prev) => (prev ? { ...prev, expanded: !prev.expanded } : null))}
                >
                  {toast.expanded ? 'Hide' : 'Details'}
                </button>
              )}
              <button type="button" onClick={() => setToast(null)} aria-label="Dismiss error">
                <X size={13} />
              </button>
            </div>
          </div>
          {toast.expanded && <p className="friday-error-toast-details">{toast.details}</p>}
        </div>
      )}

      <footer id="friday-mode-control-hint" className="friday-mode-hint">
        <span>Hold Space or hold the orb to talk.</span>
      </footer>
      <InputArea hidden fridayMode onSpeechError={handleSpeechError} />
    </main>
  );
}
