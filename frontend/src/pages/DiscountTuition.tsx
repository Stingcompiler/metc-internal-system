import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { api, ApiError } from "../api/client";
import type { Schemas } from "../api/client";
import { delegationsKey } from "../api/discounts";
import { pagePath } from "../api/paging";
import { useAttemptKey } from "../api/permits";
import { statementKey } from "../api/students";
import type { Charge, Statement } from "../api/students";
import { formatPercent, parsePercent } from "../design/format";
import { t } from "../i18n";
import { useAccount } from "../session/SessionProvider";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { Field } from "../ui/Field";
import { Money } from "../ui/Money";
import { TextAreaField } from "../ui/TextAreaField";

/** An amount the server wrote with two decimals, in cents, so it is worked out exactly. */
function cents(amount: string): bigint {
  const [whole = "0", fraction = ""] = amount.split(".");
  return BigInt(whole) * 100n + BigInt(fraction.padEnd(2, "0").slice(0, 2));
}

function amountOf(value: bigint): string {
  return `${value / 100n}.${String(value % 100n).padStart(2, "0")}`;
}

/**
 * What a percent takes off an amount, as the server works it out: the amount times the
 * percent over a hundred, rounded to the cent, half up. Never through a float.
 */
export function discountOf(original: string, percent: string): string {
  // A percent with two decimals is a whole number of hundredths of a percent.
  const hundredths = cents(percent);
  return amountOf((cents(original) * hundredths + 5000n) / 10000n);
}

/** The signed-in registrar's own delegation in force today, if any. */
function useMyDelegation() {
  const me = useAccount();
  return useQuery({
    queryKey: [...delegationsKey, "mine", me.id],
    // One in force at a time: the database keeps a registrar's delegations from overlapping.
    queryFn: () =>
      api<Schemas["PaginatedDelegationList"]>(
        pagePath("/access/discount-delegations/", { registrar: String(me.id), in_force: "true" }),
      ),
    select: (found) => found.results[0] ?? null,
  });
}

/** Can this item still be reduced: tuition, with nothing reduced yet and something owed. */
export function discountable(charge: Charge): boolean {
  return charge.fee_type === "tuition" && charge.discount_given === null && cents(charge.net) > 0n;
}

/**
 * Reduces one term's tuition under the registrar's delegation in force, for a written
 * reason. The ceiling is said before anything is sent; the server checks it again.
 */
export function DiscountTuition({ statement, charge }: { statement: Statement; charge: Charge }) {
  const attemptKey = useAttemptKey();
  const queryClient = useQueryClient();
  const delegation = useMyDelegation();
  const [open, setOpen] = useState(false);
  const [percent, setPercent] = useState("");
  const [reason, setReason] = useState("");
  const [problems, setProblems] = useState<{ percent?: string; reason?: string }>({});
  const [done, setDone] = useState(false);
  const discount = useMutation({
    mutationFn: (body: { percent: string; reason: string }) =>
      api<Statement>(`/fees/charges/${charge.id}/discount/`, {
        method: "POST",
        body: { ...body, attempt_key: attemptKey },
      }),
    onSuccess: (after) => {
      queryClient.setQueryData(statementKey(statement.enrollment_id), after);
      void queryClient.invalidateQueries({ queryKey: delegationsKey });
      setOpen(false);
      setDone(true);
    },
  });

  if (done) {
    return <Alert tone="success">{t("discount.done")}</Alert>;
  }
  const ceiling = delegation.data?.max_percent;
  // Once reduced, the statement drops the action and the message takes its place.
  if (!ceiling || !discountable(charge)) {
    return null;
  }
  const parsed = parsePercent(percent);
  const within = parsed !== null && cents(parsed) <= cents(ceiling);
  const taken = within ? discountOf(charge.original, parsed) : null;

  function confirm() {
    const found: { percent?: string; reason?: string } = {};
    if (parsed === null) {
      found.percent = t("discount.percentInvalid");
    } else if (!within) {
      found.percent = `${t("discount.aboveCeiling")} ${formatPercent(ceiling ?? "0")}`;
    }
    if (!reason.trim()) {
      found.reason = t("discount.reasonRequired");
    }
    setProblems(found);
    if (found.percent || found.reason || parsed === null) {
      return;
    }
    discount.mutate({ percent: parsed, reason: reason.trim() });
  }

  return (
    <>
      <Button variant="secondary" className="justify-self-start" onClick={() => setOpen(true)}>
        {t("discount.action")}
      </Button>
      <ConfirmDialog
        open={open}
        onOpenChange={setOpen}
        title={`${t("discount.title")} · ${charge.fee_label}`}
        description={`${t("discount.ceiling")} ${formatPercent(ceiling)}. ${t("discount.final")}`}
        confirmLabel={t("discount.confirm")}
        busy={discount.isPending}
        error={discount.error instanceof ApiError ? discount.error.message : null}
        onConfirm={confirm}
      >
        <p className="m-0 text-base">
          {t("statement.original")}: <Money amount={charge.original} currency={charge.currency} />
        </p>
        <Field
          id={`discount-${charge.id}-percent`}
          label={t("discount.percent")}
          inputMode="decimal"
          value={percent}
          onChange={(event) => setPercent(event.target.value)}
          error={problems.percent}
        />
        <TextAreaField
          id={`discount-${charge.id}-reason`}
          label={t("discount.reason")}
          maxLength={300}
          value={reason}
          onChange={(event) => setReason(event.target.value)}
          error={problems.reason}
        />
        {taken && (
          <p className="m-0 text-base" role="status">
            {t("statement.discount")}: <Money amount={taken} currency={charge.currency} /> ·{" "}
            {t("discount.netAfter")}:{" "}
            <Money
              amount={amountOf(cents(charge.net) - cents(taken))}
              currency={charge.currency}
            />
          </p>
        )}
      </ConfirmDialog>
    </>
  );
}
