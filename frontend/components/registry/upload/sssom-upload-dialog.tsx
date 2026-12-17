"use client";

import { useState } from "react";
import { CloudUpload, Loader2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useRegistryPublishJob } from "@/lib/hooks/useRegistryPublishJob";
import type { PublishStatus, RegistryPublishJob } from "@/api/registry";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { SssomUploadForm } from "./SssomUploadForm";
import { cn } from "@/lib/utils";

type Props = {
  /** On an uploaded set's page: upload a new version of this set. */
  setUri?: string;
  latestVersion?: string | null;
};

/**
 * Dialog for uploading an SSSOM file to the Registry: as a new mapping set,
 * or (with `setUri`) as a new version of a set the caller uploaded. The
 * file's metadata gives its title, version and licence.
 */
export function SssomUploadDialog({ setUri, latestVersion }: Props) {
  const [open, setOpen] = useState(false);

  // The upload in flight, if any; the button stays disabled until it finishes.
  const { job: importingJob, track } = useRegistryPublishJob(setUri);

  const onPublished = (job: RegistryPublishJob, status: PublishStatus) => {
    track(job, status);
    setOpen(false);
  };

  const isNewVersion = !!setUri;

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button
          type="button"
          size={isNewVersion ? "default" : "lg"}
          variant="outline"
          className={cn(
            "text-foreground",
            !!importingJob &&
              "cursor-not-allowed text-orange-600 border-orange-600",
          )}
          disabled={!!importingJob}
          aria-busy={!!importingJob}
        >
          {importingJob ? (
            <>
              <Loader2 className="size-4 animate-spin" />
              Importing v{importingJob.set_version}...
            </>
          ) : (
            <>
              <CloudUpload className="size-4" />
              {isNewVersion ? "Upload New Version" : "Upload SSSOM Mappings"}
            </>
          )}
        </Button>
      </DialogTrigger>

      <DialogContent
        className="
          max-h-[calc(100svh-2rem)] max-w-[calc(100%-2rem)] overflow-y-auto sm:max-w-3xl
          data-[state=open]:slide-in-from-right-full
          data-[state=closed]:slide-out-to-right-full
        "
      >
        <DialogHeader className="border-b border-border pb-5 text-left">
          <DialogTitle>
            {isNewVersion
              ? "Upload a New Version to Registry"
              : "Upload SSSOM Mappings to Registry"}
          </DialogTitle>
          <DialogDescription className="break-words pt-2 text-sm">
            {isNewVersion ? (
              <>
                Upload an SSSOM file as a new version of this mapping set. Its
                mapping_set_id must be this set&apos;s, and its version higher
                than the latest.{" "}
                <span className="font-bold">
                  Its earlier versions stay in the Registry.
                </span>
              </>
            ) : (
              <>
                Upload an SSSOM file to the Carrot Mapping Registry. Its title,
                version and licence are read from the file.{" "}
                <span className="font-bold">
                  It is published as a new mapping set.
                </span>
              </>
            )}
          </DialogDescription>
        </DialogHeader>

        {/* Remounting on open resets unsaved form state for each session. */}
        {open && (
          <SssomUploadForm
            setUri={setUri}
            latestVersion={latestVersion}
            onCancel={() => setOpen(false)}
            onPublished={onPublished}
          />
        )}
      </DialogContent>
    </Dialog>
  );
}
