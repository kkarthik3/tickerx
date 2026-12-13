import { createContext, type ReactNode, useContext, useEffect, useState } from "react";
import { auth, onAuthChange, type User } from "../api/client";
import { realtime } from "../api/realtime";
import { ROLE_RANK } from "./nav";

interface AuthState {
  user: User | null;
  ready: boolean;
  setupRequired: boolean;
  can: (role: keyof typeof ROLE_RANK) => boolean;
}

const Ctx = createContext<AuthState>({ user: null, ready: false, setupRequired: false, can: () => false });

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [ready, setReady] = useState(false);
  const [setupRequired, setSetupRequired] = useState(false);

  useEffect(() => {
    const off = onAuthChange((u) => {
      setUser(u);
      if (u) setSetupRequired(false);
    });
    (async () => {
      try {
        const st = await auth.status();
        setSetupRequired(st.setup_required);
        if (!st.setup_required) setUser(await auth.resume());
      } catch {
        /* backend unreachable: the login page shows the error */
      } finally {
        setReady(true);
      }
    })();
    return () => {
      off();
    };
  }, []);

  useEffect(() => {
    if (user) realtime.start();
    else realtime.stop();
  }, [user]);

  const can = (role: keyof typeof ROLE_RANK) => !!user && ROLE_RANK[user.role] >= ROLE_RANK[role];
  return <Ctx.Provider value={{ user, ready, setupRequired, can }}>{children}</Ctx.Provider>;
}

export const useAuth = () => useContext(Ctx);
