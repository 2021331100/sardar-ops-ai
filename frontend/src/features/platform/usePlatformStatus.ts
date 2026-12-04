// Owner: Sagor.
import { useQuery } from "@tanstack/react-query";
import { api } from "../../api/client";

export interface PlatformStatus {
  instance: string;
  ready: boolean;
  db: string;
  adapters: Record<string, string>;
  fixture_reading: string;
}

export const usePlatformStatus = () =>
  useQuery({ queryKey: ["platform-status"], queryFn: () => api.get<PlatformStatus>("/platform/status") });
