import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { CheckField } from "./CheckField";
import { Field } from "./Field";
import { MoneyField } from "./MoneyField";
import { SelectField } from "./SelectField";
import { TextAreaField } from "./TextAreaField";

// The words are the test's own: what is checked is how a field carries them.
const LABEL = "Payee";
const HINT = "As written on the voucher.";
const ERROR = "Write the payee.";

describe("a field's notes", () => {
  it("ties the refusal and the hint to the control, the refusal first, and marks it refused", () => {
    render(<Field id="payee" label={LABEL} hint={HINT} error={ERROR} />);

    const control = screen.getByRole("textbox", { name: LABEL });
    expect(control).toHaveAttribute("aria-invalid", "true");
    expect(control).toHaveAttribute("aria-describedby", "payee-error payee-hint");
    expect(control).toHaveAccessibleDescription(`${ERROR} ${HINT}`);
  });

  it("draws an icon beside the refusal, hidden from a screen reader, and none beside the hint", () => {
    render(<Field id="payee" label={LABEL} hint={HINT} error={ERROR} />);

    const refusal = screen.getByText(ERROR).parentElement;
    expect(refusal?.querySelector("svg")).toHaveAttribute("aria-hidden", "true");
    expect(screen.getByText(HINT).querySelector("svg")).toBeNull();
  });

  it("says nothing more, and is not marked, while the value is accepted", () => {
    render(<Field id="payee" label={LABEL} />);

    const control = screen.getByRole("textbox", { name: LABEL });
    expect(control).not.toHaveAttribute("aria-invalid");
    expect(control).not.toHaveAttribute("aria-describedby");
  });
});

describe("a choice from a list", () => {
  it("draws its own arrow, hidden, and keeps the list's name and refusal", () => {
    render(
      <SelectField id="kind" label={LABEL} error={ERROR}>
        <option value="">-</option>
      </SelectField>,
    );

    const select = screen.getByRole("combobox", { name: LABEL });
    expect(select).toHaveClass("appearance-none");
    expect(select).toHaveAccessibleDescription(ERROR);
    const arrow = select.parentElement?.querySelector(":scope > svg");
    expect(arrow).toHaveAttribute("aria-hidden", "true");
  });
});

describe("an amount", () => {
  it("names the currency as part of the field, and marks the whole box when refused", () => {
    render(<MoneyField id="amount" label={LABEL} currency="USD" error={ERROR} />);

    const control = screen.getByRole("textbox", { name: `${LABEL} دولار` });
    const box = control.parentElement;
    expect(box).toHaveClass("border-danger-solid");
    // A refused amount stays marked under the pointer and while it is being corrected.
    expect(box?.className).not.toMatch(/hover:border-muted|focus-within:border-focus/);
  });

  it("takes the hover and focus colours while its value is accepted", () => {
    render(<MoneyField id="amount" label={LABEL} currency="USD" />);

    const box = screen.getByRole("textbox", { name: `${LABEL} دولار` }).parentElement;
    expect(box).toHaveClass("border-field-border", "hover:border-muted", "focus-within:border-focus");
    expect(box).not.toHaveClass("border-danger-solid");
  });
});

describe("how a form lays a field out", () => {
  it("lets short fields share a row and gives long text and a yes-or-no the whole row", () => {
    render(
      <form>
        <Field id="a" label="A" />
        <SelectField id="b" label="B">
          <option value="">-</option>
        </SelectField>
        <MoneyField id="c" label="C" currency="SDG" />
        <TextAreaField id="d" label="D" />
        <CheckField id="e" label="E" />
      </form>,
    );

    const layout = (name: RegExp | string, role: string) =>
      screen.getByRole(role, { name }).closest("[data-field]")?.getAttribute("data-field");
    expect(layout("A", "textbox")).toBe("half");
    expect(layout("B", "combobox")).toBe("half");
    expect(layout(/^C/, "textbox")).toBe("half");
    expect(layout("D", "textbox")).toBe("full");
    expect(layout("E", "checkbox")).toBe("full");
  });
});

describe("a class a page gives a field", () => {
  // A report's filter once lost its box this way and read as plain text.
  it("sizes the field and leaves the box's look alone", () => {
    render(
      <form>
        <Field id="a" label="A" className="max-w-xs" />
        <SelectField id="b" label="B" className="max-w-xs">
          <option value="">-</option>
        </SelectField>
        <MoneyField id="c" label="C" currency="SDG" className="max-w-xs" />
        <TextAreaField id="d" label="D" className="max-w-xs" />
        <CheckField id="e" label="E" className="max-w-xs" />
      </form>,
    );

    for (const control of [
      screen.getByRole("textbox", { name: "A" }),
      screen.getByRole("combobox", { name: "B" }),
      screen.getByRole("textbox", { name: "D" }),
    ]) {
      expect(control).toHaveClass("border", "border-field-border", "bg-surface");
      expect(control.closest("[data-field]")).toHaveClass("max-w-xs");
    }
    const amount = screen.getByRole("textbox", { name: /^C/ });
    expect(amount.parentElement).toHaveClass("border", "border-field-border", "bg-surface");
    expect(amount.closest("[data-field]")).toHaveClass("max-w-xs");
    const check = screen.getByRole("checkbox", { name: "E" });
    expect(check).toHaveClass("size-5");
    expect(check.closest("[data-field]")).toHaveClass("max-w-xs", "min-h-11");
  });
});
