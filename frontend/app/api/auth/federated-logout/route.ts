import { NextResponse, type NextRequest } from "next/server";
import { getToken } from "next-auth/jwt";
import { keycloakEndSessionUrl } from "@/auth/options";

/**
 * Where to send the browser to end its Keycloak session too, after next-auth
 * has cleared its own cookie. Without this, "Sign in" would log straight back
 * in with the still-open Keycloak session.
 */
export async function GET(request: NextRequest) {
  const token = await getToken({ req: request });
  const params = new URLSearchParams({
    // Trailing slash: cr-web allows post-logout redirects to `${CR_WEB_URL}/*`.
    post_logout_redirect_uri: `${(process.env.NEXTAUTH_URL ?? request.nextUrl.origin).replace(/\/$/, "")}/`,
    client_id: process.env.KEYCLOAK_CLIENT_ID ?? "cr-web",
  });
  if (token?.idToken) params.set("id_token_hint", token.idToken);
  return NextResponse.json({ url: `${keycloakEndSessionUrl}?${params}` });
}
