import Link from "next/link";
import { ExternalLink, Home } from "lucide-react";
import { Button } from "@/components/ui/button";
import { RESULTS_URL_KEYS } from "@/constants/mapping-registry";
import {
  EMPTY,
  describingVersion,
  formatDateTime,
  latestPublishedId,
} from "@/lib/registry/format";
import type { MappingSet, MappingSetSeries } from "@/types/mapping-registry";
import { Detail } from "./detail";
import { BackToResultsLink } from "./back-to-results-link";
import { MappingSetVersionsTable } from "./mapping-set-versions-table";
import { PublisherName } from "./publisher-name";
import { Tooltips } from "../core/Tooltips";
import { cn } from "@/lib/utils";
import { SssomUploadDialog } from "./upload/sssom-upload-dialog";

export function MappingSetSeriesDetails({
  series,
  versions,
  canUploadVersion,
}: {
  series: MappingSetSeries;
  /** The series' versions with full details, newest first. */
  versions: MappingSet[];
  /** Whether the caller may upload a new version of this (uploaded) set. */
  canUploadVersion: boolean;
}) {
  const latestId = latestPublishedId(series);
  const latest = versions.find((version) => version.id === latestId);
  const described = describingVersion(series, versions);
  const fromMapper = !!series.source_system;

  return (
    <div className="mx-auto w-full max-w-4xl space-y-5 py-6">
      <div className="flex items-center justify-between">
        <BackToResultsLink
          fallbackHref="/mapping-sets"
          sessionKey={RESULTS_URL_KEYS.mappingSets}
        />
        <Link href="/">
          <Button variant="secondary">
            <Home className="size-4" />
          </Button>
        </Link>
      </div>
      <div className="space-y-5">
        <div className="flex items-center justify-between">
          <h2 className="text-lg font-semibold">Mapping set details</h2>
          {/* Mapper decides who may open the scan report, so link for all. */}
          {series.source_url && (
            <Button asChild size="sm" variant="outline">
              <a href={series.source_url} target="_blank" rel="noreferrer">
                Source scan report in Carrot Mapper
                <ExternalLink className="size-4" />
              </a>
            </Button>
          )}
        </div>
        <dl className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <Detail label="Title" value={described?.title ?? series.set_uri} />
          {described?.description ? (
            <Detail label="Description" value={described.description} />
          ) : null}
          <Detail
            label="Published by"
            value={
              <PublisherName publisher={described?.publisher_detail ?? null} />
            }
          />
          <Detail
            label="Latest version"
            value={latest ? latest.set_version : EMPTY}
          />
          <Detail label="Versions" value={String(versions.length)} />
          <Detail
            label="Last published on"
            value={formatDateTime(latest?.published_at)}
          />
          <Detail label="Set ID" value={series.set_uri} />
        </dl>

        <div className="border-t pt-5">
          <div
            className={cn(
              "flex items-center",
              fromMapper ? "gap-1" : "justify-between",
            )}
          >
            <h2 className="text-lg font-semibold">Versions</h2>
            {/* A set published from Mapper gets new versions from its scan report there. */}
            {fromMapper ? (
              <Tooltips
                content="This is the list of versions of this mapping set. Go to the source scan report in Carrot Mapper to see the mapping rules that were used to create this mapping set or to publish a new version."
                side="top"
              />
            ) : (
              // A set uploaded from an SSSOM file gets new versions by
              // uploading another file, for those who may manage it.
              canUploadVersion && (
                <SssomUploadDialog
                  setUri={series.set_uri}
                  // A new version must be higher than every version,
                  // drafts and withdrawn ones included.
                  latestVersion={versions[0]?.set_version ?? null}
                />
              )
            )}
          </div>

          <MappingSetVersionsTable
            versions={versions}
            latestVersionId={latestId}
          />
        </div>
      </div>
    </div>
  );
}
