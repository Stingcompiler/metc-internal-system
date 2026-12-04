import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent } from "react";
import { Link } from "react-router";

import { api, ApiError } from "../api/client";
import { expenseTypesKey, useExpenseTypes } from "../api/expenses";
import type { ExpenseType } from "../api/expenses";
import { t } from "../i18n";
import { usePermissions } from "../session/useMe";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { Field } from "../ui/Field";
import { StatusBadge } from "../ui/StatusBadge";

const CARD = "grid gap-3 rounded-control border border-line bg-surface p-4";
const NAME_LENGTH = 120;

/** A name as the server keeps it: no spaces at its ends, one between words. */
function tidy(name: string): string {
  return name.split(/\s+/).filter(Boolean).join(" ");
}

function checked(name: string): string | null {
  const tidied = tidy(name);
  if (!tidied) {
    return t("expenseTypes.nameRequired");
  }
  if (tidied.length > NAME_LENGTH) {
    return t("expenseTypes.nameTooLong");
  }
  return null;
}

function problemOf(error: unknown): string | null {
  if (!(error instanceof ApiError)) {
    return error ? t("error.unexpected") : null;
  }
  return error.fieldErrors.name?.[0] ?? error.message;
}

function AddForm() {
  const queryClient = useQueryClient();
  const [name, setName] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const [added, setAdded] = useState<string | null>(null);
  const add = useMutation({
    mutationFn: (body: { name: string }) =>
      api<ExpenseType>("/expenses/types/", { method: "POST", body }),
    onSuccess: async (kind) => {
      setName("");
      setAdded(kind.name);
      await queryClient.invalidateQueries({ queryKey: expenseTypesKey });
    },
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    setAdded(null);
    const found = checked(name);
    setProblem(found);
    if (found) {
      return;
    }
    add.mutate({ name: tidy(name) });
  }

  return (
    <form noValidate onSubmit={submit} className={CARD} aria-labelledby="expense-type-add">
      <h2 id="expense-type-add" className="m-0 text-lg font-semibold text-heading">
        {t("expenseTypes.add")}
      </h2>
      <Field
        id="expense-type-name"
        label={t("expenseTypes.name")}
        hint={t("expenseTypes.nameHint")}
        value={name}
        maxLength={200}
        onChange={(event) => setName(event.target.value)}
        error={problem ?? problemOf(add.error) ?? undefined}
      />
      {added && (
        <Alert tone="success">
          {t("expenseTypes.added")} «{added}»
        </Alert>
      )}
      <Button type="submit" busy={add.isPending} className="justify-self-start">
        {t("expenseTypes.addSubmit")}
      </Button>
    </form>
  );
}

/** One kind, renamed in place or put out of use and back. */
function KindRow({ kind, canManage }: { kind: ExpenseType; canManage: boolean }) {
  const queryClient = useQueryClient();
  const [renaming, setRenaming] = useState(false);
  const [name, setName] = useState(kind.name);
  const [problem, setProblem] = useState<string | null>(null);
  const change = useMutation({
    mutationFn: (body: { name?: string; is_active?: boolean }) =>
      api<ExpenseType>(`/expenses/types/${kind.id}/`, { method: "PATCH", body }),
    onSuccess: async () => {
      setRenaming(false);
      await queryClient.invalidateQueries({ queryKey: expenseTypesKey });
    },
  });
  const id = `expense-type-${kind.id}`;

  function rename(event: FormEvent) {
    event.preventDefault();
    const found = checked(name);
    setProblem(found);
    if (found) {
      return;
    }
    change.mutate({ name: tidy(name) });
  }

  return (
    <li className="grid gap-2 border-t border-line pt-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span id={id} className="text-base">
          {kind.name}
        </span>
        {!kind.is_active && <StatusBadge status="expenseType.inactive" />}
      </div>
      {canManage && renaming && (
        <form noValidate onSubmit={rename} className="grid gap-2" aria-labelledby={id}>
          <Field
            id={`${id}-name`}
            label={t("expenseTypes.newName")}
            value={name}
            maxLength={200}
            onChange={(event) => setName(event.target.value)}
            error={problem ?? problemOf(change.error) ?? undefined}
          />
          <div className="flex flex-wrap gap-2">
            <Button type="submit" busy={change.isPending}>
              {t("expenseTypes.renameSubmit")}
            </Button>
            <Button
              variant="secondary"
              onClick={() => {
                setRenaming(false);
                setName(kind.name);
                setProblem(null);
                change.reset();
              }}
            >
              {t("common.cancel")}
            </Button>
          </div>
        </form>
      )}
      {canManage && !renaming && (
        <>
          {change.error && <Alert tone="danger">{problemOf(change.error)}</Alert>}
          <div className="flex flex-wrap gap-2">
            <Button variant="secondary" aria-describedby={id} onClick={() => setRenaming(true)}>
              {t("expenseTypes.rename")}
            </Button>
            <Button
              variant="secondary"
              aria-describedby={id}
              busy={change.isPending}
              onClick={() => change.mutate({ is_active: !kind.is_active })}
            >
              {kind.is_active ? t("expenseTypes.stop") : t("expenseTypes.resume")}
            </Button>
          </div>
        </>
      )}
    </li>
  );
}

export function ExpenseTypesPage() {
  const { can } = usePermissions();
  const kinds = useExpenseTypes();
  const canManage = can("expenses.types");

  return (
    <>
      <h1 className="m-0 text-xl font-bold text-heading">{t("expenseTypes.title")}</h1>
      <p className="m-0 text-muted">{t("expenseTypes.intro")}</p>
      {canManage && <AddForm />}
      <section aria-labelledby="expense-types-list" className={CARD}>
        <h2 id="expense-types-list" className="m-0 text-lg font-semibold text-heading">
          {t("expenseTypes.list")}
        </h2>
        {kinds.isPending && <p className="m-0 text-muted">{t("common.loading")}</p>}
        {kinds.error && <Alert tone="danger">{kinds.error.message}</Alert>}
        {kinds.data?.length === 0 && <p className="m-0 text-muted">{t("expenseTypes.none")}</p>}
        {kinds.data && kinds.data.length > 0 && (
          <ul className="m-0 grid list-none gap-2 p-0" aria-label={t("expenseTypes.list")}>
            {kinds.data.map((kind) => (
              <KindRow key={kind.id} kind={kind} canManage={canManage} />
            ))}
          </ul>
        )}
      </section>
      <Link to="/expenses" className="text-base text-link">
        {t("expenses.title")}
      </Link>
    </>
  );
}
