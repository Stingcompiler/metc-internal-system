import { QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router";

import { App } from "./App";
import { createQueryClient } from "./api/queryClient";
import { listenToDevice } from "./api/reach";
import { SessionProvider } from "./session/SessionProvider";
import { listenForInstall } from "./ui/install";
import { BrowserGate, layersSupported } from "./ui/OldBrowser";
import "./styles.css";

listenForInstall();
listenToDevice();

const queryClient = createQueryClient();
const root = document.getElementById("root");
if (!root) {
  throw new Error("Root element is missing from index.html");
}

createRoot(root).render(
  <StrictMode>
    <BrowserGate supported={layersSupported()}>
      <QueryClientProvider client={queryClient}>
        <BrowserRouter>
          <SessionProvider>
            <App />
          </SessionProvider>
        </BrowserRouter>
      </QueryClientProvider>
    </BrowserGate>
  </StrictMode>,
);
