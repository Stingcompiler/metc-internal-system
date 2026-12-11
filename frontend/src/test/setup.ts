import "@testing-library/jest-dom/vitest";
import "fake-indexeddb/auto";

import { onlineManager } from "@tanstack/react-query";
import { cleanup, configure } from "@testing-library/react";
import { afterEach, vi } from "vitest";

import { dropAllPending } from "../api/attempts";
import { dropAllDrafts } from "../api/drafts";
import { dropKept, forgetOwner } from "../api/kept";
import { setAccessToken, setSessionLostHandler } from "../api/client";
import { listenToDevice, resetReach } from "../api/reach";

// A wait gives up after a second by default. With every file drawing its pages at once on a
// busy machine a page can take longer, and the test then fails with nothing wrong in it. A
// wait that finds what it looks for is as quick as before; only a failing one takes longer.
configure({ asyncUtilTimeout: 5000 });

// As main.tsx does for the real app: the device's own word about its network is heard.
let stopListening = listenToDevice();

afterEach(async () => {
  cleanup();
  stopListening();
  resetReach();
  onlineManager.setOnline(true);
  stopListening = listenToDevice();
  await Promise.all([dropAllPending(), dropAllDrafts(), dropKept()]);
  forgetOwner();
  vi.unstubAllGlobals();
  setAccessToken(null);
  setSessionLostHandler(null);
  window.localStorage.clear();
  delete document.documentElement.dataset.theme;
});
