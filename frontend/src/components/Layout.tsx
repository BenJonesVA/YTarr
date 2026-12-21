import {
  AppShell,
  Avatar,
  Badge,
  Box,
  Burger,
  Group,
  NavLink,
  ScrollArea,
  Stack,
  Text,
} from "@mantine/core";
import { useDisclosure, useMediaQuery } from "@mantine/hooks";
import {
  IconActivity,
  IconBell,
  IconChartBar,
  IconDownload,
  IconInbox,
  IconSparkles,
  IconUsers,
  IconHeartbeat,
  IconShieldCheck,
  IconHome,
  IconHourglass,
  IconLayoutGrid,
  IconPlayerPlay,
  IconLogout,
  IconDeviceTv,
  IconSettings,
  IconVideo,
} from "@tabler/icons-react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, useContext } from "react";
import { NavLink as RouterLink, Outlet, useLocation } from "react-router";
import { api, post, type Progress, type QueueState } from "../api";
import { can, useMe } from "../auth";
import { useLiveEvents } from "../events";
import { useLeaving } from "../pages/CleanupPage";
import { useHealth } from "../pages/SystemPage";
import { surfaces } from "../theme";

const LiveContext = createContext<Record<string, Progress>>({});
export const useLiveProgress = () => useContext(LiveContext);

