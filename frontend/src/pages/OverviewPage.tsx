import {
  Anchor,
  Avatar,
  Box,
  Button,
  Card,
  Group,
  Menu,
  Progress as ProgressBar,
  Stack,
  Text,
  TextInput,
  ThemeIcon,
  Title,
  UnstyledButton,
} from "@mantine/core";
import { useDisclosure } from "@mantine/hooks";
import {
  IconAlertTriangle,
  IconChevronDown,
  IconInbox,
  IconPin,
  IconPlus,
  IconSearch,
  IconUpload,
  IconVideoPlus,
  IconX,
} from "@tabler/icons-react";
import { useQuery } from "@tanstack/react-query";
import dayjs from "dayjs";
import { useState, type FormEvent, type ReactNode } from "react";
import { Link, useNavigate } from "react-router";
import {
  api,
  type ActivityEvent,
  type Channel,
  type FeedPage,
  type HealthCheck,
  type Overview,
  type Progress,
  type QueueState,
} from "../api";
import { AddChannelModal } from "../components/AddChannelModal";
import { AddVideoModal } from "../components/AddVideoModal";
import { ImportModal } from "../components/ImportModal";
import { useLiveProgress } from "../components/Layout";
import {
  VideoCard,
  VideoGrid,
  VideoGridSkeleton,
  tagClass,
  thumbUrl,
  timeLeft,
} from "../components/VideoCard";
import { useVideoAction } from "../components/VideoActions";
import { ago, bytes, eta } from "../format";
import { surfaces } from "../theme";
import { chipProps, chipStyle } from "../components/FilterChip";
import { useLeaving } from "./CleanupPage";

export const useFeed = (params: Record<string, string | number>) =>
  useQuery({
    queryKey: ["videos", "feed", params],
    queryFn: () =>
      api<FeedPage>(
        `/api/videos?${new URLSearchParams(Object.entries(params).map(([k, v]) => [k, String(v)]))}`,
      ),
  });

export function Section({
  title,
  sub,
  link,
  right,
  children,
}: {
  title: string;
  sub?: ReactNode;
  link?: { to: string; label: string };
  right?: ReactNode;
  children: ReactNode;
}) {
  return (
    <Stack component="section" gap={16} aria-label={title}>
      <Group justify="space-between" align="flex-end" wrap={right ? "wrap" : "nowrap"} gap="md">
        <div style={right ? { flex: "1 1 260px", minWidth: 0 } : undefined}>
          <Title order={2} fz={20} fw={700}>
            {title}
          </Title>
          {sub && (
            <Text fz={13} c="dimmed" mt={4}>
              {sub}
            </Text>
          )}
        </div>
        {link && (
          <Anchor
            component={Link}
            to={link.to}
            fw={600}
            c="coral.3"
            style={{ whiteSpace: "nowrap" }}
          >
            {link.label}
          </Anchor>
        )}
        {right}
      </Group>
      {children}
    </Stack>
  );
}

function StatusStrip({ o }: { o: Overview }) {
  const errors = o.problems.some((p) => p.level === "error");
  const ok = o.problems.length === 0;
  const tone = ok
    ? { bg: "#10201A", border: "#1E4434", head: "#6EE7B0", dot: "#3FCF8E", text: "#A7C9B8" }
    : errors
      ? { bg: "#241316", border: "#4A2228", head: "#FF9EA2", dot: "#F2545B", text: "#D6A9AC" }
      : { bg: "#231C0E", border: "#4A3A17", head: "#F7C066", dot: "#F5A524", text: "#D2C29E" };
  const item = (label: string, value: string) => (
    <Text c={tone.text} fz={14}>
      {label}{" "}
      <Text span c="dark.0" fw={600}>
        {value}
      </Text>
    </Text>
  );
  return (
    <Group
      component="section"
      aria-label="System status"
      gap="12px 28px"
      px={20}
      py={14}
      style={{ borderRadius: 14, background: tone.bg, border: `1px solid ${tone.border}` }}
    >
      <Group gap={10} fw={700} c={tone.head}>
        <Box
          w={10}
          h={10}
          style={{
            borderRadius: 99,
            background: tone.dot,
            boxShadow: `0 0 0 4px ${tone.dot}2E`,
          }}
        />
        {ok
          ? "Everything's running"
          : `${o.problems.length} thing${o.problems.length === 1 ? "" : "s"} need${o.problems.length === 1 ? "s" : ""} attention`}
      </Group>
      {item("Last channel check", ago(o.last_check))}
      {o.plex && item("Plex", o.plex === "connected" ? "connected" : "sync failing")}
      {o.ytdlp && item("yt-dlp", o.ytdlp)}
      {o.next_check && item("Next check", dayjs(o.next_check).fromNow())}
      <Anchor component={Link} to="/system" ml="auto" fw={600} c={tone.head}>
        System health
      </Anchor>
    </Group>
  );
}

