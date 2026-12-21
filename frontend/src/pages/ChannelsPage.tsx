import {
  Badge,
  Box,
  Button,
  Card,
  Center,
  Flex,
  Group,
  Loader,
  Select,
  Stack,
  Text,
  TextInput,
  Title,
} from "@mantine/core";
import { useDisclosure } from "@mantine/hooks";
import { IconFileImport, IconInbox, IconPlaylist, IconPlus, IconSearch } from "@tabler/icons-react";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useSearchParams } from "react-router";
import { api, type Channel } from "../api";
import { useCan } from "../auth";
import { AddChannelModal } from "../components/AddChannelModal";
import { ChannelAvatar } from "../components/ChannelAvatar";
import { FilterChip } from "../components/FilterChip";
import { ImportModal } from "../components/ImportModal";
import { RequestChannelModal } from "../components/RequestChannelModal";
import { thumbUrl, VideoGrid } from "../components/VideoCard";
import { ago, bytes } from "../format";
import { surfaces } from "../theme";

/** When the channel last did anything: its newest upload, or when it was added. */
const activity = (c: Channel) => c.last_seen_upload ?? c.last_upload ?? c.added_at;

const SORTS: Record<string, { label: string; cmp: (a: Channel, b: Channel) => number }> = {
  recent: { label: "Recent activity", cmp: (a, b) => activity(b).localeCompare(activity(a)) },
  name: { label: "Name", cmp: (a, b) => a.name.localeCompare(b.name) },
  size: { label: "Size on disk", cmp: (a, b) => b.size_bytes - a.size_bytes },
  unwatched: { label: "Most unwatched", cmp: (a, b) => b.unwatched - a.unwatched },
};

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

const FILTERS: Record<string, { label: string; test: (c: Channel) => boolean }> = {
  all: { label: "All", test: () => true },
  unwatched: { label: "Unwatched", test: (c) => c.unwatched > 0 },
  paused: { label: "Paused", test: (c) => c.paused },
  playlists: { label: "Playlists", test: (c) => c.kind === "playlist" },
  single: { label: "Single videos", test: (c) => !c.followed },
  error: { label: "Problems", test: (c) => !!c.sync_error || c.terminated },
};

function StatusBadge({ c }: { c: Channel }) {
  const pending = (c.counts.queued ?? 0) + (c.counts.downloading ?? 0);
  if (c.terminated) return <Badge color="red">Gone from YouTube</Badge>;
  if (c.sync_error) return <Badge color="orange">Sync error</Badge>;
  if (c.paused) return <Badge color="gray">Paused</Badge>;
  if (!c.followed) {
    return <Badge color="grape">{pending ? `${pending} queued` : "Single videos"}</Badge>;
  }
  if (!c.initial_sync_done) return <Badge color="blue">Syncing…</Badge>;
  if (pending) return <Badge color="blue">{pending} queued</Badge>;
  return null;
}

function ChannelCard({ channel: c }: { channel: Channel }) {
  const downloaded = c.counts.downloaded ?? 0;
  return (
    <Card
      padding={0}
      component={Link}
      to={`/channels/${c.id}`}
      style={{ textDecoration: "none", overflow: "hidden" }}
    >
      {/* A row with a small thumbnail on phones, a tile with the thumbnail on top above that. */}
      <Flex direction={{ base: "row", xs: "column" }} align={{ base: "center", xs: "stretch" }}>
        <Box
          pos="relative"
          w={{ base: 128, xs: "100%" }}
          style={{ aspectRatio: "16 / 9", flex: "none" }}
          bg={surfaces.raised}
        >
          {c.latest_video_id ? (
            <img
              src={thumbUrl(c.latest_video_id)}
              alt=""
              loading="lazy"
              style={{ width: "100%", height: "100%", objectFit: "cover", display: "block" }}
            />
          ) : (
            <Center h="100%" px={8}>
              <Text fz={{ base: 11, xs: 13 }} c="dimmed" ta="center">
                Nothing downloaded yet
              </Text>
            </Center>
          )}
          <Group gap={6} pos="absolute" top={8} left={8}>
            {c.kind === "playlist" && (
              <Badge color="dark" variant="filled" leftSection={<IconPlaylist size={12} />}>
                Playlist
              </Badge>
            )}
            <StatusBadge c={c} />
          </Group>
          {c.unwatched > 0 && (
            <Badge pos="absolute" bottom={8} right={8} color="dark" variant="filled" tt="none">
              {c.unwatched}
              <Box component="span" visibleFrom="xs">
                &nbsp;unwatched
              </Box>
            </Badge>
          )}
        </Box>
        <Group gap={12} p={{ base: 10, xs: 14 }} wrap="nowrap" align="flex-start" miw={0}>
          <ChannelAvatar
            channel={c}
            size={40}
            radius={40}
            style={{ flex: "none" }}
            visibleFrom="xs"
          />
          <Box miw={0}>
            <Text fw={600} lineClamp={1} title={c.name}>
              {c.name}
            </Text>
            <Text fz={13} c="dimmed" lineClamp={1}>
              {downloaded
                ? `${downloaded} video${downloaded === 1 ? "" : "s"} · ${bytes(c.size_bytes)}`
                : c.kind === "playlist"
                  ? "Waiting for new additions"
                  : c.followed
                    ? "Waiting for new uploads"
                    : "Not followed"}
            </Text>
            <Text fz={12} c="dimmed">
              {c.last_seen_upload
                ? `Last upload ${ago(c.last_seen_upload)}`
                : c.initial_sync_done
                  ? "No uploads found"
                  : `Added ${ago(c.added_at)}`}
            </Text>
          </Box>
        </Group>
      </Flex>
    </Card>
  );
}

