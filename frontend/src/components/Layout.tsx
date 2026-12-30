// Page frames: the customer header and the admin sidebar (menu depends on the role).
import { useEffect, useState } from "react";
import { Link, NavLink, Navigate, Outlet, useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../auth/AuthContext";
import { AdminIcon } from "./AdminIcons";
import { Spinner, SyntheticNotice } from "./ui";
import { VehicleIcon } from "./VehicleIcon";

const navClass = ({ isActive }: { isActive: boolean }) =>
  `relative px-1 py-1 text-sm font-bold transition-colors after:absolute after:inset-x-1 after:-bottom-0.5 after:h-[3px] after:rounded-full after:bg-marigold after:transition-transform after:duration-300 ${isActive ? "text-paper after:scale-x-100" : "text-indigo-200 after:scale-x-0 hover:text-paper hover:after:scale-x-100"}`;
const sideClass = ({ isActive }: { isActive: boolean }) =>
  `group relative flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-bold transition-all duration-200 before:absolute before:-left-3 before:top-1/2 before:h-6 before:w-1 before:-translate-y-1/2 before:rounded-r-full before:bg-marigold before:transition-transform ${isActive ? "bg-paper/10 text-paper before:scale-y-100" : "text-indigo-200 before:scale-y-0 hover:translate-x-0.5 hover:bg-paper/5 hover:text-paper"}`;

/** The ROVE word mark: a route line from a green start to a terracotta destination. */
export function Logo({ light = false }: { light?: boolean }) {
  return (
    <span className="inline-flex items-center gap-2.5">
      <svg width="34" height="22" viewBox="0 0 28 20" fill="none" aria-hidden className="text-marigold">
        <path d="M2 16C7 16 9 4 15 4C20 4 21 12 26 12" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeDasharray="3 2.2"
          className="animate-dash" />
        <circle cx="26" cy="12" r="2.8" fill="#FF5A3C" />
      </svg>
      <span className={`font-headline text-[28px] font-extrabold leading-none tracking-tight ${light ? "text-paper" : "text-slate-900"}`}>ROVE</span>
    </span>
  );
}

export function CustomerLayout() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const isCustomer = user?.role === "customer";
  return (
    <div className="min-h-screen">
      <header className="sticky top-0 z-30 bg-indigo-950/95 backdrop-blur">
        <div className="mx-auto flex min-h-[72px] max-w-7xl flex-wrap items-center justify-between gap-x-6 gap-y-2 px-4 py-3 sm:px-6 lg:px-8">
          <Link to="/" aria-label="ROVE home"><Logo light /></Link>
          <nav className="flex flex-wrap items-center gap-x-6 gap-y-2" aria-label="Main">
            {isCustomer && <NavLink to="/" end className={navClass}>Find a vehicle</NavLink>}
            {isCustomer && (
              <NavLink to="/for-you" className={navClass}>
                <span className="inline-flex items-center gap-1.5"><span className="h-1.5 w-1.5 animate-glow rounded-full bg-marigold" aria-hidden />Picked for you</span>
              </NavLink>
            )}
            {isCustomer && <NavLink to="/deals" className={navClass}>Deals</NavLink>}
            {isCustomer && <NavLink to="/bookings" className={navClass}>My bookings</NavLink>}
            {isCustomer && <NavLink to="/profile" className={navClass}>Profile</NavLink>}
            {isCustomer ? (
              <button className="btn border border-indigo-400/40 text-indigo-100 hover:border-marigold hover:text-marigold" onClick={() => { logout(); navigate("/login"); }}>Log out</button>
            ) : (
              <>
                <NavLink to="/login" className={navClass}>Log in</NavLink>
                <Link to="/register" className="btn-accent">Create account</Link>
              </>
            )}
          </nav>
        </div>
      </header>
      <main className="mx-auto max-w-7xl px-4 py-10 sm:px-6 lg:px-8">
        <Outlet />
      </main>
      <footer className="relative overflow-hidden bg-indigo-950 pt-10">
        {/* a car crossing the footer road, now and then */}
        <div className="relative h-12">
          <div className="road absolute inset-x-0 bottom-2 h-[3px] animate-lane opacity-70" />
          <div className="absolute bottom-2 left-0 w-24 animate-drive-slow text-coral"><VehicleIcon type="Sedan" moving /></div>
        </div>
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-6 text-xs text-indigo-200 sm:px-6 lg:px-8">
          <Logo light />
          <p>Demo project · prices in ₹ · times in Indian Standard Time (IST) · payments are simulated</p>
        </div>
      </footer>
    </div>
  );
}

/** Wraps customer-only pages: sends visitors to the login page and back afterwards. */
export function RequireCustomer() {
  const { user, loading } = useAuth();
  const location = useLocation();
  if (loading) return <Spinner />;
  if (user?.role !== "customer") return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />;
  return <Outlet />;
}

