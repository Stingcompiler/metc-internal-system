import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { api, ApiError } from "../api/client";
import { useAttemptKey } from "../api/permits";
import { statementKey } from "../api/students";
import type { Statement, TermStatement } from "../api/students";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { Latin } from "../ui/Facts";
import { Money } from "../ui/Money";

/** An amount the server wrote with two decimals, in cents, so it is compared exactly. */
function cents(amount: string): bigint {
  const [whole = "0", fraction = ""] = amount.split(".");
  return BigInt(whole) * 100n + BigInt(fraction.padEnd(2, "0").slice(0, 2));
}

/** Credit that covers all of an amount still owed pays it with no permit. */
export function creditCovers(credit: string, due: string): boolean {
  const left = cents(due);
  return left > 0n && cents(credit) >= left;
}

function coversTerm(statement: Statement, entry: TermStatement): boolean {
  // What is held for review is not spent: the server says what may be.
  return creditCovers(statement.credit_available, entry.remaining);
}

/** Pays a term from the student's credit, after the registrar confirms the amount. */
export function SpendCredit({ statement, entry }: { statement: Statement; entry: TermStatement }) {
  const attemptKey = useAttemptKey();
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [done, setDone] = useState(false);
  const spend = useMutation({
    mutationFn: () =>
      api<Statement>("/permits/credit/", {
        method: "POST",
        body: {
          enrollment_id: statement.enrollment_id,
          term_id: entry.term.id,
          attempt_key: attemptKey,
        },
      }),
    onSuccess: (after) => {
      queryClient.setQueryData(statementKey(statement.enrollment_id), after);
      void queryClient.invalidateQueries({ queryKey: ["students"] });
      void queryClient.invalidateQueries({ queryKey: ["permits", "list"] });
      // The message replaces the button and its dialog.
      setDone(true);
    },
  });
  if (done) {
    return <Alert tone="success">{t("spendCredit.done")}</Alert>;
  }
  if (!coversTerm(statement, entry)) {
    return null;
  }
  return (
    <>
      <Button variant="secondary" onClick={() => setOpen(true)}>
        {t("spendCredit.action")}
      </Button>
      <ConfirmDialog
        open={open}
        onOpenChange={setOpen}
        title={t("spendCredit.title")}
        description={t("spendCredit.body")}
        confirmLabel={t("spendCredit.confirm")}
        busy={spend.isPending}
        error={spend.error instanceof ApiError ? spend.error.message : null}
        onConfirm={() => spend.mutate()}
      >
        <p className="m-0 text-base">
          {entry.term.half_label} <Latin>{entry.term.year_name}</Latin>:{" "}
          <Money amount={entry.remaining} currency={statement.currency} />
        </p>
        <p className="m-0 text-base">
          {t("statement.creditAvailable")}:{" "}
          <Money amount={statement.credit_available} currency={statement.currency} />
        </p>
      </ConfirmDialog>
    </>
  );
}
