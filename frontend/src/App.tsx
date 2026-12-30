// All routes in one place. Admin pages are lazy-loaded so customers do not download the charts library.
import { lazy, Suspense } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { AdminLayout, CustomerLayout, RequireAdmin, RequireCustomer } from "./components/Layout";
import { Spinner } from "./components/ui";
import { AdminLoginPage, LoginPage, RegisterPage } from "./pages/customer/AuthPages";
import BookingsPage from "./pages/customer/BookingsPage";
import BookPage from "./pages/customer/BookPage";
import DealsPage from "./pages/customer/DealsPage";
import ProfilePage from "./pages/customer/ProfilePage";
import RatePage from "./pages/customer/RatePage";
import ResultsPage from "./pages/customer/ResultsPage";
import RecommendPage from "./pages/customer/RecommendPage";
import SearchPage from "./pages/customer/SearchPage";

const Dashboard = lazy(() => import("./pages/admin/DashboardPage"));
const Fleet = lazy(() => import("./pages/admin/FleetPage"));
const Drivers = lazy(() => import("./pages/admin/DriversPage"));
const Branches = lazy(() => import("./pages/admin/BranchesPage"));
const AdminBookings = lazy(() => import("./pages/admin/AdminBookingsPage"));
const Relocation = lazy(() => import("./pages/admin/RelocationPage"));
const Demand = lazy(() => import("./pages/admin/DemandPage"));
const Ratings = lazy(() => import("./pages/admin/RatingsPage"));
const Pricing = lazy(() => import("./pages/admin/PricingPage"));
const ML = lazy(() => import("./pages/admin/MLPage"));
const AdminDeals = lazy(() => import("./pages/admin/DealsPage"));
const Reviews = lazy(() => import("./pages/admin/ReviewsPage"));

export default function App() {
  return (
    <Suspense fallback={<Spinner />}>
      <Routes>
        <Route element={<CustomerLayout />}>
          <Route path="/login" element={<LoginPage />} />
          <Route path="/register" element={<RegisterPage />} />
          {/* customers log in (or register) first; search and results come after */}
          <Route element={<RequireCustomer />}>
            <Route path="/" element={<SearchPage />} />
            <Route path="/results" element={<ResultsPage />} />
            <Route path="/for-you" element={<RecommendPage />} />
            <Route path="/deals" element={<DealsPage />} />
            <Route path="/book/:quoteRef" element={<BookPage />} />
            <Route path="/bookings" element={<BookingsPage />} />
            <Route path="/rate/:tripId" element={<RatePage />} />
            <Route path="/profile" element={<ProfilePage />} />
          </Route>
        </Route>
        <Route path="/admin/login" element={<AdminLoginPage />} />
        <Route path="/admin" element={<AdminLayout />}>
          <Route path="bookings" element={<AdminBookings />} />
          <Route element={<RequireAdmin />}>
            <Route index element={<Dashboard />} />
            <Route path="fleet" element={<Fleet />} />
            <Route path="drivers" element={<Drivers />} />
            <Route path="branches" element={<Branches />} />
            <Route path="relocation" element={<Relocation />} />
            <Route path="demand" element={<Demand />} />
            <Route path="ratings" element={<Ratings />} />
            <Route path="pricing" element={<Pricing />} />
            <Route path="ml" element={<ML />} />
            <Route path="deals" element={<AdminDeals />} />
            <Route path="reviews" element={<Reviews />} />
          </Route>
        </Route>
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </Suspense>
  );
}
