// Page frames: the customer header and the admin sidebar (menu depends on the role).
import { Link, NavLink, Navigate, Outlet, useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../auth/AuthContext";
import { Spinner, SyntheticNotice } from "./ui";
import { VehicleIcon } from "./VehicleIcon";

const navClass = ({ isActive }: { isActive: boolean }) =>
  `relative px-1 py-1 text-sm font-bold transition-colors after:absolute after:inset-x-1 after:-bottom-0.5 after:h-[3px] after:rounded-full after:bg-marigold after:transition-transform after:duration-300 ${isActive ? "text-paper after:scale-x-100" : "text-indigo-200 after:scale-x-0 hover:text-paper hover:after:scale-x-100"}`;
const sideClass = ({ isActive }: { isActive: boolean }) =>
  `rounded-lg px-3 py-2 text-sm font-semibold transition-colors ${isActive ? "bg-indigo-600 text-paper" : "text-slate-700 hover:bg-slate-200/60 hover:text-slate-900"}`;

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

const ADMIN_MENU: { to: string; label: string; end?: boolean }[] = [
  { to: "/admin", label: "Dashboard", end: true },
  { to: "/admin/bookings", label: "Bookings & trips" },
  { to: "/admin/fleet", label: "Fleet" },
  { to: "/admin/drivers", label: "Drivers" },
  { to: "/admin/branches", label: "Branches" },
  { to: "/admin/relocation", label: "Relocation" },
  { to: "/admin/demand", label: "Demand forecast" },
  { to: "/admin/ratings", label: "Ratings & flags" },
  { to: "/admin/pricing", label: "Price explain" },
  { to: "/admin/ml", label: "ML models" },
];
const STAFF_MENU: { to: string; label: string; end?: boolean }[] = [{ to: "/admin/bookings", label: "Bookings & trips" }];

export function AdminLayout() {
  const { user, loading, logout } = useAuth();
  const navigate = useNavigate();
  if (loading) return <Spinner />;
  if (!user || (user.role !== "admin" && user.role !== "branch_staff")) return <Navigate to="/admin/login" replace />;
  const menu = user.role === "admin" ? ADMIN_MENU : STAFF_MENU;
  return (
    <div className="min-h-screen md:flex">
      <aside className="border-b border-slate-200 bg-paper md:sticky md:top-0 md:h-screen md:w-64 md:shrink-0 md:overflow-y-auto md:border-b-0 md:border-r">
        <div className="space-y-3 bg-indigo-950 px-5 py-5">
          <Logo light />
          <div>
            <p className="eyebrow">Operations console</p>
            <p className="mt-1 text-xs text-indigo-200">
              <span className="font-mono">{user.username}</span> · {user.role === "admin" ? "Administrator" : `Staff, ${user.branch_name}`}
            </p>
          </div>
        </div>
        <nav className="flex flex-wrap gap-1 px-3 pb-4 md:flex-col" aria-label="Admin">
          {menu.map((m) => (
            <NavLink key={m.to} to={m.to} end={m.end} className={sideClass}>{m.label}</NavLink>
          ))}
          <button className="btn-secondary mt-2" onClick={() => { logout(); navigate("/admin/login"); }}>Log out</button>
        </nav>
      </aside>
      <main className="min-w-0 flex-1 px-4 py-8 md:px-10">
        <Outlet />
        <SyntheticNotice />
      </main>
    </div>
  );
}

export function RequireAdmin() {
  const { user } = useAuth();
  if (user?.role !== "admin") return <Navigate to="/admin/bookings" replace />;
  return <Outlet />;
}
