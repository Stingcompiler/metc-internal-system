import { render, screen } from "@testing-library/react";
import { useEffect, useState } from "react";
import { describe, expect, it } from "vitest";

/** A page that takes its time, as any page does when the machine is busy with other tests. */
function SlowPage({ after }: { after: number }) {
  const [drawn, setDrawn] = useState(false);
  useEffect(() => {
    const timer = window.setTimeout(() => setDrawn(true), after);
    return () => window.clearTimeout(timer);
  }, [after]);
  return drawn ? <h1>drawn</h1> : null;
}

describe("how long a test waits", () => {
  it("still finds what a page draws a second and a half after it was asked for", async () => {
    render(<SlowPage after={1500} />);
    expect(await screen.findByRole("heading", { name: "drawn" })).toBeVisible();
  });
});
