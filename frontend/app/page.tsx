// Placeholder until the registry pages move here (phase 3 of migration-plan.md).
// App Service polls "/" as this app's health check, so keep it cheap.
export default function Home() {
  const version = process.env.APP_VERSION || "dev";
  const commit = (process.env.GIT_SHA || "").slice(0, 7);
  return (
    <main>
      <h1>Carrot Registry</h1>
      <p>Coming soon.</p>
      <p>
        <small>
          Version {version}
          {commit && ` (${commit})`}
        </small>
      </p>
    </main>
  );
}
