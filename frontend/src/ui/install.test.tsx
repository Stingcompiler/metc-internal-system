import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";

import { t } from "../i18n";
import { forgetInstall, listenForInstall, useInstall } from "./install";

function Probe() {
  const state = useInstall();
  return state.kind === "offer" ? (
    <button type="button" onClick={() => void state.install()}>
      {t("install.action")}
    </button>
  ) : (
    <p>{state.kind}</p>
  );
}

/** What Chrome sends when the app may be installed, answered as the employee chooses. */
function offer(outcome: "accepted" | "dismissed") {
  const event = Object.assign(new Event("beforeinstallprompt", { cancelable: true }), {
    prompt: vi.fn(async () => {}),
    userChoice: Promise.resolve({ outcome }),
  });
  act(() => {
    window.dispatchEvent(event);
  });
  return event;
}

describe("installing the app from the account menu", () => {
  beforeAll(() => listenForInstall());
  afterEach(() => forgetInstall());

  it("offers nothing in a browser that has not offered to install", () => {
    render(<Probe />);
    expect(screen.getByText("none")).toBeInTheDocument();
  });

  it("keeps the browser's offer for the employee, and asks the browser when they press", async () => {
    render(<Probe />);
    const event = offer("accepted");

    expect(event.defaultPrevented).toBe(true);
    await userEvent.click(screen.getByRole("button", { name: t("install.action") }));

    expect(event.prompt).toHaveBeenCalledTimes(1);
    expect(await screen.findByText("installed")).toBeInTheDocument();
  });

  it("uses an offer once: dismissed, the button goes until the browser offers again", async () => {
    render(<Probe />);
    offer("dismissed");

    await userEvent.click(screen.getByRole("button", { name: t("install.action") }));

    expect(await screen.findByText("none")).toBeInTheDocument();
  });

  it("tells Safari on an iPhone where Apple keeps it, since no offer ever comes", () => {
    const agent = vi.spyOn(navigator, "userAgent", "get").mockReturnValue(
      "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1",
    );
    render(<Probe />);
    expect(screen.getByText("ios")).toBeInTheDocument();
    agent.mockRestore();
  });
});
