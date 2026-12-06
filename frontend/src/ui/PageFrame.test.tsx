import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { t } from "../i18n";
import { PageFrame } from "./PageFrame";

describe("the frame of the pages without a session", () => {
  it("names the college and what the system is, with the emblem hidden from a screen reader", () => {
    render(
      <PageFrame title="Sign in">
        <p>form</p>
      </PageFrame>,
    );

    const banner = screen.getByRole("banner");
    expect(banner).toHaveTextContent(t("app.name"));
    expect(banner).toHaveTextContent(t("app.description"));
    const emblem = banner.querySelector("svg");
    expect(emblem).not.toBeNull();
    expect(emblem).toHaveAttribute("aria-hidden", "true");
  });

  it("gives the page its own heading inside the main part, before what the page holds", () => {
    render(
      <PageFrame title="Sign in">
        <p>form</p>
      </PageFrame>,
    );

    const main = screen.getByRole("main");
    const heading = within(main).getByRole("heading", { level: 1, name: "Sign in" });
    expect(heading.compareDocumentPosition(within(main).getByText("form"))).toBe(
      Node.DOCUMENT_POSITION_FOLLOWING,
    );
    expect(within(screen.getByRole("banner")).queryByRole("heading")).toBeNull();
  });
});
