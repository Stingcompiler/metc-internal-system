import { describe, expect, it } from "vitest";

import {
  formatAmount,
  formatDate,
  formatPercent,
  parsePercent,
  formatRate,
  parseAmount,
  parseRate,
  parseWhole,
  convertAmount,
  subtractAmounts,
  sumAmounts,
} from "./format";

describe("formatPercent", () => {
  it.each([
    ["50.00", "٥٠٪"],
    ["12.50", "١٢٫٥٪"],
    ["7.25", "٧٫٢٥٪"],
    ["100", "١٠٠٪"],
    ["0.05", "٠٫٠٥٪"],
  ])("writes %s as %s", (percent, shown) => {
    expect(formatPercent(percent)).toBe(shown);
  });
});

describe("parsePercent", () => {
  it.each([
    ["25", "25.00"],
    ["١٢٫٥", "12.50"],
    ["12.5%", "12.50"],
    ["٢٥٪", "25.00"],
    ["007", "7.00"],
    ["0.05", "0.05"],
    ["100", "100.00"],
    ["100.00", "100.00"],
  ])("reads %s as %s", (typed, sent) => {
    expect(parsePercent(typed)).toBe(sent);
  });

  it.each(["", "0", "0.00", "100.01", "150", "12.555", "abc", "-5", "1,5"])(
    "refuses %s",
    (typed) => {
      expect(parsePercent(typed)).toBeNull();
    },
  );
});

describe("formatAmount", () => {
  it.each([
    ["625000.00", "٦٢٥٬٠٠٠"],
    ["600.00", "٦٠٠"],
    ["600.50", "٦٠٠٫٥٠"],
    ["600.5", "٦٠٠٫٥٠"],
    ["0.02", "٠٫٠٢"],
    ["1000", "١٬٠٠٠"],
    ["1234567.89", "١٬٢٣٤٬٥٦٧٫٨٩"],
  ])("writes %s as %s", (amount, shown) => {
    expect(formatAmount(amount)).toBe(shown);
  });

  it("keeps every digit of an amount no float could hold", () => {
    expect(formatAmount("9007199254740993.01")).toBe("٩٬٠٠٧٬١٩٩٬٢٥٤٬٧٤٠٬٩٩٣٫٠١");
  });
});

describe("parseAmount", () => {
  it.each([
    ["600", "600.00"],
    ["600.5", "600.50"],
    ["٦٠٠", "600.00"],
    ["٦٢٥٬٠٠٠", "625000.00"],
    ["625,000.25", "625000.25"],
    ["٦٠٠٫٥٠", "600.50"],
    [" 0600 ", "600.00"],
    ["0.02", "0.02"],
    ["9007199254740993.01", "9007199254740993.01"],
  ])("reads %s as %s", (typed, sent) => {
    expect(parseAmount(typed)).toBe(sent);
  });

  it.each(["", "abc", "600.001", "-5", "1e5", "6.0.0", "12345678901234567"])(
    "refuses %s",
    (typed) => {
      expect(parseAmount(typed)).toBeNull();
    },
  );
});

describe("formatRate", () => {
  it.each([
    ["2500.000000", "٢٬٥٠٠"],
    ["2500.250000", "٢٬٥٠٠٫٢٥"],
    ["0.000400", "٠٫٠٠٠٤"],
    ["1", "١"],
    ["999999999999.999999", "٩٩٩٬٩٩٩٬٩٩٩٬٩٩٩٫٩٩٩٩٩٩"],
  ])("writes %s as %s", (rate, shown) => {
    expect(formatRate(rate)).toBe(shown);
  });
});

describe("parseRate", () => {
  it.each([
    ["2500", "2500.000000"],
    ["٢٬٥٠٠٫٢٥", "2500.250000"],
    ["2,650.5", "2650.500000"],
    [" 0.0004 ", "0.000400"],
    ["999999999999.999999", "999999999999.999999"],
  ])("reads %s as %s", (typed, sent) => {
    expect(parseRate(typed)).toBe(sent);
  });

  it.each(["", "0", "0.000000", "-5", "2500.1234567", "1e5", "1234567890123", "abc"])(
    "refuses %s",
    (typed) => {
      expect(parseRate(typed)).toBeNull();
    },
  );
});

describe("parseWhole", () => {
  it("reads a year in either kind of digit", () => {
    expect(parseWhole("2026")).toBe(2026);
    expect(parseWhole(" ٢٠٢٦ ")).toBe(2026);
  });

  it.each(["", "20.5", "-1", "abc"])("refuses %s", (typed) => {
    expect(parseWhole(typed)).toBeNull();
  });
});

describe("formatDate", () => {
  it("writes a day with the name of its month, as it falls in Khartoum", () => {
    expect(formatDate("2027-09-01")).toBe("١ سبتمبر ٢٠٢٧");
    expect(formatDate("2026-12-31T22:30:00Z")).toBe("١ يناير ٢٠٢٧");
  });
});

describe("subtractAmounts", () => {
  it.each([
    ["1000.00", "400.00", "600.00"],
    ["400.00", "1000.00", "-600.00"],
    ["0.10", "0.20", "-0.10"],
    ["100.5", "0", "100.50"],
    ["-5.00", "-5.00", "0.00"],
    ["9007199254740993.01", "0.02", "9007199254740992.99"],
  ])("%s less %s is %s", (amount, less, left) => {
    expect(subtractAmounts(amount, less)).toBe(left);
  });

  it("writes a shortfall with a sign the amount format keeps", () => {
    expect(formatAmount(subtractAmounts("1500.00", "3000.00"))).toBe("-١٬٥٠٠");
  });
});

describe("sumAmounts", () => {
  it.each([
    [[], "0.00"],
    [["50000.00", "250000.00"], "300000.00"],
    [["0.10", "0.20"], "0.30"],
    [["100.5", "0.05"], "100.55"],
    [["9007199254740993.01", "0.02"], "9007199254740993.03"],
  ])("adds %j to %s", (amounts, total) => {
    expect(sumAmounts(amounts)).toBe(total);
  });
});

describe("convertAmount", () => {
  it.each([
    // Dollars into pounds, multiplied: 143.59 at 2,437.5 is 350,000.625, rounded half up.
    ["143.59", "2437.500000", true, "350000.63"],
    ["141.00", "2500.000000", true, "352500.00"],
    // Pounds into dollars, divided: 625,000 at 2,500 is 250; 1,072 at 2,438 is 0.4397….
    ["625000.00", "2500.000000", false, "250.00"],
    ["1072.00", "2438.000000", false, "0.44"],
    ["0.63", "2437.500000", false, "0.00"],
    ["-50.00", "2500.000000", true, "-125000.00"],
  ])("%s at %s (multiplied: %s) is %s", (amount, rate, multiply, expected) => {
    expect(convertAmount(amount, rate, multiply)).toBe(expected);
  });
});
