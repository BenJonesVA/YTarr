import {
  ActionIcon,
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
  Progress as ProgressBar,
  SegmentedControl,
  Stack,
  Table,
  Text,
  Title,
  Tooltip,
} from "@mantine/core";
import { useDisclosure } from "@mantine/hooks";
import { notifications } from "@mantine/notifications";
import {
  IconBrandYoutube,
  IconDots,
  IconDownload,
  IconEyeOff,
  IconPlayerPause,
  IconPlayerPlay,
  IconRefresh,
  IconTrash,
} from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate, useParams } from "react-router";
import { api, del, patch, post, type Channel, type Video } from "../api";
import { ChannelAvatar } from "../components/ChannelAvatar";
import { useLiveProgress } from "../components/Layout";
import { ago, bytes, date, duration, statusColor } from "../format";

const PAGE = 50;
const FILTERS = [
  { value: "", label: "All" },
  { value: "downloaded", label: "Downloaded" },
  { value: "queued", label: "Queued" },
  { value: "failed", label: "Failed" },
  { value: "skipped", label: "Skipped" },
];

function VideoRow({ v }: { v: Video }) {
  const qc = useQueryClient();
  const live = useLiveProgress()[v.id];
  const act = useMutation({
    mutationFn: (action: "download" | "ignore") => post<Video>(`/api/videos/${v.id}/${action}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["videos"] }),
    onError: (e) => notifications.show({ color: "red", message: (e as Error).message }),
  });
  const pct = live?.total ? Math.round(((live.downloaded ?? 0) / live.total) * 100) : null;
  const canDownload = !["downloaded", "downloading", "queued"].includes(v.status);

  return (
    <Table.Tr>
      <Table.Td>
        <Group gap={6} wrap="nowrap">
          <Text size="sm" lineClamp={1} title={v.title}>
            {v.title || v.id}
          </Text>
          {v.kind !== "video" && (
            <Badge size="xs" variant="outline" color="gray" style={{ flexShrink: 0 }}>
              {v.kind}
            </Badge>
          )}
        </Group>
        {v.error && (v.status === "failed" || v.status === "queued") && (
          <Text size="xs" c={v.status === "failed" ? "red" : "dimmed"} lineClamp={1}>
            {v.error}
          </Text>
        )}
      </Table.Td>
      <Table.Td style={{ whiteSpace: "nowrap" }}>
        <Tooltip label="Approximate until downloaded" disabled={v.published_exact}>
          <Text size="sm">
            {v.published_exact ? "" : "~"}
            {date(v.published_at)}
          </Text>
        </Tooltip>
      </Table.Td>
      <Table.Td style={{ whiteSpace: "nowrap" }}>
        <Text size="sm">{duration(v.duration)}</Text>
      </Table.Td>
      <Table.Td miw={140}>
        {v.status === "downloading" && pct !== null ? (
          <ProgressBar value={pct} animated size="lg" />
        ) : (
          <>
            <Badge color={statusColor[v.status]} variant="light">
              {v.status}
            </Badge>
            {v.skip_reason && (
              <Text size="xs" c="dimmed">
                {v.skip_reason}
              </Text>
            )}
          </>
        )}
      </Table.Td>
      <Table.Td style={{ whiteSpace: "nowrap" }}>
        <Text size="sm" c="dimmed">
          {v.size_bytes ? bytes(v.size_bytes) : ""}
        </Text>
      </Table.Td>
      <Table.Td>
        <Menu position="bottom-end" withinPortal>
          <Menu.Target>
            <ActionIcon variant="subtle" color="gray" aria-label="Actions">
              <IconDots size={16} />
            </ActionIcon>
          </Menu.Target>
          <Menu.Dropdown>
            <Menu.Item
              leftSection={<IconDownload size={14} />}
              disabled={!canDownload}
              onClick={() => act.mutate("download")}
            >
              {v.status === "failed" ? "Retry now" : "Download now"}
            </Menu.Item>
            <Menu.Item
              leftSection={<IconEyeOff size={14} />}
              disabled={["downloaded", "ignored"].includes(v.status)}
              onClick={() => act.mutate("ignore")}
            >
              Ignore
            </Menu.Item>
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
      </Table.Td>
    </Table.Tr>
  );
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
            YTarr stops checking this channel and forgets its video list.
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
              Remove channel
            </Button>
          </Group>
        </Stack>
      </Modal>
    </>
  );
}

export function ChannelPage() {
  const { id = "" } = useParams();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [status, setStatus] = useState("");
  const [page, setPage] = useState(1);

  const channel = useQuery({
    queryKey: ["channels", id],
    queryFn: () => api<Channel>(`/api/channels/${id}`),
  });
  const videos = useQuery({
    queryKey: ["videos", id, status, page],
    queryFn: () =>
      api<{ total: number; items: Video[] }>(
        `/api/channels/${id}/videos?limit=${PAGE}&offset=${(page - 1) * PAGE}${status ? `&status=${status}` : ""}`,
      ),
    placeholderData: (prev) => prev,
  });
  const togglePause = useMutation({
    mutationFn: (paused: boolean) => patch<Channel>(`/api/channels/${id}`, { paused }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["channels"] }),
  });
  const sync = useMutation({
    mutationFn: () => post(`/api/channels/${id}/sync`),
    onSuccess: () =>
      notifications.show({ message: "Checking the channel for new videos…", color: "blue" }),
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

  return (
    <Stack>
      <Group justify="space-between" align="flex-start">
        <Group>
          <ChannelAvatar channel={c} size={72} radius={72} />
          <div>
            <Title order={2}>{c.name}</Title>
            <Group gap="xs">
              <Anchor
                size="sm"
                href={`https://www.youtube.com/channel/${c.id}`}
                target="_blank"
                rel="noreferrer"
              >
                {c.handle ?? c.id}
              </Anchor>
              <Text size="sm" c="dimmed">
                · {c.counts.downloaded ?? 0} downloaded · {bytes(c.size_bytes)} · checked{" "}
                {ago(c.last_rss_at ?? c.last_sync_at)}
              </Text>
            </Group>
          </div>
        </Group>
        <Group>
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
            leftSection={c.paused ? <IconPlayerPlay size={16} /> : <IconPlayerPause size={16} />}
            onClick={() => togglePause.mutate(!c.paused)}
          >
            {c.paused ? "Resume" : "Pause"}
          </Button>
          <DeleteChannel channel={c} onDone={() => navigate("/")} />
        </Group>
      </Group>
      {c.sync_error && (
        <Alert color={c.terminated ? "red" : "orange"} title="Last sync failed">
          {c.sync_error}
        </Alert>
      )}
      <SegmentedControl
        data={FILTERS}
        value={status}
        onChange={(v) => {
          setStatus(v);
          setPage(1);
        }}
        w="fit-content"
      />
      <Table.ScrollContainer minWidth={760}>
        <Table highlightOnHover verticalSpacing="xs">
          <Table.Thead>
            <Table.Tr>
              <Table.Th>Title</Table.Th>
              <Table.Th>Uploaded</Table.Th>
              <Table.Th>Length</Table.Th>
              <Table.Th>Status</Table.Th>
              <Table.Th>Size</Table.Th>
              <Table.Th />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {videos.data?.items.map((v) => <VideoRow key={v.id} v={v} />)}
          </Table.Tbody>
        </Table>
      </Table.ScrollContainer>
      {videos.data && videos.data.items.length === 0 && (
        <Text c="dimmed" ta="center" p="lg">
          {c.initial_sync_done ? "No videos here." : "Fetching the channel's videos…"}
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
    </Stack>
  );
}
