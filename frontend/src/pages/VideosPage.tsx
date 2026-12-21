import {
  ActionIcon,
  Avatar,
  Button,
  Center,
  CloseButton,
  Group,
  Menu,
  SegmentedControl,
  Select,
  Stack,
  Text,
  TextInput,
  Title,
  UnstyledButton,
} from "@mantine/core";
import { useDebouncedValue, useDisclosure } from "@mantine/hooks";
import {
  IconDotsVertical,
  IconPin,
  IconPinnedOff,
  IconSearch,
  IconTrash,
  IconVideoPlus,
} from "@tabler/icons-react";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";
import {
  api,
  type Channel,
  type FeedFilter,
  type FeedPage,
  type FeedVideo,
  type SearchResult,
} from "../api";
import { can, useCan, useMe } from "../auth";
import { ConfirmDelete, useVideoAction } from "../components/VideoActions";
import { AddVideoModal } from "../components/AddVideoModal";
import { RequestChannelModal } from "../components/RequestChannelModal";
import { VideoCard, VideoGrid, VideoGridSkeleton, timeLeft } from "../components/VideoCard";
import { surfaces } from "../theme";

const PAGE = 24;

const FILTERS: { value: FeedFilter; label: string }[] = [
  { value: "all", label: "All" },
  { value: "new", label: "New today" },
  { value: "continue", label: "Continue watching" },
  { value: "unwatched", label: "Not watched" },
  { value: "shorts", label: "Shorts" },
  { value: "lives", label: "Livestreams" },
];

const EMPTY: Record<FeedFilter, string> = {
  all: "No downloaded videos yet.",
  new: "Nothing new in the last day.",
  continue: "Nothing half-watched. Videos you stop part way through show up here.",
  unwatched: "You've watched everything. Nice.",
  shorts: "No Shorts downloaded. Turn them on in a channel's settings.",
  lives: "No livestream recordings downloaded. Turn them on in a channel's settings.",
};

function MatchingChannels({ q }: { q: string }) {
  const r = useQuery({
    queryKey: ["search", q],
    queryFn: () => api<SearchResult>(`/api/search?q=${encodeURIComponent(q)}`),
  });
  const chans = r.data?.channels ?? [];
  if (!chans.length) return null;
  return (
    <Stack gap={10}>
      <Text fz={12} fw={600} c="dimmed" tt="uppercase" style={{ letterSpacing: "0.08em" }}>
        Channels
      </Text>
      <Group gap={10}>
        {chans.map((c) => (
          <UnstyledButton
            key={c.id}
            component={Link}
            to={`/channels/${c.id}`}
            px={12}
            py={8}
            style={{
              borderRadius: 10,
              background: surfaces.chip,
              display: "flex",
              gap: 10,
              alignItems: "center",
            }}
          >
            <Avatar
              src={c.has_avatar ? `/api/channels/${c.id}/avatar` : null}
              name={c.name}
              color="initials"
              size={28}
              alt=""
            />
            <div>
              <Text fw={600} fz={14}>
                {c.name}
              </Text>
              {c.handle && (
                <Text fz={12} c="dimmed">
                  {c.handle}
                </Text>
              )}
            </div>
          </UnstyledButton>
        ))}
      </Group>
    </Stack>
  );
}

