import {
  Alert,
  Anchor,
  Badge,
  Button,
  Card,
  Code,
  Group,
  Loader,
  Modal,
  SegmentedControl,
  Stack,
  Table,
  Text,
  TextInput,
  Textarea,
  Title,
  Tooltip,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import {
  IconAlertTriangle,
  IconCircleCheck,
  IconExternalLink,
  IconRefresh,
  IconSearch,
} from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { Link } from "react-router";
import {
  api,
  post,
  put,
  type DepFinding,
  type DepPackage,
  type Dependencies,
  type Severity,
} from "../api";
import { ago } from "../format";

const SEVERITY_COLOR: Record<Severity, string> = {
  critical: "red",
  high: "orange",
  moderate: "yellow",
  low: "blue",
  unknown: "gray",
};

const key = (f: DepFinding) => `${f.id}|${f.component}|${f.pkg}`;

/** How the person running YTarr gets the fix, and what a maintainer changes to ship it. */
function fixHint(f: DepFinding, fix: string | null): { user: string; maintainer: ReactNode } {
  const to = fix ?? "a fixed version";
  switch (f.component) {
    case "ytdlp":
      return {
        user: "Fixed when yt-dlp next updates (System page).",
        maintainer: <Code>pip install -U yt-dlp[default]</Code>,
      };
    case "python":
      return {
        user: "Fixed by updating YTarr.",
        maintainer: <Code>{`cd backend && uv lock --upgrade-package ${f.pkg}`}</Code>,
      };
    case "web":
      return {
        user: f.dev ? "Build tool only: never runs on the server." : "Fixed by updating YTarr.",
        maintainer: <Code>{`cd frontend && npm update ${f.pkg}`}</Code>,
      };
    case "pot":
      return {
        user: "Fixed by updating YTarr.",
        maintainer: (
          <>
            Run <Code>npm audit fix --omit=dev --package-lock-only</Code> in{" "}
            <Code>pot-server</Code> to get {f.pkg} {to}, or update <Code>BGUTIL_VERSION</Code>
          </>
        ),
      };
    case "runtime":
      return {
        user: "Fixed by updating YTarr.",
        maintainer: <>Rebuild the image to pick up {to}</>,
      };
    default:
      return {
        user: "Fixed by updating YTarr.",
        maintainer: <Code>docker build --pull --no-cache .</Code>,
      };
  }
}

function Section({
  title,
  right,
  children,
}: {
  title: string;
  right?: ReactNode;
  children: ReactNode;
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

/** Loose version order, good enough to pick the highest of several fixes for one package. */
const cmpVersion = (a: string, b: string) =>
  a.localeCompare(b, undefined, { numeric: true, sensitivity: "base" });

type PkgGroup = { first: DepFinding; list: DepFinding[]; fix: string | null; unfixed: boolean };

/** One row per installed package: the advisories against it, and the version that fixes all. */
function groupByPackage(list: DepFinding[]): PkgGroup[] {
  const groups = new Map<string, PkgGroup>();
  for (const f of list) {
    const k = `${f.component}|${f.pkg}|${f.version}`;
    const g = groups.get(k) ?? { first: f, list: [], fix: null, unfixed: false };
    g.list.push(f);
    if (!f.fixed) g.unfixed = true;
    else if (!g.fix || cmpVersion(f.fixed, g.fix) > 0) g.fix = f.fixed;
    groups.set(k, g);
  }
  // Findings arrive worst first, so each group's first advisory is its worst.
  return [...groups.values()];
}

function PackageRow({
  group,
  components,
  onIgnore,
  onUnignore,
}: {
  group: PkgGroup;
  components: Record<string, string>;
  onIgnore: (f: DepFinding) => void;
  onUnignore: (f: DepFinding) => void;
}) {
  const f = group.first;
  const hint = fixHint(f, group.fix);
  return (
    <Table.Tr style={{ verticalAlign: "top" }}>
      <Table.Td>
        <Text size="sm" fw={500}>
          {f.pkg}{" "}
          <Text span c="dimmed" size="sm">
            {f.version}
          </Text>
        </Text>
        <Group gap={4} mt={2}>
          <Badge size="xs" variant="outline" color="gray">
            {components[f.component] ?? f.component}
          </Badge>
          {f.dev && (
            <Badge size="xs" variant="outline" color="gray">
              build only
            </Badge>
          )}
        </Group>
        {!f.direct && f.via.length > 0 && (
          <Text size="xs" c="dimmed" mt={2}>
            {f.component === "os" ? "Installed as " : "Needed by "}
            {f.via.slice(0, 3).join(", ")}
            {f.via.length > 3 && ` and ${f.via.length - 3} more`}
          </Text>
        )}
      </Table.Td>
      <Table.Td>
        <Stack gap="xs">
          {group.list.map((a) => (
            <Group key={key(a)} gap="xs" wrap="nowrap" align="flex-start">
              <Badge
                color={SEVERITY_COLOR[a.severity]}
                variant="light"
                w={100}
                style={{ flexShrink: 0 }}
              >
                {a.severity}
              </Badge>
              <div style={{ flex: 1, minWidth: 0 }}>
                <Text size="sm">{a.summary}</Text>
                <Anchor href={a.url} target="_blank" rel="noreferrer" size="xs">
                  {[a.id, ...a.aliases.filter((x) => x !== a.id).slice(0, 2)].join(" · ")}{" "}
                  <IconExternalLink size={11} />
                </Anchor>
                {a.fixed && group.list.length > 1 && (
                  <Text span size="xs" c="dimmed">
                    {" "}
                    · fixed in {a.fixed}
                  </Text>
                )}
                {a.ignored && (
                  <Text size="xs" c="dimmed">
                    Ignored {ago(a.ignored.at)}: {a.ignored.reason}
                  </Text>
                )}
              </div>
              {a.ignored ? (
                <Button size="compact-xs" variant="subtle" onClick={() => onUnignore(a)}>
                  Alert again
                </Button>
              ) : (
                <Button size="compact-xs" variant="subtle" color="gray" onClick={() => onIgnore(a)}>
                  Ignore
                </Button>
              )}
            </Group>
          ))}
        </Stack>
      </Table.Td>
      <Table.Td>
        <Text size="sm">
          {group.fix ? `Update to ${group.fix}` : "No fix released yet"}
          {group.fix && group.unfixed && " (some have no fix yet)"}
        </Text>
        <Text size="xs" c="dimmed">
          {hint.user}
        </Text>
        <Text size="xs" c="dimmed" mt={2}>
          Maintainers: {hint.maintainer}
        </Text>
      </Table.Td>
    </Table.Tr>
  );
}

function Findings({
  title,
  list,
  components,
  onIgnore,
  onUnignore,
}: {
  title: string;
  list: DepFinding[];
  components: Record<string, string>;
  onIgnore: (f: DepFinding) => void;
  onUnignore: (f: DepFinding) => void;
}) {
  if (!list.length) return null;
  const groups = groupByPackage(list);
  const n = (k: number, one: string, many: string) => `${k} ${k === 1 ? one : many}`;
  return (
    <Section
      title={`${title}: ${n(list.length, "advisory", "advisories")} in ${n(groups.length, "package", "packages")}`}
    >
      <Table.ScrollContainer minWidth={820}>
        <Table verticalSpacing="sm">
          <Table.Thead>
            <Table.Tr>
              <Table.Th w={200}>Package</Table.Th>
              <Table.Th>Advisories</Table.Th>
              <Table.Th w={260}>Fix</Table.Th>
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {groups.map((g) => (
              <PackageRow
                key={key(g.first)}
                group={g}
                components={components}
                onIgnore={onIgnore}
                onUnignore={onUnignore}
              />
            ))}
          </Table.Tbody>
        </Table>
      </Table.ScrollContainer>
    </Section>
  );
}

const SHOW = 200;

function Installed({
  packages,
  components,
}: {
  packages: DepPackage[];
  components: Record<string, string>;
}) {
  const present = Object.keys(components).filter((c) => packages.some((p) => p.component === c));
  const [component, setComponent] = useState(present[0] ?? "python");
  const [q, setQ] = useState("");
  const inComponent = packages.filter((p) => p.component === component);
  const shown = inComponent.filter((p) => p.name.toLowerCase().includes(q.trim().toLowerCase()));
  return (
    <Section title={`Installed software (${packages.length})`}>
      <Group justify="space-between">
        <SegmentedControl
          size="xs"
          value={component}
          onChange={setComponent}
          data={present.map((c) => ({
            value: c,
            label: `${components[c]} (${packages.filter((p) => p.component === c).length})`,
          }))}
        />
        <TextInput
          size="xs"
          placeholder="Search"
          leftSection={<IconSearch size={14} />}
          value={q}
          onChange={(e) => setQ(e.currentTarget.value)}
        />
      </Group>
      <Table.ScrollContainer minWidth={560}>
        <Table verticalSpacing={4} striped>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>Package</Table.Th>
              <Table.Th>Version</Table.Th>
              <Table.Th>{component === "os" ? "Installed as" : "Needed by"}</Table.Th>
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {shown.slice(0, SHOW).map((p) => (
              <Table.Tr key={`${p.name}@${p.version}`}>
                <Table.Td>
                  <Text size="sm">
                    {p.name}{" "}
                    {p.direct && component !== "os" && (
                      <Badge size="xs" variant="light">
                        direct
                      </Badge>
                    )}{" "}
                    {p.dev && (
                      <Badge size="xs" variant="outline" color="gray">
                        build only
                      </Badge>
                    )}
                  </Text>
                </Table.Td>
                <Table.Td>
                  <Text size="sm" ff="monospace">
                    {p.version}
                  </Text>
                </Table.Td>
                <Table.Td>
                  <Text size="xs" c="dimmed" lineClamp={1}>
                    {p.via.join(", ")}
                  </Text>
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      </Table.ScrollContainer>
      {shown.length > SHOW && (
        <Text size="xs" c="dimmed">
          Showing {SHOW} of {shown.length}. Search to narrow it down.
        </Text>
      )}
    </Section>
  );
}

export function DependenciesPage() {
  const qc = useQueryClient();
  const deps = useQuery({
    queryKey: ["dependencies"],
    queryFn: () => api<Dependencies>("/api/system/dependencies"),
    refetchInterval: (q) => (q.state.data?.running ? 2_000 : false),
  });
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["dependencies"] });
    qc.invalidateQueries({ queryKey: ["health"] });
  };
  const onError = (e: Error) => notifications.show({ color: "red", message: e.message });
  const check = useMutation({
    mutationFn: () => post("/api/system/dependencies/check"),
    onSuccess: refresh,
    onError,
  });
  const setIgnore = useMutation({
    mutationFn: (body: { key: string; reason: string | null }) =>
      put("/api/system/dependencies/ignore", body),
    onSuccess: refresh,
    onError,
  });
  const [ignoring, setIgnoring] = useState<DepFinding | null>(null);
  const [reason, setReason] = useState("");

  if (!deps.data) return <Loader />;
  const { audit, components, enabled, running } = deps.data;
  const findings = audit?.findings ?? [];
  const open = findings.filter((f) => !f.ignored && !f.dev);
  const buildOnly = findings.filter((f) => !f.ignored && f.dev);
  const ignored = findings.filter((f) => f.ignored);
  const unfixed = Object.entries(audit?.os_unfixed ?? {});
  const unfixedTotal = unfixed.reduce((n, [, c]) => n + c, 0);
  const rowProps = {
    components,
    onIgnore: (f: DepFinding) => {
      setReason("");
      setIgnoring(f);
    },
    onUnignore: (f: DepFinding) => setIgnore.mutate({ key: key(f), reason: null }),
  };

  return (
    <Stack maw={1100}>
      <Group justify="space-between">
        <div>
          <Title order={2}>Dependencies</Title>
          <Text size="sm" c="dimmed">
            The third-party software YTarr runs, checked against{" "}
            <Anchor href="https://osv.dev" target="_blank" rel="noreferrer">
              OSV.dev
            </Anchor>{" "}
            once a day.
            {audit?.checked_at && ` Last checked ${ago(audit.checked_at)}.`}
          </Text>
        </div>
        <Button
          leftSection={running ? <Loader size={14} /> : <IconRefresh size={16} />}
          disabled={!enabled || running}
          onClick={() => check.mutate()}
        >
          {running ? "Checking…" : "Check now"}
        </Button>
      </Group>

      {!enabled && (
        <Alert color="gray">
          The daily check is turned off. Turn it on in <Link to="/settings">Settings</Link>.
        </Alert>
      )}
      {audit?.ok === false && (
        <Alert color="orange" icon={<IconAlertTriangle size={18} />}>
          The last check failed: {audit.error}
          {audit.last_success
            ? ` Showing results from ${ago(audit.last_success)}.`
            : " No results yet."}
        </Alert>
      )}
      {audit?.checked_at && audit.last_success && !open.length && (
        <Alert color="teal" icon={<IconCircleCheck size={18} />}>
          No known vulnerabilities in the software YTarr runs.
        </Alert>
      )}

      <Findings title="Vulnerabilities" list={open} {...rowProps} />

      {(audit?.runtimes?.length ?? 0) > 0 && (
        <Section title="Runtimes">
          {audit!.runtimes!.map((r) => (
            <Group key={r.name} justify="space-between">
              <Text size="sm">
                <b>{r.name}</b> {r.running}
                {r.behind && r.latest && (
                  <Badge ml={8} size="sm" variant="light" color="yellow">
                    {r.latest} available
                  </Badge>
                )}
                {r.is_eol && (
                  <Badge ml={8} size="sm" variant="light" color="red">
                    end of life
                  </Badge>
                )}
              </Text>
              <Text size="xs" c="dimmed">
                {r.error ??
                  (r.eol
                    ? `Security fixes until ${r.eol}`
                    : r.name === "Deno"
                      ? "Checked against Deno's GitHub advisories"
                      : "")}
              </Text>
            </Group>
          ))}
        </Section>
      )}

      {unfixedTotal > 0 && (
        <Section title="Waiting on Debian">
          <Text size="sm">
            Debian tracks {unfixedTotal} CVEs in the image's packages that it hasn't fixed in this
            release, many of them minor or disputed. Nothing to do until Debian ships a fix; when it
            does, the fix shows up above as a vulnerability.
          </Text>
          <Text size="xs" c="dimmed">
            {unfixed
              .slice(0, 10)
              .map(([name, n]) => `${name} ${n}`)
              .join(" · ")}
            {unfixed.length > 10 && ` · ${unfixed.length - 10} more packages`}
          </Text>
        </Section>
      )}

      <Findings title="In build tools only" list={buildOnly} {...rowProps} />
      <Findings title="Ignored" list={ignored} {...rowProps} />

      {audit && audit.packages.length > 0 && (
        <Installed packages={audit.packages} components={components} />
      )}

      <Modal
        opened={!!ignoring}
        onClose={() => setIgnoring(null)}
        title={ignoring ? `Ignore ${ignoring.id} in ${ignoring.pkg}?` : ""}
      >
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (!ignoring) return;
            setIgnore.mutate(
              { key: key(ignoring), reason: reason.trim() },
              { onSuccess: () => setIgnoring(null) },
            );
          }}
        >
          <Stack>
            <Textarea
              label="Why is it safe to ignore?"
              description="Kept with the finding, so it can be revisited later."
              placeholder="e.g. only affects the FTP client, which YTarr never uses"
              autosize
              minRows={2}
              maxLength={500}
              value={reason}
              onChange={(e) => setReason(e.currentTarget.value)}
              data-autofocus
            />
            <Group justify="flex-end">
              <Button variant="default" onClick={() => setIgnoring(null)}>
                Cancel
              </Button>
              <Tooltip label="Give a reason first" disabled={!!reason.trim()}>
                <Button type="submit" disabled={!reason.trim()} loading={setIgnore.isPending}>
                  Ignore
                </Button>
              </Tooltip>
            </Group>
          </Stack>
        </form>
      </Modal>
    </Stack>
  );
}
