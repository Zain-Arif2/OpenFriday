import { describe, expect, it } from 'vitest';
import {
  buildFridayGreeting,
  getGreeting,
  getTimeBucket,
  pickPersonaGreeting,
} from './greeting';

describe('persona greetings', () => {
  it('maps hours to morning, afternoon, evening, and night buckets', () => {
    expect(getTimeBucket(6)).toBe('morning');
    expect(getTimeBucket(14)).toBe('afternoon');
    expect(getTimeBucket(19)).toBe('evening');
    expect(getTimeBucket(23)).toBe('night');
    expect(getTimeBucket(2)).toBe('night');
  });

  it('returns time-appropriate short greeting text', () => {
    expect(getGreeting(8)).toBe('Good morning');
    expect(getGreeting(15)).toBe('Good afternoon');
    expect(getGreeting(20)).toBe('Good evening');
    expect(getGreeting(1)).toBe('Working late');
  });

  it('interpolates honorific and userName deterministically', () => {
    const morning = pickPersonaGreeting(9, { userName: 'Zain', honorific: 'sir', random: () => 0 });
    expect(morning).toBe('Good morning, sir. All systems are ready when you are.');

    const named = pickPersonaGreeting(14, { userName: 'Ayesha', honorific: 'maam', random: () => 0.3 });
    expect(named).toContain('Ayesha');
  });

  it('builds a time-aware Friday greeting with the configured name and skills', () => {
    expect(buildFridayGreeting('Zain', 9)).toBe(
      "Good morning, Zain. How can I help? I can give you today's briefing, pick your top tasks, or check your repos.",
    );
    expect(buildFridayGreeting('Ayesha', 15)).toMatch(/^Good afternoon, Ayesha\./);
    expect(buildFridayGreeting('  ', 1)).toMatch(/^Working late, there\./);
  });
});

