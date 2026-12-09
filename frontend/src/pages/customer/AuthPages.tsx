// "/login", "/register" and "/admin/login".
// Every form is checked twice: here with zod (instant feedback) and again by the API (pydantic + MySQL
// constraints), so a request that skips the browser is still rejected.
import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { useForm } from "react-hook-form";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { api } from "../../api/client";
import type { AuthResponse } from "../../api/types";
import { useAuth } from "../../auth/AuthContext";
import { Field, ServerError } from "../../components/forms";
import { Logo } from "../../components/Layout";
import { VehicleIcon } from "../../components/VehicleIcon";
import {
  type AdminLoginForm, type LoginForm, type RegisterForm, adminLoginSchema, loginSchema, registerSchema,
} from "../../lib/validation";

function useAfterLogin(fallback: string) {
  const { login } = useAuth();
  const navigate = useNavigate();
  const from = (useLocation().state as { from?: string } | null)?.from;
  return (res: AuthResponse) => {
    login(res);
    navigate(from ?? fallback, { replace: true });
  };
}

const SECURITY_POINTS = [
  "Passwords are stored only as bcrypt hashes",
  "Sign-in returns a signed token that expires after 60 minutes",
  "Every field is checked in the browser and again on the server",
];

/** Editorial two-column frame shared by the customer and staff sign-in pages. */
function AuthFrame({ eyebrow, title, intro, children }: { eyebrow: string; title: string; intro: string; children: ReactNode }) {
  return (
    <div className="mx-auto grid max-w-5xl overflow-hidden rounded-2xl border border-slate-200 bg-paper lg:grid-cols-5">
      <aside className="relative flex flex-col justify-between gap-10 overflow-hidden bg-gradient-to-br from-indigo-950 via-indigo-900 to-indigo-700 p-8 text-paper lg:col-span-2">
        {/* night sky */}
        {[[12, 18], [70, 10], [40, 30], [85, 40], [25, 55], [60, 62]].map(([x, y], i) => (
          <span key={i} aria-hidden className="absolute h-1 w-1 animate-twinkle rounded-full bg-paper"
            style={{ left: `${x}%`, top: `${y}%`, animationDelay: `${i * 0.5}s` }} />
        ))}
        <div className="relative space-y-4">
          <p className="inline-flex items-center gap-2.5 text-xs font-bold uppercase tracking-[.18em] text-marigold">
            <span className="h-1 w-6 rounded-full bg-coral" aria-hidden />{eyebrow}
          </p>
          <h1 className="text-[40px] leading-[44px] text-paper">{title}</h1>
          <p className="text-sm leading-relaxed text-indigo-100/90">{intro}</p>
        </div>
        <div className="relative -mx-8 h-16 overflow-hidden" aria-hidden>
          <div className="road absolute inset-x-0 bottom-3 h-[3px] animate-lane" />
          <div className="absolute bottom-3 w-24 animate-cross text-marigold"><VehicleIcon type="SUV" moving /></div>
        </div>
        <ul className="relative space-y-2.5 text-sm">
          {SECURITY_POINTS.map((p) => (
            <li key={p} className="flex gap-2.5">
              <span aria-hidden className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-coral" />
              <span className="text-indigo-100">{p}</span>
            </li>
          ))}
        </ul>
      </aside>
      <div className="p-8 sm:p-10 lg:col-span-3">{children}</div>
    </div>
  );
}

export function LoginPage() {
  const done = useAfterLogin("/");
  const { register, handleSubmit, formState: { errors } } = useForm<LoginForm>({ resolver: zodResolver(loginSchema) });
  const m = useMutation({ mutationFn: (v: LoginForm) => api.post<AuthResponse>("/api/auth/login", v), onSuccess: done });
  return (
    <AuthFrame eyebrow="Welcome back" title="Pick up where you left off." intro="Log in to see your bookings, rate your trips and unlock your returning-customer discount.">
      <form className="space-y-5" onSubmit={handleSubmit((v) => m.mutate(v))} noValidate aria-label="Log in">
        <h2 className="text-[28px] text-slate-900">Log in</h2>
        <ServerError error={m.error} />
        <Field id="email" label="Email" error={errors.email?.message}>
          <input id="email" type="email" autoComplete="email" className="input" {...register("email")} />
        </Field>
        <Field id="password" label="Password" error={errors.password?.message}>
          <input id="password" type="password" autoComplete="current-password" className="input" {...register("password")} />
        </Field>
        <button className="btn-primary w-full py-3" disabled={m.isPending}>{m.isPending ? "Logging in…" : "Log in"}</button>
        <p className="text-sm text-slate-600">New to ROVE? <Link className="font-semibold text-indigo-600 underline-offset-4 hover:underline" to="/register">Create an account</Link></p>
        <p className="text-xs text-slate-500">Branch staff? Use the <Link className="underline" to="/admin/login">staff login</Link>.</p>
      </form>
    </AuthFrame>
  );
}

