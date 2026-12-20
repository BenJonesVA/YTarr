import {
  ActionIcon,
  Alert,
  Anchor,
  Avatar,
  Badge,
  Button,
  Center,
  Group,
  Loader,
  Modal,
  Select,
  Stack,
  Switch,
  Table,
  Text,
  Title,
  Tooltip,
} from "@mantine/core";
import { useDisclosure } from "@mantine/hooks";
import { notifications } from "@mantine/notifications";
import { IconTrash } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import dayjs from "dayjs";
import { Link } from "react-router";
import { api, del, patch, type UserRow } from "../api";
import { useMe } from "../auth";

function UserRowView({ u, me }: { u: UserRow; me: number }) {
  const qc = useQueryClient();
  const [confirm, { open, close }] = useDisclosure(false);
  const onError = (e: Error) => notifications.show({ color: "red", message: e.message });
  const update = useMutation({
    mutationFn: (body: Partial<Pick<UserRow, "role" | "auto_approve">>) =>
      patch(`/api/users/${u.id}`, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["users"] }),
    onError,
  });
  const remove = useMutation({
    mutationFn: () => del(`/api/users/${u.id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["users"] }),
    onError,
  });
  return (
    <Table.Tr>
      <Table.Td>
        <Group gap="sm" wrap="nowrap">
          <Avatar src={u.thumb} size={32} radius="xl">
            {u.name.slice(0, 1).toUpperCase()}
          </Avatar>
          <div>
            <Text size="sm" fw={500}>
              {u.name}{" "}
              {u.id === me && (
                <Badge size="xs" variant="outline">
                  you
                </Badge>
              )}
            </Text>
            <Text size="xs" c="dimmed">
              {u.plex_owner
                ? "Plex server owner"
                : u.plex
                  ? "Plex account"
                  : u.local
                    ? "Password sign-in"
                    : ""}
            </Text>
          </div>
        </Group>
      </Table.Td>
      <Table.Td>
        <Select
          size="xs"
          w={110}
          allowDeselect={false}
          value={u.role}
          data={[
            { value: "admin", label: "Admin" },
            { value: "user", label: "User" },
          ]}
          onChange={(v) => v && update.mutate({ role: v as UserRow["role"] })}
        />
      </Table.Td>
      <Table.Td>
        <Switch
          checked={u.auto_approve || u.role === "admin"}
          disabled={u.role === "admin"}
          onChange={(e) => update.mutate({ auto_approve: e.currentTarget.checked })}
          aria-label="Add their requests without review"
        />
      </Table.Td>
      <Table.Td>
        <Group gap={4}>
          {u.yt_cookies && (
            <Badge size="xs" color="red" variant="light">
              YouTube account
            </Badge>
          )}
          {u.yt_handle && (
            <Badge size="xs" variant="outline" color="gray" style={{ textTransform: "none" }}>
              {u.yt_handle}
            </Badge>
          )}
        </Group>
      </Table.Td>
      <Table.Td>
        {u.pending_requests > 0 ? (
          <Anchor component={Link} to="/requests" size="sm">
            {u.pending_requests} waiting
          </Anchor>
        ) : (
          <Text size="sm" c="dimmed">
            —
          </Text>
        )}
      </Table.Td>
      <Table.Td>
        <Text size="sm" c="dimmed">
          {u.last_login_at ? dayjs(u.last_login_at).fromNow() : "never"}
        </Text>
      </Table.Td>
      <Table.Td>
        {u.id !== me && (
          <>
            <Tooltip label="Remove">
              <ActionIcon variant="subtle" color="red" aria-label="Remove user" onClick={open}>
                <IconTrash size={16} />
              </ActionIcon>
            </Tooltip>
            <Modal opened={confirm} onClose={close} title={`Remove ${u.name}?`}>
              <Stack>
                <Text size="sm">
                  Their requests, recommendations and saved YouTube cookies are deleted. If they can
                  still open your Plex server, they can sign in again as a new user unless you turn
                  off shared sign-in on the Plex page.
                </Text>
                <Group justify="flex-end">
                  <Button variant="default" onClick={close}>
                    Cancel
                  </Button>
                  <Button
                    color="red"
                    loading={remove.isPending}
                    onClick={() => remove.mutate(undefined, { onSuccess: close })}
                  >
                    Remove
                  </Button>
                </Group>
              </Stack>
            </Modal>
          </>
        )}
      </Table.Td>
    </Table.Tr>
  );
}

export function UsersPage() {
  const me = useMe();
  const users = useQuery({ queryKey: ["users"], queryFn: () => api<UserRow[]>("/api/users") });
  return (
    <Stack>
      <div>
        <Title order={2}>Users</Title>
        <Text size="sm" c="dimmed">
          People who signed in. Anyone your Plex server is shared with can sign in with Plex and
          gets their own recommendations; admins can do everything.
        </Text>
      </div>
      {users.isPending ? (
        <Center p="xl">
          <Loader />
        </Center>
      ) : users.error ? (
        <Alert color="red">{(users.error as Error).message}</Alert>
      ) : (
        <Table.ScrollContainer minWidth={760}>
          <Table verticalSpacing="sm">
            <Table.Thead>
              <Table.Tr>
                <Table.Th>User</Table.Th>
                <Table.Th>Role</Table.Th>
                <Table.Th>
                  <Tooltip label="Their channel requests are added without waiting for an admin">
                    <span>Auto-approve</span>
                  </Tooltip>
                </Table.Th>
                <Table.Th>YouTube</Table.Th>
                <Table.Th>Requests</Table.Th>
                <Table.Th>Last sign-in</Table.Th>
                <Table.Th />
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {(users.data ?? []).map((u) => (
                <UserRowView key={u.id} u={u} me={me.id} />
              ))}
            </Table.Tbody>
          </Table>
        </Table.ScrollContainer>
      )}
    </Stack>
  );
}
