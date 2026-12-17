import Link from "next/link";
import { History, Layers, Route } from "lucide-react";
import { Button } from "@/components/ui/button";
import { IMPORTS_PATH } from "@/lib/registry/urls";
import { SssomUploadDialog } from "./upload/sssom-upload-dialog";

export function RegistryLandingActions({ canUpload }: { canUpload: boolean }) {
  return (
    <div className="flex flex-wrap items-start justify-center gap-2 pt-5">
      <Link href="/registry/mappings">
        <Button size="lg" variant="secondary">
          <Route className="size-4" /> All mappings
        </Button>
      </Link>
      <Link href="/registry/mapping-sets">
        <Button size="lg" variant="secondary">
          <Layers className="size-4" /> All mapping sets
        </Button>
      </Link>
      {canUpload && (
        <>
          <SssomUploadDialog />
          <Link href={IMPORTS_PATH}>
            <Button size="lg" variant="ghost">
              <History className="size-4" /> My imports
            </Button>
          </Link>
        </>
      )}
    </div>
  );
}
