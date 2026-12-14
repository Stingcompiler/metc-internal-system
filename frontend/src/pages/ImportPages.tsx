import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router";

import { api, ApiError } from "../api/client";
import {
  downloadTemplate,
  IMPORT_STATE,
  importsKey,
  useDifferences,
  useImportBatch,
  useImportBatches,
} from "../api/imports";
import type { Difference, ImportBatchDetail, ImportRow } from "../api/imports";
import { useAttemptKey } from "../api/permits";
import { formatCount, formatDateTime } from "../design/format";
import { t } from "../i18n";
import type { MessageKey } from "../i18n";
import { usePermissions } from "../session/useMe";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { Fact, Facts, Latin } from "../ui/Facts";
import { Field } from "../ui/Field";
import { FileField } from "../ui/FileField";
import { Money } from "../ui/Money";
import { StatusBadge } from "../ui/StatusBadge";
import { TableScroll } from "../ui/TableScroll";
import { useArrival } from "../ui/useArrival";
import { CARD, CELL } from "./registryParts";

const SHEETS = ["students", "charges", "banks", "cash"] as const;
const SHEET_LABEL: Record<(typeof SHEETS)[number], MessageKey> = {
  students: "imports.sheet.students",
  charges: "imports.sheet.charges",
  banks: "imports.sheet.banks",
  cash: "imports.sheet.cash",
};
const GROUP_LABEL: Record<Difference["group"], MessageKey> = {
  students: "imports.group.students",
  money: "imports.group.money",
  banks: "imports.group.banks",
  cash: "imports.group.cash",
};

/** The blank template, for whoever fills it and whoever checks what was filled. */
function TemplateDownload() {
  const [failed, setFailed] = useState<string>();
  return (
    <div className="grid gap-2">
      <div>
        <Button
          variant="secondary"
          onClick={() => {
            setFailed(undefined);
            downloadTemplate().catch((error: unknown) =>
              setFailed(error instanceof Error ? error.message : t("error.unexpected")),
            );
          }}
        >
          {t("imports.template")}
        </Button>
      </div>
      {failed && <Alert tone="danger">{failed}</Alert>}
    </div>
  );
}

/** The filled file, sent with the records it was taken from. */
function UploadForm() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [file, setFile] = useState<File | null>(null);
  const [reference, setReference] = useState("");
  const [problems, setProblems] = useState<{ file?: string; reference?: string }>({});

  const upload = useMutation({
    mutationFn: (form: FormData) =>
      api<ImportBatchDetail>("/imports/", { method: "POST", body: form }),
    onSuccess: async (batch) => {
      queryClient.setQueryData([...importsKey, "one", batch.id], batch);
      await queryClient.invalidateQueries({ queryKey: [...importsKey, "list"] });
      await navigate(`/imports/${batch.id}`, { state: { uploaded: true } });
    },
  });
  const failure = upload.error instanceof ApiError ? upload.error : null;

  function submit(event: FormEvent) {
    event.preventDefault();
    const missing = {
      file: file ? undefined : t("imports.fileRequired"),
      reference: reference.trim() ? undefined : t("field.required"),
    };
    setProblems(missing);
    if (!file || missing.reference) return;
    const form = new FormData();
    form.append("file", file);
    form.append("reference", reference.trim());
    upload.mutate(form);
  }

  return (
    <form onSubmit={submit} noValidate className={CARD} aria-labelledby="imports-upload">
      <h2 id="imports-upload" className="m-0 text-lg font-semibold text-heading">
        {t("imports.upload")}
      </h2>
      <p className="m-0 text-base text-muted">{t("imports.uploadHint")}</p>
      {failure && <Alert tone="danger">{failure.message}</Alert>}
      <FileField
        id="imports-file"
        accept=".xlsx"
        label={t("imports.file")}
        file={file}
        onChange={setFile}
        error={problems.file ?? failure?.fieldErrors.file?.[0]}
      />
      <Field
        id="imports-reference"
        label={t("imports.reference")}
        hint={t("imports.referenceHint")}
        value={reference}
        maxLength={200}
        onChange={(event) => setReference(event.target.value)}
        error={problems.reference ?? failure?.fieldErrors.reference?.[0]}
      />
      <div>
        <Button type="submit" busy={upload.isPending}>
          {t("imports.send")}
        </Button>
      </div>
    </form>
  );
}

