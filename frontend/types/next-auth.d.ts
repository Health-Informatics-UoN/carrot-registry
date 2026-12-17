import "next-auth";
import "next-auth/jwt";

declare module "next-auth" {
  interface Session {
    /** Keycloak access token for the CR API; absent when signed out. */
    accessToken?: string;
    error?: "RefreshAccessTokenError";
  }
}

declare module "next-auth/jwt" {
  interface JWT {
    accessToken?: string;
    refreshToken?: string;
    idToken?: string;
    /** When accessToken expires, in epoch seconds. */
    expiresAt?: number;
    error?: "RefreshAccessTokenError";
  }
}
