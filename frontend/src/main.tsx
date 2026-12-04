// Owner: Sagor.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import React from "react";
import ReactDOM from "react-dom/client";
import { RouterProvider } from "react-router-dom";
import { RoleProvider } from "./app/role";
import { router } from "./app/routes";
import "./index.css";

// Polling every 2 s (CONTRACTS.md §1); no WebSockets needed.
const queryClient = new QueryClient({
  defaultOptions: { queries: { refetchInterval: 2000, staleTime: 1000, retry: 1 } },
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
