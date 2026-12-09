import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router";

import { collectionScope, dropPending, keepPending, pendingKey, readPending } from "../api/attempts";
import type { PendingCommand } from "../api/attempts";
import { api, ApiError } from "../api/client";
import { useAttemptKey, usePermit } from "../api/permits";
import type { Permit } from "../api/permits";
import { answerLost, quoteKey, receiptKey, usePermitQuote } from "../api/receipts";
import type { Receipt } from "../api/receipts";
import { useBankAccounts, useCurrencies, useLatestSession } from "../api/treasury";
import type { BankAccount, Currency } from "../api/treasury";
import {
  convertAmount,
  formatAmount,
  formatDate,
  formatDateTime,
  formatRate,
  parseAmount,
  subtractAmounts,
  sumAmounts,
} from "../design/format";
import { t } from "../i18n";
import { useAccount } from "../session/SessionProvider";
import { usePermissions } from "../session/useMe";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { Fact, Facts, Latin } from "../ui/Facts";
import { Field } from "../ui/Field";
import { currencyName, Money } from "../ui/Money";
import { MoneyField } from "../ui/MoneyField";
import { PendingAttempt } from "../ui/PendingAttempt";
import { SelectField } from "../ui/SelectField";

const CARD = "grid gap-3 card";

type Method = "cash" | "bank" | "mixed";
const METHODS: readonly Method[] = ["cash", "bank", "mixed"];

interface Part {
  method: "cash" | "bank";
  currency: string;
  amount: string;
  bank_account_id?: number;
  reference?: string;
}

interface Collection {
  permit_id: number;
  parts: Part[];
  attempt_key: string;
  rate_id?: number;
  change_currency?: string;
}

type Problems = Partial<Record<"cash" | "other" | "account" | "transfer" | "reference", string>>;

/**
 * Sends a permit's collection. The body is kept on this device before it goes, and dropped
 * once the server answers, so an answer lost to a reload or a closed tab can still be
 * checked with the same attempt key when the page opens again.
 */
function useCollect(permitId: number, other: string | null) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { id: user } = useAccount();
  const scope = collectionScope(permitId);
  return useMutation({
    mutationFn: async (body: Collection) => {
      await keepPending(scope, user, body);
      return api<Receipt>("/payments/receipts/", { method: "POST", body });
    },
    onSuccess: async (receipt) => {
      await dropPending(scope);
      queryClient.setQueryData(pendingKey(scope, user), null);
      queryClient.setQueryData(receiptKey(receipt.id), receipt);
      await Promise.all(
        [["permits"], ["receipts", "list"], ["treasury"], ["students"]].map((queryKey) =>
          queryClient.invalidateQueries({ queryKey }),
        ),
      );
      await navigate(`/receipts/${receipt.id}`, { state: { collected: true } });
    },
    onError: async (error) => {
      // Only an answer the server gave settles the attempt; a lost one is still to be checked.
      // The page keeps what it shows until the clerk leaves it.
      if (error instanceof ApiError && !answerLost(error)) {
        await dropPending(scope);
      }
      // Another rate was approved meanwhile: the money is shown again at the one in force.
      if (error instanceof ApiError && error.code === "RATE_CHANGED" && other) {
        await queryClient.invalidateQueries({ queryKey: quoteKey(permitId, other) });
      }
    },
  });
}

/** The receipt a refusal names when the permit or the transfer was taken by another. */
function takenReceipt(failure: ApiError | null): number | null {
  return failure?.code === "PERMIT_COLLECTED" || failure?.code === "TRANSFER_TAKEN"
    ? Number(failure.currentState.receipt_id)
    : null;
}

/** What was typed as an amount: nothing is zero, and text that is not an amount is null. */
function typed(text: string): string | null {
  return text.trim() ? parseAmount(text) : "0.00";
}

const positive = (amount: string | null) =>
  amount !== null && amount !== "0.00" && !amount.startsWith("-");

