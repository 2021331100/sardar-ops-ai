// Owner: Sagor.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import React from "react";
import ReactDOM from "react-dom/client";
import { RouterProvider } from "react-router-dom";
import { ApiError } from "./api/client";
import { RoleProvider } from "./app/role";
import { router } from "./app/routes";
import "./index.css";

// Polling every 2 s (CONTRACTS.md §1); no WebSockets needed.
// A 4xx answer (unknown incident, bad request) will not change on a retry, so the page shows it at once;
// a network error or 5xx is retried once.
const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      refetchInterval: 2000,
      staleTime: 1000,
      retry: (failures, error) => !(error instanceof ApiError && error.status < 500) && failures < 1,
    },
  },
});

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <QueryClientProvider client={queryClient}>
      <RoleProvider>
        <RouterProvider router={router} />
      </RoleProvider>
    </QueryClientProvider>
  </React.StrictMode>,
);
