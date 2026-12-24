import { useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, useContext, useMemo, type ReactNode } from "react";
import { ApiError, api } from "../services/api";
import type { User } from "../types/api";

interface Auth { user: User | null; loading: boolean; error: Error | null; retry: () => void; setUser: (user: User | null) => void; signOut: () => Promise<void> }

const AuthContext = createContext<Auth | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const client = useQueryClient();
  const me = useQuery({
    queryKey: ["me"], staleTime: Infinity, retry: false,
    queryFn: async () => {
      try {
        return await api.me();
      } catch (error) {
        if (error instanceof ApiError && error.status === 401) return null;
        throw error;
      }
    },
  });
  const value = useMemo<Auth>(() => ({
    user: me.data ?? null, loading: me.isPending, error: me.error, retry: () => void me.refetch(),
    setUser: (user) => client.setQueryData(["me"], user),
    signOut: async () => {
      await api.logout();
      client.clear(); // nothing of this account may stay on screen for the next one
      client.setQueryData(["me"], null);
    },
  }), [me, client]);
  return <AuthContext value={value}>{children}</AuthContext>;
}

export function useAuth(): Auth {
  const value = useContext(AuthContext);
  if (!value) throw new Error("useAuth needs AuthProvider");
  return value;
}