export function ChannelsPage() {
  const admin = useCan("channels");
  const [opened, { open, close }] = useDisclosure(false);
  const [importOpen, importModal] = useDisclosure(false);
  const [search, setSearch] = useState("");
  const [params, setParams] = useSearchParams();
  const show = FILTERS[params.get("f") ?? ""] ? params.get("f")! : "all";
  const sort = SORTS[params.get("sort") ?? ""] ? params.get("sort")! : "recent";
  const setParam = (key: string, value: string, fallback: string) =>
    setParams((p) => {
      if (value === fallback) p.delete(key);
      else p.set(key, value);
      return p;
    });
  const channels = useQuery({
    queryKey: ["channels"],
    queryFn: () => api<Channel[]>("/api/channels"),
  });
  const all = channels.data ?? [];
  const playlists = all.filter((c) => c.kind === "playlist").length;
  const needle = search.trim().toLowerCase();
  const list = all
    .filter(
      (c) => FILTERS[show].test(c) && `${c.name} ${c.handle ?? ""}`.toLowerCase().includes(needle),
    )
    .sort(SORTS[sort].cmp);

  return (
    <Stack gap={24}>
      <Group justify="space-between" align="flex-end">
        <div>
          <Title order={1}>Channels</Title>
          {all.length > 0 && (
            <Text c="dimmed" mt={4}>
              {plural(all.length - playlists, "channel")}
              {playlists > 0 && ` · ${plural(playlists, "playlist")}`} ·{" "}
              {bytes(all.reduce((n, c) => n + c.size_bytes, 0))} on disk
            </Text>
          )}
        </div>
        <Group>
          {admin ? (
            <>
              <Button
                variant="default"
                leftSection={<IconFileImport size={18} />}
                onClick={importModal.open}
              >
                Import
              </Button>
              <Button leftSection={<IconPlus size={18} />} onClick={open}>
                Add channel
              </Button>
            </>
          ) : (
            <Button leftSection={<IconInbox size={18} />} onClick={open}>
              Request a channel
            </Button>
          )}
        </Group>
      </Group>
      {all.length > 0 && (
        <Group justify="space-between" gap="sm">
          <Group gap={8}>
            {Object.entries(FILTERS)
              .filter(([key, f]) => key !== "single" || show === key || all.some(f.test))
              .map(([key, f]) => (
                <FilterChip
                  key={key}
                  active={show === key}
                  count={all.filter(f.test).length}
                  onClick={() => setParam("f", key, "all")}
                >
                  {f.label}
                </FilterChip>
              ))}
          </Group>
          <Group gap="sm" w={{ base: "100%", sm: "auto" }} wrap="nowrap">
            <TextInput
              placeholder="Find a channel"
              aria-label="Find a channel"
              leftSection={<IconSearch size={16} />}
              value={search}
              onChange={(e) => setSearch(e.currentTarget.value)}
              w={{ base: "100%", sm: 200 }}
            />
            <Select
              aria-label="Sort channels"
              w={{ base: 150, sm: 180 }}
              style={{ flex: "none" }}
              allowDeselect={false}
              value={sort}
              onChange={(v) => v && setParam("sort", v, "recent")}
              data={Object.entries(SORTS).map(([value, s]) => ({ value, label: s.label }))}
            />
          </Group>
        </Group>
      )}
      {channels.isPending ? (
        <Center p="xl">
          <Loader />
        </Center>
      ) : all.length === 0 ? (
        <Card p="xl">
          <Stack align="center">
            <Text>No channels yet.</Text>
            {admin ? (
              <Group>
                <Button onClick={open}>Add your first channel</Button>
                <Button variant="default" onClick={importModal.open}>
                  Import from YouTube
                </Button>
              </Group>
            ) : (
              <Button onClick={open}>Request a channel</Button>
            )}
          </Stack>
        </Card>
      ) : list.length === 0 ? (
        <Text c="dimmed" ta="center" p="xl">
          No channels match.
        </Text>
      ) : (
        <VideoGrid>
          {list.map((c) => (
            <ChannelCard key={c.id} channel={c} />
          ))}
        </VideoGrid>
      )}
      {admin ? (
        <>
          <AddChannelModal opened={opened} onClose={close} />
          <ImportModal opened={importOpen} onClose={importModal.close} />
        </>
      ) : (
        <RequestChannelModal opened={opened} onClose={close} />
      )}
    </Stack>
  );
}
