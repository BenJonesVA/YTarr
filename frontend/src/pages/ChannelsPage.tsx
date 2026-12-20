import {
  Badge,
  Button,
  Card,
  Center,
  Group,
  Loader,
  SegmentedControl,
  SimpleGrid,
  Stack,
  Text,
  TextInput,
  Title,
} from "@mantine/core";
import { useDisclosure } from "@mantine/hooks";
import { IconFileImport, IconInbox, IconPlus, IconSearch } from "@tabler/icons-react";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useSearchParams } from "react-router";
import { api, type Channel } from "../api";
import { useIsAdmin } from "../auth";
import { AddChannelModal } from "../components/AddChannelModal";
import { ImportModal } from "../components/ImportModal";
import { RequestChannelModal } from "../components/RequestChannelModal";
import { ChannelAvatar } from "../components/ChannelAvatar";
import { ago, bytes } from "../format";

function ChannelCard({ channel: c }: { channel: Channel }) {
  const downloaded = c.counts.downloaded ?? 0;
  const pending = (c.counts.queued ?? 0) + (c.counts.downloading ?? 0);
  return (
    <Card
      withBorder
      padding="lg"
      component={Link}
      to={`/channels/${c.id}`}
      style={{ textDecoration: "none" }}
    >
      <Stack align="center" gap={8}>
        <ChannelAvatar channel={c} size={96} radius={96} />
        <Text fw={600} ta="center" lineClamp={1}>
          {c.name}
        </Text>
        <Text size="xs" c="dimmed">
          {c.handle ?? ""}
        </Text>
        <Group gap={6} justify="center">
          {c.terminated ? (
            <Badge color="red">Gone from YouTube</Badge>
          ) : c.paused ? (
            <Badge color="gray">Paused</Badge>
          ) : !c.initial_sync_done ? (
            <Badge color="blue" variant="light">
              Syncing…
            </Badge>
          ) : null}
          {c.sync_error && !c.terminated && (
            <Badge color="orange" variant="light">
              Sync error
            </Badge>
          )}
          {pending > 0 && <Badge variant="light">{pending} queued</Badge>}
        </Group>
        <Text size="sm" c="dimmed">
          {downloaded} video{downloaded === 1 ? "" : "s"} · {bytes(c.size_bytes)}
        </Text>
        <Text size="xs" c="dimmed">
          Latest upload {ago(c.last_upload)}
        </Text>
      </Stack>
    </Card>
  );
}

export function ChannelsPage() {
  const admin = useIsAdmin();
  const [opened, { open, close }] = useDisclosure(false);
  const [importOpen, importModal] = useDisclosure(false);
  const [search, setSearch] = useState("");
  const [params, setParams] = useSearchParams();
  const show = params.get("f") ?? "all";
  const channels = useQuery({
    queryKey: ["channels"],
    queryFn: () => api<Channel[]>("/api/channels"),
  });
  const matches: Record<string, (c: Channel) => boolean> = {
    all: () => true,
    paused: (c) => c.paused,
    error: (c) => !!c.sync_error || c.terminated,
  };
  const list = (channels.data ?? []).filter(
    (c) =>
      matches[show]?.(c) !== false &&
      `${c.name} ${c.handle ?? ""}`.toLowerCase().includes(search.toLowerCase()),
  );

  return (
    <Stack>
      <Group justify="space-between">
        <Title order={2}>Channels</Title>
        <Group>
          <TextInput
            placeholder="Filter"
            leftSection={<IconSearch size={16} />}
            value={search}
            onChange={(e) => setSearch(e.currentTarget.value)}
          />
          {admin ? (
            <>
              <Button
                variant="default"
                leftSection={<IconFileImport size={18} />}
                onClick={importModal.open}
              >
                Import
              </Button>
              <Button leftSection={<IconPlus size={18} />} onClick={open}>
                Add channel
              </Button>
            </>
          ) : (
            <Button leftSection={<IconInbox size={18} />} onClick={open}>
              Request a channel
            </Button>
          )}
        </Group>
      </Group>
      {(channels.data?.length ?? 0) > 0 && (
        <SegmentedControl
          w="fit-content"
          size="xs"
          value={show}
          onChange={(v) => setParams(v === "all" ? {} : { f: v })}
          data={[
            { value: "all", label: `All ${channels.data?.length ?? ""}` },
            { value: "paused", label: "Paused" },
            { value: "error", label: "Problems" },
          ]}
        />
      )}
      {channels.isPending ? (
        <Center p="xl">
          <Loader />
        </Center>
      ) : channels.data?.length === 0 ? (
        <Card withBorder p="xl">
          <Stack align="center">
            <Text>No channels yet.</Text>
            {admin ? (
              <Group>
                <Button onClick={open}>Add your first channel</Button>
                <Button variant="default" onClick={importModal.open}>
                  Import from YouTube
                </Button>
              </Group>
            ) : (
              <Button onClick={open}>Request a channel</Button>
            )}
          </Stack>
        </Card>
      ) : (
        <SimpleGrid cols={{ base: 2, sm: 3, md: 4, lg: 5, xl: 6 }}>
          {list.map((c) => (
            <ChannelCard key={c.id} channel={c} />
          ))}
        </SimpleGrid>
      )}
      {admin ? (
        <>
          <AddChannelModal opened={opened} onClose={close} />
          <ImportModal opened={importOpen} onClose={importModal.close} />
        </>
      ) : (
        <RequestChannelModal opened={opened} onClose={close} />
      )}
    </Stack>
  );
}
