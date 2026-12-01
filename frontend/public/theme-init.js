// Runs before first paint so the page never flashes in the wrong theme.
// Kept as a separate file (not inline) so a strict Content-Security-Policy can allow it.
(function () {
  var stored;
  try {
    stored = window.localStorage.getItem("metc.theme");
  } catch {
    stored = null;
  }
  var explicit = stored === "light" || stored === "dark" || stored === "warm";
  var prefersDark = window.matchMedia("(prefers-color-scheme: dark)").matches;
  document.documentElement.dataset.theme = explicit ? stored : prefersDark ? "dark" : "light";
})();
