import { Suspense } from "react";
import type { Metadata } from "next";
import Link from "next/link";
import { listMyImports } from "@/api/registry";
import { getSession } from "@/auth/session";
import { Button } from "@/components/ui/button";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import {
  ImportStatusBadge,
  isInFlight,
} from "@/components/registry/imports/import-status-badge";
import { RefreshWhileInFlight } from "@/components/registry/imports/refresh-while-in-flight";
import { SignInRequired } from "@/components/registry/imports/sign-in-required";
import { SssomUploadDialog } from "@/components/registry/upload/sssom-upload-dialog";
import { formatDateTime, orDash } from "@/lib/registry/format";
import { IMPORTS_PATH, importJobHref } from "@/lib/registry/urls";

export const metadata: Metadata = {
  title: "My imports — Carrot Mapping Registry",
};

const PAGE_SIZE = 20;

async function Imports({
  searchParams,
}: {
  searchParams: Promise<{ p?: string }>;
}) {
  if (!(await getSession())) return <SignInRequired what="your imports" />;
  const page = Math.max(1, Number((await searchParams).p) || 1);
  const imports = await listMyImports(page, PAGE_SIZE);
  const pages = Math.max(1, Math.ceil(imports.count / PAGE_SIZE));

  if (imports.count === 0) {
    return (
      <div className="rounded-lg border border-dashed px-6 py-12 text-center">
        <h2 className="font-semibold">You haven&apos;t uploaded anything yet</h2>
        <p className="mt-2 text-sm text-muted-foreground">
          Upload an SSSOM file to add a mapping set to the Registry.
        </p>
        <div className="mt-4">
          <SssomUploadDialog />
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-3">
      <RefreshWhileInFlight
        active={imports.results.some((job) => isInFlight(job.status))}
      />
      <div className="rounded-md border">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Status</TableHead>
              <TableHead>Mapping set</TableHead>
              <TableHead>Version</TableHead>
              <TableHead>Submitted</TableHead>
              <TableHead>Finished</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {imports.results.map((job) => (
              <TableRow key={job.id}>
                <TableCell>
                  <Link href={importJobHref(job.id)}>
                    <ImportStatusBadge status={job.status} />
                  </Link>
                </TableCell>
                <TableCell className="max-w-md truncate">
                  <Link
                    href={importJobHref(job.id)}
                    className="hover:underline"
                  >
                    {orDash(job.set_uri)}
                  </Link>
                </TableCell>
                <TableCell>{orDash(job.set_version)}</TableCell>
                <TableCell>{formatDateTime(job.created_at)}</TableCell>
                <TableCell>{formatDateTime(job.finished_at)}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
      {pages > 1 && (
        <div className="flex items-center justify-end gap-2 text-sm">
          <span className="text-muted-foreground">
            Page {page} of {pages}
          </span>
          <Button asChild variant="outline" size="sm" disabled={page <= 1}>
            <Link
              href={`${IMPORTS_PATH}?p=${page - 1}`}
              aria-disabled={page <= 1}
              className={page <= 1 ? "pointer-events-none opacity-50" : ""}
            >
              Previous
            </Link>
          </Button>
          <Button asChild variant="outline" size="sm">
            <Link
              href={`${IMPORTS_PATH}?p=${page + 1}`}
              aria-disabled={page >= pages}
              className={page >= pages ? "pointer-events-none opacity-50" : ""}
            >
              Next
            </Link>
          </Button>
        </div>
      )}
    </div>
  );
}

export default function ImportsPage({
  searchParams,
}: {
  searchParams: Promise<{ p?: string }>;
}) {
  return (
    <div className="mx-auto w-full max-w-5xl space-y-5 py-6">
      <div>
        <h1 className="text-2xl font-semibold">My imports</h1>
        <p className="text-sm text-muted-foreground">
          SSSOM files you uploaded and the progress of their import.
        </p>
      </div>
      <Suspense
        fallback={<p className="text-sm text-muted-foreground">Loading…</p>}
      >
        <Imports searchParams={searchParams} />
      </Suspense>
    </div>
  );
}
