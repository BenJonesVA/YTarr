import {
  ActionIcon,
  Alert,
  Anchor,
  Avatar,
  Badge,
  Button,
  Card,
  Center,
  Group,
  Image,
  Loader,
  Modal,
  SegmentedControl,
  Stack,
  Table,
  Text,
  Title,
  Tooltip,
} from "@mantine/core";
import { useDisclosure } from "@mantine/hooks";
import { notifications } from "@mantine/notifications";
import { IconCheck, IconInbox, IconTrash, IconVideoPlus, IconX } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import dayjs from "dayjs";
import { useState } from "react";
import { Link } from "react-router";
import { api, del, post, type ChannelRequest, type RequestStatus } from "../api";
import { useCan } from "../auth";
import { BackfillPicker, backfillValue, type Backfill } from "../components/BackfillPicker";
import {
  RequestChannelModal,
  requestLabel,
  type RequestKind,
} from "../components/RequestChannelModal";

const NOWRAP = { whiteSpace: "nowrap" } as const;

const STATUS: Record<RequestStatus, { label: string; color: string }> = {
  pending: { label: "Waiting", color: "blue" },
  approved: { label: "Added", color: "teal" },
  added: { label: "Already in YTarr", color: "gray" },
  declined: { label: "Declined", color: "red" },
};

function Row({ r, admin }: { r: ChannelRequest; admin: boolean }) {
  const qc = useQueryClient();
  const done = () => {
    qc.invalidateQueries({ queryKey: ["requests"] });
    qc.invalidateQueries({ queryKey: ["channels"] });
    if (r.video_id) {
      for (const key of ["videos", "queue", "overview"]) qc.invalidateQueries({ queryKey: [key] });
    }
  };
  const onError = (e: Error) => notifications.show({ color: "red", message: e.message });
  // Approving a playlist asks how much of it to fetch; the whole playlist unless changed.
  const [asking, ask] = useDisclosure(false);
  const [backfill, setBackfill] = useState<Backfill>({ mode: "all", count: 5, since: "" });
  const approve = useMutation({
    mutationFn: (b?: Backfill) =>
      post(
        `/api/requests/${r.id}/approve`,
        b ? { backfill_mode: b.mode, backfill_value: backfillValue(b) } : undefined,
      ),
    onSuccess: () => {
      ask.close();
      notifications.show({
        color: "teal",
        message:
          r.kind === "video"
            ? `Queued “${requestLabel(r)}”`
            : r.kind === "playlist"
              ? `Following ${r.name}`
              : `Added ${r.name}`,
      });
      done();
    },
    onError,
  });
  const decline = useMutation({
    mutationFn: () => post(`/api/requests/${r.id}/decline`),
    onSuccess: done,
    onError,
  });
  const remove = useMutation({
    mutationFn: () => del(`/api/requests/${r.id}`),
    onSuccess: done,
    onError,
  });
  const inYtarr = r.status === "approved" || r.status === "added";
  const s = STATUS[r.status];

  return (
    <Table.Tr>
      <Table.Td>
        <Group gap="sm" wrap="nowrap">
          {r.video_id ? (
            <Image
              src={`https://i.ytimg.com/vi/${r.video_id}/mqdefault.jpg`}
              w={64}
              h={36}
              radius="sm"
              alt=""
              style={{ flex: "none" }}
            />
          ) : r.kind === "playlist" ? (
            <Image
              src={r.avatar_url}
              w={64}
              h={36}
              radius="sm"
              alt=""
              style={{ flex: "none" }}
              fallbackSrc="data:image/gif;base64,R0lGODlhAQABAAAAACw="
            />
          ) : (
            <Avatar src={r.avatar_url} size={36} radius={36} alt="">
              {r.name.slice(0, 1)}
            </Avatar>
          )}
          <div>
            {r.video_id ? (
              <Anchor
                href={`https://www.youtube.com/watch?v=${r.video_id}`}
                target="_blank"
                rel="noreferrer"
                fw={500}
                size="sm"
                lineClamp={2}
              >
                {requestLabel(r)}
              </Anchor>
            ) : inYtarr ? (
              <Anchor component={Link} to={`/channels/${r.channel_id}`} fw={500} size="sm">
                {r.name}
              </Anchor>
            ) : (
              <Anchor
                href={
                  r.kind === "playlist"
                    ? `https://www.youtube.com/playlist?list=${r.channel_id}`
                    : `https://www.youtube.com/channel/${r.channel_id}`
                }
                target="_blank"
                rel="noreferrer"
                fw={500}
                size="sm"
              >
                {r.name}
              </Anchor>
            )}
            {r.kind === "playlist" && (
              <Text size="xs" c="dimmed">
                Playlist
              </Text>
            )}
            {r.video_id && (
              <Text size="xs" c="dimmed">
                Video
                {r.name && (
                  <>
                    {" from "}
                    {inYtarr ? (
                      <Anchor component={Link} to={`/channels/${r.channel_id}`} inherit>
                        {r.name}
                      </Anchor>
                    ) : (
                      r.name
                    )}
                  </>
                )}
              </Text>
            )}
            {r.note && (
              <Text size="xs" c="dimmed" lineClamp={2}>
                “{r.note}”
              </Text>
            )}
          </div>
        </Group>
      </Table.Td>
      {admin && <Table.Td style={NOWRAP}>{r.user}</Table.Td>}
      <Table.Td style={NOWRAP}>
        <Text size="sm" c="dimmed">
          {dayjs(r.created_at).fromNow()}
        </Text>
      </Table.Td>
      <Table.Td style={NOWRAP}>
        <Badge color={s.color} variant="light">
          {s.label}
        </Badge>
        {r.decided_by && r.status !== "pending" && (
          <Text size="xs" c="dimmed">
            {r.decided_by === "auto" ? "automatically" : `by ${r.decided_by}`}
          </Text>
        )}
      </Table.Td>
      <Table.Td>
        <Group gap={4} justify="flex-end" wrap="nowrap">
          {admin && r.status === "pending" && (
            <>
              <Button
                size="xs"
                leftSection={<IconCheck size={14} />}
                loading={approve.isPending && !asking}
                onClick={() => (r.kind === "playlist" ? ask.open() : approve.mutate(undefined))}
              >
                Approve
              </Button>
              <Modal opened={asking} onClose={ask.close} title={`Follow ${r.name}?`}>
                <Stack>
                  <BackfillPicker value={backfill} onChange={setBackfill} playlist />
                  {approve.error && <Alert color="red">{approve.error.message}</Alert>}
                  <Group justify="flex-end">
                    <Button variant="default" onClick={ask.close}>
                      Cancel
                    </Button>
                    <Button loading={approve.isPending} onClick={() => approve.mutate(backfill)}>
                      Approve
                    </Button>
                  </Group>
                </Stack>
              </Modal>
              <Button
                size="xs"
                variant="default"
                leftSection={<IconX size={14} />}
                loading={decline.isPending}
                onClick={() => decline.mutate()}
              >
                Decline
              </Button>
            </>
          )}
          {(admin || r.status === "pending") && (
            <Tooltip label={admin ? "Remove" : "Withdraw"}>
              <ActionIcon
                variant="subtle"
                color="gray"
                aria-label={admin ? "Remove" : "Withdraw"}
                loading={remove.isPending}
                onClick={() => remove.mutate()}
              >
                <IconTrash size={16} />
              </ActionIcon>
            </Tooltip>
          )}
        </Group>
      </Table.Td>
    </Table.Tr>
  );
}

