# Plan: Split Carrot Registry (CR) out of Carrot Mapper

## Context

CR currently lives inside Mapper:

- **Backend:** the Django app `app/api/registry`.
- **Import pipeline:** an Airflow DAG at `app/airflow/dags/registry_import_dag.py` plus `libs/registry_import/*`.
- **Frontend:** Next.js pages under `app/(public)/registry` and `components/registry`.

It shares Mapper's database, its Django users (password login with a self-signed JWT, not Keycloak), its Airflow and its storage. We want CR to be a self-contained service with:

- its own repository, Docker images and Azure Bicep deployment;
- its own database (`cr`) on the same Postgres flexible server;
- Keycloak for login;
- its own import worker instead of Airflow.

A Carrot user should have **one account** for both apps. So, before the Mapper integration, Mapper also moves from Django users to Keycloak, in a realm `CARROT` shared with CR. Existing Django users are moved into it with their current passwords (phase 3.5, details in `auth-merge-plan.md`).

Mapper users must still be able to publish a scan report straight to CR. Mapper authenticates with a service account and sends the user's Keycloak `sub`. CR records the publisher as that user's CR `Account`, so they can manage the sets Mapper published for them from CR. Storage (the `registry-sssom` container) is reused as it is.

**Decisions already made:**

- Mapper calls CR with a Keycloak service account and identifies the acting user by Keycloak `sub`.
- Keycloak: a new shared realm `CARROT` (`CARROT-DEV` for dev, `CARROT-UAT` for uat) on the existing Keycloak server, used by both CR and Mapper. Mapper's Airflow stays on its own `CARROT-MAPPER` realm.
- Existing Mapper users are moved to Keycloak with their Django password hashes (`pbkdf2-sha256`), so nobody needs to reset their password.
- Imports run on CR's own worker, without Airflow.
- CR moves to a new GitHub repository.

## Delivery order and how releases flow

**Timescale**: This WP (technical side) should be done before Phase 2 of CoFind.
**Domain**: Use the default Azure App Service domain for uat and prod first. Then use the custom domains for official release.
**Monitoring**: Use status monitor (Upptime bot). Add the domains to track into https://github.com/Health-Informatics-UoN/carrot-status. Also use Azure analytics/logs/alerts.

**Two separate mechanisms for CR:**

