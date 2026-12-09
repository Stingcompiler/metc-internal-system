import { useQuery } from "@tanstack/react-query";


import { api } from "../api/client";
import type { Schemas } from "../api/client";
import { t } from "../i18n";
import { useAccount } from "../session/SessionProvider";
import { useMe, usePermissions } from "../session/useMe";
import { Alert } from "../ui/Alert";
import { InstallCard } from "../ui/InstallCard";
import { ButtonLink } from "../ui/ButtonLink";
import { HomeTasks } from "../ui/HomeTasks";

export function HomePage() {
  const account = useAccount();
  const me = useMe();
  const { can } = usePermissions();
  const departments = useQuery({
    queryKey: ["departments", account.id],
    queryFn: () => api<Schemas["Department"][]>("/college/departments/"),
  });

  const failed = me.error ?? departments.error;

  return (
    <div className="grid content-start gap-4 tablet:grid-cols-[repeat(auto-fill,minmax(18rem,1fr))] wide:gap-5">
      {can("grants.suspended") && (
        <div className="col-span-full">
          <Alert tone="info">{t("home.approverSuspended")}</Alert>
        </div>
      )}
      <HomeTasks />
      <InstallCard />
      {failed && (
        <div className="col-span-full">
          <Alert tone="danger">{failed.message}</Alert>
        </div>
      )}

      {/* Who the employee is here, in one strip under the work: roles, departments, the second
          factor. Kept short, so the tasks stay the first thing seen (design review D-1). */}
      <section aria-labelledby="home-roles" className="col-span-full grid content-start gap-3 card">
        <h1 id="home-roles" className="m-0 text-lg font-bold text-heading">
          {t("home.roles")}
        </h1>
        <div className="grid gap-3 tablet:grid-cols-[minmax(0,2fr)_minmax(0,1fr)] tablet:items-start">
          <div className="grid gap-3">
            {me.data?.roles.length === 0 && <p className="m-0 text-muted">{t("home.noRoles")}</p>}
            <ul className="m-0 flex list-none flex-wrap gap-2 p-0">
              {me.data?.roles.map((role) => (
                <li
                  key={`${role.role}-${role.department?.id ?? "all"}`}
                  className="flex items-center gap-2 rounded-pill bg-info-bg px-3 py-1 text-sm text-info-text"
                >
                  <span className="font-semibold">{role.role_label}</span>
                  <span aria-hidden>·</span>
                  <span>{role.department?.name ?? t("home.allDepartments")}</span>
                </li>
              ))}
            </ul>
            <div className="grid gap-1">
              <h2 className="m-0 text-base font-bold text-heading">{t("home.departments")}</h2>
              {departments.isPending && (
                <p className="m-0 text-muted" role="status">
                  {t("home.loading")}
                </p>
              )}
              {departments.data?.length === 0 && (
                <p className="m-0 text-muted">{t("home.noDepartments")}</p>
              )}
              {departments.data && departments.data.length > 0 && (
                <p className="m-0 text-base">
                  {departments.data
                    .map((department) => department.name)
                    .join(t("delegations.departmentSeparator"))}
                </p>
              )}
            </div>
          </div>
          <div className="grid gap-2 border-t border-line pt-3 tablet:border-t-0 tablet:border-s tablet:ps-4 tablet:pt-0">
            <h2 className="m-0 text-base font-bold text-heading">{t("home.security")}</h2>
            {me.data && (
              <p className="m-0 text-base">
                {me.data.mfa_enabled ? t("home.mfaOn") : t("home.mfaOff")}
              </p>
            )}
            {me.data && !me.data.mfa_enabled && (
              <ButtonLink to="/security">{t("home.mfaManage")}</ButtonLink>
            )}
          </div>
        </div>
      </section>
    </div>
  );
}
