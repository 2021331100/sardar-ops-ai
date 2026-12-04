// Owner: Sagor.
import { useQuery } from "@tanstack/react-query";
import { api } from "../../api/client";

export interface PlatformStatus {
  instance: string;
  ready: boolean;
  db: string;
  adapters: Record<string, string>;
  fixture_reading: string;
  read_only?: boolean;
  /** "store_read_only", "worker", or the name of an open circuit breaker */
  degraded?: string[];
  worker?: { alive: boolean; reason?: string; heartbeat_age_seconds?: number };
  queue?: { depth: number; oldest_age_seconds: number; dead_letters: number };
  breakers?: { name: string; state: string; failures: number }[];
}

export const usePlatformStatus = () =>
  useQuery({ queryKey: ["platform-status"], queryFn: () => api.get<PlatformStatus>("/platform/status") });
