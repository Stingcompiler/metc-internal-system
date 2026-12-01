import { useQuery } from "@tanstack/react-query";

import { api } from "../api/client";
import type { Schemas } from "../api/client";
import type { ThemePreference } from "../design/theme";
import { t } from "../i18n";
import { useSession } from "../session/SessionProvider";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { ThemeSwitch } from "../ui/ThemeSwitch";

type Account = Schemas["Account"];

export function HomePage({ user }: { user: Account }) {
  const { signOut } = useSession();
  const me = useQuery({
    queryKey: ["me", user.id],
    queryFn: () => api<Schemas["Me"]>("/auth/me/"),
  });
  const departments = useQuery({
    queryKey: ["departments", user.id],
    queryFn: () => api<Schemas["Department"][]>("/college/departments/"),
  });

  function saveTheme(preference: ThemePreference) {
    // The device already switched; the account remembers it for other devices.
    void api("/auth/me/theme/", { method: "PUT", body: { ui_theme: preference } }).catch(() => {});
  }

  const failed = me.error ?? departments.error;

  return (
    <div className="min-h-screen bg-canvas text-ink">
      <header className="flex flex-wrap items-center justify-between gap-3 bg-sidebar px-4 py-3 text-sidebar-text">
        <div>
          <p className="m-0 text-lg font-bold text-on-sidebar-active">{t("app.name")}</p>
          <p className="m-0 text-sm">{user.full_name}</p>
        </div>
        <Button variant="secondary" onClick={() => void signOut()}>
          {t("home.signOut")}
        </Button>
      </header>

      <main className="mx-auto grid max-w-xl gap-4 p-4">
        {failed && <Alert tone="danger">{failed.message}</Alert>}

        <section className="rounded-control border border-line bg-surface p-4">
          <h1 className="m-0 mb-2 text-lg font-bold text-heading">{t("home.roles")}</h1>
          {me.isPending && <p className="m-0 text-muted">{t("home.loading")}</p>}
          {me.data?.roles.length === 0 && <p className="m-0 text-muted">{t("home.noRoles")}</p>}
          <ul className="m-0 grid list-none gap-2 p-0">
            {me.data?.roles.map((role) => (
              <li
                key={`${role.role}-${role.department?.id ?? "all"}`}
                className="flex flex-wrap items-center justify-between gap-2 border-b border-line pb-2 last:border-0 last:pb-0"
              >
                <span className="font-semibold">{role.role_label}</span>
                <span className="rounded-pill bg-info-bg px-3 py-0.5 text-xs text-info-text">
                  {role.department?.name ?? t("home.allDepartments")}
                </span>
              </li>
            ))}
          </ul>
        </section>

        <section className="rounded-control border border-line bg-surface p-4">
          <h2 className="m-0 mb-2 text-lg font-bold text-heading">{t("home.departments")}</h2>
          {departments.isPending && <p className="m-0 text-muted">{t("home.loading")}</p>}
          {departments.data?.length === 0 && (
            <p className="m-0 text-muted">{t("home.noDepartments")}</p>
          )}
          <ul className="m-0 grid list-none gap-1 p-0">
            {departments.data?.map((department) => (
              <li key={department.id} className="flex items-center justify-between gap-2">
                <span>{department.name}</span>
                <bdi dir="ltr" className="text-sm text-muted">
                  {department.code}
                </bdi>
              </li>
            ))}
          </ul>
        </section>

        <section className="rounded-control border border-line bg-surface p-4">
          <ThemeSwitch onChoose={saveTheme} />
        </section>
      </main>
    </div>
  );
}
