import {
  Alert,
  Badge,
  Button,
  Card,
  Group,
  Modal,
  Progress as ProgressBar,
  Stack,
  Table,
  Tabs,
  Text,
  Title,
} from "@mantine/core";
import { useDisclosure } from "@mantine/hooks";
import { notifications } from "@mantine/notifications";
import { IconAlertTriangle } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router";
import { api, post, type Progress, type QueueState, type Video } from "../api";
import { useCan } from "../auth";
import { useLiveProgress } from "../components/Layout";
import { useVideoAction } from "../components/VideoActions";
import { ago, bytes, date, eta } from "../format";

function ActiveDownload({ p }: { p: Progress }) {
  const pct = p.total ? Math.min(100, ((p.downloaded ?? 0) / p.total) * 100) : 0;
  return (
    <Card withBorder padding="md">
      <Group justify="space-between" mb={6} wrap="nowrap">
        <div style={{ minWidth: 0 }}>
          <Text fw={600} lineClamp={1}>
            {p.title ?? p.id}
          </Text>
          <Text size="xs" c="dimmed">
            {p.channel}
          </Text>
        </div>
        <Text size="sm" c="dimmed" style={{ whiteSpace: "nowrap" }}>
          {p.status === "downloading"
            ? `${bytes(p.downloaded)} / ${bytes(p.total)} · ${bytes(p.speed)}/s · ${eta(p.eta)}`
            : p.status === "finished"
              ? "processing…"
              : p.status}
        </Text>
      </Group>
      <ProgressBar value={pct} animated={p.status !== "finished"} size="lg" />
    </Card>
  );
}

