// "/admin/branches" - list branches with stock, add a branch, edit name / address / city / contact / capacities.
import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { api } from "../../api/client";
import { Field, ServerError } from "../../components/forms";
import { showToast } from "../../components/Toast";
import { AdminIcon } from "../../components/AdminIcons";
import { EmptyState, ErrorState, Meter, Modal, PageTitle, Spinner } from "../../components/ui";

function Capacity({ used, max }: { used: number; max: number }) {
  return (
    <div>
      <span className="font-mono text-sm font-semibold">{used}</span><span className="text-xs text-slate-500"> / {max}</span>
      <Meter value={used} max={max} className="mt-1 w-24" />
    </div>
  );
}
import { type BranchForm, branchSchema } from "../../lib/validation";

export interface AdminBranch {
  branch_id: number;
  branch_name: string;
  city: string;
  address: string;
  contact_no: string;
  latitude: number;
  longitude: number;
  capacity_twowheeler: number;
  capacity_fourwheeler: number;
  capacity_driver: number;
  two_total: number | null;
  four_total: number | null;
  drivers: number;
}

const EMPTY: BranchForm = {
  branch_name: "", city: "", address: "", contact_no: "", latitude: "", longitude: "",
  capacity_twowheeler: 12, capacity_fourwheeler: 30, capacity_driver: 15,
};

function BranchFormModal({ branch, onClose }: { branch: AdminBranch | null; onClose: () => void }) {
  const qc = useQueryClient();
  const editing = branch !== null;
  const { register, handleSubmit, formState: { errors, dirtyFields } } = useForm<BranchForm>({
    resolver: zodResolver(branchSchema),
    defaultValues: branch ? {
      branch_name: branch.branch_name, city: branch.city, address: branch.address, contact_no: branch.contact_no,
      latitude: branch.latitude, longitude: branch.longitude, capacity_twowheeler: branch.capacity_twowheeler,
      capacity_fourwheeler: branch.capacity_fourwheeler, capacity_driver: branch.capacity_driver,
    } : EMPTY,
  });
  const m = useMutation({
    mutationFn: (v: Record<string, unknown>) => editing
      ? api.patch(`/api/admin/branches/${branch.branch_id}`, v)
      : api.post("/api/admin/branches", v),
    onSuccess: () => {
      showToast(editing ? "Branch updated" : "Branch added", "success");
      qc.invalidateQueries({ queryKey: ["admin-branches"] });
      qc.invalidateQueries({ queryKey: ["branches"] });
      onClose();
    },
  });
  const submit = handleSubmit((v) => {
    if (!editing) return m.mutate(v);
    // the location is fixed once a branch exists (distances and prices depend on it); send only changed fields
    const keys = (Object.keys(v) as (keyof typeof v)[])
      .filter((k) => dirtyFields[k] && k !== "latitude" && k !== "longitude");
    if (keys.length === 0) return onClose();
    m.mutate(Object.fromEntries(keys.map((k) => [k, v[k]])));
  });
  const input = (id: keyof BranchForm, label: string, opts: { hint?: string; type?: string; disabled?: boolean } = {}) => (
    <Field id={`b-${id}`} label={label} hint={opts.hint} error={errors[id]?.message}>
      <input id={`b-${id}`} className="input" type={opts.type ?? "text"} step="any" disabled={opts.disabled}
        {...register(id)} />
    </Field>
  );
  return (
    <Modal title={editing ? `Edit ${branch.branch_name}` : "Add a branch"} open onClose={onClose}>
      <form className="grid gap-3" noValidate onSubmit={submit}>
        <ServerError error={m.error} />
        {input("branch_name", "Branch name")}
        <div className="grid gap-3 sm:grid-cols-2">
          {input("address", "Street address", { hint: "Street only, e.g. 12 Main Road" })}
          {input("city", "City")}
        </div>
        {input("contact_no", "Contact number", { hint: "e.g. +91-7000000021" })}
        <div className="grid gap-3 sm:grid-cols-2">
          {input("latitude", "Latitude", { type: "number", disabled: editing })}
          {input("longitude", "Longitude", { type: "number", disabled: editing })}
        </div>
        <div className="grid gap-3 sm:grid-cols-3">
          {input("capacity_twowheeler", "Two-wheeler slots", { type: "number" })}
          {input("capacity_fourwheeler", "Four-wheeler slots", { type: "number" })}
          {input("capacity_driver", "Driver slots", { type: "number" })}
        </div>
        <div className="mt-2 flex justify-end gap-2">
          <button type="button" className="btn-secondary" onClick={onClose}>Cancel</button>
          <button type="submit" className="btn-primary" disabled={m.isPending}>{editing ? "Save changes" : "Add branch"}</button>
        </div>
      </form>
    </Modal>
  );
}

export default function BranchesPage() {
  const [form, setForm] = useState<{ branch: AdminBranch | null } | null>(null);
  const q = useQuery({ queryKey: ["admin-branches"], queryFn: () => api.get<AdminBranch[]>("/api/admin/branches") });
  return (
    <div>
      <PageTitle title="Branches" subtitle="Branch name and contact number are unique (UNIQUE constraints in MySQL)."
        actions={<button className="btn-accent" onClick={() => setForm({ branch: null })}><AdminIcon name="plus" className="h-4 w-4" />Add branch</button>} />
      {q.isLoading && <Spinner />}
      {q.error && <ErrorState error={q.error} onRetry={() => q.refetch()} />}
      {q.data && q.data.length === 0 && <EmptyState title="No branches yet." />}
      {q.data && q.data.length > 0 && (
        <div className="card animate-rise overflow-x-auto p-0">
          <table className="min-w-full">
            <thead className="bg-slate-50"><tr>
              {["Branch", "Address", "Contact", "Two-wheelers", "Four-wheelers", "Drivers", ""].map((h) => <th key={h} className="th">{h}</th>)}
            </tr></thead>
            <tbody className="divide-y divide-slate-100">
              {q.data.map((b) => (
                <tr key={b.branch_id}>
                  <td className="td">
                    <span className="flex items-center gap-3">
                      <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-indigo-100 text-indigo-700"><AdminIcon name="branches" /></span>
                      <span><span className="font-semibold">{b.branch_name}</span><span className="block font-mono text-xs text-slate-500">#{b.branch_id}</span></span>
                    </span>
                  </td>
                  <td className="td">{b.address}<br /><span className="text-xs text-slate-500">{b.city}</span></td>
                  <td className="td font-mono text-xs">{b.contact_no}</td>
                  <td className="td"><Capacity used={b.two_total ?? 0} max={b.capacity_twowheeler} /></td>
                  <td className="td"><Capacity used={b.four_total ?? 0} max={b.capacity_fourwheeler} /></td>
                  <td className="td"><Capacity used={b.drivers} max={b.capacity_driver} /></td>
                  <td className="td"><button className="btn-secondary px-2 py-1" onClick={() => setForm({ branch: b })}>Edit</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {form && <BranchFormModal branch={form.branch} onClose={() => setForm(null)} />}
    </div>
  );
}
