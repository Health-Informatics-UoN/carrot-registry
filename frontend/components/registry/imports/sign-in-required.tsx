import { SignInButton } from "@/components/auth/auth-buttons";

export function SignInRequired({ what }: { what: string }) {
  return (
    <div className="mx-auto max-w-md space-y-4 py-16 text-center">
      <h1 className="text-2xl font-semibold">Sign in to see {what}</h1>
      <p className="text-sm text-muted-foreground">
        Imports are visible to the person who uploaded them.
      </p>
      <SignInButton size="default" />
    </div>
  );
}
