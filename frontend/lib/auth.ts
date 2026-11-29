/**
 * Where to go after signing in: the page the visitor was sent away from (?next=), if it is a
 * path on this site. Anything else, such as "//evil.example" or a full URL, goes to the upload
 * page, so a crafted sign-in link cannot send someone to another site.
 */
export function safeNext(raw: string | null): string {
  if (!raw || !raw.startsWith("/") || raw.startsWith("//") || raw.startsWith("/\\")) return "/";
  if (raw === "/login" || raw.startsWith("/login?")) return "/";
  return raw;
}
