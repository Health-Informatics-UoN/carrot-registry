import { Skeleton } from "@/components/ui/skeleton";

/** Placeholder while a mapping, mapping set or version page loads. */
export function DetailLoading() {
  return (
    <div
      className="mx-auto w-full max-w-4xl space-y-5 py-6"
      role="status"
      aria-label="Loading"
    >
      <Skeleton className="h-9 w-24" />
      <Skeleton className="h-6 w-48" />
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        {[0, 1, 2, 3, 4, 5].map((i) => (
          <div key={i} className="space-y-1">
            <Skeleton className="h-3 w-20" />
            <Skeleton className="h-5 w-3/4" />
          </div>
        ))}
      </div>
    </div>
  );
}
