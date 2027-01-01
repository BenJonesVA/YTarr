import { Button, Divider, Group, PasswordInput, Stack, Text } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { IconLogout } from "@tabler/icons-react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { post, put } from "../api";

const MIN_PASSWORD = 8;

/** Changing the password, and signing out every other browser. */
export function AccountSecurity({ password }: { password: boolean }) {
  const qc = useQueryClient();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [again, setAgain] = useState("");
  const onError = (e: Error) => notifications.show({ color: "red", message: e.message });
  const done = (message: string) => {
    qc.invalidateQueries({ queryKey: ["profile"] }); // the extension is disconnected too
    notifications.show({ color: "teal", message });
  };

  const change = useMutation({
    mutationFn: () => put("/api/auth/password", { current, new: next }),
    onSuccess: () => {
      setCurrent("");
      setNext("");
      setAgain("");
      done("Password changed. Other browsers were signed out.");
    },
    onError,
  });
  const signOut = useMutation({
    mutationFn: () => post("/api/auth/logout-others"),
    onSuccess: () => done("Signed out everywhere else."),
    onError,
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    change.mutate();
  };

  return (
    <Stack>
      {password && (
        <>
          <form onSubmit={submit}>
            <Stack maw={320}>
              <PasswordInput
                label="Current password"
                autoComplete="current-password"
                value={current}
                onChange={(e) => setCurrent(e.currentTarget.value)}
              />
              <PasswordInput
                label="New password"
                description={`At least ${MIN_PASSWORD} characters`}
                autoComplete="new-password"
                value={next}
                onChange={(e) => setNext(e.currentTarget.value)}
              />
              <PasswordInput
                label="New password again"
                autoComplete="new-password"
                value={again}
                onChange={(e) => setAgain(e.currentTarget.value)}
                error={again && again !== next ? "The passwords don't match" : null}
              />
              <Group>
                <Button
                  type="submit"
                  loading={change.isPending}
                  disabled={!current || next.length < MIN_PASSWORD || next !== again}
                >
                  Change password
                </Button>
              </Group>
            </Stack>
          </form>
          <Divider />
        </>
      )}
      <Text size="sm" c="dimmed">
        Lost a device, or signed in somewhere you shouldn't have? Sign out every browser except this
        one.{password ? " Changing your password does this too." : ""} It also disconnects the YTarr
        browser extension, which you can connect again above.
      </Text>
      <Group>
        <Button
          variant="default"
          leftSection={<IconLogout size={16} />}
          loading={signOut.isPending}
          onClick={() => signOut.mutate()}
        >
          Sign out everywhere else
        </Button>
      </Group>
    </Stack>
  );
}
