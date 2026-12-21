import { Center, Loader } from "@mantine/core";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Suspense, lazy, useEffect, useMemo } from "react";
import { Navigate, RouterProvider, createBrowserRouter } from "react-router";
import { api } from "./api";
import { MeProvider, can, type AuthState, type AuthUser } from "./auth";
import { Layout } from "./components/Layout";
import { ActivityPage } from "./pages/ActivityPage";
import { ChannelPage } from "./pages/ChannelPage";
import { ChannelsPage } from "./pages/ChannelsPage";
import { CleanupPage } from "./pages/CleanupPage";
import { DependenciesPage } from "./pages/DependenciesPage";
import { LoginPage } from "./pages/LoginPage";
import { NotificationsPage } from "./pages/NotificationsPage";
import { OverviewPage } from "./pages/OverviewPage";
import { ForYouPage } from "./pages/ForYouPage";
import { PlexPage } from "./pages/PlexPage";
import { ProfilePage } from "./pages/ProfilePage";
import { QueuePage } from "./pages/QueuePage";
import { RequestsPage } from "./pages/RequestsPage";
import { RuleEditorPage } from "./pages/RuleEditorPage";
import { SettingsPage } from "./pages/SettingsPage";
import { SystemPage } from "./pages/SystemPage";
import { UsersPage } from "./pages/UsersPage";
import { VideosPage } from "./pages/VideosPage";
import { WatchPage } from "./pages/WatchPage";

// The charts library is large: load it only when someone opens a page with charts.
const StatsPage = lazy(() => import("./pages/StatsPage").then((m) => ({ default: m.StatsPage })));
const loading = (
  <Center p="xl">
    <Loader />
  </Center>
);

const shared = [
  { path: "for-you", element: <ForYouPage /> },
  { path: "channels", element: <ChannelsPage /> },
  { path: "channels/:id", element: <ChannelPage /> },
  { path: "videos", element: <VideosPage /> },
  { path: "watch/:id", element: <WatchPage /> },
  { path: "requests", element: <RequestsPage /> },
  { path: "profile", element: <ProfilePage /> },
];

const adminRoutes = [
  { index: true, element: <OverviewPage /> },
  ...shared,
  { path: "queue", element: <QueuePage /> },
  { path: "cleanup", element: <CleanupPage /> },
  { path: "cleanup/rules/:id", element: <RuleEditorPage /> },
  { path: "activity", element: <ActivityPage /> },
  {
    path: "stats",
    element: (
      <Suspense fallback={loading}>
        <StatsPage />
      </Suspense>
    ),
  },
  { path: "notifications", element: <NotificationsPage /> },
  { path: "system", element: <SystemPage /> },
  { path: "dependencies", element: <DependenciesPage /> },
  { path: "settings", element: <SettingsPage /> },
  { path: "plex", element: <PlexPage /> },
  { path: "users", element: <UsersPage /> },
  { path: "*", element: <Navigate to="/" replace /> },
];

// Regular users start on their recommendations; they get the admin pages their role allows.
const userRoutes = (u: AuthUser) => [
  { index: true, element: <Navigate to="/for-you" replace /> },
  ...shared,
  ...(can(u, "queue")
    ? [
        { path: "queue", element: <QueuePage /> },
        { path: "activity", element: <ActivityPage /> },
      ]
    : []),
  ...(can(u, "cleanup")
    ? [
        { path: "cleanup", element: <CleanupPage /> },
        { path: "cleanup/rules/:id", element: <RuleEditorPage /> },
      ]
    : []),
  ...(can(u, "stats")
    ? [
        {
          path: "stats",
          element: (
            <Suspense fallback={loading}>
              <StatsPage />
            </Suspense>
          ),
        },
      ]
    : []),
  { path: "*", element: <Navigate to="/for-you" replace /> },
];

const makeRouter = (u: AuthUser) =>
  createBrowserRouter([
    { path: "/", element: <Layout />, children: u.role === "admin" ? adminRoutes : userRoutes(u) },
  ]);

export function App() {
  const qc = useQueryClient();
  const auth = useQuery({ queryKey: ["auth"], queryFn: () => api<AuthState>("/api/auth/state") });
  const user = auth.data?.user ?? null;
  // Rebuilt only when who they are or what they may do changes.
  const access = user ? `${user.id}:${user.role}:${user.permissions.join(",")}` : "";
  const router = useMemo(() => (user ? makeRouter(user) : null), [access]);

  useEffect(() => {
    const onUnauthorized = () => qc.invalidateQueries({ queryKey: ["auth"] });
    window.addEventListener("ytarr:unauthorized", onUnauthorized);
    return () => window.removeEventListener("ytarr:unauthorized", onUnauthorized);
  }, [qc]);

  if (auth.isPending) {
    return (
      <Center h="100vh">
        <Loader />
      </Center>
    );
  }
  if (!user || !router) {
    return (
      <LoginPage
        setup={auth.data?.setup_required ?? false}
        plexLogin={auth.data?.plex_login ?? false}
        passwordLogin={auth.data?.password_login ?? true}
      />
    );
  }
  return (
    <MeProvider value={user}>
      <RouterProvider router={router} />
    </MeProvider>
  );
}
