// Accessible form helpers shared by the auth, profile and admin forms.
import type { ReactElement } from "react";
import { cloneElement } from "react";
import { ApiError } from "../api/client";

/** Label + input + error. The input gets aria-invalid / aria-describedby, so it turns red and screen
 *  readers read the message. */
export function Field({ id, label, hint, error, children }: {
  id: string; label: string; hint?: string; error?: string; children: ReactElement<Record<string, unknown>>;
}) {
  const input = cloneElement(children, {
    "aria-invalid": error ? true : undefined,
    "aria-describedby": error ? `${id}-error` : hint ? `${id}-hint` : undefined,
  });
  return (
    <div>
      <label className="label" htmlFor={id}>{label}</label>
      {input}
      {hint && !error && <p className="mt-1.5 text-xs text-slate-500" id={`${id}-hint`}>{hint}</p>}
      {error && <p className="field-error" id={`${id}-error`} role="alert">{error}</p>}
    </div>
  );
}

/** The server's answer when it refuses the form (wrong password, email already registered, ...). */
export function ServerError({ error }: { error: unknown }) {
  if (!error) return null;
  const e = error instanceof ApiError ? error : null;
  return (
    <div role="alert" className="rounded-lg border border-rose-600/30 bg-rose-50 px-4 py-3 text-sm text-rose-800">
      <p className="font-semibold">{e?.message ?? "Something went wrong."}</p>
      {e && <p className="mt-0.5 font-mono text-[11px] text-rose-700">Server check · {e.status} {e.code}</p>}
    </div>
  );
}

