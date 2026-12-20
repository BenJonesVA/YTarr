import { Center, Loader } from "@mantine/core";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { Navigate, RouterProvider, createBrowserRouter } from "react-router";
import { api } from "./api";
import { Layout } from "./components/Layout";
import { ActivityPage } from "./pages/ActivityPage";
import { ChannelPage } from "./pages/ChannelPage";
import { ChannelsPage } from "./pages/ChannelsPage";
import { CleanupPage } from "./pages/CleanupPage";
import { LoginPage } from "./pages/LoginPage";
import { PlexPage } from "./pages/PlexPage";
import { QueuePage } from "./pages/QueuePage";
import { RuleEditorPage } from "./pages/RuleEditorPage";
import { SettingsPage } from "./pages/SettingsPage";
import { SystemPage } from "./pages/SystemPage";

interface AuthState {
  setup_required: boolean;
  user: string | null;
}

const router = createBrowserRouter([
  {
    path: "/",
    element: <Layout />,
    children: [
      { index: true, element: <ChannelsPage /> },
      { path: "channels/:id", element: <ChannelPage /> },
      { path: "queue", element: <QueuePage /> },
      { path: "cleanup", element: <CleanupPage /> },
      { path: "cleanup/rules/:id", element: <RuleEditorPage /> },
      { path: "activity", element: <ActivityPage /> },
      { path: "system", element: <SystemPage /> },
      { path: "settings", element: <SettingsPage /> },
      { path: "plex", element: <PlexPage /> },
      { path: "*", element: <Navigate to="/" replace /> },
    ],
  },
]);

export function App() {
  const qc = useQueryClient();
  const auth = useQuery({ queryKey: ["auth"], queryFn: () => api<AuthState>("/api/auth/state") });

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
  if (!auth.data?.user) {
    return <LoginPage setup={auth.data?.setup_required ?? false} />;
  }
  return <RouterProvider router={router} />;
}
