import { AreaChart, BarChart } from "@mantine/charts";
import {
  Anchor,
  Card,
  Center,
  Group,
  Loader,
  Progress,
  SegmentedControl,
  SimpleGrid,
  Stack,
  Table,
  Text,
  Title,
} from "@mantine/core";
import { useQuery } from "@tanstack/react-query";
import dayjs from "dayjs";
import { useState } from "react";
import { Link } from "react-router";
import { api, type StatsOverview } from "../api";
import { ChartCard, StatTile, gb, useSeriesColors } from "../components/charts";
import { bytes } from "../format";

const pct = (part: number, whole: number) => (whole ? `${Math.round((part / whole) * 100)}%` : "—");

export function StatsPage() {
  const [days, setDays] = useState("30");
  const stats = useQuery({
    queryKey: ["stats", days],
    queryFn: () => api<StatsOverview>(`/api/stats?days=${days}`),
  });
  const { s1, s2 } = useSeriesColors();

  if (!stats.data) {
    return (
      <Center p="xl">
        <Loader />
      </Center>
    );
  }
  const d = stats.data;
  const t = d.totals;
  const label = (day: string) => dayjs(day).format(d.days > 90 ? "MMM YYYY" : "MMM D");
  const library = d.series.map((p) => ({ day: label(p.day), GB: gb(p.library_bytes) }));
  const activity = d.series.map((p) => ({
    day: label(p.day),
    Downloaded: p.downloads,
    "Removed by cleanup": p.cleaned,
  }));
  const biggest = d.top_channels[0]?.bytes ?? 0;

  return (
    <Stack>
      <Group justify="space-between">
        <Title order={2}>Stats</Title>
        <SegmentedControl
          value={days}
          onChange={setDays}
          data={[
            { value: "30", label: "30 days" },
            { value: "90", label: "90 days" },
            { value: "365", label: "1 year" },
          ]}
          aria-label="Time range"
        />
      </Group>

      <SimpleGrid cols={{ base: 2, sm: 3, lg: 6 }}>
        <StatTile
          label="Videos"
          value={t.videos.toLocaleString()}
          hint={`${t.hours.toLocaleString()} hours · ${t.shorts} shorts`}
        />
        <StatTile
          label="Library size"
          value={bytes(t.bytes)}
          hint={`${bytes(t.freed_bytes)} freed by cleanup`}
        />
        <StatTile
          label="Free space"
          value={t.free_bytes == null ? "—" : bytes(t.free_bytes)}
          hint="on the media disk"
        />
        <StatTile
          label="Channels"
          value={t.channels}
          hint={t.paused_channels ? `${t.paused_channels} paused` : "all active"}
        />
        <StatTile
          label="Watched"
          value={d.plex ? pct(t.watched, t.tracked) : "—"}
          hint={
            d.plex
              ? `${t.watched.toLocaleString()} ${t.watched === 1 ? "video" : "videos"}, in Plex`
              : "Connect Plex to see this"
          }
        />
        <StatTile
          label="Waiting"
          value={t.queued}
          hint={
            <>
              in the queue ·{" "}
              {t.failed ? (
                <Anchor component={Link} to="/queue" size="xs">
                  {t.failed} failed
                </Anchor>
              ) : (
                "none failed"
              )}
            </>
          }
        />
      </SimpleGrid>

      <ChartCard
        title="Library size"
        description="Space used by downloaded videos, in GB. Days before YTarr kept stats are estimated from the files on disk now."
        columns={["Day", "Videos", "Size"]}
        rows={d.series
          .filter((p) => p.library_bytes != null)
          .map((p) => [p.day, p.library_videos ?? 0, bytes(p.library_bytes)])
          .reverse()}
      >
        <AreaChart
          h={240}
          data={library}
          dataKey="day"
          series={[{ name: "GB", color: s1 }]}
          curveType="monotone"
          gridAxis="x"
          withDots={library.filter((p) => p.GB != null).length < 3}
          connectNulls
          strokeWidth={2}
          fillOpacity={0.15}
          unit=" GB"
          tickLine="none"
          aria-label="Library size over time"
        />
      </ChartCard>

      <ChartCard
        title="Downloads and cleanup"
        description="Videos downloaded and videos removed by cleanup rules, per day."
        columns={["Day", "Downloaded", "Removed by cleanup", "Failed"]}
        rows={d.series
          .filter((p) => p.downloads || p.cleaned || p.failed)
          .map((p) => [p.day, p.downloads, p.cleaned, p.failed])
          .reverse()}
      >
        <BarChart
          h={240}
          data={activity}
          dataKey="day"
          series={[
            { name: "Downloaded", color: s1 },
            { name: "Removed by cleanup", color: s2 },
          ]}
          withLegend
          legendProps={{ verticalAlign: "top", height: 36 }}
          gridAxis="x"
          tickLine="none"
          barProps={{ radius: [4, 4, 0, 0] }}
          maxBarWidth={18}
          aria-label="Downloads and cleanup per day"
        />
      </ChartCard>

      <Card withBorder padding="lg">
        <Title order={4} mb="md">
          Biggest channels
        </Title>
        {d.top_channels.length === 0 ? (
          <Text c="dimmed">Nothing downloaded yet.</Text>
        ) : (
          <Table verticalSpacing="xs">
            <Table.Thead>
              <Table.Tr>
                <Table.Th>Channel</Table.Th>
                <Table.Th w="40%">Size</Table.Th>
                <Table.Th ta="right">Videos</Table.Th>
                {d.plex && <Table.Th ta="right">Watched</Table.Th>}
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {d.top_channels.map((c) => (
                <Table.Tr key={c.id}>
                  <Table.Td>
                    <Anchor component={Link} to={`/channels/${c.id}`}>
                      {c.name}
                    </Anchor>
                  </Table.Td>
                  <Table.Td>
                    <Group gap="sm" wrap="nowrap">
                      <Progress
                        value={biggest ? (c.bytes / biggest) * 100 : 0}
                        color={s1}
                        size="sm"
                        flex={1}
                        aria-label={`${c.name}: ${bytes(c.bytes)}`}
                      />
                      <Text size="sm" w={70} ta="right">
                        {bytes(c.bytes)}
                      </Text>
                    </Group>
                  </Table.Td>
                  <Table.Td ta="right">{c.videos}</Table.Td>
                  {d.plex && (
                    <Table.Td ta="right">
                      {c.watched === null ? "—" : pct(c.watched, c.videos)}
                    </Table.Td>
                  )}
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        )}
      </Card>
    </Stack>
  );
}