export function Layout() {
  const [opened, { toggle, close }] = useDisclosure();
  const mobile = useMediaQuery("(max-width: 48em)") ?? false;
  const progress = useLiveEvents();
  const { pathname } = useLocation();
  const qc = useQueryClient();
  const me = useMe();
  const admin = me.role === "admin";
  const seesQueue = can(me, "queue");
  const reviews = can(me, "requests");
  const seesCleanup = can(me, "cleanup");
  const queue = useQuery({
    queryKey: ["queue"],
    queryFn: () => api<QueueState>("/api/queue"),
    refetchInterval: 30_000,
    enabled: seesQueue,
  });
  const requests = useQuery({
    queryKey: ["requests", "count"],
    queryFn: () => api<{ pending: number }>("/api/requests/count"),
    refetchInterval: 60_000,
    enabled: reviews,
  });
  const health = useHealth(admin);
  const leaving = useLeaving(seesCleanup);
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
    badgeVariant?: string;
  };
  type Group = { label: string; links: Link[] };
  const exact = (to: string) => (p: string) => p === to;
  const forYou: Link = {
    to: "/for-you",
    label: "For you",
    icon: IconSparkles,
    match: exact("/for-you"),
  };
  const videos: Link = {
    to: "/videos",
    label: "Videos",
    icon: IconPlayerPlay,
    match: (p) => p === "/videos" || p.startsWith("/watch"),
  };
  const channels: Link = {
    to: "/channels",
    label: "Channels",
    icon: IconLayoutGrid,
    match: (p) => p.startsWith("/channels"),
  };
  const requestsLink: Link = {
    to: "/requests",
    label: "Requests",
    icon: IconInbox,
    match: exact("/requests"),
    badge: reviews ? requests.data?.pending || null : null,
    badgeColor: "coral",
    badgeVariant: "filled",
  };
  const downloads: Link[] = [
    ...(seesQueue
      ? [
          {
            to: "/queue",
            label: "Queue",
            icon: IconDownload,
            match: exact("/queue"),
            badge: active + queued || null,
          },
          { to: "/activity", label: "Activity", icon: IconActivity, match: exact("/activity") },
        ]
      : []),
    ...(seesCleanup
      ? [
          {
            to: "/cleanup",
            label: "Cleanup",
            icon: IconHourglass,
            match: (p: string) => p.startsWith("/cleanup"),
            badge: leaving.data?.count || null,
            badgeColor: "yellow",
          },
        ]
      : []),
  ];
  const insights: Link[] = can(me, "stats")
    ? [{ to: "/stats", label: "Stats", icon: IconChartBar, match: exact("/stats") }]
    : [];
  const extra: Group[] = [
    { label: "Downloads", links: downloads },
    { label: "Insights", links: insights },
  ].filter((g) => g.links.length);
  const groups: Group[] = admin
    ? [
        {
          label: "Library",
          links: [
            { to: "/", label: "Overview", icon: IconHome, match: exact("/") },
            videos,
            channels,
            forYou,
            requestsLink,
          ],
        },
        ...extra,
        {
          label: "Admin",
          links: [
            {
              to: "/system",
              label: "System",
              icon: IconHeartbeat,
              match: exact("/system"),
              badge: problems.length || null,
              badgeColor: problems.some((c) => c.level === "error") ? "red" : "orange",
            },
            {
              to: "/dependencies",
              label: "Dependencies",
              icon: IconShieldCheck,
              match: exact("/dependencies"),
            },
            { to: "/users", label: "Users", icon: IconUsers, match: exact("/users") },
            { to: "/plex", label: "Plex", icon: IconDeviceTv, match: exact("/plex") },
            {
              to: "/notifications",
              label: "Notifications",
              icon: IconBell,
              match: exact("/notifications"),
            },
            { to: "/settings", label: "Settings", icon: IconSettings, match: exact("/settings") },
          ],
        },
      ]
    : [{ label: "Library", links: [forYou, videos, channels, requestsLink] }, ...extra];

  const logout = async () => {
    await post("/api/auth/logout");
    qc.clear();
    qc.invalidateQueries({ queryKey: ["auth"] });
  };

  // "/" is the Overview for admins and redirects regular users to For you.
  const brand = (
    <Group
      gap={10}
      wrap="nowrap"
      renderRoot={(props) => (
        <RouterLink to="/" onClick={close} aria-label="YTarr home" {...props} />
      )}
      style={{ color: "inherit", textDecoration: "none" }}
    >
      <img src="/favicon.svg" width={30} height={30} alt="" />
      <Text fw={800} fz={18} style={{ letterSpacing: "-0.02em" }}>
        YTarr
      </Text>
    </Group>
  );

  return (
    <LiveContext.Provider value={progress}>
      <AppShell
        header={{ height: 56, collapsed: !mobile }}
        navbar={{ width: 232, breakpoint: "sm", collapsed: { mobile: !opened } }}
        padding={0}
      >
        <AppShell.Header bg={surfaces.sidebar} style={{ borderColor: surfaces.border }}>
          <Group h="100%" px="md" gap="sm">
            <Burger opened={opened} onClick={toggle} hiddenFrom="sm" size="sm" aria-label="Menu" />
            {brand}
          </Group>
        </AppShell.Header>
        <AppShell.Navbar
          px={14}
          py={20}
          bg={surfaces.sidebar}
          style={{ borderColor: surfaces.border }}
        >
          <AppShell.Section visibleFrom="sm" px={8} pb={18}>
            {brand}
          </AppShell.Section>
          <AppShell.Section grow component={ScrollArea} type="never">
            <Stack gap={18} component="nav" aria-label="Main">
              {groups.map((g) => (
                <div key={g.label}>
                  <Text
                    fz={11}
                    fw={600}
                    tt="uppercase"
                    c="dark.3"
                    px={10}
                    pb={6}
                    style={{ letterSpacing: "0.08em" }}
                  >
                    {g.label}
                  </Text>
                  <Stack gap={2}>
                    {g.links.map((l) => (
                      <NavLink
                        key={l.to}
                        component={RouterLink}
                        to={l.to}
                        label={l.label}
                        leftSection={<l.icon size={18} stroke={1.8} />}
                        active={l.match(pathname)}
                        onClick={close}
                        fw={500}
                        style={{ borderRadius: 8 }}
                        rightSection={
                          l.badge ? (
                            <Badge
                              size="sm"
                              radius="xl"
                              variant={l.badgeVariant ?? "light"}
                              color={l.badgeColor ?? "gray"}
                            >
                              {l.badge}
                            </Badge>
                          ) : null
                        }
                      />
                    ))}
                  </Stack>
                </div>
              ))}
            </Stack>
          </AppShell.Section>
          <AppShell.Section pt={12} style={{ borderTop: `1px solid ${surfaces.border}` }}>
            {queue.data?.throttled_until && (
              <Text size="xs" c="orange" mb="xs" px={10}>
                YouTube is throttling; paused
              </Text>
            )}
            <NavLink
              component={RouterLink}
              to="/profile"
              active={pathname === "/profile"}
              onClick={close}
              label={me.name}
              fw={600}
              style={{ borderRadius: 8 }}
              description={admin ? "Administrator" : me.role_id ? me.role_name : "Your profile"}
              leftSection={
                <Avatar src={me.thumb} size={32} radius="xl" name={me.name} color="initials" />
              }
            />
            <NavLink
              label="Log out"
              leftSection={<IconLogout size={18} stroke={1.8} />}
              onClick={logout}
              style={{ borderRadius: 8 }}
            />
          </AppShell.Section>
        </AppShell.Navbar>
        {/* clip, not hidden: lets theater mode bleed to the edges without a sideways scrollbar */}
        <AppShell.Main bg={surfaces.page} style={{ overflowX: "clip" }}>
          <Box px={{ base: 16, sm: 40 }} pt={28} pb={48}>
            <Box maw={1180} mx="auto">
              <Outlet />
            </Box>
          </Box>
        </AppShell.Main>
      </AppShell>
    </LiveContext.Provider>
  );
}
