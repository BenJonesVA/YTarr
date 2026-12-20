import { createContext, useContext } from "react";

/** What a custom role can allow (admins have all of them). */
export type Perm =
  "auto_approve" | "requests" | "channels" | "videos" | "queue" | "cleanup" | "stats";

export const can = (u: Pick<AuthUser, "role" | "permissions">, perm: Perm) =>
  u.role === "admin" || u.permissions.includes(perm);

export interface AuthUser {
  id: number;
  name: string;
  role: "admin" | "user";
  role_id: number | null;
  /** "Admin", "User" or the name of their custom role. */
  role_name: string;
  permissions: Perm[];
  thumb: string | null;
  plex: boolean;
}

export interface AuthState {
  setup_required: boolean;
  plex_login: boolean;
  password_login: boolean;
  user: AuthUser | null;
}

const MeContext = createContext<AuthUser | null>(null);
export const MeProvider = MeContext.Provider;

/** The signed-in user (only used inside the signed-in app). */
export function useMe(): AuthUser {
  const me = useContext(MeContext);
  if (!me) throw new Error("useMe outside the signed-in app");
  return me;
}

export const useIsAdmin = () => useMe().role === "admin";

/** Whether the signed-in user may do this. */
export const useCan = (perm: Perm) => can(useMe(), perm);
