import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { t } from "../i18n";
import { PasswordField } from "./PasswordField";

// The words are the test's own: what is checked is how the field carries them.
const LABEL = "Password";
const HINT = "Twelve letters at least.";
const ERROR = "Write the password.";

const control = () => screen.getByLabelText(LABEL, { selector: "input" });

describe("a password field", () => {
  it("keeps the password out of sight until asked, and hides it again", async () => {
    const user = userEvent.setup();
    render(<PasswordField id="pw" label={LABEL} />);

    expect(control()).toHaveAttribute("type", "password");
    const show = screen.getByRole("button", { name: t("password.show") });
    expect(show).toHaveAttribute("aria-pressed", "false");
    expect(show).toHaveAttribute("type", "button");

    await user.click(show);
    expect(control()).toHaveAttribute("type", "text");
    const hide = screen.getByRole("button", { name: t("password.hide") });
    expect(hide).toHaveAttribute("aria-pressed", "true");

    await user.click(hide);
    expect(control()).toHaveAttribute("type", "password");
  });

  it("runs left to right whatever the page's direction", () => {
    render(<PasswordField id="pw" label={LABEL} />);

    expect(control()).toHaveAttribute("dir", "ltr");
  });

  it("says Caps Lock is on while it is, ties the word to the field, and drops it on leaving", () => {
    render(<PasswordField id="pw" label={LABEL} hint={HINT} error={ERROR} />);

    expect(screen.queryByText(t("password.capsLock"))).not.toBeInTheDocument();
    fireEvent.keyDown(control(), { key: "A", modifierCapsLock: true });
    expect(screen.getByText(t("password.capsLock"))).toBeInTheDocument();
    expect(control()).toHaveAttribute("aria-describedby", "pw-caps pw-error pw-hint");

    fireEvent.keyUp(control(), { key: "a", modifierCapsLock: false });
    expect(screen.queryByText(t("password.capsLock"))).not.toBeInTheDocument();
    expect(control()).toHaveAttribute("aria-describedby", "pw-error pw-hint");

    fireEvent.keyDown(control(), { key: "A", modifierCapsLock: true });
    fireEvent.blur(control());
    expect(screen.queryByText(t("password.capsLock"))).not.toBeInTheDocument();
  });

  it("still marks a refused password and carries its hint, as every field does", () => {
    render(<PasswordField id="pw" label={LABEL} hint={HINT} error={ERROR} />);

    expect(control()).toHaveAttribute("aria-invalid", "true");
    expect(control()).toHaveAccessibleDescription(`${ERROR} ${HINT}`);
  });
});
