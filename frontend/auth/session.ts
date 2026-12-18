import "server-only";

import { cookies } from "next/headers";
import { io } from "next/cache";
import type { NextRequest } from "next/server";
import { getServerSession } from "next-auth";
import { getToken } from "next-auth/jwt";
import { isAccessTokenFresh, options, refreshAccessToken } from "@/auth/options";

/** The signed-in user's session, or null. Reads cookies, so it is dynamic. */
export async function getSession() {
  // next-auth makes a CSRF token with randomBytes() after reading cookies;
  // with partial prefetching that must not run during a prerender.
  await io();
  const session = await getServerSession(options);
  // The session callback clears `user` when there is no usable access token.
  return session?.user ? session : null;
}

/**
 * The access token to send to the CR API, if signed in. Read on the server
 * from the encrypted session cookie, never from the session object, which
 * next-auth also serves to the browser.
 */
export async function getAccessToken() {
  // getToken only reads `cookies` (anything with getAll()) and the
  // Authorization header; pass no headers so it cannot fall back to one.
  const req = { cookies: await cookies(), headers: {} } as unknown as NextRequest;
  const token = await getToken({ req, secret: options.secret });
  if (!token?.accessToken) return undefined;
  if (isAccessTokenFresh(token)) return token.accessToken;
  // Server components cannot write cookies, so the cookie keeps the token
  // from sign-in; refresh it here, as the jwt callback does for getSession().
  return (await refreshAccessToken(token)).accessToken;
}
