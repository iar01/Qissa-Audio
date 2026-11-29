/**
 * ISBN entry. Dashes go in as the number is typed (978-0-1234-5678-9); a number typed or
 * pasted with its own dashes keeps them, because where they go depends on the publisher.
 * The server checks it again (app/services/bookinfo.py) and stores it with its dashes.
 */

export const ISBN_EXAMPLE = "978-0-1234-5678-6";

const GROUPS_13 = [3, 1, 4, 4, 1];
const GROUPS_10 = [1, 4, 4, 1];

function digitsOf(text: string): string {
  return text.replace(/[^\dXx]/g, "").toUpperCase();
}

/** Adds dashes to a bare number, never a trailing one, so backspace removes a digit. */
export function withDashes(text: string): string {
  const digits = digitsOf(text).slice(0, 13);
  const groups = digits.startsWith("97") || digits.length > 10 ? GROUPS_13 : GROUPS_10;
  const parts: string[] = [];
  let start = 0;
  for (const size of groups) {
    if (start >= digits.length) break;
    parts.push(digits.slice(start, start + size));
    start += size;
  }
  return parts.join("-");
}

/** What the person typed, cleaned: only digits, X and their own dashes. */
export function keepDashes(text: string): string {
  return text
    .toUpperCase()
    .replace(/[^\dX-]/g, "")
    .replace(/-{2,}/g, "-")
    .slice(0, 17);
}

/** Why the ISBN is not valid yet, or null when it is (or is empty). */
export function isbnProblem(text: string): string | null {
  const digits = digitsOf(text);
  if (digits.length === 0) return null;
  if (digits.length !== 10 && digits.length !== 13) {
    return `An ISBN has 13 digits (older ones 10). This one has ${digits.length}.`;
  }
  if (digits.length === 13 && !/^97[89]/.test(digits)) return "A 13-digit ISBN starts with 978 or 979.";
  if (digits.slice(0, -1).includes("X") || (digits.length === 13 && digits.includes("X"))) {
    return "Only the last digit of an older 10-digit ISBN can be X.";
  }
  const ok =
    digits.length === 13
      ? [...digits].reduce((sum, d, i) => sum + Number(d) * (i % 2 === 0 ? 1 : 3), 0) % 10 === 0
      : [...digits].reduce((sum, d, i) => sum + (d === "X" ? 10 : Number(d)) * (10 - i), 0) % 11 === 0;
  return ok ? null : "The last digit does not match the rest, so a digit is probably mistyped.";
}