export function RequestsPage() {
  const admin = useCan("requests");
  const autoAdded = useCan("auto_approve");
  const [opened, { open, close }] = useDisclosure(false);
  const [kind, setKind] = useState<RequestKind>("channel");
  const ask = (k: RequestKind) => {
    setKind(k);
    open();
  };
  const [show, setShow] = useState<string>("pending");
  const requests = useQuery({
    queryKey: ["requests", "list"],
    queryFn: () => api<ChannelRequest[]>("/api/requests"),
  });
  const all = requests.data ?? [];
  const pending = all.filter((r) => r.status === "pending");
  const list = show === "pending" ? pending : all;

  return (
    <Stack>
      <Group justify="space-between">
        <div>
          <Title order={2}>Requests</Title>
          <Text size="sm" c="dimmed">
            {admin
              ? "Channels, playlists and videos people asked for. Approving one adds it to YTarr."
              : autoAdded
                ? "Channels, playlists and videos you asked for. They're added straight away."
                : "Channels, playlists and videos you asked for. An admin adds them."}
          </Text>
        </div>
        <Group gap="xs">
          <Button
            variant="default"
            leftSection={<IconVideoPlus size={18} />}
            onClick={() => ask("video")}
          >
            Request a video
          </Button>
          <Button leftSection={<IconInbox size={18} />} onClick={() => ask("channel")}>
            Request a channel
          </Button>
        </Group>
      </Group>
      <SegmentedControl
        w="fit-content"
        size="xs"
        value={show}
        onChange={setShow}
        data={[
          { value: "pending", label: `Waiting ${pending.length || ""}` },
          { value: "all", label: "All" },
        ]}
      />
      {requests.isPending ? (
        <Center p="xl">
          <Loader />
        </Center>
      ) : list.length === 0 ? (
        <Card withBorder p="xl">
          <Text c="dimmed" ta="center">
            {show === "pending" ? "Nothing waiting." : "No requests yet."} Find channels on{" "}
            <Anchor component={Link} to="/for-you" inherit>
              For you
            </Anchor>
            .
          </Text>
        </Card>
      ) : (
        <Table.ScrollContainer minWidth={640}>
          <Table verticalSpacing="sm">
            <Table.Thead>
              <Table.Tr>
                <Table.Th>Request</Table.Th>
                {admin && <Table.Th style={NOWRAP}>Asked by</Table.Th>}
                <Table.Th style={NOWRAP}>When</Table.Th>
                <Table.Th style={NOWRAP}>Status</Table.Th>
                <Table.Th />
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {list.map((r) => (
                <Row key={r.id} r={r} admin={admin} />
              ))}
            </Table.Tbody>
          </Table>
        </Table.ScrollContainer>
      )}
      <RequestChannelModal opened={opened} onClose={close} kind={kind} />
    </Stack>
  );
}