- **Bicep creates the infrastructure.** It's run **by hand**, rarely: once each to create dev, uat and prod, and again only when an app's configuration changes. It is not part of CI.
- **GitHub Actions ships the code** (the same pattern as Mapper's `release.yml` → `deploy.test.yml` / `deploy.production.yml`):
  1. **Every merge to `main`:** `release.yml` builds and pushes the `backend` and `frontend` images. On success it triggers `deploy.uat.yml` (`on: workflow_run`), which runs `azure/webapps-deploy` with publish profiles to put the new images on the **dev** `api`, `worker` and `web` apps, then the **uat** ones. `build-and-deploy-dev.yml` is started by hand to put a branch on dev before it is merged.
  2. **Prod:** `deploy.production.yml` is started by hand (`workflow_dispatch`) with a release tag. It checks the images exist, needs approval through the `production` environment, and deploys the same three apps.

So uat always runs the latest `main`, and prod gets an approved release.

Creating uat in phase 0 shows these problems on day one, not at cutover.

| Phase                               | Code                                                                                        | Infra (by hand)                                                                                                                                              | Done when                                                                                                          |
| ----------------------------------- | ------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------ |
| **0. Foundation**                   | New repo, an empty Django app with `/health`, Dockerfiles, `release.yml` + `deploy.uat.yml` | Run Bicep for **uat**. Work through the README checklist for uat: DB, storage, Key Vault, the `CARROT-REGISTRY` realm (replaced by the shared `CARROT-UAT` realm in phase 3.5), app settings, publish-profile secrets | A merge to `main` lands on uat automatically, and the uat api reaches Postgres, blob storage and the Keycloak JWKS |
| **1. Port the backend**             | Registry app, `Publisher`/`Account`, JWT auth, integration endpoints                        | —                                                                                                                                                            | Ported tests pass, and migrations run on uat at startup                                                            |
| **2. Worker**                       | `run_import_worker` + the ported import modules                                             | Worker app settings (`REGISTRY_IMPORT_MAX_ACTIVE_RUNS`)                                                                                                      | An SSSOM upload on uat imports end to end                                                                          |
| **3. Frontend**                     | CR Next.js with Keycloak login                                                              | uat custom domain + managed certificate                                                                                                                      | Login, browse, upload and import-status pages work on uat                                                          |
| **3.5. Unified auth** (`auth-merge-plan.md`) | Shared realm file `CARROT-realm.json`; rename the `cr-web`/`cr-api`/`cr-admin` names in CR code and config to `carrot-registry-*`; Mapper `KeycloakJWTAuthentication`, `Profile.keycloak_sub`, next-auth `KeycloakProvider`, OIDC `/admin`, `migrate_users_to_keycloak` command; `AUTH_PROVIDER` / `LEGACY_DJANGO_AUTH` flags | Create realms `CARROT-DEV`, `CARROT-UAT` and `CARROT` with SMTP; move CR dev and Mapper dev to `CARROT-DEV` first, then recreate CR uat on `CARROT-UAT`; `carrot-mapper-web`, `carrot-mapper-api`, `carrot-mapper-admin-oidc` and `carrot-mapper-user-migrator` clients; `KEYCLOAK_*` settings on Mapper | Mapper and CR log in with the same account; existing Mapper users sign in with their old password; tested on dev before merging, then rehearsed on uat with a copy of prod users |
| **4. Mapper integration**           | `cr_client`, `registry_publish` DAG, `REGISTRY_MODE` flag; publisher sent by Keycloak `sub` | `mapper-test` service client in the shared realm; `CR_*` settings on Mapper's test environment                                                               | Mapper test publishes to CR uat, and the publishing user can manage the set from CR                                |
| **5. Prod environment + rehearsal** | `import_from_mapper` command (users mapped by `Profile.keycloak_sub`), `deploy.production.yml` | Run Bicep for **prod**. README checklist for prod                                                                                                         | Migration rehearsed on uat with a copy of prod registry data; uat signed off                                       |
| **6. Cutover, then clean up**       | §6 runbook                                                                                  | —                                                                                                                                                            | —                                                                                                                  |

## What currently ties CR to Mapper (each one must be cut)

| Coupling                                                                                                                     | Where                                                                                   | Replacement                                                                                                 |
| ---------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------- |
| Foreign keys to `auth_user`: `ImportJob.submitted_by`, `Series.publisher`, `MappingSet.publisher`, `MappingSet.withdrawn_by` | `registry/models.py:155,219,278,314`                                                    | A CR `Publisher` / `Account` model (see §2)                                                                 |
| Foreign keys to `mapping.ScanReport`: `source_scan_report` on Series and Set                                                 | `models.py:227,286`                                                                     | Plain fields `source_system`, `source_ref` (the scan report uuid) and `source_url`                          |
| The reserved set-URI check looks up `mapping_scanreport`                                                                     | `validation.py:526`, `airflow …/queries.py:85`, `full_validate_and_load_checks.py:1131` | Reserve the namespace by caller: only Mapper clients may use `https://carrot.ac.uk/registry/mapping-sets/*` |
| Direct publish builds the SSSOM file **inside the registry DAG** from `mapping_*`, `omop.*`, `auth_user`, `users_profile`    | `prepare_source.py:64-126`, `rules_export/*`                                            | Mapper builds the file and uploads it to CR (see §3)                                                        |
| The DAG writes `notifications_notification`                                                                                  | `libs/notifications.py:66-107`, `finalize.py:47`, `on_failure.py:89`                    | CR shows job status on its own pages. Mapper polls the job and writes its own notification                  |
| `ScanReportPermissionMixin`, `CanEditOrAdmin`, `activity_log`                                                                | `views.py:4,100`, `services.py:6,16`                                                    | Stay in Mapper, on Mapper's publish proxy view                                                              |
| `files/views.py:11` imports `latest_published_set_metadata` for the SSSOM rules export                                       | Mapper                                                                                  | Mapper calls CR's public read API by `set_uri`, with a short timeout and a fallback                         |
| Airflow trigger                                                                                                              | `services/worker_service.py:123`                                                        | CR worker (see §4)                                                                                          |
| Admin = `is_staff`                                                                                                           | `registry/permissions.py:32`                                                            | Keycloak realm role `carrot-registry-admin`                                                                              |
| Django user login (dj-rest-auth + self-signed simplejwt), so CR and Mapper users are separate accounts                       | Mapper `authn/*`, `config/settings.py:203-294`, `next-client-app/auth/options.ts`        | Shared Keycloak realm `CARROT`. Mapper keeps `auth_user` as a local copy linked by `Profile.keycloak_sub` (phase 3.5) |

The import validation and load code itself is already self-contained. Apart from the scan report lookup, it reads and writes only `registry_*` tables.

---

## 1. New repo: `carrot-registry`

- Extract with history using `git filter-repo`. Keep these paths:
  - `app/api/registry`
  - `app/api/test/test_registry_*`
  - `registry_test_helper.py`
  - `app/airflow/dags/libs/registry_import`
  - `app/airflow/test/test_registry_import_*`
  - `libs/rules_export/sssom.py`, which the validation checks use
  - the registry frontend paths

  Then restructure into the layout below.

- Layout:
  ```
  backend/           Django project (config/, registry/, accounts/, importer/)
  frontend/          Next.js (registry pages + upload + import status)
  infra/             main.bicep + modules/, params/*.bicepparam
  keycloak/          CARROT-realm.json, the shared CR + Mapper realm (no secrets; secrets come from env at import)
  .github/workflows  release.yml (reuse health-informatics-uon/workflows), deploy.uat.yml (dev + uat), build-and-deploy-dev.yml, deploy.production.yml
  docker-compose.yml local dev: pg + keycloak + rustfs/azurite + api + worker + web
  ```
- Copy these small Mapper utilities rather than depending on Mapper:
  - `services/storage_service.py` (Azure/S3)
  - `api/paginations.CustomPagination`
- **Migrations:** start again with one `0001_initial` that matches today's schema at `0012`, plus the identity and source changes. Keep `pg_trgm` (from `0005`) and the seed reference data (from `0002`, `0010`, `0011`). Keep table names `registry_*` so the data copy is a straight one.

## 2. Auth and identity (shared Keycloak realm `CARROT`)

The realm is shared by CR and Mapper, so a Carrot user has one account. Mapper's side of it (login, user migration, `/admin`) is phase 3.5, described in `auth-merge-plan.md`.

**Realm** (`keycloak/CARROT-realm.json`, the canonical file; Mapper keeps a minimal dev copy):

> The CR code and config still use the old names `cr-web`, `cr-api` and `cr-admin`. They are renamed to the names below in phase 3.5 (see `auth-merge-plan.md` §1), when the realm is recreated.

- Self-registration with email verification, since anyone with an account may upload. SMTP is configured.
- User profile attributes: `orcid` (user-editable, with the ORCID pattern validator) and `mapper_user_id` (admin-only, set by the user migration).
- Realm roles: `carrot-registry-admin` and `carrot-mapper-admin`.
- Clients:
  - `carrot-registry-web`: confidential, standard flow. Used by next-auth's `KeycloakProvider`.
  - `carrot-registry-api`: the audience. An audience mapper adds `carrot-registry-api` to `carrot-registry-web` tokens.
  - `carrot-mapper-web`: Mapper's login client, confidential, standard flow, PKCE. It adds the `carrot-mapper-api` audience. It must not start with `mapper-`, because CR treats that prefix as a service client.
  - `carrot-mapper-api`: Mapper's API audience.
  - `carrot-mapper-admin-oidc`: the Django `/admin` session login in Mapper.
  - `carrot-mapper-user-migrator`: a service account with `realm-management: manage-users`, used only for the user migration and disabled afterwards.
  - `mapper-<instance>`, e.g. `mapper-central`: confidential, service account only, client role `publish-on-behalf`. Create one per Mapper deployment, so local Mappers can publish later too.
- An `orcid` protocol mapper puts the claim in `carrot-registry-web` and `carrot-mapper-web` tokens.
- Secrets are injected at import time. Never commit them; the Mapper realm file currently commits one at line 854, which is removed and rotated in phase 3.5.

**CR backend:**

- `accounts/authentication.py`: a DRF `KeycloakJWTAuthentication` built on PyJWT `PyJWKClient`. It caches the JWKS and checks `iss`, `aud=carrot-registry-api` and `exp`.
  - **Human tokens:** create or update the `Account` on first use (sub, email, name, ORCID stored as a profile field).
  - **Service tokens:** `azp` must be a `mapper-*` client with `publish-on-behalf`.
- **Model:** add `Publisher(id, kind[account|external], account FK null, source_system, external_username, display_name, orcid)`. All four former user foreign keys point at `Publisher`.
  - `publisher_name()` and the `mine` filter switch to `Publisher`.
  - Ordering by `publisher__username` becomes `publisher__display_name`.
  - **Mapper users on the shared realm are `account` publishers.** Mapper sends the user's Keycloak `sub`, and CR resolves it to that person's `Account`. If they haven't logged in to CR yet, the `Account` is pre-created with `sub` set, and `sync_account` finds it by sub on their first CR login. So a set published from Mapper belongs to the same account the person uses in CR.
  - **`external` publishers are only for Mapper instances on other realms** (e.g. local Mappers) and for legacy users with no Keycloak account. An `account` and an `external` publisher can share a name. They are different publishers and are never matched by name. The read API returns `publisher_detail {name, kind, source_system, orcid}` next to `publisher`, and the UI shows where a publisher comes from ("Carrot account" or "<system> user"), plus their ORCID iD when known.
- **Permissions** (port `registry/permissions.py`):
  - Admin is the `carrot-registry-admin` role.
  - Owner checks compare `Publisher.account`. This covers sets published from Mapper, so their owners can manage them from CR.
  - A `mapper-*` service client acting for a user (`acting_sub`) may manage that user's `account` publisher's sets. Mapper itself enforces `CanEditOrAdmin` on the scan report before calling.
  - For `external` publishers, only the same `source_system` client may manage.

## 3. Publishing from Mapper (service account, user identified by Keycloak `sub`)

**New CR integration endpoints:** `/api/v2/registry/integrations/`, service tokens only.

- `GET series?source_ref=<sr_uuid>` returns the next versions and the latest job. This replaces `next_versions()` (`services.py:167`).
- `POST imports/` takes a multipart SSSOM file plus JSON fields:
  - `origin=CARROT_DIRECT_PUBLISH`
  - `source_ref` and `source_url`
  - `release_type`, `title`, `description`, `license`, `status`
  - `terms_version`
  - `publisher {sub, username, display_name, orcid}`. `sub` comes from Mapper's `Profile.keycloak_sub` and resolves to an `account` publisher. Without `sub` (a Mapper on another realm), CR falls back to an `external` publisher keyed by `(client, username)`.

  CR does the version bump, the in-flight and duplicate checks, and the advisory lock per `set_uri`. These move from `submit_direct_publish` (`services.py:188-317`). The service-client upload size limit is configurable separately.

- `GET imports/<id>/`
- `POST versions/<id>/publish|withdraw` with `acting_sub` (`acting_username` as the fallback for `external` publishers)

**Mapper changes** (in this repo):

- `app/api/registry/` becomes a thin `cr_client` app:
  - A Keycloak client-credentials token cache.
  - `ScanReportRegistryPublishView`, kept at the same URL so the frontend is unchanged. It keeps `ScanReportPermissionMixin` and the activity log, and creates a Mapper `RegistryPublishRequest(scan_report, user, cr_job_id, status)`.
- A new Airflow DAG `registry_publish` replaces direct publish inside `registry_import`. It reuses the existing `prepare_source.py` rules-export code, and runs:
  1. build the SSSOM TSV (it reads `mapping_*` and `omop.*` locally, which is fine because this is Mapper);
  2. upload it to CR's `integrations/imports/` with the service token, including `users_profile.keycloak_sub`, `auth_user.username` and `users_profile.orcid`;
  3. wait for the CR job with a deferrable or reschedule sensor;
  4. write a Mapper notification using the existing `libs/notifications.py` helpers.
- `files/views.py:166-185` reads set metadata from CR's public API instead.
- Frontend:
  - The sidebar "Mapping Registry" item becomes an external link to `CR_URL`.
  - `next.config` gets a 301 redirect `/registry/:path*` → `${CR_URL}/registry/:path*`. This keeps existing set URIs under `carrot.ac.uk/registry/mapping-sets/…` resolving.
  - The publish dialog stays as it is.
  - SSSOM upload moves to CR only.
- Feature flag `REGISTRY_MODE=embedded|external`, so Mapper can switch over at cutover and switch back if needed.

## 4. Import worker (replaces Airflow):

The import is sequential SQL work inside Postgres: parse, COPY into staging, validate, then INSERT…SELECT into terms and mappings. Its run time depends on the database, not the orchestrator. The DAG runs its 5 steps one after another with no parallel work, so Airflow adds scheduler and task start-up delay (seconds per task) and XCom overhead, but no speed-up.

What Airflow does give us, and how CR keeps it:

- **Run history and UI:** `ImportJob` already stores status, issues, stats and timestamps, and a CR page `/registry/imports/<id>` shows them. That page is missing today, so currently the failure notifications point at a 404.
- **Concurrency limit:** `REGISTRY_IMPORT_MAX_ACTIVE_RUNS` becomes the worker's concurrency setting.
- **Retries and stuck jobs:** use a lease. The worker sets `locked_until` and keeps renewing it while it runs. Jobs whose lease has expired go back to PENDING up to N attempts. The existing `REGISTRY_IMPORT_STALE_PENDING_SECONDS` logic is reused.

**Design:**

- `ImportJob` is the queue. A management command `manage.py run_import_worker` claims jobs with `SELECT … FOR UPDATE SKIP LOCKED`. It wakes on `LISTEN cr_import`, which the API fires with NOTIFY on commit, so a job starts within about a second rather than at Airflow's polling interval. It also polls every 30s as a fallback.
- It runs the ported steps in the same order: validate_params → prepare_source (upload path only) → full_validate_and_load → finalize, with on_failure on error.
- Port each module with only light changes:
  - `ClientSidePostgresHook` becomes a psycopg connection.
  - The Airflow storage hooks become `StorageService`.
  - XCom becomes the job's fields.
- Run it as its own Container App with min 1 replica, sized for large files (e.g. 2 vCPU / 4 GiB). Check memory use against the largest existing import.

## 5. Bicep: see "Task: CR App Service Bicep (uat + prod)" below. It replaces the earlier Container Apps example.

## 6. Data migration and cutover

1. **Before cutover:** phase 3.5 is live in Mapper prod: Mapper logs in through the `CARROT` realm, and every migrated user has `Profile.keycloak_sub`. CR uat and prod are deployed and tested. Register the `mapper-<env>` clients. Deploy Mapper with `REGISTRY_MODE=embedded` and the new code behind the flag.
2. **Freeze:**
   - Turn off publishing and upload in Mapper with the flag.
   - Wait until no `registry_importjob` is PENDING or RUNNING.
   - Mapper's `/registry` stays readable.
3. **Export** from the Mapper DB:
   - `pg_dump --data-only -t 'registry_*'`
   - an export of the referenced users: `SELECT u.id, username, email, first/last name, p.orcid, p.keycloak_sub` for every user id in the four FK columns and in `importjob.submitted_by`
   - a scan report export of `id, uuid` for the referenced `source_scan_report_id`s

   Restore all of these into a `legacy` schema in the `cr` database.

4. **Transform:** `manage.py import_from_mapper`, idempotent, all in one transaction.
   - Copy the tables with `INSERT … SELECT`, **keeping UUID primary keys** so URLs and set IDs stay the same, and reset sequences.
   - Turn user ids into `Publisher` rows:
     - Every user with a `keycloak_sub` (all migrated Mapper users, whether they published from a scan report or uploaded SSSOM) becomes an `Account` with that `sub`, and an `account` publisher. They already have a Keycloak account, so no set-password emails are needed, and their sets are theirs on their first CR login.
     - Fallback, only for a user the phase 3.5 migration skipped (no `keycloak_sub`): an `account` publisher waiting to be claimed by verified email on first CR login.
   - Turn `source_scan_report_id` into `source_ref=uuid` and `source_url`.
5. **Verify:** compare row counts per table, check a sample of mapping checksums, and run smoke tests:
   - download an existing version (blob keys are unchanged, because storage is reused);
   - run a search;
   - do a test direct publish from Mapper to CR.
6. **Switch over:** set Mapper `REGISTRY_MODE=external` and turn on the `/registry` redirect (from Mapper, point to "/" of CR). Re-enable publishing.
7. **Clean up** after a retention period, i.e., one month after the release:
   - remove the registry app models and migrations from Mapper (a migration that drops the `registry_*` tables);
   - remove `registry_import` from Mapper's Airflow;
   - remove the `registry-sssom` container creation from `automatic_queue_and_containers_creation.py`;
   - stop Mapper's write access to the container.

   Keep the notification types so existing notifications still display.

**Rollback before step 7:** This should not happen. If there are any serious problems, we should fix them ASAP for CR.

## Critical files

The files for phase 3.5 (unified auth) are listed in `auth-merge-plan.md`.

**Mapper:**

- `app/api/registry/{models,services,views,permissions,validation}.py`
- `app/api/files/views.py`
- `app/api/services/worker_service.py`
- `app/api/config/settings.py`
- `app/airflow/dags/registry_import_dag.py`
- `libs/registry_import/prepare_source.py`
- `libs/notifications.py`
- `app/next-client-app/components/core/menuItems.tsx`
- `next.config.js`
- `api/registry.ts`

**Ported to the CR repo:**

- everything under `app/api/registry`
- `libs/registry_import/*`
- `libs/rules_export/sssom.py`
- `services/storage_service.py`
- the registry frontend: `app/(public)/registry/**`, `components/registry/**`, `SssomUploadForm`, `lib/registry/**`, `types/mapping-registry.ts`

## Verification

- **CR unit and integration tests:**
  - Port `test_registry_{imports,lifecycle,publish,read,upload}.py`, plus `test_registry_import_{db,validate}.py` rewritten for the worker.
  - Add tests for JWT auth: a valid human token, a service token with and without `publish-on-behalf`, and wrong `aud` or `iss`.
  - Add tests for `Publisher` ownership and for the reserved namespace.
  - Add tests for integration publishes with `sub`: the `Account` is pre-created or reused, and the person can manage the set after logging in to CR. Also test the `external` fallback with no `sub`.
- **Unified auth (phase 3.5):** see the Verification section of `auth-merge-plan.md`.
- **Worker:**
  - Two workers must never claim the same job.
  - An expired lease puts the job back in the queue.
  - Compare import timings with the current Airflow run on the largest real SSSOM file.
- **Local end-to-end** with `docker compose` running both stacks:
  - log in to CR through Keycloak and upload an SSSOM file;
  - publish a scan report from Mapper, then check the publisher is the user's Carrot account and the Mapper notification arrives; log in to CR as the same user and check they can manage that set;
  - withdraw a version from Mapper.
- **Load testing**: Run load tests on the CR API and web app to ensure it can handle the expected traffic/load. Test with the largest SSSOM file and the most concurrent users.
- **Bicep:** run `az bicep build` and `az deployment group what-if` against uat, then deploy uat and run the migration runbook on uat with a copy of the production registry tables before the real cutover.

---

# Task: CR App Service Bicep (uat + prod)

## Context

CR runs on App Service like Mapper, not on Container Apps.

**In scope for Bicep:** only the web apps (api, web, worker), their system identity, and safe platform settings.

**Managed by hand, and only documented:** Keycloak, storage, Key Vault and access to it, secrets and app settings, the database, and custom domains/certificates.

The app names come out as `carrot-registry-uat-api`, `carrot-registry-prod-web`, and so on.

## Files (in `infra/`)

```
infra/
  main.bicep                      # the 3 CR web apps for one environment
  modules/container-webapp.bicep  # one Linux container web app (used for api, worker, web)
  params/uat.bicepparam
  params/prod.bicepparam
  README.md                       # deploy commands + manual setup checklist
```

These files use placeholders, because the repo is public. The real plan id can come from a GitHub environment variable that overrides the placeholder: `-p appServicePlanId=$PLAN_ID`.
Read the README for more details.

---

# Notes

## Worker tech

The worker is plain Python inside the CR Django codebase. It needs no new infrastructure: no Celery, no Redis, no Airflow.

- **Same image as the api.** It runs as `python manage.py run_import_worker`, a Django management command, so it shares the models, settings, `StorageService` and DB config.
- **The queue is Postgres itself.** The `registry_importjob` table already holds every job. The worker claims the next PENDING job with `SELECT … FOR UPDATE SKIP LOCKED`, which is atomic, so two workers never take the same job.
  - **Waking up:** the API runs `NOTIFY cr_import` on commit and the worker `LISTEN`s, so a job starts within about a second. A 30s poll is the fallback.
- **Import code:** the existing `libs/registry_import/*` modules are ported nearly as they are. They are already plain Python and SQL (`csv` parsing, `COPY` into staging, `INSERT … SELECT`). The Airflow hook becomes a `psycopg` connection, and XCom becomes fields on the job.
- **Concurrency:** up to `REGISTRY_IMPORT_MAX_ACTIVE_RUNS` jobs run at once, each in its own child process (`concurrent.futures.ProcessPoolExecutor`). A crash or memory spike then kills only that job.
- **Robustness:** a lease (`locked_until`) is renewed while a job runs. Jobs whose lease expires because the container restarted go back to PENDING, up to N attempts. Shutdown on SIGTERM is clean, so App Service restarts and deploys don't lose work.
- **Health:** a tiny `http.server` thread answers `/health` on port 8000. App Service needs a container to answer HTTP, otherwise it restarts it.
- **Libraries:** Django and psycopg only, which are already dependencies.

## Requirements on the CR images (for the CR code work, not the Bicep)

- **Entrypoint.** The backend entrypoint must run `"$@"` when arguments are given; today it ignores them. The default (no arguments) runs migrate and then gunicorn. With arguments it skips migrations and runs them, so the worker doesn't race the api on migrations.
- **Worker health endpoint.** App Service restarts a container that doesn't answer HTTP on `WEBSITES_PORT`. `run_import_worker` must therefore serve a tiny `/health` on port 8000 alongside the import loop.
- **API health endpoint.** The api exposes `/health`.

## Verification

1. `az bicep build -f infra/main.bicep` and `az bicep lint`, with no warnings.
2. In the UAT resource group, run `what-if`: it should show only the 3 sites plus their 2 credential policies each.
3. Deploy UAT. Do the README checklist for UAT. Then check:
   - `/health` returns 200 on api and worker;
   - `/registry` loads on web;
   - Keycloak login works;
   - an SSSOM upload imports.
4. **App settings survive a redeploy.** Set the app settings, then run `create` again with the same tag and confirm with `az webapp config appsettings list` that nothing was removed. App Service has been known to drop app settings that aren't declared when `siteConfig` is redeployed. If that happens, switch the module to merge the existing settings: `union(existing.list('appsettings').properties, {})` in a `sites/config 'appsettings'` resource, guarded for the first deploy.
5. Redeploy with a new `imageTag` and check that `linuxFxVersion` changes and the apps restart on the new image.
6. Repeat for prod, using a release tag.
