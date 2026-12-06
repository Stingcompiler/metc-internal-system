import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";

import { ButtonLink } from "./ButtonLink";

describe("a link that starts a task", () => {
  it("is a link, framed like a secondary button, without the underline of a link to read", () => {
    render(
      <MemoryRouter>
        <ButtonLink to="/edit">Edit</ButtonLink>
      </MemoryRouter>,
    );

    const link = screen.getByRole("link", { name: "Edit" });
    expect(link).toHaveAttribute("href", "/edit");
    expect(link).toHaveClass("min-h-11", "border", "border-field-border", "bg-surface", "no-underline");
    // It keeps its own width in a grid.
    expect(link).toHaveClass("justify-self-start");
  });

  it("fills like the main button when it is the page's main task", () => {
    render(
      <MemoryRouter>
        <ButtonLink to="/new" variant="primary">
          New
        </ButtonLink>
      </MemoryRouter>,
    );

    const link = screen.getByRole("link", { name: "New" });
    expect(link).toHaveClass("bg-primary", "text-on-primary", "no-underline");
    expect(link).not.toHaveClass("border");
  });
});
