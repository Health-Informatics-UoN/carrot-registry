import "server-only";

import { io } from "next/cache";
import { getServerSession } from "next-auth";
import { options } from "@/auth/options";

/** The signed-in user's session, or null. Reads cookies, so it is dynamic. */
export async function getSession() {
  // next-auth makes a CSRF token with randomBytes() after reading cookies;
  // with partial prefetching that must not run during a prerender.
  await io();
  const session = await getServerSession(options);
  return session?.accessToken ? session : null;
}

/** The access token to send to the CR API, if signed in. */
export async function getAccessToken() {
  return (await getSession())?.accessToken;
}
