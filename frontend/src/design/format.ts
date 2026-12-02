const DATE_TIME = new Intl.DateTimeFormat("ar-SD-u-nu-arab", {
  dateStyle: "medium",
  timeStyle: "short",
  timeZone: "Africa/Khartoum",
});

const DATE = new Intl.DateTimeFormat("ar-SD-u-nu-arab", {
  dateStyle: "medium",
  timeZone: "Africa/Khartoum",
});

/** Stored in UTC, shown in Khartoum time with Arabic-Indic digits. */
export function formatDateTime(iso: string): string {
  return DATE_TIME.format(new Date(iso));
}

export function formatDate(iso: string): string {
  return DATE.format(new Date(iso));
}

const COUNT = new Intl.NumberFormat("ar-SD-u-nu-arab");

export function formatCount(value: number): string {
  return COUNT.format(value);
}
