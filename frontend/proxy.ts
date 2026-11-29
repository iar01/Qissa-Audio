import { NextResponse, type NextRequest } from "next/server";

// Must match SESSION_COOKIE_NAME on the API (app/config.py).
const SESSION_COOKIE = "qissa_session";
const LOGIN_PATH = "/login";

/**
 * Sends a visitor with no session cookie to the sign-in page before any page renders.
 *
 * This only checks that the cookie is there, not that it is valid: the API checks it on every
 * request and answers 401 for an expired one, and the API client then comes back here.
 */
export function proxy(request: NextRequest) {
  const { pathname, search } = request.nextUrl;
  if (pathname === LOGIN_PATH || request.cookies.has(SESSION_COOKIE)) return NextResponse.next();
  const url = new URL(LOGIN_PATH, request.url);
  if (pathname !== "/") url.searchParams.set("next", pathname + search);
  return NextResponse.redirect(url);
}

export const config = {
  // Pages only: not the API (it answers 401 itself), build assets or public files.
  matcher: ["/((?!api/|_next/|favicon\\.ico|.*\\.[a-z0-9]+$).*)"],
};
