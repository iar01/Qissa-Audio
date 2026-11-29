export const MAX_BOOK_ID_LENGTH = 64;

/**
 * Turns a book title into a URL-safe book ID.
 * "Hello World" -> "hello-world", "Café: Part II" -> "cafe-part-ii"
 */
export function slugify(value: string): string {
  return value
    .normalize("NFKD")
    .replace(/[̀-ͯ]/g, "") // strip accents left over from NFKD
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, MAX_BOOK_ID_LENGTH)
    .replace(/-+$/, "");
}

/**
 * Same rules while the user is typing an ID by hand, but a trailing dash is
 * kept so that typing "hello " can continue to "hello-world".
 */
export function slugifyWhileTyping(value: string): string {
  const endsWithSeparator = /[^a-z0-9]$/i.test(value) && value.trim().length > 0;
  const slug = slugify(value);
  return endsWithSeparator && slug ? `${slug}-`.slice(0, MAX_BOOK_ID_LENGTH) : slug;
}
