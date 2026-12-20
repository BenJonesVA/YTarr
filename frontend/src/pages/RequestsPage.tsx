import {
  ActionIcon,
  Anchor,
  Avatar,
  Badge,
  Button,
  Card,
  Center,
  Group,
  Loader,
  SegmentedControl,
  Stack,
  Table,
  Text,
  Title,
  Tooltip,
} from "@mantine/core";
import { useDisclosure } from "@mantine/hooks";
import { notifications } from "@mantine/notifications";
import { IconCheck, IconInbox, IconTrash, IconX } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import dayjs from "dayjs";
import { useState } from "react";
import { Link } from "react-router";
import { api, del, post, type ChannelRequest, type RequestStatus } from "../api";
import { useCan } from "../auth";
import { RequestChannelModal } from "../components/RequestChannelModal";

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
  };
  const onError = (e: Error) => notifications.show({ color: "red", message: e.message });
  const approve = useMutation({
    mutationFn: () => post(`/api/requests/${r.id}/approve`),
    onSuccess: () => {
      notifications.show({ color: "teal", message: `Added ${r.name}` });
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
          <Avatar src={r.avatar_url} size={36} radius={36} alt="">
            {r.name.slice(0, 1)}
          </Avatar>
          <div>
            {inYtarr ? (
              <Anchor component={Link} to={`/channels/${r.channel_id}`} fw={500} size="sm">
                {r.name}
              </Anchor>
            ) : (
              <Anchor
                href={`https://www.youtube.com/channel/${r.channel_id}`}
                target="_blank"
                rel="noreferrer"
                fw={500}
                size="sm"
              >
                {r.name}
              </Anchor>
            )}
            {r.note && (
              <Text size="xs" c="dimmed" lineClamp={2}>
                “{r.note}”
              </Text>
            )}
          </div>
        </Group>
      </Table.Td>
      {admin && <Table.Td>{r.user}</Table.Td>}
      <Table.Td>
        <Text size="sm" c="dimmed">
          {dayjs(r.created_at).fromNow()}
        </Text>
      </Table.Td>
      <Table.Td>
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
                loading={approve.isPending}
                onClick={() => approve.mutate()}
              >
                Approve
              </Button>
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
              ? "Channels people asked for. Approving one adds it to YTarr."
              : autoAdded
                ? "Channels you asked for. They're added straight away."
                : "Channels you asked for. An admin adds them."}
          </Text>
        </div>
        <Button leftSection={<IconInbox size={18} />} onClick={open}>
          Request a channel
        </Button>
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
                <Table.Th>Channel</Table.Th>
                {admin && <Table.Th>Asked by</Table.Th>}
                <Table.Th>When</Table.Th>
                <Table.Th>Status</Table.Th>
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
      <RequestChannelModal opened={opened} onClose={close} />
    </Stack>
  );
}
