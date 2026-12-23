import {
  Alert,
  Anchor,
  Button,
  Code,
  CopyButton,
  Group,
  List,
  Loader,
  SegmentedControl,
  Stack,
  Text,
} from "@mantine/core";
import { IconCheck, IconDownload, IconPuzzle } from "@tabler/icons-react";
import { useMutation } from "@tanstack/react-query";
import dayjs from "dayjs";
import { useEffect, useState, type ReactNode } from "react";
import { del, post, postDownload, type Profile } from "../api";

type BrowserId = "chrome" | "edge" | "brave" | "opera" | "firefox";

const BROWSERS: { value: BrowserId; label: string; page: string }[] = [
  { value: "chrome", label: "Chrome", page: "chrome://extensions" },
  { value: "edge", label: "Edge", page: "edge://extensions" },
  { value: "brave", label: "Brave", page: "brave://extensions" },
  { value: "opera", label: "Opera", page: "opera://extensions" },
  { value: "firefox", label: "Firefox", page: "about:debugging#/runtime/this-firefox" },
];

function thisBrowser(): BrowserId {
  const ua = navigator.userAgent;
  if (ua.includes("Firefox/")) return "firefox";
  if (ua.includes("Edg/")) return "edge";
  if (ua.includes("OPR/")) return "opera";
  return "brave" in navigator ? "brave" : "chrome";
}

const isPhone = () => /Android|iPhone|iPad|Mobile/.test(navigator.userAgent);

/** The connection code the extension takes: this server's address plus the token. */
function connectionCode(token: string): string {
  const json = JSON.stringify({ s: window.location.origin, t: token });
  const b64 = btoa(json).replaceAll("+", "-").replaceAll("/", "_");
  let end = b64.length;
  while (b64[end - 1] === "=") end--; // base64url drops the padding
  return "ytarr:" + b64.slice(0, end);
}

function Copyable({ value }: Readonly<{ value: string }>) {
  return (
    <Group gap="xs" wrap="nowrap" mt={4}>
      <Code style={{ wordBreak: "break-all" }}>{value}</Code>
      <CopyButton value={value}>
        {({ copied, copy }) => (
          <Button
            style={{ flexShrink: 0 }}
            size="compact-xs"
            variant="light"
            color={copied ? "teal" : undefined}
            onClick={copy}
          >
            {copied ? "Copied" : "Copy"}
          </Button>
        )}
      </CopyButton>
    </Group>
  );
}

function Waiting({ children }: Readonly<{ children: ReactNode }>) {
  return (
    <Group gap="xs">
      <Loader size="xs" />
      <Text size="sm" c="dimmed">
        {children}
      </Text>
    </Group>
  );
}

/** Download, load and connect the extension, with the steps for one browser. */
function InstallSteps({
  update,
  pending,
  onDownloaded,
  onError,
}: Readonly<{
  update: boolean;
  pending: boolean;
  onDownloaded: () => void;
  onError: (e: Error) => void;
}>) {
  const [browser, setBrowser] = useState(thisBrowser);
  const { page, label } = BROWSERS.find((b) => b.value === browser)!;
  const firefox = browser === "firefox";
  const download = useMutation({
    mutationFn: () =>
      postDownload(
        "/api/me/extension/download",
        { browser: firefox ? "firefox" : "chrome", server: window.location.origin },
        "ytarr-extension.zip",
      ),
    onSuccess: onDownloaded,
    onError,
  });

  return (
    <Stack gap="sm">
      {isPhone() && (
        <Alert color="yellow">Open this page on a computer: phones can't load the extension.</Alert>
      )}
      <SegmentedControl
        size="xs"
        style={{ alignSelf: "flex-start" }}
        aria-label="Your browser"
        data={BROWSERS.map(({ value, label }) => ({ value, label }))}
        value={browser}
        onChange={(v) => setBrowser(v as BrowserId)}
      />
      <List type="ordered" size="sm" spacing="sm">
        <List.Item>
          <Button
            size="xs"
            leftSection={<IconDownload size={14} />}
            loading={download.isPending}
            onClick={() => download.mutate()}
          >
            Download for {label}
          </Button>
          <Text size="xs" c="dimmed" mt={4}>
            This copy is connected to your account, so don't share it.
          </Text>
        </List.Item>
        <List.Item>
          Unzip it into a folder you'll keep: {label} runs the extension from there.
        </List.Item>
        <List.Item>
          Open this address in a new tab:
          <Copyable value={page} />
        </List.Item>
        {update && !firefox && (
          <List.Item>Choose Remove on the old YTarr extension, if it's listed.</List.Item>
        )}
        {firefox ? (
          <List.Item>
            Choose <b>Load Temporary Add-on</b> and pick <Code>manifest.json</Code> in the unzipped
            folder. Firefox removes it when it restarts, so you'd load it again then.
          </List.Item>
        ) : (
          <List.Item>
            Turn on <b>Developer mode</b>, choose <b>Load unpacked</b> and pick the unzipped folder.
          </List.Item>
        )}
      </List>
      {pending && <Waiting>Waiting for the extension to connect…</Waiting>}
    </Stack>
  );
}

