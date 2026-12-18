import { Suspense } from "react";
import { getSession } from "@/auth/session";
import { RegistryListPage } from "@/components/registry/registry-list-page";

// Reading is public; signed-in users can also list their own sets.
async function MappingSets() {
  const session = await getSession();
  return <RegistryListPage view="sets" signedIn={!!session} />;
}

export default function RegistryMappingSetsPage() {
  return (
    <Suspense fallback={null}>
      <MappingSets />
    </Suspense>
  );
}
