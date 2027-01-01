import {
  ActionIcon,
  Affix,
  Alert,
  Anchor,
  Badge,
  Button,
  Center,
  Checkbox,
  Group,
  Loader,
  Menu,
  Modal,
  Pagination,
  Paper,
  Progress as ProgressBar,
  Stack,
  Table,
  Text,
  TextInput,
  Title,
  Tooltip,
  useMatches,
} from "@mantine/core";
import { useDebouncedValue, useDisclosure } from "@mantine/hooks";
import { notifications } from "@mantine/notifications";
import {
  IconBrandYoutube,
  IconDots,
  IconDownload,
  IconEye,
  IconEyeOff,
  IconHistory,
  IconInbox,
  IconPlaylist,
  IconPin,
  IconPinned,
  IconPinnedOff,
  IconPlayerPause,
  IconPlus,
  IconPlayerPlay,
  IconRefresh,
  IconReload,
  IconSearch,
  IconSettings,
  IconTrash,
} from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import dayjs from "dayjs";
import { Suspense, lazy, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import {
  api,
  del,
  patch,
  post,
  type Channel,
  type ChannelRequest,
  type Video,
  type VideoAction,
} from "../api";
import { useRequest } from "../components/RequestChannelModal";
import { ChannelAvatar } from "../components/ChannelAvatar";
import { useCan } from "../auth";
import { ChannelSettingsModal } from "../components/ChannelSettingsModal";
import { ACTION_LABEL, canDo, ConfirmDelete, useVideoAction } from "../components/VideoActions";
import { useLiveProgress } from "../components/Layout";
import { ago, bytes, duration, statusColor } from "../format";
import { VideoCard, VideoGrid } from "../components/VideoCard";
import cardClasses from "../components/VideoCard.module.css";
import { FilterChip } from "../components/FilterChip";
import { Section, useFeed } from "./OverviewPage";

const ChannelStats = lazy(() =>
  import("../components/ChannelStats").then((m) => ({ default: m.ChannelStats })),
);

const PAGE = 50;
/** Statuses that are routine, shown as plain text so the table isn't a wall of badges. */
const QUIET = new Set<Video["status"]>(["skipped", "ignored", "deleted", "discovered"]);
const STATUS_LABEL: Record<Video["status"], string> = {
  discovered: "Found",
  skipped: "Skipped",
  queued: "Queued",
  downloading: "Downloading",
  downloaded: "Downloaded",
  failed: "Failed",
  deleted: "Deleted",
  ignored: "Ignored",
};
const FILTERS = [
  { value: "", label: "All" },
  { value: "downloaded", label: "Downloaded" },
  { value: "queued", label: "Queued" },
  { value: "failed", label: "Failed" },
  { value: "skipped", label: "Skipped" },
  { value: "ignored", label: "Ignored" },
  { value: "deleted", label: "Deleted" },
];

function VideoRow({
  v,
  selected,
  onSelect,
  admin,
}: {
  v: Video;
  selected: boolean;
  onSelect: (on: boolean) => void;
  admin: boolean;
}) {
  const live = useLiveProgress()[v.id];
  const act = useVideoAction();
  const [confirm, { open: openConfirm, close: closeConfirm }] = useDisclosure(false);
  const run = (action: VideoAction) => act.mutate({ ids: [v.id], action });
  const pct = live?.total ? Math.round(((live.downloaded ?? 0) / live.total) * 100) : null;

  return (
    <Table.Tr bg={selected ? "var(--mantine-color-dark-6)" : undefined}>
      {admin && (
        <Table.Td w={36}>
          <Checkbox
            aria-label="Select video"
            checked={selected}
            onChange={(e) => onSelect(e.currentTarget.checked)}
          />
        </Table.Td>
      )}
      <Table.Td>
        <Group gap={6} wrap="nowrap">
          {v.status === "downloaded" ? (
            <Anchor
              component={Link}
              to={`/watch/${v.id}`}
              size="sm"
              c="bright"
              lineClamp={1}
              title={v.title}
            >
              {v.title || v.id}
            </Anchor>
          ) : (
            <Text
              size="sm"
              lineClamp={1}
              title={v.title}
              c={QUIET.has(v.status) ? "dimmed" : undefined}
            >
              {v.title || v.id}
            </Text>
          )}
          {v.kind !== "video" && (
            <Badge size="xs" variant="outline" color="gray" style={{ flexShrink: 0 }}>
              {v.kind}
            </Badge>
          )}
        </Group>
        {v.error && ["failed", "queued", "downloaded"].includes(v.status) && (
          <Text size="xs" c={v.status === "failed" ? "red" : "dimmed"} lineClamp={1}>
            {v.error}
          </Text>
        )}
      </Table.Td>
      <Table.Td style={{ whiteSpace: "nowrap" }}>
        {v.published_at ? (
          <Tooltip
            label={
              dayjs(v.published_at).format("D MMMM YYYY") +
              (v.published_exact ? "" : " (approximate until downloaded)")
            }
          >
            <Text size="sm" c="dimmed">
              {v.published_exact ? "" : "about "}
              {dayjs(v.published_at).fromNow()}
            </Text>
          </Tooltip>
        ) : (
          <Text size="sm" c="dimmed">
            —
          </Text>
        )}
      </Table.Td>
      <Table.Td style={{ whiteSpace: "nowrap" }}>
        <Text size="sm">{duration(v.duration)}</Text>
      </Table.Td>
      <Table.Td miw={140}>
        {v.status === "downloading" && pct !== null ? (
          <ProgressBar value={pct} animated size="lg" />
        ) : (
          <>
            {QUIET.has(v.status) ? (
              <Text size="sm" c="dimmed" span>
                {STATUS_LABEL[v.status]}
              </Text>
            ) : (
              <Badge color={statusColor[v.status]} variant="light" tt="none">
                {STATUS_LABEL[v.status]}
              </Badge>
            )}
            {v.pinned && (
              <Tooltip label="Kept: cleanup rules never remove it">
                <IconPinned
                  size={14}
                  style={{ marginLeft: 6, verticalAlign: "middle" }}
                  color="var(--mantine-color-yellow-5)"
                />
              </Tooltip>
            )}
            {v.plex_views !== null && v.status === "downloaded" && (
              <Tooltip
                label={
                  v.plex_views
                    ? `Watched in Plex${v.plex_views > 1 ? ` ${v.plex_views} times` : ""}` +
                      (v.plex_last_viewed_at
                        ? `, last ${dayjs(v.plex_last_viewed_at).fromNow()}`
                        : "")
                    : "In Plex, not watched yet"
                }
              >
                {v.plex_views ? (
                  <IconEye
                    size={14}
                    style={{ marginLeft: 6, verticalAlign: "middle" }}
                    color="var(--mantine-color-teal-5)"
                  />
                ) : (
                  <IconEyeOff
                    size={14}
                    style={{ marginLeft: 6, verticalAlign: "middle" }}
                    color="var(--mantine-color-dimmed)"
                  />
                )}
              </Tooltip>
            )}
            {v.leaving_at && (
              <Tooltip label={`Files deleted ${dayjs(v.leaving_at).format("YYYY-MM-DD HH:mm")}`}>
                <Text size="xs" c="yellow">
                  Leaving {dayjs(v.leaving_at).fromNow()}
                </Text>
              </Tooltip>
            )}
            {v.skip_reason && (
              <Text size="xs" c="dimmed">
                {v.skip_reason}
              </Text>
            )}
            {v.status === "deleted" && v.removed_reason?.startsWith("rule:") && (
              <Text size="xs" c="dimmed">
                cleanup {v.removed_reason}
              </Text>
            )}
          </>
        )}
      </Table.Td>
      <Table.Td style={{ whiteSpace: "nowrap" }}>
        <Text size="sm" c="dimmed">
          {v.size_bytes ? `${bytes(v.size_bytes)}${v.height ? ` · ${v.height}p` : ""}` : ""}
        </Text>
      </Table.Td>
      <Table.Td>
        {admin ? (
          <Menu position="bottom-end" withinPortal>
            <Menu.Target>
              <ActionIcon
                variant="subtle"
                color="gray"
                aria-label="Actions"
                loading={act.isPending}
              >
                <IconDots size={16} />
              </ActionIcon>
            </Menu.Target>
            <Menu.Dropdown>
              {v.status === "downloaded" ? (
                <>
                  <Menu.Item
                    leftSection={<IconReload size={14} />}
                    onClick={() => run("redownload")}
                  >
                    Re-download
                  </Menu.Item>
                  <Menu.Item
                    leftSection={v.pinned ? <IconPinnedOff size={14} /> : <IconPin size={14} />}
                    onClick={() => run(v.pinned ? "unpin" : "pin")}
                  >
                    {v.pinned ? "Stop keeping" : "Keep (never clean up)"}
                  </Menu.Item>
                  <Menu.Item
                    leftSection={<IconTrash size={14} />}
                    color="red"
                    onClick={openConfirm}
                  >
                    Delete file
                  </Menu.Item>
                </>
              ) : (
                <Menu.Item
                  leftSection={<IconDownload size={14} />}
                  disabled={!canDo(v, "download")}
                  onClick={() => run("download")}
                >
                  {v.status === "failed" ? "Retry now" : "Download now"}
                </Menu.Item>
              )}
              <Menu.Item
                leftSection={<IconEyeOff size={14} />}
                disabled={!canDo(v, "ignore")}
                onClick={() => run("ignore")}
              >
                Ignore
              </Menu.Item>
              <Menu.Divider />
              <Menu.Item
                leftSection={<IconBrandYoutube size={14} />}
                component="a"
                href={`https://www.youtube.com/watch?v=${v.id}`}
                target="_blank"
                rel="noreferrer"
              >
                Open on YouTube
              </Menu.Item>
            </Menu.Dropdown>
          </Menu>
        ) : (
          <ActionIcon
            variant="subtle"
            color="gray"
            aria-label="Open on YouTube"
            component="a"
            href={`https://www.youtube.com/watch?v=${v.id}`}
            target="_blank"
            rel="noreferrer"
          >
            <IconBrandYoutube size={16} />
          </ActionIcon>
        )}
        <ConfirmDelete
          count={1}
          size={v.size_bytes}
          opened={confirm}
          onClose={closeConfirm}
          onConfirm={() => run("delete")}
        />
      </Table.Td>
    </Table.Tr>
  );
}

function BulkBar({ selected, onClear }: { selected: Video[]; onClear: () => void }) {
  const act = useVideoAction();
  const [confirm, { open, close }] = useDisclosure(false);
  const run = (action: VideoAction) =>
    act.mutate(
      { ids: selected.filter((v) => canDo(v, action)).map((v) => v.id), action },
      { onSuccess: onClear },
    );
  const n = (a: VideoAction) => selected.filter((v) => canDo(v, a)).length;
  const deletable = selected.filter((v) => canDo(v, "delete"));
  if (selected.length === 0) return null;
  return (
    <Affix position={{ bottom: 20, left: "50%" }} style={{ transform: "translateX(-50%)" }}>
      <Paper shadow="lg" p="sm" withBorder radius="md">
        <Group gap="xs">
          <Text size="sm" fw={500} px="xs">
            {selected.length} selected
          </Text>
          {(["download", "redownload", "pin", "ignore"] as VideoAction[]).map((a) => (
            <Button
              key={a}
              size="xs"
              variant="light"
              disabled={n(a) === 0}
              loading={act.isPending && act.variables?.action === a}
              onClick={() => run(a)}
            >
              {ACTION_LABEL[a]} ({n(a)})
            </Button>
          ))}
          <Button
            size="xs"
            variant="light"
            color="red"
            disabled={deletable.length === 0}
            onClick={open}
          >
            Delete files ({deletable.length})
          </Button>
          <Button size="xs" variant="subtle" color="gray" onClick={onClear}>
            Clear
          </Button>
        </Group>
      </Paper>
      <ConfirmDelete
        count={deletable.length}
        size={deletable.reduce((t, v) => t + v.size_bytes, 0)}
        opened={confirm}
        onClose={close}
        onConfirm={() => run("delete")}
      />
    </Affix>
  );
}

function overridesSummary(c: Channel): string[] {
  const out: string[] = [];
  if (c.max_height) out.push(`${c.max_height}p`);
  if (c.container) out.push(c.container);
  if (c.include_shorts !== null) out.push(c.include_shorts ? "shorts on" : "shorts off");
  if (c.include_lives !== null) out.push(c.include_lives ? "lives on" : "lives off");
  if (c.title_include || c.title_exclude) out.push("title filter");
  if (c.min_minutes !== null || c.max_minutes !== null) out.push("length filter");
  if (c.member) out.push("member");
  if (c.ignore_watching) out.push("watching ignored");
  if (c.sponsorblock) out.push(`SponsorBlock ${c.sponsorblock}`);
  return out;
}

function DeleteChannel({ channel, onDone }: { channel: Channel; onDone: () => void }) {
  const [opened, { open, close }] = useDisclosure(false);
  const [withFiles, setWithFiles] = useState(false);
  const qc = useQueryClient();
  const remove = useMutation({
    mutationFn: () =>
      del<{ freed_bytes: number }>(`/api/channels/${channel.id}?delete_files=${withFiles}`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["channels"] });
      onDone();
    },
  });
  return (
    <>
      <Button variant="default" color="red" leftSection={<IconTrash size={16} />} onClick={open}>
        Remove
      </Button>
      <Modal opened={opened} onClose={close} title={`Remove ${channel.name}?`}>
        <Stack>
          <Text size="sm">
            YTarr stops checking this {channel.kind === "playlist" ? "playlist" : "channel"} and
            forgets its video list.
          </Text>
          <Checkbox
            label={`Also delete the ${bytes(channel.size_bytes)} of downloaded files`}
            checked={withFiles}
            onChange={(e) => setWithFiles(e.currentTarget.checked)}
            color="red"
          />
          {remove.error && <Alert color="red">{(remove.error as Error).message}</Alert>}
          <Group justify="flex-end">
            <Button variant="default" onClick={close}>
              Cancel
            </Button>
            <Button color="red" loading={remove.isPending} onClick={() => remove.mutate()}>
              Remove {channel.kind === "playlist" ? "playlist" : "channel"}
            </Button>
          </Group>
        </Stack>
      </Modal>
    </>
  );
}