type MenuItem = { to: string; label: string; icon: string; end?: boolean };
// core DBMS features first; the ML pages are grouped apart (out of the demo's scope)
const ADMIN_MENU: { group: string; items: MenuItem[] }[] = [
  { group: "Operations", items: [
    { to: "/admin", label: "Dashboard", icon: "dashboard", end: true },
    { to: "/admin/bookings", label: "Bookings & trips", icon: "bookings" },
    { to: "/admin/fleet", label: "Fleet", icon: "fleet" },
    { to: "/admin/drivers", label: "Drivers", icon: "drivers" },
    { to: "/admin/branches", label: "Branches", icon: "branches" },
  ] },
  { group: "Insights", items: [
    { to: "/admin/relocation", label: "Relocation", icon: "relocation" },
    { to: "/admin/deals", label: "Relocation deals", icon: "ticket" },
    { to: "/admin/demand", label: "Demand forecast", icon: "demand" },
    { to: "/admin/ratings", label: "Ratings & flags", icon: "ratings" },
    { to: "/admin/reviews", label: "Review insights", icon: "flag" },
    { to: "/admin/pricing", label: "Price explain", icon: "pricing" },
    { to: "/admin/ml", label: "ML models", icon: "ml" },
  ] },
];
const STAFF_MENU = [{ group: "Branch counter", items: [{ to: "/admin/bookings", label: "Bookings & trips", icon: "bookings" }] }];

/** A ticking IST clock for the console's top bar. */
function IstClock() {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const t = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(t);
  }, []);
  const ist = (o: Intl.DateTimeFormatOptions) => now.toLocaleString("en-IN", { timeZone: "Asia/Kolkata", ...o });
  const hour = Number(ist({ hour: "numeric", hour12: false }));
  return (
    <div className="text-right">
      <p className="text-xs font-semibold text-slate-500">{hour < 12 ? "Good morning" : hour < 17 ? "Good afternoon" : "Good evening"} · {ist({ weekday: "long", day: "numeric", month: "long" })}</p>
      <p className="font-mono text-lg font-semibold tabular-nums text-slate-900">{ist({ hour: "2-digit", minute: "2-digit", second: "2-digit" })} <span className="text-xs text-slate-500">IST</span></p>
    </div>
  );
}

export function AdminLayout() {
  const { user, loading, logout } = useAuth();
  const navigate = useNavigate();
  if (loading) return <Spinner />;
  if (!user || (user.role !== "admin" && user.role !== "branch_staff")) return <Navigate to="/admin/login" replace />;
  const menu = user.role === "admin" ? ADMIN_MENU : STAFF_MENU;
  return (
    <div className="min-h-screen md:flex">
      <aside className="relative flex flex-col bg-gradient-to-b from-indigo-950 via-indigo-950 to-indigo-900 text-paper md:sticky md:top-0 md:h-screen md:w-72 md:shrink-0 md:overflow-y-auto">
        <div className="space-y-5 px-6 pb-4 pt-6">
          <Logo light />
          <div className="flex items-center gap-3 rounded-2xl bg-paper/5 p-3 ring-1 ring-inset ring-paper/10">
            <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-marigold to-coral font-headline text-lg font-extrabold uppercase text-indigo-950">
              {(user.username ?? "?").slice(0, 1)}
            </span>
            <div className="min-w-0">
              <p className="truncate font-mono text-sm font-semibold">{user.username}</p>
              <p className="truncate text-xs text-indigo-300">{user.role === "admin" ? "Administrator" : `Staff · ${user.branch_name}`}</p>
            </div>
          </div>
        </div>
        <nav className="flex-1 space-y-5 px-6 pb-4" aria-label="Admin">
          {menu.map((sec) => (
            <div key={sec.group}>
              <p className="mb-2 text-[10px] font-bold uppercase tracking-[.2em] text-indigo-400">{sec.group}</p>
              <div className="flex flex-wrap gap-1 md:flex-col">
                {sec.items.map((m) => (
                  <NavLink key={m.to} to={m.to} end={(m as MenuItem).end} className={sideClass}>
                    <AdminIcon name={m.icon} className="h-5 w-5 shrink-0 transition-transform group-hover:scale-110" />{m.label}
                  </NavLink>
                ))}
              </div>
            </div>
          ))}
        </nav>
        <div className="px-6 pb-6">
          <div className="relative mb-4 h-10 overflow-hidden" aria-hidden>
            <div className="road absolute inset-x-0 bottom-2 h-[3px] animate-lane opacity-60" />
            <div className="absolute bottom-2 w-16 animate-cross text-marigold [animation-duration:7s]"><VehicleIcon type="Hatchback" moving /></div>
          </div>
          <button className="flex w-full items-center justify-center gap-2 rounded-xl border border-paper/15 py-2.5 text-sm font-bold text-indigo-100 transition-colors hover:border-coral hover:text-coral"
            onClick={() => { logout(); navigate("/admin/login"); }}>
            <AdminIcon name="logout" /> Log out
          </button>
        </div>
      </aside>
      <main className="min-w-0 flex-1">
        <div className="sticky top-0 z-20 flex items-center justify-between gap-4 border-b border-slate-200 bg-ivory/85 px-4 py-3 backdrop-blur md:px-10">
          <p className="inline-flex items-center gap-2 text-xs font-bold uppercase tracking-[.18em] text-indigo-500">
            <span className="h-2 w-2 animate-glow rounded-full bg-emerald-500" /> Operations console · live
          </p>
          <IstClock />
        </div>
        <div className="px-4 py-8 md:px-10">
          <Outlet />
          <SyntheticNotice />
        </div>
      </main>
    </div>
  );
}

export function RequireAdmin() {
  const { user } = useAuth();
  if (user?.role !== "admin") return <Navigate to="/admin/bookings" replace />;
  return <Outlet />;
}
