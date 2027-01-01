import { BarChart } from "@mantine/charts";
import { SimpleGrid, Stack } from "@mantine/core";
import { useQuery } from "@tanstack/react-query";
import dayjs from "dayjs";
import { api, type ChannelStats as Stats } from "../api";
import { bytes, duration } from "../format";
import { ChartCard, StatTile, useSeriesColors } from "./charts";

function every(days: number | null): string {
  if (days == null) return "—";
  if (days < 1.5) return "daily";
  if (days < 10) return `every ${Math.round(days)} days`;
  if (days < 45) return `every ${Math.round(days / 7)} weeks`;
  return `every ${Math.round(days / 30)} months`;
}

export function ChannelStats({ id }: Readonly<{ id: string }>) {
  const stats = useQuery({
    queryKey: ["channel-stats", id],
    queryFn: () => api<Stats>(`/api/channels/${id}/stats`),
  });
  const { s1 } = useSeriesColors();
  const s = stats.data;
  if (!s) return null;
  // Start at the first month with an upload, so a young channel's chart isn't mostly empty.
  const first = s.uploads_per_month.findIndex((m) => m.uploads > 0);
  const active = first < 0 ? [] : s.uploads_per_month.slice(first);
  const months = active.map((m) => ({
    month: dayjs(`${m.month}-01`).format(active.length > 12 ? "MMM YY" : "MMM"),
    Uploads: m.uploads,
  }));
  return (
    <Stack>
      <SimpleGrid cols={{ base: 2, sm: 3, lg: 6 }}>
        <StatTile label="On disk" value={s.downloaded} hint={bytes(s.bytes)} />
        <StatTile
          label="Watched"
          value={
            s.plex && s.downloaded && s.watched !== null
              ? `${Math.round((s.watched / s.downloaded) * 100)}%`
              : "—"
          }
          hint={
            s.watched === null
              ? "Ignored for this channel"
              : s.plex
                ? `${s.watched} ${s.watched === 1 ? "video" : "videos"}, in Plex`
                : "Connect Plex to see this"
          }
        />
        <StatTile label="Uploads" value={every(s.days_between_uploads)} hint="over the last 20" />
        <StatTile label="Typical length" value={duration(s.avg_duration) || "—"} hint="average" />
        <StatTile
          label="Known videos"
          value={s.known}
          hint={`${s.skipped} skipped · ${s.failed} failed`}
        />
        <StatTile
          label="Cleaned up"
          value={s.deleted}
          hint={`${bytes(s.freed_bytes)} freed by rules`}
        />
      </SimpleGrid>
      {active.length > 0 && (
        <ChartCard
          title="Uploads per month"
          description="Every video YTarr knows of from this channel, downloaded or not, by upload date."
          columns={["Month", "Uploads"]}
          rows={active.map((m) => [m.month, m.uploads]).reverse()}
        >
          <BarChart
            h={140}
            data={months}
            dataKey="month"
            series={[{ name: "Uploads", color: s1 }]}
            gridAxis="x"
            tickLine="none"
            barProps={{ radius: [4, 4, 0, 0] }}
            maxBarWidth={24}
            yAxisProps={{ allowDecimals: false }}
            aria-label="Uploads per month"
          />
        </ChartCard>
      )}
    </Stack>
  );
}