const SKIP_LABEL: Record<string, string> = {
  "before subscription": "From before you subscribed",
  short: "Shorts are turned off",
  livestream: "Livestreams are turned off",
  "title filter": "Left out by a title filter",
  "members only": "For channel members only",
  "too short": "Shorter than the length filter",
  "too long": "Longer than the length filter",
};

const MISSING_BADGE: Partial<Record<Video["status"], string>> = {
  queued: "In queue",
  downloading: "Downloading",
  failed: "Failed",
  deleted: "Deleted",
  ignored: "Ignored",
};

const watchUrl = (id: string) => `https://www.youtube.com/watch?v=${id}`;

/** Videos on the channel that aren't on the server, each with a button to fetch it. */
function NotDownloaded({
  channel: c,
  manage,
  acts,
}: {
  channel: Channel;
  /** May list the whole channel. */
  manage: boolean;
  /** May download videos. */
  acts: boolean;
}) {
  const qc = useQueryClient();
  const [search, setSearch] = useState("");
  const [q] = useDebouncedValue(search.trim(), 300);
  const page = useMatches({ base: 4, sm: 8 });
  const [more, setMore] = useState(0);
  const shown = page + more;
  const action = useVideoAction();
  // Without download rights, each video can be requested instead.
  const request = useRequest();
  const mine = useQuery({
    queryKey: ["requests", "list"],
    queryFn: () => api<ChannelRequest[]>("/api/requests"),
    enabled: !acts,
  });
  const asked = new Set((mine.data ?? []).map((r) => r.video_id).filter(Boolean));
  const missing = useQuery({
    queryKey: ["videos", c.id, "missing", q, shown],
    queryFn: () => {
      const params = new URLSearchParams({ missing: "true", limit: String(shown) });
      if (q) params.set("q", q);
      return api<{ total: number; items: Video[] }>(`/api/channels/${c.id}/videos?${params}`);
    },
    placeholderData: (prev) => prev,
    refetchInterval: c.listing_all ? 4000 : false,
  });
  const listAll = useMutation({
    mutationFn: () => post(`/api/channels/${c.id}/list-all`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["channels", c.id] });
      notifications.show({
        color: "blue",
        message: "Looking up every video on the channel. Big channels can take a few minutes.",
      });
    },
    onError: (e) => notifications.show({ color: "red", message: (e as Error).message }),
  });

  const total = missing.data?.total ?? 0;
  const items = missing.data?.items ?? [];
  if (missing.isPending || (!total && !q && c.listed_all_at && !manage)) return null;

  const playlist = c.kind === "playlist";
  const listed = c.listing_all
    ? "Looking up older videos on YouTube…"
    : c.listed_all_at
      ? `Every video ${playlist ? "in the playlist" : "on the channel"}, checked ${ago(c.listed_all_at)}.`
      : c.followed
        ? "Only the channel's newest uploads are listed so far."
        : "Look up the channel's videos to pick more to download.";
  return (
    <Section
      title="Not downloaded yet"
      sub={
        <>
          {total ? `${total.toLocaleString()} on YouTube but not on your server. ` : ""}
          {listed}
        </>
      }
      right={
        manage &&
        !playlist && (
          <Button
            variant="default"
            leftSection={<IconHistory size={16} />}
            loading={listAll.isPending || c.listing_all}
            disabled={c.terminated}
            onClick={() => listAll.mutate()}
            style={{ flex: "none" }}
          >
            {c.listed_all_at ? "Check for more" : "Find older videos"}
          </Button>
        )
      }
    >
      {(total > page || q) && (
        <TextInput
          placeholder="Search videos you don't have"
          leftSection={<IconSearch size={16} />}
          value={search}
          onChange={(e) => {
            setSearch(e.currentTarget.value);
            setMore(0);
          }}
          w={{ base: "100%", xs: 300 }}
        />
      )}
      {items.length ? (
        <VideoGrid>
          {items.map((v) => {
            const busy = v.status === "queued" || v.status === "downloading";
            const pending = action.isPending && action.variables?.ids.includes(v.id);
            const badge = MISSING_BADGE[v.status];
            return (
              <VideoCard
                key={v.id}
                video={v}
                href={`https://www.youtube.com/watch?v=${v.id}`}
                dim
                badge={badge ? <span className={cardClasses.topLeft}>{badge}</span> : undefined}
                meta={[
                  ago(v.published_at),
                  v.status === "skipped" && v.skip_reason ? SKIP_LABEL[v.skip_reason] : null,
                ]
                  .filter(Boolean)
                  .join(" · ")}
                footer={
                  !acts ? (
                    <Button
                      variant={asked.has(v.id) || busy ? "default" : "light"}
                      size="xs"
                      leftSection={<IconInbox size={14} />}
                      disabled={asked.has(v.id) || busy}
                      loading={request.isPending && request.variables?.video === watchUrl(v.id)}
                      onClick={() =>
                        request.mutate(
                          { video: watchUrl(v.id) },
                          {
                            onError: (e) =>
                              notifications.show({ color: "red", message: (e as Error).message }),
                          },
                        )
                      }
                    >
                      {busy ? "In the queue" : asked.has(v.id) ? "Requested" : "Request"}
                    </Button>
                  ) : (
                    <Button
                      variant={busy ? "default" : "light"}
                      color="coral"
                      size="xs"
                      leftSection={<IconDownload size={14} />}
                      disabled={busy || v.status === "downloading"}
                      loading={pending}
                      onClick={() => action.mutate({ ids: [v.id], action: "download" })}
                    >
                      {busy
                        ? v.status === "queued"
                          ? "In the queue"
                          : "Downloading…"
                        : "Download"}
                    </Button>
                  )
                }
              />
            );
          })}
        </VideoGrid>
      ) : (
        <Text c="dimmed" size="sm">
          {q
            ? "No titles match."
            : c.listing_all
              ? "Nothing yet. This fills in as YTarr finds videos."
              : c.listed_all_at
                ? `You have every video ${playlist ? "in the playlist" : "on the channel"}.`
                : "You have everything YTarr has found. Use Find older videos to look further back."}
        </Text>
      )}
      {total > items.length && (
        <Button
          variant="subtle"
          color="gray"
          mx="auto"
          onClick={() => setMore((n) => n + page * 2)}
        >
          Show more ({(total - items.length).toLocaleString()} left)
        </Button>
      )}
    </Section>
  );
}

