import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import {
  ArrowLeft,
  CheckCircle2,
  Copy,
  FileText,
  HelpCircle,
  MessageSquare,
  Mic,
  MicOff,
  PanelLeft,
  Settings2,
  ShieldAlert,
  Volume2,
  VolumeX,
  X,
} from 'lucide-react';
import { useNavigate } from 'react-router';
import { InputArea } from '../components/Chat/InputArea';
import { BackgroundFridayCard } from '../components/BackgroundFridayCard';
import { SkillsPanel } from '../components/SkillsPanel';
import { FridayHudCore, HudParticleField } from '../components/FridayHudCore';
import {
  fridayVoiceChat,
  getCloudKeyStatus,
  getDesktopLevel,
  getOpenRouterFreeModels,
  getSystemStats,
  getTasksSummary,
  fetchServerInfo,
  runFridayAgent,
  runFridayCommand,
  setDesktopLevel,
  stopDesktopControl,
  type SystemStats,
} from '../lib/api';
import { shouldAutoplayFinishedReply, useTtsStore } from '../lib/tts';
import { generateId, useAppStore } from '../lib/store';
import { stripThinkTags } from '../lib/message-text';
import { buildFridayGreeting } from '../lib/greeting';
import {
  isFreshFridayDaemonVoiceEvent,
  readFridayDaemonVoiceEvent,
} from '../lib/friday-daemon-status';
import {
  FRIDAY_CAPABILITIES_REPLY,
  getFridayActionCommand,
  parseFridayVoiceCommand,
} from '../lib/friday-voice-command';
import {
  DEFAULT_VOICE_PREFS,
  hasBrowserSpeechSynthesis,
  isProviderErrorText,
  isFemaleVoice,
  loadBrowserVoices,
  mapProviderErrorForVoice,
  readVoicePref,
  sanitizeVoiceError,
  speakWithBrowser,
  stopBrowserSpeech,
  toOpenRouterRoutedId,
  writeVoicePref,
  type VoicePrefs,
} from '../lib/free-voice';
import {
  BOOT_SEQUENCE_LINES,
  buildSpeakableHudText,
  mapHudHotkey,
  playUiBlip,
  resolveHudState,
  splitReplyForHud,
  type HudDensity,
  type HudTheme,
} from '../lib/hud';
import { fridayModeExitPath } from './friday-mode';
import './friday-mode.css';

const PREFS_KEY = 'openfriday.voice.prefs.v1';
const HUD_PREFS_KEY = 'openfriday.hud.prefs.v1';
const APPROVAL_TIMEOUT_MS = 20_000;
const REPLY_TIMEOUT_MS = 30_000;

interface HudPrefs {
  theme: HudTheme;
  density: HudDensity;
  showPanels: boolean;
  sounds: boolean;
}

const DEFAULT_HUD_PREFS: HudPrefs = {
  theme: 'amber',
  density: 'full',
  showPanels: true,
  sounds: false,
};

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

interface ActionEntry {
  text: string;
  status: 'ok' | 'blocked' | 'denied';
  time: string;
}

function isTinyLocalModel(model: string): boolean {
  const folded = (model || '').trim().toLowerCase();
  if (!folded || folded.includes('/')) return false;
  return folded.includes(':0.5b') || folded.includes(':0.6b') || folded.includes(':0.8b') || folded.includes(':1b');
}

function classifyActionStatus(line: string): 'ok' | 'blocked' | 'denied' {
  const lower = line.toLowerCase();
  if (lower.includes('denied') || lower.includes('cancel')) return 'denied';
  if (lower.includes('blocked') || lower.includes('failed') || lower.includes('refused')) return 'blocked';
  return 'ok';
}

