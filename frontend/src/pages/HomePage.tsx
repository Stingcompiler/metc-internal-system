import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";

import { api } from "../api/client";
import type { Schemas } from "../api/client";
import type { ThemePreference } from "../design/theme";
import { t } from "../i18n";
import { useAccount } from "../session/SessionProvider";
import { useMe } from "../session/useMe";
import { Alert } from "../ui/Alert";
import { ThemeSwitch } from "../ui/ThemeSwitch";

export function HomePage() {
  const account = useAccount();
  const me = useMe();
  const departments = useQuery({
    queryKey: ["departments", account.id],
    queryFn: () => api<Schemas["Department"][]>("/college/departments/"),
  });

  function saveTheme(preference: ThemePreference) {
    // The device already switched; the account remembers it for other devices.
    void api("/auth/me/theme/", { method: "PUT", body: { ui_theme: preference } }).catch(() => {});
  }

  const failed = me.error ?? departments.error;

  return (
    <div className="grid content-start gap-4 tablet:grid-cols-[repeat(auto-fill,minmax(18rem,1fr))] wide:gap-5">
      {failed && (
        <div className="col-span-full">
          <Alert tone="danger">{failed.message}</Alert>
        </div>
      )}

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
        <h2 className="m-0 mb-2 text-lg font-bold text-heading">{t("home.security")}</h2>
        {me.data && (
          <p className="m-0 text-base">
            {me.data.mfa_enabled ? t("home.mfaOn") : t("home.mfaOff")}
          </p>
        )}
        {me.data && !me.data.mfa_enabled && (
          <Link to="/security" className="text-base text-link">
            {t("home.mfaManage")}
          </Link>
        )}
      </section>

      <section className="rounded-control border border-line bg-surface p-4">
        <ThemeSwitch onChoose={saveTheme} />
      </section>
    </div>
  );
}
