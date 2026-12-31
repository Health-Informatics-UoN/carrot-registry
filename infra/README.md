# Carrot Registry Infrastructure

**Two separate jobs, as in Mapper.** The commands below are for uat; for dev, use `infra/params/dev.bicepparam`.

```bash
az deployment group what-if -g <rg> -f infra/main.bicep -p infra/params/uat.bicepparam -p imageTag=<tag> appServicePlanId=<plan-id>
az deployment group create  -g <rg> -f infra/main.bicep -p infra/params/uat.bicepparam -p imageTag=<tag> appServicePlanId=<plan-id>
```

`imageTag` here is the image the apps start with. When re-running Bicep on a live environment, pass the tag that is **currently deployed** (`az webapp config container show -n <app> -g <rg>`). Otherwise Bicep rolls the apps back to an older image.

- **Releases: GitHub Actions**, the same as Mapper's `deploy.test.yml` and `deploy.production.yml`. The CR repo gets `deploy.uat.yml` (dev, then uat, on every merge to `main`), `build-and-deploy-dev.yml` (a branch to dev, by hand) and `deploy.production.yml`. For each environment they run `azure/webapps-deploy` three times:
  - `api` and `worker` both deploy the backend image;
  - `web` deploys the frontend image.

  Publish profiles are stored as GitHub environment secrets, and app names as variables:
  - variables: `CR_API_NAME`, `CR_WORKER_NAME`, `CR_WEB_NAME`
  - secrets: `CR_API_PUBLISH_PROFILE`, `CR_WORKER_PUBLISH_PROFILE`, `CR_WEB_PUBLISH_PROFILE`

**Manual setup checklist** (one-time per environment; tick each for dev, uat, then prod):

1. **Resource group and plan.** Choose the Linux plan. Dev and UAT should not share prod Mapper's `dare-apps` plan, so their load can't affect prod. Decide whether prod CR shares `carrot` or gets its own plan. After the first Bicep deploy, download each app's publish profile (`az webapp deployment list-publishing-profiles --xml -n <app> -g <rg>`). Store it as a GitHub environment secret (`dev` / `uat` / `production`), along with the app-name variables.
2. **Database** on the existing PG flexible server:
   - `CREATE DATABASE cr_dev` / `cr_uat` / `cr`
   - dev only: a branch's migrations stay in `cr_dev` after `main` is deployed again. If they conflict, drop and recreate `cr_dev`
   - a login role per environment that owns only that database
   - check that `pg_trgm` is in `azure.extensions`
3. **Storage.** Prod reuses the existing `registry-sssom` container. Dev and UAT each get their own container (e.g. `registry-sssom-dev`, `registry-sssom-uat`) so test imports never touch prod files. Give the **api and worker** identities (`principalId` outputs) Storage Blob Data Contributor on the container, or use a connection string from Key Vault.
4. **Key Vault.** Add the secrets: DB password, `SECRET_KEY`, `NEXTAUTH_SECRET`, the Keycloak `cr-web` client secret, and the storage connection string if one is used. Give each app's `principalId` the Key Vault Secrets User role. Reference the secrets from app settings as `@Microsoft.KeyVault(SecretUri=…)`.
5. **Keycloak** realm `CARROT-REGISTRY` (a separate `-DEV` / `-UAT` realm for dev and uat). The auth merge replaces these with the shared realms `CARROT-DEV`, `CARROT-UAT` and `CARROT`; see `auth-merge-plan.md`:
   - client `cr-web`, with redirect URI `https://<web-host>/api/auth/callback/keycloak`
   - audience `cr-api`
   - client `mapper-<env>` (service account + `publish-on-behalf`); its secret goes into the matching Mapper environment
6. **App settings** (`az webapp config appsettings set`):
   - **api and worker:** `WEBSITES_PORT=8000`, `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `SECRET_KEY`, `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`, `STORAGE_TYPE=azure` + storage settings, `REGISTRY_SSSOM_CONTAINER`, `KEYCLOAK_ISSUER`, `KEYCLOAK_AUDIENCE=cr-api`
   - **worker also:** `REGISTRY_IMPORT_MAX_ACTIVE_RUNS`
   - **worker, optional (defaults in `backend/config/settings.py`):** `REGISTRY_IMPORT_MAX_ISSUES` (1000), `REGISTRY_IMPORT_MAX_ATTEMPTS` (4), `REGISTRY_IMPORT_RETRY_DELAY_SECONDS` (60), `REGISTRY_IMPORT_LEASE_SECONDS` (300), `REGISTRY_IMPORT_TIMEOUT_SECONDS` (3600), `REGISTRY_IMPORT_POLL_SECONDS` (30), `REGISTRY_IMPORT_STALE_PENDING_SECONDS` (3600)
   - **api, optional (defaults in `backend/config/settings.py`):** `KEYCLOAK_WEB_CLIENTS` (`cr-web`), `KEYCLOAK_SERVICE_CLIENT_PREFIX` (`mapper-`), `KEYCLOAK_PUBLISH_ROLE` (`publish-on-behalf`), `KEYCLOAK_ADMIN_ROLE` (`cr-admin`), `REGISTRY_UPLOAD_MAX_BYTES` (30 MB), `REGISTRY_INTEGRATION_UPLOAD_MAX_BYTES` (200 MB), `REGISTRY_IMPORT_STALE_PENDING_SECONDS` (3600), `REGISTRY_TRIGRAM_THRESHOLD` (0.5)
   - **web:** `WEBSITES_PORT=3000`, `BACKEND_URL=https://<api-host>`, `NEXTAUTH_URL`, `NEXTAUTH_SECRET`, `KEYCLOAK_ISSUER`, `KEYCLOAK_CLIENT_ID=cr-web`, `KEYCLOAK_CLIENT_SECRET`
   - **optional:** `APPLICATIONINSIGHTS_CONNECTION_STRING`
7. **Custom domains and certificates.** Proposed names: `registry.carrot.ac.uk` → web, `api.registry.carrot.ac.uk` → api (production), `uat.registry.carrot.ac.uk` → web, `uat.api.registry.carrot.ac.uk` → api (uat). For each: add a CNAME and an `asuid` TXT record, then add an App Service managed certificate and bind it in the portal or CLI. This stays out of Bicep, because a hostname binding in Bicep would reset the SSL binding on every deploy.
8. **Mapper side.** Point Mapper's `CR_URL`/`CR_API_URL` and the `mapper-<env>` client credentials at this environment.
