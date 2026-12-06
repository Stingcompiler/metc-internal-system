import "@testing-library/jest-dom/vitest";
import "fake-indexeddb/auto";

import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

import { dropAllPending } from "../api/attempts";
import { dropAllDrafts } from "../api/drafts";
import { setAccessToken, setSessionLostHandler } from "../api/client";

afterEach(async () => {
  cleanup();
  await Promise.all([dropAllPending(), dropAllDrafts()]);
  vi.unstubAllGlobals();
  setAccessToken(null);
  setSessionLostHandler(null);
  window.localStorage.clear();
  delete document.documentElement.dataset.theme;
});
