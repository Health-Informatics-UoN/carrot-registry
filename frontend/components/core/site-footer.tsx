import Link from "next/link";
import { REGISTRY_TERMS_PATH } from "@/constants/mapping-registry";

export function SiteFooter() {
  const version = process.env.APP_VERSION || "dev";
  const commit = (process.env.GIT_SHA || "").slice(0, 7);
  return (
    <footer className="border-t">
      <div className="mx-auto flex w-full max-w-[1800px] flex-wrap items-center justify-between gap-2 px-4 py-4 text-xs text-muted-foreground md:px-8">
        <Link href={"https://www.nottingham.ac.uk/"}>
          <img
            className="dark:hidden w-[200px]"
            src="/logos/UoN-light.png"
            alt="UoN Logo"
          />
          <img
            className="hidden dark:block w-[200px]"
            src="/logos/UoN-dark.png"
            alt="UoN Logo"
          />
        </Link>
        <span className="flex gap-4">
          <Link href={REGISTRY_TERMS_PATH} className="hover:text-foreground">
            Registry Terms
          </Link>
          <span>
            Version {version}
            {commit && ` (${commit})`}
          </span>
        </span>
      </div>
    </footer>
  );
}
