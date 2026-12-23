import { VideoCard, VideoGrid } from "../components/VideoCard";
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
  Table,
  Text,
  TextInput,
  Title,
  Tooltip,
  UnstyledButton,
  useMatches,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { IconPlus, IconRefresh, IconSearch, IconX } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import dayjs from "dayjs";
import { useState, type ReactNode } from "react";
import { Link } from "react-router";
import { api, post, type Recommendation, type Recommendations } from "../api";
import { useCan } from "../auth";
import { useRequest } from "../components/RequestChannelModal";

const SUBSCRIBED = "You subscribe on YouTube";

/** Section heading with the Overview's "See all" link, here expanding in place. */
function SectionHead({
  title,
  sub,
  toggle,
  right,
}: Readonly<{
  title: string;
  sub?: ReactNode;
  toggle?: { open: boolean; total: number; onClick: () => void };
  right?: ReactNode;
}>) {
  return (
    <Group justify="space-between" align="flex-end" gap="md">
      <div style={{ flex: 1, minWidth: 240 }}>
        <Title order={4}>{title}</Title>
        {sub && (
          <Text size="sm" c="dimmed">
            {sub}
          </Text>
        )}
      </div>
      <Group gap="md">
        {right}
        {toggle && (
          <UnstyledButton
            fw={600}
            c="coral.3"
            style={{ whiteSpace: "nowrap" }}
            onClick={toggle.onClick}
            aria-expanded={toggle.open}
          >
            {toggle.open ? "Show fewer" : `See all ${toggle.total}`}
          </UnstyledButton>
        )}
      </Group>
    </Group>
  );
}

/** Request (or, for admins, add) a recommended channel, and dismiss one. */
function useRecActions(rec: Recommendation) {
  const qc = useQueryClient();
  const request = useRequest();
  const dismiss = useMutation({
    mutationFn: () => post(`/api/recommendations/${rec.id}/dismiss`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["recommendations"] }),
  });
  const ask = () =>
    request.mutate(
      { channel: rec.channel_id },
      { onError: (e) => notifications.show({ color: "red", message: e.message }) },
    );
  return { request, dismiss, ask };
}

function RecCard({ rec, admin }: Readonly<{ rec: Recommendation; admin: boolean }>) {
  const { request, dismiss, ask } = useRecActions(rec);
  const yt = `https://www.youtube.com/channel/${rec.channel_id}`;
  return (
    <Card withBorder padding="md">
      <Stack gap="sm" h="100%">
        <Group wrap="nowrap" align="flex-start" justify="space-between">
          <Group wrap="nowrap" gap="sm" miw={0}>
            <Avatar src={rec.thumb_url} size={52} radius={52} alt="" style={{ flex: "none" }}>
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
          onClick={ask}
        >
          {admin ? "Add to YTarr" : "Request"}
        </Button>
      </Stack>
    </Card>
  );
}

