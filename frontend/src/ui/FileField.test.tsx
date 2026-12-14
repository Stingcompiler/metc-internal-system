import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";

import { t } from "../i18n";
import { FileField } from "./FileField";

function Form({ error, onChange = () => undefined }: { error?: string; onChange?: (file: File | null) => void }) {
  const [file, setFile] = useState<File | null>(null);
  return (
    <FileField
      id="list"
      label="القائمة"
      hint="ملف xlsx"
      error={error}
      accept=".xlsx"
      file={file}
      onChange={(chosen) => {
        setFile(chosen);
        onChange(chosen);
      }}
    />
  );
}

describe("a file field", () => {
  it("speaks the interface's language, not the browser's, before a file is chosen", () => {
    render(<Form />);
    const input = screen.getByLabelText(/القائمة/);
    expect(input).toHaveAttribute("type", "file");
    expect(input).toHaveAttribute("accept", ".xlsx");
    expect(input).toHaveAccessibleName(`القائمة ${t("fileField.none")}`);
    expect(screen.getByText(t("fileField.choose"))).toBeVisible();
    expect(screen.queryByText(/choose file|no file/i)).toBeNull();
  });

  it("names the file chosen, offers to change it, and hands it to the form", async () => {
    const chosen = vi.fn();
    const user = userEvent.setup();
    render(<Form onChange={chosen} />);

    await user.upload(screen.getByLabelText(/القائمة/), new File(["x"], "دفعة 2019.xlsx"));

    expect(chosen).toHaveBeenCalledWith(expect.objectContaining({ name: "دفعة 2019.xlsx" }));
    expect(screen.getByText("دفعة 2019.xlsx")).toBeVisible();
    expect(screen.getByText(t("fileField.change"))).toBeVisible();
    expect(screen.getByLabelText(/القائمة/)).toHaveAccessibleName("القائمة دفعة 2019.xlsx");
  });

  it("hands over the same file chosen again, as after a refusal", async () => {
    const chosen = vi.fn();
    const user = userEvent.setup();
    render(<Form onChange={chosen} />);
    const file = new File(["x"], "a.xlsx");

    await user.upload(screen.getByLabelText(/القائمة/), file);
    await user.upload(screen.getByLabelText(/القائمة/), file);

    expect(chosen).toHaveBeenCalledTimes(2);
  });

  it("ties its hint and its error to the input", () => {
    render(<Form error="الملف ليس xlsx." />);
    const input = screen.getByLabelText(/القائمة/);
    expect(input).toHaveAttribute("aria-invalid", "true");
    expect(input).toHaveAccessibleDescription("الملف ليس xlsx. ملف xlsx");
  });
});
