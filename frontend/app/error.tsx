"use client";

import Link from "next/link";
import { Button } from "@/components/ui/button";

export default function Error({
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <div className="space-y-4 py-16 text-center">
      <h2 className="text-3xl font-semibold">Something went wrong</h2>
      <p className="text-sm text-muted-foreground">
        The Registry service may be unavailable. Please try again.
      </p>
      <Button variant="outline" onClick={() => reset()}>
        Try again
      </Button>
      <Button variant="ghost" asChild>
        <Link href="/registry">Return to the Registry</Link>
      </Button>
    </div>
  );
}
