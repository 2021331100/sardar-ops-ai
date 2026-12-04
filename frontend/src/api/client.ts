// Owner: Sagor. The only way the UI talks to the API (CONTRACTS.md §10).
// X-Role / X-Actor headers are added automatically from the role switcher.

export type Role = "sre" | "platform" | "service_owner" | "manager" | "agent";

export interface ApiErrorBody {
  error: string;
  message: string;
  detail: string;
}

export class ApiError extends Error {
  constructor(public status: number, public body: ApiErrorBody) {
    super(body.message);
  }
}

let identity: { role: Role; actor: string } = { role: "sre", actor: "sre-demo" };

export function setIdentity(role: Role, actor: string): void {
  identity = { role, actor };
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(`/api${path}`, {
    method,
    headers: {
      "Content-Type": "application/json",
      "X-Role": identity.role,
      "X-Actor": identity.actor,
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const text = await res.text();
  const data = text ? JSON.parse(text) : null;
  if (!res.ok) {
    const err: ApiErrorBody =
      data && typeof data === "object" && "error" in data
        ? data
        : { error: `HTTP_${res.status}`, message: res.statusText, detail: text };
    throw new ApiError(res.status, err);
  }
  return data as T;
}

export const api = {
  get: <T>(path: string) => request<T>("GET", path),
  post: <T>(path: string, body?: unknown) => request<T>("POST", path, body),
  put: <T>(path: string, body?: unknown) => request<T>("PUT", path, body),
  patch: <T>(path: string, body?: unknown) => request<T>("PATCH", path, body),
};
