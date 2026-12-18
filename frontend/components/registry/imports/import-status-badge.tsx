import { CheckCircle2, Clock, Loader2, XCircle } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import type { ImportJobStatus } from "@/types/mapping-registry";

const STATUS: Record<
  ImportJobStatus,
  { label: string; icon: typeof Clock; className: string }
> = {
  PENDING: { label: "Queued", icon: Clock, className: "text-muted-foreground" },
  RUNNING: {
    label: "Importing",
    icon: Loader2,
    className: "text-orange-600 border-orange-600 [&_svg]:animate-spin",
  },
  SUCCEEDED: {
    label: "Succeeded",
    icon: CheckCircle2,
    className: "text-success border-success",
  },
  FAILED: {
    label: "Failed",
    icon: XCircle,
    className: "text-destructive border-destructive",
  },
};

export function ImportStatusBadge({ status }: { status: ImportJobStatus }) {
  const { label, icon: Icon, className } = STATUS[status];
  return (
    <Badge variant="outline" className={cn("gap-1", className)}>
      <Icon className="size-3.5" />
      {label}
    </Badge>
  );
}

export const isInFlight = (status: ImportJobStatus) =>
  status === "PENDING" || status === "RUNNING";
