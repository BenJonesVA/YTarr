import {
  Alert,
  Anchor,
  Avatar,
  Badge,
  Button,
  Card,
  Center,
  Code,
  CopyButton,
  Divider,
  FileButton,
  Group,
  List,
  Loader,
  Stack,
  Text,
  TextInput,
  Title,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { IconBrandYoutube, IconPuzzle, IconTrash, IconUpload } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import dayjs from "dayjs";
import { useEffect, useState, type ReactNode } from "react";
import { api, del, post, put, type Profile } from "../api";

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <Card withBorder padding="lg" maw={760}>
      <Title order={4} mb="sm">
        {title}
      </Title>
      <Stack>{children}</Stack>
    </Card>
  );
}

/** The connection code the extension takes: this server's address plus the token. */
function connectionCode(token: string): string {
  const json = JSON.stringify({ s: window.location.origin, t: token });
  const b64 = btoa(json).replaceAll("+", "-").replaceAll("/", "_");
  let end = b64.length;
  while (b64[end - 1] === "=") end--; // base64url drops the padding
  return "ytarr:" + b64.slice(0, end);
}

function ExtensionSetup({
  profile: p,
  onChange,
  onError,
}: Readonly<{
  profile: Profile;
  onChange: (p: Profile) => void;
  onError: (e: Error) => void;
}>) {
  const [code, setCode] = useState<string | null>(null);
  const ext = p.extension;
  const pair = useMutation({
    mutationFn: () => post<{ token: string; profile: Profile }>("/api/me/extension"),
    onSuccess: (r) => {
      setCode(connectionCode(r.token));
      onChange(r.profile);
    },
    onError,
  });
  const unpair = useMutation({
    mutationFn: () => del<Profile>("/api/me/extension"),
    onSuccess: (r) => {
      setCode(null);
      onChange(r);
    },
    onError,
  });
  useEffect(() => {
    if (ext.synced_at) setCode(null);
  }, [ext.synced_at]);

  if (ext.paired && ext.synced_at && !code) {
    return (
      <Group>
        <IconPuzzle size={18} />
        <Text size="sm">
          Connected{ext.browser ? ` in ${ext.browser}` : ""} · cookies sent{" "}
          {dayjs(ext.synced_at).fromNow()}
        </Text>
        <Button variant="default" size="xs" onClick={() => pair.mutate()} loading={pair.isPending}>
          Connect another browser
        </Button>
        <Button
          variant="subtle"
          color="red"
          size="xs"
          onClick={() => unpair.mutate()}
          loading={unpair.isPending}
        >
          Disconnect
        </Button>
      </Group>
    );
  }

  return (
    <Stack gap="xs">
      <Text size="sm" c="dimmed">
        It sends your YouTube cookies to YTarr every few hours and whenever you sign in, so they
        never go stale. It also adds a YTarr button to videos on YouTube, to download or request
        them. It reads no other site.
      </Text>
      <List type="ordered" size="sm" spacing={6}>
        <List.Item>
          <Anchor href="/ytarr-extension.zip" download>
            Download the extension
          </Anchor>{" "}
          and unzip it.
          <List size="xs" c="dimmed" withPadding mt={4}>
            <List.Item>
              Chrome, Edge, Brave: open <Code>chrome://extensions</Code>, turn on Developer mode,
              choose Load unpacked and pick the unzipped folder.
            </List.Item>
            <List.Item>
              Firefox: open <Code>about:debugging#/runtime/this-firefox</Code>, choose Load
              Temporary Add-on and pick <Code>manifest.json</Code> (Firefox removes it when it
              restarts).
            </List.Item>
          </List>
        </List.Item>
        <List.Item>Make sure you're signed in to YouTube in that browser.</List.Item>
        <List.Item>
          {code ? (
            <Stack gap={6}>
              <Text size="sm">
                Click the YTarr icon in your browser's toolbar (in Chrome it may be under the
                puzzle-piece menu), choose Connect to YTarr and paste this code. Keep it private: it
                lets that browser update your YouTube cookies and send videos as you.
              </Text>
              <Group gap="xs" wrap="nowrap">
                <Code style={{ wordBreak: "break-all" }}>{code}</Code>
                <CopyButton value={code}>
                  {({ copied, copy }) => (
                    <Button
                      style={{ flexShrink: 0 }}
                      size="xs"
                      variant="light"
                      color={copied ? "teal" : undefined}
                      onClick={copy}
                    >
                      {copied ? "Copied" : "Copy"}
                    </Button>
                  )}
                </CopyButton>
              </Group>
              <Group gap="xs">
                <Loader size="xs" />
                <Text size="xs" c="dimmed">
                  Waiting for the extension…
                </Text>
              </Group>
            </Stack>
          ) : (
            <Button
              size="xs"
              leftSection={<IconPuzzle size={14} />}
              loading={pair.isPending}
              onClick={() => pair.mutate()}
            >
              {ext.paired ? "Make a new connection code" : "Create a connection code"}
            </Button>
          )}
        </List.Item>
      </List>
    </Stack>
  );
}

