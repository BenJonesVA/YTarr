import {
  ActionIcon,
  Alert,
  Anchor,
  Badge,
  Button,
  Card,
  Center,
  Checkbox,
  Group,
  Loader,
  Modal,
  Select,
  Stack,
  Switch,
  Text,
  TextInput,
  Title,
  Tooltip,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { IconBell, IconPencil, IconPlus, IconSend, IconTrash } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, del, patch, post, type Notifier, type NotifierList } from "../api";
import { ago } from "../format";

const APPRISE = "https://github.com/caronc/apprise/wiki";
const SHORT: Record<string, string> = {
  download: "New videos",
  failed: "Failures",
  request: "Requests",
  cleanup: "Cleanup",
  health: "Problems",
  users: "New users",
  updates: "Updates",
};

const SERVICES: { value: string; label: string; example: string; help: string }[] = [
  {
    value: "discord",
    label: "Discord",
    example: "https://discord.com/api/webhooks/…",
    help: "In Discord: Server Settings → Integrations → Webhooks → New Webhook → Copy Webhook URL. Paste it as it is.",
  },
  {
    value: "ntfy",
    label: "ntfy",
    example: "https://ntfy.sh/your-topic",
    help: "Your topic on ntfy.sh. On your own ntfy server, use ntfys://your.server/topic (ntfy:// without HTTPS).",
  },
  {
    value: "telegram",
    label: "Telegram",
    example: "tgram://bot-token/chat-id",
    help: "Make a bot with @BotFather for the token. Message the bot once, then get your chat id from @userinfobot.",
  },
  {
    value: "email",
    label: "Email",
    example: "mailtos://you:app-password@gmail.com",
    help: "Gmail, Outlook and Yahoo work like this, with an app password. Other mail servers: mailtos://user:password@your.server?to=you@example.com",
  },
  {
    value: "gotify",
    label: "Gotify",
    example: "gotifys://your.server/app-token",
    help: "Create an application in Gotify and use its token (gotify:// without HTTPS).",
  },
  {
    value: "pushover",
    label: "Pushover",
    example: "pover://user-key@app-token",
    help: "Your user key from the Pushover dashboard, and an application's API token.",
  },
  {
    value: "slack",
    label: "Slack",
    example: "https://hooks.slack.com/services/…",
    help: "Create an incoming webhook in Slack and paste its URL.",
  },
  {
    value: "other",
    label: "Something else",
    example: "service://…",
    help: "Any of the 100+ services Apprise supports, written as an Apprise URL.",
  },
];

interface Form {
  service: string;
  name: string;
  url: string;
  events: string[];
}

function NotifierModal({
  editing,
  list,
  onClose,
}: Readonly<{ editing: Notifier | "new"; list: NotifierList; onClose: () => void }>) {
  const qc = useQueryClient();
  const isNew = editing === "new";
  const [form, setForm] = useState<Form>(
    isNew
      ? { service: "discord", name: "Discord", url: "", events: list.defaults }
      : { service: "other", name: editing.name, url: "", events: editing.events },
  );
  const [test, setTest] = useState<{ ok: boolean; error: string | null } | null>(null);
  const svc = SERVICES.find((s) => s.value === form.service) ?? SERVICES[SERVICES.length - 1];
  const set = (p: Partial<Form>) => {
    setForm((f) => ({ ...f, ...p }));
    setTest(null);
  };

  const save = useMutation({
    mutationFn: () =>
      isNew
        ? post("/api/notifications", { name: form.name, url: form.url, events: form.events })
        : patch(`/api/notifications/${editing.id}`, {
            name: form.name,
            events: form.events,
            ...(form.url.trim() ? { url: form.url } : {}),
          }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["notifications"] });
      onClose();
    },
  });
  const sendTest = useMutation({
    mutationFn: () =>
      post<{ ok: boolean; error: string | null }>(
        "/api/notifications/test",
        form.url.trim() ? { url: form.url } : { id: isNew ? null : editing.id },
      ),
    onSuccess: setTest,
    onError: (e) => setTest({ ok: false, error: (e as Error).message }),
  });

  return (
    <Modal
      opened
      onClose={onClose}
      title={isNew ? "Add a notification" : `Edit ${editing.name}`}
      size="lg"
    >
      <Stack>
        {isNew && (
          <Select
            label="Service"
            data={SERVICES.map(({ value, label }) => ({ value, label }))}
            value={form.service}
            allowDeselect={false}
            onChange={(v) => {
              const next = SERVICES.find((s) => s.value === v);
              set({
                service: v ?? "other",
                name: next && next.value !== "other" ? next.label : form.name,
              });
            }}
          />
        )}
        <TextInput
          label="Name"
          value={form.name}
          onChange={(e) => set({ name: e.currentTarget.value })}
          required
        />
        <TextInput
          label="URL"
          placeholder={isNew ? svc.example : (editing.url ?? "")}
          description={
            isNew ? (
              <>
                {svc.help}{" "}
                <Anchor href={APPRISE} target="_blank" rel="noreferrer" size="xs">
                  All services and URL formats
                </Anchor>
              </>
            ) : (
              "Leave empty to keep the saved URL."
            )
          }
          value={form.url}
          onChange={(e) => set({ url: e.currentTarget.value })}
          required={isNew}
          autoComplete="off"
          spellCheck={false}
        />
        <Checkbox.Group
          label="Send a notification when"
          value={form.events}
          onChange={(events) => set({ events })}
        >
          <Stack gap={6} mt={6}>
            {list.events.map((e) => (
              <Checkbox key={e.id} value={e.id} label={e.label} />
            ))}
          </Stack>
        </Checkbox.Group>
        {test && (
          <Alert color={test.ok ? "teal" : "red"}>
            {test.ok ? "Sent. Check that it arrived." : `Didn't send: ${test.error}`}
          </Alert>
        )}
        {save.error && <Alert color="red">{(save.error as Error).message}</Alert>}
        <Group justify="space-between">
          <Button
            variant="default"
            leftSection={<IconSend size={16} />}
            loading={sendTest.isPending}
            disabled={isNew && !form.url.trim()}
            onClick={() => sendTest.mutate()}
          >
            Send a test
          </Button>
          <Button
            loading={save.isPending}
            disabled={!form.name.trim() || (isNew && !form.url.trim())}
            onClick={() => save.mutate()}
          >
            Save
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}

