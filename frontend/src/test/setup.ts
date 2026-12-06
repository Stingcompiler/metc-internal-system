import "@testing-library/jest-dom/vitest";
import "fake-indexeddb/auto";

import { cleanup, configure } from "@testing-library/react";
import { afterEach, vi } from "vitest";

import { dropAllPending } from "../api/attempts";
import { dropAllDrafts } from "../api/drafts";
import { setAccessToken, setSessionLostHandler } from "../api/client";

// A wait gives up after a second by default. With every file drawing its pages at once on a
// busy machine a page can take longer, and the test then fails with nothing wrong in it. A
// wait that finds what it looks for is as quick as before; only a failing one takes longer.
configure({ asyncUtilTimeout: 5000 });

afterEach(async () => {
  cleanup();
  await Promise.all([dropAllPending(), dropAllDrafts()]);
  vi.unstubAllGlobals();
  setAccessToken(null);
  setSessionLostHandler(null);
  window.localStorage.clear();
  delete document.documentElement.dataset.theme;
});
