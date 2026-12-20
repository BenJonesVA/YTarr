import {
  Alert,
  Anchor,
  Avatar,
  Badge,
  Button,
  Card,
  Center,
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
import { IconBrandYoutube, IconTrash, IconUpload } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import dayjs from "dayjs";
import { useEffect, useState, type ReactNode } from "react";
import { api, del, put, type Profile } from "../api";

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
            <Badge variant="light">{p.role === "admin" ? "Admin" : "User"}</Badge>
            {p.plex && (
              <Badge variant="light" color="yellow">
                Plex
              </Badge>
            )}
            {p.role !== "admin" && p.auto_approve && (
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
          YouTube only shows your Home feed, subscriptions and watch history to you, signed in. To
          use them, export your YouTube cookies from a browser where you're signed in and upload the
          file here.
        </Text>
        <List size="sm" spacing={4} c="dimmed">
          <List.Item>
            Use an extension such as “Get cookies.txt LOCALLY” on youtube.com and save the file.
          </List.Item>
          <List.Item>
            YTarr keeps only the YouTube and Google cookies from it, encrypted, and uses them only
            to read your feeds, never to download.
          </List.Item>
          <List.Item>
            They let YTarr act as your Google account on YouTube. Consider a separate browser
            profile, and remove them here at any time.
          </List.Item>
          <List.Item>Cookies expire: when they do, upload a fresh export.</List.Item>
        </List>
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
          <FileButton onChange={(f) => f && upload.mutate(f)} accept=".txt,text/plain">
            {(props) => (
              <Button
                {...props}
                variant="default"
                leftSection={<IconUpload size={16} />}
                loading={upload.isPending}
              >
                {p.yt_cookies ? "Upload new cookies" : "Upload cookies.txt"}
              </Button>
            )}
          </FileButton>
          {p.yt_cookies && (
            <Button
              variant="subtle"
              color="red"
              leftSection={<IconTrash size={16} />}
              loading={removeCookies.isPending}
              onClick={() => removeCookies.mutate()}
            >
              Remove
            </Button>
          )}
        </Group>
        {upload.isPending && (
          <Text size="xs" c="dimmed">
            Checking the cookies with YouTube…
          </Text>
        )}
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
