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
  TextInput,
  Title,
  Tooltip,
} from "@mantine/core";
import { useDisclosure } from "@mantine/hooks";
import { notifications } from "@mantine/notifications";
import { IconTrash, IconUserPlus } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import dayjs from "dayjs";
import { useState } from "react";
import { Link } from "react-router";
import { api, del, patch, post, type PlexFriend, type PlexSettings, type UserRow } from "../api";
import { useMe } from "../auth";
import { RolesSection, useRoles } from "../components/RolesSection";

/** The role picker's choices: the built-in roles, then the admin's own. */
function useRoleOptions() {
  const roles = useRoles();
  return [
    { value: "admin", label: "Admin" },
    { value: "user", label: "User" },
    ...(roles.data?.roles ?? []).map((r) => ({ value: `role:${r.id}`, label: r.name })),
  ];
}

const roleValue = (u: Pick<UserRow, "role" | "role_id">) =>
  u.role === "admin" ? "admin" : u.role_id ? `role:${u.role_id}` : "user";

/** The API body for a choice from the role picker. */
function roleBody(v: string): { role: UserRow["role"]; role_id: number | null } {
  if (v === "admin") return { role: "admin", role_id: null };
  return { role: "user", role_id: v.startsWith("role:") ? Number(v.slice(5)) : null };
}

