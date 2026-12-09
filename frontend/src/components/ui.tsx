// Small building blocks used by every page: loading, empty and error states, badges, modal, stat card.
import { createPortal } from "react-dom";
import { type ReactNode, useEffect, useRef } from "react";
import { RoadLoader, VehicleIcon } from "./VehicleIcon";

/** Loading indicator: a little car driving along a road. */
export function Spinner({ label = "Loading" }: { label?: string }) {
  return <RoadLoader label={label} />;
}

export function EmptyState({ title, hint, action }: { title: string; hint?: string; action?: ReactNode }) {
  return (
    <div className="card animate-rise text-center">
      <div className="mx-auto mb-3 w-24 text-slate-300"><VehicleIcon type="Hatchback" /></div>
      <p className="font-semibold text-slate-700">{title}</p>
      {hint && <p className="mt-1 text-sm text-slate-500">{hint}</p>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

export function ErrorState({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const message = error instanceof Error ? error.message : "Something went wrong.";
  return (
    <div className="card border-l-4 border-rose-500" role="alert">
      <p className="font-medium text-rose-700">Could not load this page</p>
      <p className="mt-1 text-sm text-slate-600">{message}</p>
      {onRetry && (
        <button className="btn-secondary mt-3" onClick={onRetry}>
          Try again
        </button>
      )}
    </div>
  );
}

const BADGE: Record<string, string> = {
  green: "bg-emerald-100 text-emerald-800",
  amber: "bg-amber-100 text-amber-800",
  red: "bg-rose-100 text-rose-800",
  blue: "bg-indigo-50 text-indigo-700 ring-1 ring-inset ring-indigo-200",
  grey: "bg-slate-200/70 text-slate-700",
};

export function Badge({ children, color = "grey" }: { children: ReactNode; color?: keyof typeof BADGE }) {
  return <span className={`inline-flex rounded-full px-2.5 py-0.5 text-[11px] font-semibold tracking-wide ${BADGE[color]}`}>{children}</span>;
}

/** Colour + text, so the status never depends on colour alone. */
export function StatusBadge({ status }: { status: string }) {
  const color =
    {
      Available: "green", Completed: "green", Executed: "green", Active: "blue", Reserved: "blue", InProgress: "blue",
      Approved: "blue", Maintenance: "amber", Proposed: "amber", Open: "amber", Suspended: "amber",
      Retired: "red", Cancelled: "grey", Rejected: "grey", Expired: "grey", Terminated: "red", Resolved: "green",
      Dismissed: "grey", Excellent: "green", Good: "blue", Fair: "amber", Poor: "red",
    }[status] ?? "grey";
  return <Badge color={color as keyof typeof BADGE}>{status}</Badge>;
}

export function Modal({ title, open, onClose, children }: {
  title: string; open: boolean; onClose: () => void; children: ReactNode;
}) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    document.addEventListener("keydown", onKey);
    ref.current?.querySelector<HTMLElement>("input, select, button")?.focus();
    return () => document.removeEventListener("keydown", onKey);
  }, [open, onClose]);
  if (!open) return null;
  // rendered into <body>, so a card that clips or animates its content cannot hide or move the dialog
  return createPortal(
    <div className="fixed inset-0 z-40 flex items-center justify-center bg-indigo-950/50 p-4 backdrop-blur-sm" onClick={onClose}>
      <div ref={ref} role="dialog" aria-modal="true" aria-label={title} className="card w-full max-w-md animate-pop"
        onClick={(e) => e.stopPropagation()}>
        <div className="mb-4 flex items-start justify-between">
          <h2 className="text-lg font-semibold">{title}</h2>
          <button className="text-slate-400 hover:text-slate-700" onClick={onClose} aria-label="Close">✕</button>
        </div>
        {children}
      </div>
    </div>,
    document.body,
  );
}

const TONES = {
  violet: "from-indigo-500 to-indigo-700 text-paper",
  marigold: "from-marigold to-amber-500 text-slate-950",
  coral: "from-coral to-rose-500 text-paper",
  teal: "from-emerald-500 to-emerald-700 text-paper",
} as const;

/** A KPI tile. `icon` and `tone` are optional (the older pages pass only label/value/hint). */
export function StatCard({ label, value, hint, icon, tone = "violet", delay = 0 }: {
  label: string; value: ReactNode; hint?: string; icon?: ReactNode; tone?: keyof typeof TONES; delay?: number;
}) {
  return (
    <div className="card card-hover group animate-rise" style={{ animationDelay: `${delay}ms` }}>
      <div className="flex items-start justify-between gap-3">
        <p className="text-[11px] font-bold uppercase tracking-wider text-slate-500">{label}</p>
        {icon && (
          <span className={`flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br shadow-md transition-transform duration-300 group-hover:-rotate-6 group-hover:scale-110 ${TONES[tone]}`}>
            {icon}
          </span>
        )}
      </div>
      <p className="mt-2 font-headline text-[32px] font-extrabold leading-none tracking-tight text-slate-900">{value}</p>
      {hint && <p className="mt-1.5 text-xs text-slate-500">{hint}</p>}
    </div>
  );
}

/** A thin bar showing used / total, turning coral near the limit. */
export function Meter({ value, max, className = "w-32" }: { value: number; max: number; className?: string }) {
  const pct = max > 0 ? Math.min(100, (100 * value) / max) : 0;
  return (
    <div className={`h-2 overflow-hidden rounded-full bg-slate-100 ${className}`} role="meter" aria-valuemin={0} aria-valuemax={max} aria-valuenow={value}>
      <div className={`h-full rounded-full bg-gradient-to-r transition-[width] duration-700 ${pct >= 90 ? "from-coral to-rose-500" : pct >= 70 ? "from-marigold to-amber-500" : "from-indigo-400 to-indigo-600"}`}
        style={{ width: `${pct}%` }} />
    </div>
  );
}

export function PageTitle({ title, subtitle, actions }: { title: string; subtitle?: string; actions?: ReactNode }) {
  return (
    <div className="mb-8 flex animate-rise flex-wrap items-end justify-between gap-3">
      <div>
        <p className="eyebrow">ROVE operations</p>
        <h1 className="mt-1 text-[40px] font-extrabold leading-[44px] text-slate-900">{title}</h1>
        {subtitle && <p className="mt-1 text-sm text-slate-500">{subtitle}</p>}
      </div>
      {actions}
    </div>
  );
}

export function Pager({ page, total, pageSize, onPage }: {
  page: number; total: number; pageSize: number; onPage: (p: number) => void;
}) {
  const pages = Math.max(1, Math.ceil(total / pageSize));
  return (
    <div className="mt-4 flex items-center justify-between text-sm text-slate-600">
      <span>{total} total</span>
      <div className="flex items-center gap-2">
        <button className="btn-secondary" disabled={page <= 1} onClick={() => onPage(page - 1)}>Previous</button>
        <span>Page {page} of {pages}</span>
        <button className="btn-secondary" disabled={page >= pages} onClick={() => onPage(page + 1)}>Next</button>
      </div>
    </div>
  );
}

export function SyntheticNotice() {
  return (
    <p className="mt-10 border-t border-slate-200 pt-4 text-center text-xs text-slate-500">
      All machine-learning results on these pages come from models trained on the team dataset, which is{" "}
      <strong>synthetic</strong> (randomly generated). They show how the methods work; they are not real-world accuracy figures.
    </p>
  );
}
