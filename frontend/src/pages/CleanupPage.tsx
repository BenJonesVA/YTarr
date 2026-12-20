import {
  ActionIcon,
  Alert,
  Anchor,
  Badge,
  Button,
  Card,
  Group,
  Loader,
  Menu,
  SimpleGrid,
  Stack,
  Switch,
  Table,
  Tabs,
  Text,
  Title,
  Tooltip,
} from "@mantine/core";
import { useDisclosure } from "@mantine/hooks";
import { notifications } from "@mantine/notifications";
import { IconDots, IconPin, IconPlayerPlay, IconPlus, IconTrash } from "@tabler/icons-react";
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import dayjs from "dayjs";
import { Link, useNavigate, useSearchParams } from "react-router";
import {
  api,
  post,
  put,
  type Channel,
  type CleanupEvent,
  type JobInfo,
  type Rule,
  type RuleCatalog,
  type Video,
  type VideoList,
} from "../api";
import { describe } from "../components/RuleBuilder";
import { ConfirmDelete, useVideoAction } from "../components/VideoActions";
import { ago, bytes, date } from "../format";

export function useLeaving(enabled = true) {
  return useQuery({
    queryKey: ["cleanup", "leaving"],
    queryFn: () => api<VideoList>("/api/cleanup/leaving"),
    refetchInterval: 300_000,
    enabled,
  });
}

function RuleCard({
  rule,
  catalog,
  channelName,
}: {
  rule: Rule;
  catalog: RuleCatalog | undefined;
  channelName: (id: string) => string;
}) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const toggle = useMutation({
    mutationFn: (enabled: boolean) => {
      const { name, dry_run, channel_ids, grace_days, conditions } = rule;
      return put<Rule>(`/api/cleanup/rules/${rule.id}`, {
        name,
        enabled,
        dry_run,
        channel_ids,
        grace_days,
        conditions,
      });
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["cleanup"] }),
    onError: (e) => notifications.show({ color: "red", message: (e as Error).message }),
  });
  const scope = rule.channel_ids.length
    ? rule.channel_ids.map(channelName).join(", ")
    : "All channels";
  const live = rule.enabled && !rule.dry_run;
  return (
    <Card
      withBorder
      radius="md"
      style={{ cursor: "pointer", opacity: rule.enabled ? 1 : 0.6 }}
      onClick={() => navigate(`/cleanup/rules/${rule.id}`)}
    >
      <Stack gap="xs">
        <Group justify="space-between" wrap="nowrap">
          <Group gap="xs" wrap="nowrap">
            <Text fw={600} lineClamp={1}>
              {rule.name}
            </Text>
            {!rule.enabled ? (
              <Badge color="gray" variant="light">
                off
              </Badge>
            ) : rule.dry_run ? (
              <Badge color="blue" variant="light">
                dry run
              </Badge>
            ) : (
              <Badge color="red" variant="light">
                live
              </Badge>
            )}
          </Group>
          <Switch
            aria-label="Enabled"
            checked={rule.enabled}
            disabled={toggle.isPending}
            onClick={(e) => e.stopPropagation()}
            onChange={(e) => toggle.mutate(e.currentTarget.checked)}
          />
        </Group>
        <Text size="sm">
          Removes videos where {describe(rule.conditions, catalog, channelName)}.
        </Text>
        <Text size="xs" c="dimmed">
          {scope} · {rule.grace_days} day{rule.grace_days === 1 ? "" : "s"} grace
        </Text>
        {rule.enabled && (
          <Text size="sm" c={live ? "yellow" : "blue"}>
            {live
              ? `${rule.leaving_count} leaving soon (${bytes(rule.leaving_bytes)})`
              : `Would remove ${rule.last_matched} video(s) (${bytes(rule.last_matched_bytes)})`}
            {rule.last_run_at && (
              <Text span size="xs" c="dimmed">
                {" "}
                · checked {ago(rule.last_run_at)}
              </Text>
            )}
          </Text>
        )}
      </Stack>
    </Card>
  );
}

function RulesTab({ channelName }: { channelName: (id: string) => string }) {
  const rules = useQuery({
    queryKey: ["cleanup", "rules"],
    queryFn: () => api<Rule[]>("/api/cleanup/rules"),
  });
  const catalog = useQuery({
    queryKey: ["cleanup", "properties"],
    queryFn: () => api<RuleCatalog>("/api/cleanup/properties"),
    staleTime: Infinity,
  });
  if (rules.isPending) return <Loader />;
  if (!rules.data?.length) {
    return (
      <Alert title="No cleanup rules yet" color="gray">
        <Stack gap="xs" align="flex-start">
          <Text size="sm">
            Rules pick downloaded videos to remove: for example everything older than a year, all
            but the newest 20 of each channel, or the oldest videos when the disk runs low. Matched
            videos show as "Leaving soon" for a grace period first, and new rules start as dry runs
            that only report what they would do.
          </Text>
          <Button component={Link} to="/cleanup/rules/new" leftSection={<IconPlus size={16} />}>
            Create a rule
          </Button>
        </Stack>
      </Alert>
    );
  }
  return (
    <SimpleGrid cols={{ base: 1, md: 2 }}>
      {rules.data.map((r) => (
        <RuleCard key={r.id} rule={r} catalog={catalog.data} channelName={channelName} />
      ))}
    </SimpleGrid>
  );
}

