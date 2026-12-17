"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { IN_FLIGHT_STATUS_POLL_INTERVAL_MS } from "@/constants/mapping-registry";

/**
 * Re-renders the page's server data every few seconds while `active`, so an
 * import's status updates without a reload. Paused while the tab is hidden.
 */
export function RefreshWhileInFlight({ active }: { active: boolean }) {
  const router = useRouter();
  useEffect(() => {
    if (!active) return;
    const refresh = () => {
      if (!document.hidden) router.refresh();
    };
    const interval = setInterval(refresh, IN_FLIGHT_STATUS_POLL_INTERVAL_MS);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      clearInterval(interval);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [active, router]);
  return null;
}
