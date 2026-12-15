// Money arrives as integer micro-dollars and is shown without ever becoming a float.

const MINUS = "−";

/** 120 -> "$0.00012", 250000 -> "$0.25", 1234500000 -> "$1,234.50". */
export function usd(micro: number): string {
  const absolute = BigInt(Math.abs(micro));
  const whole = (absolute / 1_000_000n)
    .toString()
    .replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  const fraction = (absolute % 1_000_000n)
    .toString()
    .padStart(6, "0")
    .replace(/0+$/, "")
    .padEnd(2, "0");
  return `${micro < 0 ? MINUS : ""}$${whole}.${fraction}`;
}

/** What a person typed ("0.25", "$1") as a decimal string for the API, or null. */
export function parseUsd(text: string): string | null {
  const clean = text.trim().replace(/^\$/, "");
  return /^\d{1,4}(\.\d{1,6})?$/.test(clean) ? clean : null;
}
