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
  SimpleGrid,
  Stack,
  Text,
  Title,
  Tooltip,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { IconPlus, IconRefresh, IconX } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import dayjs from "dayjs";
import { Link } from "react-router";
import { api, post, type Recommendation, type Recommendations } from "../api";
import { useIsAdmin } from "../auth";
import { useRequestChannel } from "../components/RequestChannelModal";
import { duration } from "../format";

function RecCard({ rec, admin }: { rec: Recommendation; admin: boolean }) {
  const qc = useQueryClient();
  const request = useRequestChannel();
  const dismiss = useMutation({
    mutationFn: () => post(`/api/recommendations/${rec.id}/dismiss`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["recommendations"] }),
  });
  const yt = `https://www.youtube.com/channel/${rec.channel_id}`;
  return (
    <Card withBorder padding="md">
      <Stack gap="sm" h="100%">
        <Group wrap="nowrap" align="flex-start" justify="space-between">
          <Group wrap="nowrap" gap="sm">
            <Avatar src={rec.thumb_url} size={52} radius={52} alt="">
              {rec.name.slice(0, 1)}
            </Avatar>
            <div style={{ minWidth: 0 }}>
              <Anchor href={yt} target="_blank" rel="noreferrer" fw={600} lineClamp={1} c="bright">
                {rec.name}
              </Anchor>
              {rec.handle && (
                <Text size="xs" c="dimmed">
                  {rec.handle}
                </Text>
              )}
            </div>
          </Group>
          <Tooltip label="Not interested">
            <ActionIcon
              variant="subtle"
              color="gray"
              aria-label="Not interested"
              loading={dismiss.isPending}
              onClick={() => dismiss.mutate()}
            >
              <IconX size={16} />
            </ActionIcon>
          </Tooltip>
        </Group>
        <Group gap={4}>
          {rec.reasons.map((r) => (
            <Badge
              key={r}
              size="sm"
              variant="light"
              color="grape"
              style={{ textTransform: "none" }}
            >
              {r}
            </Badge>
          ))}
        </Group>
        {rec.videos.length > 0 && (
          <SimpleGrid cols={2} spacing={6}>
            {rec.videos.slice(0, 2).map((v) => (
              <Anchor
                key={v.id}
                href={`https://www.youtube.com/watch?v=${v.id}`}
                target="_blank"
                rel="noreferrer"
                underline="never"
              >
                <Image
                  src={v.thumb || `https://i.ytimg.com/vi/${v.id}/mqdefault.jpg`}
                  radius="sm"
                  h={72}
                  alt=""
                />
                <Text size="xs" c="dimmed" lineClamp={2} mt={2}>
                  {v.title}
                </Text>
              </Anchor>
            ))}
          </SimpleGrid>
        )}
        <Button
          mt="auto"
          variant="light"
          leftSection={<IconPlus size={16} />}
          loading={request.isPending}
          onClick={() =>
            request.mutate(
              { channel: rec.channel_id },
              { onError: (e) => notifications.show({ color: "red", message: e.message }) },
            )
          }
        >
          {admin ? "Add to YTarr" : "Request"}
        </Button>
      </Stack>
    </Card>
  );
}

function UpNext({ items }: { items: Recommendations["up_next"] }) {
  if (items.length === 0) return null;
  return (
    <Stack gap="xs">
      <Title order={4}>Up next in Plex</Title>
      <Text size="sm" c="dimmed">
        New, unwatched videos from the channels you watch most.
      </Text>
      <SimpleGrid cols={{ base: 1, sm: 2, md: 3, lg: 4 }}>
        {items.map((v) => (
          <Card key={v.id} withBorder padding="xs">
            <Image src={`https://i.ytimg.com/vi/${v.id}/mqdefault.jpg`} radius="sm" alt="" />
            <Text size="sm" fw={500} lineClamp={2} mt={6}>
              {v.title}
            </Text>
            <Text size="xs" c="dimmed">
              <Anchor component={Link} to={`/channels/${v.channel_id}`} size="xs" inherit>
                {v.channel_name}
              </Anchor>
              {v.published_at && ` · ${dayjs(v.published_at).fromNow()}`}
              {v.duration ? ` · ${duration(v.duration)}` : ""}
            </Text>
          </Card>
        ))}
      </SimpleGrid>
    </Stack>
  );
}

export function ForYouPage() {
  const admin = useIsAdmin();
  const qc = useQueryClient();
  const recs = useQuery({
    queryKey: ["recommendations"],
    queryFn: () => api<Recommendations>("/api/recommendations"),
    refetchInterval: (q) => (q.state.data?.refreshing ? 5_000 : false),
  });
  const refresh = useMutation({
    mutationFn: () => post("/api/recommendations/refresh"),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["recommendations"] }),
    onError: (e) => notifications.show({ color: "orange", message: (e as Error).message }),
  });

  if (recs.isPending) {
    return (
      <Center p="xl">
        <Loader />
      </Center>
    );
  }
  if (!recs.data) return <Alert color="red">Couldn't load recommendations.</Alert>;
  const d = recs.data;
  const busy = d.refreshing || refresh.isPending;
  const noSources = !d.sources.youtube_account && !d.sources.youtube_handle && !d.sources.plex;

  return (
    <Stack>
      <Group justify="space-between">
        <div>
          <Title order={2}>For you</Title>
          <Text size="sm" c="dimmed">
            {d.refreshed_at ? `Updated ${dayjs(d.refreshed_at).fromNow()}` : "Not built yet"}
            {busy && " · updating…"}
          </Text>
        </div>
        <Button
          variant="default"
          leftSection={<IconRefresh size={16} />}
          loading={busy}
          disabled={!!d.next_refresh_allowed && dayjs(d.next_refresh_allowed).isAfter(dayjs())}
          onClick={() => refresh.mutate()}
        >
          Refresh
        </Button>
      </Group>

      {!d.sources.youtube_account && (
        <Alert color={noSources ? "blue" : "gray"} title="Get YouTube's own recommendations">
          {noSources
            ? "Nothing to go on yet. "
            : "Recommendations come from what you watch in Plex and your public YouTube playlists. "}
          Add your YouTube account on your{" "}
          <Anchor component={Link} to="/profile" inherit>
            profile
          </Anchor>{" "}
          to use your YouTube Home feed, subscriptions and history.
        </Alert>
      )}

      <UpNext items={d.up_next} />

      <Title order={4}>Channels you might like</Title>
      {d.channels.length === 0 ? (
        <Card withBorder p="xl">
          <Text c="dimmed" ta="center">
            {busy
              ? "Looking around YouTube… this takes a minute or two."
              : d.refreshed_at
                ? "No new channels to suggest right now."
                : "Press Refresh to build your recommendations."}
          </Text>
        </Card>
      ) : (
        <SimpleGrid cols={{ base: 1, sm: 2, md: 3, xl: 4 }}>
          {d.channels.map((r) => (
            <RecCard key={r.id} rec={r} admin={admin} />
          ))}
        </SimpleGrid>
      )}
    </Stack>
  );
}
