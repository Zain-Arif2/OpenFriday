import { useEffect, useRef } from 'react';
import type { HudCoreState } from '../lib/hud';

interface FridayHudCoreProps {
  state: HudCoreState;
  level: number;
  reducedMotion: boolean;
  hidden: boolean;
}

const TICK_COUNT = 36;
const WAVE_BARS = 40;

/**
 * Original generic sci-fi HUD core (concentric SVG rings, tick marks, segmented
 * arcs, orbiting dots, glowing sphere with "F" mark, and subtle circular wave).
 * Zero external assets; pauses when hidden or when prefers-reduced-motion is on.
 */
export function FridayHudCore({
  state,
  level,
  reducedMotion,
  hidden,
}: FridayHudCoreProps) {
  const clampedLevel = Math.max(0, Math.min(1, level));
  const scale = state === 'listening' ? 1.04 + clampedLevel * 0.05 : state === 'speaking' ? 1 + clampedLevel * 0.07 : 1;

  return (
    <div
      className={`hud-core hud-core-${state}`}
      style={{ transform: reducedMotion ? undefined : `scale(${scale.toFixed(3)})` }}
      aria-hidden="true"
    >
      <svg viewBox="0 0 320 320" className="hud-core-svg">
        <defs>
          <radialGradient id="hudCoreGlow" cx="38%" cy="32%" r="65%">
            <stop offset="0%" stopColor="var(--hud-accent-soft)" stopOpacity="0.95" />
            <stop offset="50%" stopColor="var(--hud-accent)" stopOpacity="0.88" />
            <stop offset="100%" stopColor="var(--hud-accent-deep)" stopOpacity="0.95" />
          </radialGradient>
        </defs>

        {/* Outer tick ring */}
        <g className="hud-ring hud-ring-ticks">
          {Array.from({ length: TICK_COUNT }, (_, i) => {
            const angle = (i * 360) / TICK_COUNT;
            const len = i % 3 === 0 ? 10 : 5;
            return (
              <line
                key={i}
                x1="160"
                y1={14}
                x2="160"
                y2={14 + len}
                stroke="var(--hud-accent)"
                strokeOpacity={i % 3 === 0 ? 0.55 : 0.25}
                strokeWidth={i % 3 === 0 ? 2 : 1}
                transform={`rotate(${angle} 160 160)`}
              />
            );
          })}
        </g>

        {/* Segmented scanning arc ring */}
        <g className="hud-ring hud-ring-arcs">
          <circle
            cx="160"
            cy="160"
            r="128"
            fill="none"
            stroke="var(--hud-accent)"
            strokeWidth="2.5"
            strokeOpacity="0.55"
            strokeDasharray="64 26 28 24 90 30"
          />
        </g>

        {/* Counter-rotating inner dashed ring */}
        <g className="hud-ring hud-ring-inner">
          <circle
            cx="160"
            cy="160"
            r="108"
            fill="none"
            stroke="var(--hud-accent)"
            strokeWidth="1.2"
            strokeOpacity="0.4"
            strokeDasharray="10 12"
          />
        </g>

        {/* Orbiting dot ring */}
        <g className="hud-ring hud-ring-dots">
          <circle cx="160" cy="40" r="3" fill="var(--hud-accent-soft)" opacity="0.9" />
          <circle cx="280" cy="160" r="2.2" fill="var(--hud-accent)" opacity="0.7" />
          <circle cx="160" cy="280" r="2.6" fill="var(--hud-accent-soft)" opacity="0.8" />
          <circle cx="40" cy="160" r="2" fill="var(--hud-accent)" opacity="0.6" />
        </g>

        {/* Circular reactive waveform around core */}
        {!hidden && (
          <g className="hud-ring-wave">
            {Array.from({ length: WAVE_BARS }, (_, i) => {
              const angle = (i * 360) / WAVE_BARS;
              const shape = 0.2 + Math.abs(Math.sin((i + 1) * 0.72)) * 0.8;
              const bar =
                state === 'listening' || state === 'speaking'
                  ? 4 + clampedLevel * 18 * shape
                  : 3;
              return (
                <line
                  key={i}
                  x1="160"
                  y1={64 - bar}
                  x2="160"
                  y2={64}
                  stroke="var(--hud-accent-soft)"
                  strokeOpacity={state === 'idle' ? 0.22 : 0.78}
                  strokeWidth="2"
                  strokeLinecap="round"
                  transform={`rotate(${angle} 160 160)`}
                />
              );
            })}
          </g>
        )}

        {/* Inner glowing sphere */}
        <circle cx="160" cy="160" r="82" fill="url(#hudCoreGlow)" className="hud-core-sphere" />
        <text
          x="160"
          y="181"
          textAnchor="middle"
          className="hud-core-letter"
        >
          F
        </text>
      </svg>
    </div>
  );
}

/** Low-count drifting canvas particles; disabled when reducedMotion or hidden. */
export function HudParticleField({
  reducedMotion,
  hidden,
}: {
  reducedMotion: boolean;
  hidden: boolean;
}) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    if (reducedMotion || hidden) return;
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    let width = (canvas.width = window.innerWidth);
    let height = (canvas.height = window.innerHeight);
    const onResize = () => {
      width = canvas.width = window.innerWidth;
      height = canvas.height = window.innerHeight;
    };
    window.addEventListener('resize', onResize);

    const particles = Array.from({ length: 24 }, () => ({
      x: Math.random() * width,
      y: Math.random() * height,
      r: 0.9 + Math.random() * 1.4,
      vx: (Math.random() - 0.5) * 0.22,
      vy: -0.08 - Math.random() * 0.18,
      a: 0.12 + Math.random() * 0.22,
    }));

    let rafId = 0;
    let last = performance.now();
    const frame = (now: number) => {
      // Throttle gracefully if a frame ran slow on a modest laptop.
      const dt = Math.min(48, now - last);
      last = now;
      ctx.clearRect(0, 0, width, height);
      const accent = getComputedStyle(canvas).getPropertyValue('--hud-accent').trim() || '#F59E0B';
      for (const p of particles) {
        p.x += p.vx * (dt / 16);
        p.y += p.vy * (dt / 16);
        if (p.y < -10) {
          p.y = height + 10;
          p.x = Math.random() * width;
        }
        if (p.x < -10) p.x = width + 10;
        if (p.x > width + 10) p.x = -10;
        ctx.globalAlpha = p.a;
        ctx.fillStyle = accent;
        ctx.beginPath();
        ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.globalAlpha = 1;
      rafId = window.requestAnimationFrame(frame);
    };
    rafId = window.requestAnimationFrame(frame);

    return () => {
      window.cancelAnimationFrame(rafId);
      window.removeEventListener('resize', onResize);
    };
  }, [hidden, reducedMotion]);

  if (reducedMotion || hidden) return null;
  return <canvas ref={canvasRef} className="hud-particles" aria-hidden="true" />;
}

