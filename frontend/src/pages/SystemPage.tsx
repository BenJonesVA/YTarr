import {
  Alert,
  Badge,
  Button,
  Card,
  Group,
  Loader,
  Progress,
  Stack,
  Table,
  Text,
  Title,
  Tooltip,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import {
  IconAlertCircle,
  IconAlertTriangle,
  IconCircleCheck,
  IconDatabase,
  IconDownload,
  IconExternalLink,
  IconInfoCircle,
  IconPlayerPlay,
  IconRefresh,
} from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import dayjs from "dayjs";
import type { ReactNode } from "react";
import { Link } from "react-router";
import {
  api,
  post,
  type BackupList,
  type HealthCheck,
  type JobInfo,
  type ReleaseInfo,
  type SystemInfo,
} from "../api";
import { ago, bytes } from "../format";

function Section({
  title,
  children,
  right,
}: {
  title: string;
  children: ReactNode;
  right?: ReactNode;
}) {
  return (
    <Card withBorder padding="lg">
      <Group justify="space-between" mb="md">
        <Title order={4}>{title}</Title>
        {right}
      </Group>
      <Stack>{children}</Stack>
    </Card>
  );
}

const icon = {
  error: <IconAlertCircle size={18} />,
  warning: <IconAlertTriangle size={18} />,
  info: <IconInfoCircle size={18} />,
};
const color = { error: "red", warning: "orange", info: "blue" } as const;

export const useHealth = (enabled = true) =>
  useQuery({
    queryKey: ["health"],
    queryFn: () => api<HealthCheck[]>("/api/system/health"),
    refetchInterval: 60_000,
    enabled,
  });

function Health() {
  const health = useHealth();
  if (!health.data) return <Loader />;
  return (
    <Section title="Health">
      {health.data.length === 0 ? (
        <Group gap="xs">
          <IconCircleCheck color="var(--mantine-color-teal-5)" />
          <Text size="sm">Everything looks good.</Text>
        </Group>
      ) : (
        health.data.map((c) => (
          <Alert key={c.message} color={color[c.level]} icon={icon[c.level]} p="xs">
            <Group justify="space-between" wrap="nowrap">
              <Text size="sm">{c.message}</Text>
              {c.link && (
                <Button
                  size="compact-xs"
                  variant="subtle"
                  component={Link}
                  to={c.link}
                  style={{ flexShrink: 0 }}
                >
                  View
                </Button>
              )}
            </Group>
          </Alert>
        ))
      )}
    </Section>
  );
}

function Jobs() {
  const qc = useQueryClient();
  const jobs = useQuery({
    queryKey: ["jobs"],
    queryFn: () => api<JobInfo[]>("/api/system/jobs"),
    refetchInterval: (q) => (q.state.data?.some((j) => j.running) ? 3_000 : 30_000),
  });
  const run = useMutation({
    mutationFn: (id: string) => post(`/api/system/jobs/${id}/run`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["jobs"] }),
    onError: (e) => notifications.show({ color: "red", message: (e as Error).message }),
  });
  return (
    <Section title="Scheduled jobs">
      <Table.ScrollContainer minWidth={640}>
        <Table verticalSpacing="xs">
          <Table.Thead>
            <Table.Tr>
              <Table.Th>Job</Table.Th>
              <Table.Th>Last run</Table.Th>
              <Table.Th>Next run</Table.Th>
              <Table.Th />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {jobs.data?.map((j) => (
              <Table.Tr key={j.id}>
                <Table.Td>
                  <Text size="sm">{j.name}</Text>
                </Table.Td>
                <Table.Td>
                  {j.running ? (
                    <Badge variant="light" leftSection={<Loader size={10} />}>
                      running
                    </Badge>
                  ) : j.last ? (
                    <Tooltip label={dayjs(j.last.finished_at).format("YYYY-MM-DD HH:mm:ss")}>
                      <div>
                        <Text size="sm" c={j.last.ok ? undefined : "red"}>
                          {ago(j.last.finished_at)} · {j.last.seconds}s
                        </Text>
                        <Text size="xs" c={j.last.ok ? "dimmed" : "red"} lineClamp={1}>
                          {j.last.error ?? j.last.summary}
                        </Text>
                      </div>
                    </Tooltip>
                  ) : (
                    <Text size="sm" c="dimmed">
                      not since restart
                    </Text>
                  )}
                </Table.Td>
                <Table.Td>
                  <Text size="sm" c="dimmed">
                    {j.next_run ? dayjs(j.next_run).fromNow() : "—"}
                  </Text>
                </Table.Td>
                <Table.Td w={110}>
                  <Button
                    size="xs"
                    variant="light"
                    leftSection={<IconPlayerPlay size={12} />}
                    disabled={j.running}
                    loading={run.isPending && run.variables === j.id}
                    onClick={() => run.mutate(j.id)}
                  >
                    Run now
                  </Button>
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      </Table.ScrollContainer>
      <Text size="xs" c="dimmed">
        "Full channel sync" from here lists every channel now, not just the ones that are due.
      </Text>
    </Section>
  );
}

function YtdlpAndStorage() {
  const qc = useQueryClient();
  const sys = useQuery({
    queryKey: ["system"],
    queryFn: () => api<SystemInfo>("/api/system"),
    refetchInterval: (q) => (q.state.data?.ytdlp.updating ? 2_000 : 30_000),
  });
  const update = useMutation({
    mutationFn: (install: boolean) =>
      post<SystemInfo["ytdlp"]>(`/api/system/ytdlp/check?update=${install}`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["system"] });
      qc.invalidateQueries({ queryKey: ["health"] });
    },
    onError: (e) => notifications.show({ color: "red", message: (e as Error).message }),
  });
  const release = useMutation({
    mutationFn: () => post<ReleaseInfo>("/api/system/release/check"),
    onSuccess: (r) => {
      qc.invalidateQueries({ queryKey: ["system"] });
      if (r.last_error) notifications.show({ color: "red", message: r.last_error });
    },
    onError: (e) => notifications.show({ color: "red", message: (e as Error).message }),
  });
  if (!sys.data) return <Loader />;
  const { ytdlp, disk, release: rel } = sys.data;
  const outdated = ytdlp.latest && ytdlp.installed && ytdlp.latest !== ytdlp.installed;
  return (
    <>
      <Section title="YTarr">
        <Group justify="space-between">
          <div>
            <Text fw={500}>
              {rel.current}
              {rel.commit && (
                <Text span size="sm" c="dimmed" ff="monospace" ml={6}>
                  {rel.commit}
                </Text>
              )}
              {rel.update_available ? (
                <Badge color="orange" ml={6}>
                  {rel.latest} available
                </Badge>
              ) : rel.latest ? (
                <Badge color="teal" variant="light" ml={6}>
                  up to date
                </Badge>
              ) : null}
            </Text>
            <Text size="xs" c="dimmed">
              {rel.enabled
                ? `Last checked ${ago(rel.last_check)}`
                : "Release checks are off in Settings"}
            </Text>
            {rel.last_error && (
              <Text size="xs" c="red">
                {rel.last_error}
              </Text>
            )}
          </div>
          <Group>
            {rel.enabled && (
              <Button
                variant="default"
                onClick={() => release.mutate()}
                loading={release.isPending}
              >
                Check
              </Button>
            )}
            <Button
              component="a"
              href={rel.url}
              target="_blank"
              rel="noreferrer"
              variant={rel.update_available ? "filled" : "default"}
              rightSection={<IconExternalLink size={14} />}
            >
              {rel.update_available ? "What's new" : "Releases"}
            </Button>
          </Group>
        </Group>
        {rel.update_available && (
          <Text size="xs" c="dimmed">
            To update, pull the new image and recreate the container:{" "}
            <code>{"docker compose pull && docker compose up -d"}</code>
          </Text>
        )}
      </Section>
      <Section title="yt-dlp">
        <Group justify="space-between">
          <div>
            <Text fw={500}>
              {ytdlp.installed ?? "…"}{" "}
              {outdated ? (
                <Badge color="orange" ml={6}>
                  {ytdlp.latest} available
                </Badge>
              ) : ytdlp.latest ? (
                <Badge color="teal" variant="light" ml={6}>
                  up to date
                </Badge>
              ) : null}
            </Text>
            <Text size="xs" c="dimmed">
              {ytdlp.source === "updated" ? "Self-updated copy" : "Copy bundled with the image"} ·
              last checked {ago(ytdlp.last_check)}
              {ytdlp.updated_at ? ` · updated ${ago(ytdlp.updated_at)}` : ""}
            </Text>
            {ytdlp.last_error && (
              <Text size="xs" c="red">
                {ytdlp.last_error}
              </Text>
            )}
          </div>
          <Group>
            <Button
              variant="default"
              onClick={() => update.mutate(false)}
              loading={update.isPending && update.variables === false}
            >
              Check
            </Button>
            <Button
              leftSection={<IconRefresh size={16} />}
              loading={ytdlp.updating}
              onClick={() => update.mutate(true)}
            >
              Update now
            </Button>
          </Group>
        </Group>
        <Text size="xs" c="dimmed">
          YouTube changes often and old yt-dlp versions stop working. YTarr checks daily and, if
          auto-update is on in Settings, installs new versions without a restart.
        </Text>
      </Section>
      <PotSection pot={sys.data.pot} />
      <Section title="Storage">
        {disk ? (
          <div>
            <Group justify="space-between" mb={4}>
              <Text size="sm">Media disk ({sys.data.media_dir})</Text>
              <Text size="sm" c="dimmed">
                {bytes(disk.free)} free of {bytes(disk.total)}
              </Text>
            </Group>
            <Progress
              value={(disk.used / disk.total) * 100}
              color={disk.free < 20e9 ? "red" : "blue"}
            />
          </div>
        ) : (
          <Text size="sm" c="red">
            Can't read the media disk.
          </Text>
        )}
        <Text size="sm">
          Library folder: <code>{sys.data.library_dir}</code>
        </Text>
      </Section>
    </>
  );
}

function Backups() {
  const qc = useQueryClient();
  const list = useQuery({
    queryKey: ["backups"],
    queryFn: () => api<BackupList>("/api/system/backups"),
    refetchInterval: (q) => (q.state.data?.running ? 2_000 : false),
  });
  const create = useMutation({
    mutationFn: () => post("/api/system/backups"),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["backups"] });
      qc.invalidateQueries({ queryKey: ["jobs"] });
    },
    onError: (e) => notifications.show({ color: "red", message: (e as Error).message }),
  });
  const items = list.data?.items ?? [];
  return (
    <Section
      title="Database backups"
      right={
        <Button
          size="xs"
          variant="light"
          leftSection={<IconDatabase size={14} />}
          loading={create.isPending || list.data?.running}
          onClick={() => create.mutate()}
        >
          Back up now
        </Button>
      }
    >
      {items.length === 0 ? (
        <Text size="sm" c="dimmed">
          No backups yet.
        </Text>
      ) : (
        <Table verticalSpacing="xs">
          <Table.Tbody>
            {items.map((b) => (
              <Table.Tr key={b.name}>
                <Table.Td>
                  <Tooltip label={b.name}>
                    <Text size="sm">{dayjs(b.created_at).format("YYYY-MM-DD HH:mm")}</Text>
                  </Tooltip>
                </Table.Td>
                <Table.Td>
                  <Text size="sm" c="dimmed">
                    {ago(b.created_at)} · {bytes(b.size_bytes)}
                  </Text>
                </Table.Td>
                <Table.Td w={120}>
                  <Button
                    component="a"
                    href={`/api/system/backups/${b.name}`}
                    download
                    size="xs"
                    variant="default"
                    leftSection={<IconDownload size={12} />}
                  >
                    Download
                  </Button>
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      )}
      <Text size="xs" c="dimmed">
        Saved in {list.data?.dir ?? "the backups folder"}. A backup holds every account and your
        Plex token, so keep downloads somewhere private. To restore, stop YTarr and unzip ytarr.db
        into the config folder. The keep count and nightly schedule are on the Settings page.
      </Text>
    </Section>
  );
}

export function SystemPage() {
  return (
    <Stack maw={900}>
      <Title order={2}>System</Title>
      <Health />
      <Jobs />
      <Backups />
      <YtdlpAndStorage />
    </Stack>
  );
}

const POT_STATUS: Record<SystemInfo["pot"]["status"], { label: string; color: string }> = {
  running: { label: "working", color: "teal" },
  starting: { label: "starting", color: "blue" },
  unreachable: { label: "not reachable", color: "orange" },
  failed: { label: "not running", color: "red" },
  missing: { label: "not bundled", color: "gray" },
  off: { label: "off", color: "gray" },
};

function PotSection({ pot }: { pot: SystemInfo["pot"] }) {
  const st =
    pot.status === "starting" && pot.mode === "external"
      ? { label: "checking", color: "blue" }
      : POT_STATUS[pot.status];
  const where =
    pot.mode === "external"
      ? `Your provider at ${pot.url}`
      : pot.mode === "builtin"
        ? "Built-in provider"
        : "Turned off in Settings";
  return (
    <Section title="PO token provider">
      <div>
        <Text fw={500}>
          {pot.version ? `bgutil ${pot.version}` : "bgutil"}
          <Badge color={st.color} variant="light" ml={6}>
            {st.label}
          </Badge>
        </Text>
        <Text size="xs" c="dimmed">
          {where}
          {pot.since && pot.status !== "off" ? ` · since ${ago(pot.since)}` : ""}
        </Text>
        {pot.error && pot.status !== "missing" && (
          <Text size="xs" c="red">
            {pot.error}
          </Text>
        )}
      </div>
      <Text size="xs" c="dimmed">
        {pot.status === "missing"
          ? "This install doesn't include the token server (the Docker image does). Run one yourself and choose it in Settings, or leave it off."
          : "Gives yt-dlp the proof-of-origin tokens YouTube asks for, so downloads don't fail with 403 errors or drop to low quality."}
      </Text>
    </Section>
  );
}