/** What the student hands over, checked against the permit before it is sent. */
function CollectForm({
  permit,
  boxOpen,
  accounts,
  other,
  base,
}: {
  permit: Permit;
  boxOpen: boolean;
  accounts: BankAccount[];
  other: string | null;
  base: string;
}) {
  const attemptKey = useAttemptKey();
  const [method, setMethod] = useState<Method>(boxOpen ? "cash" : "bank");
  const [cashTyped, setCashTyped] = useState("");
  const [otherTyped, setOtherTyped] = useState("");
  const [accountId, setAccountId] = useState(accounts.length === 1 ? String(accounts[0]?.id) : "");
  const [transferTyped, setTransferTyped] = useState("");
  const [reference, setReference] = useState("");
  const [changeCurrency, setChangeCurrency] = useState(base);
  const [problems, setProblems] = useState<Problems>({});
  // What was sent: once an answer is lost, the same command is sent again as it was.
  const [sent, setSent] = useState<Collection | null>(null);

  const collect = useCollect(permit.id, other);
  const failure = collect.error instanceof ApiError ? collect.error : null;
  const lost = answerLost(failure);
  const takenBy = takenReceipt(failure);
  const frozen = sent !== null && (lost || collect.isPending);

  const takesCash = method !== "bank";
  const takesTransfer = method !== "cash";
  const chosen = accounts.find((account) => String(account.id) === accountId);
  const transferCurrency = chosen?.currency ?? permit.currency;
  const cash = takesCash ? typed(cashTyped) : "0.00";
  const otherCash = takesCash && other ? typed(otherTyped) : "0.00";
  const transfer = takesTransfer ? typed(transferTyped) : "0.00";

  // Money in the other currency is worth what the approved rate says, read from the server.
  const partsNeedRate =
    positive(otherCash) || (takesTransfer && transferCurrency !== permit.currency);
  const sameCurrencyOver =
    cash === null || transfer === null
      ? null
      : subtractAmounts(sumAmounts([cash, transfer]), permit.total);
  const changeNeedsRate =
    !partsNeedRate &&
    !takesTransfer &&
    positive(sameCurrencyOver) &&
    changeCurrency !== permit.currency;
  const needsRate = other !== null && (partsNeedRate || changeNeedsRate);
  const quote = usePermitQuote(permit.id, other ?? "", needsRate);
  const rate = needsRate ? (quote.data ?? null) : null;

  function worth(amount: string | null, currency: string): string | null {
    // Nothing in a currency is nothing, at whatever rate.
    if (amount === null || currency === permit.currency || amount === "0.00") {
      return amount;
    }
    if (rate?.rate == null) {
      return null;
    }
    return convertAmount(amount, rate.rate, currency === rate.rate_currency);
  }

  const parts: [string | null, string][] = [
    [cash, permit.currency],
    [otherCash, other ?? permit.currency],
    [transfer, transferCurrency],
  ];
  const worths = parts.map(([amount, currency]) => worth(amount, currency));
  const given = worths.includes(null) ? null : sumAmounts(worths as string[]);
  const over = given === null ? null : subtractAmounts(given, permit.total);
  const transferWorth = worths[2] ?? null;
  const overIsCredit =
    takesTransfer &&
    positive(over) &&
    transferWorth !== null &&
    over !== null &&
    !subtractAmounts(transferWorth, over).startsWith("-");
  const isChange = !takesTransfer && positive(over);

  /** The cash handed back, as the server counts it, or null until it can be counted. */
  function change(): string | null {
    if (over === null || !isChange) {
      return null;
    }
    if (changeCurrency === permit.currency) {
      return over;
    }
    if (rate?.rate == null) {
      return null;
    }
    // Paid all in the change's currency: what was given less what the permit asks in it.
    if (cash === "0.00" && otherCash !== null) {
      return subtractAmounts(otherCash, rate.amount);
    }
    return convertAmount(over, rate.rate, permit.currency === rate.rate_currency);
  }
  const handedBack = change();

  function amountProblem(text: string, parsed: string | null): string | undefined {
    if (!text.trim()) {
      return t("field.required");
    }
    return parsed === null ? t("money.invalid") : undefined;
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    const found: Problems = {};
    if (takesCash) {
      // Cash in either currency will do; the permit's own is asked for when neither came.
      found.cash = otherTyped.trim() && !cashTyped.trim() ? undefined : amountProblem(cashTyped, cash);
      found.other = otherCash === null ? t("money.invalid") : undefined;
    }
    if (takesTransfer) {
      found.account = accountId ? undefined : t("collect.accountRequired");
      found.transfer = amountProblem(transferTyped, transfer);
      found.reference = reference.trim() ? undefined : t("collect.referenceRequired");
    }
    // What the money adds up to is said under the last amount the clerk typed.
    const last = takesTransfer ? "transfer" : cashTyped.trim() || !other ? "cash" : "other";
    const typedWell = !Object.values(found).some(Boolean);
    if (typedWell && over !== null && over.startsWith("-")) {
      found[last] = t("collect.short");
    } else if (typedWell && takesTransfer && positive(over) && !overIsCredit) {
      found[last] = t("collect.cashOver");
    }
    setProblems(found);
    if (Object.values(found).some(Boolean) || (needsRate && rate === null)) {
      return;
    }
    const body: Collection = { permit_id: permit.id, parts: [], attempt_key: attemptKey };
    if (takesCash && positive(cash) && cash !== null) {
      body.parts.push({ method: "cash", currency: permit.currency, amount: cash });
    }
    if (takesCash && other && positive(otherCash) && otherCash !== null) {
      body.parts.push({ method: "cash", currency: other, amount: otherCash });
    }
    if (takesTransfer && transfer !== null) {
      body.parts.push({
        method: "bank",
        currency: transferCurrency,
        amount: transfer,
        bank_account_id: Number(accountId),
        reference: reference.trim(),
      });
    }
    if (rate) {
      body.rate_id = rate.rate_id ?? undefined;
    }
    if (isChange) {
      body.change_currency = changeCurrency;
    }
    setSent(body);
    collect.mutate(body);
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
        <div className="grid gap-3 sm:grid-cols-2">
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
          {other && (
            <MoneyField
              id="collect-cash-other"
              label={t("collect.cashOther")}
              currency={other}
              hint={t("collect.cashOtherHint")}
              value={otherTyped}
              readOnly={frozen}
              onChange={(event) => setOtherTyped(event.target.value)}
              error={problems.other}
            />
          )}
        </div>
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
                {account.currency !== permit.currency && ` · ${currencyName(account.currency)}`}
              </option>
            ))}
          </SelectField>
          <MoneyField
            id="collect-transfer"
            label={t("collect.transfer")}
            currency={transferCurrency}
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

      {needsRate && other && <RateLine quote={quote} permit={permit} other={other} />}

      {isChange && other && (
        <SelectField
          id="collect-change-currency"
          label={t("collect.changeCurrency")}
          value={changeCurrency}
          disabled={frozen}
          onChange={(event) => setChangeCurrency(event.target.value)}
        >
          {[base, base === permit.currency ? other : permit.currency].map((code) => (
            <option key={code} value={code}>
              {currencyName(code)}
            </option>
          ))}
        </SelectField>
      )}

      {over !== null && over !== "0.00" && (
        <p className="m-0 text-sm" role="status">
          {overIsCredit ? (
            <>
              {t("collect.overToCredit")}: <Money amount={over} currency={permit.currency} />
            </>
          ) : isChange && handedBack !== null ? (
            <>
              {t("collect.change")}: <Money amount={handedBack} currency={changeCurrency} />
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
        // Money in the other currency waits for its rate: a press before it arrives would
        // be dropped without a word, so the button says it is busy until then.
        <Button type="submit" busy={collect.isPending || (needsRate && quote.isPending)}>
          {t("collect.submit")}
        </Button>
      )}
    </form>
  );
}

