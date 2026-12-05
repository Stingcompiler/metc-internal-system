import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent } from "react";
import { Link } from "react-router";

import { certificateKindsKey, useCertificateKinds } from "../api/certificates";
import type { CertificateKind } from "../api/certificates";
import { api, ApiError } from "../api/client";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { CheckField } from "../ui/CheckField";
import { Field } from "../ui/Field";
import { StatusBadge } from "../ui/StatusBadge";

const CARD = "grid gap-3 rounded-control border border-line bg-surface p-4";
const NAME_LENGTH = 120;

type Change = { name?: string; needs_passport?: boolean; is_active?: boolean };

/** A name as the server keeps it: no spaces at its ends, one between words. */
function tidy(name: string): string {
  return name.split(/\s+/).filter(Boolean).join(" ");
}

function checked(name: string): string | null {
  const tidied = tidy(name);
  if (!tidied) {
    return t("certificateKinds.nameRequired");
  }
  if (tidied.length > NAME_LENGTH) {
    return t("certificateKinds.nameTooLong");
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
  const [passport, setPassport] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [added, setAdded] = useState<string | null>(null);
  const add = useMutation({
    mutationFn: (body: { name: string; needs_passport: boolean }) =>
      api<CertificateKind>("/college/certificate-kinds/", { method: "POST", body }),
    onSuccess: async (kind) => {
      setName("");
      setPassport(false);
      setAdded(kind.name);
      await queryClient.invalidateQueries({ queryKey: certificateKindsKey });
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
    add.mutate({ name: tidy(name), needs_passport: passport });
  }

  return (
    <form noValidate onSubmit={submit} className={CARD} aria-labelledby="certificate-kind-add">
      <h2 id="certificate-kind-add" className="m-0 text-lg font-semibold text-heading">
        {t("certificateKinds.add")}
      </h2>
      <Field
        id="certificate-kind-name"
        label={t("certificateKinds.name")}
        hint={t("certificateKinds.nameHint")}
        value={name}
        maxLength={200}
        onChange={(event) => setName(event.target.value)}
        error={problem ?? problemOf(add.error) ?? undefined}
      />
      <CheckField
        id="certificate-kind-passport"
        label={t("certificateKinds.needsPassport")}
        checked={passport}
        onChange={(event) => setPassport(event.target.checked)}
      />
      {added && (
        <Alert tone="success">
          {t("certificateKinds.added")} «{added}»
        </Alert>
      )}
      <Button type="submit" busy={add.isPending} className="justify-self-start">
        {t("certificateKinds.addSubmit")}
      </Button>
    </form>
  );
}

/** One kind: renamed in place, its passport need changed, or put out of use and back. */
function KindRow({ kind }: { kind: CertificateKind }) {
  const queryClient = useQueryClient();
  const [renaming, setRenaming] = useState(false);
  const [name, setName] = useState(kind.name);
  const [problem, setProblem] = useState<string | null>(null);
  const change = useMutation({
    mutationFn: (body: Change) =>
      api<CertificateKind>(`/college/certificate-kinds/${kind.id}/`, { method: "PATCH", body }),
    onSuccess: async () => {
      setRenaming(false);
      await queryClient.invalidateQueries({ queryKey: certificateKindsKey });
    },
  });
  const id = `certificate-kind-${kind.id}`;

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
        {!kind.is_active && <StatusBadge status="certificateKind.inactive" />}
      </div>
      <span className="text-sm text-muted">
        {t(kind.needs_passport ? "certificateKinds.withPassport" : "certificateKinds.withoutPassport")}
      </span>
      {renaming ? (
        <form noValidate onSubmit={rename} className="grid gap-2" aria-labelledby={id}>
          <Field
            id={`${id}-name`}
            label={t("certificateKinds.newName")}
            value={name}
            maxLength={200}
            onChange={(event) => setName(event.target.value)}
            error={problem ?? problemOf(change.error) ?? undefined}
          />
          <div className="flex flex-wrap gap-2">
            <Button type="submit" busy={change.isPending}>
              {t("certificateKinds.renameSubmit")}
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
      ) : (
        <>
          {change.error && <Alert tone="danger">{problemOf(change.error)}</Alert>}
          <div className="flex flex-wrap gap-2">
            <Button variant="secondary" aria-describedby={id} onClick={() => setRenaming(true)}>
              {t("certificateKinds.rename")}
            </Button>
            <Button
              variant="secondary"
              aria-describedby={id}
              busy={change.isPending}
              onClick={() => change.mutate({ needs_passport: !kind.needs_passport })}
            >
              {t(kind.needs_passport ? "certificateKinds.dropPassport" : "certificateKinds.askPassport")}
            </Button>
            <Button
              variant="secondary"
              aria-describedby={id}
              busy={change.isPending}
              onClick={() => change.mutate({ is_active: !kind.is_active })}
            >
              {t(kind.is_active ? "certificateKinds.stop" : "certificateKinds.resume")}
            </Button>
          </div>
        </>
      )}
    </li>
  );
}

/** The kinds of certificate the college issues. Their fees are set per year, on the year's page. */
export function CertificateKindsPage() {
  const kinds = useCertificateKinds();

  return (
    <>
      <h1 className="m-0 text-xl font-bold text-heading">{t("certificateKinds.title")}</h1>
      <p className="m-0 text-muted">{t("certificateKinds.intro")}</p>
      <AddForm />
      <section aria-labelledby="certificate-kinds-list" className={CARD}>
        <h2 id="certificate-kinds-list" className="m-0 text-lg font-semibold text-heading">
          {t("certificateKinds.list")}
        </h2>
        {kinds.isPending && <p className="m-0 text-muted">{t("common.loading")}</p>}
        {kinds.error && <Alert tone="danger">{kinds.error.message}</Alert>}
        {kinds.data?.length === 0 && <p className="m-0 text-muted">{t("certificateKinds.none")}</p>}
        {kinds.data && kinds.data.length > 0 && (
          <ul className="m-0 grid list-none gap-2 p-0" aria-label={t("certificateKinds.list")}>
            {kinds.data.map((kind) => (
              <KindRow key={kind.id} kind={kind} />
            ))}
          </ul>
        )}
      </section>
      <Link to="/college" className="text-base text-link">
        {t("years.title")}
      </Link>
    </>
  );
}
