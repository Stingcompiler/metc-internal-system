import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { Link, useNavigate, useParams } from "react-router";

import { api, ApiError } from "../api/client";
import { isGeneral } from "../api/college";
import { useAttemptKey, usePermit } from "../api/permits";
import type { Permit } from "../api/permits";
import { answerLost, receiptKey } from "../api/receipts";
import type { Receipt } from "../api/receipts";
import { useLatestSession } from "../api/treasury";
import { formatDate, parseAmount, subtractAmounts } from "../design/format";
import { t } from "../i18n";
import { usePermissions } from "../session/useMe";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { Fact, Facts, Latin } from "../ui/Facts";
import { Money } from "../ui/Money";
import { MoneyField } from "../ui/MoneyField";
import { PendingAttempt } from "../ui/PendingAttempt";

const CARD = "grid gap-3 rounded-control border border-line bg-surface p-4";

/** What the student hands over, checked against the permit before it is sent. */
function CollectForm({ permit }: { permit: Permit }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const attemptKey = useAttemptKey();
  const [typed, setTyped] = useState("");
  const [problem, setProblem] = useState<string>();
  // The amount that was sent: once an answer is lost, the same command is sent again as it was.
  const [sent, setSent] = useState<string | null>(null);

  const collect = useMutation({
    mutationFn: (amount: string) =>
      api<Receipt>("/payments/receipts/", {
        method: "POST",
        body: {
          permit_id: permit.id,
          parts: [{ method: "cash", currency: permit.currency, amount }],
          attempt_key: attemptKey,
        },
      }),
    onSuccess: async (receipt) => {
      queryClient.setQueryData(receiptKey(receipt.id), receipt);
      await Promise.all(
        [["permits"], ["receipts", "list"], ["treasury"], ["students"]].map((queryKey) =>
          queryClient.invalidateQueries({ queryKey }),
        ),
      );
      await navigate(`/receipts/${receipt.id}`, { state: { collected: true } });
    },
  });
  const failure = collect.error instanceof ApiError ? collect.error : null;
  const lost = answerLost(failure);
  const paid = failure?.code === "PERMIT_COLLECTED" ? Number(failure.currentState.receipt_id) : null;
  const amount = parseAmount(typed);
  const left = amount === null ? null : subtractAmounts(amount, permit.total);

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!typed.trim()) {
      setProblem(t("field.required"));
    } else if (amount === null) {
      setProblem(t("money.invalid"));
    } else if (left !== "0.00") {
      setProblem(t("collect.wholeOnly"));
    } else {
      setProblem(undefined);
      setSent(amount);
      collect.mutate(amount);
    }
  }

  return (
    <form onSubmit={submit} noValidate className={CARD}>
      {isGeneral(failure) && !lost && (
        <Alert tone="danger">
          {failure.message}{" "}
          {paid !== null && (
            <Link to={`/receipts/${paid}`} className="text-link">
              {t("collect.openReceipt")}
            </Link>
          )}
        </Alert>
      )}
      <MoneyField
        id="collect-cash"
        label={t("collect.cash")}
        currency={permit.currency}
        hint={t("collect.cashHint")}
        value={typed}
        readOnly={sent !== null && (lost || collect.isPending)}
        onChange={(event) => setTyped(event.target.value)}
        error={problem ?? failure?.fieldErrors.parts?.[0]}
      />
      {left !== null && left !== "0.00" && (
        <p className="m-0 text-sm" role="status">
          {t("cash.difference")}: <Money amount={left} currency={permit.currency} />
        </p>
      )}
      {lost && sent !== null ? (
        <PendingAttempt checking={collect.isPending} onCheck={() => collect.mutate(sent)} />
      ) : (
        <Button type="submit" busy={collect.isPending}>
          {t("collect.submit")}
        </Button>
      )}
    </form>
  );
}

/** The box must be open today for cash to be taken into it. */
function BoxState({ children }: { children: ReactNode }) {
  const { can } = usePermissions();
  const open = useLatestSession("open");
  if (open.isPending) {
    return <p className="m-0 text-muted">{t("common.loading")}</p>;
  }
  if (open.error) {
    return <Alert tone="danger">{open.error.message}</Alert>;
  }
  if (open.data === null) {
    return (
      <Alert tone="warning">
        {t("collect.boxClosed")}{" "}
        {can("treasury.keep") && (
          <Link to="/treasury/open" className="text-link">
            {t("cash.openBox")}
          </Link>
        )}
      </Alert>
    );
  }
  return <>{children}</>;
}

export function CollectPage() {
  const id = Number(useParams().id);
  const permit = usePermit(id);

  if (permit.isPending) {
    return <p className="m-0 text-muted">{t("common.loading")}</p>;
  }
  if (permit.error) {
    const missing = permit.error instanceof ApiError && permit.error.status === 404;
    return <Alert tone="danger">{missing ? t("permit.notFound") : permit.error.message}</Alert>;
  }
  const found = permit.data;

  return (
    <>
      <h1 className="m-0 text-xl font-bold text-heading">
        {t("collect.title")} <Latin>{found.number}</Latin>
      </h1>
      <section aria-labelledby="collect-permit" className={CARD}>
        <h2 id="collect-permit" className="m-0 text-lg font-semibold text-heading">
          {t("permit.details")}
        </h2>
        <Facts>
          <Fact label={t("permit.student")}>
            {found.student.name_ar} · <Latin>{found.student.system_no}</Latin>
          </Fact>
          <Fact label={t("enrollment.program")}>
            {found.program_name} · {found.department_name}
          </Fact>
          <Fact label={t("permit.total")}>
            <span className="text-xl font-bold">
              <Money amount={found.total} currency={found.currency} />
            </span>
          </Fact>
          <Fact label={t("permit.expiresOn")}>{formatDate(found.expires_on)}</Fact>
        </Facts>
        <ul className="m-0 grid list-none gap-1 p-0" aria-label={t("permit.lines")}>
          {found.lines.map((line) => (
            <li key={line.charge_id} className="flex flex-wrap justify-between gap-x-4">
              <span>
                {line.fee_label} · {line.term.half_label} <Latin>{line.term.year_name}</Latin>
              </span>
              <Money amount={line.amount} currency={found.currency} />
            </li>
          ))}
        </ul>
      </section>

      {found.state === "issued" ? (
        <BoxState>
          <CollectForm permit={found} />
        </BoxState>
      ) : (
        <Alert tone="info">
          {t(`collect.not.${found.state}`)}
          {found.replaced_by && (
            <>
              {" "}
              <Link to={`/permits/${found.replaced_by.id}/collect`} className="text-link">
                {t("permit.replacement")} <Latin>{found.replaced_by.number}</Latin>
              </Link>
            </>
          )}
        </Alert>
      )}

      <Link to={`/permits/${found.id}`} className="text-base text-link">
        {t("common.back")}
      </Link>
    </>
  );
}
