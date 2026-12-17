import Link from "next/link";
import { Button } from "@/components/ui/button";

export default function NotFound() {
  return (
    <div className="space-y-4 py-16 text-center">
      <h2 className="text-3xl font-semibold">404 Not Found</h2>
      <p>We could not find that page.</p>
      <Button asChild variant="ghost">
        <Link href="/registry">Return to the Registry</Link>
      </Button>
    </div>
  );
}
