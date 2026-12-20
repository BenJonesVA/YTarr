import {
  ActionIcon,
  Alert,
  Anchor,
  Badge,
  Button,
  Card,
  CopyButton,
  Group,
  List,
  Loader,
  NumberInput,
  PasswordInput,
  Select,
  SimpleGrid,
  Stack,
  Switch,
  Text,
  TextInput,
  Title,
  Tooltip,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { IconCheck, IconCopy, IconPlugConnected, IconRefresh } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import dayjs from "dayjs";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { useMe } from "../auth";
import { usePlexPin } from "../components/usePlexPin";
import { api, post, put, type PlexSection, type PlexSettings, type PlexTest } from "../api";

function Section({
  title,
  extra,
  children,
}: {
  title: string;
  extra?: ReactNode;
  children: ReactNode;
}) {
  return (
    <Card withBorder padding="lg">
      <Group justify="space-between" mb="md">
        <Title order={4}>{title}</Title>
        {extra}
      </Group>
      <Stack>{children}</Stack>
    </Card>
  );
}

const errMsg = (e: unknown) => (e as Error).message;

export function PlexPage() {
  const me = useMe();
  const qc = useQueryClient();
  const plex = useQuery({
    queryKey: ["plex"],
    queryFn: () => api<PlexSettings>("/api/plex"),
  });
  const [form, setForm] = useState<PlexSettings | null>(null);
  const [test, setTest] = useState<PlexTest | null>(null);
  useEffect(() => {
    if (plex.data) setForm({ ...plex.data, token: null });
  }, [plex.data]);

  const choose = (s: PlexSection) =>
    setForm((f) =>
      f
        ? {
            ...f,
            section_id: s.id,
            library_path: s.library_path ?? f.library_path,
          }
        : f,
    );
  const signIn = usePlexPin("/api/plex/pin", () => {
    notifications.show({ color: "teal", message: "Signed in to Plex" });
    qc.invalidateQueries({ queryKey: ["plex"] });
  });
  const save = useMutation({
    mutationFn: (f: PlexSettings) => put<PlexSettings>("/api/plex", f),
    onSuccess: (s) => {
      qc.setQueryData(["plex"], s);
      notifications.show({ color: "teal", message: "Plex settings saved" });
    },
  });
  const tryConnect = useMutation({
    mutationFn: (f: PlexSettings) =>
      post<PlexTest>("/api/plex/test", { url: f.url, token: f.token ?? null }),
    onSuccess: (t) => {
      setTest(t);
      // Keep a library that's already chosen (and its folder); pick the only one otherwise.
      setForm((f) => {
        if (!f || t.sections.some((s) => s.id === f.section_id)) return f;
        const only = t.sections.length === 1 ? t.sections[0] : undefined;
        return only
          ? {
              ...f,
              section_id: only.id,
              library_path: only.library_path ?? f.library_path,
            }
          : f;
      });
    },
  });
  const install = useMutation({
    mutationFn: () => post<{ agent: string | null }>("/api/plex/provider/install"),
    onSuccess: (r) =>
      notifications.show({
        color: "teal",
        message: `Added to Plex. Now set the library's agent to ${r.agent ?? "YTarr"}.`,
      }),
  });
  // List the libraries straight away when a server is already set up.
  const autoConnected = useRef(false);
  useEffect(() => {
    if (plex.data?.url && !autoConnected.current) {
      autoConnected.current = true;
      tryConnect.mutate({ ...plex.data, token: null });
    }
  }, [plex.data, tryConnect]);
  const regenerate = useMutation({
    mutationFn: () => post<PlexSettings>("/api/plex/provider/regenerate"),
    onSuccess: (s) => qc.setQueryData(["plex"], s),
  });
  const syncNow = useMutation({
    mutationFn: () => post("/api/system/jobs/plex_sync/run"),
    onSuccess: () => {
      notifications.show({ message: "Plex sync started" });
      window.setTimeout(() => qc.invalidateQueries({ queryKey: ["plex"] }), 3000);
    },
    onError: (e) => notifications.show({ color: "red", message: errMsg(e) }),
  });

  if (!form || !plex.data) return <Loader />;
  const saved = plex.data;
  const set = <K extends keyof PlexSettings>(k: K, v: PlexSettings[K]) =>
    setForm((f) => (f ? { ...f, [k]: v } : f));
  const { token: _t, ...a } = form;
  const { token: _s, ...b } = { ...saved, token: null };
  const dirty = JSON.stringify(a) !== JSON.stringify(b) || !!form.token;
  const sections = test?.sections ?? [];
  const last = saved.last_sync;

  return (
    <Stack maw={900}>
      <Group justify="space-between">
        <Group gap="sm">
          <Title order={2}>Plex</Title>
          <Badge color={saved.configured ? "teal" : "gray"} variant="light">
            {saved.configured ? "Connected" : "Off"}
          </Badge>
        </Group>
        <Button disabled={!dirty} loading={save.isPending} onClick={() => save.mutate(form)}>
          Save changes
        </Button>
      </Group>
      {save.error && <Alert color="red">{errMsg(save.error)}</Alert>}

      <Section title="Server">
        <Text size="sm" c="dimmed">
          Optional. With a Plex server connected, YTarr asks Plex to scan a channel's folder when
          videos arrive or go, reads what you've watched so cleanup rules can use it, and keeps a
          "Leaving soon" collection in Plex.
        </Text>
        <SimpleGrid cols={{ base: 1, sm: 2 }}>
          <TextInput
            label="Plex URL"
            description="How YTarr reaches Plex"
            placeholder="http://192.168.1.10:32400"
            value={form.url}
            onChange={(e) => set("url", e.currentTarget.value)}
          />
          <PasswordInput
            label="Plex token"
            description={
              saved.token_set ? "A token is saved; type to replace it" : "Sign in, or paste a token"
            }
            placeholder={saved.token_set ? "••••••••" : "X-Plex-Token"}
            value={form.token ?? ""}
            onChange={(e) => set("token", e.currentTarget.value || null)}
          />
        </SimpleGrid>
        <Group>
          <Button variant="default" loading={signIn.waiting} onClick={signIn.start}>
            Sign in with Plex
          </Button>
          <Button
            leftSection={<IconPlugConnected size={16} />}
            disabled={!form.url}
            loading={tryConnect.isPending}
            onClick={() => tryConnect.mutate(form)}
          >
            Connect and list libraries
          </Button>
          {signIn.waiting && (
            <Text size="sm" c="dimmed">
              Waiting for you to approve YTarr in the Plex window…
            </Text>
          )}
        </Group>
        {tryConnect.error && <Alert color="red">{errMsg(tryConnect.error)}</Alert>}
        {test && (
          <Alert color="teal" icon={<IconCheck />}>
            Connected to {test.server.name ?? "Plex"} (version {test.server.version}).{" "}
            {sections.length
              ? ""
              : "It has no TV Shows libraries yet: create one for YTarr's folder."}
          </Alert>
        )}
        <SimpleGrid cols={{ base: 1, sm: 2 }}>
          <Select
            label="TV library with YTarr's videos"
            placeholder={test ? "Pick a library" : "Connect first"}
            data={
              sections.length
                ? sections.map((s) => ({
                    value: s.id,
                    label: `${s.title} (${s.locations.join(", ")})`,
                  }))
                : form.section_id
                  ? [
                      {
                        value: form.section_id,
                        label: `Library ${form.section_id}`,
                      },
                    ]
                  : []
            }
            value={form.section_id}
            onChange={(v) => {
              const s = sections.find((x) => x.id === v);
              if (s) choose(s);
            }}
            allowDeselect={false}
          />
          <TextInput
            label="YTarr's folder, as Plex sees it"
            description={`Where Plex finds YTarr's "${saved.library_subdir}" folder, e.g. /data/${saved.library_subdir}`}
            value={form.library_path}
            onChange={(e) => set("library_path", e.currentTarget.value)}
          />
        </SimpleGrid>
        <Switch
          label="Use Plex"
          checked={form.enabled}
          onChange={(e) => set("enabled", e.currentTarget.checked)}
        />
      </Section>

      <Section
        title="What YTarr does in Plex"
        extra={
          <Button
            size="xs"
            variant="default"
            leftSection={<IconRefresh size={14} />}
            disabled={!saved.configured}
            loading={syncNow.isPending}
            onClick={() => syncNow.mutate()}
          >
            Sync now
          </Button>
        }
      >
        {last && (
          <Text size="sm" c={last.ok ? "dimmed" : "red"}>
            Last sync {dayjs(last.finished_at).fromNow()}: {last.ok ? last.summary : last.error}
          </Text>
        )}
        <Switch
          label="Scan the channel's folder when videos are downloaded or deleted"
          description="Faster than waiting for Plex's own scan. Only that folder is scanned."
          checked={form.scan_after_changes}
          onChange={(e) => set("scan_after_changes", e.currentTarget.checked)}
        />
        <NumberInput
          label="Read watch history every (minutes)"
          description="Plays by the Plex server owner. Cleanup rules can use Watched, play count and days since watched."
          min={5}
          max={1440}
          maw={360}
          value={form.sync_minutes}
          onChange={(v) => set("sync_minutes", Number(v))}
        />
        <Switch
          label='Keep a "Leaving soon" collection'
          description="Videos that cleanup rules will delete, so you can watch them first."
          checked={form.leaving_collection}
          onChange={(e) => set("leaving_collection", e.currentTarget.checked)}
        />
        {form.leaving_collection && (
          <TextInput
            label="Collection name"
            maw={360}
            value={form.collection_name}
            onChange={(e) => set("collection_name", e.currentTarget.value)}
          />
        )}
      </Section>

      <Section title="Signing in to YTarr">
        <Text size="sm" c="dimmed">
          The login page offers Sign in with Plex. The server's owner becomes an admin. People you
          share this Plex server with can join (only once invited, if you choose) and get their own
          recommendations and channel requests.
        </Text>
        <Switch
          label="Let people this Plex server is shared with sign in"
          description="Turn off to keep YTarr to admins. People who already signed in are kept out too."
          checked={form.allow_shared_users}
          onChange={(e) => set("allow_shared_users", e.currentTarget.checked)}
        />
        <Switch
          label="Only people you invite"
          description="New people need an invite from the Users page before they can sign in. People already in YTarr keep their access."
          checked={form.invite_only}
          disabled={!form.allow_shared_users}
          onChange={(e) => set("invite_only", e.currentTarget.checked)}
        />
        <Switch
          label="Sign in with Plex only"
          description={
            me.plex || form.plex_only
              ? "Hides the admin password form. If Plex is ever unreachable, the password works again; to force it back on, start YTarr with YTARR_PASSWORD_LOGIN=1."
              : "Sign in with Plex yourself first (log out, then use Sign in with Plex), so this can't lock you out."
          }
          checked={form.plex_only}
          disabled={!me.plex && !form.plex_only}
          onChange={(e) => set("plex_only", e.currentTarget.checked)}
        />
      </Section>

      <Section title="Metadata provider">
        <Text size="sm" c="dimmed">
          Gives Plex the channel names, descriptions, artwork, upload dates and video descriptions
          YTarr already has, so the library looks like YouTube without any online lookups. Needs a
          Plex Media Server version with custom metadata providers.
        </Text>
        <TextInput
          label="YTarr's address, as Plex sees it"
          description="Leave empty to use the address in your browser. Change it when Plex reaches YTarr differently (e.g. http://ytarr:8484 on a Docker network)."
          placeholder={window.location.origin}
          value={form.ytarr_url}
          onChange={(e) => set("ytarr_url", e.currentTarget.value)}
        />
        <TextInput
          label="Provider URL"
          description="Contains a secret: anyone with it can read your channel and video details."
          readOnly
          value={saved.provider_url}
          rightSection={
            <CopyButton value={saved.provider_url}>
              {({ copied, copy }) => (
                <Tooltip label={copied ? "Copied" : "Copy"}>
                  <ActionIcon variant="subtle" onClick={copy}>
                    {copied ? <IconCheck size={16} /> : <IconCopy size={16} />}
                  </ActionIcon>
                </Tooltip>
              )}
            </CopyButton>
          }
        />
        <Group>
          <Button
            size="xs"
            disabled={!saved.url || dirty}
            loading={install.isPending}
            onClick={() => install.mutate()}
          >
            Add to Plex
          </Button>
          <Button
            size="xs"
            variant="subtle"
            color="red"
            loading={regenerate.isPending}
            onClick={() => {
              if (
                window.confirm(
                  "Make a new URL? Plex stops using the old one until you add the new one.",
                )
              ) {
                regenerate.mutate();
              }
            }}
          >
            Make a new URL
          </Button>
        </Group>
        {install.error && <Alert color="red">{errMsg(install.error)}</Alert>}
        <List type="ordered" size="sm" spacing={4}>
          <List.Item>
            <b>Add to Plex</b> registers the provider and creates a <b>YTarr</b> agent. (By hand: in
            Plex, <b>Settings → Metadata Agents</b>, <b>Add Provider</b> with the URL above, then{" "}
            <b>Add Agent</b> with YTarr as its primary provider.)
          </List.Item>
          <List.Item>
            In Plex, edit the TV library holding YTarr's folder and, under <b>Advanced</b>, set the
            agent to <b>YTarr</b>. A new library can pick it when you create it.
          </List.Item>
          <List.Item>
            <b>Refresh All Metadata</b> for that library.
          </List.Item>
        </List>
        <Text size="xs" c="dimmed">
          Plex must be able to reach YTarr at the address above. See also{" "}
          <Anchor
            size="xs"
            href="https://forums.plex.tv/t/announcement-custom-metadata-providers/934384"
            target="_blank"
          >
            Plex's announcement
          </Anchor>
          .
        </Text>
      </Section>
    </Stack>
  );
}
