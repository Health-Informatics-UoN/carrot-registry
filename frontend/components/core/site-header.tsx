import { Suspense } from "react";
import Link from "next/link";
import { getSession } from "@/auth/session";
import { SignInButton, SignOutButton } from "@/components/auth/auth-buttons";
import { IMPORTS_PATH } from "@/lib/registry/urls";

const NAV = [
  { href: "/registry/mappings", label: "Mappings" },
  { href: "/registry/mapping-sets", label: "Mapping sets" },
];

async function Account() {
  const session = await getSession();
  if (!session) return <SignInButton />;
  return (
    <div className="flex items-center gap-2">
      <Link
        href={IMPORTS_PATH}
        className="text-sm text-muted-foreground hover:text-foreground"
      >
        Import history
      </Link>
      <span
        className="hidden max-w-48 truncate text-sm font-medium sm:inline"
        title={session.user?.email ?? undefined}
      >
        {session.user?.name || session.user?.email}
      </span>
      <SignOutButton />
    </div>
  );
}

export function SiteHeader() {
  return (
    <header className="border-b">
      <div className="mx-auto flex h-14 w-full max-w-[1800px] items-center justify-between gap-4 px-4 md:px-8">
        <nav className="flex items-center gap-5">
          <Link href="/registry" className="font-semibold">
            <span className="text-carrot-brand">Carrot</span> Registry
          </Link>
          {NAV.map((item) => (
            <Link
              key={item.href}
              href={item.href}
              className="hidden text-sm text-muted-foreground hover:text-foreground sm:inline"
            >
              {item.label}
            </Link>
          ))}
        </nav>
        <Suspense fallback={<div className="h-8" />}>
          <Account />
        </Suspense>
      </div>
    </header>
  );
}
