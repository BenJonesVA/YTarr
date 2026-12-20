import {
  ActionIcon,
  Button,
  Group,
  MultiSelect,
  NumberInput,
  Paper,
  SegmentedControl,
  Select,
  Stack,
  Text,
  TextInput,
  Tooltip,
} from "@mantine/core";
import { IconInfoCircle, IconPlus, IconTrash } from "@tabler/icons-react";
import type { Channel, RuleCatalog, RuleCond, RuleNode, RuleProp } from "../api";

const MAX_DEPTH = 4;

const DEFAULT_VALUE: Record<string, RuleCond["value"]> = {
  age_days: 90,
  downloaded_days: 30,
  duration_min: 10,
  size_mb: 500,
  rank: 20,
  channel_size_gb: 50,
  disk_free_gb: 100,
  title: "",
  channel: [],
  is_short: true,
  is_live: true,
};
const DEFAULT_OP: Record<string, string> = { disk_free_gb: "lt", duration_min: "lt" };

function groupProps(catalog: RuleCatalog) {
  const groups = new Map<string, { value: string; label: string }[]>();
  for (const p of catalog.properties) {
    const g = groups.get(p.group) ?? [];
    g.push({ value: p.id, label: p.label });
    groups.set(p.group, g);
  }
  return [...groups].map(([group, items]) => ({ group, items }));
}

export function newCond(catalog: RuleCatalog, prop = "age_days"): RuleCond {
  const p = catalog.properties.find((x) => x.id === prop) ?? catalog.properties[0];
  const ops = Object.keys(catalog.operators[p.type]);
  return {
    type: "cond",
    prop: p.id,
    op: DEFAULT_OP[p.id] && ops.includes(DEFAULT_OP[p.id]) ? DEFAULT_OP[p.id] : ops[0],
    value: DEFAULT_VALUE[p.id] ?? null,
  };
}

/** One line of plain English for a rule's conditions, for the rule list. */
export function describe(
  node: RuleNode,
  catalog: RuleCatalog | undefined,
  channelName: (id: string) => string,
): string {
  if (!catalog) return "";
  const parts = node.items.map((i) => {
    if (i.type === "group") return `(${describe(i, catalog, channelName)})`;
    const p = catalog.properties.find((x) => x.id === i.prop);
    if (!p) return i.prop;
    const op = catalog.operators[p.type][i.op] ?? i.op;
    if (p.type === "bool") return `${p.label.toLowerCase()}: ${i.value ? "yes" : "no"}`;
    let v: string;
    if (p.type === "channel") v = (i.value as string[]).map(channelName).join(", ");
    else if (p.type === "text") v = `"${i.value}"`;
    else v = `${i.value}${p.unit ? ` ${p.unit}` : ""}`;
    return `${p.label.toLowerCase()} ${op} ${v}`;
  });
  return parts.join(node.match === "all" ? " and " : " or ");
}

function ValueInput({
  prop,
  cond,
  channels,
  onChange,
}: {
  prop: RuleProp;
  cond: RuleCond;
  channels: Channel[];
  onChange: (v: RuleCond["value"]) => void;
}) {
  switch (prop.type) {
    case "number":
      return (
        <NumberInput
          aria-label="Value"
          w={150}
          min={0}
          decimalScale={2}
          value={typeof cond.value === "number" ? cond.value : ""}
          onChange={(v) => onChange(typeof v === "number" ? v : null)}
          rightSection={
            prop.unit ? (
              <Text size="xs" c="dimmed" pr={4}>
                {prop.unit}
              </Text>
            ) : undefined
          }
          rightSectionWidth={prop.unit ? 60 : undefined}
        />
      );
    case "text":
      return (
        <TextInput
          aria-label="Value"
          w={220}
          value={typeof cond.value === "string" ? cond.value : ""}
          onChange={(e) => onChange(e.currentTarget.value)}
          placeholder={cond.op.includes("matches") ? "regular expression" : "text"}
        />
      );
    case "bool":
      return (
        <SegmentedControl
          size="xs"
          data={[
            { value: "true", label: "Yes" },
            { value: "false", label: "No" },
          ]}
          value={cond.value === false ? "false" : "true"}
          onChange={(v) => onChange(v === "true")}
        />
      );
    case "channel":
      return (
        <MultiSelect
          aria-label="Channels"
          miw={240}
          maw={420}
          searchable
          placeholder="Pick channels"
          data={channels.map((c) => ({ value: c.id, label: c.name }))}
          value={Array.isArray(cond.value) ? cond.value : []}
          onChange={onChange}
        />
      );
  }
}

