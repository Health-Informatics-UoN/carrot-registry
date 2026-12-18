import { Suspense } from "react";
import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { ArrowLeft } from "lucide-react";
import { getImportJob } from "@/api/registry";
import { getSession } from "@/auth/session";
import { Button } from "@/components/ui/button";
import { ImportJobDetails } from "@/components/registry/imports/import-job-details";
import { isInFlight } from "@/components/registry/imports/import-status-badge";
import { RefreshWhileInFlight } from "@/components/registry/imports/refresh-while-in-flight";
import { SignInRequired } from "@/components/registry/imports/sign-in-required";
import { IMPORTS_PATH } from "@/lib/registry/urls";

export const metadata: Metadata = {
  title: "Import — Carrot Mapping Registry",
};

async function ImportJob({ params }: { params: Promise<{ id: string }> }) {
  if (!(await getSession())) return <SignInRequired what="this import" />;
  const { id } = await params;
  const job = await getImportJob(id);
  if (!job) notFound();
  return (
    <>
      <RefreshWhileInFlight active={isInFlight(job.status)} />
      <ImportJobDetails job={job} />
    </>
  );
}

export default function ImportJobPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  return (
    <div className="mx-auto w-full max-w-4xl space-y-5 py-6">
      <Button asChild variant="ghost" size="sm" className="-ml-3">
        <Link href={IMPORTS_PATH}>
          <ArrowLeft className="size-4" /> My imports
        </Link>
      </Button>
      <Suspense
        fallback={<p className="text-sm text-muted-foreground">Loading…</p>}
      >
        <ImportJob params={params} />
      </Suspense>
    </div>
  );
}
