import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ErrorBoundary } from "./components/ErrorBoundary";
import App from "./App";
import { AuthProvider } from "./auth";
import "./styles.css";

const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: 1, staleTime: 60_000 } },
});

createRoot(document.getElementById("root")!).render(
  <StrictMode><ErrorBoundary><QueryClientProvider client={queryClient}><AuthProvider><App /></AuthProvider></QueryClientProvider></ErrorBoundary></StrictMode>,
);
