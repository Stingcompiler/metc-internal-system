import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";

import { t } from "../i18n";
import { InstallCard } from "./InstallCard";
import { forgetInstall, listenForInstall } from "./install";

function offer() {
  const event = Object.assign(new Event("beforeinstallprompt", { cancelable: true }), {
    prompt: vi.fn(async () => {}),
    userChoice: Promise.resolve({ outcome: "accepted" as const }),
  });
  act(() => {
    window.dispatchEvent(event);
  });
  return event;
}

describe("the install card on the home page", () => {
  beforeAll(() => listenForInstall());
  afterEach(() => forgetInstall());

  it("is not there while the browser offers nothing", () => {
    render(<InstallCard />);
    expect(screen.queryByRole("region", { name: t("install.title") })).not.toBeInTheDocument();
  });

  it("installs with one press, then goes", async () => {
    render(<InstallCard />);
    const event = offer();
    const card = screen.getByRole("region", { name: t("install.title") });
    expect(card).toHaveTextContent(t("install.hint"));

    await userEvent.click(screen.getByRole("button", { name: t("install.action") }));

    expect(event.prompt).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("region", { name: t("install.title") })).not.toBeInTheDocument();
  });

  it("gives the steps on an iPhone, where Safari has no install button", () => {
    const agent = vi.spyOn(navigator, "userAgent", "get").mockReturnValue(
      "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1",
    );
    render(<InstallCard />);
    expect(screen.getByRole("region", { name: t("install.title") })).toHaveTextContent(
      t("install.ios"),
    );
    agent.mockRestore();
  });

  it("stays away on this device once the employee says later", async () => {
    const { unmount } = render(<InstallCard />);
    offer();
    await userEvent.click(screen.getByRole("button", { name: t("install.later") }));
    expect(screen.queryByRole("region", { name: t("install.title") })).not.toBeInTheDocument();
    unmount();

    render(<InstallCard />);
    expect(screen.queryByRole("region", { name: t("install.title") })).not.toBeInTheDocument();
  });
});
