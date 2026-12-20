import {
  Alert,
  Anchor,
  Badge,
  Button,
  Center,
  Group,
  Loader,
  Menu,
  MultiSelect,
  NumberInput,
  Paper,
  SegmentedControl,
  SimpleGrid,
  Stack,
  Switch,
  Table,
  Text,
  TextInput,
  Title,
} from "@mantine/core";
import { useDebouncedValue } from "@mantine/hooks";
import { notifications } from "@mantine/notifications";
import { IconArrowLeft, IconTemplate, IconTrash } from "@tabler/icons-react";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import {
  api,
  del,
  post,
  put,
  type Channel,
  type Rule,
  type RuleCatalog,
  type RuleCond,
  type RuleInput,
  type RuleNode,
  type VideoList,
} from "../api";
import { RuleBuilder } from "../components/RuleBuilder";
import { bytes, date } from "../format";

const c = (prop: string, op: string, value: RuleCond["value"]): RuleCond => ({
  type: "cond",
  prop,
  op,
  value,
});
const all = (...items: RuleNode["items"]): RuleNode => ({ type: "group", match: "all", items });

const TEMPLATES: { name: string; description: string; conditions: RuleNode }[] = [
  {
    name: "Keep the newest 20 per channel",
    description: "Older videos go once a channel has more than 20 downloaded.",
    conditions: all(c("rank", "gt", 20)),
  },
  {
    name: "Shorts older than 2 weeks",
    description: "Shorts are rarely rewatched.",
    conditions: all(c("is_short", "is", true), c("age_days", "gt", 14)),
  },
  {
    name: "Older than a year",
    description: "Anything published more than 365 days ago.",
    conditions: all(c("age_days", "gt", 365)),
  },
  {
    name: "Cap each channel at 50 GB",
    description: "Removes a channel's oldest videos until it's under 50 GB.",
    conditions: all(c("channel_size_gb", "gt", 50)),
  },
  {
    name: "Keep 100 GB free",
    description: "When the disk runs low, the oldest videos across all channels go first.",
    conditions: all(c("disk_free_gb", "lt", 100)),
  },
  {
    name: "Old livestreams",
    description: "Livestream recordings older than 30 days.",
    conditions: all(c("is_live", "is", true), c("age_days", "gt", 30)),
  },
  {
    name: "Watched in Plex a week ago",
    description: "Needs Plex connected. Videos you finished more than 7 days ago.",
    conditions: all(c("plex_watched", "is", true), c("plex_watched_days", "gt", 7)),
  },
];

const BLANK: RuleInput = {
  name: "",
  enabled: true,
  dry_run: true,
  channel_ids: [],
  grace_days: 7,
  conditions: all(c("age_days", "gt", 90)),
};

