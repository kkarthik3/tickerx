import { createContext, type ReactNode, useContext, useEffect, useState } from "react";
import { api } from "../api/client";

export interface ModuleInfo {
  key: string;
  title: string;
  phase: number;
  sources: string[];
  status: "integrated" | "planned";
}

const Ctx = createContext<Record<string, ModuleInfo>>({});

export function ModulesProvider({ children }: { children: ReactNode }) {
  const [mods, setMods] = useState<Record<string, ModuleInfo>>({});
  useEffect(() => {
    api<{ modules: ModuleInfo[] }>("/system/status")
      .then((s) => setMods(Object.fromEntries(s.modules.map((m) => [m.key, m]))))
      .catch(() => undefined);
  }, []);
  return <Ctx.Provider value={mods}>{children}</Ctx.Provider>;
}

export const useModules = () => useContext(Ctx);
