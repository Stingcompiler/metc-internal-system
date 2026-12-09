import { FULL, LABEL } from "./fieldStyle";
import { MoneyField } from "./MoneyField";

interface CurrencyAmountsProps<C extends string> {
  id: string;
  /** What the amounts are, said once for every currency. */
  label: string;
  hint?: string;
  currencies: readonly C[];
  values: Record<C, string>;
  onChange: (currency: C, value: string) => void;
  errorOf: (currency: C) => string | undefined;
}

/**
 * One amount asked in each currency: a single label over the fields side by side, each
 * marked by its currency tab. A field's name is the label and its currency together, so
 * the label is not repeated over every field and read as two different fees (2026-12-10).
 */
export function CurrencyAmounts<C extends string>({
  id,
  label,
  hint,
  currencies,
  values,
  onChange,
  errorOf,
}: CurrencyAmountsProps<C>) {
  const legendId = `${id}-legend`;
  const hintId = `${id}-hint`;

  return (
    <fieldset
      data-field={FULL}
      aria-describedby={hint ? hintId : undefined}
      className="m-0 grid min-w-0 gap-y-2 border-0 p-0"
    >
      <legend id={legendId} className={`${LABEL} p-0`}>
        {label}
      </legend>
      {hint && (
        <p id={hintId} className="m-0 text-sm text-muted">
          {hint}
        </p>
      )}
      {currencies.map((currency) => (
        <MoneyField
          key={currency}
          id={`${id}-${currency}`}
          groupLabelId={legendId}
          currency={currency}
          value={values[currency]}
          onChange={(event) => onChange(currency, event.target.value)}
          error={errorOf(currency)}
        />
      ))}
    </fieldset>
  );
}
