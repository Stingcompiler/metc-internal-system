import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent } from "react";
import { Link } from "react-router";

import { api, ApiError } from "../api/client";
import { isGeneral } from "../api/college";
import { bookState, PAPER_BOOKS, usePaperBookHolders, usePaperBooks } from "../api/paperBooks";
import type { PaperBook } from "../api/paperBooks";
import { useAttemptKey } from "../api/permits";
import { formatCount, formatDateTime } from "../design/format";
import { t } from "../i18n";
import type { MessageKey } from "../i18n";
import { useAccount } from "../session/SessionProvider";
import { usePermissions } from "../session/useMe";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { Fact, Facts, Latin } from "../ui/Facts";
import { Field } from "../ui/Field";
import { SelectField } from "../ui/SelectField";
import { StatusBadge } from "../ui/StatusBadge";
import { TextAreaField } from "../ui/TextAreaField";

const CARD = "grid gap-3 card";

type Asked = "match" | "void" | null;

/**
 * What the holder of a book, or the finance manager, does with it: match it for the open
 * box, or record a spoiled leaf. Each has its own attempt key.
 */
function Keep({ book }: { book: PaperBook }) {
  const queryClient = useQueryClient();
  const keys = { match: useAttemptKey(), void: useAttemptKey() };
  const [asked, setAsked] = useState<Asked>(null);
  const [lastUsed, setLastUsed] = useState(book.reached ?? "");
  const [paper, setPaper] = useState("");
  const [reason, setReason] = useState("");
  const [missing, setMissing] = useState<Partial<Record<"paper" | "reason", boolean>>>({});

  const done = async () => {
    await queryClient.invalidateQueries({ queryKey: PAPER_BOOKS });
    setAsked(null);
  };
  const match = useMutation({
    mutationFn: () =>
      api<PaperBook>(`/payments/paper-books/${book.id}/match/`, {
        method: "POST",
        body: { last_used: lastUsed.trim(), attempt_key: keys.match },
      }),
    onSuccess: done,
  });
  const spoil = useMutation({
    mutationFn: () =>
      api<PaperBook>("/payments/paper-books/voids/", {
        method: "POST",
        body: { paper_number: paper.trim(), reason: reason.trim(), attempt_key: keys.void },
      }),
    onSuccess: async () => {
      setPaper("");
      setReason("");
      await done();
    },
  });
  const refusedMatch = match.error instanceof ApiError ? match.error : null;
  const refusedVoid = spoil.error instanceof ApiError ? spoil.error : null;

  function ask(what: Asked) {
    match.reset();
    spoil.reset();
    setMissing({});
    setAsked(what);
  }

  return (
    <div className="flex flex-wrap gap-2">
      <Button onClick={() => ask("match")}>{t("paperBook.match")}</Button>
      <Button variant="secondary" onClick={() => ask("void")}>
        {t("paperBook.void")}
      </Button>
      <ConfirmDialog
        open={asked === "match"}
        onOpenChange={(open) => ask(open ? "match" : null)}
        title={`${t("paperBook.match")}: ${book.first_paper} – ${book.last_paper}`}
        description={t("paperBook.matchBody")}
        confirmLabel={t("paperBook.match")}
        busy={match.isPending}
        error={refusedMatch && !refusedMatch.fieldErrors.last_used ? refusedMatch.message : null}
        onConfirm={() => match.mutate()}
      >
        <Field
          id={`book-match-${book.id}`}
          label={t("paperBook.lastUsed")}
          hint={t("paperBook.lastUsedHint")}
          dir="ltr"
          maxLength={30}
          value={lastUsed}
          onChange={(event) => setLastUsed(event.target.value)}
          error={refusedMatch?.fieldErrors.last_used?.[0]}
        />
      </ConfirmDialog>
      <ConfirmDialog
        open={asked === "void"}
        onOpenChange={(open) => ask(open ? "void" : null)}
        title={`${t("paperBook.void")}: ${book.first_paper} – ${book.last_paper}`}
        description={t("paperBook.voidBody")}
        confirmLabel={t("paperBook.void")}
        danger
        busy={spoil.isPending}
        error={refusedVoid && isGeneral(refusedVoid) ? refusedVoid.message : null}
        onConfirm={() => {
          const empty = { paper: paper.trim() === "", reason: reason.trim() === "" };
          setMissing(empty);
          if (!empty.paper && !empty.reason) spoil.mutate();
        }}
      >
        <Field
          id={`book-void-paper-${book.id}`}
          label={t("paperBook.voidPaper")}
          dir="ltr"
          maxLength={30}
          value={paper}
          onChange={(event) => setPaper(event.target.value)}
          error={missing.paper ? t("field.required") : refusedVoid?.fieldErrors.paper_number?.[0]}
        />
        <TextAreaField
          id={`book-void-reason-${book.id}`}
          label={t("paperBook.voidReason")}
          value={reason}
          onChange={(event) => setReason(event.target.value)}
          error={missing.reason ? t("field.required") : refusedVoid?.fieldErrors.reason?.[0]}
        />
      </ConfirmDialog>
    </div>
  );
}

const STANDS: Record<"finished" | "matched" | "unmatched", MessageKey> = {
  finished: "paperBook.standsFinished",
  matched: "paperBook.standsMatched",
  unmatched: "paperBook.standsUnmatched",
};