export function RegisterPage() {
  const done = useAfterLogin("/");
  const { register, handleSubmit, formState: { errors } } = useForm<RegisterForm>({ resolver: zodResolver(registerSchema) });
  const m = useMutation({ mutationFn: (v: RegisterForm) => api.post<AuthResponse>("/api/auth/register", v), onSuccess: done });
  return (
    <AuthFrame eyebrow="Join ROVE" title="The road is yours." intro="One account for every branch: book two-wheelers to SUVs in 20 cities, with prices that reward returning customers.">
      <form className="space-y-5" onSubmit={handleSubmit((v) => m.mutate(v))} noValidate aria-label="Create an account">
        <h2 className="text-[28px] text-slate-900">Create an account</h2>
        <ServerError error={m.error} />
        <Field id="name" label="Full name" error={errors.name?.message}>
          <input id="name" autoComplete="name" className="input" {...register("name")} />
        </Field>
        <div className="grid gap-5 sm:grid-cols-2">
          <Field id="phone" label="Mobile number" hint="10 digits, starts with 6–9" error={errors.phone?.message}>
            <input id="phone" inputMode="numeric" autoComplete="tel-national" className="input font-mono" {...register("phone")} />
          </Field>
          <Field id="reg-email" label="Email" error={errors.email?.message}>
            <input id="reg-email" type="email" autoComplete="email" className="input" {...register("email")} />
          </Field>
        </div>
        <Field id="reg-password" label="Password" hint="8+ characters with at least one letter and one digit" error={errors.password?.message}>
          <input id="reg-password" type="password" autoComplete="new-password" className="input" {...register("password")} />
        </Field>
        <div className="grid gap-5 sm:grid-cols-2">
          <Field id="licence" label="Driving licence number" hint="e.g. KA0120200012345" error={errors.licence_no?.message}>
            <input id="licence" className="input font-mono uppercase" {...register("licence_no")} />
          </Field>
          <Field id="expiry" label="Licence valid until" error={errors.licence_expiry?.message}>
            <input id="expiry" type="date" className="input" {...register("licence_expiry")} />
          </Field>
        </div>
        <button className="btn-primary w-full py-3" disabled={m.isPending}>{m.isPending ? "Creating account…" : "Create account"}</button>
        <p className="text-sm text-slate-600">Already registered? <Link className="font-semibold text-indigo-600 underline-offset-4 hover:underline" to="/login">Log in</Link></p>
      </form>
    </AuthFrame>
  );
}

export function AdminLoginPage() {
  const done = useAfterLogin("/admin");
  const { register, handleSubmit, formState: { errors } } = useForm<AdminLoginForm>({ resolver: zodResolver(adminLoginSchema) });
  const m = useMutation({
    mutationFn: (v: AdminLoginForm) => api.post<AuthResponse>("/api/auth/admin/login", v),
    onSuccess: (res) => done(res),
  });
  return (
    <div className="min-h-screen bg-ivory px-4 py-10 sm:px-6">
      <div className="mx-auto mb-8 max-w-5xl"><Link to="/" aria-label="ROVE home"><Logo /></Link></div>
      <AuthFrame eyebrow="Operations console" title="Staff and admin sign-in." intro="Branch staff start and complete trips for their own branch only; administrators manage the fleet, drivers, pricing and relocation.">
        <form className="space-y-5" onSubmit={handleSubmit((v) => m.mutate(v))} noValidate aria-label="Staff login">
          <h2 className="text-[28px] text-slate-900">Staff login</h2>
          <ServerError error={m.error} />
          <Field id="username" label="Username" error={errors.username?.message}>
            <input id="username" className="input font-mono" autoComplete="username" {...register("username")} />
          </Field>
          <Field id="admin-password" label="Password" error={errors.password?.message}>
            <input id="admin-password" type="password" className="input" autoComplete="current-password" {...register("password")} />
          </Field>
          <button className="btn-primary w-full py-3" disabled={m.isPending}>{m.isPending ? "Logging in…" : "Log in"}</button>
          <p className="text-xs text-slate-500"><Link className="underline" to="/">Back to the customer site</Link></p>
        </form>
      </AuthFrame>
    </div>
  );
}