function CondRow({
  cond,
  catalog,
  channels,
  onChange,
  onRemove,
}: {
  cond: RuleCond;
  catalog: RuleCatalog;
  channels: Channel[];
  onChange: (c: RuleCond) => void;
  onRemove?: () => void;
}) {
  const prop = catalog.properties.find((p) => p.id === cond.prop) ?? catalog.properties[0];
  const ops = catalog.operators[prop.type];
  return (
    <Group gap="xs" wrap="wrap" align="center">
      <Select
        aria-label="Property"
        w={200}
        allowDeselect={false}
        data={groupProps(catalog)}
        value={cond.prop}
        onChange={(v) => {
          if (!v || v === cond.prop) return;
          const next = newCond(catalog, v);
          const nextType = catalog.properties.find((p) => p.id === v)?.type;
          // Keep the number when switching between two number properties.
          if (nextType === prop.type && prop.type !== "channel") {
            next.op = cond.op;
            if (prop.type !== "number") next.value = cond.value;
          }
          onChange(next);
        }}
      />
      {prop.type !== "bool" && (
        <Select
          aria-label="Operator"
          w={170}
          allowDeselect={false}
          data={Object.entries(ops).map(([value, label]) => ({ value, label }))}
          value={cond.op}
          onChange={(v) => v && onChange({ ...cond, op: v })}
        />
      )}
      {prop.type === "bool" && (
        <Text size="sm" c="dimmed">
          is
        </Text>
      )}
      <ValueInput
        prop={prop}
        cond={cond}
        channels={channels}
        onChange={(value) => onChange({ ...cond, value })}
      />
      {prop.help && (
        <Tooltip label={prop.help} multiline w={300} withArrow>
          <IconInfoCircle size={16} color="var(--mantine-color-dimmed)" />
        </Tooltip>
      )}
      {onRemove && (
        <ActionIcon variant="subtle" color="gray" aria-label="Remove condition" onClick={onRemove}>
          <IconTrash size={16} />
        </ActionIcon>
      )}
    </Group>
  );
}

export function RuleBuilder({
  node,
  catalog,
  channels,
  onChange,
  onRemove,
  depth = 1,
}: {
  node: RuleNode;
  catalog: RuleCatalog;
  channels: Channel[];
  onChange: (n: RuleNode) => void;
  onRemove?: () => void;
  depth?: number;
}) {
  const setItem = (i: number, item: RuleNode["items"][number]) =>
    onChange({ ...node, items: node.items.map((x, j) => (j === i ? item : x)) });
  const removeItem = (i: number) =>
    onChange({ ...node, items: node.items.filter((_, j) => j !== i) });
  const canRemove = node.items.length > 1;

  return (
    <Paper
      withBorder
      p="sm"
      radius="md"
      bg={depth % 2 === 0 ? "var(--mantine-color-dark-6)" : undefined}
    >
      <Stack gap="sm">
        <Group justify="space-between">
          <Group gap="xs">
            <Text size="sm">Match</Text>
            <SegmentedControl
              size="xs"
              data={[
                { value: "all", label: "all" },
                { value: "any", label: "any" },
              ]}
              value={node.match}
              onChange={(v) => onChange({ ...node, match: v as RuleNode["match"] })}
            />
            <Text size="sm">of these</Text>
          </Group>
          {onRemove && (
            <Button
              size="compact-xs"
              variant="subtle"
              color="gray"
              leftSection={<IconTrash size={12} />}
              onClick={onRemove}
            >
              Remove group
            </Button>
          )}
        </Group>
        {node.items.map((item, i) =>
          item.type === "group" ? (
            <RuleBuilder
              key={i}
              node={item}
              catalog={catalog}
              channels={channels}
              depth={depth + 1}
              onChange={(n) => setItem(i, n)}
              onRemove={canRemove ? () => removeItem(i) : undefined}
            />
          ) : (
            <CondRow
              key={i}
              cond={item}
              catalog={catalog}
              channels={channels}
              onChange={(c) => setItem(i, c)}
              onRemove={canRemove ? () => removeItem(i) : undefined}
            />
          ),
        )}
        <Group gap="xs">
          <Button
            size="compact-sm"
            variant="light"
            leftSection={<IconPlus size={14} />}
            onClick={() => onChange({ ...node, items: [...node.items, newCond(catalog)] })}
          >
            Condition
          </Button>
          {depth < MAX_DEPTH && (
            <Button
              size="compact-sm"
              variant="subtle"
              leftSection={<IconPlus size={14} />}
              onClick={() =>
                onChange({
                  ...node,
                  items: [
                    ...node.items,
                    {
                      type: "group",
                      match: node.match === "all" ? "any" : "all",
                      items: [newCond(catalog)],
                    },
                  ],
                })
              }
            >
              Group
            </Button>
          )}
        </Group>
      </Stack>
    </Paper>
  );
}
