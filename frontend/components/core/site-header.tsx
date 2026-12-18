import { Suspense } from "react";
import Link from "next/link";
import { keycloakAccountUrl } from "@/auth/options";
import { getSession } from "@/auth/session";
import { SignInButton } from "@/components/auth/auth-buttons";
import { ThemeToggle } from "./theme-toggle";
import { UserMenu } from "./UserMenu";
import { Home } from "lucide-react";
import Image from "next/image";

const NAV = [
  { href: "/mappings", label: "Mappings" },
  { href: "/mapping-sets", label: "Mapping sets" },
  { href: "/terms", label: "Terms" },
  // TODO: Add documentation link
  // { href: "/documentation", label: "Documentation" },
];

async function Account() {
  const session = await getSession();
  if (!session) return <SignInButton />;
  return (
    <UserMenu
      name={session.user?.name}
      email={session.user?.email}
      accountUrl={keycloakAccountUrl}
    />
  );
}

export function SiteHeader() {
  return (
    <header className="border-b">
      <div className="mx-auto flex h-14 w-full max-w-[1800px] items-center justify-between gap-4 px-4 md:px-8">
        <nav className="flex items-center gap-5">
          <Link href="/">
            <Image src="/icons/icon.svg" alt="Logo" width={32} height={32} />
          </Link>
          {NAV.map((item) => (
            <Link
              key={item.href}
              href={item.href}
              className="hidden text-sm text-foreground hover:text-muted-foreground sm:inline"
            >
              {item.label}
            </Link>
          ))}
        </nav>
        <div className="flex items-center gap-2">
          <Suspense fallback={<div className="h-8" />}>
            <Account />
          </Suspense>
          <ThemeToggle />
        </div>
      </div>
    </header>
  );
}
