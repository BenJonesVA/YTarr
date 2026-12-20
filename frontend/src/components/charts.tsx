import {
  Card,
  Group,
  SegmentedControl,
  Table,
  Text,
  Title,
  useComputedColorScheme,
} from "@mantine/core";
import { useState, type ReactNode } from "react";

/** Categorical slots 1 and 2, stepped separately for each surface (validated pairs). */
export function useSeriesColors() {
  const dark = useComputedColorScheme("dark") === "dark";
  return dark ? { s1: "#338ced", s2: "#e76624" } : { s1: "#257de0", s2: "#f47230" };
}

export const gb = (n: number | null | undefined) => (n == null ? null : Math.round(n / 1e8) / 10);

/** A chart with a table view of the same numbers, for screen readers and exact values. */
export function ChartCard({
  title,
  description,
  columns,
  rows,
  children,
}: Readonly<{
  title: string;
  description?: ReactNode;
  columns: string[];
  rows: (string | number)[][];
  children: ReactNode;
}>) {
  const [view, setView] = useState("chart");
  return (
    <Card withBorder padding="lg">
      <Group justify="space-between" align="flex-start" mb="md">
        <div>
          <Title order={4}>{title}</Title>
          {description && (
            <Text size="sm" c="dimmed">
              {description}
            </Text>
          )}
        </div>
        <SegmentedControl
          size="xs"
          value={view}
          onChange={setView}
          data={[
            { value: "chart", label: "Chart" },
            { value: "table", label: "Table" },
          ]}
          aria-label={`${title}: chart or table`}
        />
      </Group>
      {view === "chart" ? (
        children
      ) : (
        <Table.ScrollContainer minWidth={300} mah={320}>
          <Table striped stickyHeader>
            <Table.Thead>
              <Table.Tr>
                {columns.map((c) => (
                  <Table.Th key={c}>{c}</Table.Th>
                ))}
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {rows.map((r) => (
                <Table.Tr key={String(r[0])}>
                  {r.map((v, i) => (
                    <Table.Td key={columns[i]}>{v}</Table.Td>
                  ))}
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </Table.ScrollContainer>
      )}
    </Card>
  );
}

export function StatTile({
  label,
  value,
  hint,
}: Readonly<{ label: string; value: ReactNode; hint?: ReactNode }>) {
  return (
    <Card withBorder padding="md">
      <Text size="xs" c="dimmed" tt="uppercase" fw={600}>
        {label}
      </Text>
      <Text size="xl" fw={700} mt={4}>
        {value}
      </Text>
      {hint && (
        <Text size="xs" c="dimmed" mt={2}>
          {hint}
        </Text>
      )}
    </Card>
  );
}