function Chips({ channels }: { channels: Channel[] }) {
  const chip = (label: string, to: string, active = false) => (
    <UnstyledButton key={to} component={Link} to={to} {...chipProps} style={chipStyle(active)}>
      {label}
    </UnstyledButton>
  );
  // Most recently active first, so the channels you follow closely are at the top.
  const sorted = [...channels]
    .filter((c) => c.counts.downloaded)
    .sort((a, b) => (b.last_upload ?? "").localeCompare(a.last_upload ?? ""));
  return (
    <Group component="nav" aria-label="Browse videos" gap={8}>
      {chip("All videos", "/videos", true)}
      {chip("New today", "/videos?filter=new")}
      {chip("Continue watching", "/videos?filter=continue")}
      {chip("Not watched", "/videos?filter=unwatched")}
      {chip("Shorts", "/videos?filter=shorts")}
      {chip("Livestreams", "/videos?filter=lives")}
      {sorted.length > 0 && (
        <Menu position="bottom-start" width={280} radius="md">
          <Menu.Target>
            <UnstyledButton {...chipProps} style={chipStyle()}>
              <Avatar.Group spacing={6}>
                {sorted.slice(0, 3).map((c) => (
                  <Avatar
                    key={c.id}
                    src={c.has_avatar ? `/api/channels/${c.id}/avatar` : null}
                    name={c.name}
                    color="initials"
                    size={20}
                    alt=""
                  />
                ))}
              </Avatar.Group>
              By channel
              <IconChevronDown size={14} />
            </UnstyledButton>
          </Menu.Target>
          <Menu.Dropdown mah={360} style={{ overflowY: "auto" }}>
            {sorted.map((c) => (
              <Menu.Item
                key={c.id}
                component={Link}
                to={`/videos?channel=${c.id}`}
                leftSection={
                  <Avatar
                    src={c.has_avatar ? `/api/channels/${c.id}/avatar` : null}
                    name={c.name}
                    color="initials"
                    size={24}
                    alt=""
                  />
                }
              >
                {c.name}
              </Menu.Item>
            ))}
          </Menu.Dropdown>
        </Menu>
      )}
    </Group>
  );
}

function LeavingSoon() {
  const leaving = useLeaving();
  const action = useVideoAction();
  const items = leaving.data?.items ?? [];
  if (!items.length) return null;
  return (
    <Section
      title="Leaving soon"
      sub="Cleanup rules will delete these after their grace period. Keep one to stop that."
      link={{ to: "/cleanup", label: `All ${leaving.data?.count}` }}
    >
      <VideoGrid>
        {items.slice(0, 4).map((v) => (
          <VideoCard
            key={v.id}
            video={v}
            dim
            badge={
              <span
                className={tagClass}
                style={{ background: "#F5A524", color: "#1A1203", fontSize: 12 }}
              >
                Leaving {dayjs(v.leaving_at).fromNow()}
              </span>
            }
            meta={[
              ...(v.ignore_watching ? [] : [v.plex_views ? "Watched" : "Not watched"]),
              `${dayjs().diff(dayjs(v.published_at), "day")} days old`,
            ].join(" · ")}
            footer={
              <Button
                variant="default"
                radius="xl"
                size="sm"
                ml={48}
                style={{ alignSelf: "flex-start" }}
                leftSection={<IconPin size={14} />}
                loading={action.isPending && action.variables?.ids[0] === v.id}
                onClick={() => action.mutate({ ids: [v.id], action: "pin" })}
              >
                Keep
              </Button>
            }
          />
        ))}
      </VideoGrid>
    </Section>
  );
}

