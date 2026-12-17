// Server-only settings, read at request time (App Service app settings), so
// one image serves uat and prod. Client components get them as props.

/** The CR API's base URL, e.g. http://api:8000 locally. */
export const apiUrl = (process.env.BACKEND_URL ?? "http://localhost:8100").replace(
  /\/$/,
  "",
);

/** Shown on the Registry Terms page for questions and takedown requests. */
export const registryContactEmail = () =>
  process.env.REGISTRY_CONTACT_EMAIL ?? "";

/** SSSOM uploads from the web app; on unless set to "false". */
export const sssomUploadsEnabled = () =>
  process.env.ENABLE_SSSOM_UPLOADS !== "false";
