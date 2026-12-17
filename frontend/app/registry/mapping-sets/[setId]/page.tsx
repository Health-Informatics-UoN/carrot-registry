import { cache, Suspense } from "react";
import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { DetailLoading } from "@/components/registry/detail-loading";
import {
  getMappingSetSeries,
  getMappingSetSeriesVersions,
} from "@/api/registry-read";
import { MappingSetSeriesDetails } from "@/components/registry/mapping-set-series-details";
import { describingVersion, orderVersions } from "@/lib/registry/format";
import { canUploadVersion } from "@/lib/registry/helper.server";

// Shared by generateMetadata and the page within one request.
const loadSeries = cache(async (setId: string) => {
  const series = await getMappingSetSeries(setId);
  if (!series) return null;
  const versions = orderVersions(
    series,
    await getMappingSetSeriesVersions(setId),
  );
  return { series, versions };
});

export async function generateMetadata({
  params,
}: {
  params: Promise<{ setId: string }>;
}): Promise<Metadata> {
  const { setId } = await params;
  const loaded = await loadSeries(setId);
  return {
    title: loaded
      ? `${describingVersion(loaded.series, loaded.versions)?.title ?? loaded.series.set_uri} — Carrot Mapping Registry`
      : "Mapping set — Carrot Mapping Registry",
  };
}

async function RegistryMappingSetDetailPageContent({
  params,
}: {
  params: Promise<{ setId: string }>;
}) {
  const { setId } = await params;
  const loaded = await loadSeries(setId);
  if (!loaded) notFound();

  const canUpload = await canUploadVersion(loaded.series);

  return (
    <MappingSetSeriesDetails
      series={loaded.series}
      versions={loaded.versions}
      canUploadVersion={canUpload}
    />
  );
}

// Reads the API per request, so it streams in behind a placeholder.
export default function RegistryMappingSetDetailPage(props: {
  params: Promise<{ setId: string }>;
}) {
  return (
    <Suspense fallback={<DetailLoading />}>
      <RegistryMappingSetDetailPageContent {...props} />
    </Suspense>
  );
}