function Panel({
  title,
  link,
  children,
}: {
  title: string;
  link?: ReactNode;
  children: ReactNode;
}) {
  return (
    <Card
      component="section"
      aria-label={title}
      padding="18px 20px"
      style={{ flex: "1 1 420px", minWidth: 0 }}
      bg={surfaces.card}
    >
      <Group justify="space-between" mb={16}>
        <Title order={2} fz={18} fw={700}>
          {title}
        </Title>
        {link}
      </Group>
      <Stack gap={14}>{children}</Stack>
    </Card>
  );
}

function Downloading() {
  const live = useLiveProgress();
  const queue = useQuery({
    queryKey: ["queue"],
    queryFn: () => api<QueueState>("/api/queue"),
    refetchInterval: 30_000,
  });
  const active: Progress[] = Object.values(live).length
    ? Object.values(live)
    : (queue.data?.active ?? []);
  const q = queue.data;
  return (
    <Panel
      title="Downloading"
      link={
        <Anchor component={Link} to="/queue" fw={600} c="coral.3">
          Queue
        </Anchor>
      }
    >
      {active.length === 0 && (
        <Text c="dimmed" fz={14}>
          {q?.paused_reason ? `Paused: ${q.paused_reason}` : "Nothing downloading right now."}
        </Text>
      )}
      {active.slice(0, 3).map((p) => {
        const pct = p.total ? Math.min(100, Math.round(((p.downloaded ?? 0) / p.total) * 100)) : 0;
        return (
          <Group key={p.id} gap={14} wrap="nowrap">
            <Box
              w={96}
              style={{ flex: "none", aspectRatio: "16 / 9", borderRadius: 8, overflow: "hidden" }}
              bg={surfaces.raised}
            >
              <img
                src={thumbUrl(p.id)}
                alt=""
                style={{ width: "100%", height: "100%", objectFit: "cover" }}
              />
            </Box>
            <Stack gap={6} style={{ flex: 1, minWidth: 0 }}>
              <Group justify="space-between" wrap="nowrap" gap={10}>
                <Text fw={600} truncate>
                  {p.title ?? p.id}
                </Text>
                <Text fw={700} c="blue.3" style={{ fontVariantNumeric: "tabular-nums" }}>
                  {p.status === "finished" ? "…" : `${pct}%`}
                </Text>
              </Group>
              <ProgressBar value={pct} size={6} color="blue.5" radius="xl" />
              <Text fz={12} c="dimmed" style={{ fontVariantNumeric: "tabular-nums" }}>
                {[
                  p.channel,
                  p.speed ? `${bytes(p.speed)}/s` : null,
                  p.eta != null ? `${eta(p.eta)} left` : null,
                ]
                  .filter(Boolean)
                  .join(" · ") || p.status}
              </Text>
            </Stack>
          </Group>
        );
      })}
      {q && (q.queued_total > 0 || q.failed.length > 0) && (
        <Group gap={8} pt={12} style={{ borderTop: `1px solid ${surfaces.border}` }}>
          {q.queued_total > 0 && (
            <Pill bg="#1E2633" c="#A9C8F0">
              {q.queued_total} queued
            </Pill>
          )}
          {q.failed.length > 0 && (
            <Pill bg="#3A1D20" c="#FF9EA2" to="/queue?tab=failed">
              {q.failed.length} failed
              {q.failed[0]?.next_attempt_at &&
                ` · retry ${dayjs(q.failed[0].next_attempt_at).fromNow()}`}
            </Pill>
          )}
        </Group>
      )}
    </Panel>
  );
}

