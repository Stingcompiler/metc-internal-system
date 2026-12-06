import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { t } from "../i18n";
import { PageFrame } from "./PageFrame";

describe("the frame of the pages without a session", () => {
  it("names the college and what the system is, with its shield hidden from a screen reader", () => {
    render(
      <PageFrame title="Sign in">
        <p>form</p>
      </PageFrame>,
    );

    const banner = screen.getByRole("banner");
    expect(banner).toHaveTextContent(t("app.name"));
    expect(banner).toHaveTextContent(t("app.description"));
    const shield = banner.querySelector("[data-shield]");
    expect(shield).not.toBeNull();
    expect(shield).toHaveAttribute("aria-hidden", "true");
  });

  it("writes the college's English name beside the Arabic, left to right and marked English", () => {
    render(
      <PageFrame title="Sign in">
        <p>form</p>
      </PageFrame>,
    );

    const english = within(screen.getByRole("banner")).getByText(t("app.nameEn"));
    expect(english).toHaveAttribute("lang", "en");
    expect(english).toHaveAttribute("dir", "ltr");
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

  it("says under the title what the page asks for, before what the page holds", () => {
    render(
      <PageFrame title="Sign in" lead="Your email and password.">
        <p>form</p>
      </PageFrame>,
    );

    const main = screen.getByRole("main");
    const heading = within(main).getByRole("heading", { level: 1, name: "Sign in" });
    const lead = within(main).getByText("Your email and password.");
    expect(heading.compareDocumentPosition(lead)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
    expect(lead.compareDocumentPosition(within(main).getByText("form"))).toBe(
      Node.DOCUMENT_POSITION_FOLLOWING,
    );
  });
});
