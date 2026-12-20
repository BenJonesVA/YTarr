import { Alert, Button, Center, Paper, PasswordInput, Stack, Text, TextInput, Title } from "@mantine/core";
import { useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { post } from "../api";

export function LoginPage({ setup }: { setup: boolean }) {
  const qc = useQueryClient();
  const [username, setUsername] = useState(setup ? "admin" : "");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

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
          <Button type="submit" loading={busy}>
            {setup ? "Create account" : "Sign in"}
          </Button>
        </Stack>
      </Paper>
    </Center>
  );
}
