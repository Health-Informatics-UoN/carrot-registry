# Carrot Registry web app

Next.js (App Router, Cache Components) app for browsing the Registry,
uploading SSSOM files and following their imports. It is ported from Carrot
Mapper's `app/(public)/registry` pages.

- **Login:** next-auth's Keycloak provider, client `cr-web` of realm
  CARROT-REGISTRY (`auth/options.ts`). The access token, whose audience is
  `cr-api`, is refreshed with the refresh token and sent to the API as
  `Authorization: Bearer …` from the server only (`lib/api/request.ts`,
  `app/api/registry/*`). Sign-out also ends the Keycloak session
  (`app/api/auth/federated-logout`).
- **Pages:** `/registry` (home, also served at `/`, the App Service health
  check), `mappings`, `mapping-sets`, `mapping-sets/[setId]`,
  `.../versions/[versionId]`, `mappings/[id]`, `terms`, and for signed-in users
  `imports` and `imports/[id]` (import status and validation issues).
- Pages that read the session or the API render inside `<Suspense>`, which
  Cache Components requires.

## Settings

Read at request time, so one image serves uat and prod.

| Setting                    | Example                                         |
| -------------------------- | ----------------------------------------------- |
| `BACKEND_URL`              | `https://carrot-registry-uat-api.azurewebsites.net` |
| `KEYCLOAK_ISSUER`          | `https://auth.example.org/realms/CARROT-REGISTRY` |
| `KEYCLOAK_INTERNAL_ISSUER` | Local only: `http://keycloak:8080/realms/CARROT-REGISTRY` |
| `KEYCLOAK_CLIENT_ID`       | `cr-web`                                        |
| `KEYCLOAK_CLIENT_SECRET`   | Key Vault reference                             |
| `NEXTAUTH_URL`             | The app's public URL                            |
| `NEXTAUTH_SECRET`          | Key Vault reference                             |
| `ENABLE_SSSOM_UPLOADS`     | Optional; `false` hides uploads                 |

`REGISTRY_CONTACT_EMAIL` is read when the image is built (the terms page is
prerendered).

## Develop

See the repo's README, "Frontend without Docker". Checks CI runs:

```bash
npm run lint
npm run build
```
