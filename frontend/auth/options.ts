import type { NextAuthOptions } from "next-auth";
import type { JWT } from "next-auth/jwt";
import KeycloakProvider from "next-auth/providers/keycloak";

/**
 * Login with Keycloak (realm CARROT-REGISTRY, client cr-web).
 *
 * KEYCLOAK_ISSUER is the realm's public URL: the browser is sent there to log
 * in, this server uses it for discovery and the token endpoint, and it is the
 * `iss` of every token.
 */
const issuer = (process.env.KEYCLOAK_ISSUER ?? "").replace(/\/$/, "");

export const keycloakEndSessionUrl = `${issuer}/protocol/openid-connect/logout`;
/** Keycloak's account console, where users change their password and profile. */
export const keycloakAccountUrl = `${issuer}/account`;
const tokenUrl = `${issuer}/protocol/openid-connect/token`;

// Refresh a little before the access token expires, so a request made just
// before expiry doesn't reach the API with a dead token.
const REFRESH_MARGIN_SECONDS = 30;

const now = () => Math.floor(Date.now() / 1000);

/** Whether the access token is still good for at least REFRESH_MARGIN_SECONDS. */
export const isAccessTokenFresh = (token: JWT) =>
  now() < (token.expiresAt ?? 0) - REFRESH_MARGIN_SECONDS;

export async function refreshAccessToken(token: JWT): Promise<JWT> {
  try {
    const response = await fetch(tokenUrl, {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: new URLSearchParams({
        grant_type: "refresh_token",
        refresh_token: token.refreshToken ?? "",
        client_id: process.env.KEYCLOAK_CLIENT_ID ?? "",
        client_secret: process.env.KEYCLOAK_CLIENT_SECRET ?? "",
      }),
      cache: "no-store",
    });
    const refreshed = await response.json();
    if (!response.ok) throw refreshed;
    return {
      ...token,
      accessToken: refreshed.access_token,
      // Keycloak may rotate the refresh token; keep the old one if not.
      refreshToken: refreshed.refresh_token ?? token.refreshToken,
      idToken: refreshed.id_token ?? token.idToken,
      expiresAt: now() + refreshed.expires_in,
      error: undefined,
    };
  } catch (error) {
    // The Keycloak session has ended (logged out elsewhere, idle timeout):
    // carry on signed out rather than sending a token the API will refuse.
    console.warn("Could not refresh the Keycloak access token", error);
    return {
      ...token,
      accessToken: undefined,
      error: "RefreshAccessTokenError",
    };
  }
}

export const options: NextAuthOptions = {
  secret: process.env.NEXTAUTH_SECRET,
  session: { strategy: "jwt" },
  providers: [
    KeycloakProvider({
      clientId: process.env.KEYCLOAK_CLIENT_ID ?? "cr-web",
      clientSecret: process.env.KEYCLOAK_CLIENT_SECRET ?? "",
      issuer,
    }),
  ],
  callbacks: {
    async jwt({ token, account }) {
      // Sign-in: keep Keycloak's tokens in the (encrypted) session cookie.
      if (account) {
        return {
          ...token,
          accessToken: account.access_token,
          refreshToken: account.refresh_token,
          idToken: account.id_token,
          expiresAt: account.expires_at ?? now() + 300,
          error: undefined,
        };
      }
      if (!token.accessToken) return token;
      if (isAccessTokenFresh(token)) return token;
      return refreshAccessToken(token);
    },
    async session({ session, token }) {
      // Never copy Keycloak tokens here: next-auth serves this object to the
      // browser at /api/auth/session. Server code reads the token from the
      // encrypted cookie with getAccessToken() in auth/session.ts.
      session.error = token.error;
      if (!token.accessToken) session.user = undefined;
      return session;
    },
  },
};