function Preview({ body, channels }: { body: RuleInput; channels: Channel[] }) {
  const [debounced] = useDebouncedValue(body, 400);
  const preview = useQuery({
    queryKey: ["cleanup", "preview", JSON.stringify({ ...debounced, name: "x" })],
    queryFn: () => post<VideoList>("/api/cleanup/preview", { ...debounced, name: "preview" }),
    placeholderData: keepPreviousData,
    retry: false,
  });
  const names = Object.fromEntries(channels.map((ch) => [ch.id, ch.name]));
  return (
    <Paper withBorder p="md" radius="md">
      <Stack gap="sm">
        <Group justify="space-between">
          <Title order={4}>Preview</Title>
          {preview.isFetching && <Loader size="xs" />}
        </Group>
        {preview.error ? (
          <Alert color="orange">{(preview.error as Error).message}</Alert>
        ) : preview.data ? (
          <>
            <Text size="sm">
              Right now this rule would pick{" "}
              <b>
                {preview.data.count} video{preview.data.count === 1 ? "" : "s"}
              </b>{" "}
              ({bytes(preview.data.bytes)}).{" "}
              <Text span c="dimmed" size="sm">
                Pinned videos are never picked. Other rules aren't taken into account here.
              </Text>
            </Text>
            {preview.data.items.length > 0 && (
              <Table.ScrollContainer minWidth={560} mah={420}>
                <Table verticalSpacing={4} stickyHeader>
                  <Table.Thead>
                    <Table.Tr>
                      <Table.Th>Title</Table.Th>
                      <Table.Th>Channel</Table.Th>
                      <Table.Th>Uploaded</Table.Th>
                      <Table.Th>Size</Table.Th>
                    </Table.Tr>
                  </Table.Thead>
                  <Table.Tbody>
                    {preview.data.items.map((v) => (
                      <Table.Tr key={v.id}>
                        <Table.Td>
                          <Text size="sm" lineClamp={1} title={v.title}>
                            {v.title}
                          </Text>
                        </Table.Td>
                        <Table.Td>
                          <Text size="sm" lineClamp={1}>
                            {v.channel_name ?? names[v.channel_id]}
                          </Text>
                        </Table.Td>
                        <Table.Td style={{ whiteSpace: "nowrap" }}>
                          <Text size="sm">{date(v.published_at)}</Text>
                        </Table.Td>
                        <Table.Td style={{ whiteSpace: "nowrap" }}>
                          <Text size="sm">{bytes(v.size_bytes)}</Text>
                        </Table.Td>
                      </Table.Tr>
                    ))}
                  </Table.Tbody>
                </Table>
              </Table.ScrollContainer>
            )}
            {preview.data.count > preview.data.items.length && (
              <Text size="xs" c="dimmed">
                Showing the oldest {preview.data.items.length}.
              </Text>
            )}
          </>
        ) : (
          <Loader size="sm" />
        )}
      </Stack>
    </Paper>
  );
}

