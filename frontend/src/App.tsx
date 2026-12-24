import { FileQuestion } from "lucide-react";
import { useEffect } from "react";
import { Link, Route, Routes, useLocation } from "react-router";
import { EmptyState, ErrorState, Skeleton } from "./components/ui";
import { useAuth } from "./contexts/AuthContext";
import { AppLayout } from "./layouts/AppLayout";
import { ApplicationsPage } from "./pages/ApplicationsPage";
import { AuthPage } from "./pages/AuthPage";
import { CrawlPage } from "./pages/CrawlPage";
import { JobPage } from "./pages/JobPage";
import { JobsPage } from "./pages/JobsPage";
import { ProfilePage } from "./pages/ProfilePage";
import { ProfilesPage } from "./pages/ProfilesPage";
import { SearchPage } from "./pages/SearchPage";
import { SettingsPage } from "./pages/SettingsPage";
import { SourcesPage } from "./pages/SourcesPage";

const TITLES: Record<string, string> = { crawl: "Crawl a page", jobs: "Jobs", applications: "Applications", profiles: "Saved searches", profile: "My profile", sources: "Sources", settings: "Settings" };

export function App() {
  const { user, loading, error, retry } = useAuth();
  const { pathname } = useLocation();
  useEffect(() => {
    const section = TITLES[pathname.split("/")[1] ?? ""] ?? "Search";
    document.title = `${user ? section : "Sign in"} – JobHunter AI`;
    window.scrollTo({ top: 0 });
  }, [pathname, user]);
  if (loading) return <div role="status" aria-label="Loading" className="mx-auto max-w-md space-y-3 p-10"><Skeleton className="h-6 w-40" /><Skeleton className="h-40" /></div>;
  if (error) return <div className="mx-auto max-w-md p-10"><ErrorState error={error} onRetry={retry} /></div>;
  if (!user) return <AuthPage />;
  return (
    <Routes>
      <Route element={<AppLayout />}>
        <Route index element={<SearchPage />} />
        <Route path="searches/:id" element={<SearchPage />} />
        <Route path="crawl" element={<CrawlPage />} />
        <Route path="crawl/:id" element={<CrawlPage />} />
        <Route path="jobs" element={<JobsPage />} />
        <Route path="jobs/:id" element={<JobPage />} />
        <Route path="applications" element={<ApplicationsPage />} />
        <Route path="profiles" element={<ProfilesPage />} />
        <Route path="profile" element={<ProfilePage />} />
        <Route path="sources" element={<SourcesPage />} />
        <Route path="settings" element={<SettingsPage />} />
        <Route path="*" element={<EmptyState icon={FileQuestion} title="This page doesn’t exist" action={<Link to="/" className="font-medium text-accent underline">Go to search</Link>} />} />
      </Route>
    </Routes>
  );
}
