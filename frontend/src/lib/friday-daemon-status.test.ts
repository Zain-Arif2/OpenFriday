import { describe, expect, it } from 'vitest';
import {
  isFreshFridayDaemonVoiceEvent,
  readFridayDaemonVoiceEvent,
} from './friday-daemon-status';

describe('Friday daemon status captions', () => {
  it('clears persisted caption and reply when the daemon is stopped', () => {
    const event = readFridayDaemonVoiceEvent({
      running: false,
      last_caption: 'Hear me?',
      last_reply: 'Yes, sir?',
      last_event_at: 99,
    });

    expect(event).toEqual({
      signature: '||',
      caption: '',
      reply: '',
      occurredAt: 0,
    });
    expect(isFreshFridayDaemonVoiceEvent(null, event, 100_000)).toBe(false);
  });

  it('ignores old persisted status and accepts events after page load', () => {
    const stale = readFridayDaemonVoiceEvent({
      running: true,
      last_caption: 'Hear me?',
      last_reply: 'Yes, sir?',
      last_event_at: 99,
    });
    expect(isFreshFridayDaemonVoiceEvent(null, stale, 100_000)).toBe(false);

    const fresh = readFridayDaemonVoiceEvent({
      running: true,
      last_caption: 'Friday, check my repos',
      last_reply: 'Checking your repos.',
      last_event_at: 101,
    });
    expect(isFreshFridayDaemonVoiceEvent(stale.signature, fresh, 100_000)).toBe(true);
    expect(isFreshFridayDaemonVoiceEvent(fresh.signature, fresh, 100_000)).toBe(false);
  });
});
