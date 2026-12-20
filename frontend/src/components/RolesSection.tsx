import {
  ActionIcon,
  Badge,
  Button,
  Card,
  Checkbox,
  Group,
  Modal,
  Stack,
  Table,
  Text,
  TextInput,
  Title,
  Tooltip,
} from "@mantine/core";
import { useDisclosure } from "@mantine/hooks";
import { notifications } from "@mantine/notifications";
import { IconPencil, IconPlus, IconTrash } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, del, post, put, type CustomRole, type RolesState } from "../api";
import type { Perm } from "../auth";

export function useRoles() {
  return useQuery({ queryKey: ["roles"], queryFn: () => api<RolesState>("/api/roles") });
}

const onError = (e: Error) => notifications.show({ color: "red", message: e.message });

function RoleModal({
  role,
  catalog,
  opened,
  onClose,
}: {
  /** The role to edit, or null for a new one. */
  role: CustomRole | null;
  catalog: RolesState["catalog"];
  opened: boolean;
  onClose: () => void;
}) {
  const qc = useQueryClient();
  const [name, setName] = useState(role?.name ?? "");
  const [perms, setPerms] = useState<Perm[]>(role?.permissions ?? []);
  const save = useMutation({
    mutationFn: () => {
      const body = { name: name.trim(), permissions: perms };
      return role ? put(`/api/roles/${role.id}`, body) : post("/api/roles", body);
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["roles"] });
      qc.invalidateQueries({ queryKey: ["users"] });
      onClose();
    },
    onError,
  });
  return (
    <Modal opened={opened} onClose={onClose} title={role ? `Edit ${role.name}` : "New role"}>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (name.trim()) save.mutate();
        }}
      >
        <Stack>
          <TextInput
            label="Name"
            placeholder="e.g. Family"
            value={name}
            onChange={(e) => setName(e.currentTarget.value)}
            maxLength={40}
            data-autofocus
          />
          <Text size="sm" c="dimmed">
            Everyone can watch, browse channels and ask for new ones. Tick what else this role can
            do. Settings, users, Plex and the System page stay with admins.
          </Text>
          <Checkbox.Group value={perms} onChange={(v) => setPerms(v as Perm[])}>
            <Stack gap="sm">
              {catalog.map((p) => (
                <Checkbox key={p.key} value={p.key} label={p.label} description={p.description} />
              ))}
            </Stack>
          </Checkbox.Group>
          <Group justify="flex-end">
            <Button variant="default" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" loading={save.isPending} disabled={!name.trim()}>
              {role ? "Save" : "Create role"}
            </Button>
          </Group>
        </Stack>
      </form>
    </Modal>
  );
}

function DeleteRole({ role }: { role: CustomRole }) {
  const qc = useQueryClient();
  const [opened, { open, close }] = useDisclosure(false);
  const remove = useMutation({
    mutationFn: () => del(`/api/roles/${role.id}`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["roles"] });
      qc.invalidateQueries({ queryKey: ["users"] });
      close();
    },
    onError,
  });
  return (
    <>
      <Tooltip label="Delete">
        <ActionIcon variant="subtle" color="red" aria-label={`Delete ${role.name}`} onClick={open}>
          <IconTrash size={16} />
        </ActionIcon>
      </Tooltip>
      <Modal opened={opened} onClose={close} title={`Delete the ${role.name} role?`}>
        <Stack>
          <Text size="sm">
            {role.users
              ? `${role.users === 1 ? "The person" : `The ${role.users} people`} with this role become regular users.`
              : "Nobody has this role."}
          </Text>
          <Group justify="flex-end">
            <Button variant="default" onClick={close}>
              Cancel
            </Button>
            <Button color="red" loading={remove.isPending} onClick={() => remove.mutate()}>
              Delete
            </Button>
          </Group>
        </Stack>
      </Modal>
    </>
  );
}

/** The roles people can have: the two built-in ones and the admin's own. */
export function RolesSection() {
  const roles = useRoles();
  const [editing, setEditing] = useState<CustomRole | null>(null);
  const [opened, { open, close }] = useDisclosure(false);
  const catalog = roles.data?.catalog ?? [];
  const label = (k: Perm) => catalog.find((p) => p.key === k)?.label ?? k;
  const edit = (r: CustomRole | null) => {
    setEditing(r);
    open();
  };
  const builtIn = (name: string, what: string) => (
    <Table.Tr>
      <Table.Td>
        <Text size="sm" fw={500}>
          {name}
        </Text>
      </Table.Td>
      <Table.Td>
        <Text size="sm" c="dimmed">
          {what}
        </Text>
      </Table.Td>
      <Table.Td />
      <Table.Td />
    </Table.Tr>
  );
  return (
    <Card withBorder padding="lg">
      <Group justify="space-between" align="flex-start" mb="sm">
        <div>
          <Title order={4}>Roles</Title>
          <Text size="sm" c="dimmed">
            Make a role to let someone do more without making them an admin.
          </Text>
        </div>
        <Button
          variant="default"
          leftSection={<IconPlus size={16} />}
          onClick={() => edit(null)}
          disabled={!roles.data}
        >
          New role
        </Button>
      </Group>
      <Table.ScrollContainer minWidth={560}>
        <Table verticalSpacing="sm">
          <Table.Thead>
            <Table.Tr>
              <Table.Th>Role</Table.Th>
              <Table.Th>Can</Table.Th>
              <Table.Th>People</Table.Th>
              <Table.Th w={80} />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {builtIn("Admin", "Everything")}
            {builtIn("User", "Watch, browse channels and ask for new ones")}
            {(roles.data?.roles ?? []).map((r) => (
              <Table.Tr key={r.id}>
                <Table.Td>
                  <Text size="sm" fw={500}>
                    {r.name}
                  </Text>
                </Table.Td>
                <Table.Td>
                  {r.permissions.length ? (
                    <Group gap={4}>
                      {r.permissions.map((p) => (
                        <Badge key={p} size="sm" variant="light" style={{ textTransform: "none" }}>
                          {label(p)}
                        </Badge>
                      ))}
                    </Group>
                  ) : (
                    <Text size="sm" c="dimmed">
                      Same as User
                    </Text>
                  )}
                </Table.Td>
                <Table.Td>
                  <Text size="sm" c="dimmed">
                    {r.users || "—"}
                  </Text>
                </Table.Td>
                <Table.Td>
                  <Group gap={4} wrap="nowrap">
                    <Tooltip label="Edit">
                      <ActionIcon
                        variant="subtle"
                        color="gray"
                        aria-label={`Edit ${r.name}`}
                        onClick={() => edit(r)}
                      >
                        <IconPencil size={16} />
                      </ActionIcon>
                    </Tooltip>
                    <DeleteRole role={r} />
                  </Group>
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      </Table.ScrollContainer>
      {opened && (
        <RoleModal
          key={editing?.id ?? "new"}
          role={editing}
          catalog={catalog}
          opened={opened}
          onClose={close}
        />
      )}
    </Card>
  );
}
