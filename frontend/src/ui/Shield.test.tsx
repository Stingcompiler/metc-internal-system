import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { Shield } from "./Shield";

describe("the college's shield", () => {
  it("is hidden from a screen reader beside the written name", () => {
    const { container } = render(<Shield />);

    const svg = container.querySelector("svg");
    expect(svg).toHaveAttribute("aria-hidden", "true");
    expect(svg).not.toHaveAttribute("role");
  });

  it("is an image with its name when it stands alone", () => {
    render(<Shield label="METC" />);

    expect(screen.getByRole("img", { name: "METC" })).not.toHaveAttribute("aria-hidden");
  });

  it("draws only from the brand tokens, and keeps each shield's clip its own", () => {
    const { container } = render(
      <>
        <Shield />
        <Shield />
      </>,
    );

    const fills = [...container.querySelectorAll("[fill], [stroke]")].flatMap((node) =>
      ["fill", "stroke"].map((name) => node.getAttribute(name)).filter((value) => value && value !== "none"),
    );
    expect(new Set(fills)).toEqual(
      new Set([
        "var(--brand-grey)",
        "var(--on-brand)",
        "var(--brand-blue)",
        "var(--brand-blue-deep)",
        "var(--brand-red)",
      ]),
    );
    const clips = [...container.querySelectorAll("clipPath")].map((clip) => clip.id);
    expect(new Set(clips).size).toBe(2);
    for (const group of container.querySelectorAll("g[clip-path]")) {
      expect(clips.map((id) => `url(#${id})`)).toContain(group.getAttribute("clip-path"));
    }
  });
});

describe("the shield without its stylesheet", () => {
  it("has a size of its own, in its own proportions, so it never fills the window", () => {
    const { container } = render(<Shield />);

    const svg = container.querySelector("svg");
    const width = Number(svg?.getAttribute("width"));
    const height = Number(svg?.getAttribute("height"));
    const [, , boxWidth = 0, boxHeight = 1] = (svg?.getAttribute("viewBox") ?? "")
      .split(" ")
      .map(Number);
    expect(width).toBeGreaterThan(0);
    expect(height).toBeLessThanOrEqual(208);
    expect(width / height).toBeCloseTo(boxWidth / boxHeight, 6);
  });
});
