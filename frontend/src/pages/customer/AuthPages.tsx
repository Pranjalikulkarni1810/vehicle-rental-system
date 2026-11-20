// "/login", "/register" and "/admin/login".
import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { api } from "../../api/client";
import type { AuthResponse } from "../../api/types";
import { useAuth } from "../../auth/AuthContext";
import { type LoginForm, type RegisterForm, loginSchema, registerSchema } from "../../lib/validation";

function useAfterLogin(fallback: string) {
  const { login } = useAuth();
  const navigate = useNavigate();
  const from = (useLocation().state as { from?: string } | null)?.from;
  return (res: AuthResponse) => {
    login(res);
    navigate(from ?? fallback, { replace: true });
  };
}

function Field({ id, label, error, children }: { id: string; label: string; error?: string; children: React.ReactNode }) {
  return (
    <div>
      <label className="label" htmlFor={id}>{label}</label>
      {children}
      {error && <p className="field-error" id={`${id}-error`}>{error}</p>}
    </div>
  );
}

export function LoginPage() {
  const done = useAfterLogin("/");
  const { register, handleSubmit, formState: { errors } } = useForm<LoginForm>({ resolver: zodResolver(loginSchema) });
  const m = useMutation({ mutationFn: (v: LoginForm) => api.post<AuthResponse>("/api/auth/login", v), onSuccess: done });
  return (
    <form className="card mx-auto max-w-md space-y-4" onSubmit={handleSubmit((v) => m.mutate(v))} noValidate>
      <h1 className="text-2xl font-semibold">Log in</h1>
      <Field id="email" label="Email" error={errors.email?.message}>
        <input id="email" type="email" autoComplete="email" className="input" {...register("email")} />
      </Field>
      <Field id="password" label="Password" error={errors.password?.message}>
        <input id="password" type="password" autoComplete="current-password" className="input" {...register("password")} />
      </Field>
      <button className="btn-primary w-full" disabled={m.isPending}>{m.isPending ? "Logging in…" : "Log in"}</button>
      <p className="text-sm text-slate-600">New here? <Link className="text-indigo-600" to="/register">Create an account</Link></p>
      <p className="text-xs text-slate-400">Staff? Use the <Link className="underline" to="/admin/login">admin login</Link>.</p>
    </form>
  );
}

export function RegisterPage() {
  const done = useAfterLogin("/");
  const { register, handleSubmit, formState: { errors } } = useForm<RegisterForm>({ resolver: zodResolver(registerSchema) });
  const m = useMutation({ mutationFn: (v: RegisterForm) => api.post<AuthResponse>("/api/auth/register", v), onSuccess: done });
  return (
    <form className="card mx-auto max-w-lg space-y-4" onSubmit={handleSubmit((v) => m.mutate(v))} noValidate>
      <h1 className="text-2xl font-semibold">Create an account</h1>
      <Field id="name" label="Full name" error={errors.name?.message}>
        <input id="name" autoComplete="name" className="input" {...register("name")} />
      </Field>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field id="phone" label="Mobile number" error={errors.phone?.message}>
          <input id="phone" inputMode="numeric" autoComplete="tel-national" className="input" {...register("phone")} />
        </Field>
        <Field id="reg-email" label="Email" error={errors.email?.message}>
          <input id="reg-email" type="email" autoComplete="email" className="input" {...register("email")} />
        </Field>
      </div>
      <Field id="reg-password" label="Password (8+ characters, a letter and a digit)" error={errors.password?.message}>
        <input id="reg-password" type="password" autoComplete="new-password" className="input" {...register("password")} />
      </Field>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field id="licence" label="Driving licence number" error={errors.licence_no?.message}>
          <input id="licence" className="input uppercase" {...register("licence_no")} />
        </Field>
        <Field id="expiry" label="Licence valid until" error={errors.licence_expiry?.message}>
          <input id="expiry" type="date" className="input" {...register("licence_expiry")} />
        </Field>
      </div>
      <button className="btn-primary w-full" disabled={m.isPending}>{m.isPending ? "Creating account…" : "Register"}</button>
      <p className="text-sm text-slate-600">Already registered? <Link className="text-indigo-600" to="/login">Log in</Link></p>
    </form>
  );
}

export function AdminLoginPage() {
  const done = useAfterLogin("/admin");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const m = useMutation({
    mutationFn: () => api.post<AuthResponse>("/api/auth/admin/login", { username, password }),
    onSuccess: (res) => done(res),
  });
  return (
    <div className="flex min-h-screen items-center justify-center p-4">
      <form className="card w-full max-w-sm space-y-4" onSubmit={(e) => { e.preventDefault(); m.mutate(); }}>
        <h1 className="text-2xl font-semibold">Staff login</h1>
        <Field id="username" label="Username">
          <input id="username" className="input" autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} required />
        </Field>
        <Field id="admin-password" label="Password">
          <input id="admin-password" type="password" className="input" autoComplete="current-password" value={password}
            onChange={(e) => setPassword(e.target.value)} required />
        </Field>
        <button className="btn-primary w-full" disabled={m.isPending}>{m.isPending ? "Logging in…" : "Log in"}</button>
        <p className="text-xs text-slate-400"><Link className="underline" to="/">Back to the customer site</Link></p>
      </form>
    </div>
  );
}
