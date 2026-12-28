import { describe, expect, it } from 'vitest';
import {
  getFridayActionCommand,
  parseFridayVoiceCommand,
} from './friday-voice-command';

describe('parseFridayVoiceCommand', () => {
  it.each([
    ['briefing', { type: 'standup' }],
    ["what's my day", { type: 'standup' }],
    ['Hey Friday, give me a briefing.', { type: 'standup' }],
    ['aaj ka plan batao', { type: 'standup' }],
    ['my tasks', { type: 'task-triage' }],
    ['what should I do first?', { type: 'task-triage' }],
    ['pehle kya karun', { type: 'task-triage' }],
    ['mere tasks batao', { type: 'task-triage' }],
    ['mere kaam kya hain', { type: 'task-triage' }],
    ['check my repos', { type: 'repo-health-check' }],
    ['Friday, mere repos check karo', { type: 'repo-health-check' }],
    ['github repos check karo', { type: 'repo-health-check' }],
    ['what can you do', { type: 'capabilities' }],
    ['tum kya kar sakti ho?', { type: 'capabilities' }],
    ['yes', { type: 'confirm', approved: true }],
    ['haan', { type: 'confirm', approved: true }],
    ['jee haan', { type: 'confirm', approved: true }],
    ['No!', { type: 'confirm', approved: false }],
    ['rehne do', { type: 'confirm', approved: false }],
  ])('routes "%s" to a fixed command', (utterance, expected) => {
    expect(parseFridayVoiceCommand(utterance)).toMatchObject(expected);
  });

  it.each([
    'Give me my briefing.',
    'GIVE ME MY BRIEFING!!!',
    'Give me today briefing',
    'Give me today briefing?',
    "today's briefing",
    'daily briefing',
    'DAILY BRIEFING.',
    'morning briefing',
    'Morning briefing,',
    'aaj ki briefing do',
  ])('routes briefing transcript "%s" to dev_standup', (transcript) => {
    const command = parseFridayVoiceCommand(transcript);
    expect(command).toEqual({ type: 'standup' });
    expect(command && getFridayActionCommand(command)).toBe('standup');
  });

  it.each([
    ['briefing', 'standup'],
    ['my tasks', 'triage my tasks'],
    ['check my repos', 'check my repos'],
    ['add a task Call the dentist', 'add task Call the dentist'],
  ])('targets existing code for "%s"', (utterance, commandText) => {
    const command = parseFridayVoiceCommand(utterance);
    expect(command && getFridayActionCommand(command)).toBe(commandText);
  });

  it.each([
    ['add a task Call the dentist', 'Call the dentist'],
    ['Friday, add task named Review the PR.', 'Review the PR'],
    ['task add karo README update', 'README update'],
    ['ek task banao Buy milk', 'Buy milk'],
    ['ek kaam add karo Send the report', 'Send the report'],
    ['Add a task and record a demo video', 'record a demo video'],
    ['Add a task to record a demo video', 'record a demo video'],
    ['Add task and record a demo video', 'record a demo video'],
    ['Add task to record a demo video', 'record a demo video'],
  ])('extracts task title from "%s" without saving it', (utterance, title) => {
    const command = parseFridayVoiceCommand(utterance);
    expect(command).toEqual({ type: 'add-task', title });
    expect(command && getFridayActionCommand(command)).toBe(`add task ${title}`);
  });

  it('leaves unrelated speech for normal chat', () => {
    expect(parseFridayVoiceCommand('Tell me a story about Mars')).toBeNull();
    expect(parseFridayVoiceCommand('')).toBeNull();
  });
});