function LeavingRow({ v }: { v: VideoList["items"][number] }) {
  const act = useVideoAction();
  const [confirm, { open, close }] = useDisclosure(false);
  return (
    <Table.Tr>
      <Table.Td>
        <Text size="sm" lineClamp={1} title={v.title}>
          {v.title}
        </Text>
        <Text size="xs" c="dimmed">
          uploaded {date(v.published_at)}
        </Text>
      </Table.Td>
      <Table.Td>
        <Anchor component={Link} to={`/channels/${v.channel_id}`} size="sm">
          {v.channel_name ?? v.channel_id}
        </Anchor>
      </Table.Td>
      <Table.Td>
        <Text size="sm">{v.rule_name ?? "—"}</Text>
      </Table.Td>
      <Table.Td style={{ whiteSpace: "nowrap" }}>
        <Tooltip label={dayjs(v.leaving_at).format("YYYY-MM-DD HH:mm")}>
          <Text size="sm" c="yellow">
            {dayjs(v.leaving_at).isBefore(dayjs()) ? "next run" : dayjs(v.leaving_at).fromNow()}
          </Text>
        </Tooltip>
      </Table.Td>
      <Table.Td style={{ whiteSpace: "nowrap" }}>
        <Text size="sm">{bytes(v.size_bytes)}</Text>
      </Table.Td>
      <Table.Td w={140}>
        <Group gap={4} wrap="nowrap">
          <Button
            size="compact-sm"
            variant="light"
            leftSection={<IconPin size={14} />}
            loading={act.isPending && act.variables?.action === "pin"}
            onClick={() => act.mutate({ ids: [v.id], action: "pin" })}
          >
            Keep
          </Button>
          <Menu position="bottom-end">
            <Menu.Target>
              <ActionIcon variant="subtle" color="gray" aria-label="More">
                <IconDots size={16} />
              </ActionIcon>
            </Menu.Target>
            <Menu.Dropdown>
              <Menu.Item leftSection={<IconTrash size={14} />} color="red" onClick={open}>
                Delete now
              </Menu.Item>
            </Menu.Dropdown>
          </Menu>
        </Group>
        <ConfirmDelete
          count={1}
          size={v.size_bytes}
          opened={confirm}
          onClose={close}
          onConfirm={() => act.mutate({ ids: [v.id], action: "delete" })}
        />
      </Table.Td>
    </Table.Tr>
  );
}

function LeavingTab() {
  const leaving = useLeaving();
  const act = useVideoAction();
  if (leaving.isPending) return <Loader />;
  const items = leaving.data?.items ?? [];
  if (!items.length) {
    return (
      <Text c="dimmed" ta="center" p="lg">
        Nothing is leaving soon.
      </Text>
    );
  }
  return (
    <Stack>
      <Group justify="space-between">
        <Text size="sm">
          {leaving.data?.count} video(s), {bytes(leaving.data?.bytes)}. Keep a video to protect it
          from every rule.
        </Text>
        <Button
          size="xs"
          variant="default"
          leftSection={<IconPin size={14} />}
          loading={act.isPending}
          onClick={() => act.mutate({ ids: items.map((v: Video) => v.id), action: "pin" })}
        >
          Keep all
        </Button>
      </Group>
      <Table.ScrollContainer minWidth={760}>
        <Table verticalSpacing="xs" highlightOnHover>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>Video</Table.Th>
              <Table.Th>Channel</Table.Th>
              <Table.Th>Rule</Table.Th>
              <Table.Th>Deleted</Table.Th>
              <Table.Th>Size</Table.Th>
              <Table.Th />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {items.map((v) => (
              <LeavingRow key={v.id} v={v} />
            ))}
          </Table.Tbody>
        </Table>
      </Table.ScrollContainer>
    </Stack>
  );
}

interface EventsPage {
  items: CleanupEvent[];
  total_count: number;
  total_bytes: number;
}