/** The batches uploaded so far, and the upload for the chief registrar. */
export function ImportsPage() {
  const batches = useImportBatches();
  const { can } = usePermissions();

  return (
    <>
      <h1 className="m-0 text-xl font-bold text-heading wide:text-2xl">{t("imports.title")}</h1>
      <p className="m-0 text-base text-muted">{t("imports.intro")}</p>
      <TemplateDownload />
      {can("imports.run") && <UploadForm />}
      <section aria-labelledby="imports-batches" className={CARD}>
        <h2 id="imports-batches" className="m-0 text-lg font-semibold text-heading">
          {t("imports.batches")}
        </h2>
        {batches.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
        {batches.error && <Alert tone="danger">{batches.error.message}</Alert>}
        {batches.data?.length === 0 && <p className="m-0 text-muted">{t("imports.none")}</p>}
        {batches.data && batches.data.length > 0 && (
          <ul aria-labelledby="imports-batches" className="m-0 grid list-none gap-2 p-0">
            {batches.data.map((batch) => (
              <li key={batch.id} className="grid gap-1 border-t border-line pt-2">
                <span className="flex flex-wrap items-center gap-2">
                  <Link to={`/imports/${batch.id}`} className="text-link">
                    <bdi>{batch.file_name}</bdi>
                  </Link>
                  <StatusBadge status={IMPORT_STATE[batch.status]} />
                </span>
                <span className="text-sm text-muted">
                  {batch.reference} · {batch.uploaded_by} · {formatDateTime(batch.uploaded_at)}
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>
    </>
  );
}

/**
 * Sends a trial or a posting, again and again while the server says it has more to do:
 * each request works for under a minute and answers with how far it got.
 */
function useRun(batchId: number, path: "try" | "post", goingOn: ImportBatchDetail["status"]) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      const step = () =>
        api<ImportBatchDetail>(`/imports/${batchId}/${path}/`, { method: "POST" });
      let batch = await step();
      queryClient.setQueryData([...importsKey, "one", batchId], batch);
      while (batch.status === goingOn) {
        batch = await step();
        queryClient.setQueryData([...importsKey, "one", batchId], batch);
      }
      return batch;
    },
    onSettled: () => queryClient.invalidateQueries({ queryKey: importsKey }),
  });
}

function Run({
  batch,
  path,
  goingOn,
  label,
  confirm,
}: {
  batch: ImportBatchDetail;
  path: "try" | "post";
  goingOn: ImportBatchDetail["status"];
  label: string;
  confirm: string;
}) {
  const run = useRun(batch.id, path, goingOn);
  const [confirming, setConfirming] = useState(false);
  return (
    <div className="grid gap-2">
      <div>
        <Button busy={run.isPending} onClick={() => setConfirming(true)}>
          {label}
        </Button>
      </div>
      {run.isPending && (
        <p className="m-0 text-base text-muted" role="status">
          {t("imports.working")}
        </p>
      )}
      {run.error && <Alert tone="danger">{run.error.message}</Alert>}
      <ConfirmDialog
        open={confirming}
        onOpenChange={setConfirming}
        title={label}
        description={confirm}
        confirmLabel={label}
        onConfirm={() => {
          setConfirming(false);
          run.mutate();
        }}
      />
    </div>
  );
}

function Approve({ batch, part }: { batch: ImportBatchDetail; part: "registry" | "finance" }) {
  const queryClient = useQueryClient();
  const attemptKey = useAttemptKey();
  const [confirming, setConfirming] = useState(false);
  const approve = useMutation({
    mutationFn: () =>
      api<ImportBatchDetail>(`/imports/${batch.id}/approve/`, {
        method: "POST",
        body: { part, attempt_key: attemptKey },
      }),
    onSuccess: async (done) => {
      queryClient.setQueryData([...importsKey, "one", batch.id], done);
      setConfirming(false);
      await queryClient.invalidateQueries({ queryKey: importsKey });
    },
  });
  const label = t(part === "registry" ? "imports.approveRegistry" : "imports.approveFinance");
  return (
    <div>
      <Button variant="secondary" onClick={() => setConfirming(true)}>
        {label}
      </Button>
      <ConfirmDialog
        open={confirming}
        onOpenChange={setConfirming}
        title={label}
        description={t(
          part === "registry" ? "imports.approveRegistryConfirm" : "imports.approveFinanceConfirm",
        )}
        confirmLabel={label}
        busy={approve.isPending}
        error={approve.error ? approve.error.message : null}
        onConfirm={() => approve.mutate()}
      />
    </div>
  );
}

/** What can be done next with the batch, by whom: one step at a time. */
function NextStep({ batch }: { batch: ImportBatchDetail }) {
  const { can } = usePermissions();
  if (batch.status === "problems") {
    return <Alert tone="danger">{t("imports.fixAndUpload")}</Alert>;
  }
  if (batch.status === "ready") {
    return can("imports.run") ? (
      <Run
        batch={batch}
        path="try"
        goingOn="ready"
        label={t("imports.try")}
        confirm={t("imports.tryConfirm")}
      />
    ) : (
      <Alert tone="neutral">{t("imports.waitingTrial")}</Alert>
    );
  }
  if (batch.status === "tried") {
    const registry = can("imports.run") && !batch.registry_approved_at;
    const finance = can("imports.balances") && !batch.finance_approved_at;
    return (
      <div className="grid gap-2">
        <Alert tone="neutral">{t("imports.approveHint")}</Alert>
        {registry && <Approve batch={batch} part="registry" />}
        {finance && <Approve batch={batch} part="finance" />}
      </div>
    );
  }
  if (batch.status === "approved") {
    return can("imports.run") ? (
      <Run
        batch={batch}
        path="post"
        goingOn="approved"
        label={t("imports.post")}
        confirm={t("imports.postConfirm")}
      />
    ) : (
      <Alert tone="neutral">{t("imports.waitingPosting")}</Alert>
    );
  }
  return <Alert tone="success">{t("imports.postedDone")}</Alert>;
}

function Findings({ row }: { row: ImportRow }) {
  return (
    <ul className="m-0 grid list-none gap-1 p-0">
      {row.problems.map((found, index) => (
        <li key={`p${index}`} className="text-danger-text">
          {found.column && <span className="font-semibold">{found.column}: </span>}
          {found.message}
        </li>
      ))}
      {row.warnings.map((found, index) => (
        <li key={`w${index}`} className="text-ink">
          {t("imports.warning")}: {found.message}
        </li>
      ))}
    </ul>
  );
}

function Flagged({ rows }: { rows: ImportRow[] }) {
  if (rows.length === 0) {
    return <p className="m-0 text-muted">{t("imports.nothingFlagged")}</p>;
  }
  return (
    <TableScroll label={t("imports.flagged")}>
      <table className="w-full border-collapse text-base">
        <caption className="sr-only">{t("imports.flagged")}</caption>
        <thead>
          <tr className="text-sm text-muted">
            <th scope="col" className={CELL}>
              {t("imports.sheet")}
            </th>
            <th scope="col" className={CELL}>
              {t("imports.line")}
            </th>
            <th scope="col" className={CELL}>
              {t("imports.key")}
            </th>
            <th scope="col" className={CELL}>
              {t("imports.found")}
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.id}>
              <th scope="row" className={`${CELL} font-normal`}>
                {row.sheet_label}
              </th>
              <td className={CELL}>
                {row.row_no === 0 ? t("imports.wholeSheet") : <Latin>{row.row_no}</Latin>}
              </td>
              <td className={CELL}>
                <Latin>{row.key}</Latin>
              </td>
              <td className={CELL}>
                <Findings row={row} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </TableScroll>
  );
}

function Amount({ line, value }: { line: Difference; value: string | null }) {
  if (value === null) {
    return <span className="text-muted">{t("imports.nothingInSystem")}</span>;
  }
  return line.kind === "money" ? (
    <Money amount={value} currency={line.currency} />
  ) : (
    formatCount(Number(value))
  );
}

function DifferencesTable({ batchId }: { batchId: number }) {
  const found = useDifferences(batchId, true);
  if (found.isPending) return <p className="m-0 text-muted" role="status">{t("common.loading")}</p>;
  if (found.error) return <Alert tone="danger">{found.error.message}</Alert>;
  const { basis, lines } = found.data;
  return (
    <section aria-labelledby="imports-differences" className={CARD}>
      <h2 id="imports-differences" className="m-0 text-lg font-semibold text-heading">
        {t("imports.differences")}
      </h2>
      <p className="m-0 text-base text-muted">
        {t(basis === "posted" ? "imports.basisPosted" : "imports.basisTried")}
      </p>
      <TableScroll label={t("imports.differences")}>
        <table className="w-full border-collapse text-base">
          <caption className="sr-only">{t("imports.differences")}</caption>
          <thead>
            <tr className="text-sm text-muted">
              <th scope="col" className={CELL}>
                {t("imports.item")}
              </th>
              <th scope="col" className={CELL}>
                {t("imports.inFile")}
              </th>
              <th scope="col" className={CELL}>
                {t("imports.inSystem")}
              </th>
              <th scope="col" className={CELL}>
                {t("imports.difference")}
              </th>
            </tr>
          </thead>
          <tbody>
            {lines.map((line) => {
              const off = line.difference !== null && Number(line.difference) !== 0;
              return (
                <tr key={`${line.group}-${line.name}-${line.currency}`}>
                  <th scope="row" className={`${CELL} font-normal`}>
                    {t(GROUP_LABEL[line.group])} · {line.name}
                  </th>
                  <td className={CELL}>
                    <Amount line={line} value={line.file} />
                  </td>
                  <td className={CELL}>
                    <Amount line={line} value={line.system} />
                  </td>
                  <td className={`${CELL} ${off ? "font-semibold text-danger-text" : ""}`}>
                    {line.difference === null ? "—" : <Amount line={line} value={line.difference} />}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </TableScroll>
    </section>
  );
}

function Batch({ batch, uploadedNow }: { batch: ImportBatchDetail; uploadedNow: boolean }) {
  const { summary, progress } = batch;
  const measured = batch.tried_at !== null || progress.tried > 0;
  return (
    <>
      {/* Said once, on arrival from the upload, while the next step is still the trial. */}
      {uploadedNow && (batch.status === "problems" || batch.status === "ready") && (
        <Alert tone={batch.status === "problems" ? "danger" : "success"}>
          {t(batch.status === "problems" ? "imports.uploadedProblems" : "imports.uploadedReady")}
        </Alert>
      )}
      <section aria-label={t("imports.details")} className={CARD}>
        <Facts>
          <Fact label={t("imports.state")}>
            <StatusBadge status={IMPORT_STATE[batch.status]} />
          </Fact>
          <Fact label={t("imports.reference")}>{batch.reference}</Fact>
          <Fact label={t("imports.uploadedBy")}>
            {batch.uploaded_by} · {formatDateTime(batch.uploaded_at)}
          </Fact>
          {batch.tried_at && (
            <Fact label={t("imports.triedAt")}>{formatDateTime(batch.tried_at)}</Fact>
          )}
          {batch.registry_approved_at && (
            <Fact label={t("imports.registryApproved")}>
              {batch.registry_approved_by} · {formatDateTime(batch.registry_approved_at)}
            </Fact>
          )}
          {batch.finance_approved_at && (
            <Fact label={t("imports.financeApproved")}>
              {batch.finance_approved_by} · {formatDateTime(batch.finance_approved_at)}
            </Fact>
          )}
          {batch.posted_at && (
            <Fact label={t("imports.postedBy")}>
              {batch.posted_by} · {formatDateTime(batch.posted_at)}
            </Fact>
          )}
        </Facts>
      </section>

      <section aria-labelledby="imports-counts" className={CARD}>
        <h2 id="imports-counts" className="m-0 text-lg font-semibold text-heading">
          {t("imports.counts")}
        </h2>
        <Facts>
          {SHEETS.map((sheet) => (
            <Fact key={sheet} label={t(SHEET_LABEL[sheet])}>
              {formatCount(summary.rows[sheet] ?? 0)}
            </Fact>
          ))}
          {Object.entries(summary.students_by_department).map(([code, count]) => (
            <Fact key={code} label={`${t("imports.studentsIn")} ${code}`}>
              {formatCount(count)}
            </Fact>
          ))}
          <Fact label={t("imports.tried")}>
            {formatCount(progress.tried)} / {formatCount(progress.students)}
          </Fact>
          {progress.posted + progress.posted_refused > 0 && (
            <Fact label={t("imports.posted")}>
              {formatCount(progress.posted)} / {formatCount(progress.students)}
            </Fact>
          )}
          {progress.skipped > 0 && (
            <Fact label={t("imports.skipped")}>
              {formatCount(progress.skipped)}
            </Fact>
          )}
        </Facts>
      </section>

      <NextStep batch={batch} />

      <section aria-labelledby="imports-flagged" className={CARD}>
        <h2 id="imports-flagged" className="m-0 text-lg font-semibold text-heading">
          {t("imports.flagged")}: {formatCount(batch.flagged.length)}
        </h2>
        <Flagged rows={batch.flagged} />
      </section>

      {measured && <DifferencesTable key={batch.status} batchId={batch.id} />}
    </>
  );
}

/** One batch: what was found in it, the step it is at, and the file beside the system. */
export function ImportBatchPage() {
  const batchId = Number(useParams().id);
  const { uploaded } = useArrival<"uploaded">();
  const batch = useImportBatch(batchId);

  return (
    <>
      <h1 className="m-0 text-xl font-bold text-heading wide:text-2xl">
        {batch.data ? <bdi>{batch.data.file_name}</bdi> : t("imports.batch")}
      </h1>
      {batch.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
      {batch.error && <Alert tone="danger">{batch.error.message}</Alert>}
      {batch.data && <Batch batch={batch.data} uploadedNow={Boolean(uploaded)} />}
      <Link to="/imports" className="text-base text-link">
        {t("common.back")}
      </Link>
    </>
  );
}
