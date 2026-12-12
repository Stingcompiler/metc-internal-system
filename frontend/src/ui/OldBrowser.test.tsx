import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { t } from "../i18n";
import { BrowserGate, layersSupported } from "./OldBrowser";

describe("a browser too old for the stylesheet", () => {
  it("is told apart by the cascade layers it lacks", () => {
    expect(layersSupported({})).toBe(false);
    expect(layersSupported({ CSSLayerBlockRule: class {} })).toBe(true);
  });

  it("is shown a notice to update, and not the system it cannot draw", () => {
    render(
      <BrowserGate supported={false}>
        <p>النظام</p>
      </BrowserGate>,
    );

    expect(screen.getByRole("alert")).toHaveTextContent(t("oldBrowser.title"));
    expect(screen.getByRole("alert")).toHaveTextContent("edge://settings/help");
    expect(screen.queryByText("النظام")).not.toBeInTheDocument();
  });

  it("draws the notice without the layered utilities it would not read", () => {
    const { container } = render(<BrowserGate supported={false}>{null}</BrowserGate>);

    expect(container.querySelectorAll("[class]")).toHaveLength(0);
    expect(screen.getByRole("alert").getAttribute("style")).toContain("var(--");
  });

  it("leaves a current browser with the system and no notice", () => {
    render(
      <BrowserGate supported>
        <p>النظام</p>
      </BrowserGate>,
    );

    expect(screen.getByText("النظام")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});
