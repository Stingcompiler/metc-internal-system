import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { t } from "../i18n";
import { UpdateNotice } from "./UpdateNotice";

const worker = vi.hoisted(() => ({ ready: false, update: vi.fn(() => Promise.resolve()) }));

vi.mock("virtual:pwa-register/react", () => ({
  useRegisterSW: () => ({
    needRefresh: [worker.ready, vi.fn()],
    offlineReady: [false, vi.fn()],
    updateServiceWorker: worker.update,
  }),
}));

describe("a newer version of the interface", () => {
  beforeEach(() => {
    worker.update.mockClear();
  });

  it("is not mentioned while there is none", () => {
    worker.ready = false;
    render(<UpdateNotice />);

    expect(screen.queryByText(t("update.ready"))).toBeNull();
  });

  it("waits for the employee to choose it, then reloads into it", async () => {
    worker.ready = true;
    render(<UpdateNotice />);

    expect(screen.getByRole("status")).toHaveTextContent(t("update.ready"));
    expect(worker.update).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: t("update.apply") }));

    expect(worker.update).toHaveBeenCalledWith(true);
  });
});
