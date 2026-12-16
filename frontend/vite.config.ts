import { readFileSync } from "node:fs";

import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { VitePWA } from "vite-plugin-pwa";
import { defineConfig } from "vitest/config";

import ar from "./src/i18n/ar.json";

// The production headers live beside the deploy kit, outside the interface: Vite loads a file
// out there natively, and a JSON module without an import attribute fails, so it is read instead.
const headers = JSON.parse(
  readFileSync(new URL("../ops/security-headers.json", import.meta.url), "utf8"),
) as Record<string, string>;

// End-to-end runs point the interface at their own backend.
const api = { "/api": process.env.VITE_API_TARGET ?? "http://127.0.0.1:8000" };

/** A light-theme token, so the installed app's colours come from the same file as the rest. */
function token(name: string): string {
  const css = readFileSync(new URL("./src/design/tokens.css", import.meta.url), "utf8");
  const found = new RegExp(`--${name}:\\s*(#[0-9a-f]{6})\\s*;`, "i").exec(css);
  if (!found?.[1]) {
    throw new Error(`No token --${name} in tokens.css`);
  }
  return found[1];
}

export default defineConfig({
  plugins: [
    react(),
    tailwindcss(),
    VitePWA({
      // A new version waits for the employee to choose it: a reload mid-form loses the form.
      registerType: "prompt",
      injectRegister: false,
      includeAssets: ["icon.svg", "favicon.ico", "favicon-32.png", "apple-touch-icon.png", "theme-init.js"],
      manifest: {
        name: ar["app.name"],
        short_name: ar["app.shortName"],
        description: ar["app.description"],
        lang: "ar",
        dir: "rtl",
        start_url: "/",
        scope: "/",
        display: "standalone",
        // The banner's navy, as the sidebar and the sign-in panel.
        theme_color: token("brand-navy"),
        background_color: token("canvas"),
        icons: [
          { src: "pwa-192.png", sizes: "192x192", type: "image/png" },
          { src: "pwa-512.png", sizes: "512x512", type: "image/png" },
          { src: "maskable-512.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
          { src: "icon.svg", sizes: "any", type: "image/svg+xml" },
        ],
      },
      workbox: {
        // The interface and its fonts only. No answer of the server is kept on the device:
        // what the college's accounts read stays on the server (plan §11).
        globPatterns: ["**/*.{js,css,html,svg,png,ico,woff2}"],
        // The fonts' Cyrillic, Greek and Vietnamese files: the interface writes Arabic and
        // Latin alone, so the browser never asks for them, and the device does not hold them.
        globIgnores: ["**/*-{cyrillic,cyrillic-ext,greek,vietnamese}-*.woff2"],
        navigateFallback: "/index.html",
        navigateFallbackDenylist: [/^\/api\//],
        runtimeCaching: [],
        cleanupOutdatedCaches: true,
      },
    }),
  ],
  // Small fonts would be written into the stylesheet as data: addresses, which the policy's
  // font-src does not allow. Every font stays a file of its own.
  build: { assetsInlineLimit: (file) => (/\.(woff2?|ttf|otf)$/.test(file) ? false : undefined) },
  server: { proxy: api },
  // The built interface is served with the production headers, so every end-to-end test
  // runs under the policy Caddy sends (ops/Caddyfile).
  preview: { proxy: api, headers },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    include: ["src/**/*.test.{ts,tsx}"],
    // A test that fills a long form takes under a second alone and up to five when every
    // file runs at once. It may wait five seconds for a page (src/test/setup.ts), so it
    // is given longer than one wait.
    testTimeout: 20_000,
  },
});
