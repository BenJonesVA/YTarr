import {
  Badge,
  Button,
  Center,
  Group,
  Loader,
  SegmentedControl,
  Select,
  Stack,
  Table,
  Text,
  Title,
  Tooltip,
} from "@mantine/core";
import { useInfiniteQuery } from "@tanstack/react-query";
import dayjs from "dayjs";
import { Link, useSearchParams } from "react-router";
import { api, type ActivityEvent } from "../api";
import { ago } from "../format";

const PAGE = 100;
export const levelColor = { info: "gray", warning: "orange", error: "red" } as const;
const KINDS = [
  { value: "download", label: "Downloads" },
  { value: "sync", label: "Syncs" },
  { value: "video", label: "Video actions" },
  { value: "channel", label: "Channels" },
  { value: "import", label: "Imports" },
  { value: "queue", label: "Queue" },
  { value: "throttle", label: "Throttling" },
  { value: "ytdlp", label: "yt-dlp" },
  { value: "release", label: "YTarr releases" },
  { value: "settings", label: "Settings" },
];

export function ActivityPage() {
  const [params, setParams] = useSearchParams();
  const level = params.get("level") ?? "";
  const kind = params.get("kind") ?? "";
  const set = (k: string, v: string | null) => {
    const next = new URLSearchParams(params);
    if (v) next.set(k, v);
    else next.delete(k);
    setParams(next, { replace: true });
  };

  const events = useInfiniteQuery({
    queryKey: ["activity", level, kind],
    initialPageParam: null as number | null,
    queryFn: ({ pageParam }) => {
      const q = new URLSearchParams({ limit: String(PAGE) });
      if (pageParam) q.set("before", String(pageParam));
      if (level) q.set("level", level);
      if (kind) q.set("kind", kind);
      return api<ActivityEvent[]>(`/api/activity?${q}`);
    },
    getNextPageParam: (last) => (last.length === PAGE ? last[last.length - 1].id : null),
  });
  const rows = events.data?.pages.flat() ?? [];

  return (
    <Stack>
      <Title order={2}>Activity</Title>
      <Group>
        <SegmentedControl
          value={level}
          onChange={(v) => set("level", v)}
          data={[
            { value: "", label: "Everything" },
            { value: "warning", label: "Warnings & errors" },
            { value: "error", label: "Errors" },
          ]}
        />
        <Select
          placeholder="All kinds"
          clearable
          data={KINDS}
          value={kind || null}
          onChange={(v) => set("kind", v)}
          w={180}
        />
      </Group>
      {events.isPending ? (
        <Center p="xl">
          <Loader />
        </Center>
      ) : rows.length === 0 ? (
        <Text c="dimmed">Nothing yet.</Text>
      ) : (
        <Table.ScrollContainer minWidth={640}>
          <Table verticalSpacing={6}>
            <Table.Tbody>
              {rows.map((e) => (
                <Table.Tr key={e.id}>
                  <Table.Td w={110} style={{ whiteSpace: "nowrap" }}>
                    <Tooltip label={dayjs(e.ts).format("YYYY-MM-DD HH:mm:ss")}>
                      <Text size="xs" c="dimmed">
                        {ago(e.ts)}
                      </Text>
                    </Tooltip>
                  </Table.Td>
                  <Table.Td w={90}>
                    <Badge size="xs" color={levelColor[e.level]} variant="light" fullWidth>
                      {e.kind}
                    </Badge>
                  </Table.Td>
                  <Table.Td>
                    <Text size="sm" c={e.level === "error" ? "red" : undefined}>
                      {e.message}
                    </Text>
                  </Table.Td>
                  <Table.Td w={100}>
                    {e.channel_id && (
                      <Text size="xs" component={Link} to={`/channels/${e.channel_id}`} c="dimmed">
                        channel →
                      </Text>
                    )}
                  </Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </Table.ScrollContainer>
      )}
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
