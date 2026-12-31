import {
  ActionIcon,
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
  Tooltip,
} from "@mantine/core";
import { useDisclosure, useLocalStorage, useMediaQuery } from "@mantine/hooks";
import {
  IconActivity,
  IconBell,
  IconChartBar,
  IconChevronRight,
  IconDownload,
  IconInbox,
  IconSparkles,
  IconUsers,
  IconHeartbeat,
  IconShieldCheck,
  IconHome,
  IconHourglass,
  IconLayoutGrid,
  IconPin,
  IconPinnedOff,
  IconPlayerPlay,
  IconLogout,
  IconDeviceTv,
  IconSettings,
  IconVideo,
} from "@tabler/icons-react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, useContext, useEffect, useRef, useState } from "react";
import { NavLink as RouterLink, Outlet, useLocation } from "react-router";
import { api, post, type Progress, type QueueState } from "../api";
import { can, useMe } from "../auth";
import { useLiveEvents } from "../events";
import { useLeaving } from "../pages/CleanupPage";
import { useHealth } from "../pages/SystemPage";
import { surfaces } from "../theme";
import classes from "./Layout.module.css";

const SIDEBAR_WIDTH = 232;

const LiveContext = createContext<Record<string, Progress>>({});
export const useLiveProgress = () => useContext(LiveContext);

/**
 * On the watch page the sidebar slides off to the left unless it's pinned. While hidden, it
 * can be peeked at: it slides back over the page until the pointer or focus leaves it.
 */
function useWatchSidebar(watching: boolean) {
  const [pinned, setPinned] = useLocalStorage({
    key: "ytarr-sidebar-pinned",
    defaultValue: false,
    getInitialValueInEffect: false, // no flash of the wrong layout on load
  });
  const [peeking, setPeeking] = useState(false);
  const collapsed = watching && !pinned;

  useEffect(() => {
    if (!collapsed) {
      setPeeking(false);
      return;
    }
    if (!peeking) return;
    const hide = () => setPeeking(false);
    const outside = (e: PointerEvent) => e.clientX > SIDEBAR_WIDTH;
    const onMove = (e: PointerEvent) => e.pointerType === "mouse" && outside(e) && hide();
    const onDown = (e: PointerEvent) => outside(e) && hide();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && hide();
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerdown", onDown);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerdown", onDown);
      window.removeEventListener("keydown", onKey);
    };
  }, [collapsed, peeking]);

  const togglePin = () => {
    // Unpinning leaves it open under the pointer; it slides away once the pointer moves off.
    setPeeking(pinned);
    setPinned(!pinned);
  };
  return { pinned, togglePin, collapsed, peeking: collapsed && peeking, setPeeking };
}

export function Layout() {
  const [opened, { toggle, close: closeMenu }] = useDisclosure();
  const mobile = useMediaQuery("(max-width: 48em)") ?? false;
  const progress = useLiveEvents();
  const { pathname } = useLocation();
  const watching = !mobile && pathname.startsWith("/watch/");
  const sidebar = useWatchSidebar(watching);
  const navRef = useRef<HTMLDivElement>(null);
  const close = () => {
    closeMenu();
    sidebar.setPeeking(false);
  };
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
        navbar={{
          width: SIDEBAR_WIDTH,
          breakpoint: "sm",
          collapsed: { mobile: !opened, desktop: sidebar.collapsed },
        }}
        padding={0}
      >
        <AppShell.Header bg={surfaces.sidebar} style={{ borderColor: surfaces.border }}>
          <Group h="100%" px="md" gap="sm">
            <Burger opened={opened} onClick={toggle} hiddenFrom="sm" size="sm" aria-label="Menu" />
            {brand}
          </Group>
        </AppShell.Header>
        {sidebar.collapsed && !sidebar.peeking && (
          <div className={classes.edge} onMouseEnter={() => sidebar.setPeeking(true)}>
            <button
              type="button"
              className={classes.handle}
              aria-label="Show sidebar"
              onClick={() => {
                sidebar.setPeeking(true);
                // After the render that makes the sidebar focusable again.
                requestAnimationFrame(() => navRef.current?.querySelector("a")?.focus());
              }}
            >
              <IconChevronRight size={14} />
            </button>
          </div>
        )}
        <AppShell.Navbar
          ref={navRef}
          px={14}
          py={20}
          bg={surfaces.sidebar}
          inert={sidebar.collapsed && !sidebar.peeking}
          onBlur={(e) => {
            const to = e.relatedTarget;
            if (to && !e.currentTarget.contains(to)) sidebar.setPeeking(false);
          }}
          style={{
            borderColor: surfaces.border,
            // Slides back over the page, which keeps its full width.
            ...(sidebar.peeking && {
              transform: "none",
              boxShadow: "var(--mantine-shadow-xl)",
            }),
          }}
        >
          <AppShell.Section visibleFrom="sm" px={8} pb={18}>
            <Group justify="space-between" wrap="nowrap">
              {brand}
              {watching && (
                <Tooltip label={sidebar.pinned ? "Hide while watching" : "Keep open while watching"}>
                  <ActionIcon
                    variant="subtle"
                    color="gray"
                    aria-label="Pin sidebar"
                    aria-pressed={sidebar.pinned}
                    onClick={sidebar.togglePin}
                  >
                    {sidebar.pinned ? <IconPinnedOff size={18} /> : <IconPin size={18} />}
                  </ActionIcon>
                </Tooltip>
              )}
            </Group>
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