function Pill({
  bg,
  c,
  to,
  children,
}: {
  bg: string;
  c: string;
  to?: string;
  children: ReactNode;
}) {
  const style = {
    fontSize: 12,
    fontWeight: 600,
    padding: "4px 10px",
    borderRadius: 99,
    background: bg,
    color: c,
  };
  return to ? (
    <Anchor component={Link} to={to} style={style} underline="never">
      {children}
    </Anchor>
  ) : (
    <span style={style}>{children}</span>
  );
}

const levelTone: Record<HealthCheck["level"], { bg: string; fg: string }> = {
  error: { bg: "#3A1D20", fg: "#FF8A8F" },
  warning: { bg: "#33260F", fg: "#F7C066" },
  info: { bg: "#1E2633", fg: "#A9C8F0" },
};

const activityDot = (e: ActivityEvent) =>
  e.level === "error"
    ? "#F2545B"
    : e.level === "warning"
      ? "#F5A524"
      : e.kind === "download"
        ? "#3FCF8E"
        : e.kind === "cleanup"
          ? "#F5A524"
          : "#4DA3FF";

function NeedsYou({ o }: { o: Overview }) {
  const activity = useQuery({
    queryKey: ["activity", "overview"],
    queryFn: () => api<ActivityEvent[]>("/api/activity?limit=5"),
  });
  const items: {
    key: string;
    title: string;
    to: string;
    level: HealthCheck["level"];
    icon: ReactNode;
  }[] = [];
  if (o.pending_requests) {
    items.push({
      key: "requests",
      title: `${o.pending_requests} channel request${o.pending_requests === 1 ? "" : "s"} waiting`,
      to: "/requests",
      level: "error",
      icon: <IconInbox size={16} />,
    });
  }
  for (const p of o.problems) {
    items.push({
      key: p.message,
      title: p.message,
      to: p.link ?? "/system",
      level: p.level,
      icon: p.level === "error" ? <IconX size={16} /> : <IconAlertTriangle size={16} />,
    });
  }
  return (
    <Panel title="Needs you">
      {items.length === 0 && (
        <Text c="dimmed" fz={14}>
          Nothing needs you right now.
        </Text>
      )}
      {items.map((t) => (
        <UnstyledButton
          key={t.key}
          component={Link}
          to={t.to}
          p={12}
          style={{ borderRadius: 10, background: surfaces.raised, display: "flex", gap: 12 }}
        >
          <ThemeIcon size={32} radius={8} bg={levelTone[t.level].bg} c={levelTone[t.level].fg}>
            {t.icon}
          </ThemeIcon>
          <Text fw={600} fz={14} style={{ alignSelf: "center" }}>
            {t.title}
          </Text>
        </UnstyledButton>
      ))}
      <Text fz={12} fw={600} c="dimmed" tt="uppercase" pt={6} style={{ letterSpacing: "0.08em" }}>
        Latest activity
      </Text>
      {(activity.data ?? []).map((e) => (
        <Group key={e.id} gap={10} wrap="nowrap" align="baseline" fz={13}>
          <Box w={8} h={8} style={{ flex: "none", borderRadius: 99, background: activityDot(e) }} />
          <Text fz={13} c="dark.1" style={{ flex: 1 }} lineClamp={1}>
            {e.message}
          </Text>
          <Text fz={13} c="dark.3" style={{ whiteSpace: "nowrap" }}>
            {ago(e.ts)}
          </Text>
        </Group>
      ))}
      <Anchor component={Link} to="/activity" fz={13} fw={600} c="coral.3">
        All activity
      </Anchor>
    </Panel>
  );
}

function Welcome() {
  const [adding, add] = useDisclosure();
  const [importing, imp] = useDisclosure();
  return (
    <Card padding={40} bg={surfaces.card}>
      <Stack gap="md" maw={560}>
        <Title order={2}>Add your first channel</Title>
        <Text c="dimmed">
          Paste a YouTube channel link and YTarr will download its new uploads, file them for Plex
          and show them here. You can also bring over your YouTube subscriptions in one go.
        </Text>
        <Group>
          <Button leftSection={<IconPlus size={16} />} onClick={add.open}>
            Add channel
          </Button>
          <Button variant="default" leftSection={<IconUpload size={16} />} onClick={imp.open}>
            Import subscriptions
          </Button>
        </Group>
      </Stack>
      <AddChannelModal opened={adding} onClose={add.close} />
      <ImportModal opened={importing} onClose={imp.close} />
    </Card>
  );
}

