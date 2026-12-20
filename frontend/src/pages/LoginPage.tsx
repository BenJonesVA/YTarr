import {
  Alert,
  Button,
  Center,
  Divider,
  Paper,
  PasswordInput,
  Stack,
  Text,
  TextInput,
  Title,
} from "@mantine/core";
import { useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { post } from "../api";
import { usePlexPin } from "../components/usePlexPin";

export function LoginPage({
  setup,
  plexLogin,
  passwordLogin,
}: Readonly<{ setup: boolean; plexLogin: boolean; passwordLogin: boolean }>) {
  const qc = useQueryClient();
  const [username, setUsername] = useState(setup ? "admin" : "");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const plex = usePlexPin("/api/auth/plex/pin", () => qc.invalidateQueries({ queryKey: ["auth"] }));

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    if (setup && password !== confirm) {
      setError("Passwords don't match");
      return;
    }
    setBusy(true);
    try {
      await post(setup ? "/api/auth/setup" : "/api/auth/login", { username, password });
      await qc.invalidateQueries({ queryKey: ["auth"] });
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Center h="100vh" p="md">
      <Paper withBorder shadow="md" p="xl" w={380} component="form" onSubmit={submit}>
        <Stack>
          <div>
            <Title order={2}>{setup ? "Welcome to YTarr" : "Sign in"}</Title>
            {setup && (
              <Text c="dimmed" size="sm" mt={4}>
                Create the admin account. You'll use it to sign in from now on.
              </Text>
            )}
          </div>
          {error && <Alert color="red">{error}</Alert>}
          {plexLogin && !setup && (
            <>
              <Button color="yellow" c="dark" loading={plex.waiting} onClick={plex.start}>
                Sign in with Plex
              </Button>
              <Text size="xs" c="dimmed" ta="center" mt={-8}>
                For anyone this Plex server is shared with
              </Text>
              {passwordLogin && <Divider label="or the admin password" labelPosition="center" />}
            </>
          )}
          {(setup || passwordLogin) && (
            <>
              <TextInput
                label="Username"
                value={username}
                onChange={(e) => setUsername(e.currentTarget.value)}
                required
                autoComplete="username"
              />
              <PasswordInput
                label="Password"
                value={password}
                onChange={(e) => setPassword(e.currentTarget.value)}
                required
                minLength={setup ? 8 : 1}
                description={setup ? "At least 8 characters" : undefined}
                autoComplete={setup ? "new-password" : "current-password"}
              />
              {setup && (
                <PasswordInput
                  label="Confirm password"
                  value={confirm}
                  onChange={(e) => setConfirm(e.currentTarget.value)}
                  required
                  autoComplete="new-password"
                />
              )}
              <Button
                type="submit"
                loading={busy}
                variant={plexLogin && !setup ? "default" : "filled"}
              >
                {setup ? "Create account" : "Sign in"}
              </Button>
            </>
          )}
        </Stack>
      </Paper>
    </Center>
  );
}
