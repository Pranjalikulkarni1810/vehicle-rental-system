// Page frames: the customer header and the admin sidebar (menu depends on the role).
import { Link, NavLink, Navigate, Outlet, useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../auth/AuthContext";
import { Spinner, SyntheticNotice } from "./ui";

const navClass = ({ isActive }: { isActive: boolean }) =>
  `rounded-lg px-3 py-2 text-sm font-medium ${isActive ? "bg-indigo-50 text-indigo-700" : "text-slate-600 hover:text-slate-900"}`;

export function CustomerLayout() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const isCustomer = user?.role === "customer";
  return (
    <div className="min-h-screen">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-2 px-4 py-3">
          <Link to="/" className="flex items-center gap-2 text-lg font-semibold text-slate-900">
            <img src="/favicon.svg" alt="" className="h-7 w-7" /> Vehicle Rental <span className="text-indigo-600">India</span>
          </Link>
          <nav className="flex flex-wrap items-center gap-1" aria-label="Main">
            <NavLink to="/" end className={navClass}>Search</NavLink>
            {isCustomer && <NavLink to="/bookings" className={navClass}>My bookings</NavLink>}
            {isCustomer && <NavLink to="/profile" className={navClass}>Profile</NavLink>}
            {isCustomer ? (
              <button className="btn-secondary" onClick={() => { logout(); navigate("/"); }}>Log out</button>
            ) : (
              <>
                <NavLink to="/login" className={navClass}>Log in</NavLink>
                <Link to="/register" className="btn-primary">Register</Link>
              </>
            )}
          </nav>
        </div>
      </header>
      <main className="mx-auto max-w-6xl px-4 py-8">
        <Outlet />
      </main>
      <footer className="pb-6 text-center text-xs text-slate-400">
        Demo project · prices in ₹ · times shown in Indian Standard Time (IST) · payments are simulated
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
      <aside className="border-b border-slate-200 bg-white md:min-h-screen md:w-60 md:border-b-0 md:border-r">
        <div className="px-5 py-4">
          <p className="text-lg font-semibold">Admin console</p>
          <p className="text-xs text-slate-500">
            {user.username} · {user.role === "admin" ? "Administrator" : `Staff, ${user.branch_name}`}
          </p>
        </div>
        <nav className="flex flex-wrap gap-1 px-3 pb-4 md:flex-col" aria-label="Admin">
          {menu.map((m) => (
            <NavLink key={m.to} to={m.to} end={m.end} className={navClass}>{m.label}</NavLink>
          ))}
          <button className="btn-secondary mt-2" onClick={() => { logout(); navigate("/admin/login"); }}>Log out</button>
        </nav>
      </aside>
      <main className="flex-1 px-4 py-8 md:px-8">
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