/**
 * A collection this account sent from this device whose answer never came, found when the
 * page opened again. Until it is checked nothing else is taken for the permit: checking
 * sends what was sent, with its attempt key, so the server answers with the receipt it
 * posted or posts it now, and never a second one.
 */
function PendingCollection({
  permit,
  pending,
}: {
  permit: Permit;
  pending: PendingCommand<Collection>;
}) {
  const queryClient = useQueryClient();
  const { id: user } = useAccount();
  const collect = useCollect(permit.id, null);
  const failure = collect.error instanceof ApiError ? collect.error : null;
  const settled = failure !== null && !answerLost(failure);
  const takenBy = takenReceipt(failure);
  const body = pending.body;
  return (
    <section aria-labelledby="collect-pending" className={CARD}>
      <h2 id="collect-pending" className="m-0 text-lg font-semibold text-heading">
        {t("attempt.sent")}
      </h2>
      <Facts>
        <Fact label={t("attempt.sentAt")}>{formatDateTime(pending.sentAt)}</Fact>
      </Facts>
      <ul className="m-0 grid list-none gap-1 p-0" aria-label={t("attempt.sent")}>
        {body.parts.map((part, index) => (
          <li key={index} className="flex flex-wrap justify-between gap-x-4">
            <span>
              {t(`collect.by.${part.method}`)}
              {part.reference && (
                <>
                  {" · "}
                  <Latin>{part.reference}</Latin>
                </>
              )}
            </span>
            <Money amount={part.amount} currency={part.currency} />
          </li>
        ))}
      </ul>
      {settled ? (
        <>
          <Alert tone="danger">
            {Object.values(failure.fieldErrors).flat()[0] ?? failure.message}{" "}
            {takenBy !== null && (
              <Link to={`/receipts/${takenBy}`} className="text-link">
                {t("collect.openReceipt")}
              </Link>
            )}
          </Alert>
          {permit.state === "issued" && (
            <Button
              variant="secondary"
              className="justify-self-start"
              onClick={() =>
                queryClient.setQueryData(pendingKey(collectionScope(permit.id), user), null)
              }
            >
              {t("attempt.startOver")}
            </Button>
          )}
        </>
      ) : (
        <PendingAttempt
          checking={collect.isPending}
          onCheck={() => collect.mutate(body)}
          lost="attempt.lostEarlier"
        />
      )}
    </section>
  );
}

