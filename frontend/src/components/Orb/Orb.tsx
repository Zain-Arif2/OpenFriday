import { useEffect, useRef } from 'react';
import { ORB_LABELS, shouldAnimateOrb, type OrbState } from './orb-state';
import './orb.css';

interface OrbProps {
  state: OrbState;
  level?: number;
  size?: 'small' | 'large';
  showLabel?: boolean;
}

export function Orb({ state, level = 0, size = 'small', showLabel = true }: OrbProps) {
  const rootRef = useRef<HTMLDivElement>(null);
  const frameRef = useRef<number | null>(null);
  const levelRef = useRef(level);
  levelRef.current = level;

  useEffect(() => {
    const root = rootRef.current;
    if (!root) return;
    const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    let stopped = false;
    const render = () => {
      if (stopped || !shouldAnimateOrb(reducedMotion, document.hidden)) return;
      const audio = Math.max(0, Math.min(1, levelRef.current));
      root.style.setProperty('--orb-level', String(audio));
      frameRef.current = window.requestAnimationFrame(render);
    };
    if (shouldAnimateOrb(reducedMotion, document.hidden)) frameRef.current = window.requestAnimationFrame(render);

    const onVisibility = () => {
      if (document.hidden && frameRef.current !== null) {
        window.cancelAnimationFrame(frameRef.current);
        frameRef.current = null;
      } else if (shouldAnimateOrb(reducedMotion, document.hidden) && frameRef.current === null) {
        frameRef.current = window.requestAnimationFrame(render);
      }
    };
    document.addEventListener('visibilitychange', onVisibility);
    return () => {
      stopped = true;
      if (frameRef.current !== null) window.cancelAnimationFrame(frameRef.current);
      document.removeEventListener('visibilitychange', onVisibility);
    };
  }, []);

  return (
    <div className={`friday-orb-wrap friday-orb-${size}`} aria-live="polite">
      <div ref={rootRef} className={`friday-orb friday-orb-state-${state}`} role="img" aria-label={`Friday: ${ORB_LABELS[state]}`}>
        <span className="friday-orb-ring" />
        <span className="friday-orb-dash" aria-hidden="true" />
        <span className="friday-orb-core"><span>F</span></span>
        <span className="friday-orb-ripple friday-orb-ripple-a" />
        <span className="friday-orb-ripple friday-orb-ripple-b" />
      </div>
      {showLabel && <span className="friday-orb-label">{ORB_LABELS[state]}</span>}
    </div>
  );
}
