import { createContext, useContext } from "react";

export interface AuthUser {
  id: number;
  name: string;
  role: "admin" | "user";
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