/** The approved rate the money is counted at, and what the permit is worth in the other currency. */
function RateLine({
  quote,
  permit,
  other,
}: {
  quote: ReturnType<typeof usePermitQuote>;
  permit: Permit;
  other: string;
}) {
  if (quote.isPending) {
    return <p className="m-0 text-muted" role="status">{t("common.loading")}</p>;
  }
  if (quote.error) {
    return <Alert tone="danger">{quote.error.message}</Alert>;
  }
  const found = quote.data;
  const priced = found.rate_currency ?? other;
  const base = priced === permit.currency ? other : permit.currency;
  return (
    <p
      role="note"
      aria-label={t("collect.rate")}
      className="m-0 rounded-control border border-line bg-canvas p-3 text-sm"
    >
      {t("collect.rate")}: {formatAmount("1.00")} {currencyName(priced)} ={" "}
      <span className="whitespace-nowrap tabular-nums">
        {found.rate ? formatRate(found.rate) : ""} {currencyName(base)}
      </span>
      {" · "}
      {t("collect.permitIn")}: <Money amount={found.amount} currency={found.currency} />
    </p>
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

/**
 * The other currency a permit may be paid in: the base one for a permit in another, and
 * for a permit in the base currency the first other, since rates are against the base.
 * The currencies listed are the ones in use.
 */
function otherCurrency(currencies: Currency[], permitCurrency: string): string | null {
  const base = currencies.find((currency) => currency.is_base);
  if (!base) {
    return null;
  }
  if (base.code !== permitCurrency) {
    return base.code;
  }
  return currencies.find((currency) => !currency.is_base)?.code ?? null;
}

/** Cash needs today's box open, and a transfer an active account. */
function Counter({ permit }: { permit: Permit }) {
  const open = useLatestSession("open");
  const banks = useBankAccounts();
  const currencies = useCurrencies();
  if (open.isPending || banks.isPending || currencies.isPending) {
    return <p className="m-0 text-muted" role="status">{t("common.loading")}</p>;
  }
  const failed = open.error ?? banks.error ?? currencies.error;
  if (failed) {
    return <Alert tone="danger">{failed.message}</Alert>;
  }
  const listed = currencies.data ?? [];
  const other = otherCurrency(listed, permit.currency);
  const base = listed.find((currency) => currency.is_base)?.code ?? permit.currency;
  // A transfer is taken into an account in the permit's currency, or in the other one.
  const accounts = (banks.data ?? []).filter(
    (account) =>
      account.is_active && (account.currency === permit.currency || account.currency === other),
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
  return (
    <CollectForm permit={permit} boxOpen={boxOpen} accounts={accounts} other={other} base={base} />
  );
}

export function CollectPage() {
  const id = Number(useParams().id);
  const permit = usePermit(id);
  const { id: user } = useAccount();
  const scope = collectionScope(id);
  const pending = useQuery({
    queryKey: pendingKey(scope, user),
    queryFn: () => readPending<Collection>(scope, user),
  });

  if (permit.isPending || pending.isPending) {
    return <p className="m-0 text-muted" role="status">{t("common.loading")}</p>;
  }
  if (permit.error) {
    const missing = permit.error instanceof ApiError && permit.error.status === 404;
    return <Alert tone="danger">{missing ? t("permit.notFound") : permit.error.message}</Alert>;
  }
  const found = permit.data;

  return (
    <>
      <h1 className="m-0 text-xl font-bold text-heading wide:text-2xl">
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
            <span className="text-amount">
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

      {pending.data ? (
        <PendingCollection permit={found} pending={pending.data} />
      ) : found.state === "issued" ? (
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
