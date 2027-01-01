import {
  Alert,
  Anchor,
  Avatar,
  Badge,
  Button,
  Card,
  Center,
  Divider,
  FileButton,
  Group,
  Loader,
  Stack,
  Text,
  TextInput,
  Title,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { IconBrandYoutube, IconTrash, IconUpload } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import dayjs from "dayjs";
import { useEffect, useState, type ReactNode } from "react";
import { api, del, put, type Profile } from "../api";
import { AccountSecurity } from "../components/AccountSecurity";
import { ExtensionSetup } from "../components/ExtensionSetup";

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

export function ProfilePage() {
  const qc = useQueryClient();
  const profile = useQuery({
    queryKey: ["profile"],
    queryFn: () => api<Profile>("/api/me/profile"),
    // While a new extension connection waits for its first call, watch for it.
    refetchInterval: (q) => {
      const ext = q.state.data?.extension;
      return ext?.pending || (ext?.paired && !ext.synced_at) ? 3000 : false;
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

        <Divider id="extension" label="Easiest: the YTarr browser extension" labelPosition="left" />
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

      <Section title="Sign-in">
        <AccountSecurity password={p.password} />
      </Section>
    </Stack>
  );
}
