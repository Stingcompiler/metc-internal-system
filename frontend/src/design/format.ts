const DATE_TIME = new Intl.DateTimeFormat("ar-SD-u-nu-arab", {
  dateStyle: "medium",
  timeStyle: "short",
  timeZone: "Africa/Khartoum",
});

// A written date names its month, as the design system asks: day, month name, year.
const DATE = new Intl.DateTimeFormat("ar-SD-u-nu-arab", {
  day: "numeric",
  month: "long",
  year: "numeric",
  timeZone: "Africa/Khartoum",
});

/** Stored in UTC, shown in Khartoum time with Arabic-Indic digits. */
export function formatDateTime(iso: string): string {
  return DATE_TIME.format(new Date(iso));
}

export function formatDate(iso: string): string {
  return DATE.format(new Date(iso));
}

const MONTH = new Intl.DateTimeFormat("ar-SD-u-nu-arab", {
  month: "long",
  year: "numeric",
  timeZone: "Africa/Khartoum",
});

/** A month by its name and year, from any of its days. */
export function formatMonth(iso: string): string {
  return MONTH.format(new Date(iso));
}

/** The given day plus some days, as a date input writes it: YYYY-MM-DD in local time. */
export function dayAfter(days: number, from = new Date()): string {
  const day = new Date(from.getFullYear(), from.getMonth(), from.getDate() + days);
  const month = String(day.getMonth() + 1).padStart(2, "0");
  return `${day.getFullYear()}-${month}-${String(day.getDate()).padStart(2, "0")}`;
}

const COUNT = new Intl.NumberFormat("ar-SD-u-nu-arab");

export function formatCount(value: number): string {
  return COUNT.format(value);
}

// Arabic-Indic digits and separators by code point, so no interface text sits in this file.
const ARABIC_ZERO = 0x0660;
const THOUSANDS = String.fromCharCode(0x066c);
const DECIMAL = String.fromCharCode(0x066b);
const PERCENT = String.fromCharCode(0x066a);

function arabicDigits(text: string): string {
  return text.replace(/[0-9]/g, (digit) =>
    String.fromCharCode(ARABIC_ZERO + digit.charCodeAt(0) - 48),
  );
}

function latinDigits(text: string): string {
  return Array.from(text, (character) => {
    const place = character.charCodeAt(0) - ARABIC_ZERO;
    return place >= 0 && place <= 9 ? String(place) : character;
  }).join("");
}

/**
 * An amount as the API sends it ("625000.00") in Arabic-Indic digits with a thousands
 * separator. Cents are shown only when there are any. The text is never turned into a
 * number on the way: a float has no place near money.
 */
export function formatAmount(amount: string): string {
  const [whole = "0", fraction = ""] = amount.split(".");
  const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, THOUSANDS);
  const cents = fraction.padEnd(2, "0").slice(0, 2);
  return arabicDigits(cents === "00" ? grouped : `${grouped}${DECIMAL}${cents}`);
}

/**
 * A percent as the API sends it ("12.50") in Arabic-Indic digits and the Arabic percent
 * sign. Like an amount, it stays text: "25.00" is shown as twenty-five.
 */
export function formatPercent(percent: string): string {
  const [whole = "0", fraction = ""] = percent.split(".");
  const kept = fraction.replace(/0+$/, "");
  return `${arabicDigits(kept ? `${whole}${DECIMAL}${kept}` : whole)}${PERCENT}`;
}

/**
 * What the employee typed, as the API wants it: plain digits and two decimals. Either
 * kind of digit and either separator is accepted. Returns null when it is not an amount.
 */
export function parseAmount(input: string): string | null {
  const plain = latinDigits(input.trim())
    .replace(new RegExp(`[${THOUSANDS},\\s]`, "g"), "")
    .replace(DECIMAL, ".");
  if (!/^[0-9]{1,16}(\.[0-9]{1,2})?$/.test(plain)) {
    return null;
  }
  const [whole = "0", fraction = ""] = plain.split(".");
  return `${whole.replace(/^0+(?=[0-9])/, "")}.${fraction.padEnd(2, "0")}`;
}

