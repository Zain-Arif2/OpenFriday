export type TimeBucket = 'morning' | 'afternoon' | 'evening' | 'night';

export const GREETING_VARIANTS: Record<TimeBucket, readonly string[]> = {
  morning: [
    'Good morning, {honorific}. All systems are ready when you are.',
    'Good morning, {userName}. A fresh start — what shall we tackle first?',
    'Morning, {honorific}. Everything is running quietly and awaiting your word.',
    'Good morning, {honorific}. I have everything in order for today.',
  ],
  afternoon: [
    'Good afternoon, {honorific}. All systems are ready when you are.',
    'Good afternoon, {userName}. Ready to assist whenever you wish.',
    'Afternoon, {honorific}. Everything is steady on this end — how may I help?',
    'Good afternoon, {honorific}. What would you like to move forward?',
  ],
  evening: [
    'Good evening, {honorific}. Still sharp and at your service.',
    'Good evening, {userName}. Shall we wrap up loose ends or begin something new?',
    'Evening, {honorific}. All systems are calm — just say the word.',
    'Good evening, {honorific}. How may I be of service tonight?',
  ],
  night: [
    'Working late, {honorific}. I remain quietly at your service.',
    'Late hours, {userName}. Everything is ready whenever you need a hand.',
    "Quiet night, {honorific}. Let me know what you'd like to finish up.",
    "Still here, {honorific}. Keep it concise and I'll match the pace.",
  ],
};

export function getTimeBucket(hour = new Date().getHours()): TimeBucket {
  const h = ((hour % 24) + 24) % 24;
  if (h >= 5 && h < 12) return 'morning';
  if (h >= 12 && h < 17) return 'afternoon';
  if (h >= 17 && h < 22) return 'evening';
  return 'night';
}

export function getGreeting(hour = new Date().getHours()): string {
  const bucket = getTimeBucket(hour);
  if (bucket === 'morning') return 'Good morning';
  if (bucket === 'afternoon') return 'Good afternoon';
  if (bucket === 'evening') return 'Good evening';
  return 'Working late';
}

export function buildFridayGreeting(
  userName: string,
  hour = new Date().getHours(),
): string {
  const name = userName.trim() || 'there';
  return `${getGreeting(hour)}, ${name}. How can I help? I can give you today's briefing, pick your top tasks, or check your repos.`;
}

export function pickPersonaGreeting(
  hour = new Date().getHours(),
  options: { userName?: string; honorific?: string; random?: () => number } = {},
): string {
  const userName = options.userName?.trim() || 'Zain';
  const honorific = options.honorific?.trim() || 'sir';
  const bucket = getTimeBucket(hour);
  const variants = GREETING_VARIANTS[bucket];
  const r = options.random ? options.random() : Math.random();
  const idx = Math.min(variants.length - 1, Math.max(0, Math.floor(r * variants.length)));
  return variants[idx]
    .replace(/\{userName\}/g, userName)
    .replace(/\{honorific\}/g, honorific);
}
