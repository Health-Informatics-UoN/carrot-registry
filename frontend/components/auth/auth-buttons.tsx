"use client";

import { signIn, signOut } from "next-auth/react";
import { LogIn, LogOut } from "lucide-react";
import { Button } from "@/components/ui/button";

/** Sends the browser to Keycloak to log in (or register), then back here. */
export function SignInButton({
  label = "Sign in",
  callbackUrl,
  size = "sm",
}: {
  label?: string;
  callbackUrl?: string;
  size?: "sm" | "default" | "lg";
}) {
  return (
    <Button
      size={size}
      onClick={() =>
        signIn("keycloak", { callbackUrl: callbackUrl ?? window.location.href })
      }
    >
      <LogIn className="size-4" /> {label}
    </Button>
  );
}

/**
 * Clears the next-auth session, then ends the Keycloak session too, so the
 * next "Sign in" asks for credentials again.
 */
export function SignOutButton() {
  return (
    <Button
      size="sm"
      variant="ghost"
      onClick={async () => {
        const response = await fetch("/api/auth/federated-logout");
        const { url } = await response.json().catch(() => ({ url: "/" }));
        await signOut({ redirect: false });
        window.location.href = url ?? "/";
      }}
    >
      <LogOut className="size-4" /> Sign out
    </Button>
  );
}
