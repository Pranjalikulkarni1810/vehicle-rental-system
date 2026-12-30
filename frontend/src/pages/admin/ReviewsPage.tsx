// "/admin/reviews" - customer comments that turn into service requests (aspect-based sentiment).
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../../api/client";
import type { PartMention, ServiceRequest } from "../../api/types";
import { showToast } from "../../components/Toast";
import { EmptyState, ErrorState, PageTitle, Spinner, StatusBadge } from "../../components/ui";
import { istDateTime } from "../../lib/format";

const SAMPLE = "Smooth drive and no issues with the engine, but the AC was not cooling and the seats were dirty.";

export default function ReviewsPage() {
  const qc = useQueryClient();
  const [status, setStatus] = useState<"Open" | "">("Open");
  const reqs = useQuery({
    queryKey: ["service-requests", status],
    queryFn: () => api.get<{ items: ServiceRequest[]; complaints_to_open: number }>("/api/admin/service-requests",
      status ? { status } : {}),
  });
  const refresh = () => qc.invalidateQueries({ queryKey: ["service-requests"] });
  const service = useMutation({
    mutationFn: (r: ServiceRequest) => api.post("/api/admin/maintenance", {
      vehicle_id: r.vehicle_id, service_type: `${r.part} repair`, cost: 0, remarks: `From ${r.mentions} customer reviews`,
    }),
    onSuccess: () => { showToast("Service logged: the request is closed", "success"); refresh(); },
  });
  const dismiss = useMutation({
    mutationFn: (id: number) => api.post(`/api/admin/service-requests/${id}/dismiss`),
    onSuccess: () => { showToast("Request dismissed", "info"); refresh(); },
  });

  return (
    <div className="space-y-6">
      <PageTitle title="Review insights"
        subtitle={`We read every comment, find which part of the car it is about and whether it is a complaint. ${reqs.data?.complaints_to_open ?? 2} complaints about the same part of the same car open a service request.`} />

      <Analyser />

      <section className="card p-0">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 px-5 py-4">
          <h2 className="font-semibold">Service requests from reviews</h2>
          <div className="inline-flex rounded-full bg-slate-100 p-1 text-xs font-bold" role="radiogroup" aria-label="Show">
            {([["Open", "Open"], ["", "All"]] as const).map(([v, label]) => (
              <button key={label} type="button" role="radio" aria-checked={status === v} onClick={() => setStatus(v)}
                className={`rounded-full px-4 py-1.5 ${status === v ? "bg-indigo-600 text-paper" : "text-slate-600"}`}>{label}</button>
            ))}
          </div>
        </div>
        {reqs.isLoading && <Spinner />}
        {reqs.error && <ErrorState error={reqs.error} />}
        {reqs.data && reqs.data.items.length === 0 && (
          <div className="p-5"><EmptyState title="No service requests." hint="They appear when customers complain about the same part of a car." /></div>
        )}
        <ul className="divide-y divide-slate-100">
          {reqs.data?.items.map((r) => (
            <li key={r.request_id} className="grid gap-3 px-5 py-4 md:grid-cols-[1fr_auto]">
              <div>
                <p className="flex flex-wrap items-center gap-2">
                  <span className="rounded-md bg-slate-950 px-2 py-0.5 text-xs font-bold text-paper">{r.part}</span>
                  <span className="font-mono text-sm">{r.reg_no}</span>
                  <span className="text-sm text-slate-500">{r.type} · {r.city}</span>
                  <StatusBadge status={r.status} />
                </p>
                <p className="mt-1 text-xs text-slate-500">
                  {r.mentions} complaints · average sentiment {r.avg_sentiment.toFixed(2)} · opened {istDateTime(r.created_at)}
                </p>
                <ul className="mt-2 space-y-1">
                  {r.evidence.map((e, i) => (
                    <li key={i} className="border-l-2 border-indigo-200 pl-3 text-sm italic text-slate-700">"{e}"</li>
                  ))}
                </ul>
              </div>
              {r.status === "Open" && (
                <div className="flex items-start gap-2">
                  <button type="button" className="btn-primary px-3 py-1.5 text-xs" disabled={service.isPending}
                    onClick={() => service.mutate(r)}>Log service</button>
                  <button type="button" className="btn-secondary px-3 py-1.5 text-xs" disabled={dismiss.isPending}
                    onClick={() => dismiss.mutate(r.request_id)}>Dismiss</button>
                </div>
              )}
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}

/** Type any review and see which parts it mentions (handy in a live demo). */
function Analyser() {
  const [text, setText] = useState(SAMPLE);
  const run = useMutation({
    mutationFn: (t: string) => api.post<{ parts: PartMention[]; overall: { compound: number; label: string } }>(
      "/api/admin/review-analyser", { text: t }),
  });
  return (
    <section className="card">
      <h2 className="font-semibold">Try the review analyser</h2>
      <p className="text-xs text-slate-500">Plain star ratings say a car is bad; the comment says why. Type a review to see what we read from it.</p>
      <textarea className="input mt-3 min-h-20" value={text} maxLength={1000} onChange={(e) => setText(e.target.value)}
        aria-label="Review text" />
      <button type="button" className="btn-primary mt-3" disabled={!text.trim() || run.isPending} onClick={() => run.mutate(text)}>
        {run.isPending ? "Reading…" : "Analyse"}
      </button>
      {run.data && (
        <div className="mt-4 space-y-2" aria-live="polite">
          <p className="text-xs text-slate-500">Whole comment: {run.data.overall.label} ({run.data.overall.compound.toFixed(2)})</p>
          {run.data.parts.length === 0 && <p className="text-sm">No car part mentioned.</p>}
          {run.data.parts.map((p) => (
            <div key={p.part} className={`flex flex-wrap items-center gap-3 rounded-lg px-3 py-2 text-sm ${p.complaint ? "bg-rose-50" : "bg-indigo-50"}`}>
              <span className="w-24 font-bold">{p.part}</span>
              <span className={`text-xs font-bold ${p.complaint ? "text-rose-700" : "text-indigo-700"}`}>
                {p.complaint ? "Complaint" : "Fine"} ({p.sentiment.toFixed(2)})
              </span>
              <span className="italic text-slate-700">"{p.clause}"</span>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
