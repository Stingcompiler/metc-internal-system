import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router";

import { api, ApiError } from "../api/client";
import { useAttemptKey, usePermit } from "../api/permits";
import type { Permit } from "../api/permits";
import { answerLost, receiptKey } from "../api/receipts";
import type { Receipt } from "../api/receipts";
import { useBankAccounts, useLatestSession } from "../api/treasury";
import type { BankAccount } from "../api/treasury";
import { formatDate, parseAmount, subtractAmounts, sumAmounts } from "../design/format";
import { t } from "../i18n";
import { usePermissions } from "../session/useMe";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { Fact, Facts, Latin } from "../ui/Facts";
import { Field } from "../ui/Field";
import { Money } from "../ui/Money";
import { MoneyField } from "../ui/MoneyField";
import { PendingAttempt } from "../ui/PendingAttempt";
import { SelectField } from "../ui/SelectField";

const CARD = "grid gap-3 rounded-control border border-line bg-surface p-4";

type Method = "cash" | "bank" | "mixed";
const METHODS: readonly Method[] = ["cash", "bank", "mixed"];

interface Part {
  method: "cash" | "bank";
  currency: string;
  amount: string;
  bank_account_id?: number;
  reference?: string;
}

type Problems = Partial<Record<"cash" | "account" | "transfer" | "reference", string>>;

