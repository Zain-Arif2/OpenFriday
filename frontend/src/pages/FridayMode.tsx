import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ArrowLeft, Mic, MicOff, Volume2, VolumeX } from 'lucide-react';
import { useNavigate } from 'react-router';
import { Orb } from '../components/Orb/Orb';
import { InputArea } from '../components/Chat/InputArea';
import { fetchSpeechHealth } from '../lib/api';
import { shouldAutoplayFinishedReply, useTtsStore } from '../lib/tts';
import { useAppStore } from '../lib/store';
import { stripThinkTags } from '../lib/message-text';
import { getGreeting } from '../lib/greeting';
import {
  fridayModeExitPath,
  resolveFridayModeState,
  truncateReply,
  waveformHeights,
} from './friday-mode';
import './friday-mode.css';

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
  const ttsAvailable = useTtsStore((state) => state.available);
  const ttsHealthReason = useTtsStore((state) => state.healthReason);
  const ttsLevel = useTtsStore((state) => state.audioLevel);
  const ttsError = useTtsStore((state) => state.error);
  const ensureTtsHealth = useTtsStore((state) => state.ensureHealth);
  const speechEnabled = settings.speechEnabled;
  const [speakerOn, setSpeakerOn] = useState(settings.voiceOutputEnabled);
  const [speechAvailable, setSpeechAvailable] = useState<boolean | null>(null);
  const [speechReason, setSpeechReason] = useState('');
  const [speechError, setSpeechError] = useState('');
  const [expanded, setExpanded] = useState(false);
  const [reducedMotion, setReducedMotion] = useState(false);
  const [pageHidden, setPageHidden] = useState(document.hidden);
  const previousStream = useRef<string | null>(null);
  const lastAssistant = [...messages].reverse().find((message) => message.role === 'assistant');
  const lastUser = [...messages].reverse().find((message) => message.role === 'user');
  const isStreaming = stream.isStreaming && stream.conversationId === activeId;
  const assistantText = isStreaming ? stream.content : (lastAssistant?.content ?? '');
  const cleanedReply = stripThinkTags(assistantText);
  const reply = useMemo(() => truncateReply(cleanedReply), [cleanedReply]);
  useEffect(() => { setExpanded(false); }, [lastAssistant?.id]);

  useEffect(() => {
    let cancelled = false;
    void fetchSpeechHealth().then((health) => {
      if (!cancelled) {
        setSpeechAvailable(health.available);
        setSpeechReason(health.reason ?? 'Check the speech backend in Settings.');
      }
    }).catch(() => {
      if (!cancelled) setSpeechAvailable(false);
    });
    void ensureTtsHealth();
    return () => { cancelled = true; };
  }, [ensureTtsHealth]);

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

  useEffect(() => {
    const last = messages[messages.length - 1];
    const justFinished = shouldAutoplayFinishedReply(
      previousStream.current,
      activeId,
      isStreaming,
      last,
      useTtsStore.getState().autoSpokenId,
    );
    previousStream.current = isStreaming ? activeId : null;
    if (!justFinished || !speakerOn || !last || last.role !== 'assistant') return;

    const completedId = last.id;
    void ensureTtsHealth().then(() => {
      const state = useAppStore.getState();
      const tts = useTtsStore.getState();
      const current = state.messages[state.messages.length - 1];
      if (state.activeId !== activeId || state.streamState.isStreaming) return;
      if (!state.settings.voiceOutputEnabled || current?.id !== completedId || tts.available !== true) return;
      if (tts.autoSpokenId === completedId) return;
      const text = stripThinkTags(current.content);
      if (!text) return;
      tts.markAutoSpoken(completedId);
      void tts.speak(completedId, text);
    });
  }, [activeId, ensureTtsHealth, isStreaming, messages, speakerOn]);

  const handleSpeechError = useCallback((message: string) => setSpeechError(message), []);
  const holdToTalk = useCallback((held: boolean) => {
    if (held) setSpeechError('');
    window.dispatchEvent(new Event(held ? 'friday-mode-push-to-talk-start' : 'friday-mode-push-to-talk-stop'));
  }, []);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        holdToTalk(false);
        navigate(fridayModeExitPath());
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [holdToTalk, navigate]);

  const state = resolveFridayModeState({
    listening: orbListening,
    thinking: isStreaming || ttsState === 'loading',
    speaking: ttsState === 'speaking',
    error: Boolean(speechError || ttsError || (lastAssistant?.content && /^Sorry, an error/i.test(lastAssistant.content))),
    offline: (speechEnabled && speechAvailable === false) || (speakerOn && ttsAvailable === false),
    muted: !speechEnabled && !speakerOn,
  });
  const level = state === 'speaking' ? ttsLevel : orbLevel;
  const label = state === 'error'
    ? (speechError || ttsError || 'The last request failed.')
    : state === 'offline' && speechEnabled && speechAvailable === false
      ? `Voice input unavailable. ${speechReason}`
      : state === 'offline'
        ? `Voice replies unavailable through the configured server TTS backend. ${ttsHealthReason || 'Check the TTS backend in Settings.'}`
        : state === 'muted'
          ? 'Microphone and voice replies are off.'
          : state === 'idle' && !speechEnabled
            ? 'Microphone is muted'
            : state === 'idle'
              ? `Hold ${settings.pushToTalkKey === 'Space' ? 'Space' : 'Ctrl + Alt'} to talk`
              : state === 'thinking' ? 'Thinking' : state === 'speaking' ? 'Friday is speaking' : state === 'listening' ? 'Listening' : 'Ready';
  const waveform = waveformHeights(level || (state === 'speaking' ? 0.25 : 0), 28, reducedMotion);

  const toggleMicrophone = () => {
    updateSettings({ speechEnabled: !speechEnabled });
    if (speechEnabled) holdToTalk(false);
    else setSpeechError('');
  };

  const toggleSpeaker = () => {
    const enabled = !speakerOn;
    setSpeakerOn(enabled);
    updateSettings({ voiceOutputEnabled: enabled, voiceAutoplay: enabled });
    if (!enabled) useTtsStore.getState().stop();
    else void ensureTtsHealth();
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
          <span>{label}</span>
        </div>
        <nav className="friday-mode-controls" aria-label="Friday mode controls">
          <button type="button" className="friday-mode-icon-button" onClick={toggleMicrophone} aria-label={speechEnabled ? 'Mute microphone' : 'Unmute microphone'} aria-pressed={speechEnabled} title={speechEnabled ? 'Mute microphone' : 'Unmute microphone'}>
            {speechEnabled ? <Mic size={17} /> : <MicOff size={17} />}
          </button>
          <button type="button" className="friday-mode-icon-button" onClick={toggleSpeaker} aria-label={speakerOn ? 'Turn voice replies off' : 'Turn voice replies on'} aria-pressed={speakerOn} title={speakerOn ? 'Turn voice replies off' : 'Turn voice replies on'}>
            {speakerOn ? <Volume2 size={17} /> : <VolumeX size={17} />}
          </button>
          <button type="button" className="friday-mode-icon-button" onClick={() => { holdToTalk(false); navigate(fridayModeExitPath()); }} aria-label="Exit Friday mode" title="Exit Friday mode (Esc)">
            <ArrowLeft size={17} />
          </button>
        </nav>
      </header>

      <section className="friday-mode-center" aria-label="Friday voice assistant">
        <button
          type="button"
          className={`friday-mode-orb-button${orbListening ? ' is-listening' : ''}`}
          disabled={!speechEnabled || speechAvailable === false || isStreaming || ttsState === 'speaking'}
          onPointerDown={(event) => {
            if (event.button !== 0) return;
            event.currentTarget.setPointerCapture(event.pointerId);
            holdToTalk(true);
          }}
          onPointerUp={() => holdToTalk(false)}
          onPointerCancel={() => holdToTalk(false)}
          onLostPointerCapture={() => holdToTalk(false)}
          aria-label={orbListening ? 'Release to send voice message' : 'Hold to speak'}
          aria-describedby="friday-mode-control-hint"
        >
          <Orb state={state} level={level} size="large" showLabel={false} />
        </button>

        <div className="friday-mode-transcript" aria-live="polite" aria-atomic="false">
          {lastUser?.content && <p className="friday-mode-user-line">{lastUser.content}</p>}
          <div className="friday-mode-reply-block">
            <p className={`friday-mode-reply${expanded ? ' friday-mode-reply-expanded' : ''}`}>{expanded ? cleanedReply : reply.text || (isStreaming ? 'Thinking…' : settings.greetingEnabled ? `${getGreeting()}, I’m Friday.` : `Hold ${settings.pushToTalkKey === 'Space' ? 'Space' : 'Ctrl + Alt'} to talk.`)}</p>
            {reply.truncated && !expanded && (
              <button type="button" className="friday-mode-expand" onClick={() => setExpanded(true)}>Show full reply</button>
            )}
            {expanded && reply.truncated && (
              <button type="button" className="friday-mode-expand" onClick={() => setExpanded(false)}>Show less</button>
            )}
          </div>
        </div>

        <div className={`friday-mode-waveform${state === 'speaking' ? ' friday-mode-waveform-speaking' : ''}${state === 'listening' ? ' friday-mode-waveform-listening' : ''}`} role="img" aria-label={state === 'listening' ? 'Microphone audio level' : state === 'speaking' ? 'Friday voice audio level' : 'Audio level idle'}>
          {waveform.map((height, index) => <span key={index} style={{ height: `${height}px` }} />)}
        </div>

        {state === 'error' && <p className="friday-mode-error" role="alert">{label}</p>}
        {state === 'offline' && <p className="friday-mode-help" role="status">{label}</p>}
      </section>

      <footer id="friday-mode-control-hint" className="friday-mode-hint">
        <span>Hold {settings.pushToTalkKey === 'Space' ? 'Space' : 'Ctrl + Alt'} or hold the orb to talk.</span>
        <span className="friday-mode-wake-note">Hands-free “Hello Friday” is available in the CLI/desktop wake loop only.</span>
      </footer>
      <InputArea hidden fridayMode onSpeechError={handleSpeechError} />
    </main>
  );
}
