import { formatAmount } from "../design/format";
import { lookup } from "../i18n";

/** The short name written after an amount: the code itself when the currency has none. */
export function currencyName(code: string): string {
  return lookup(`currency.${code}`) ?? code;
}

/** An amount is never shown without its currency, and the two never part across lines. */
export function Money({ amount, currency }: { amount: string; currency: string }) {
  return (
    <span className="whitespace-nowrap tabular-nums">
      {formatAmount(amount)} {currencyName(currency)}
    </span>
  );
}