/** What the student hands over, checked against the permit before it is sent. */
function CollectForm({
  permit,
  boxOpen,
  accounts,
}: {
  permit: Permit;
  boxOpen: boolean;
  accounts: BankAccount[];
}) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const attemptKey = useAttemptKey();
  const [method, setMethod] = useState<Method>(boxOpen ? "cash" : "bank");
  const [cashTyped, setCashTyped] = useState("");
  const [accountId, setAccountId] = useState(accounts.length === 1 ? String(accounts[0]?.id) : "");
  const [transferTyped, setTransferTyped] = useState("");
  const [reference, setReference] = useState("");
  const [problems, setProblems] = useState<Problems>({});
  // The parts that were sent: once an answer is lost, the same command is sent again as it was.
  const [sent, setSent] = useState<Part[] | null>(null);

  const collect = useMutation({
    mutationFn: (parts: Part[]) =>
      api<Receipt>("/payments/receipts/", {
        method: "POST",
        body: { permit_id: permit.id, parts, attempt_key: attemptKey },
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
  const takenBy =
    failure?.code === "PERMIT_COLLECTED" || failure?.code === "TRANSFER_TAKEN"
      ? Number(failure.currentState.receipt_id)
      : null;
  const frozen = sent !== null && (lost || collect.isPending);

  const takesCash = method !== "bank";
  const takesTransfer = method !== "cash";
  const cash = takesCash ? parseAmount(cashTyped) : "0.00";
  const transfer = takesTransfer ? parseAmount(transferTyped) : "0.00";
  const given = cash === null || transfer === null ? null : sumAmounts([cash, transfer]);
  const over = given === null ? null : subtractAmounts(given, permit.total);
  const overIsCredit =
    over !== null &&
    transfer !== null &&
    !over.startsWith("-") &&
    over !== "0.00" &&
    !subtractAmounts(transfer, over).startsWith("-");

  function amountProblem(typed: string, parsed: string | null): string | undefined {
    if (!typed.trim()) {
      return t("field.required");
    }
    return parsed === null ? t("money.invalid") : undefined;
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    const found: Problems = {};
    if (takesCash) {
      found.cash = amountProblem(cashTyped, cash);
    }
    if (takesTransfer) {
      found.account = accountId ? undefined : t("collect.accountRequired");
      found.transfer = amountProblem(transferTyped, transfer);
      found.reference = reference.trim() ? undefined : t("collect.referenceRequired");
    }
    // What the money adds up to is said under the last amount the clerk typed.
    const last = takesTransfer ? "transfer" : "cash";
    if (!found[last] && !found.cash && over !== null && over !== "0.00" && !overIsCredit) {
      found[last] = over.startsWith("-") ? t("collect.short") : t("collect.cashOver");
    }
    setProblems(found);
    if (Object.values(found).some(Boolean)) {
      return;
    }
    const parts: Part[] = [];
    if (takesCash && cash !== null) {
      parts.push({ method: "cash", currency: permit.currency, amount: cash });
    }
    if (takesTransfer && transfer !== null) {
      parts.push({
        method: "bank",
        currency: permit.currency,
        amount: transfer,
        bank_account_id: Number(accountId),
        reference: reference.trim(),
      });
    }
    setSent(parts);
    collect.mutate(parts);
  }

  const offered: Record<Method, boolean> = {
    cash: boxOpen,
    bank: accounts.length > 0,
    mixed: boxOpen && accounts.length > 0,
  };

  return (
    <form onSubmit={submit} noValidate className={CARD}>
      {failure && !lost && (
        <Alert tone="danger">
          {Object.values(failure.fieldErrors).flat()[0] ?? failure.message}{" "}
          {takenBy !== null && (
            <Link to={`/receipts/${takenBy}`} className="text-link">
              {t("collect.openReceipt")}
            </Link>
          )}
        </Alert>
      )}
      {!boxOpen && <BoxClosed />}
      {accounts.length === 0 && <Alert tone="info">{t("collect.noAccount")}</Alert>}

      <fieldset className="m-0 grid gap-2 border-0 p-0">
        <legend className="mb-1 text-sm font-semibold text-ink">{t("collect.method")}</legend>
        <div className="grid gap-2 sm:grid-cols-3">
          {METHODS.map((value) => (
            <label
              key={value}
              className="flex min-h-11 cursor-pointer items-center gap-2 rounded-control border border-field-border bg-surface px-3 text-base has-checked:border-primary has-checked:font-semibold has-disabled:cursor-not-allowed has-disabled:text-muted"
            >
              <input
                type="radio"
                name="collect-method"
                value={value}
                checked={method === value}
                disabled={!offered[value] || frozen}
                onChange={() => setMethod(value)}
                className="accent-primary"
              />
              {t(`collect.by.${value}`)}
            </label>
          ))}
        </div>
      </fieldset>

      {takesCash && (
        <MoneyField
          id="collect-cash"
          label={t("collect.cash")}
          currency={permit.currency}
          hint={t("collect.cashHint")}
          value={cashTyped}
          readOnly={frozen}
          onChange={(event) => setCashTyped(event.target.value)}
          error={problems.cash}
        />
      )}
      {takesTransfer && (
        <>
          <SelectField
            id="collect-account"
            label={t("collect.account")}
            value={accountId}
            disabled={frozen}
            onChange={(event) => setAccountId(event.target.value)}
            error={problems.account}
          >
            <option value="">{t("collect.chooseAccount")}</option>
            {accounts.map((account) => (
              <option key={account.id} value={account.id}>
                {account.bank_name} · {account.account_name} · {account.account_no}
              </option>
            ))}
          </SelectField>
          <MoneyField
            id="collect-transfer"
            label={t("collect.transfer")}
            currency={permit.currency}
            hint={t("collect.transferHint")}
            value={transferTyped}
            readOnly={frozen}
            onChange={(event) => setTransferTyped(event.target.value)}
            error={problems.transfer}
          />
          <Field
            id="collect-reference"
            label={t("collect.reference")}
            hint={t("collect.referenceHint")}
            value={reference}
            readOnly={frozen}
            autoComplete="off"
            dir="ltr"
            onChange={(event) => setReference(event.target.value)}
            error={problems.reference}
          />
        </>
      )}

      {over !== null && over !== "0.00" && (
        <p className="m-0 text-sm" role="status">
          {overIsCredit ? (
            <>
              {t("collect.overToCredit")}: <Money amount={over} currency={permit.currency} />
            </>
          ) : (
            <>
              {t("cash.difference")}: <Money amount={over} currency={permit.currency} />
            </>
          )}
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

/** No cash is taken while today's box is closed; its keeper is offered to open it. */
function BoxClosed() {
  const { can } = usePermissions();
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

/** Cash needs today's box open, and a transfer an active account in the permit's currency. */
function Counter({ permit }: { permit: Permit }) {
  const open = useLatestSession("open");
  const banks = useBankAccounts();
  if (open.isPending || banks.isPending) {
    return <p className="m-0 text-muted">{t("common.loading")}</p>;
  }
  const failed = open.error ?? banks.error;
  if (failed) {
    return <Alert tone="danger">{failed.message}</Alert>;
  }
  const accounts = (banks.data ?? []).filter(
    (account) => account.is_active && account.currency === permit.currency,
  );
  const boxOpen = open.data !== null;
  if (!boxOpen && accounts.length === 0) {
    return (
      <>
        <BoxClosed />
        <Alert tone="info">{t("collect.noAccount")}</Alert>
      </>
    );
  }
  return <CollectForm permit={permit} boxOpen={boxOpen} accounts={accounts} />;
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
        <Counter permit={found} />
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
