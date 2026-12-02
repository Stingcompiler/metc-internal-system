import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Link, MemoryRouter, Route, Routes, useLocation, useParams } from "react-router";
import { describe, expect, it } from "vitest";

import { useArrival } from "./useArrival";

function Page() {
  const { saved } = useArrival<"saved">();
  const location = useLocation();
  return (
    <>
      <p>page {useParams().id}</p>
      <p>{saved ? "word shown" : "no word"}</p>
      <p>{location.state === null ? "history clean" : "history carries the word"}</p>
      <Link to="/pages/2">next</Link>
      <Link to="/pages/1" state={{ saved: true }}>
        again
      </Link>
    </>
  );
}

function renderAt(state: unknown) {
  return render(
    <MemoryRouter initialEntries={[{ pathname: "/pages/1", state }]}>
      <Routes>
        <Route path="/pages/:id" element={<Page />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe("a word passed along with a navigation", () => {
  it("is shown on arrival and taken out of the history entry, so a reload does not repeat it", async () => {
    renderAt({ saved: true });

    expect(screen.getByText("word shown")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText("history clean")).toBeInTheDocument());
    // Still on screen for this visit: clearing the history entry does not take it back.
    expect(screen.getByText("word shown")).toBeInTheDocument();
  });

  it("is not there when none was passed", () => {
    renderAt(null);

    expect(screen.getByText("no word")).toBeInTheDocument();
  });

  it("does not follow the reader to another record shown by the same page", async () => {
    const user = userEvent.setup();
    renderAt({ saved: true });
    await waitFor(() => expect(screen.getByText("history clean")).toBeInTheDocument());

    await user.click(screen.getByRole("link", { name: "next" }));

    expect(await screen.findByText("page 2")).toBeInTheDocument();
    expect(screen.getByText("no word")).toBeInTheDocument();
  });

  it("is shown again when a later navigation brings a new one", async () => {
    const user = userEvent.setup();
    renderAt(null);

    await user.click(screen.getByRole("link", { name: "again" }));

    expect(await screen.findByText("word shown")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText("history clean")).toBeInTheDocument());
  });
});