function UserRowView({
  u,
  me,
  roleOptions,
}: {
  u: UserRow;
  me: number;
  roleOptions: { value: string; label: string }[];
}) {
  const qc = useQueryClient();
  // Their role may already add their requests on its own.
  const roles = useRoles();
  const roleApproves =
    u.role === "admin" ||
    !!roles.data?.roles.find((r) => r.id === u.role_id)?.permissions.includes("auto_approve");
  const [confirm, { open, close }] = useDisclosure(false);
  const onError = (e: Error) => notifications.show({ color: "red", message: e.message });
  const update = useMutation({
    mutationFn: (body: Partial<Pick<UserRow, "role" | "role_id" | "auto_approve">>) =>
      patch(`/api/users/${u.id}`, body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["users"] });
      qc.invalidateQueries({ queryKey: ["roles"] });
      if (u.id === me) qc.invalidateQueries({ queryKey: ["auth"] });
    },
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
              {u.invited
                ? `Invited${u.invited_at ? " " + dayjs(u.invited_at).fromNow() : ""}, hasn't signed in yet`
                : u.plex_owner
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
          w={150}
          allowDeselect={false}
          value={roleValue(u)}
          data={roleOptions}
          aria-label={`Role for ${u.name}`}
          onChange={(v) => v && update.mutate(roleBody(v))}
        />
      </Table.Td>
      <Table.Td>
        {roleApproves ? (
          <Text size="sm" c="dimmed">
            {u.role === "admin" ? "Always" : `Yes, by ${u.role_name}`}
          </Text>
        ) : (
          <Switch
            checked={u.auto_approve}
            onChange={(e) => update.mutate({ auto_approve: e.currentTarget.checked })}
            aria-label="Add their requests without review"
          />
        )}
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
          {u.last_login_at ? dayjs(u.last_login_at).fromNow() : u.invited ? "invited" : "never"}
        </Text>
      </Table.Td>
      <Table.Td>
        {u.id !== me && (
          <>
            <Tooltip label={u.invited ? "Cancel invite" : "Remove"}>
              <ActionIcon variant="subtle" color="red" aria-label="Remove user" onClick={open}>
                <IconTrash size={16} />
              </ActionIcon>
            </Tooltip>
            <Modal
              opened={confirm}
              onClose={close}
              title={u.invited ? `Cancel the invite for ${u.name}?` : `Remove ${u.name}?`}
            >
              <Stack>
                <Text size="sm">
                  {u.invited
                    ? "They won't be able to sign in unless you invite them again."
                    : "Their requests, recommendations and saved YouTube cookies are deleted. If YTarr isn't invite-only and they can still open your Plex server, they can sign in again as a new user."}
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

function InviteModal({ opened, onClose }: Readonly<{ opened: boolean; onClose: () => void }>) {
  const qc = useQueryClient();
  const [who, setWho] = useState("");
  const [autoApprove, setAutoApprove] = useState(false);
  const [role, setRole] = useState("user");
  const roleOptions = useRoleOptions();
  const friends = useQuery({
    queryKey: ["plex-friends"],
    queryFn: () => api<PlexFriend[]>("/api/users/plex-friends"),
    enabled: opened,
  });
  const invite = useMutation({
    mutationFn: (body: { plex: string; plex_id?: number }) =>
      post("/api/users/invite", { ...body, ...roleBody(role), auto_approve: autoApprove }),
    onSuccess: (_r, body) => {
      notifications.show({ color: "teal", message: `Invited ${body.plex}` });
      setWho("");
      qc.invalidateQueries({ queryKey: ["users"] });
      qc.invalidateQueries({ queryKey: ["plex-friends"] });
    },
    onError: (e: Error) => notifications.show({ color: "red", message: e.message }),
  });
  return (
    <Modal opened={opened} onClose={onClose} title="Invite someone" size="lg">
      <Stack>
        <Text size="sm" c="dimmed">
          They sign in with Plex as usual; the invite lets them in. They still need access to your
          Plex server.
        </Text>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (who.trim()) invite.mutate({ plex: who.trim() });
          }}
        >
          <Group align="flex-end">
            <TextInput
              label="Plex username or email"
              placeholder="their-plex-name or name@example.com"
              value={who}
              onChange={(e) => setWho(e.currentTarget.value)}
              style={{ flex: 1 }}
            />
            <Button type="submit" loading={invite.isPending} disabled={!who.trim()}>
              Invite
            </Button>
          </Group>
        </form>
        <Group align="center">
          <Select
            label="Role"
            w={180}
            allowDeselect={false}
            value={role}
            data={roleOptions}
            onChange={(v) => v && setRole(v)}
          />
          <Switch
            mt={24}
            label="Add their channel requests without review"
            checked={autoApprove || role === "admin"}
            disabled={role === "admin"}
            onChange={(e) => setAutoApprove(e.currentTarget.checked)}
          />
        </Group>
        <Title order={5}>People you share Plex with</Title>
        {friends.isPending ? (
          <Loader size="sm" />
        ) : friends.error ? (
          <Text size="sm" c="dimmed">
            {(friends.error as Error).message}
          </Text>
        ) : (friends.data ?? []).length === 0 ? (
          <Text size="sm" c="dimmed">
            Nobody to pick from: share your Plex server with someone, or connect Plex on the Plex
            page.
          </Text>
        ) : (
          <Stack gap={6} mah={320} style={{ overflowY: "auto" }}>
            {(friends.data ?? []).map((f) => (
              <Group key={f.id} justify="space-between" wrap="nowrap">
                <Group gap="sm" wrap="nowrap">
                  <Avatar src={f.thumb} size={28} radius="xl">
                    {f.username.slice(0, 1).toUpperCase()}
                  </Avatar>
                  <div>
                    <Text size="sm">{f.username}</Text>
                    {f.email && (
                      <Text size="xs" c="dimmed">
                        {f.email}
                      </Text>
                    )}
                  </div>
                </Group>
                {f.status ? (
                  <Badge variant="light" color={f.status === "joined" ? "teal" : "gray"}>
                    {f.status === "joined" ? "In YTarr" : "Invited"}
                  </Badge>
                ) : (
                  <Button
                    size="xs"
                    variant="light"
                    loading={invite.isPending && invite.variables?.plex_id === f.id}
                    onClick={() => invite.mutate({ plex: f.username, plex_id: f.id })}
                  >
                    Invite
                  </Button>
                )}
              </Group>
            ))}
          </Stack>
        )}
      </Stack>
    </Modal>
  );
}

export function UsersPage() {
  const me = useMe();
  const roleOptions = useRoleOptions();
  const [inviting, { open: openInvite, close: closeInvite }] = useDisclosure(false);
  const users = useQuery({ queryKey: ["users"], queryFn: () => api<UserRow[]>("/api/users") });
  const plex = useQuery({ queryKey: ["plex"], queryFn: () => api<PlexSettings>("/api/plex") });
  const inviteOnly = plex.data ? plex.data.allow_shared_users && plex.data.invite_only : false;
  return (
    <Stack>
      <Group justify="space-between" align="flex-start">
        <div>
          <Title order={2}>Users</Title>
          <Text size="sm" c="dimmed">
            {inviteOnly
              ? "YTarr is invite-only: people your Plex server is shared with can sign in once you invite them."
              : "Anyone your Plex server is shared with can sign in with Plex."}{" "}
            Everyone gets their own recommendations; admins can do everything, and roles let you
            give others more. Change who can sign in on the{" "}
            <Anchor component={Link} to="/plex" inherit>
              Plex page
            </Anchor>
            .
          </Text>
        </div>
        <Button leftSection={<IconUserPlus size={16} />} onClick={openInvite}>
          Invite
        </Button>
      </Group>
      <InviteModal opened={inviting} onClose={closeInvite} />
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
                <UserRowView key={u.id} u={u} me={me.id} roleOptions={roleOptions} />
              ))}
            </Table.Tbody>
          </Table>
        </Table.ScrollContainer>
      )}
      <RolesSection />
    </Stack>
  );
}
