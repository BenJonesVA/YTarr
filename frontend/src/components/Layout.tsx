import { AppShell, Badge, Burger, Group, NavLink, Text, Title } from "@mantine/core";
import { useDisclosure } from "@mantine/hooks";
import {
  IconActivity,
  IconDownload,
  IconHeartbeat,
  IconHourglass,
  IconLogout,
  IconDeviceTv,
  IconSettings,
  IconVideo,
} from "@tabler/icons-react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, useContext } from "react";
import { NavLink as RouterLink, Outlet, useLocation } from "react-router";
import { api, post, type Progress, type QueueState } from "../api";
import { useLiveEvents } from "../events";
import { useLeaving } from "../pages/CleanupPage";
import { useHealth } from "../pages/SystemPage";

const LiveContext = createContext<Record<string, Progress>>({});
export const useLiveProgress = () => useContext(LiveContext);

export function Layout() {
  const [opened, { toggle, close }] = useDisclosure();
  const progress = useLiveEvents();
  const { pathname } = useLocation();
  const qc = useQueryClient();
  const queue = useQuery({
    queryKey: ["queue"],
    queryFn: () => api<QueueState>("/api/queue"),
    refetchInterval: 30_000,
  });
  const health = useHealth();
  const leaving = useLeaving();
  const problems = (health.data ?? []).filter((c) => c.level !== "info");
  const active = Object.keys(progress).length;
  const queued = queue.data?.queued_total ?? 0;

  const links = [
    {
      to: "/",
      label: "Channels",
      icon: IconVideo,
      match: (p: string) => p === "/" || p.startsWith("/channels"),
    },
    {
      to: "/queue",
      label: "Queue",
      icon: IconDownload,
      match: (p: string) => p === "/queue",
      badge: active + queued || null,
    },
    {
      to: "/cleanup",
      label: "Cleanup",
      icon: IconHourglass,
      match: (p: string) => p.startsWith("/cleanup"),
      badge: leaving.data?.count || null,
      badgeColor: "yellow",
    },
    {
      to: "/activity",
      label: "Activity",
      icon: IconActivity,
      match: (p: string) => p === "/activity",
    },
    {
      to: "/system",
      label: "System",
      icon: IconHeartbeat,
      match: (p: string) => p === "/system",
      badge: problems.length || null,
      badgeColor: problems.some((c) => c.level === "error") ? "red" : "orange",
    },
    {
      to: "/plex",
      label: "Plex",
      icon: IconDeviceTv,
      match: (p: string) => p === "/plex",
    },
    {
      to: "/settings",
      label: "Settings",
      icon: IconSettings,
      match: (p: string) => p === "/settings",
    },
  ];

  const logout = async () => {
    await post("/api/auth/logout");
    qc.clear();
    qc.invalidateQueries({ queryKey: ["auth"] });
  };

  return (
    <LiveContext.Provider value={progress}>
      <AppShell
        header={{ height: 56 }}
        navbar={{ width: 220, breakpoint: "sm", collapsed: { mobile: !opened } }}
        padding="lg"
      >
        <AppShell.Header>
          <Group h="100%" px="md" gap="sm">
            <Burger opened={opened} onClick={toggle} hiddenFrom="sm" size="sm" />
            <img src="/favicon.svg" width={26} height={26} alt="" />
            <Title order={3} fw={800}>
              YTarr
            </Title>
          </Group>
        </AppShell.Header>
        <AppShell.Navbar p="sm">
          <AppShell.Section grow>
            {links.map((l) => (
              <NavLink
                key={l.to}
                component={RouterLink}
                to={l.to}
                label={l.label}
                leftSection={<l.icon size={18} />}
                active={l.match(pathname)}
                onClick={close}
                rightSection={
                  l.badge ? (
                    <Badge
                      size="sm"
                      variant="filled"
                      circle={l.badge < 10}
                      color={"badgeColor" in l ? l.badgeColor : undefined}
                    >
                      {l.badge}
                    </Badge>
                  ) : null
                }
              />
            ))}
          </AppShell.Section>
          <AppShell.Section>
            {queue.data?.throttled_until && (
              <Text size="xs" c="orange" mb="xs">
                YouTube is throttling; paused
              </Text>
            )}
            <NavLink label="Log out" leftSection={<IconLogout size={18} />} onClick={logout} />
          </AppShell.Section>
        </AppShell.Navbar>
        <AppShell.Main>
          <Outlet />
        </AppShell.Main>
      </AppShell>
    </LiveContext.Provider>
  );
}