function Book({ book }: { book: PaperBook }) {
  const { can } = usePermissions();
  const me = useAccount();
  // The holder answers for the leaves, or the finance manager; the server holds to the same.
  const keeps = can("payments.paper_books") || (can("payments.collect") && book.holder.id === me.id);
  const stands = book.finished ? "finished" : book.matched_now ? "matched" : "unmatched";
  const heading = `paper-book-${book.id}`;

  return (
    <li>
      <section aria-labelledby={heading} className={CARD}>
        <div className="flex flex-wrap items-center gap-3">
          <h2 id={heading} className="m-0 text-lg font-semibold text-heading">
            <Latin>
              {book.first_paper} – {book.last_paper}
            </Latin>
          </h2>
          <StatusBadge status={bookState(book)} />
        </div>
        <p className="m-0 text-base">{t(STANDS[stands])}</p>
        {book.missing.length > 0 && (
          <Alert tone="danger">
            {t("paperBook.missing")}: <Latin>{book.missing.join(" · ")}</Latin>
          </Alert>
        )}
        <Facts>
          <Fact label={t("paperBook.holder")}>{book.holder.name}</Fact>
          <Fact label={t("paperBook.leaves")}>{formatCount(book.leaves)}</Fact>
          <Fact label={t("paperBook.posted")}>{formatCount(book.posted)}</Fact>
          <Fact label={t("paperBook.voided")}>{formatCount(book.void)}</Fact>
          <Fact label={t("paperBook.remaining")}>{formatCount(book.remaining)}</Fact>
          <Fact label={t("paperBook.reached")}>
            {book.reached ? <Latin>{book.reached}</Latin> : t("paperBook.noneUsed")}
          </Fact>
          <Fact label={t("paperBook.handedBy")}>
            {book.handed_by} · {formatDateTime(book.handed_at)}
          </Fact>
        </Facts>
        {keeps && !book.finished && <Keep book={book} />}
      </section>
    </li>
  );
}

type Problems = Partial<Record<"holder" | "first" | "last", string>>;

/** The finance manager hands a numbered book to someone who collects. */
function HandOut() {
  const queryClient = useQueryClient();
  const holders = usePaperBookHolders(true);
  // A new key once a book is handed out: the next one is another document.
  const [handed, setHanded] = useState(0);
  const [holder, setHolder] = useState("");
  const [first, setFirst] = useState("");
  const [last, setLast] = useState("");
  const [problems, setProblems] = useState<Problems>({});
  const [key, setKey] = useState(() => crypto.randomUUID());

  const hand = useMutation({
    mutationFn: () =>
      api<PaperBook>("/payments/paper-books/", {
        method: "POST",
        body: {
          holder_id: Number(holder),
          first_paper: first.trim(),
          last_paper: last.trim(),
          attempt_key: key,
        },
      }),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: PAPER_BOOKS });
      setFirst("");
      setLast("");
      setKey(crypto.randomUUID());
      setHanded((count) => count + 1);
    },
  });
  const failure = hand.error instanceof ApiError ? hand.error : null;

  function submit(event: FormEvent) {
    event.preventDefault();
    const found: Problems = {};
    if (!holder) found.holder = t("field.required");
    if (!first.trim()) found.first = t("field.required");
    if (!last.trim()) found.last = t("field.required");
    setProblems(found);
    if (Object.keys(found).length === 0) hand.mutate();
  }

  return (
    <section aria-labelledby="paper-book-hand-out" className={CARD}>
      <h2 id="paper-book-hand-out" className="m-0 text-lg font-semibold text-heading">
        {t("paperBook.handOut")}
      </h2>
      <p className="m-0 text-muted">{t("paperBook.handOutIntro")}</p>
      {handed > 0 && !hand.isPending && !failure && (
        <Alert tone="success">{t("paperBook.handedOut")}</Alert>
      )}
      {failure && isGeneral(failure) && <Alert tone="danger">{failure.message}</Alert>}
      <form onSubmit={submit} noValidate className="grid gap-4">
        <SelectField
          id="paper-book-holder"
          label={t("paperBook.holder")}
          value={holder}
          onChange={(event) => setHolder(event.target.value)}
          error={problems.holder || failure?.fieldErrors.holder_id?.[0]}
        >
          <option value="">{t("paperBook.pickHolder")}</option>
          {holders.data?.map((one) => (
            <option key={one.id} value={one.id}>
              {one.name}
            </option>
          ))}
        </SelectField>
        <Field
          id="paper-book-first"
          label={t("paperBook.first")}
          hint={t("paperBook.firstHint")}
          dir="ltr"
          maxLength={30}
          value={first}
          onChange={(event) => setFirst(event.target.value)}
          error={problems.first || failure?.fieldErrors.first_paper?.[0]}
        />
        <Field
          id="paper-book-last"
          label={t("paperBook.last")}
          dir="ltr"
          maxLength={30}
          value={last}
          onChange={(event) => setLast(event.target.value)}
          error={problems.last || failure?.fieldErrors.last_paper?.[0]}
        />
        <Button type="submit" busy={hand.isPending}>
          {t("paperBook.handOutSubmit")}
        </Button>
      </form>
    </section>
  );
}

export function PaperBooksPage() {
  const { can } = usePermissions();
  const books = usePaperBooks();

  return (
    <>
      <h1 className="m-0 text-xl font-bold text-heading wide:text-2xl">{t("paperBook.title")}</h1>
      <p className="m-0 text-muted">{t("paperBook.intro")}</p>
      {books.error && <Alert tone="danger">{books.error.message}</Alert>}
      {books.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
      {books.data?.count === 0 && <p className="m-0 text-muted">{t("paperBook.none")}</p>}
      {books.data && books.data.count > 0 && (
        <ul className="m-0 grid list-none gap-3 p-0" aria-label={t("paperBook.list")}>
          {books.data.results.map((book) => (
            <Book key={book.id} book={book} />
          ))}
        </ul>
      )}
      {can("payments.paper_books") && <HandOut />}
      <Link to="/treasury" className="text-base text-link">
        {t("common.back")}
      </Link>
    </>
  );
}
