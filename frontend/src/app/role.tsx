// Owner: Sagor. Demo role switcher (statement §3 "Who this is for"; role switching is sufficient).
import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { setIdentity, type Role } from "../api/client";

export const ROLES: { role: Role; actor: string; label: string }[] = [
  { role: "sre", actor: "sre-demo", label: "SRE on call" },
  { role: "platform", actor: "platform-demo", label: "Platform engineer" },
  { role: "service_owner", actor: "owner-demo", label: "Service owner" },
  { role: "manager", actor: "manager-demo", label: "Engineering manager" },
];

const STORAGE_KEY = "sardar.role";
const RoleContext = createContext<{ role: Role; setRole: (r: Role) => void }>({ role: "sre", setRole: () => {} });

export function RoleProvider({ children }: { children: ReactNode }) {
  const [role, setRole] = useState<Role>(() => (localStorage.getItem(STORAGE_KEY) as Role) || "sre");
  const entry = ROLES.find((r) => r.role === role) ?? ROLES[0];
  setIdentity(entry.role, entry.actor);
  useEffect(() => localStorage.setItem(STORAGE_KEY, role), [role]);
  return <RoleContext.Provider value={{ role, setRole }}>{children}</RoleContext.Provider>;
}

export const useRole = () => useContext(RoleContext);
