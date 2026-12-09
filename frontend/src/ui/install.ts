import { useSyncExternalStore } from "react";

/** The event Chrome and Edge send when the app may be installed. Not in TypeScript's DOM types. */
interface InstallPrompt extends Event {
  prompt: () => Promise<void>;
  userChoice: Promise<{ outcome: "accepted" | "dismissed" }>;
}

let waiting: InstallPrompt | null = null;
let installed = false;
const listeners = new Set<() => void>();

function changed(): void {
  for (const listener of listeners) {
    listener();
  }
}

/**
 * Listens from the first moment: the browser sends its offer once, often before React has
 * drawn anything, and does not send it again. Called from main.tsx before the app renders.
 */
export function listenForInstall(target: Window = window): void {
  target.addEventListener("beforeinstallprompt", (event) => {
    // Kept for the employee's own choice, from their menu, instead of the browser's bar.
    event.preventDefault();
    waiting = event as InstallPrompt;
    changed();
  });
  target.addEventListener("appinstalled", () => {
    waiting = null;
    installed = true;
    changed();
  });
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** Running as the installed app, not in a browser tab. */
function standalone(): boolean {
  const iosStandalone = (navigator as Navigator & { standalone?: boolean }).standalone === true;
  return iosStandalone || window.matchMedia?.("(display-mode: standalone)").matches === true;
}

/** Safari on an iPhone or iPad installs from its share sheet only: no offer is ever sent. */
function iosSafari(): boolean {
  const agent = navigator.userAgent;
  const apple = /iPhone|iPad|iPod/.test(agent) || (/Macintosh/.test(agent) && navigator.maxTouchPoints > 1);
  return apple && /Safari/.test(agent) && !/CriOS|FxiOS|EdgiOS/.test(agent);
}

export type InstallState =
  /** Already the installed app, or installed just now. */
  | { kind: "installed" }
  /** The browser offered to install: one press asks it. */
  | { kind: "offer"; install: () => Promise<void> }
  /** Safari on iOS: the employee is told where Apple put it. */
  | { kind: "ios" }
  /** This browser offers nothing now. */
  | { kind: "none" };

function snapshot(): InstallPrompt | null | "installed" {
  return installed ? "installed" : waiting;
}

export function useInstall(): InstallState {
  const current = useSyncExternalStore(subscribe, snapshot, () => null);
  if (current === "installed" || standalone()) {
    return { kind: "installed" };
  }
  if (current) {
    return {
      kind: "offer",
      install: async () => {
        await current.prompt();
        const choice = await current.userChoice;
        // An offer is good once, whatever the answer.
        waiting = null;
        if (choice.outcome === "accepted") {
          installed = true;
        }
        changed();
      },
    };
  }
  return iosSafari() ? { kind: "ios" } : { kind: "none" };
}

/** For tests: back to a browser that has offered nothing. */
export function forgetInstall(): void {
  waiting = null;
  installed = false;
  changed();
}
