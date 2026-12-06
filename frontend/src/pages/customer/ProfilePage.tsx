// "/profile" - account details (name, phone and email can be edited), trips so far and loyalty progress.
import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { api } from "../../api/client";
import type { MyStats, User } from "../../api/types";
import { useAuth } from "../../auth/AuthContext";
import { Field, ServerError } from "../../components/forms";
import { showToast } from "../../components/Toast";
import { ErrorState, Spinner, StatCard } from "../../components/ui";
import { istDate, pct, rupees } from "../../lib/format";
import { type ProfileForm, profileSchema } from "../../lib/validation";

/** PATCH /api/auth/me with the same rules as registration; the server repeats them (and the UNIQUE checks). */
function EditProfile({ user, onDone }: { user: User; onDone: () => void }) {
  const { setUser } = useAuth();
  const { register, handleSubmit, formState: { errors, dirtyFields } } = useForm<ProfileForm>({
    resolver: zodResolver(profileSchema),
    // imported customers store "+91XXXXXXXXXX"; show the 10 digits the rule expects
    defaultValues: { name: user.name ?? "", phone: (user.phone ?? "").replace(/^\+91/, ""), email: user.email ?? "" },
  });
  const m = useMutation({
    mutationFn: (v: Partial<ProfileForm>) => api.patch<User>("/api/auth/me", v),
    onSuccess: (u) => {
      setUser(u);
      showToast("Profile updated", "success");
      onDone();
    },
  });
  return (
    <form className="mt-4 grid max-w-xl gap-4" noValidate onSubmit={handleSubmit((v) => {
      // send only what changed, so an untouched phone or email is not rewritten
      const changed = (Object.keys(v) as (keyof ProfileForm)[]).filter((k) => dirtyFields[k]);
      if (changed.length === 0) { onDone(); return; }
      m.mutate(Object.fromEntries(changed.map((k) => [k, v[k]])));
    })}>
      <ServerError error={m.error} />
      <Field id="p-name" label="Full name" error={errors.name?.message}>
        <input id="p-name" className="input" autoComplete="name" {...register("name")} />
      </Field>
      <Field id="p-phone" label="Mobile number" hint="10 digits, starting with 6-9" error={errors.phone?.message}>
        <input id="p-phone" className="input" inputMode="numeric" autoComplete="tel" {...register("phone")} />
      </Field>
      <Field id="p-email" label="Email" error={errors.email?.message}>
        <input id="p-email" className="input" type="email" autoComplete="email" {...register("email")} />
      </Field>
      <div>
        <label className="label" htmlFor="p-licence">Driving licence (cannot be changed)</label>
        <input id="p-licence" className="input bg-slate-50" value={user.licence_no ?? ""} readOnly />
      </div>
      <div className="flex gap-2">
        <button className="btn-primary" type="submit" disabled={m.isPending}>Save changes</button>
        <button className="btn-secondary" type="button" onClick={onDone}>Cancel</button>
      </div>
    </form>
  );
}

export default function ProfilePage() {
  const { user } = useAuth();
  const [editing, setEditing] = useState(false);
  const q = useQuery({ queryKey: ["my-stats"], queryFn: () => api.get<MyStats>("/api/me/stats") });
  if (q.isLoading) return <Spinner />;
  if (q.error) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const s = q.data!;
  const prevTier = [...s.tiers].reverse().find((t) => t.trips <= s.previous_trips)?.trips ?? 0;
  const progress = s.next_tier
    ? Math.min(100, Math.round(((s.previous_trips - prevTier) / (s.next_tier.trips_needed - prevTier)) * 100))
    : 100;
  return (
    <div className="space-y-6">
      <div className="card">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h1 className="text-2xl font-semibold">{user?.name}</h1>
            <p className="text-sm text-slate-600">{user?.email} · {user?.phone}</p>
            <p className="text-sm text-slate-600">Licence {user?.licence_no}, valid until {istDate(user?.licence_expiry)}</p>
          </div>
          {!editing && <button className="btn-secondary" onClick={() => setEditing(true)}>Edit profile</button>}
        </div>
        {editing && user && <EditProfile user={user} onDone={() => setEditing(false)} />}
      </div>
      <div className="grid gap-4 sm:grid-cols-3">
        <StatCard label="Completed trips" value={s.previous_trips} />
        <StatCard label="Total spent" value={rupees(s.total_spent)} />
        <StatCard label="Your loyalty discount" value={pct(s.loyalty_discount)} />
      </div>
      <div className="card">
        <h2 className="font-semibold">Loyalty progress</h2>
        {s.next_tier ? (
          <p className="mt-1 text-sm text-slate-600">
            {s.next_tier.trips_to_go} more completed trip{s.next_tier.trips_to_go > 1 ? "s" : ""} to unlock{" "}
            {pct(s.next_tier.discount)} off.
          </p>
        ) : (
          <p className="mt-1 text-sm text-slate-600">You have reached the top tier. Thank you!</p>
        )}
        <div className="mt-3 h-3 w-full rounded-full bg-slate-100" role="progressbar" aria-valuenow={progress}
          aria-valuemin={0} aria-valuemax={100} aria-label="Progress to next tier">
          <div className="h-3 rounded-full bg-indigo-600" style={{ width: `${progress}%` }} />
        </div>
        <ul className="mt-4 flex flex-wrap gap-2 text-xs">
          {s.tiers.map((t) => (
            <li key={t.trips} className={`rounded-full px-3 py-1 ${s.previous_trips >= t.trips ? "bg-indigo-600 text-white" : "bg-slate-100 text-slate-600"}`}>
              {t.trips} trips → {pct(t.discount)} off
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}
