export interface FridayDaemonStatusSnapshot {
  running: boolean;
  last_caption?: unknown;
  last_reply?: unknown;
  last_event_at?: unknown;
}

export interface FridayDaemonVoiceEvent {
  signature: string;
  caption: string;
  reply: string;
  occurredAt: number;
}

export function readFridayDaemonVoiceEvent(
  status: FridayDaemonStatusSnapshot,
): FridayDaemonVoiceEvent {
  const caption = status.running
    ? String(status.last_caption || '')
      .trim()
      .replace(/\[unk\]/gi, '')
      .replace(/\s+/g, ' ')
      .trim()
    : '';
  const reply = status.running ? String(status.last_reply || '').trim() : '';
  const occurredAt = status.running && Number.isFinite(Number(status.last_event_at))
    ? Number(status.last_event_at) * 1000
    : 0;
  return {
    signature: `${caption}||${reply}`,
    caption,
    reply,
    occurredAt,
  };
}

export function isFreshFridayDaemonVoiceEvent(
  previousSignature: string | null,
  event: FridayDaemonVoiceEvent,
  pageStartedAt: number,
): boolean {
  return previousSignature !== event.signature
    && Boolean(event.caption || event.reply)
    && event.occurredAt >= pageStartedAt;
}