export function ProfilePage() {
  const qc = useQueryClient();
  const profile = useQuery({
    queryKey: ["profile"],
    queryFn: () => api<Profile>("/api/me/profile"),
    // While a new extension connection waits for its first send, watch for it.
    refetchInterval: (q) => {
      const ext = q.state.data?.extension;
      return ext?.paired && !ext.synced_at ? 3000 : false;
    },
  });
  const [handle, setHandle] = useState("");
  useEffect(() => setHandle(profile.data?.yt_handle ?? ""), [profile.data?.yt_handle]);
  const saved = (p: Profile) => {
    qc.setQueryData(["profile"], p);
    qc.invalidateQueries({ queryKey: ["recommendations"] });
  };
  const onError = (e: Error) => notifications.show({ color: "red", message: e.message });

  const saveHandle = useMutation({
    mutationFn: () => put<Profile>("/api/me/youtube", { handle }),
    onSuccess: (p) => {
      saved(p);
      notifications.show({ color: "teal", message: p.yt_handle ? "Saved" : "Removed" });
    },
    onError,
  });
  const upload = useMutation({
    mutationFn: (file: File) => {
      const body = new FormData();
      body.append("file", file);
      return api<Profile>("/api/me/youtube/cookies", { method: "POST", body });
    },
    onSuccess: (p) => {
      saved(p);
      notifications.show({
        color: "teal",
        message: "YouTube account connected. Refresh For you to use it.",
      });
    },
    onError,
  });
  const removeCookies = useMutation({
    mutationFn: () => del<Profile>("/api/me/youtube/cookies"),
    onSuccess: saved,
    onError,
  });

  if (profile.isPending) {
    return (
      <Center p="xl">
        <Loader />
      </Center>
    );
  }
  if (!profile.data) return <Alert color="red">Couldn't load your profile.</Alert>;
  const p = profile.data;

  return (
    <Stack>
      <Group>
        <Avatar src={p.thumb} size={56} radius="xl">
          {p.name.slice(0, 1).toUpperCase()}
        </Avatar>
        <div>
          <Title order={2}>{p.name}</Title>
          <Group gap={6}>
            <Badge variant="light">{p.role_name}</Badge>
            {p.plex && (
              <Badge variant="light" color="yellow">
                Plex
              </Badge>
            )}
            {p.role !== "admin" && p.permissions.includes("auto_approve") && (
              <Badge variant="light" color="teal">
                Requests added automatically
              </Badge>
            )}
          </Group>
        </div>
      </Group>

      <Section title="Your YouTube channel">
        <Text size="sm" c="dimmed">
          Your own YouTube @handle. YTarr looks at your public playlists for channels you like.
          Nothing is posted or changed on YouTube.
        </Text>
        <Group align="flex-end">
          <TextInput
            label="@handle or channel link"
            placeholder="@yourname"
            leftSection={<IconBrandYoutube size={16} />}
            value={handle}
            onChange={(e) => setHandle(e.currentTarget.value)}
            w={320}
          />
          <Button
            variant="default"
            loading={saveHandle.isPending}
            disabled={handle === (p.yt_handle ?? "")}
            onClick={() => saveHandle.mutate()}
          >
            {handle || !p.yt_handle ? "Save" : "Remove"}
          </Button>
        </Group>
        {p.yt_channel_id && (
          <Anchor
            size="sm"
            href={`https://www.youtube.com/channel/${p.yt_channel_id}`}
            target="_blank"
            rel="noreferrer"
          >
            Open your channel
          </Anchor>
        )}
      </Section>

      <Section title="YouTube's recommendations for you">
        <Text size="sm">
          YouTube only shows your Home feed, subscriptions, liked videos and history to you, signed
          in. To use them, YTarr needs your YouTube sign-in cookies. It keeps them encrypted, uses
          them only to read those feeds (never to download), and you can remove them here at any
          time.
        </Text>
        {p.yt_feed_error && (
          <Alert color="orange" title="Your YouTube cookies need attention">
            {p.yt_feed_error}
          </Alert>
        )}
        <Group>
          {p.yt_cookies ? (
            <Badge color="teal" variant="light" size="lg">
              Connected
              {p.yt_feed_ok_at ? ` · last read ${dayjs(p.yt_feed_ok_at).fromNow()}` : ""}
            </Badge>
          ) : (
            <Badge color="gray" variant="light" size="lg">
              Not connected
            </Badge>
          )}
          {p.yt_cookies && (
            <Button
              variant="subtle"
              color="red"
              leftSection={<IconTrash size={16} />}
              loading={removeCookies.isPending}
              onClick={() => removeCookies.mutate()}
            >
              Remove cookies
            </Button>
          )}
        </Group>

        <Divider label="Easiest: the YTarr browser extension" labelPosition="left" />
        <ExtensionSetup profile={p} onChange={saved} onError={onError} />

        <Divider label="Or upload a cookies.txt file" labelPosition="left" />
        <Text size="sm" c="dimmed">
          Export youtube.com cookies with an extension such as “Get cookies.txt LOCALLY”. They last
          longest if you export them from a private window and then close it without signing out.
          Uploaded cookies expire: when they do, upload a fresh export.
        </Text>
        <Group>
          <FileButton onChange={(f) => f && upload.mutate(f)} accept=".txt,text/plain">
            {(props) => (
              <Button
                {...props}
                variant="default"
                leftSection={<IconUpload size={16} />}
                loading={upload.isPending}
              >
                Upload cookies.txt
              </Button>
            )}
          </FileButton>
          {upload.isPending && (
            <Text size="xs" c="dimmed">
              Checking the cookies with YouTube…
            </Text>
          )}
        </Group>
      </Section>

      <Section title="Plex">
        <Text size="sm" c="dimmed">
          {p.plex
            ? p.plex_history
              ? "What you watch in Plex shapes your recommendations and the Up next list."
              : "Once you watch YTarr videos in Plex, they'll shape your recommendations."
            : "You signed in with a password, so YTarr can't tell which Plex plays are yours. Sign in with Plex to use your watch history."}
        </Text>
      </Section>
    </Stack>
  );
}