function NotifierCard({
  n,
  labels,
  onEdit,
}: Readonly<{ n: Notifier; labels: Record<string, string>; onEdit: () => void }>) {
  const qc = useQueryClient();
  const refresh = () => qc.invalidateQueries({ queryKey: ["notifications"] });
  const toggle = useMutation({
    mutationFn: (enabled: boolean) => patch(`/api/notifications/${n.id}`, { enabled }),
    onSuccess: refresh,
  });
  const remove = useMutation({
    mutationFn: () => del(`/api/notifications/${n.id}`),
    onSuccess: refresh,
  });
  const test = useMutation({
    mutationFn: () =>
      post<{ ok: boolean; error: string | null }>("/api/notifications/test", { id: n.id }),
    onSuccess: (r) =>
      notifications.show(
        r.ok
          ? { color: "teal", message: `Test sent to ${n.name}` }
          : { color: "red", message: `Didn't send: ${r.error}` },
      ),
  });
  return (
    <Card withBorder padding="lg">
      <Group justify="space-between" align="flex-start" wrap="nowrap">
        <Stack gap={4} style={{ minWidth: 0 }}>
          <Group gap="xs">
            <Text fw={600}>{n.name}</Text>
            {n.service && (
              <Badge variant="light" color="gray">
                {n.service}
              </Badge>
            )}
          </Group>
          <Text size="sm" c="dimmed" ff="monospace" truncate>
            {n.url}
          </Text>
          <Group gap={4} mt={4}>
            {n.events.length ? (
              n.events.map((e) => (
                <Tooltip key={e} label={labels[e] ?? e}>
                  <Badge size="sm" variant="outline">
                    {SHORT[e] ?? e}
                  </Badge>
                </Tooltip>
              ))
            ) : (
              <Text size="sm" c="dimmed">
                No events chosen
              </Text>
            )}
          </Group>
          <Text size="xs" c="dimmed" mt={4}>
            Last sent {ago(n.last_sent_at)}
          </Text>
        </Stack>
        <Group gap="xs" wrap="nowrap">
          <Switch
            checked={n.enabled}
            onChange={(e) => toggle.mutate(e.currentTarget.checked)}
            aria-label={`Send to ${n.name}`}
          />
          <Tooltip label="Send a test">
            <ActionIcon
              variant="default"
              loading={test.isPending}
              onClick={() => test.mutate()}
              aria-label="Send a test"
            >
              <IconSend size={16} />
            </ActionIcon>
          </Tooltip>
          <Tooltip label="Edit">
            <ActionIcon variant="default" onClick={onEdit} aria-label="Edit">
              <IconPencil size={16} />
            </ActionIcon>
          </Tooltip>
          <Tooltip label="Remove">
            <ActionIcon
              variant="default"
              color="red"
              loading={remove.isPending}
              onClick={() => remove.mutate()}
              aria-label="Remove"
            >
              <IconTrash size={16} />
            </ActionIcon>
          </Tooltip>
        </Group>
      </Group>
      {n.last_error && (
        <Alert color="red" mt="md" title="The last notification didn't go through">
          {n.last_error}
        </Alert>
      )}
    </Card>
  );
}

export function NotificationsPage() {
  const list = useQuery({
    queryKey: ["notifications"],
    queryFn: () => api<NotifierList>("/api/notifications"),
  });
  const [editing, setEditing] = useState<Notifier | "new" | null>(null);

  if (!list.data) {
    return (
      <Center p="xl">
        <Loader />
      </Center>
    );
  }
  const labels = Object.fromEntries(list.data.events.map((e) => [e.id, e.label]));
  return (
    <Stack>
      <Group justify="space-between">
        <Title order={2}>Notifications</Title>
        <Button leftSection={<IconPlus size={16} />} onClick={() => setEditing("new")}>
          Add
        </Button>
      </Group>
      <Text c="dimmed" size="sm">
        Get told about new videos, failed downloads, channel requests, cleanups and problems, in
        Discord, ntfy, Telegram, email, Gotify, Pushover, Slack or{" "}
        <Anchor href={APPRISE} target="_blank" rel="noreferrer" size="sm">
          100+ other services
        </Anchor>{" "}
        (through Apprise). Bursts are grouped into one message.
      </Text>
      {list.data.notifiers.length === 0 ? (
        <Card withBorder padding="xl">
          <Stack align="center" gap="xs">
            <IconBell size={32} stroke={1.5} />
            <Text>Nothing set up yet.</Text>
            <Button variant="light" onClick={() => setEditing("new")}>
              Add a notification
            </Button>
          </Stack>
        </Card>
      ) : (
        list.data.notifiers.map((n) => (
          <NotifierCard key={n.id} n={n} labels={labels} onEdit={() => setEditing(n)} />
        ))
      )}
      {editing && (
        <NotifierModal editing={editing} list={list.data} onClose={() => setEditing(null)} />
      )}
    </Stack>
  );
}
