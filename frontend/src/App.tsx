import { useQuery } from "@tanstack/react-query";

import { fetchHealth } from "./api/health";
import type { StatusKey } from "./design/status";
import { t } from "./i18n";
import { StatusBadge } from "./ui/StatusBadge";
import { ThemeSwitch } from "./ui/ThemeSwitch";

export function App() {
  const health = useQuery({ queryKey: ["health"], queryFn: fetchHealth });

  let status: StatusKey = "server.checking";
  if (health.isSuccess) {
    status = "server.online";
  } else if (health.isError) {
    status = "server.offline";
  }

  return (
    <div className="min-h-screen bg-canvas text-ink">
      <header className="bg-sidebar px-4 py-4 text-sidebar-text">
        <p className="m-0 text-lg font-bold text-on-sidebar-active">{t("app.name")}</p>
        <p className="m-0 text-sm">{t("app.subtitle")}</p>
      </header>

      <main className="mx-auto grid max-w-xl gap-4 p-4">
        <section className="rounded-control border border-line bg-surface p-4" aria-live="polite">
          <div className="flex items-center justify-between gap-3">
            <h1 className="m-0 text-lg font-bold text-heading">{t("server.title")}</h1>
            <StatusBadge status={status} />
          </div>
          {health.isError && (
            <div className="mt-3">
              <p className="m-0 text-base text-muted">{t("server.offlineHint")}</p>
              <button
                type="button"
                onClick={() => void health.refetch()}
                className="mt-3 min-h-11 cursor-pointer rounded-control border-0 bg-primary px-4 text-base font-semibold text-on-primary"
              >
                {t("server.retry")}
              </button>
            </div>
          )}
        </section>

        <section className="rounded-control border border-line bg-surface p-4">
          <ThemeSwitch />
        </section>
      </main>
    </div>
  );
}