function LogTab() {
  const events = useInfiniteQuery({
    queryKey: ["cleanup", "events"],
    queryFn: ({ pageParam }) =>
      api<EventsPage>(`/api/cleanup/events?limit=100${pageParam ? `&before=${pageParam}` : ""}`),
    initialPageParam: 0,
    getNextPageParam: (last) =>
      last.items.length === 100 ? last.items[last.items.length - 1].id : undefined,
  });
  if (events.isPending) return <Loader />;
  const first = events.data?.pages[0];
  const items = events.data?.pages.flatMap((p) => p.items) ?? [];
  if (!items.length) {
    return (
      <Text c="dimmed" ta="center" p="lg">
        Cleanup hasn't removed anything yet.
      </Text>
    );
  }
  return (
    <Stack>
      <Text size="sm">
        {first?.total_count} video(s) removed by cleanup rules, {bytes(first?.total_bytes)} freed in
        total.
      </Text>
      <Table.ScrollContainer minWidth={760}>
        <Table verticalSpacing="xs">
          <Table.Thead>
            <Table.Tr>
              <Table.Th>When</Table.Th>
              <Table.Th>Video</Table.Th>
              <Table.Th>Channel</Table.Th>
              <Table.Th>Rule</Table.Th>
              <Table.Th>Freed</Table.Th>
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {items.map((e) => (
              <Table.Tr key={e.id}>
                <Table.Td style={{ whiteSpace: "nowrap" }}>
                  <Tooltip label={dayjs(e.ts).format("YYYY-MM-DD HH:mm:ss")}>
                    <Text size="sm">{ago(e.ts)}</Text>
                  </Tooltip>
                </Table.Td>
                <Table.Td>
                  <Text size="sm" lineClamp={1} title={e.title}>
                    {e.title}
                  </Text>
                </Table.Td>
                <Table.Td>
                  <Text size="sm">{e.channel_name}</Text>
                </Table.Td>
                <Table.Td>
                  <Text size="sm">{e.rule_name}</Text>
                </Table.Td>
                <Table.Td style={{ whiteSpace: "nowrap" }}>
                  <Text size="sm">{bytes(e.bytes_freed)}</Text>
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      </Table.ScrollContainer>
      {events.hasNextPage && (
        <Button
          variant="default"
          mx="auto"
          loading={events.isFetchingNextPage}
          onClick={() => events.fetchNextPage()}
        >
          Load older
        </Button>
      )}
    </Stack>
  );
}

function RunStatus() {
  const qc = useQueryClient();
  const jobs = useQuery({
    queryKey: ["jobs"],
    queryFn: () => api<JobInfo[]>("/api/system/jobs"),
    refetchInterval: (q) => (q.state.data?.some((j) => j.running) ? 3_000 : 60_000),
  });
  const job = jobs.data?.find((j) => j.id === "cleanup");
  const run = useMutation({
    mutationFn: () => post("/api/system/jobs/cleanup/run"),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["jobs"] }),
    onError: (e) => notifications.show({ color: "red", message: (e as Error).message }),
  });
  return (
    <Group gap="sm">
      {job && (
        <Text size="xs" c={job.last && !job.last.ok ? "red" : "dimmed"} ta="right">
          {job.last
            ? `Last run ${ago(job.last.finished_at)}: ${job.last.error ?? job.last.summary}`
            : "Not run yet"}
          {job.next_run && (
            <>
              <br />
              Next run {dayjs(job.next_run).fromNow()}
            </>
          )}
        </Text>
      )}
      <Button
        variant="default"
        leftSection={<IconPlayerPlay size={16} />}
        loading={run.isPending || job?.running}
        onClick={() => run.mutate()}
      >
        Run now
      </Button>
      <Button component={Link} to="/cleanup/rules/new" leftSection={<IconPlus size={16} />}>
        New rule
      </Button>
    </Group>
  );
}

export function CleanupPage() {
  const [params, setParams] = useSearchParams();
  const tab = params.get("tab") ?? "rules";
  const leaving = useLeaving();
  const channels = useQuery({
    queryKey: ["channels"],
    queryFn: () => api<Channel[]>("/api/channels"),
  });
  const names = Object.fromEntries((channels.data ?? []).map((c) => [c.id, c.name]));
  const channelName = (id: string) => names[id] ?? id;
  return (
    <Stack>
      <Group justify="space-between" align="flex-start">
        <Title order={2}>Cleanup</Title>
        <RunStatus />
      </Group>
      <Tabs value={tab} onChange={(t) => setParams(t && t !== "rules" ? { tab: t } : {})}>
        <Tabs.List>
          <Tabs.Tab value="rules">Rules</Tabs.Tab>
          <Tabs.Tab
            value="leaving"
            rightSection={
              leaving.data?.count ? (
                <Badge size="xs" color="yellow" variant="filled">
                  {leaving.data.count}
                </Badge>
              ) : null
            }
          >
            Leaving soon
          </Tabs.Tab>
          <Tabs.Tab value="log">Log</Tabs.Tab>
        </Tabs.List>
        <Tabs.Panel value="rules" pt="md">
          <RulesTab channelName={channelName} />
        </Tabs.Panel>
        <Tabs.Panel value="leaving" pt="md">
          <LeavingTab />
        </Tabs.Panel>
        <Tabs.Panel value="log" pt="md">
          <LogTab />
        </Tabs.Panel>
      </Tabs>
    </Stack>
  );
}
