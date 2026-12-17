"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { toast } from "sonner";

import {
  getInFlightSssomImports,
  getSssomImportJob,
  type PublishStatus,
  type RegistryPublishJob,
} from "@/api/registry";
import { importJobHref, mappingSetVersionHref } from "@/lib/registry/urls";
import { IN_FLIGHT_STATUS_POLL_INTERVAL_MS } from "@/constants/mapping-registry";

const isInFlight = (job: RegistryPublishJob) =>
  job.status === "PENDING" || job.status === "RUNNING";

// Statuses that won't change by polling again.
const isRefusal = (status?: number) =>
  status === 401 || status === 403 || status === 404;

/**
 * A tracked job as the API reports it now:
 * - `job`: loaded.
 * - `gone`: the API refused it (signed out, no access, not found). Waiting
 *   won't change that, so stop tracking.
 * - `unavailable`: couldn't be loaded this time (network, server error); keep
 *   waiting.
 */
type JobLookup =
  | { kind: "job"; job: RegistryPublishJob }
  | { kind: "gone" }
  | { kind: "unavailable" };

/**
 * The caller's newest upload already in flight when a page loads (e.g. after
 * a reload, or one started in another tab), of `setUri` when given.
 */
async function inFlightJob(
  setUri: string | null,
): Promise<RegistryPublishJob | null> {
  const uploads = await getInFlightSssomImports();
  return uploads.find((job) => !setUri || job.set_uri === setUri) ?? null;
}

async function currentJob(jobId: string): Promise<JobLookup> {
  const result = await getSssomImportJob(jobId);
  if (result.ok) return { kind: "job", job: result.job };
  return isRefusal(result.status) ? { kind: "gone" } : { kind: "unavailable" };
}

/**
 * Tracks an in-flight SSSOM upload to the Registry. On an uploaded set's
 * page, `setUri` is that set, so only uploads of it are followed.
 *
 * Picks up a publish that is already in flight when the page loads (e.g.
 * after a reload, or one started in another tab). Polls
 * while a publish is in flight, toasting its outcome once the import job
 * finishes.
 *
 * Returns the in-flight job (null when idle) and `track`, which starts
 * tracking a job the user has just queued, with the status they asked for.
 */
export function useRegistryPublishJob(setUri?: string) {
  const router = useRouter();
  const [job, setJob] = useState<RegistryPublishJob | null>(null);

  // The status asked for when the job was queued here; unknown for a job
  // picked up after a reload, as the API doesn't return it.
  const requestedStatus = useRef<PublishStatus | null>(null);

  const targetKey = setUri ?? null;

  useEffect(() => {
    let active = true;
    inFlightJob(targetKey)
      .then((found) => {
        // Don't replace a job queued here while this was loading.
        if (active && found) setJob((tracked) => tracked ?? found);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [targetKey]);

  const jobId = job?.import_job_id;

  useEffect(() => {
    if (!jobId) return;
    let active = true;

    const poll = async () => {
      if (document.hidden) return;
      const lookup: JobLookup = await currentJob(jobId).catch(
        () => ({ kind: "unavailable" }) as const,
      );
      if (!active) return;
      // Keep waiting if the job couldn't be loaded this time.
      if (lookup.kind === "unavailable") return;
      // Stop if there is no job to follow, or the API won't show it.
      if (lookup.kind === "gone") {
        toast.warning("Could not follow the import's progress.", {
          description: "See My imports for its outcome.",
        });
        setJob(null);
        return;
      }
      const latest = lookup.job;

      if (isInFlight(latest)) {
        setJob(latest);
        return;
      }

      if (latest.import_job_id === jobId) {
        if (latest.status === "SUCCEEDED") {
          const { series, mapping_set: mappingSetId } = latest;
          const isDraft = requestedStatus.current === "DRAFT";
          toast.success(
            isDraft
              ? `Version ${latest.set_version} saved as a draft in the Registry.`
              : requestedStatus.current === "PUBLISHED"
                ? `Version ${latest.set_version} published to the Registry.`
                : `Version ${latest.set_version} added to the Registry.`,
            {
              description: isDraft
                ? "Review it, then publish it from its page in the Registry."
                : undefined,
              // Link to the new version once the import has created it.
              ...(series && mappingSetId
                ? {
                    duration: 10_000,
                    action: {
                      label: "View",
                      onClick: () =>
                        router.push(
                          mappingSetVersionHref(series, mappingSetId),
                        ),
                    },
                  }
                : {}),
            },
          );
          // Re-render server data, e.g. a set's versions table, to show it.
          router.refresh();
        } else {
          toast.error(`Importing version ${latest.set_version} failed.`, {
            // An upload's reason is written for its submitter.
            description: latest.error_message || undefined,
            duration: 10_000,
            action: {
              label: "Details",
              onClick: () => router.push(importJobHref(latest.import_job_id)),
            },
          });
        }
      }
      setJob(null);
    };

    const interval = setInterval(poll, IN_FLIGHT_STATUS_POLL_INTERVAL_MS);
    document.addEventListener("visibilitychange", poll);

    return () => {
      active = false;
      clearInterval(interval);
      document.removeEventListener("visibilitychange", poll);
    };
  }, [jobId, router]);

  const track = useCallback(
    (queued: RegistryPublishJob, status: PublishStatus) => {
      requestedStatus.current = status;
      setJob(queued);
    },
    [],
  );

  return { job, track };
}
