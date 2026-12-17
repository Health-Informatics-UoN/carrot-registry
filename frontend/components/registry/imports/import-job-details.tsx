import Link from "next/link";
import { AlertCircle, ArrowRight, TriangleAlert } from "lucide-react";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { formatDateTime, orDash } from "@/lib/registry/format";
import { mappingSetVersionHref } from "@/lib/registry/urls";
import type { RegistryImportJob, ValidationIssue } from "@/types/mapping-registry";
import { Detail } from "../detail";
import { ImportStatusBadge } from "./import-status-badge";

const ORIGINS: Record<string, string> = {
  SSSOM_UPLOAD: "SSSOM file upload",
  CARROT_DIRECT_PUBLISH: "Published from Carrot Mapper",
};

const issuePlace = (issue: ValidationIssue) =>
  [issue.line ? `Line ${issue.line}` : null, issue.column]
    .filter(Boolean)
    .join(" · ");

function Issues({ issues }: { issues: ValidationIssue[] }) {
  if (!issues.length) return null;
  return (
    <section className="space-y-2">
      <h3 className="font-semibold">Validation issues ({issues.length})</h3>
      <ul className="max-h-96 space-y-1.5 overflow-y-auto rounded-md border p-3">
        {issues.map((issue, index) => {
          const isError = issue.level === "error";
          const Icon = isError ? AlertCircle : TriangleAlert;
          return (
            <li key={`${issue.code}-${index}`} className="flex gap-2 text-sm">
              <Icon
                className={
                  isError
                    ? "mt-0.5 size-4 shrink-0 text-destructive"
                    : "mt-0.5 size-4 shrink-0 text-amber-600"
                }
              />
              <span>
                {issuePlace(issue) && (
                  <span className="font-mono text-xs text-muted-foreground">
                    {issuePlace(issue)}:{" "}
                  </span>
                )}
                {issue.message}
              </span>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

// Counts the worker recorded, e.g. {"mappings": 1200}, as label/value rows.
function statRows(stats: Record<string, unknown>) {
  return Object.entries(stats)
    .filter(([, value]) => typeof value === "number" || typeof value === "string")
    .map(([key, value]) => [key.replace(/_/g, " "), String(value)] as const);
}

export function ImportJobDetails({ job }: { job: RegistryImportJob }) {
  const stats = statRows(job.stats ?? {});
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <h1 className="text-2xl font-semibold">
            Import of version {orDash(job.set_version)}
          </h1>
          <ImportStatusBadge status={job.status} />
        </div>
        {job.mapping_set && (
          <Button asChild variant="outline">
            <Link
              href={mappingSetVersionHref(
                job.mapping_set.series,
                job.mapping_set.id,
              )}
            >
              View mapping set version <ArrowRight className="size-4" />
            </Link>
          </Button>
        )}
      </div>

      {job.status === "FAILED" && (
        <Alert variant="destructive">
          <AlertCircle />
          <AlertTitle>The import failed</AlertTitle>
          <AlertDescription>
            {job.error_message ||
              "The file could not be imported. Fix the issues below and upload it again."}
          </AlertDescription>
        </Alert>
      )}
      {job.status === "PENDING" && (
        <p className="text-sm text-muted-foreground">
          Waiting for the import worker. This page updates by itself.
        </p>
      )}
      {job.status === "RUNNING" && (
        <p className="text-sm text-muted-foreground">
          Validating and loading the file. Large files can take a few minutes;
          this page updates by itself.
        </p>
      )}

      <dl className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <Detail label="Mapping set" value={orDash(job.set_uri)} />
        <Detail label="Origin" value={ORIGINS[job.origin] ?? job.origin} />
        <Detail label="Submitted" value={formatDateTime(job.created_at)} />
        <Detail label="Started" value={formatDateTime(job.started_at)} />
        <Detail label="Finished" value={formatDateTime(job.finished_at)} />
        <Detail label="Import job ID" value={job.id} />
        {stats.map(([label, value]) => (
          <Detail key={label} label={label} value={value} />
        ))}
      </dl>

      <Issues issues={job.validation_issues ?? []} />
    </div>
  );
}
