import { useCallback, useEffect, useState } from 'react';
import { ChevronDown } from 'lucide-react';
import { fetchSkills, runSkill, type SkillInfo } from '../lib/api';

export function SkillsPanel({ compact = false }: { compact?: boolean }) {
  const [collapsed, setCollapsed] = useState(false);
  const [skills, setSkills] = useState<SkillInfo[]>([]);
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState('');
  const [approval, setApproval] = useState('');
  const [output, setOutput] = useState('');
  const [error, setError] = useState('');

  const refresh = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      setSkills(await fetchSkills());
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void refresh(); }, [refresh]);

  const execute = async (name: string, approved = false) => {
    setRunning(name);
    setError('');
    setOutput('');
    try {
      const result = await runSkill(name, approved);
      if (result.needs_approval) {
        setApproval(name);
        setOutput(result.approval_prompt || 'Approval required before this skill runs.');
      } else {
        setApproval('');
        setOutput(result.output || result.error || 'Skill finished with no output.');
      }
    } catch (cause) {
      setApproval('');
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setRunning('');
    }
  };

  return (
    <section className={`rounded-xl border border-zinc-800 bg-zinc-950/90 text-zinc-100 ${compact ? 'p-2' : 'h-full p-4'}`} aria-label="Skills">
      <div className="mb-3 flex items-center justify-between">
        <div>
          <h2 className="text-sm font-semibold text-amber-400">Skills</h2>
          {!compact && <p className="mt-1 text-xs text-zinc-500">Run a saved Friday skill.</p>}
        </div>
        <div className="flex items-center gap-2">
          {!collapsed && (
            <button type="button" onClick={() => void refresh()} className="text-xs text-zinc-400 hover:text-amber-300" disabled={loading}>
              {loading ? 'Loading…' : 'Refresh'}
            </button>
          )}
          <button
            type="button"
            onClick={() => setCollapsed((value) => !value)}
            className="rounded p-1 text-zinc-400 hover:text-amber-300"
            aria-expanded={!collapsed}
            aria-label={`${collapsed ? 'Expand' : 'Collapse'} skills`}
            title={`${collapsed ? 'Expand' : 'Collapse'} skills`}
          >
            <ChevronDown size={14} className={collapsed ? '-rotate-90' : ''} />
          </button>
        </div>
      </div>
      {!collapsed && (
        <>
          {error && <p role="alert" className="mb-2 text-xs text-red-300">{error}</p>}
          {!loading && skills.length === 0 && !error && <p className="text-xs text-zinc-500">No skills found.</p>}
          <ul className={`space-y-2 overflow-y-auto ${compact ? 'max-h-40' : 'max-h-[60vh]'}`}>
            {skills.map((skill) => (
              <li key={skill.name} className="rounded-lg border border-zinc-800 p-2">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <h3 className="break-words text-xs font-medium">{skill.name}</h3>
                    {skill.description && <p className="mt-1 text-[11px] leading-4 text-zinc-500">{skill.description}</p>}
                  </div>
                  <button
                    type="button"
                    disabled={Boolean(running)}
                    onClick={() => void execute(skill.name)}
                    className="shrink-0 rounded-md bg-amber-500 px-2 py-1 text-[11px] font-medium text-black disabled:opacity-50"
                  >
                    {running === skill.name ? 'Running…' : 'Run'}
                  </button>
                </div>
                {approval === skill.name && (
                  <div className="mt-2 rounded border border-amber-500/40 bg-amber-500/10 p-2" role="alertdialog" aria-label={`Approve ${skill.name}`}>
                    <p className="text-[11px]">{output}</p>
                    <div className="mt-2 flex gap-2">
                      <button type="button" onClick={() => void execute(skill.name, true)} className="rounded bg-amber-500 px-2 py-1 text-[11px] text-black">Approve and run</button>
                      <button type="button" onClick={() => { setApproval(''); setOutput(''); }} className="rounded border border-zinc-700 px-2 py-1 text-[11px]">Cancel</button>
                    </div>
                  </div>
                )}
              </li>
            ))}
          </ul>
          {output && !approval && <pre className="mt-3 max-h-40 overflow-auto whitespace-pre-wrap rounded-lg bg-black/40 p-2 text-[11px]" aria-live="polite">{output}</pre>}
        </>
      )}
    </section>
  );
}