export function VideosPage() {
  const [params, setParams] = useSearchParams();
  const filter = (params.get("filter") as FeedFilter) || "all";
  const channel = params.get("channel") ?? "";
  const urlQ = params.get("q") ?? "";
  const canAdd = useCan("videos");
  const me = useMe();
  const mayKeep = can(me, "videos") || can(me, "cleanup"); // keeping and deleting
  const act = useVideoAction();
  const [deleting, setDeleting] = useState<FeedVideo | null>(null);
  const [addingVideo, adding] = useDisclosure();
  const [q, setQ] = useState(urlQ);
  const [debounced] = useDebouncedValue(q.trim(), 300);

  useEffect(() => setQ(urlQ), [urlQ]);
  useEffect(() => {
    if (debounced !== urlQ) set("q", debounced);
  }, [debounced]);

  function set(key: string, value: string) {
    const next = new URLSearchParams(params);
    if (value && !(key === "filter" && value === "all")) next.set(key, value);
    else next.delete(key);
    setParams(next, { replace: true });
  }

  const channels = useQuery({
    queryKey: ["channels"],
    queryFn: () => api<Channel[]>("/api/channels"),
  });
  const feed = useInfiniteQuery({
    queryKey: ["videos", "feed", "infinite", filter, channel, urlQ],
    initialPageParam: 0,
    queryFn: ({ pageParam }) => {
      const sp = new URLSearchParams({ filter, limit: String(PAGE), offset: String(pageParam) });
      if (channel) sp.set("channel_id", channel);
      if (urlQ) sp.set("q", urlQ);
      return api<FeedPage>(`/api/videos?${sp}`);
    },
    getNextPageParam: (last, pages) => {
      const loaded = pages.reduce((n, p) => n + p.items.length, 0);
      return loaded < last.total ? loaded : undefined;
    },
  });
  const items = feed.data?.pages.flatMap((p) => p.items) ?? [];
  const total = feed.data?.pages[0]?.total ?? 0;

  return (
    <Stack gap={28}>
      <Group justify="space-between" align="flex-end" gap={16}>
        <div>
          <Title order={1}>{urlQ ? `Results for “${urlQ}”` : "Videos"}</Title>
          <Text c="dimmed" mt={6}>
            {feed.isPending
              ? "Loading…"
              : `${total.toLocaleString()} downloaded video${total === 1 ? "" : "s"}`}
          </Text>
        </div>
        <Group gap={10} w={{ base: "100%", xs: "auto" }}>
          <TextInput
            aria-label="Search videos"
            placeholder="Search videos and channels"
            leftSection={<IconSearch size={16} />}
            rightSection={
              q ? <CloseButton aria-label="Clear search" onClick={() => setQ("")} /> : null
            }
            value={q}
            onChange={(e) => setQ(e.currentTarget.value)}
            w={{ base: "100%", xs: 280 }}
            size="md"
          />
          <Select
            aria-label="Channel"
            placeholder="All channels"
            searchable
            clearable
            size="md"
            w={{ base: "100%", xs: 220 }}
            value={channel || null}
            onChange={(v) => set("channel", v ?? "")}
            data={(channels.data ?? [])
              .filter((c) => c.counts.downloaded)
              .map((c) => ({ value: c.id, label: c.name }))}
          />
          <Button
            size="md"
            variant="default"
            leftSection={<IconVideoPlus size={16} />}
            onClick={adding.open}
          >
            {canAdd ? "Add video" : "Request a video"}
          </Button>
        </Group>
      </Group>
      {canAdd ? (
        <AddVideoModal opened={addingVideo} onClose={adding.close} />
      ) : (
        <RequestChannelModal opened={addingVideo} onClose={adding.close} kind="video" />
      )}

      <SegmentedControl
        value={filter}
        onChange={(v) => set("filter", v)}
        data={FILTERS}
        radius="md"
        style={{ alignSelf: "flex-start", overflowX: "auto", maxWidth: "100%" }}
      />

      {urlQ && <MatchingChannels q={urlQ} />}

      {feed.isPending ? (
        <VideoGridSkeleton count={12} />
      ) : items.length === 0 ? (
        <Center py={60}>
          <Text c="dimmed">{urlQ ? "No downloaded videos match." : EMPTY[filter]}</Text>
        </Center>
      ) : (
        <VideoGrid>
          {items.map((v) => (
            <VideoCard
              key={v.id}
              video={v}
              meta={filter === "continue" ? timeLeft(v) : undefined}
              menu={
                mayKeep && v.status === "downloaded" ? (
                  <Menu position="bottom-end" withinPortal>
                    <Menu.Target>
                      <ActionIcon
                        variant="subtle"
                        color="gray"
                        radius="xl"
                        aria-label={`Actions for ${v.title}`}
                      >
                        <IconDotsVertical size={18} />
                      </ActionIcon>
                    </Menu.Target>
                    <Menu.Dropdown>
                      <Menu.Item
                        leftSection={v.pinned ? <IconPinnedOff size={14} /> : <IconPin size={14} />}
                        onClick={() =>
                          act.mutate({ ids: [v.id], action: v.pinned ? "unpin" : "pin" })
                        }
                      >
                        {v.pinned ? "Stop keeping" : "Keep"}
                      </Menu.Item>
                      <Menu.Item
                        color="red"
                        leftSection={<IconTrash size={14} />}
                        onClick={() => setDeleting(v)}
                      >
                        Delete
                      </Menu.Item>
                    </Menu.Dropdown>
                  </Menu>
                ) : undefined
              }
            />
          ))}
        </VideoGrid>
      )}

      <ConfirmDelete
        count={1}
        size={deleting?.size_bytes ?? 0}
        opened={deleting != null}
        onClose={() => setDeleting(null)}
        onConfirm={() => {
          if (deleting) act.mutate({ ids: [deleting.id], action: "delete" });
          setDeleting(null);
        }}
      />

      {feed.hasNextPage && (
        <Center>
          <Button
            variant="default"
            onClick={() => feed.fetchNextPage()}
            loading={feed.isFetchingNextPage}
          >
            Show more
          </Button>
        </Center>
      )}
    </Stack>
  );
}