function ConnectWithCode({
  code,
  loading,
  onCreate,
}: Readonly<{ code: string | null; loading: boolean; onCreate: () => void }>) {
  if (!code) {
    return (
      <Text size="xs" c="dimmed">
        Is the extension already in this browser but disconnected?{" "}
        <Anchor component="button" type="button" size="xs" disabled={loading} onClick={onCreate}>
          Connect with a code
        </Anchor>
      </Text>
    );
  }
  return (
    <Stack gap={6}>
      <Text size="sm">
        Click the YTarr icon in your browser's toolbar (it may be under the puzzle-piece menu),
        choose Connect to YTarr and paste this code. Keep it private: it lets that browser update
        your YouTube cookies and send videos as you.
      </Text>
      <Copyable value={code} />
      <Waiting>Waiting for the extension…</Waiting>
    </Stack>
  );
}

export function ExtensionSetup({
  profile: p,
  onChange,
  onError,
}: Readonly<{
  profile: Profile;
  onChange: (p: Profile) => void;
  onError: (e: Error) => void;
}>) {
  const ext = p.extension;
  const connected = ext.paired && !!(ext.synced_at || ext.browser);
  const [code, setCode] = useState<string | null>(null);
  // The extension's "new version" notice links here.
  const [open, setOpen] = useState(() => window.location.hash === "#extension");
  const [justConnected, setJustConnected] = useState(false);
  const [waiting, setWaiting] = useState(false);

  useEffect(() => {
    if (window.location.hash === "#extension")
      document.getElementById("extension")?.scrollIntoView({ block: "start" });
  }, []);
  useEffect(() => {
    if (!waiting || ext.pending || !connected) return;
    setWaiting(false);
    setCode(null);
    setOpen(false);
    setJustConnected(true);
  }, [waiting, ext.pending, connected]);

  const pair = useMutation({
    mutationFn: () => post<{ token: string; profile: Profile }>("/api/me/extension"),
    onSuccess: (r) => {
      setCode(connectionCode(r.token));
      setWaiting(true);
      onChange(r.profile);
    },
    onError,
  });
  const unpair = useMutation({
    mutationFn: () => del<Profile>("/api/me/extension"),
    onSuccess: (r) => {
      setCode(null);
      setWaiting(false);
      setJustConnected(false);
      onChange(r);
    },
    onError,
  });

  const disconnect = (ext.paired || ext.pending) && (
    <Button
      variant="subtle"
      color="red"
      size="xs"
      onClick={() => unpair.mutate()}
      loading={unpair.isPending}
    >
      Disconnect
    </Button>
  );
  const steps = (
    <InstallSteps
      update={connected}
      pending={ext.pending}
      onDownloaded={() => {
        setCode(null);
        setWaiting(true);
        onChange({ ...p, extension: { ...ext, pending: true } });
      }}
      onError={onError}
    />
  );

  if (connected) {
    return (
      <Stack gap="sm">
        {justConnected && (
          <Alert color="teal" icon={<IconCheck size={16} />}>
            The extension is connected. Refresh any open YouTube tabs to see the YTarr button.
          </Alert>
        )}
        <Group>
          <IconPuzzle size={18} />
          <Text size="sm">
            Connected{ext.browser ? ` in ${ext.browser}` : ""} ·{" "}
            {ext.synced_at
              ? `cookies sent ${dayjs(ext.synced_at).fromNow()}`
              : "no cookies sent yet: sign in to YouTube there, and check that sharing is on in the extension's settings"}
          </Text>
          <Button variant="default" size="xs" onClick={() => setOpen((o) => !o)}>
            {open ? "Hide steps" : "Update or change browser"}
          </Button>
          {disconnect}
        </Group>
        {open && (
          <>
            <Text size="sm" c="dimmed">
              One browser is connected at a time. This one keeps working until the new copy connects.
            </Text>
            {steps}
          </>
        )}
      </Stack>
    );
  }

  return (
    <Stack gap="sm">
      <Text size="sm" c="dimmed">
        It sends your YouTube cookies to YTarr every few hours and whenever you sign in, so they
        never go stale. It also adds a YTarr button to videos on YouTube, to download or request
        them. It reads no other site.
      </Text>
      {!code && steps}
      <ConnectWithCode code={code} loading={pair.isPending} onCreate={() => pair.mutate()} />
      <Group>{disconnect}</Group>
    </Stack>
  );
}
