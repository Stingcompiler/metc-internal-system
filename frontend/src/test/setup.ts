import "@testing-library/jest-dom/vitest";

import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

import { setAccessToken, setSessionLostHandler } from "../api/client";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  setAccessToken(null);
  setSessionLostHandler(null);
  window.localStorage.clear();
  delete document.documentElement.dataset.theme;
});