export function ChannelPage() {
  const manage = useCan("channels"); // the channel's own buttons and settings
  const admin = useCan("videos"); // per-video actions and bulk selection
  const { id = "" } = useParams();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [status, setStatus] = useState("");
  const [search, setSearch] = useState("");
  const [q] = useDebouncedValue(search.trim(), 300);
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<Record<string, Video>>({});
  const [settingsOpen, settings] = useDisclosure(false);

  const channel = useQuery({
    queryKey: ["channels", id],
    queryFn: () => api<Channel>(`/api/channels/${id}`),
    refetchInterval: (query) => (query.state.data?.listing_all ? 4000 : false),
  });
  const videos = useQuery({
    queryKey: ["videos", id, status, q, page],
    queryFn: () => {
      const params = new URLSearchParams({
        limit: String(PAGE),
        offset: String((page - 1) * PAGE),
      });
      if (status) params.set("status", status);
      else params.set("hide_skipped", "true");
      if (q) params.set("q", q);
      return api<{ total: number; items: Video[] }>(`/api/channels/${id}/videos?${params}`);
    },
    placeholderData: (prev) => prev,
  });
  const library = useFeed({ channel_id: id, limit: 4 });
  const togglePause = useMutation({
    mutationFn: (paused: boolean) => patch<Channel>(`/api/channels/${id}`, { paused }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["channels"] }),
  });
  const follow = useMutation({
    mutationFn: () => patch<Channel>(`/api/channels/${id}`, { followed: true }),
    onSuccess: (ch) => {
      qc.invalidateQueries({ queryKey: ["channels"] });
      notifications.show({
        color: "teal",
        title: `Following ${ch.name}`,
        message: "New uploads will download from now on.",
      });
    },
    onError: (e) => notifications.show({ color: "red", message: (e as Error).message }),
  });
  const sync = useMutation({
    mutationFn: () => post(`/api/channels/${id}/sync`),
    onSuccess: () =>
      notifications.show({
        message: `Checking the ${channel.data?.kind ?? "channel"} for new videos…`,
        color: "blue",
      }),
    onError: (e) => notifications.show({ color: "red", message: (e as Error).message }),
  });

  if (channel.isPending) {
    return (
      <Center p="xl">
        <Loader />
      </Center>
    );
  }
  if (!channel.data) return <Alert color="red">Channel not found.</Alert>;
  const c = channel.data;
  const items = videos.data?.items ?? [];
  const selectedList = Object.values(selected);
  const allOnPage = items.length > 0 && items.every((v) => selected[v.id]);
  const toggleAll = (on: boolean) =>
    setSelected((cur) => {
      const next = { ...cur };
      for (const v of items) {
        if (on) next[v.id] = v;
        else delete next[v.id];
      }
      return next;
    });
  const overrides = overridesSummary(c);

  return (
    <Stack pb={selectedList.length ? 80 : 0}>
      <Group justify="space-between" align="flex-start">
        <Group>
          <ChannelAvatar channel={c} size={72} radius={72} />
          <div>
            <Title order={2}>{c.name}</Title>
            <Group gap="xs">
              {c.kind === "playlist" ? (
                <>
                  <Badge
                    size="sm"
                    variant="light"
                    color="grape"
                    leftSection={<IconPlaylist size={12} />}
                  >
                    Playlist
                  </Badge>
                  <Anchor
                    size="sm"
                    href={`https://www.youtube.com/playlist?list=${c.id}`}
                    target="_blank"
                    rel="noreferrer"
                  >
                    {c.owner_name ? `by ${c.owner_name}` : "on YouTube"}
                  </Anchor>
                </>
              ) : (
                <Anchor
                  size="sm"
                  href={`https://www.youtube.com/channel/${c.id}`}
                  target="_blank"
                  rel="noreferrer"
                >
                  {c.handle ?? c.id}
                </Anchor>
              )}
              <Text size="sm" c="dimmed">
                · {c.counts.downloaded ?? 0} downloaded · {bytes(c.size_bytes)} ·{" "}
                {c.followed ? `checked ${ago(c.last_rss_at ?? c.last_sync_at)}` : "not followed"}
              </Text>
            </Group>
            {overrides.length > 0 && (
              <Group gap={4} mt={4}>
                {overrides.map((o) => (
                  <Badge key={o} size="xs" variant="outline" color="gray">
                    {o}
                  </Badge>
                ))}
              </Group>
            )}
          </div>
        </Group>
        {manage && (
          <Group>
            {c.followed ? (
              <>
                <Button
                  variant="default"
                  leftSection={<IconRefresh size={16} />}
                  loading={sync.isPending}
                  onClick={() => sync.mutate()}
                >
                  Check now
                </Button>
                <Button
                  variant="default"
                  leftSection={
                    c.paused ? <IconPlayerPlay size={16} /> : <IconPlayerPause size={16} />
                  }
                  onClick={() => togglePause.mutate(!c.paused)}
                >
                  {c.paused ? "Resume" : "Pause"}
                </Button>
              </>
            ) : (
              <Button
                leftSection={<IconPlus size={16} />}
                loading={follow.isPending}
                onClick={() => follow.mutate()}
              >
                Follow
              </Button>
            )}
            <Button
              variant="default"
              leftSection={<IconSettings size={16} />}
              onClick={settings.open}
            >
              Settings
            </Button>
            <DeleteChannel channel={c} onDone={() => navigate("/channels")} />
          </Group>
        )}
      </Group>
      {c.sync_error && (
        <Alert color={c.terminated ? "red" : "orange"} title="Last sync failed">
          {c.sync_error}
        </Alert>
      )}
      {!c.followed && (
        <Alert color="grape" variant="light">
          You added this channel for single videos, so YTarr isn't checking it for new uploads.
          {manage && " Follow it to download new uploads as they come out."}
        </Alert>
      )}
      {c.paused && !c.terminated && (
        <Alert color="gray">
          Paused: YTarr isn't checking this {c.kind} or downloading its queued videos.
        </Alert>
      )}
      {!!library.data?.total && (
        <Section
          title="In your library"
          sub="Downloaded videos, newest first. Click one to watch it here."
          link={
            library.data.total > 4
              ? { to: `/videos?channel=${c.id}`, label: `See all ${library.data.total}` }
              : undefined
          }
        >
          <VideoGrid>
            {library.data.items.map((v) => (
              <VideoCard key={v.id} video={v} />
            ))}
          </VideoGrid>
        </Section>
      )}
      {(c.initial_sync_done || !c.followed) && (
        <NotDownloaded channel={c} manage={manage} acts={admin} />
      )}
      <Suspense fallback={null}>
        <ChannelStats id={c.id} />
      </Suspense>
      <Title order={2} fz={20} fw={700} mt="sm">
        All known videos
      </Title>
      <Group justify="space-between">
        <Group gap={8}>
          {FILTERS.map((f) => {
            const n = f.value ? c.counts[f.value as Video["status"]] : undefined;
            if (f.value && !n) return null;
            return (
              <FilterChip
                key={f.value}
                active={status === f.value}
                count={n}
                onClick={() => {
                  setStatus(f.value);
                  setPage(1);
                }}
              >
                {f.label}
              </FilterChip>
            );
          })}
        </Group>
        <TextInput
          placeholder="Search titles"
          leftSection={<IconSearch size={16} />}
          value={search}
          onChange={(e) => {
            setSearch(e.currentTarget.value);
            setPage(1);
          }}
          w={240}
        />
      </Group>
      <Table.ScrollContainer minWidth={800}>
        <Table highlightOnHover verticalSpacing="xs">
          <Table.Thead>
            <Table.Tr>
              {admin && (
                <Table.Th w={36}>
                  <Checkbox
                    aria-label="Select all on this page"
                    checked={allOnPage}
                    indeterminate={!allOnPage && items.some((v) => selected[v.id])}
                    onChange={(e) => toggleAll(e.currentTarget.checked)}
                  />
                </Table.Th>
              )}
              <Table.Th>Title</Table.Th>
              <Table.Th>Uploaded</Table.Th>
              <Table.Th>Length</Table.Th>
              <Table.Th>Status</Table.Th>
              <Table.Th>Size</Table.Th>
              <Table.Th />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {items.map((v) => (
              <VideoRow
                key={v.id}
                v={v}
                admin={admin}
                selected={!!selected[v.id]}
                onSelect={(on) =>
                  setSelected((cur) => {
                    const next = { ...cur };
                    if (on) next[v.id] = v;
                    else delete next[v.id];
                    return next;
                  })
                }
              />
            ))}
          </Table.Tbody>
        </Table>
      </Table.ScrollContainer>
      {!status && !q && !!c.counts.skipped && (
        <Text size="sm" c="dimmed" ta="center">
          {c.counts.skipped} skipped video{c.counts.skipped === 1 ? " is" : "s are"} hidden.{" "}
          <Anchor
            component="button"
            size="sm"
            onClick={() => {
              setStatus("skipped");
              setPage(1);
            }}
          >
            Show {c.counts.skipped === 1 ? "it" : "them"}
          </Anchor>
        </Text>
      )}
      {videos.data && items.length === 0 && (
        <Text c="dimmed" ta="center" p="lg">
          {q
            ? "No titles match."
            : c.initial_sync_done
              ? "No videos here."
              : "Fetching the channel's videos…"}
        </Text>
      )}
      {videos.data && videos.data.total > PAGE && (
        <Pagination
          total={Math.ceil(videos.data.total / PAGE)}
          value={page}
          onChange={setPage}
          mx="auto"
        />
      )}
      {admin && <BulkBar selected={selectedList} onClear={() => setSelected({})} />}
      {manage && (
        <ChannelSettingsModal channel={c} opened={settingsOpen} onClose={settings.close} />
      )}
    </Stack>
  );
}
