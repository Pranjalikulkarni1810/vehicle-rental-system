// "/admin/ml" - model runs with metrics, retrain, run the nightly job, scheduler status.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Fragment, useState } from "react";
import { api } from "../../api/client";
import { showToast } from "../../components/Toast";
import { Badge, ErrorState, PageTitle, Spinner } from "../../components/ui";
import { istDateTime } from "../../lib/format";

interface Run { run_id: number; model_name: string; version: string; trained_at: string; rows_used: number;
  metrics: Record<string, unknown> }
interface RunsResponse {
  items: Run[];
  models: Record<string, { available: boolean; version: string | null; trained_at: string | null }>;
  scheduler: { enabled: boolean; running: boolean; next_run: string | null; schedule: string };
}
interface NightlyStep { ok: boolean; seconds?: number; result?: unknown; error?: string }

function headline(run: Run): string {
  const m = run.metrics as Record<string, Record<string, number> | number>;
  if (run.model_name === "forecast") {
    const f = m.FourWheeler as Record<string, number> | undefined;
    return f ? `4W WAPE ${(f.wape * 100).toFixed(1)}% (baseline ${(f.baseline_wape * 100).toFixed(1)}%)` : "";
  }
  if (run.model_name === "conversion") return `ROC-AUC ${m.roc_auc}, log-loss ${m.log_loss}`;
  if (run.model_name === "rating") {
    const c = m.car as Record<string, number> | undefined;
    return c ? `car MAE ${c.mae} (baseline ${c.baseline_global_mean_mae})` : "";
  }
  if (run.model_name === "relocation") return `${m.plans} plan${m.plans === 1 ? "" : "s"}, unmet ${m.unmet_before} → ${m.unmet_after}`;
  if (run.model_name === "recommender") {
    const pct = (k: string) => `${((m[k] as number) * 100).toFixed(1)}%`;
    return typeof m.hit_rate === "number"
      ? `hit rate@10 ${pct("hit_rate")} (popular ${pct("popularity_hit_rate")}, random ${pct("random_hit_rate")})` : "";
  }
  return "";
}

export default function MLPage() {
  const qc = useQueryClient();
  const [open, setOpen] = useState<number | null>(null);
  const [nightly, setNightly] = useState<Record<string, NightlyStep> | null>(null);
  const q = useQuery({ queryKey: ["ml-runs"], queryFn: () => api.get<RunsResponse>("/api/admin/ml/runs", { limit: 40 }) });
  const retrain = useMutation({
    mutationFn: () => api.post<Record<string, { ok: boolean; seconds: number }>>("/api/admin/ml/retrain"),
    onSuccess: (r) => { showToast(`Retrained: ${Object.entries(r).map(([k, v]) => `${k} ${v.ok ? "ok" : "FAILED"}`).join(", ")}`, "success"); qc.invalidateQueries({ queryKey: ["ml-runs"] }); },
  });
  const job = useMutation({
    mutationFn: () => api.post<{ steps: Record<string, NightlyStep> }>("/api/admin/jobs/nightly"),
    onSuccess: (r) => { setNightly(r.steps); showToast("Nightly job finished", "success"); qc.invalidateQueries(); },
  });

  if (q.isLoading) return <Spinner />;
  if (q.error) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const d = q.data!;
  return (
    <div className="space-y-6">
      <PageTitle title="Machine-learning models" subtitle="All models are trained on the team dataset, which is synthetic (randomly generated)."
        actions={<div className="flex gap-2">
          <button className="btn-secondary" disabled={retrain.isPending} onClick={() => retrain.mutate()}>{retrain.isPending ? "Training…" : "Retrain now"}</button>
          <button className="btn-primary" disabled={job.isPending} onClick={() => job.mutate()}>{job.isPending ? "Running…" : "Run nightly job"}</button>
        </div>} />
      <div className="grid gap-4 md:grid-cols-4">
        {Object.entries(d.models).map(([name, s]) => (
          <div key={name} className="card">
            <p className="text-xs uppercase tracking-wide text-slate-500">{name}</p>
            <p className="mt-1">{s.available ? <Badge color="green">loaded</Badge> : <Badge color="amber">fallback in use</Badge>}</p>
            <p className="mt-1 text-xs text-slate-500">{s.trained_at ? `trained ${istDateTime(s.trained_at)}` : "never trained"}</p>
          </div>
        ))}
        <div className="card">
          <p className="text-xs uppercase tracking-wide text-slate-500">Scheduler</p>
          <p className="mt-1">{d.scheduler.running ? <Badge color="green">running</Badge> : <Badge color="grey">off</Badge>}</p>
          <p className="mt-1 text-xs text-slate-500">{d.scheduler.schedule}{d.scheduler.next_run ? ` · next ${istDateTime(d.scheduler.next_run)}` : ""}</p>
        </div>
      </div>
      {nightly && (
        <section className="card">
          <h2 className="mb-2 font-semibold">Last nightly run</h2>
          <ul className="space-y-1 text-sm">
            {Object.entries(nightly).map(([k, s]) => (
              <li key={k}><Badge color={s.ok ? "green" : "red"}>{s.ok ? "OK" : "FAILED"}</Badge> {k.replace(/_/g, " ")}
                {s.seconds !== undefined && <span className="text-slate-400"> · {s.seconds}s</span>}
                {s.error && <span className="text-rose-600"> · {s.error}</span>}</li>
            ))}
          </ul>
        </section>
      )}
      <section className="card overflow-x-auto p-0">
        <table className="min-w-full">
          <thead className="bg-slate-50"><tr>{["Run", "Model", "Trained", "Rows", "Headline metric", ""].map((h) => <th key={h} className="th">{h}</th>)}</tr></thead>
          <tbody className="divide-y divide-slate-100">
            {d.items.map((r) => (
              <Fragment key={r.run_id}>
                <tr>
                  <td className="td">{r.run_id}</td><td className="td">{r.model_name}</td><td className="td">{istDateTime(r.trained_at)}</td>
                  <td className="td">{r.rows_used?.toLocaleString("en-IN")}</td><td className="td">{headline(r)}</td>
                  <td className="td"><button className="text-sm text-indigo-600" aria-expanded={open === r.run_id} onClick={() => setOpen(open === r.run_id ? null : r.run_id)}>{open === r.run_id ? "Hide" : "All metrics"}</button></td>
                </tr>
                {open === r.run_id && (
                  <tr><td colSpan={6} className="bg-slate-50 px-3 py-2">
                    <pre className="max-h-80 overflow-auto text-xs">{JSON.stringify(r.metrics, null, 2)}</pre>
                  </td></tr>
                )}
              </Fragment>
            ))}
          </tbody>
        </table>
      </section>
    </div>
  );
}
