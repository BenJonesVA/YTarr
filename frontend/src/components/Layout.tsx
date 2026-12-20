import { AppShell, Avatar, Badge, Burger, Group, NavLink, Text, Title } from "@mantine/core";
import { useDisclosure } from "@mantine/hooks";
import {
  IconActivity,
  IconBell,
  IconChartBar,
  IconDownload,
  IconInbox,
  IconSparkles,
  IconUsers,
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
import { useMe } from "../auth";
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
  const me = useMe();
  const admin = me.role === "admin";
  const queue = useQuery({
    queryKey: ["queue"],
    queryFn: () => api<QueueState>("/api/queue"),
    refetchInterval: 30_000,
    enabled: admin,
  });
  const requests = useQuery({
    queryKey: ["requests", "count"],
    queryFn: () => api<{ pending: number }>("/api/requests/count"),
    refetchInterval: 60_000,
    enabled: admin,
  });
  const health = useHealth(admin);
  const leaving = useLeaving(admin);
  const problems = (health.data ?? []).filter((c) => c.level !== "info");
  const active = Object.keys(progress).length;
  const queued = queue.data?.queued_total ?? 0;

  type Link = {
    to: string;
    label: string;
    icon: typeof IconVideo;
    match: (p: string) => boolean;
    badge?: number | null;
    badgeColor?: string;
  };
  const forYou: Link = {
    to: "/for-you",
    label: "For you",
    icon: IconSparkles,
    match: (p) => p === "/for-you",
  };
  const requestsLink: Link = {
    to: "/requests",
    label: "Requests",
    icon: IconInbox,
    match: (p) => p === "/requests",
    badge: admin ? requests.data?.pending || null : null,
    badgeColor: "grape",
  };
  const links: Link[] = admin
    ? [
        {
          to: "/",
          label: "Channels",
          icon: IconVideo,
          match: (p) => p === "/" || p.startsWith("/channels"),
        },
        forYou,
        requestsLink,
        {
          to: "/queue",
          label: "Queue",
          icon: IconDownload,
          match: (p) => p === "/queue",
          badge: active + queued || null,
        },
        {
          to: "/cleanup",
          label: "Cleanup",
          icon: IconHourglass,
          match: (p) => p.startsWith("/cleanup"),
          badge: leaving.data?.count || null,
          badgeColor: "yellow",
        },
        { to: "/activity", label: "Activity", icon: IconActivity, match: (p) => p === "/activity" },
        { to: "/stats", label: "Stats", icon: IconChartBar, match: (p) => p === "/stats" },
        {
          to: "/system",
          label: "System",
          icon: IconHeartbeat,
          match: (p) => p === "/system",
          badge: problems.length || null,
          badgeColor: problems.some((c) => c.level === "error") ? "red" : "orange",
        },
        { to: "/users", label: "Users", icon: IconUsers, match: (p) => p === "/users" },
        { to: "/plex", label: "Plex", icon: IconDeviceTv, match: (p) => p === "/plex" },
        {
          to: "/notifications",
          label: "Notifications",
          icon: IconBell,
          match: (p) => p === "/notifications",
        },
        {
          to: "/settings",
          label: "Settings",
          icon: IconSettings,
          match: (p) => p === "/settings",
        },
      ]
    : [
        forYou,
        {
          to: "/channels",
          label: "Channels",
          icon: IconVideo,
          match: (p) => p.startsWith("/channels"),
        },
        requestsLink,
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
                    <Badge size="sm" variant="filled" circle={l.badge < 10} color={l.badgeColor}>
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
            <NavLink
              component={RouterLink}
              to="/profile"
              active={pathname === "/profile"}
              onClick={close}
              label={me.name}
              description={admin ? "Admin" : "Your profile"}
              leftSection={
                <Avatar src={me.thumb} size={24} radius="xl">
                  {me.name.slice(0, 1).toUpperCase()}
                </Avatar>
              }
            />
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