function VideoTable({ rows, when }: { rows: Video[]; when: "queued" | "failed" | "recent" }) {
  const qc = useQueryClient();
  const act = useVideoAction();
  const mayAct = useCan("videos");
  const retry = useMutation({
    mutationFn: (id: string) => post(`/api/videos/${id}/download`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["queue"] }),
  });
  if (rows.length === 0) {
    return (
      <Text c="dimmed" p="md">
        Nothing here.
      </Text>
    );
  }
  return (
    <Table.ScrollContainer minWidth={640}>
      <Table verticalSpacing="xs">
        <Table.Tbody>
          {rows.map((v) => (
            <Table.Tr key={v.id}>
              <Table.Td>
                <Text size="sm" lineClamp={1}>
                  {v.title}
                </Text>
                <Text size="xs" c="dimmed" component={Link} to={`/channels/${v.channel_id}`}>
                  {v.channel_name}
                </Text>
              </Table.Td>
              <Table.Td>
                <Text size="sm" c="dimmed">
                  {date(v.published_at)}
                </Text>
              </Table.Td>
              <Table.Td>
                {when === "queued" &&
                v.next_attempt_at &&
                new Date(v.next_attempt_at) > new Date() ? (
                  <Text size="xs" c="dimmed">
                    retry {ago(v.next_attempt_at)}
                    {v.error ? ` · ${v.error}` : ""}
                  </Text>
                ) : when === "failed" ? (
                  <Text size="xs" c="red" lineClamp={2}>
                    {v.error}
                  </Text>
                ) : when === "recent" ? (
                  <Text size="xs" c="dimmed">
                    {bytes(v.size_bytes)} · {ago(v.downloaded_at)}
                  </Text>
                ) : null}
              </Table.Td>
              <Table.Td w={when === "failed" ? 180 : 90}>
                {when === "failed" && (
                  <Group gap="xs" justify="flex-end" wrap="nowrap">
                    <Button size="xs" variant="light" onClick={() => retry.mutate(v.id)}>
                      Retry
                    </Button>
                    {mayAct && (
                      <Button
                        size="xs"
                        variant="subtle"
                        color="gray"
                        title="Ignore this video: it leaves this list and is never downloaded automatically"
                        disabled={act.isPending}
                        onClick={() => act.mutate({ ids: [v.id], action: "ignore" })}
                      >
                        Remove
                      </Button>
                    )}
                  </Group>
                )}
              </Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    </Table.ScrollContainer>
  );
}

export function QueuePage() {
  const live = useLiveProgress();
  const qc = useQueryClient();
  const queue = useQuery({
    queryKey: ["queue"],
    queryFn: () => api<QueueState>("/api/queue"),
    refetchInterval: 15_000,
  });
  const [params, setParams] = useSearchParams();
  const retryAll = useMutation({
    mutationFn: () => post("/api/queue/retry-failed"),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["queue"] }),
  });
  const mayAct = useCan("videos");
  const [confirming, confirm] = useDisclosure(false);
  const removeAll = useMutation({
    mutationFn: () => post<{ ignored: number }>("/api/queue/ignore-failed"),
    onSuccess: (r) => {
      confirm.close();
      qc.invalidateQueries({ queryKey: ["queue"] });
      qc.invalidateQueries({ queryKey: ["videos"] });
      qc.invalidateQueries({ queryKey: ["channels"] });
      notifications.show({ color: "teal", message: `Removed ${r.ignored} failed video(s)` });
    },
    onError: (e) => notifications.show({ color: "red", message: (e as Error).message }),
  });
  const clearThrottle = useMutation({
    mutationFn: () => post("/api/system/throttle/clear"),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["queue"] }),
  });
  const q = queue.data;
  const active = Object.values(live);

  return (
    <Stack>
      <Title order={2}>Queue</Title>
      {q?.paused_reason && (
        <Alert color="orange" icon={<IconAlertTriangle />} title="Downloads paused">
          <Group justify="space-between">
            <Text size="sm">{q.paused_reason}</Text>
            {q.throttled_until && (
              <Button
                size="xs"
                variant="white"
                color="orange"
                onClick={() => clearThrottle.mutate()}
              >
                Resume now
              </Button>
            )}
          </Group>
        </Alert>
      )}
      {active.length > 0 ? (
        active.map((p) => <ActiveDownload key={p.id} p={p} />)
      ) : (
        <Text c="dimmed">Nothing downloading right now.</Text>
      )}
      <Tabs
        value={params.get("tab") ?? "queued"}
        onChange={(t) => setParams(t && t !== "queued" ? { tab: t } : {}, { replace: true })}
        keepMounted={false}
      >
        <Tabs.List>
          <Tabs.Tab
            value="queued"
            rightSection={
              <Badge size="xs" color={q?.queued_total ? undefined : "gray"}>
                {q?.queued_total ?? 0}
              </Badge>
            }
          >
            Queued
          </Tabs.Tab>
          <Tabs.Tab
            value="failed"
            rightSection={
              q?.failed.length ? (
                <Badge size="xs" color="red">
                  {q.failed.length}
                </Badge>
              ) : null
            }
          >
            Failed
          </Tabs.Tab>
          <Tabs.Tab value="recent">Recently downloaded</Tabs.Tab>
        </Tabs.List>
        <Tabs.Panel value="queued" pt="sm">
          <VideoTable rows={q?.queued ?? []} when="queued" />
        </Tabs.Panel>
        <Tabs.Panel value="failed" pt="sm">
          {(q?.failed.length ?? 0) > 0 && (
            <Group gap="xs" mb="sm">
              <Button size="xs" variant="light" onClick={() => retryAll.mutate()}>
                Retry all
              </Button>
              {mayAct && (
                <Button size="xs" variant="subtle" color="gray" onClick={confirm.open}>
                  Remove all
                </Button>
              )}
            </Group>
          )}
          <VideoTable rows={q?.failed ?? []} when="failed" />
        </Tabs.Panel>
        <Tabs.Panel value="recent" pt="sm">
          <VideoTable rows={q?.recent ?? []} when="recent" />
        </Tabs.Panel>
      </Tabs>
      <Modal opened={confirming} onClose={confirm.close} title="Remove all failed videos?">
        <Stack>
          <Text size="sm">
            They'll be ignored: YTarr won't download them automatically. You can still download one
            from its channel page.
          </Text>
          <Group justify="flex-end">
            <Button variant="default" onClick={confirm.close}>
              Cancel
            </Button>
            <Button color="red" loading={removeAll.isPending} onClick={() => removeAll.mutate()}>
              Remove all
            </Button>
          </Group>
        </Stack>
      </Modal>
    </Stack>
  );
}
