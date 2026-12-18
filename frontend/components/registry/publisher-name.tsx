import { Badge } from "@/components/ui/badge";
import { EMPTY, orDash, orcidId, publisherOrigin } from "@/lib/registry/format";
import type { PublisherDetail } from "@/types/mapping-registry";

/**
 * A publisher's name with where they come from, so a Registry account and a
 * Carrot Mapper user of the same name never look like the same person. Their
 * ORCID iD, when known, is the way to tell people apart across systems.
 */
export function PublisherName({
  publisher,
}: {
  publisher: PublisherDetail | null;
}) {
  if (!publisher) return <>{EMPTY}</>;
  const orcid = orcidId(publisher.orcid);
  return (
    <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
      <span>{orDash(publisher.name)}</span>
      <Badge
        variant={publisher.kind === "EXTERNAL" ? "secondary" : "outline"}
        className="whitespace-nowrap font-normal"
      >
        {publisherOrigin(publisher)}
      </Badge>
      {orcid && (
        <a
          href={`https://orcid.org/${orcid}`}
          target="_blank"
          rel="noreferrer"
          className="font-mono text-xs text-muted-foreground hover:text-foreground hover:underline"
          aria-label={`ORCID iD ${orcid}`}
        >
          ORCID {orcid}
        </a>
      )}
    </div>
  );
}
