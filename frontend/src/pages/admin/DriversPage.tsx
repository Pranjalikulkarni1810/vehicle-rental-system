// "/admin/drivers" - load this month, ratings, priority weight; suspend / reactivate.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../../api/client";
import { showToast } from "../../components/Toast";
import { Badge, EmptyState, ErrorState, Meter, Modal, PageTitle, Spinner, StatusBadge } from "../../components/ui";

const AVATAR = ["from-indigo-400 to-indigo-700", "from-marigold to-amber-500", "from-coral to-rose-500", "from-emerald-500 to-emerald-700"];
import { rupees } from "../../lib/format";
import { type Driver, useBranches } from "./common";

interface DriversResponse {
  items: Driver[];
  limits: { min_trips: number; max_trips: number; max_hours: number };
}

export default function DriversPage() {
  const branches = useBranches();
  const qc = useQueryClient();
  const [branch, setBranch] = useState("");
  const [confirm, setConfirm] = useState<{ d: Driver; status: string } | null>(null);
  const q = useQuery({
    queryKey: ["drivers", branch],
    queryFn: () => api.get<DriversResponse>("/api/admin/drivers", branch ? { branch_id: branch } : undefined),
  });
  const m = useMutation({
    mutationFn: ({ d, status }: { d: Driver; status: string }) => api.patch(`/api/admin/drivers/${d.driver_id}`, { status }),
    onSuccess: (_r, v) => {
      showToast(`${v.d.name} is now ${v.status}`, "success");
      setConfirm(null);
      qc.invalidateQueries({ queryKey: ["drivers"] });
    },
  });
  return (
    <div>
      <PageTitle title="Drivers" subtitle={q.data ? `Monthly limits: ${q.data.limits.max_trips} trips, ${q.data.limits.max_hours} hours. Drivers below ${q.data.limits.min_trips} trips get assignment priority.` : undefined}
        actions={
          <select aria-label="Branch" className="input w-60" value={branch} onChange={(e) => setBranch(e.target.value)}>
            <option value="">All branches</option>
            {branches.data?.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
          </select>
        } />
      {q.isLoading && <Spinner />}
      {q.error && <ErrorState error={q.error} onRetry={() => q.refetch()} />}
      {q.data && q.data.items.length === 0 && <EmptyState title="No drivers at this branch." />}
      {q.data && q.data.items.length > 0 && (
        <div className="card animate-rise overflow-x-auto p-0">
          <table className="min-w-full">
            <thead className="bg-slate-50"><tr>
              {["Driver", "Branch", "Trips / hours this month", "Avg driver score", "Predicted", "Priority", "Status", ""].map((h) => <th key={h} className="th">{h}</th>)}
            </tr></thead>
            <tbody className="divide-y divide-slate-100">
              {q.data.items.map((d) => (
                <tr key={d.driver_id}>
                  <td className="td">
                    <span className="flex items-center gap-3">
                      <span className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-gradient-to-br text-xs font-extrabold uppercase text-paper ${AVATAR[d.driver_id % AVATAR.length]}`}>
                        {d.name.split(" ").map((w) => w[0]).slice(0, 2).join("")}
                      </span>
                      <span><span className="font-semibold">{d.name}</span><span className="block text-xs text-slate-500">{rupees(d.monthly_salary)}/month</span></span>
                    </span>
                  </td>
                  <td className="td">{d.branch_name}<br /><span className="text-xs text-slate-500">{d.availability}</span></td>
                  <td className="td">
                    {d.trips_this_month} / {q.data.limits.max_trips} trips · {Number(d.hours_booked).toFixed(0)} h
                    <Meter value={d.trips_this_month} max={q.data.limits.max_trips} className="mt-1.5 w-32" />
                  </td>
                  <td className="td"><span className="font-bold text-amber-700">★</span> {d.avg_driver_score ?? "-"} <span className="text-xs text-slate-500">({d.rating_count} ratings)</span></td>
                  <td className="td">{d.predicted_driver_score ?? "-"}</td>
                  <td className="td">{Number(d.priority_weight).toFixed(2)}{Number(d.priority_weight) < 1 && <span className="ml-1 text-xs text-amber-700">(reduced)</span>}</td>
                  <td className="td"><StatusBadge status={d.status} /> {d.open_flags.map((f) => <Badge key={f} color="red">⚑ {f}</Badge>)}</td>
                  <td className="td">
                    {d.status === "Active" && <button className="btn-secondary px-2 py-1" onClick={() => setConfirm({ d, status: "Suspended" })}>Suspend</button>}
                    {d.status === "Suspended" && <button className="btn-secondary px-2 py-1" onClick={() => setConfirm({ d, status: "Active" })}>Reactivate</button>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <Modal title={confirm ? `${confirm.status === "Suspended" ? "Suspend" : "Reactivate"} ${confirm.d.name}?` : ""} open={confirm !== null} onClose={() => setConfirm(null)}>
        <p className="text-sm text-slate-700">
          {confirm?.status === "Suspended" ? "A suspended driver is not offered for new bookings (existing trips are kept)." : "The driver will be offered for new bookings again."}
        </p>
        <div className="mt-4 flex justify-end gap-2">
          <button className="btn-secondary" onClick={() => setConfirm(null)}>Cancel</button>
          <button className="btn-primary" disabled={m.isPending} onClick={() => confirm && m.mutate(confirm)}>Confirm</button>
        </div>
      </Modal>
    </div>
  );
}