export function RuleEditorPage() {
  const { id } = useParams();
  const isNew = !id || id === "new";
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [form, setForm] = useState<RuleInput | null>(isNew ? BLANK : null);

  const catalog = useQuery({
    queryKey: ["cleanup", "properties"],
    queryFn: () => api<RuleCatalog>("/api/cleanup/properties"),
    staleTime: Infinity,
  });
  const channels = useQuery({
    queryKey: ["channels"],
    queryFn: () => api<Channel[]>("/api/channels"),
  });
  const rule = useQuery({
    queryKey: ["cleanup", "rule", id],
    queryFn: () => api<Rule>(`/api/cleanup/rules/${id}`),
    enabled: !isNew,
  });
  useEffect(() => {
    if (rule.data && form === null) {
      const { name, enabled, dry_run, channel_ids, grace_days, conditions } = rule.data;
      setForm({ name, enabled, dry_run, channel_ids, grace_days, conditions });
    }
  }, [rule.data, form]);

  const save = useMutation({
    mutationFn: (body: RuleInput) =>
      isNew ? post<Rule>("/api/cleanup/rules", body) : put<Rule>(`/api/cleanup/rules/${id}`, body),
    onSuccess: (r) => {
      qc.invalidateQueries({ queryKey: ["cleanup"] });
      notifications.show({
        color: "teal",
        message: r.dry_run
          ? `Saved "${r.name}" as a dry run: nothing will be deleted.`
          : `Saved "${r.name}". ${r.leaving_count} video(s) are now leaving soon.`,
      });
      navigate("/cleanup");
    },
  });
  const remove = useMutation({
    mutationFn: () => del(`/api/cleanup/rules/${id}`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["cleanup"] });
      navigate("/cleanup");
    },
  });

  if (!form || !catalog.data) {
    return rule.error ? (
      <Alert color="red">Rule not found.</Alert>
    ) : (
      <Center p="xl">
        <Loader />
      </Center>
    );
  }
  const set = <K extends keyof RuleInput>(k: K, v: RuleInput[K]) => setForm({ ...form, [k]: v });
  const chList = channels.data ?? [];

  return (
    <Stack maw={1100}>
      <Anchor component={Link} to="/cleanup" size="sm">
        <Group gap={4}>
          <IconArrowLeft size={14} /> Cleanup
        </Group>
      </Anchor>
      <Group justify="space-between">
        <Title order={2}>{isNew ? "New cleanup rule" : form.name || "Cleanup rule"}</Title>
        {isNew && (
          <Menu position="bottom-end" width={320}>
            <Menu.Target>
              <Button variant="default" leftSection={<IconTemplate size={16} />}>
                Start from a template
              </Button>
            </Menu.Target>
            <Menu.Dropdown>
              {TEMPLATES.map((t) => (
                <Menu.Item
                  key={t.name}
                  onClick={() => setForm({ ...form, name: t.name, conditions: t.conditions })}
                >
                  <Text size="sm">{t.name}</Text>
                  <Text size="xs" c="dimmed">
                    {t.description}
                  </Text>
                </Menu.Item>
              ))}
            </Menu.Dropdown>
          </Menu>
        )}
      </Group>

      <Paper withBorder p="md" radius="md">
        <Stack>
          <SimpleGrid cols={{ base: 1, sm: 2 }}>
            <TextInput
              label="Name"
              required
              value={form.name}
              onChange={(e) => set("name", e.currentTarget.value)}
            />
            <NumberInput
              label="Grace period (days)"
              description='Matched videos show as "Leaving soon" this long before their files are deleted.'
              min={0}
              max={365}
              value={form.grace_days}
              onChange={(v) => set("grace_days", typeof v === "number" ? v : 0)}
            />
          </SimpleGrid>
          <Stack gap={4}>
            <Text size="sm" fw={500}>
              Applies to
            </Text>
            <Group align="flex-start">
              <SegmentedControl
                data={[
                  { value: "all", label: "All channels" },
                  { value: "some", label: "Selected channels" },
                ]}
                value={form.channel_ids.length ? "some" : "all"}
                onChange={(v) =>
                  set("channel_ids", v === "all" ? [] : chList.slice(0, 1).map((ch) => ch.id))
                }
              />
              {form.channel_ids.length > 0 && (
                <MultiSelect
                  flex={1}
                  searchable
                  data={chList.map((ch) => ({ value: ch.id, label: ch.name }))}
                  value={form.channel_ids}
                  onChange={(v) => set("channel_ids", v)}
                />
              )}
            </Group>
          </Stack>
          <Group>
            <Switch
              label="Dry run"
              description="Only report what would be removed"
              checked={form.dry_run}
              onChange={(e) => set("dry_run", e.currentTarget.checked)}
            />
            <Switch
              label="Enabled"
              checked={form.enabled}
              onChange={(e) => set("enabled", e.currentTarget.checked)}
            />
          </Group>
        </Stack>
      </Paper>

      <Stack gap={4}>
        <Group gap="xs">
          <Title order={4}>Remove downloaded videos that…</Title>
        </Group>
        <RuleBuilder
          node={form.conditions}
          catalog={catalog.data}
          channels={chList}
          onChange={(n) => set("conditions", n)}
        />
        <Text size="xs" c="dimmed">
          Videos are checked oldest first. Kept (pinned) videos are never removed, and a removed
          video is never downloaded again automatically.
        </Text>
      </Stack>

      <Preview body={form} channels={chList} />

      {!form.dry_run && form.enabled && (
        <Alert color="orange" title="This rule will delete files">
          Matching videos are marked "Leaving soon" when you save, and their files are deleted
          {form.grace_days
            ? ` ${form.grace_days} day(s) later`
            : " the next time cleanup runs"}{" "}
          unless they stop matching or you keep them.
        </Alert>
      )}
      {save.error && <Alert color="red">{(save.error as Error).message}</Alert>}
      <Group justify="space-between">
        {!isNew ? (
          <Button
            variant="subtle"
            color="red"
            leftSection={<IconTrash size={16} />}
            loading={remove.isPending}
            onClick={() => remove.mutate()}
          >
            Delete rule
          </Button>
        ) : (
          <span />
        )}
        <Group>
          {form.dry_run && (
            <Badge variant="light" color="blue">
              dry run
            </Badge>
          )}
          <Button variant="default" component={Link} to="/cleanup">
            Cancel
          </Button>
          <Button
            loading={save.isPending}
            disabled={!form.name.trim()}
            onClick={() => save.mutate(form)}
          >
            Save rule
          </Button>
        </Group>
      </Group>
    </Stack>
  );
}
