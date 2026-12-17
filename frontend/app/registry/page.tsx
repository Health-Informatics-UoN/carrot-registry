import { Suspense } from "react";
import { getSession } from "@/auth/session";
import { sssomUploadsEnabled } from "@/constants";
import { RegistryLandingPage } from "@/components/registry/registry-landing-page";

async function Landing() {
  const session = await getSession();
  return (
    <RegistryLandingPage canUpload={!!session && sssomUploadsEnabled()} />
  );
}

export default function RegistryPage() {
  return (
    <Suspense fallback={<RegistryLandingPage canUpload={false} />}>
      <Landing />
    </Suspense>
  );
}
