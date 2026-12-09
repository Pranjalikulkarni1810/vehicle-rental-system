// Side-view vehicle drawings (one per vehicle type) used instead of emojis. The body takes the current
// text colour, so the same icon works on light and dark backgrounds. `moving` spins the wheels and
// bobs the body; wrapping elements can also spin them on hover with the `group` class.
import type { CSSProperties } from "react";

const SPIN: CSSProperties = { transformBox: "fill-box", transformOrigin: "center" };

function Wheel({ x, r = 9, moving }: { x: number; r?: number; moving?: boolean }) {
  return (
    <g style={SPIN} className={moving ? "animate-wheel" : "group-hover:animate-wheel"}>
      <circle cx={x} cy={48} r={r} fill="#1E1A26" />
      <circle cx={x} cy={48} r={r * 0.55} fill="#CCC6D8" />
      <path d={`M${x - r * 0.55} 48h${r * 1.1}M${x} ${48 - r * 0.55}v${r * 1.1}`} stroke="#1E1A26" strokeWidth="1.6" />
      <circle cx={x} cy={48} r={1.6} fill="#1E1A26" />
    </g>
  );
}

const lamp = (x: number, y: number, front: boolean) => (
  <rect x={x} y={y} width="5" height="3.2" rx="1.4" fill={front ? "#FFB31F" : "#FF5A3C"}
    className={front ? "group-hover:animate-glow" : undefined} />
);

const GLASS = "#D3C6F0";

const BODIES: Record<string, (moving?: boolean) => JSX.Element> = {
  "Two-Wheeler": (m) => (
    <>
      {/* a scooter: rear cowl with seat, low floorboard, steering column and handlebar */}
      <path d="M14 45Q14 31 30 31H56Q61 31 61 36V45Z" fill="currentColor" />
      <rect x="24" y="25" width="30" height="7" rx="3.5" fill="#1E1A26" />
      <rect x="56" y="40" width="26" height="5" rx="2.5" fill="currentColor" />
      <path d="M76 45L82 18H88L91 26L86 45Z" fill="currentColor" />
      <path d="M77 16H93" stroke="#1E1A26" strokeWidth="3.2" strokeLinecap="round" />
      <path d="M80 41Q90 32 100 41" stroke="currentColor" strokeWidth="4" fill="none" strokeLinecap="round" />
      {lamp(87, 20, true)}
      {lamp(11, 35, false)}
      <Wheel x={30} r={8} moving={m} />
      <Wheel x={91} r={8} moving={m} />
    </>
  ),
  Hatchback: (m) => (
    <>
      <path d="M12 46V36c0-3 2-5 5-6l11-3 12-10c2-2 5-3 8-3h26c4 0 6 1 8 4l8 9 13 3c3 1 5 3 5 6v10z" fill="currentColor" />
      <path d="M36 26l9-8c1-1 2-1 3-1h11v9zM63 17h12c2 0 3 1 4 2l6 7H63z" fill={GLASS} />
      {lamp(100, 35, true)}
      {lamp(11, 33, false)}
      <Wheel x={32} moving={m} />
      <Wheel x={88} moving={m} />
    </>
  ),
  Sedan: (m) => (
    <>
      <path d="M6 46v-9c0-3 2-5 5-5l20-4 14-11c2-1 4-2 7-2h24c3 0 5 1 7 3l11 10 17 3c3 1 5 3 5 6v9z" fill="currentColor" />
      <path d="M40 27l10-8c1-1 2-1 3-1h12v9zM68 18h11c2 0 3 0 4 2l7 7H68z" fill={GLASS} />
      {lamp(108, 35, true)}
      {lamp(5, 35, false)}
      <Wheel x={28} moving={m} />
      <Wheel x={94} moving={m} />
    </>
  ),
  MUV: (m) => (
    <>
      <path d="M6 46V24c0-5 3-8 8-8h68c3 0 5 1 7 3l12 11 9 2c3 1 5 3 5 6v8z" fill="currentColor" />
      <path d="M14 20h18v9H14zM36 20h20v9H36zM60 20h20c2 0 3 0 4 1l8 8H60z" fill={GLASS} />
      {lamp(109, 35, true)}
      {lamp(5, 30, false)}
      <Wheel x={28} moving={m} />
      <Wheel x={94} moving={m} />
    </>
  ),
  SUV: (m) => (
    <>
      <path d="M20 11h64" stroke="#1E1A26" strokeWidth="2.4" strokeLinecap="round" />
      <path d="M6 44V22c0-4 3-7 7-7h70c3 0 5 1 6 3l11 11 10 2c3 1 5 3 5 6v7z" fill="currentColor" />
      <path d="M13 19h21v10H13zM38 19h20v10H38zM62 19h19c2 0 3 0 4 1l8 9H62z" fill={GLASS} />
      <rect x="4" y="40" width="112" height="4" rx="2" fill="#1E1A26" />
      {lamp(109, 33, true)}
      {lamp(5, 28, false)}
      <Wheel x={28} r={10.5} moving={m} />
      <Wheel x={94} r={10.5} moving={m} />
    </>
  ),
};

export function VehicleIcon({ type, moving = false, className = "", title }: {
  type: string; moving?: boolean; className?: string; title?: string;
}) {
  const body = BODIES[type] ?? BODIES.Hatchback;
  return (
    <svg viewBox="0 0 120 60" className={className} role={title ? "img" : undefined} aria-hidden={title ? undefined : true}
      aria-label={title}>
      <ellipse cx="60" cy="58" rx="50" ry="2" fill="#1E1A26" opacity=".12" />
      <g className={moving ? "animate-bob" : undefined}>{body(moving)}</g>
    </svg>
  );
}

/** A small car driving along a road: the loading indicator. */
export function RoadLoader({ label = "Loading" }: { label?: string }) {
  return (
    <div className="flex flex-col items-center gap-3 py-10" role="status">
      <div className="relative h-14 w-64 overflow-hidden rounded-full bg-slate-900">
        <div className="road absolute inset-x-0 bottom-3 h-[3px] animate-lane" />
        <div className="absolute bottom-3 left-1/2 w-20 -translate-x-1/2 text-indigo-300">
          <VehicleIcon type="Hatchback" moving />
        </div>
      </div>
      <span className="text-sm font-semibold text-slate-600">{label}…</span>
    </div>
  );
}
