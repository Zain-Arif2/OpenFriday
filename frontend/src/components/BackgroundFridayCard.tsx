/**
 * Pure state helpers and Settings card for "Background Friday" daemon control.
 */

import { useCallback, useEffect, useState } from 'react';

export interface DaemonStatusPayload {
  running: boolean;
  pid: number | null;
  uptime_seconds?: number;
  voice_state?: 'listening' | 'paused';
  gestures_enabled?: boolean;
  camera_owner?: 'daemon' | 'browser' | 'page' | 'none' | null;
  wake_words?: string[];
  ram_mb?: number | null;
}

export function derivePageControls(status: DaemonStatusPayload | null): {
  daemonRunning: boolean;
  pageGesturesDisabled: boolean;
  pageGesturesNote: string;
  pageHandsFreeDefaultOff: boolean;
  handsFreeNote: string;
} {
  const daemonRunning = Boolean(status?.running);
  const owner = status?.camera_owner || 'none';
  const pageGesturesDisabled = owner === 'daemon';
  const pageGesturesNote = pageGesturesDisabled
    ? 'Camera is currently held by Background Friday. Disable daemon gestures to use page gestures.'
    : '';
  const pageHandsFreeDefaultOff = daemonRunning;
  const handsFreeNote = daemonRunning
    ? 'Background Friday is already listening — keeping page hands-free off to avoid double handling.'
    : '';
  return {
    daemonRunning,
    pageGesturesDisabled,
    pageGesturesNote,
    pageHandsFreeDefaultOff,
    handsFreeNote,
  };
}

export function BackgroundFridayCard() {
  const [status, setStatus] = useState<DaemonStatusPayload | null>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState('');

  const refresh = useCallback(async () => {
    try {
      const res = await fetch('/v1/daemon/status');
      if (res.ok) {
        const data = (await res.json()) as DaemonStatusPayload;
        setStatus(data);
      }
    } catch {
      // Server unreachable; keep current state silently.
    }
  }, []);

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => void refresh(), 5000);
    return () => window.clearInterval(timer);
  }, [refresh]);

  const sendControl = async (action: string) => {
    setBusy(true);
    setNote('');
    try {
      const res = await fetch('/v1/daemon/control', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action }),
      });
      const data = (await res.json()) as { ok?: boolean; message?: string };
      if (!res.ok || data.ok === false) {
        setNote(data.message || 'Could not update background daemon.');
      }
      await refresh();
    } catch {
      setNote('Background daemon control endpoint unreachable.');
    } finally {
      setBusy(false);
    }
  };

  const derived = derivePageControls(status);
  const voiceListening = status?.voice_state === 'listening';
  const gesturesOn = Boolean(status?.gestures_enabled);

  return (
    <div className="rounded-lg border border-amber-500/30 bg-zinc-950/80 p-3 text-xs text-zinc-200">
      <div className="mb-1 flex items-center justify-between">
        <span className="font-mono uppercase tracking-wider text-amber-400">
          Background Friday
        </span>
        <span className="font-mono text-[11px] text-zinc-400">
          {derived.daemonRunning ? `Running (PID ${status?.pid ?? '?'})` : 'Stopped'}
        </span>
      </div>
      <p className="mb-2 text-[11px] text-zinc-400">
        Keeps working when this page is closed.
      </p>
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          disabled={busy}
          onClick={() => void sendControl(voiceListening ? 'voice_off' : 'voice_on')}
          className="rounded border border-amber-500/40 px-2 py-1 hover:bg-amber-500/20 disabled:opacity-50"
        >
          Voice: {voiceListening ? 'On' : 'Off'}
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={() => void sendControl(gesturesOn ? 'gestures_off' : 'gestures_on')}
          className="rounded border border-amber-500/40 px-2 py-1 hover:bg-amber-500/20 disabled:opacity-50"
        >
          Gestures: {gesturesOn ? 'On' : 'Off'}
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={() => void sendControl('pause_all')}
          className="rounded border border-zinc-600 px-2 py-1 hover:bg-zinc-800 disabled:opacity-50"
        >
          Pause all
        </button>
      </div>
      {derived.pageGesturesNote && (
        <p className="mt-2 text-[11px] text-amber-300">{derived.pageGesturesNote}</p>
      )}
      {derived.handsFreeNote && (
        <p className="mt-1 text-[11px] text-zinc-400">{derived.handsFreeNote}</p>
      )}
      {note && <p className="mt-1 text-[11px] text-amber-300">{note}</p>}
    </div>
  );
}