export function FridayMode() {
  const navigate = useNavigate();
  const messages = useAppStore((state) => state.messages);
  const activeId = useAppStore((state) => state.activeId);
  const stream = useAppStore((state) => state.streamState);
  const settings = useAppStore((state) => state.settings);
  const selectedModel = useAppStore((state) => state.selectedModel);
  const setSelectedModel = useAppStore((state) => state.setSelectedModel);
  const updateSettings = useAppStore((state) => state.updateSettings);
  const orbListening = useAppStore((state) => state.orbListening);
  const orbLevel = useAppStore((state) => state.orbLevel);
  const ttsState = useTtsStore((state) => state.state);
  const ttsLevel = useTtsStore((state) => state.audioLevel);
  const ttsError = useTtsStore((state) => state.error);

  const [prefs, setPrefs] = useState<VoicePrefs>(() =>
    ({ ...DEFAULT_VOICE_PREFS, ...readVoicePref<Partial<VoicePrefs>>(PREFS_KEY, {}) }),
  );
  const [hudPrefs, setHudPrefs] = useState<HudPrefs>(() =>
    ({ ...DEFAULT_HUD_PREFS, ...readVoicePref<Partial<HudPrefs>>(HUD_PREFS_KEY, {}) }),
  );
  const [awake, setAwake] = useState(false);
  const [bootIndex, setBootIndex] = useState(-1); // -1 = not started, 0..N-1 = booting, N = done
  const [browserSpeaking, setBrowserSpeaking] = useState(false);
  const [wordPulse, setWordPulse] = useState(0);
  const [voices, setVoices] = useState<SpeechSynthesisVoice[]>([]);
  const [voiceNote, setVoiceNote] = useState('');
  const [toast, setToast] = useState<ErrorToast | null>(null);
  const [flickerError, setFlickerError] = useState(false);
  const [popoverOpen, setPopoverOpen] = useState(false);
  const [detailsOpen, setDetailsOpen] = useState(false);
  const [transcriptOpen, setTranscriptOpen] = useState(false);
  const [helpOpen, setHelpOpen] = useState(false);
  const [actionHistory, setActionHistory] = useState<ActionEntry[]>([]);
  const [localReply, setLocalReply] = useState('');
  const [greetingText, setGreetingText] = useState('');
  const [typedCaption, setTypedCaption] = useState('');
  const [typewriterStarted, setTypewriterStarted] = useState(true);
  const typewriterFallbackRef = useRef<number | null>(null);
  const [modelHint, setModelHint] = useState('');
  const [pendingApproval, setPendingApproval] = useState<PendingApproval | null>(null);
  const [freePool, setFreePool] = useState<string[]>([]);
  const [rotationCount, setRotationCount] = useState(0);
  const [desktopLevel, setDesktopLevelState] = useState(0);
  const [daemonRunning, setDaemonRunning] = useState(false);
  const [daemonVoiceState, setDaemonVoiceState] = useState('paused');
  const [checking, setChecking] = useState(false);
  const [voiceLine, setVoiceLine] = useState('');
  const [speechOutputPending, setSpeechOutputPending] = useState(false);
  const lastDaemonEventRef = useRef<string | null>(null);
  const pageStartedAtRef = useRef(Date.now());
  const speakTextRef = useRef<(text: string) => Promise<void>>(async () => {});

  useEffect(() => {
    let cancelled = false;
    if (!settings.greetingEnabled) {
      setGreetingText('');
      return () => { cancelled = true; };
    }

    const applyGreeting = (userName: string) => {
      if (cancelled) return;
      const greeting = buildFridayGreeting(userName);
      setGreetingText(greeting);
      setLocalReply(greeting);
    };
    const configuredName = useAppStore.getState().serverInfo?.user_name?.trim();
    if (configuredName) {
      applyGreeting(configuredName);
    } else {
      void fetchServerInfo()
        .then((info) => applyGreeting(info.user_name || 'there'))
        .catch(() => applyGreeting('there'));
    }
    return () => { cancelled = true; };
  }, [settings.greetingEnabled]);

  useEffect(() => {
    let cancelled = false;
    const poll = () => {
      if (document.hidden) return;
      fetch('/v1/daemon/status')
        .then((res) => (res.ok ? res.json() : null))
        .then((data) => {
          if (cancelled || !data) return;
          const running = Boolean(data.running);
          setDaemonRunning(running);
          setDaemonVoiceState(String(data.voice_state || (running ? 'listening' : 'paused')));
          const event = readFridayDaemonVoiceEvent(data);
          const fresh = isFreshFridayDaemonVoiceEvent(
            lastDaemonEventRef.current,
            event,
            pageStartedAtRef.current,
          );
          lastDaemonEventRef.current = event.signature;
          if (!fresh) return;
          const { caption: cap, reply: rep } = event;
          if (cap) setVoiceLine(cap);
          if (rep) {
            setLocalReply(rep);
            speakTextRef.current(rep);
          }
          if (cap) {
            const nowLabel = new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
            const entryText = `voice -> ${cap.slice(0, 32)}`;
            setActionHistory((prev) =>
              prev[0]?.text === entryText
                ? prev
                : [{ text: entryText, status: 'ok' as const, time: nowLabel }, ...prev].slice(0, 5),
            );
          }
        })
        .catch(() => {
          // Ignore unreachable local status check.
        });
    };
    poll();
    const timer = window.setInterval(poll, 1500);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, []);

  const [killSwitchActive, setKillSwitchActive] = useState(false);
  const [systemStats, setSystemStats] = useState<SystemStats>({ cpu_percent: null, ram_percent: null, disk_percent: null });
  const [openTasks, setOpenTasks] = useState<string[]>([]);
  const [clockNow, setClockNow] = useState(() => new Date());
  const [online, setOnline] = useState(() => (typeof navigator !== 'undefined' ? navigator.onLine : true));
  const [batteryPct, setBatteryPct] = useState<number | null>(null);
  const [reducedMotion, setReducedMotion] = useState(false);
  const [pageHidden, setPageHidden] = useState(document.hidden);

  const previousStream = useRef<string | null>(null);
  const toastTimerRef = useRef<number | null>(null);
  const autoSpokenRef = useRef<string | null>(null);
  const approvalTimerRef = useRef<number | null>(null);
  const replyTimerRef = useRef<number | null>(null);
  const bootTimerRef = useRef<number | null>(null);
  const bootDoneRef = useRef(false);
  const greetingRequestedRef = useRef(false);
  const greetingSpokenRef = useRef(false);
  const wakeStartedRef = useRef(false);

  const speechEnabled = settings.speechEnabled;
  const useServerAudio = true;
  const hasBrowserTts = hasBrowserSpeechSynthesis();
  const speakerOn = prefs.speakerOn;
  const voiceOutputActive =
    speechOutputPending || browserSpeaking || ttsState === 'loading' || ttsState === 'speaking';

  const isStreaming = stream.isStreaming && stream.conversationId === activeId;
  const rawAssistantText = isStreaming ? stream.content : '';
  const cleanedRaw = stripThinkTags(rawAssistantText);

  const replySplit = useMemo(() => {
    if (localReply) return splitReplyForHud(localReply);
    if (isProviderErrorText(cleanedRaw)) {
      const mapped = mapProviderErrorForVoice(cleanedRaw);
      return { caption: mapped.short, hasDetails: true, detailsMarkdown: mapped.details };
    }
    if (!cleanedRaw && !isStreaming) {
      return {
        caption: settings.greetingEnabled
          ? greetingText || 'Loading your Friday greeting...'
          : 'Hold Space or hold the orb to talk.',
        hasDetails: false,
        detailsMarkdown: '',
      };
    }
    return splitReplyForHud(cleanedRaw);
  }, [cleanedRaw, greetingText, isStreaming, localReply, settings.greetingEnabled]);

  const updatePrefs = useCallback((patch: Partial<VoicePrefs>) => {
    setPrefs((prev) => {
      const next = { ...prev, ...patch };
      writeVoicePref(PREFS_KEY, next);
      return next;
    });
  }, []);

  const updateHudPrefs = useCallback((patch: Partial<HudPrefs>) => {
    setHudPrefs((prev) => {
      const next = { ...prev, ...patch };
      writeVoicePref(HUD_PREFS_KEY, next);
      return next;
    });
  }, []);

  const pushAction = useCallback((text: string) => {
    const time = new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    setActionHistory((prev) => [{ text, status: classifyActionStatus(text), time }, ...prev].slice(0, 5));
  }, []);

  const showErrorToast = useCallback((rawMessage: string) => {
    const { short, details } = sanitizeVoiceError(rawMessage);
    setToast({ short, details, expanded: false });
    setFlickerError(true);
    if (hudPrefs.sounds) playUiBlip('error');
    window.setTimeout(() => setFlickerError(false), 650);
    if (toastTimerRef.current !== null) window.clearTimeout(toastTimerRef.current);
    toastTimerRef.current = window.setTimeout(() => setToast(null), 6000);
  }, [hudPrefs.sounds]);

  // Wait for speechSynthesis onstart before typing caption (1.5s fallback if muted or stalled).
  useEffect(() => {
    const target = replySplit.caption;
    if (typewriterFallbackRef.current !== null) {
      window.clearTimeout(typewriterFallbackRef.current);
      typewriterFallbackRef.current = null;
    }
    if (reducedMotion || !target || isStreaming) {
      setTypewriterStarted(true);
      setTypedCaption(target);
      return;
    }
    if (!speakerOn) {
      setTypewriterStarted(true);
      return;
    }
    setTypewriterStarted(false);
    setTypedCaption('');
    typewriterFallbackRef.current = window.setTimeout(() => {
      typewriterFallbackRef.current = null;
      setTypewriterStarted(true);
    }, 1500);
    return () => {
      if (typewriterFallbackRef.current !== null) {
        window.clearTimeout(typewriterFallbackRef.current);
        typewriterFallbackRef.current = null;
      }
    };
  }, [isStreaming, reducedMotion, replySplit.caption, speakerOn]);

  // Smooth typewriter reveal once speech starts (or after 1.5s fallback).
  useEffect(() => {
    const target = replySplit.caption;
    if (!typewriterStarted || reducedMotion || !target || isStreaming) {
      if (reducedMotion || isStreaming || !target) setTypedCaption(target);
      return;
    }
    let idx = 0;
    setTypedCaption('');
    const timer = window.setInterval(() => {
      idx += 2;
      if (idx >= target.length) {
        setTypedCaption(target);
        window.clearInterval(timer);
      } else {
        setTypedCaption(target.slice(0, idx));
      }
    }, 18);
    return () => window.clearInterval(timer);
  }, [isStreaming, reducedMotion, replySplit.caption, typewriterStarted]);

  // Clock, online status, and optional Battery API.
  useEffect(() => {
    const clock = window.setInterval(() => setClockNow(new Date()), 30_000);
    const onOnline = () => setOnline(true);
    const onOffline = () => setOnline(false);
    window.addEventListener('online', onOnline);
    window.addEventListener('offline', onOffline);
    const nav = navigator as Navigator & { getBattery?: () => Promise<{ level: number }> };
    if (typeof nav.getBattery === 'function') {
      void nav.getBattery().then((b) => setBatteryPct(Math.round(b.level * 100))).catch(() => {});
    }
    return () => {
      window.clearInterval(clock);
      window.removeEventListener('online', onOnline);
      window.removeEventListener('offline', onOffline);
    };
  }, []);

  // Poll lightweight HUD panels (system stats + top 3 tasks + desktop level).
  useEffect(() => {
    let cancelled = false;
    const refreshPanels = () => {
      void getSystemStats().then((s) => { if (!cancelled) setSystemStats(s); }).catch(() => {});
      void getTasksSummary(3).then((t) => { if (!cancelled) setOpenTasks(t); }).catch(() => {});
      void getDesktopLevel().then((st) => {
        if (!cancelled) {
          setDesktopLevelState(st.level);
          setKillSwitchActive(st.kill_switch);
        }
      }).catch(() => {});
    };
    refreshPanels();
    const timer = window.setInterval(refreshPanels, 30_000);
    return () => { cancelled = true; window.clearInterval(timer); };
  }, []);

  useEffect(() => {
    return () => {
      if (toastTimerRef.current !== null) window.clearTimeout(toastTimerRef.current);
      if (bootTimerRef.current !== null) window.clearInterval(bootTimerRef.current);
      stopBrowserSpeech();
    };
  }, []);

  // Load browser voices asynchronously (voiceschanged).
  useEffect(() => {
    if (!hasBrowserTts) {
      setVoiceNote('Browser speech synthesis is unavailable in this browser.');
      return;
    }
    let cancelled = false;
    void loadBrowserVoices().then((loaded) => {
      if (cancelled) return;
      setVoices(loaded);
      if (!loaded.length) setVoiceNote('No browser voices are installed on this device.');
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

  // Synthetic word-pulse decay when speechSynthesis boundary fires.
  useEffect(() => {
    if (!browserSpeaking) {
      setWordPulse(0);
      return;
    }
    const timer = window.setInterval(() => setWordPulse((p) => Math.max(0.18, p * 0.72)), 90);
    return () => window.clearInterval(timer);
  }, [browserSpeaking]);

  const speakText = useCallback(async (rawText: string, options?: { full?: boolean }) => {
    if (!speakerOn) return;
    const speakable = options?.full ? rawText.trim() : buildSpeakableHudText(rawText, 'sir');
    if (!speakable) return;
    setSpeechOutputPending(true);
    try {
      try {
        const claim = await fetch('/v1/daemon/control', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ action: 'page_voice_start' }),
        });
        const claimState = claim.ok ? await claim.json() as { ok?: boolean } : null;
        if (!claimState?.ok) return;
      } catch {
        if (daemonRunning) return;
      }

      if (useServerAudio) {
        const notice = await useTtsStore
          .getState()
          .speak(`friday-${Date.now()}`, speakable, { friday: true });
        if (notice) setVoiceNote(notice);
        return;
      }
      await speakWithBrowser(speakable, {
        voiceUri: prefs.voiceUri,
        rate: prefs.rate,
        pitch: prefs.pitch,
        onStart: () => {
          if (typewriterFallbackRef.current !== null) {
            window.clearTimeout(typewriterFallbackRef.current);
            typewriterFallbackRef.current = null;
          }
          setTypewriterStarted(true);
          setBrowserSpeaking(true);
          setWordPulse(0.65);
        },
        onBoundary: () => setWordPulse(0.95),
        onEnd: () => { setBrowserSpeaking(false); setWordPulse(0); },
        onUnavailable: (note) => setVoiceNote(note),
      });
    } finally {
      setSpeechOutputPending(false);
    }
  }, [daemonRunning, prefs.pitch, prefs.rate, prefs.voiceUri, speakerOn, useServerAudio]);

  const speakGreetingOnce = useCallback(() => {
    greetingRequestedRef.current = true;
    if (!settings.greetingEnabled || !speakerOn || !greetingText || greetingSpokenRef.current) {
      return;
    }
    greetingSpokenRef.current = true;
    void speakText(greetingText, { full: true });
  }, [greetingText, settings.greetingEnabled, speakerOn, speakText]);

  useEffect(() => {
    if (greetingRequestedRef.current) speakGreetingOnce();
  }, [speakGreetingOnce]);

  const stopAllSpeech = useCallback(() => {
    stopBrowserSpeech();
    setBrowserSpeaking(false);
    setWordPulse(0);
    useTtsStore.getState().stop();
  }, []);

  useEffect(() => {
    if (!ttsError) return;
    showErrorToast(ttsError);
    useTtsStore.getState().stop();
  }, [showErrorToast, ttsError]);

  const finishBoot = useCallback(() => {
    if (bootTimerRef.current !== null) {
      window.clearInterval(bootTimerRef.current);
      bootTimerRef.current = null;
    }
    if (bootDoneRef.current) return;
    bootDoneRef.current = true;
    setBootIndex(BOOT_SEQUENCE_LINES.length);
    if (hudPrefs.sounds) playUiBlip('wake');
  }, [hudPrefs.sounds]);

  const wakeFriday = useCallback(() => {
    if (awake || wakeStartedRef.current) return;
    wakeStartedRef.current = true;
    speakGreetingOnce();
    setAwake(true);
    if (reducedMotion || bootDoneRef.current) {
      finishBoot();
      return;
    }
    setBootIndex(0);
    let step = 0;
    bootTimerRef.current = window.setInterval(() => {
      step += 1;
      if (step >= BOOT_SEQUENCE_LINES.length) {
        finishBoot();
      } else {
        setBootIndex(step);
      }
    }, 600);
  }, [awake, finishBoot, reducedMotion, speakGreetingOnce]);

  useEffect(() => {
    if (awake) return;
    const onFirstKey = (event: KeyboardEvent) => {
      if (event.code !== 'Space') return;
      wakeFriday();
      event.preventDefault();
      event.stopPropagation();
    };
    window.addEventListener('keydown', onFirstKey, true);
    return () => {
      window.removeEventListener('keydown', onFirstKey, true);
    };
  }, [awake, wakeFriday]);

  // Auto-select a fast tool-capable free OpenRouter model when available.
  useEffect(() => {
    let cancelled = false;
    void Promise.all([
      getCloudKeyStatus().catch(() => ({} as Record<string, boolean>)),
      getOpenRouterFreeModels({ toolsOnly: true }).catch(() => ({ source: 'none', models: [] })),
    ]).then(([keys, free]) => {
      if (cancelled) return;
      const hasKey = Boolean(keys.OPENROUTER_API_KEY);
      const routedPool = free.models
        .map((m) => m.routed_id || toOpenRouterRoutedId(m.id))
        .filter((id) => id.startsWith('openrouter/'));
      setFreePool(routedPool);
      if (hasKey && isTinyLocalModel(selectedModel) && routedPool.length > 0) {
        setSelectedModel(routedPool[0]);
        setModelHint('');
        return;
      }
      if (selectedModel && !selectedModel.startsWith('openrouter/') && selectedModel.endsWith(':free')) {
        setSelectedModel(toOpenRouterRoutedId(selectedModel));
        return;
      }
      setModelHint(
        isTinyLocalModel(selectedModel)
          ? 'Local model is slow; set a free cloud model with `friday cloud use <id>`.'
          : '',
      );
    });
    return () => { cancelled = true; };
  }, [selectedModel, setSelectedModel]);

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

  // Speak completed assistant replies; never speak provider errors.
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
    if (isProviderErrorText(last.content)) {
      const mapped = mapProviderErrorForVoice(last.content);
      showErrorToast(mapped.short);
      if (mapped.shouldRotate && rotationCount < 2 && freePool.length > 0) {
        const nextModel = freePool.find((id) => id !== selectedModel);
        if (nextModel) {
          setRotationCount((c) => c + 1);
          setSelectedModel(nextModel);
          pushAction(`model switched -> ${nextModel}`);
        }
      }
      return;
    }
    speakText(last.content);
  }, [activeId, freePool, isStreaming, messages, pushAction, rotationCount, selectedModel, setSelectedModel, showErrorToast, speakText, speakerOn]);

  const resolveApproval = useCallback(async (approved: boolean) => {
    const current = pendingApproval;
    setPendingApproval(null);
    if (approvalTimerRef.current !== null) {
      window.clearTimeout(approvalTimerRef.current);
      approvalTimerRef.current = null;
    }
    if (!current) return;
    if (!approved) {
      const denied = 'Okay, cancelled. Nothing was changed.';
      pushAction(`${current.actionLog.split(':')[0] || 'open_app'}: denied`);
      setLocalReply(denied);
      speakText(denied);
      return;
    }
    setChecking(true);
    setLocalReply('Checking...');
    speakText('Checking...');
    try {
      const res = await runFridayCommand(current.text, { approved: true });
      if (!res.matched || res.success === false) {
        throw new Error('The confirmed action did not complete.');
      }
      if (res.action_log) pushAction(res.action_log);
      const fullResult = res.content?.trim() || res.reply?.trim() || 'Done.';
      setLocalReply(fullResult);
      if (splitReplyForHud(fullResult).hasDetails) setDetailsOpen(true);
      if (hudPrefs.sounds) playUiBlip('ok');
      speakText(res.reply?.trim() || fullResult);
      if (/^add task\b/i.test(current.text)) {
        void getTasksSummary(3).then(setOpenTasks).catch(() => {});
      }
    } catch {
      const message = "I couldn't complete that. Please try again.";
      setLocalReply(message);
      pushAction(`${current.actionLog.split(':')[0] || 'action'}: failed`);
      speakText(message);
    } finally {
      setChecking(false);
    }
  }, [hudPrefs.sounds, pendingApproval, pushAction, speakText]);

  useEffect(() => {
    speakTextRef.current = speakText;
  }, [speakText]);

  // Single-voice lock: tell the daemon to pause mic & TTS while /friday is recording or speaking.
  const pageVoiceActive = orbListening || browserSpeaking || ttsState === 'speaking';
  useEffect(() => {
    const action = pageVoiceActive ? 'page_voice_start' : 'page_voice_end';
    void fetch('/v1/daemon/control', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action }),
    }).catch(() => {});
  }, [pageVoiceActive]);

  useEffect(() => {
    const release = () => {
      void fetch('/v1/daemon/control', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: 'page_voice_end' }),
        keepalive: true,
      }).catch(() => {});
    };
    window.addEventListener('beforeunload', release);
    return () => {
      window.removeEventListener('beforeunload', release);
      release();
    };
  }, []);

  const sendTranscriptToChat = useCallback(async (transcript: string) => {
    const trimmed = transcript.trim();
    if (!trimmed || voiceOutputActive) return;
    if (hudPrefs.sounds) playUiBlip('send');
    const voiceCommand = parseFridayVoiceCommand(trimmed);
    if (voiceCommand?.type === 'confirm') {
      if (pendingApproval) {
        void resolveApproval(voiceCommand.approved);
      } else {
        const message = voiceCommand.approved
          ? 'Nothing is waiting for confirmation.'
          : 'Okay, cancelled. Nothing was changed.';
        setLocalReply(message);
        speakText(message);
      }
      return;
    }
    if (pendingApproval) {
      const message = 'Please answer yes or no to the pending confirmation first.';
      setLocalReply(message);
      speakText(message);
      return;
    }
    if (voiceCommand?.type === 'add-task') {
      const commandText = getFridayActionCommand(voiceCommand);
      if (!commandText) return;
      const prompt = `Add task "${voiceCommand.title}"? Say yes to save it, or no to cancel.`;
      setPendingApproval({
        text: commandText,
        prompt,
        actionLog: 'task_tracker: awaiting confirmation',
      });
      pushAction('task_tracker -> awaiting confirmation');
      setLocalReply(prompt);
      speakText(prompt);
      if (approvalTimerRef.current !== null) window.clearTimeout(approvalTimerRef.current);
      approvalTimerRef.current = window.setTimeout(() => {
        setPendingApproval(null);
        pushAction('task_tracker confirmation timed out: denied');
      }, APPROVAL_TIMEOUT_MS);
      return;
    }
    if (voiceCommand?.type === 'capabilities') {
      setLocalReply(FRIDAY_CAPABILITIES_REPLY);
      setDetailsOpen(splitReplyForHud(FRIDAY_CAPABILITIES_REPLY).hasDetails);
      pushAction('capabilities -> listed');
      speakText(FRIDAY_CAPABILITIES_REPLY);
      return;
    }
    if (
      voiceCommand?.type === 'standup'
      || voiceCommand?.type === 'task-triage'
      || voiceCommand?.type === 'repo-health-check'
    ) {
      const commandText = getFridayActionCommand(voiceCommand);
      if (!commandText) return;
      setChecking(true);
      setLocalReply('Checking...');
      speakText('Checking...');
      try {
        const result = await runFridayCommand(commandText);
        if (result.needs_approval) {
          const prompt = result.approval_prompt || 'May I run this? Say yes or no.';
          setPendingApproval({
            text: commandText,
            prompt,
            actionLog: result.action_log || `${voiceCommand.type}: awaiting confirmation`,
          });
          setLocalReply(prompt);
          speakText(prompt);
          if (approvalTimerRef.current !== null) window.clearTimeout(approvalTimerRef.current);
          approvalTimerRef.current = window.setTimeout(() => {
            setPendingApproval(null);
            pushAction('confirmation timed out: denied');
          }, APPROVAL_TIMEOUT_MS);
          return;
        }
        if (!result.matched || result.success === false) {
          throw new Error('The requested command did not complete.');
        }
        if (result.action_log) pushAction(result.action_log);
        const fullResult = result.content?.trim() || result.reply?.trim() || 'Finished.';
        setLocalReply(fullResult);
        if (splitReplyForHud(fullResult).hasDetails) setDetailsOpen(true);
        if (hudPrefs.sounds) playUiBlip('ok');
        speakText(result.reply?.trim() || fullResult);
      } catch {
        const message = "I couldn't complete that. Please try again.";
        setLocalReply(message);
        pushAction(`${voiceCommand.type}: failed`);
        speakText(message);
      } finally {
        setChecking(false);
      }
      return;
    }
    try {
      const cmd = await runFridayCommand(trimmed);
      if (cmd.matched) {
        if (cmd.action_log) pushAction(cmd.action_log);
        if (cmd.needs_approval) {
          setPendingApproval({
            text: trimmed,
            prompt: cmd.approval_prompt || 'Allow this action?',
            actionLog: cmd.action_log || 'awaiting approval',
          });
          if (approvalTimerRef.current !== null) window.clearTimeout(approvalTimerRef.current);
          approvalTimerRef.current = window.setTimeout(() => {
            setPendingApproval(null);
            pushAction('approval timed out: denied');
          }, APPROVAL_TIMEOUT_MS);
          speakText(cmd.approval_prompt || 'Shall I proceed with that, sir?');
          return;
        }
        if (cmd.reply) {
          setLocalReply(cmd.content || cmd.reply);
          speakText(cmd.reply);
        }
        return;
      }

      const needsDesktopAgent =
        /^(?:open|launch|close|click|type|search|look at|read|find|create|make|scroll|take a screenshot|screenshot)\b/i
          .test(trimmed);
      if (needsDesktopAgent) {
        const agent = await runFridayAgent(trimmed);
        if (agent.needs_approval) {
          const prompt = agent.reply || 'Allow this plan?';
          setPendingApproval({
            text: trimmed,
            prompt,
            actionLog: `agent(${agent.approval_kind || 'plan'}): awaiting approval`,
          });
          if (approvalTimerRef.current !== null) window.clearTimeout(approvalTimerRef.current);
          approvalTimerRef.current = window.setTimeout(() => {
            setPendingApproval(null);
            pushAction('plan approval timed out: denied');
          }, APPROVAL_TIMEOUT_MS);
          speakText(prompt);
          return;
        }
        if (agent.reply) {
          setLocalReply(agent.reply);
          speakText(agent.reply);
          if (agent.ok) return;
        }
      }

      const response = await fridayVoiceChat(trimmed, {
        model: selectedModel,
        history: messages
          .slice(-12)
          .filter((message) => message.role === 'user' || message.role === 'assistant')
          .map(({ role, content }) => ({ role, content })),
      });
      setLocalReply(response.reply);
      setModelHint(`Voice model: ${response.model}`);
      if (response.fallback_notice) showErrorToast(response.fallback_notice);
      const store = useAppStore.getState();
      const conversationId = store.activeId || store.createConversation(selectedModel);
      const timestamp = Date.now();
      store.addMessage(conversationId, {
        id: generateId(),
        role: 'user',
        content: trimmed,
        timestamp,
      });
      store.addMessage(conversationId, {
        id: generateId(),
        role: 'assistant',
        content: response.reply,
        timestamp: timestamp + 1,
      });
      speakText(response.reply);
    } catch (err) {
      showErrorToast(err instanceof Error ? err.message : 'Voice request failed.');
    }
  }, [hudPrefs.sounds, messages, pendingApproval, pushAction, resolveApproval, selectedModel, showErrorToast, speakText, voiceOutputActive]);

  useEffect(() => {
    const onPreview = (event: Event) => {
      const detail = (event as CustomEvent<{ text?: string }>).detail;
      setVoiceLine(detail?.text?.trim() || 'Listening...');
    };
    window.addEventListener('friday-mode-speech-preview', onPreview);
    return () => window.removeEventListener('friday-mode-speech-preview', onPreview);
  }, []);

  useEffect(() => {
    const onTranscript = (event: Event) => {
      const detail = (event as CustomEvent<{ text?: string }>).detail;
      const transcript = detail?.text?.trim();
      if (!transcript || voiceOutputActive) return;
      setVoiceLine(transcript);
      pushAction(`voice -> ${transcript.slice(0, 32)}`);
      void sendTranscriptToChat(transcript);
    };
    window.addEventListener('friday-mode-transcript', onTranscript);
    return () => window.removeEventListener('friday-mode-transcript', onTranscript);
  }, [pushAction, sendTranscriptToChat, voiceOutputActive]);

  const holdToTalk = useCallback((held: boolean) => {
    if (!speechEnabled || checking || voiceOutputActive) return;
    if (held) {
      if (!awake) {
        wakeFriday();
        return;
      }
      stopAllSpeech();
      window.dispatchEvent(new Event('friday-mode-push-to-talk-start'));
    } else {
      window.dispatchEvent(new Event('friday-mode-push-to-talk-stop'));
    }
  }, [awake, checking, speechEnabled, stopAllSpeech, voiceOutputActive, wakeFriday]);

  const handleStopDesktop = useCallback(async () => {
    stopAllSpeech();
    setPendingApproval(null);
    setKillSwitchActive(true);
    setDesktopLevelState(0);
    pushAction('kill_switch -> stop: denied');
    try { await stopDesktopControl(); } catch { /* local state already reset */ }
  }, [pushAction, stopAllSpeech]);

  const handleDesktopLevelChange = useCallback(async (nextLevel: number) => {
    if (nextLevel >= 2 && nextLevel > desktopLevel) {
      const ok = window.confirm(
        `Raise desktop control to level ${nextLevel}? Friday will ask for approval before controlling your PC.`,
      );
      if (!ok) return;
    }
    try {
      const st = await setDesktopLevel(nextLevel);
      setDesktopLevelState(st.level);
      setKillSwitchActive(st.kill_switch);
      pushAction(`desktop_level -> L${st.level}: ok`);
    } catch (err) {
      showErrorToast(err instanceof Error ? err.message : 'Could not change desktop level.');
    }
  }, [desktopLevel, pushAction, showErrorToast]);

  const toggleSpeaker = useCallback(() => {
    const enabled = !speakerOn;
    updatePrefs({ speakerOn: enabled });
    updateSettings({ voiceOutputEnabled: enabled, voiceAutoplay: enabled });
    if (!enabled) stopAllSpeech();
  }, [speakerOn, stopAllSpeech, updatePrefs, updateSettings]);

  // Unified HUD keyboard shortcuts + Space hold + Ctrl+Alt+Q kill switch.
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (bootIndex >= 0 && bootIndex < BOOT_SEQUENCE_LINES.length) {
        finishBoot();
        return;
      }
      if (event.ctrlKey && event.altKey && event.key.toLowerCase() === 'q') {
        event.preventDefault();
        void handleStopDesktop();
        return;
      }
      const tag = (event.target as HTMLElement | null)?.tagName;
      const action = mapHudHotkey(event.key, {
        targetTag: tag,
        ctrl: event.ctrlKey,
        alt: event.altKey,
        meta: event.metaKey,
      });
      if (!action) return;
      if (action === 'cancel') {
        stopAllSpeech();
        holdToTalk(false);
        setPopoverOpen(false);
        setHelpOpen(false);
        setDetailsOpen(false);
        setTranscriptOpen(false);
      } else if (action === 'toggle_mute') {
        toggleSpeaker();
      } else if (action === 'toggle_details') {
        setDetailsOpen((v) => !v);
      } else if (action === 'toggle_transcript') {
        setTranscriptOpen((v) => !v);
      } else if (action === 'toggle_hud') {
        updateHudPrefs({ showPanels: !hudPrefs.showPanels });
      } else if (action === 'toggle_help') {
        setHelpOpen((v) => !v);
      } else if (action === 'toggle_fullscreen') {
        if (!document.fullscreenElement) void document.documentElement.requestFullscreen?.().catch(() => {});
        else void document.exitFullscreen?.().catch(() => {});
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => {
      window.removeEventListener('keydown', onKeyDown);
    };
  }, [bootIndex, finishBoot, handleStopDesktop, hudPrefs.showPanels, holdToTalk, stopAllSpeech, toggleSpeaker, updateHudPrefs]);

  const handleSpeechError = useCallback((message: string) => showErrorToast(message), [showErrorToast]);

  const isListening = orbListening;
  const isSpeaking = browserSpeaking || ttsState === 'speaking';
  const hudState = resolveHudState({
    error: flickerError,
    approval: Boolean(pendingApproval),
    listening: isListening,
    speaking: isSpeaking,
    thinking: checking || isStreaming || ttsState === 'loading',
  });
  const activeLevel = isSpeaking ? (browserSpeaking ? wordPulse : ttsLevel) : (isListening ? Math.max(0.45, orbLevel) : orbLevel);
  const statusLabel = !awake
    ? 'Press Space or hold the orb to wake Friday'
    : hudState === 'thinking' ? 'Checking...'
      : hudState === 'speaking' ? 'Speaking'
        : hudState === 'listening' ? 'Listening'
          : hudState === 'approval' ? 'Awaiting approval'
            : hudState === 'error' ? 'Fault detected'
              : 'Ready';

  const isBooting = bootIndex >= 0 && bootIndex < BOOT_SEQUENCE_LINES.length;
  const showHudPanels = hudPrefs.showPanels && hudPrefs.density === 'full';
  const hasAnyStats = systemStats.cpu_percent !== null || systemStats.ram_percent !== null || systemStats.disk_percent !== null;

  return (
    <main className={`friday-mode hud-theme-${hudPrefs.theme}${pageHidden ? ' friday-mode-hidden' : ''}${reducedMotion ? ' friday-mode-reduced' : ''}`}>
      <div className="hud-grid-bg" aria-hidden="true" />
      <div className="hud-scanlines" aria-hidden="true" />
      <HudParticleField reducedMotion={reducedMotion} hidden={pageHidden} />

      <header className="friday-mode-topbar">
        <div className="friday-mode-brand">
          <span className="friday-mode-mark">F</span>
          <span>OpenFriday</span>
          <span className="friday-level-chip" title={`Desktop level ${desktopLevel}${killSwitchActive ? ' (stopped)' : ''}`}>
            L{desktopLevel}
          </span>
        </div>
        <div className="friday-mode-top-status">
          <span className="friday-model" title={selectedModel}>{selectedModel || 'No model selected'}</span>
          {selectedModel.endsWith(':free') && <span className="hud-free-badge">free</span>}
          <span className={`friday-mode-status-dot friday-mode-status-${hudState}`} aria-hidden="true" />
          <span>{statusLabel}</span>
        </div>
        <nav className="friday-mode-controls" aria-label="Friday mode controls">
          <button type="button" className="friday-mode-icon-button" onClick={() => updateHudPrefs({ showPanels: !hudPrefs.showPanels })} title="Toggle HUD panels (H)" aria-label="Toggle HUD panels">
            <PanelLeft size={16} />
          </button>
          <button type="button" className="friday-mode-icon-button" onClick={() => setDetailsOpen((v) => !v)} title="Details drawer (D)" aria-label="Details drawer">
            <FileText size={16} />
          </button>
          <button type="button" className="friday-mode-icon-button" onClick={() => setTranscriptOpen((v) => !v)} title="Transcript (T)" aria-label="Transcript">
            <MessageSquare size={16} />
          </button>
          <button type="button" className="friday-mode-icon-button" onClick={() => { if (speechEnabled) holdToTalk(false); updateSettings({ speechEnabled: !speechEnabled }); }} aria-label={speechEnabled ? 'Mute microphone' : 'Unmute microphone'} aria-pressed={speechEnabled}>
            {speechEnabled ? <Mic size={16} /> : <MicOff size={16} />}
          </button>
          <button type="button" className="friday-mode-icon-button" onClick={toggleSpeaker} aria-label={speakerOn ? 'Turn voice replies off' : 'Turn voice replies on'} aria-pressed={speakerOn}>
            {speakerOn ? <Volume2 size={16} /> : <VolumeX size={16} />}
          </button>
          <button type="button" className="friday-mode-icon-button" onClick={() => setHelpOpen((v) => !v)} title="Shortcuts (?)" aria-label="Keyboard shortcuts">
            <HelpCircle size={16} />
          </button>
          <button type="button" className="friday-mode-icon-button" onClick={() => setPopoverOpen((v) => !v)} aria-label="Settings" aria-expanded={popoverOpen}>
            <Settings2 size={16} />
          </button>
          <button type="button" className="friday-mode-icon-button" onClick={() => { holdToTalk(false); navigate(fridayModeExitPath()); }} aria-label="Exit Friday mode" title="Exit Friday mode">
            <ArrowLeft size={16} />
          </button>
        </nav>
      </header>

      {desktopLevel >= 2 && (
        <div className="friday-control-banner" role="status">
          <span>Friday is controlling your PC (Level {desktopLevel})</span>
          <button type="button" onClick={() => void handleStopDesktop()}>Stop (Ctrl+Alt+Q)</button>
        </div>
      )}

      {/* Collapsible glass HUD panels */}
      {showHudPanels && (
        <div className="hud-panels-layer">
          <aside className="hud-panel hud-panel-tl" aria-label="System status">
            <h4>SYSTEM</h4>
            <div className="hud-row"><span>TIME</span><span>{clockNow.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}</span></div>
            <div className="hud-row"><span>DATE</span><span>{clockNow.toLocaleDateString()}</span></div>
            <div className="hud-row"><span>NET</span><span>{online ? 'online' : 'offline'}</span></div>
            {batteryPct !== null && <div className="hud-row"><span>BAT</span><span>{batteryPct}%</span></div>}
            {hasAnyStats && systemStats.cpu_percent !== null && <div className="hud-row"><span>CPU</span><span>{Math.round(systemStats.cpu_percent)}%</span></div>}
            {hasAnyStats && systemStats.ram_percent !== null && <div className="hud-row"><span>RAM</span><span>{Math.round(systemStats.ram_percent)}%</span></div>}
            {hasAnyStats && systemStats.disk_percent !== null && <div className="hud-row"><span>DISK</span><span>{Math.round(systemStats.disk_percent)}%</span></div>}
          </aside>

          <aside className="hud-panel hud-panel-tr" aria-label="Assistant status">
            <h4>ASSISTANT</h4>
            <div className="hud-row"><span>DAEMON</span><span>{daemonRunning ? daemonVoiceState : 'off'}</span></div>
            <div className="hud-row"><span>VOICE</span><span>{useServerAudio ? 'server' : 'browser'}</span></div>
            <div className="hud-row"><span>STT</span><span>{prefs.sttLang}</span></div>
            <div className="hud-row"><span>LEVEL</span><span>L{desktopLevel}</span></div>
            <div className="hud-row"><span>THEME</span><span>{hudPrefs.theme}</span></div>
          </aside>

          <aside className="hud-panel hud-panel-bl" aria-label="Open tasks">
            <h4>TASKS</h4>
            {openTasks.length === 0 ? (
              <p className="hud-empty">No open tasks.</p>
            ) : (
              <ul className="hud-list">
                {openTasks.map((t, i) => <li key={i}>{t}</li>)}
              </ul>
            )}
          </aside>

          <aside className="hud-panel hud-panel-br" aria-label="Action log">
            <h4>ACTIONS</h4>
            {actionHistory.length === 0 ? (
              <p className="hud-empty">No actions yet.</p>
            ) : (
              <ul className="hud-list">
                {actionHistory.map((a, i) => (
                  <li key={i} className={`hud-act-${a.status}`}>
                    {a.status === 'ok' ? <CheckCircle2 size={11} /> : <ShieldAlert size={11} />}
                    <span>{a.text}</span>
                  </li>
                ))}
              </ul>
            )}
          </aside>
        </div>
      )}

      {/* Center core + captions */}
      <section className="friday-mode-center" aria-label="Friday voice assistant">
        {!awake && <p className="friday-mode-wake-pill" role="status">Press Space or hold the orb to wake Friday</p>}

        {voiceLine && (
          <p className="friday-mode-user-line hud-top-caption">{voiceLine}</p>
        )}

        <button
          type="button"
          className={`friday-mode-orb-button${isListening ? ' is-listening' : ''}`}
          disabled={!speechEnabled || isStreaming || checking}
          onPointerDown={(event) => {
            if (event.button !== 0) return;
            event.currentTarget.setPointerCapture(event.pointerId);
            holdToTalk(true);
          }}
          onPointerUp={() => holdToTalk(false)}
          onPointerCancel={() => holdToTalk(false)}
          onLostPointerCapture={() => holdToTalk(false)}
          aria-label={isListening ? 'Release to send voice message' : 'Hold to speak'}
        >
          <FridayHudCore state={hudState} level={activeLevel} reducedMotion={reducedMotion} hidden={pageHidden} />
        </button>

        {isBooting ? (
          <div className="hud-boot-box" role="status">
            <div className="hud-boot-bar">
              <span style={{ width: `${((bootIndex + 1) / BOOT_SEQUENCE_LINES.length) * 100}%` }} />
            </div>
            <p>{BOOT_SEQUENCE_LINES[bootIndex]}</p>
          </div>
        ) : (
          <div className="friday-mode-transcript" aria-live="polite" aria-atomic="false">
            <p className="friday-mode-reply">{typedCaption}</p>
            {replySplit.hasDetails && (
              <button type="button" className="friday-mode-expand" onClick={() => setDetailsOpen(true)}>
                Open Details (D)
              </button>
            )}
          </div>
        )}

        {pendingApproval && (
          <div className="friday-approval-card" role="alertdialog" aria-label="Action approval">
            <p>{pendingApproval.prompt}</p>
            <div className="friday-approval-actions">
              <button type="button" className="friday-btn-allow" onClick={() => void resolveApproval(true)}>Allow</button>
              <button type="button" className="friday-btn-deny" onClick={() => void resolveApproval(false)}>Deny</button>
            </div>
          </div>
        )}

        {modelHint && <p className="friday-mode-help" role="status">{modelHint}</p>}
        {voiceNote && <p className="friday-mode-help" role="status">{voiceNote}</p>}
      </section>

      {/* Details drawer (D) */}
      {detailsOpen && (
        <aside className="hud-drawer hud-drawer-right" aria-label="Reply details">
          <div className="hud-drawer-header">
            <span>DETAILS</span>
            <button type="button" onClick={() => setDetailsOpen(false)} aria-label="Close details"><X size={15} /></button>
          </div>
          <div className="hud-drawer-body prose prose-invert prose-sm">
            <ReactMarkdown remarkPlugins={[remarkGfm]}>{replySplit.detailsMarkdown || 'No details available.'}</ReactMarkdown>
          </div>
        </aside>
      )}

      {/* Transcript drawer (T) */}
      {transcriptOpen && (
        <aside className="hud-drawer hud-drawer-left" aria-label="Conversation transcript">
          <div className="hud-drawer-header">
            <span>TRANSCRIPT</span>
            <button type="button" onClick={() => setTranscriptOpen(false)} aria-label="Close transcript"><X size={15} /></button>
          </div>
          <div className="hud-drawer-body">
            {messages.length === 0 ? <p className="hud-empty">No messages yet.</p> : messages.map((m) => (
              <div key={m.id} className="hud-transcript-item">
                <div className="hud-transcript-meta">
                  <span>{m.role === 'user' ? 'YOU' : 'FRIDAY'}</span>
                  <button type="button" onClick={() => void navigator.clipboard?.writeText(m.content)} aria-label="Copy message">
                    <Copy size={12} />
                  </button>
                </div>
                <ReactMarkdown remarkPlugins={[remarkGfm]}>{stripThinkTags(m.content)}</ReactMarkdown>
              </div>
            ))}
          </div>
        </aside>
      )}

      {/* Settings popover */}
      {popoverOpen && (
        <div className="friday-voice-popover" role="dialog" aria-label="HUD and voice settings">
          <div className="friday-voice-popover-header">
            <span>Settings</span>
            <button type="button" onClick={() => setPopoverOpen(false)} aria-label="Close settings"><X size={14} /></button>
          </div>
          <label>
            <span>Voice</span>
            <select value={prefs.voiceUri} onChange={(e) => updatePrefs({ voiceUri: e.target.value })}>
              <option value="">Automatic female voice</option>
              {voices.filter(isFemaleVoice).map((v) => <option key={v.voiceURI} value={v.voiceURI}>{v.name} ({v.lang})</option>)}
            </select>
          </label>
          <label>
            <span>Rate: {prefs.rate.toFixed(1)}x</span>
            <input type="range" min="0.7" max="1.5" step="0.1" value={prefs.rate} onChange={(e) => updatePrefs({ rate: Number(e.target.value) })} />
          </label>
          <label>
            <span>Pitch: {prefs.pitch.toFixed(1)}</span>
            <input type="range" min="0.7" max="1.4" step="0.1" value={prefs.pitch} onChange={(e) => updatePrefs({ pitch: Number(e.target.value) })} />
          </label>
          <label>
            <span>Mic language (one at a time)</span>
            <select value={prefs.sttLang} onChange={(e) => updatePrefs({ sttLang: e.target.value })}>
              <option value="en-IN">English (India)</option>
              <option value="hi-IN">Hindi (हिन्दी)</option>
              <option value="en-US">English (US)</option>
              <option value="ur-PK">Urdu (Pakistan)</option>
            </select>
          </label>
          <label>
            <span>Theme</span>
            <select value={hudPrefs.theme} onChange={(e) => updateHudPrefs({ theme: e.target.value as HudTheme })}>
              <option value="amber">Amber (#F59E0B)</option>
              <option value="ice">Ice Blue (#38BDF8)</option>
            </select>
          </label>
          <label>
            <span>HUD density</span>
            <select value={hudPrefs.density} onChange={(e) => updateHudPrefs({ density: e.target.value as HudDensity })}>
              <option value="full">Full panels</option>
              <option value="minimal">Minimal</option>
            </select>
          </label>
          <label>
            <span>Desktop control level</span>
            <select value={desktopLevel} onChange={(e) => void handleDesktopLevelChange(Number(e.target.value))}>
              <option value={0}>Level 0 — open_app only</option>
              <option value={1}>Level 1 — files, web, windows, media, screen</option>
              <option value={2}>Level 2 — input control (approval per action)</option>
              <option value={3}>Level 3 — multi-step task plans</option>
            </select>
          </label>
          <label className="friday-voice-checkbox">
            <input type="checkbox" checked={hudPrefs.sounds} onChange={(e) => updateHudPrefs({ sounds: e.target.checked })} />
            <span>Subtle UI sounds (synthesized)</span>
          </label>
          <label className="friday-voice-checkbox">
            <input type="checkbox" checked={daemonRunning} disabled readOnly />
            <span>Local wake word &ldquo;Friday&rdquo; (voice daemon)</span>
          </label>
          <p className="text-[11px] text-amber-300">
            {daemonRunning
              ? 'Wake detection runs locally; post-wake audio is sent to the speech service.'
              : 'Start `friday daemon start` to enable local wake detection.'}
          </p>
          <div className="mt-2">
            <BackgroundFridayCard />
          </div>
          <div className="mt-2">
            <SkillsPanel compact />
          </div>
        </div>
      )}

      {/* Shortcuts overlay (?) */}
      {helpOpen && (
        <div className="hud-help-overlay" role="dialog" aria-label="Keyboard shortcuts">
          <div className="hud-drawer-header">
            <span>SHORTCUTS</span>
            <button type="button" onClick={() => setHelpOpen(false)} aria-label="Close shortcuts"><X size={14} /></button>
          </div>
          <div className="hud-row"><span>Hold Space</span><span>Talk</span></div>
          <div className="hud-row"><span>Esc</span><span>Stop / Close</span></div>
          <div className="hud-row"><span>M</span><span>Mute voice</span></div>
          <div className="hud-row"><span>D</span><span>Details drawer</span></div>
          <div className="hud-row"><span>T</span><span>Transcript</span></div>
          <div className="hud-row"><span>H</span><span>HUD panels</span></div>
          <div className="hud-row"><span>F</span><span>Fullscreen</span></div>
          <div className="hud-row"><span>Ctrl+Alt+Q</span><span>Kill switch (L0)</span></div>
        </div>
      )}

      {toast && (
        <div className="friday-error-toast" role="alert">
          <div className="friday-error-toast-row">
            <span>{toast.short}</span>
            <div className="friday-error-toast-actions">
              {toast.details !== toast.short && (
                <button type="button" onClick={() => setToast((prev) => (prev ? { ...prev, expanded: !prev.expanded } : null))}>
                  {toast.expanded ? 'Hide' : 'Details'}
                </button>
              )}
              <button type="button" onClick={() => setToast(null)} aria-label="Dismiss error"><X size={13} /></button>
            </div>
          </div>
          {toast.expanded && <p className="friday-error-toast-details">{toast.details}</p>}
        </div>
      )}

      <footer className="friday-mode-hint">
        <span>Hold Space or hold the orb to talk · Press ? for shortcuts.</span>
      </footer>
      <InputArea
        hidden
        fridayMode
        onSpeechError={handleSpeechError}
        speechBlocked={checking || voiceOutputActive}
      />
    </main>
  );
}
