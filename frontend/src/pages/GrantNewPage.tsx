import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";

import { api, ApiError } from "../api/client";
import type { Schemas } from "../api/client";
import { pagePath } from "../api/paging";
import { t } from "../i18n";
import { useAccount } from "../session/SessionProvider";
import { usePermissions } from "../session/useMe";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { Field } from "../ui/Field";
import { SelectField } from "../ui/SelectField";
import { TextAreaField } from "../ui/TextAreaField";

type Person = Schemas["StaffAccount"];

/** The last moment of the chosen day in Khartoum, so the assignment covers that whole day. */
function endOfDay(date: string): string {
  return `${date}T23:59:59+02:00`;
}

export function GrantNewPage() {
  const me = useAccount();
  const { can } = usePermissions();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const preselected = useSearchParams()[0].get("user");

  const [term, setTerm] = useState("");
  const [chosen, setChosen] = useState<Person | null>(null);
  const [role, setRole] = useState("");
  const [departmentId, setDepartmentId] = useState("");
  const [endsOn, setEndsOn] = useState("");
  const [reason, setReason] = useState("");
  const [problems, setProblems] = useState<Record<string, string>>({});

  const search = term.trim();
  const people = useQuery({
    queryKey: ["accounts", "picker", search],
    queryFn: () =>
      api<Schemas["PaginatedStaffAccountList"]>(pagePath("/identity/users/", { search })),
    enabled: search.length > 0 && chosen === null,
  });
  const preset = useQuery({
    queryKey: ["accounts", "detail", preselected],
    queryFn: () => api<Person>(`/identity/users/${preselected}/`),
    enabled: preselected !== null && chosen === null,
  });
  const roles = useQuery({
    queryKey: ["roles", me.id],
    queryFn: () => api<Schemas["RoleCatalogue"][]>("/access/roles/"),
  });
  const departments = useQuery({
    queryKey: ["departments", me.id],
    queryFn: () => api<Schemas["Department"][]>("/college/departments/"),
  });

  const person = chosen ?? preset.data ?? null;
  const requestable = roles.data?.filter((entry) => entry.can_request) ?? [];
  const picked = requestable.find((entry) => entry.role === role);
  const scoped = picked?.department_scoped ?? false;
  // While direct grants are on, the administrator grants at once; the two sensitive roles,
  // and every role an office manager asks for, still go to someone else for approval.
  const grantsDirectly = can("grants.direct");
  const direct = picked?.can_grant_directly ?? false;

  const submitRequest = useMutation({
    mutationFn: () =>
      api(direct ? "/access/direct-grants/" : "/access/grant-requests/", {
        method: "POST",
        body: {
          target_user_id: person?.id,
          role,
          department_id: scoped && departmentId ? Number(departmentId) : null,
          ends_at: endsOn ? endOfDay(endsOn) : null,
          reason: reason.trim(),
        },
      }),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["grants"] });
      if (direct && person) {
        await queryClient.invalidateQueries({ queryKey: ["assignments"] });
        await navigate(`/accounts/${person.id}`, { replace: true, state: { granted: true } });
        return;
      }
      await navigate("/grants", { replace: true, state: { created: true } });
    },
  });
  const failure = submitRequest.error instanceof ApiError ? submitRequest.error : null;

  function submit(event: FormEvent) {
    event.preventDefault();
    const found: Record<string, string> = {};
    if (!person) found.person = t("grantNew.chooseEmployee");
    if (!role) found.role = t("field.required");
    if (!reason.trim()) found.reason = t("field.required");
    setProblems(found);
    if (Object.keys(found).length === 0) {
      submitRequest.mutate();
    }
  }

  return (
    <>
      <h1 className="m-0 text-xl font-bold text-heading wide:text-2xl">{t(grantsDirectly ? "grantNew.directTitle" : "grantNew.title")}
      </h1>
      <p className="m-0 text-base text-muted">
        {t(grantsDirectly ? "grantNew.directIntro" : "grantNew.intro")}
      </p>
      {failure && Object.keys(failure.fieldErrors).length === 0 && (
        <Alert tone="danger">{failure.message}</Alert>
      )}
      <form
        onSubmit={submit}
        noValidate
        className="grid gap-4 card"
      >
        {person ? (
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span>
              <span className="block text-sm text-muted">{t("grantNew.selected")}</span>
              <span className="block font-semibold">{person.full_name}</span>
              <bdi dir="ltr" className="block text-sm text-muted">
                {person.email}
              </bdi>
            </span>
            <Button
              variant="secondary"
              onClick={() => {
                setChosen(null);
                void navigate("/grants/new", { replace: true });
              }}
            >
              {t("grantNew.change")}
            </Button>
          </div>
        ) : (
          <div className="grid gap-2">
            <Field
              id="grant-employee-search"
              label={t("grantNew.employeeSearch")}
              type="search"
              value={term}
              onChange={(event) => setTerm(event.target.value)}
              error={problems.person}
            />
            <ul className="m-0 grid list-none gap-1 p-0" aria-label={t("grantNew.employee")}>
              {people.data?.results
                .filter((candidate) => candidate.is_active)
                .map((candidate) => (
                  <li key={candidate.id}>
                    <Button
                      variant="secondary"
                      className="w-full justify-between"
                      onClick={() => {
                        setChosen(candidate);
                        setProblems((current) => ({ ...current, person: "" }));
                      }}
                    >
                      <span>{candidate.full_name}</span>
                      <bdi dir="ltr" className="text-sm font-normal text-muted">
                        {candidate.email}
                      </bdi>
                    </Button>
                  </li>
                ))}
            </ul>
            {people.data?.count === 0 && <p className="m-0 text-muted">{t("accounts.none")}</p>}
            {people.data && people.data.count > people.data.results.length && (
              <p className="m-0 text-sm text-muted">{t("grantNew.narrow")}</p>
            )}
          </div>
        )}

        <SelectField
          id="grant-role"
          label={t("grantNew.role")}
          value={role}
          onChange={(event) => {
            setRole(event.target.value);
            setDepartmentId("");
          }}
          error={problems.role || failure?.fieldErrors.role?.[0]}
          hint={grantsDirectly && picked && !direct ? t("grantNew.notDirect") : undefined}
        >
          <option value="">{t("grantNew.chooseRole")}</option>
          {requestable.map((entry) => (
            <option key={entry.role} value={entry.role}>
              {entry.role_label}
            </option>
          ))}
        </SelectField>

        {scoped && (
          <SelectField
            id="grant-department"
            label={t("grantNew.department")}
            value={departmentId}
            onChange={(event) => setDepartmentId(event.target.value)}
          >
            <option value="">{t("home.allDepartments")}</option>
            {departments.data?.map((department) => (
              <option key={department.id} value={department.id}>
                {department.name}
              </option>
            ))}
          </SelectField>
        )}

        <Field
          id="grant-ends-on"
          label={t("grantNew.endsOn")}
          type="date"
          value={endsOn}
          onChange={(event) => setEndsOn(event.target.value)}
          error={failure?.fieldErrors.ends_at?.[0]}
        />
        <TextAreaField
          id="grant-reason"
          label={t(direct ? "grantNew.directReason" : "grantNew.reason")}
          value={reason}
          onChange={(event) => setReason(event.target.value)}
          error={problems.reason || failure?.fieldErrors.reason?.[0]}
        />
        <Button type="submit" busy={submitRequest.isPending}>
          {t(direct ? "grantNew.grantNow" : "grantNew.submit")}
        </Button>
      </form>
      <Link to="/grants" className="text-base text-link">
        {t("common.back")}
      </Link>
    </>
  );
}
