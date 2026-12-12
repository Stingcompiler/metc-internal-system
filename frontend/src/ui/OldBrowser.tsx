import type { CSSProperties, ReactNode } from "react";

import { t } from "../i18n";

/**
 * Whether the browser reads the stylesheet's cascade layers. The layout lives in them (the
 * stylesheet's theme, base and utilities), and a browser without them (Edge and Chrome before
 * 99, 2022) drops every layer and draws the system as bare text with a shield filling the
 * window. Every browser the system supports has CSSLayerBlockRule.
 */
export function layersSupported(scope: object = window): boolean {
  return "CSSLayerBlockRule" in scope;
}

// Inline, from the colour tokens of design/tokens.css, which stand outside every layer: a
// browser that drops the layers still reads these.
const PAGE: CSSProperties = {
  boxSizing: "border-box",
  minHeight: "100vh",
  margin: 0,
  padding: "2rem 1rem",
  display: "flex",
  alignItems: "center",
  justifyContent: "center",
  background: "var(--canvas)",
  color: "var(--ink)",
  fontFamily: '"IBM Plex Sans Arabic", system-ui, sans-serif',
  lineHeight: 1.6,
};
const CARD: CSSProperties = {
  boxSizing: "border-box",
  width: "100%",
  maxWidth: "36rem",
  padding: "1.5rem",
  background: "var(--surface)",
  border: "1px solid var(--line)",
  borderTop: "4px solid var(--accent)",
  borderRadius: "8px",
};
const TITLE: CSSProperties = {
  margin: "0 0 0.75rem",
  fontSize: "1.375rem",
  color: "var(--heading)",
};
const LINE: CSSProperties = { margin: "0 0 0.5rem", fontSize: "1rem" };

function OldBrowserNotice() {
  return (
    <div style={PAGE}>
      <div role="alert" style={CARD}>
        <h1 style={TITLE}>{t("oldBrowser.title")}</h1>
        <p style={LINE}>{t("oldBrowser.body")}</p>
        <p style={LINE}>{t("oldBrowser.edge")}</p>
        <p style={{ ...LINE, margin: 0 }}>{t("oldBrowser.chrome")}</p>
      </div>
    </div>
  );
}

/** The system, or, in a browser that cannot draw it, a notice saying how to update. */
export function BrowserGate({ supported, children }: { supported: boolean; children: ReactNode }) {
  return supported ? children : <OldBrowserNotice />;
}
