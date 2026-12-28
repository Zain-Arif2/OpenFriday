export type FridayVoiceCommand =
  | { type: 'standup' }
  | { type: 'task-triage' }
  | { type: 'repo-health-check' }
  | { type: 'add-task'; title: string }
  | { type: 'capabilities' }
  | { type: 'confirm'; approved: boolean };

export const FRIDAY_CAPABILITIES_REPLY =
  'I can run task triage, check public GitHub repos, add a task after you confirm, and prepare your developer standup. I can answer general questions with the selected model, speak replies, and open approved desktop apps.';

const STANDUP_PHRASES = new Set([
  'briefing',
  'today briefing',
  'todays briefing',
  'give me a briefing',
  'give me my briefing',
  'give me today briefing',
  'daily briefing',
  'morning briefing',
  'whats my day',
  'what is my day',
  'whats on my day',
  'what is on my day',
  'aaj ka plan',
  'aaj ka plan batao',
  'aaj ki briefing do',
  'mera aaj ka plan',
  'mera aaj ka plan batao',
  'mera din ka plan batao',
  'aaj kya karna hai',
  'aaj ka din batao',
]);

const TASK_TRIAGE_PHRASES = new Set([
  'my tasks',
  'show my tasks',
  'list my tasks',
  'what should i do first',
  'what do i do first',
  'pick my top tasks',
  'top tasks batao',
  'mere tasks',
  'mere tasks batao',
  'mere tasks kya hain',
  'meri tasks dikhao',
  'aaj ke tasks',
  'aaj ke kaam',
  'mere kaam kya hain',
  'pehle kya karun',
  'mujhe pehle kya karna chahiye',
]);

const REPO_HEALTH_PHRASES = new Set([
  'check my repos',
  'check my repositories',
  'check my github repos',
  'repo health check',
  'mere repos check karo',
  'mere repos check kar do',
  'mere repository check karo',
  'github repos check karo',
  'repos dekh lo',
  'repo check karo',
]);

const CAPABILITIES_PHRASES = new Set([
  'what can you do',
  'what can friday do',
  'tum kya kar sakti ho',
  'tum kya kar sakte ho',
  'aap kya kar sakte hain',
  'main kya kar sakta hoon',
  'main kya kar sakti hoon',
  'kya kar sakti ho',
]);

const YES_PHRASES = new Set([
  'yes',
  'yeah',
  'yep',
  'allow',
  'haan',
  'han',
  'jee',
  'jee haan',
  'ji',
  'han ji',
  'theek hai',
  'bilkul',
]);
const NO_PHRASES = new Set([
  'no',
  'nope',
  'deny',
  'nahi',
  'nahin',
  'na',
  'cancel',
  'rehne do',
  'mat karo',
]);

function normalizePhrase(value: string): string {
  return value
    .toLocaleLowerCase()
    .replace(/[’']/g, '')
    .replace(/[^\p{L}\p{N}\s-]/gu, ' ')
    .replace(/\s+/g, ' ')
    .trim();
}

function removeWakeWord(value: string): string {
  return value.replace(/^\s*(?:(?:hey|hello)\s+)?friday\b[\s,:-]*/i, '').trim();
}

function parseTaskTitle(value: string): string | null {
  const patterns = [
    /^(?:please\s+)?add\s+(?:a\s+)?task(?:\s+(?:called|named))?[\s,;:-]+(.+)$/i,
    /^(?:please\s+)?task\s+add\s+karo\s+(.+)$/i,
    /^(?:ek\s+)?task\s+banao\s+(.+)$/i,
    /^(?:ek\s+)?kaam\s+add\s+karo\s+(.+)$/i,
    /^(?:ek\s+)?naya\s+task\s+add\s+karo\s+(.+)$/i,
  ];
  for (const pattern of patterns) {
    const match = value.match(pattern);
    const title = match?.[1]
      ?.trim()
      .replace(/^(?:and|to)\s+/i, '')
      .replace(/[.!?]+$/, '')
      .trim()
      .replace(/^["']|["']$/g, '');
    if (title) return title;
  }
  return null;
}

export function parseFridayVoiceCommand(transcript: string): FridayVoiceCommand | null {
  const command = removeWakeWord(transcript);
  const normalized = normalizePhrase(command);
  if (!normalized) return null;

  const title = parseTaskTitle(command);
  if (title) return { type: 'add-task', title };
  if (YES_PHRASES.has(normalized)) return { type: 'confirm', approved: true };
  if (NO_PHRASES.has(normalized)) return { type: 'confirm', approved: false };
  if (CAPABILITIES_PHRASES.has(normalized)) return { type: 'capabilities' };
  if (STANDUP_PHRASES.has(normalized)) return { type: 'standup' };
  if (TASK_TRIAGE_PHRASES.has(normalized)) return { type: 'task-triage' };
  if (REPO_HEALTH_PHRASES.has(normalized)) return { type: 'repo-health-check' };
  return null;
}

export function getFridayActionCommand(command: FridayVoiceCommand): string | null {
  switch (command.type) {
    case 'standup':
      return 'standup';
    case 'task-triage':
      return 'triage my tasks';
    case 'repo-health-check':
      return 'check my repos';
    case 'add-task':
      return `add task ${command.title}`;
    default:
      return null;
  }
}