function SubRow({ rec, admin }: Readonly<{ rec: Recommendation; admin: boolean }>) {
  const { request, dismiss, ask } = useRecActions(rec);
  const other = rec.reasons.filter((r) => r !== SUBSCRIBED);
  const latest = rec.videos[0];
  return (
    <Table.Tr>
      <Table.Td>
        <Group wrap="nowrap" gap="sm">
          <Avatar src={rec.thumb_url} size={36} radius={36} alt="">
            {rec.name.slice(0, 1)}
          </Avatar>
          <div style={{ minWidth: 0 }}>
            <Anchor
              href={`https://www.youtube.com/channel/${rec.channel_id}`}
              target="_blank"
              rel="noreferrer"
              fw={500}
              c="bright"
              lineClamp={1}
            >
              {rec.name}
            </Anchor>
            {latest && (
              <Text size="xs" c="dimmed" lineClamp={1}>
                Latest: {latest.title}
              </Text>
            )}
          </div>
        </Group>
      </Table.Td>
      <Table.Td visibleFrom="sm">
        <Group gap={4}>
          {other.map((r) => (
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
      </Table.Td>
      <Table.Td>
        <Group gap={4} justify="flex-end" wrap="nowrap">
          <Button
            size="xs"
            variant="light"
            leftSection={<IconPlus size={14} />}
            loading={request.isPending}
            onClick={ask}
          >
            {admin ? "Add" : "Request"}
          </Button>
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
      </Table.Td>
    </Table.Tr>
  );
}

const SUBS_SHOWN = 10;

function Subscriptions({ subs, admin }: Readonly<{ subs: Recommendation[]; admin: boolean }>) {
  const [filter, setFilter] = useState("");
  const [all, setAll] = useState(false);
  if (subs.length === 0) return null;
  const q = filter.trim().toLowerCase();
  const matching = q
    ? subs.filter((s) => s.name.toLowerCase().includes(q) || s.handle?.toLowerCase().includes(q))
    : subs;
  const shown = all || q ? matching : matching.slice(0, SUBS_SHOWN);
  return (
    <Stack gap="xs" id="subscriptions">
      <SectionHead
        title="Your YouTube subscriptions"
        sub={`${subs.length} channel${subs.length === 1 ? "" : "s"} you follow on YouTube that YTarr doesn't have yet, the ones you watch and like most first.`}
        toggle={
          !q && subs.length > SUBS_SHOWN
            ? { open: all, total: subs.length, onClick: () => setAll((a) => !a) }
            : undefined
        }
        right={
          subs.length > SUBS_SHOWN && (
            <TextInput
              placeholder="Find a channel"
              leftSection={<IconSearch size={14} />}
              value={filter}
              onChange={(e) => setFilter(e.currentTarget.value)}
              w={220}
            />
          )
        }
      />
      <Card withBorder padding={0}>
        <Table verticalSpacing="xs" highlightOnHover>
          <Table.Tbody>
            {shown.map((r) => (
              <SubRow key={r.id} rec={r} admin={admin} />
            ))}
          </Table.Tbody>
        </Table>
        {shown.length === 0 && (
          <Text c="dimmed" ta="center" p="md" size="sm">
            No subscription matches “{filter}”.
          </Text>
        )}
      </Card>
    </Stack>
  );
}

function Suggestions({
  channels,
  admin,
}: Readonly<{ channels: Recommendation[]; admin: boolean }>) {
  const [all, setAll] = useState(false);
  // One row of cards until expanded, however many columns fit.
  const cols = useMatches({ base: 1, sm: 2, md: 3, xl: 4 });
  const limit = cols === 1 ? 3 : cols;
  const shown = all ? channels : channels.slice(0, limit);
  return (
    <Stack gap="xs">
      <SectionHead
        title="Channels you might like"
        toggle={
          channels.length > limit
            ? { open: all, total: channels.length, onClick: () => setAll((a) => !a) }
            : undefined
        }
      />
      {channels.length > 0 && (
        <SimpleGrid cols={cols}>
          {shown.map((r) => (
            <RecCard key={r.id} rec={r} admin={admin} />
          ))}
        </SimpleGrid>
      )}
    </Stack>
  );
}

function UpNext({ items }: Readonly<{ items: Recommendations["up_next"] }>) {
  if (items.length === 0) return null;
  return (
    <Stack gap="md">
      <div>
        <Title order={4}>Up next</Title>
        <Text size="sm" c="dimmed">
          New, unwatched videos from the channels you watch most. Play them here or in Plex.
        </Text>
      </div>
      <VideoGrid>
        {items.map((v) => (
          <VideoCard
            key={v.id}
            video={{
              ...v,
              kind: "video",
              plex_views: null,
              view_offset: null,
              height: null,
            }}
          />
        ))}
      </VideoGrid>
    </Stack>
  );
}

export function ForYouPage() {
  const admin = useCan("auto_approve");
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
          to use your YouTube Home feed, subscriptions, liked videos and history.
        </Alert>
      )}

      {d.sources.youtube_account && d.sources.youtube_error && (
        <Alert color="orange" title="Couldn't read your YouTube account">
          {d.sources.youtube_error} Until it works again, you'll see what YouTube suggested before.
          Check the connection on your{" "}
          <Anchor component={Link} to="/profile" inherit>
            profile
          </Anchor>
          .
        </Alert>
      )}

      <UpNext items={d.up_next} />

      <Suggestions channels={d.channels} admin={admin} />
      {d.channels.length === 0 && (
        <Card withBorder p="xl">
          <Text c="dimmed" ta="center">
            {busy
              ? "Looking around YouTube… this takes a minute or two."
              : d.refreshed_at
                ? "No new channels to suggest right now."
                : "Press Refresh to build your recommendations."}
          </Text>
        </Card>
      )}

      <Subscriptions subs={d.subscriptions} admin={admin} />
    </Stack>
  );
}