export function OverviewPage() {
  const navigate = useNavigate();
  const [q, setQ] = useState("");
  const [adding, add] = useDisclosure();
  const [addingVideo, addVideo] = useDisclosure();
  const overview = useQuery({
    queryKey: ["overview"],
    queryFn: () => api<Overview>("/api/overview"),
    refetchInterval: 60_000,
  });
  const channels = useQuery({
    queryKey: ["channels"],
    queryFn: () => api<Channel[]>("/api/channels"),
  });
  const cont = useFeed({ filter: "continue", limit: 4 });
  const recent = useFeed({ limit: 12 });
  const o = overview.data;

  const search = (e: FormEvent) => {
    e.preventDefault();
    if (q.trim()) navigate(`/videos?q=${encodeURIComponent(q.trim())}`);
  };

  const summary = o
    ? [
        `${o.new_this_week} new video${o.new_this_week === 1 ? "" : "s"} this week`,
        o.leaving_this_week ? `${o.leaving_this_week} leaving in the next 7 days` : null,
      ]
        .filter(Boolean)
        .join(", ")
    : "";

  return (
    <Stack gap={32}>
      <Group justify="space-between" align="flex-end" gap={16}>
        <div>
          <Title order={1}>Overview</Title>
          <Text c="dimmed" mt={6}>
            {dayjs().format("dddd, D MMMM")}
            {summary && ` · ${summary}`}
          </Text>
        </div>
        <Group gap={10} w={{ base: "100%", xs: "auto" }}>
          <Box component="form" onSubmit={search} role="search" w={{ base: "100%", xs: "auto" }}>
            <TextInput
              aria-label="Search channels and videos"
              placeholder="Search videos and channels"
              leftSection={<IconSearch size={16} />}
              value={q}
              onChange={(e) => setQ(e.currentTarget.value)}
              w={{ base: "100%", xs: 280 }}
              size="md"
            />
          </Box>
          <Button
            size="md"
            variant="default"
            leftSection={<IconVideoPlus size={16} />}
            onClick={addVideo.open}
          >
            Add video
          </Button>
          <Button size="md" leftSection={<IconPlus size={16} stroke={2.4} />} onClick={add.open}>
            Add channel
          </Button>
        </Group>
      </Group>
      <AddChannelModal opened={adding} onClose={add.close} />
      <AddVideoModal opened={addingVideo} onClose={addVideo.close} />

      {o && <StatusStrip o={o} />}

      {o && o.channels === 0 ? (
        <Welcome />
      ) : (
        <>
          <Chips channels={channels.data ?? []} />

          {!!cont.data?.items.length && (
            <Section
              title="Continue watching"
              link={{ to: "/videos?filter=continue", label: "See all" }}
            >
              <VideoGrid>
                {cont.data.items.map((v) => (
                  <VideoCard key={v.id} video={v} meta={timeLeft(v)} />
                ))}
              </VideoGrid>
            </Section>
          )}

          <Section title="New from your channels" link={{ to: "/videos", label: "See all" }}>
            {recent.isPending ? (
              <VideoGridSkeleton />
            ) : recent.data?.items.length ? (
              <VideoGrid>
                {recent.data.items.map((v) => (
                  <VideoCard key={v.id} video={v} />
                ))}
              </VideoGrid>
            ) : (
              <Text c="dimmed">
                Nothing downloaded yet. New uploads appear here as soon as they finish downloading.
              </Text>
            )}
          </Section>

          <LeavingSoon />
        </>
      )}

      <Group gap={24} align="flex-start">
        <Downloading />
        {o && <NeedsYou o={o} />}
      </Group>
    </Stack>
  );
}