/**
 * A rate as the API sends it ("2500.250000") in Arabic-Indic digits with a thousands
 * separator, without the trailing zeros of its six places. Never turned into a number.
 */
export function formatRate(rate: string): string {
  const [whole = "0", fraction = ""] = rate.split(".");
  const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, THOUSANDS);
  const kept = fraction.replace(/0+$/, "");
  return arabicDigits(kept ? `${grouped}${DECIMAL}${kept}` : grouped);
}

/**
 * A rate typed by the finance manager, as the API wants it: plain digits, up to twelve
 * whole and six decimal. Either kind of digit and either separator is accepted. Returns
 * null when it is not a rate above zero.
 */
export function parseRate(input: string): string | null {
  const plain = latinDigits(input.trim())
    .replace(new RegExp(`[${THOUSANDS},\\s]`, "g"), "")
    .replace(DECIMAL, ".");
  if (!/^[0-9]{1,12}(\.[0-9]{1,6})?$/.test(plain) || !/[1-9]/.test(plain)) {
    return null;
  }
  const [whole = "0", fraction = ""] = plain.split(".");
  return `${whole.replace(/^0+(?=[0-9])/, "")}.${fraction.padEnd(6, "0")}`;
}

/**
 * A percent typed by the employee, as the API wants it: up to two decimals, above zero
 * and not above a hundred. Either kind of digit and either separator is accepted, and
 * a percent sign after it. Returns null when it is not such a percent.
 */
export function parsePercent(input: string): string | null {
  const plain = latinDigits(input.trim())
    .replace(new RegExp(`[${PERCENT}%\\s]+$`), "")
    .replace(DECIMAL, ".");
  if (!/^[0-9]{1,3}(\.[0-9]{1,2})?$/.test(plain) || !/[1-9]/.test(plain)) {
    return null;
  }
  const [whole = "0", fraction = ""] = plain.split(".");
  const kept = whole.replace(/^0+(?=[0-9])/, "");
  if (Number(kept) > 100 || (Number(kept) === 100 && /[1-9]/.test(fraction))) {
    return null;
  }
  return `${kept}.${fraction.padEnd(2, "0")}`;
}

/** A whole number typed in either kind of digit, such as a year. Null when it is not one. */
export function parseWhole(input: string): number | null {
  const plain = latinDigits(input.trim());
  return /^[0-9]{1,9}$/.test(plain) ? Number(plain) : null;
}

function cents(amount: string): bigint {
  const negative = amount.startsWith("-");
  const [whole = "0", fraction = ""] = amount.replace(/^-/, "").split(".");
  const value = BigInt(whole || "0") * 100n + BigInt(fraction.padEnd(2, "0").slice(0, 2));
  return negative ? -value : value;
}

/**
 * One amount less another, both as the API writes them, in the same form ("-12.50").
 * Worked in whole cents, so a count of the cash box never passes through a float.
 */
export function subtractAmounts(amount: string, less: string): string {
  return fromCents(cents(amount) - cents(less));
}

/** Amounts as the API writes them, added in whole cents and written the same way. */
export function sumAmounts(amounts: readonly string[]): string {
  return fromCents(amounts.reduce((total, amount) => total + cents(amount), 0n));
}

function micros(rate: string): bigint {
  const [whole = "0", fraction = ""] = rate.split(".");
  return BigInt(whole || "0") * 1_000_000n + BigInt(fraction.padEnd(6, "0").slice(0, 6));
}

/**
 * An amount at a rate, multiplied by it or divided by it, rounded to the cent half up as
 * the server values a part in another currency. Worked in whole units, never a float.
 */
export function convertAmount(amount: string, rate: string, multiply: boolean): string {
  const value = cents(amount);
  const per = micros(rate);
  const sign = value < 0n ? -1n : 1n;
  const size = value * sign;
  const result = multiply
    ? (size * per + 500_000n) / 1_000_000n
    : (size * 2_000_000n + per) / (2n * per);
  return fromCents(result * sign);
}

function fromCents(value: bigint): string {
  const size = value < 0n ? -value : value;
  const fraction = String(size % 100n).padStart(2, "0");
  return `${value < 0n ? "-" : ""}${size / 100n}.${fraction}`;
}
