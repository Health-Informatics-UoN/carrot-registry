import "server-only";

import { getServerSession } from "next-auth";
import { options } from "@/auth/options";

/** The signed-in user's session, or null. Reads cookies, so it is dynamic. */
export async function getSession() {
  const session = await getServerSession(options);
  return session?.accessToken ? session : null;
}

/** The access token to send to the CR API, if signed in. */
export async function getAccessToken() {
  return (await getSession())?.accessToken;
}
