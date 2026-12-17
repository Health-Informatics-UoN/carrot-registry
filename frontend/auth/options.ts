import type { NextAuthOptions } from "next-auth";
import type { JWT } from "next-auth/jwt";
import KeycloakProvider from "next-auth/providers/keycloak";

/**
 * Login with Keycloak (realm CARROT-REGISTRY, client cr-web).
 *
 * KEYCLOAK_ISSUER is the realm's public URL: the browser is sent there to log
 * in, and it is the `iss` of every token. KEYCLOAK_INTERNAL_ISSUER, when set,
 * is the same realm as this server reaches it (e.g. from inside a container
 * network), for discovery and the token endpoint. In Azure and locally both
 * are the same public URL, so leave KEYCLOAK_INTERNAL_ISSUER unset there.
 */
const issuer = (process.env.KEYCLOAK_ISSUER ?? "").replace(/\/$/, "");
const internalIssuer = (
  process.env.KEYCLOAK_INTERNAL_ISSUER || issuer
).replace(/\/$/, "");

export const keycloakEndSessionUrl = `${issuer}/protocol/openid-connect/logout`;
/** Keycloak's account console, where users change their password and profile. */
export const keycloakAccountUrl = `${issuer}/account`;
const tokenUrl = `${internalIssuer}/protocol/openid-connect/token`;

// Refresh a little before the access token expires, so a request made just
// before expiry doesn't reach the API with a dead token.
const REFRESH_MARGIN_SECONDS = 30;

const now = () => Math.floor(Date.now() / 1000);

async function refreshAccessToken(token: JWT): Promise<JWT> {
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
      wellKnown: `${internalIssuer}/.well-known/openid-configuration`,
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
      if (now() < (token.expiresAt ?? 0) - REFRESH_MARGIN_SECONDS) return token;
      return refreshAccessToken(token);
    },
    async session({ session, token }) {
      session.accessToken = token.accessToken;
      session.error = token.error;
      if (!token.accessToken) session.user = undefined;
      return session;
    },
  },
};
