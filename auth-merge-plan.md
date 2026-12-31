# Phase 3.5: One Carrot account (Mapper moves to Keycloak, shared realm with CR)

> This phase sits between phase 3 (Frontend) and phase 4 (Mapper integration) of `migration-plan.md`. Phase 4 builds on it.

## Context

Phase 3 of the split is done. CR logs people in with Keycloak (realm `CARROT-REGISTRY`, client `cr-web` (renamed to `carrot-registry-web` in this phase), `accounts/authentication.py`). Mapper still uses Django users: a dj-rest-auth login, self-signed HS512 simplejwt tokens and a next-auth `CredentialsProvider`. With two auth systems:

- a Carrot user has two accounts;
- a CR login can't own the sets Mapper published for that user. Those sets are EXTERNAL publishers (`mapper-*`, username), and `owned_publishers` gives them only to the service client.

Goal: both apps log in through **one shared Keycloak realm**. Existing Django users are moved into it **with their current passwords**. Phase 4 then publishes from Mapper as a real Account, identified by Keycloak `sub`.

**Is it feasible? Yes, and the risk is low.** The reasons:

- Mapper's permission checks (`mapping/permissions.py`), its 17 FK/M2M columns to `auth_user` and the Airflow SQL that writes user ids all use local integer ids. We keep `auth_user` as a local copy of each user and only swap the login step, so no permission data moves.
- Tests use `force_authenticate` (86 calls), so the auth swap barely touches them.
- Keycloak's built-in `pbkdf2-sha256` provider can import Django's default `pbkdf2_sha256` hashes, so nobody has to reset their password.
- CR prod isn't live yet. The realm design is still cheap to change.
- Mapper already runs Keycloak 26.7 (for Airflow), so this adds no new infrastructure.

**Decisions (agreed):**

- New shared realm `CARROT` (plus `CARROT-DEV` and `CARROT-UAT`). CR's dev and uat realms are recreated. The auth merge is tested on dev first. Airflow stays on `CARROT-MAPPER`, which is ops only and out of scope.
- Any verified realm account can sign in to Mapper. A local `auth_user` is created on first login, and they see nothing until someone adds them to a project.
- Password hashes are imported.
- Django `/admin` logs in through Keycloak OIDC. `is_staff`/`is_superuser` come from the realm role `carrot-mapper-admin`.

## 1. Realm `CARROT` (canonical file in the CR repo)

Replace `carrot-registry/keycloak/CARROT-REGISTRY-realm.json` with `keycloak/CARROT-realm.json`. It keeps the same `${VAR}` secret injection.

- **Settings kept from CR:** self-registration, verifyEmail, login with email, no duplicate emails, brute-force protection. Display name "Carrot", plus SMTP placeholders (needed for verification and reset emails).
- **User profile:** an `orcid` attribute (user-editable, with the ORCID pattern validator), plus a hidden admin-only `mapper_user_id`.
- **Realm roles:** `carrot-registry-admin` (formerly `cr-admin`) and the new `carrot-mapper-admin`.
- **Clients:**
  - `carrot-registry-web` and `carrot-registry-api`: the former `cr-web` and `cr-api`, renamed (the realm is recreated anyway).
  - **`carrot-mapper-web`** (new): confidential, standard flow, PKCE. Redirect `${CM_WEB_URL}/api/auth/callback/keycloak`. Audience mapper adds `carrot-mapper-api`. It must not start with `mapper-`, because CR treats that prefix as a service client.
  - **`carrot-mapper-api`** (new): bearer-only audience.
  - **`carrot-mapper-admin-oidc`** (new): confidential, for the Django `/admin` session login.
  - `mapper-<env>`: unchanged service accounts.
  - **`carrot-mapper-user-migrator`** (new): service account with `realm-management: manage-users`. It is used only by the migration command and is disabled after cutover.
- **Protocol mapper** `orcid` → token claim on `carrot-registry-web` and `carrot-mapper-web`. This also fixes CR, which reads `orcid` today but never receives it.
- **Mapper repo:** a minimal dev copy `realm-config/CARROT-realm.json` (carrot-mapper-web, carrot-mapper-api, carrot-mapper-admin, a dev user), imported by Mapper's existing Keycloak service. Standalone Mapper dev then works without the CR stack. `Carrot-Mapper.json` stays for Airflow.
- **Mapper repo cleanup (same PR):** remove the committed `CARROT-AIRFLOW` secret (`realm-config/Carrot-Mapper.json:854`) in favour of `${VAR}` injection, and rotate it on deployed servers.

**CR repo changes for this phase:** config, plus renaming the old `cr-*` client and role names.

- `KEYCLOAK_ISSUER` → `…/realms/CARROT` in `.env.example`, `docker-compose.yml`, `infra/README.md` and the frontend `.env.example`.
- Recreate the dev realm as `CARROT-DEV`, then the uat realm as `CARROT-UAT`.
- Rename `cr-web` → `carrot-registry-web`, `cr-api` → `carrot-registry-api` and `cr-admin` → `carrot-registry-admin` in the settings defaults (`backend/config/settings.py`), `accounts/{authentication,models,permissions,schema}.py`, `registry/{permissions,integration_views}.py`, `tests/test_authentication.py`, `frontend/auth/options.ts`, `frontend/app/api/auth/federated-logout/route.ts`, both `.env.example` files and the READMEs.
- Otherwise no logic changes: `sync_account` already reads `orcid` and verified email.

## 2. Mapper backend (`app/api`)

**New `authn/keycloak.py`: `KeycloakJWTAuthentication`.** Port CR's `backend/accounts/authentication.py`, which covers the PyJWKClient cache, the RS256/iss/aud/exp/azp checks and the 30s leeway.

- Accept `azp` in `KEYCLOAK_WEB_CLIENTS` (`carrot-mapper-web`).
- Resolve the user: look up `Profile.keycloak_sub` first.
  - If no row matches, create a `User` (username = `preferred_username`, email only if verified, names) plus its Profile (the existing `post_save` signal creates it), and set the sub.
  - If that username already belongs to an **unlinked** Django user, **refuse and log it**. Never link by name, because that would allow account takeover. After the migration every existing user is already linked by sub, so this only catches users the migration skipped.
- Sync on each login, writing only when something changed:
  - email, first and last name, `Profile.orcid` (only when the claim isn't blank);
  - `is_staff`/`is_superuser` = `carrot-mapper-admin` in `realm_access.roles`.
  - Don't rewrite `username` for linked users: Keycloak lowercases usernames, and Mapper displays the original.

**Rest of the backend:**

- **Model:** `users/models.py` Profile gets `keycloak_sub = CharField(unique, null)`. This is a small table, so a normal migration is fine.
- **Settings** (`config/settings.py`):
  - add `KEYCLOAK_ISSUER`, `KEYCLOAK_AUDIENCE=carrot-mapper-api`, `KEYCLOAK_WEB_CLIENTS=carrot-mapper-web`, `KEYCLOAK_ADMIN_ROLE=carrot-mapper-admin`, and an optional `KEYCLOAK_JWKS_URL` (an internal URL for Docker, when `iss` is `localhost`);
  - `DEFAULT_AUTHENTICATION_CLASSES` becomes `[KeycloakJWTAuthentication, SessionAuthentication]`;
  - add `pyjwt[crypto]`.
- **Transition window only:** keep simplejwt `JWTAuthentication` second in the list, behind `LEGACY_DJANGO_AUTH=true`, so the old frontend can be rolled back.
- **Django admin:** add `mozilla-django-oidc` against client `carrot-mapper-admin-oidc`, with a backend subclass that matches the user on `sub` (the same function as above) and applies `carrot-mapper-admin`. `/admin/login` redirects to Keycloak.
- **Remove at cleanup (after the transition window):**
  - packages: dj-rest-auth, allauth (both apps, middleware `settings.py:100`), simplejwt, `rest_framework.authtoken`;
  - `authn/urls.py` routes `register/` (open to anyone today), `login/`, `token/*` and `password/reset/`, and `authn/views.py`;
  - `SIGNING_KEY`, `SIMPLE_JWT`, `REST_AUTH`, `ACCOUNT_*`;
  - `default_super_user` and its entrypoint call. The first admin becomes a Keycloak user with `carrot-mapper-admin`.
  - Before removing `TokenAuthentication`, check that no external client uses DRF tokens (the legacy `AZ_FUNCTION_USER` path, `mapping/permissions.py:31`).
- **Kept:** `user/me/` and the user list and filter endpoints (the sharing pickers list local `auth_user`, so people appear after their first login or after the migration).

## 3. Mapper frontend (`app/next-client-app`)

- **`auth/options.ts`:** replace `CredentialsProvider` with CR's Keycloak setup. Copy `carrot-registry/frontend/auth/options.ts` (refresh 30s before expiry, rotated refresh token, `RefreshAccessTokenError`).
  - In the `jwt` callback, on sign-in, call `user/me/` with the new access token and store `token.user = {pk, username, email}`. Then `types/next-auth.d.ts`, `session.token.user` checks and `user.pk` users stay unchanged.
- **Header:** `Authorization: JWT` → `Bearer` in the 4 places: `lib/api/request.ts:25-31`, `app/api/download/[scan_report_id]/[file_id]/route.ts`, and the two `app/api/registry/*` routes.
- **Logout:** copy CR's `app/api/auth/federated-logout/route.ts` and use it in `auth/logout-button.tsx`.
- **Pages:**
  - `app/(public)/accounts/login/page.tsx` keeps its route, but becomes a "Sign in with your Carrot account" button that calls `signIn("keycloak")`.
  - `app/(protected)/password-reset/page.tsx` and `api/password-reset.ts` → a link to `${KEYCLOAK_ISSUER}/account`.
- **Env:** `KEYCLOAK_ISSUER`, `KEYCLOAK_CLIENT_ID=carrot-mapper-web`, `KEYCLOAK_CLIENT_SECRET`.
- **Transition flag:** `AUTH_PROVIDER=keycloak|credentials` picks the provider, for rollback. Remove it at cleanup.

## 4. User migration: `manage.py migrate_users_to_keycloak` (Mapper)

The command is idempotent, has `--dry-run`, and writes a CSV report. It uses the `carrot-mapper-user-migrator` client credentials and the Keycloak Admin API.

For each `auth_user` (with its profile):

1. **Find the Keycloak user:** by attribute `mapper_user_id=<id>`, otherwise by username.
2. **Create or update it with:**
   - `username`;
   - `email` with `emailVerified=false`, so the user verifies on first login (needs realm SMTP);
   - first and last name;
   - `enabled = is_active`;
   - attributes `orcid` and `mapper_user_id`;
   - realm role `carrot-mapper-admin` if `is_staff` or `is_superuser`.
3. **Password:** a Django hash `pbkdf2_sha256$<iter>$<salt>$<b64hash>` becomes a credential:
   - `credentialData {"algorithm":"pbkdf2-sha256","hashIterations":<iter>}`
   - `secretData {"value":"<b64hash>","salt":base64(<salt>.encode())}`

   Keycloak rehashes to the realm policy on the next login. An unusable or other password (`!…`, other hashers) gets no credential and the required action `UPDATE_PASSWORD`, and is listed in the report.
4. **Users without an email:** created anyway. On first login the Keycloak user profile asks them to add an email and verify it.
5. Write the Keycloak id back to `Profile.keycloak_sub`.
6. **Report conflicts, don't auto-resolve them:**
   - usernames that differ only by case (Keycloak lowercases them);
   - duplicate emails (the realm forbids them);
   - usernames already in the realm without a matching `mapper_user_id` (e.g. a CR self-signup).

   An admin resolves each one by hand.

Re-run it just before the switch to pick up new users and password changes. It is safe to repeat: credentials are reset to the current Django hash.

## 5. Rollout

1. **Dev first, from the feature branches (after local testing).** Both repos deploy a branch to dev with `build-and-deploy-dev.yml`, so the whole auth merge can be tested before anything is merged.
   - Create `CARROT-DEV` with its clients and SMTP, and point CR dev and Mapper dev at it.
   - Deploy both branches to dev, with `AUTH_PROVIDER=credentials` and `LEGACY_DJANGO_AUTH=true` on Mapper. Check that the old login still works.
   - Run `migrate_users_to_keycloak` on Mapper dev's users: dry run, then the real run. Set `AUTH_PROVIDER=keycloak` and redeploy the frontend.
   - Check that one account logs in to both apps, a migrated user's old password works, `/admin` works, and flipping `AUTH_PROVIDER` back works.
   - A merge to `main` in either repo replaces the branch on dev, so redeploy the branch if that happens.
2. **Create `CARROT-UAT` and its clients**, with SMTP configured, **before merging**. A CR merge to `main` deploys to dev and then straight to uat, and the renamed `carrot-registry-*` clients don't exist in uat's old realm. Switch CR uat's `KEYCLOAK_*` settings to the new realm together with the merge.
3. **Merge both repos.** Mapper test gets the code with `AUTH_PROVIDER=credentials` and `LEGACY_DJANGO_AUTH=true`, which changes nothing visible. Create `CARROT` for prod, with SMTP configured.
4. **Rehearse on UAT** with a copy of the prod `auth_user`/`users_profile` tables: dry run, review the report, then the real run.
5. **Prod switch:** run the migration, set `AUTH_PROVIDER=keycloak` and redeploy the frontend, then announce "same username and password; you'll be asked to verify your email".
   - Rollback: flip the flag back, since legacy tokens are still accepted.
6. **After two weeks with no problems:** set `LEGACY_DJANGO_AUTH=false`, do the §2 removals, and disable `carrot-mapper-user-migrator`.

## 6. What changes in Phase 4 and later phases

- **Publisher payload:** Mapper's `cr_client` sends `publisher {sub, username, display_name, orcid}`, with `sub` taken from `Profile.keycloak_sub`.
  - CR's `IntegrationPublishSerializer` and `services.py:314-325` resolve a `sub` to `Publisher.for_account(Account)`. If that Account hasn't logged in to CR yet, CR pre-creates it with `sub` set; `sync_account` already finds Accounts by sub.
  - A Mapper user can then manage their published sets from CR's UI.
  - EXTERNAL publishers stay only as a fallback, for Mapper instances on other realms (local Mappers).
- **`acting_username`** on the publish and withdraw endpoints becomes `acting_sub`, with a username fallback for EXTERNAL publishers.
- **`import_from_mapper` (phase 5):** turns legacy `auth_user` ids into `Account(sub)` using the exported `Profile.keycloak_sub`. Claiming by email becomes a fallback only, and nobody needs a set-password email.
- **Update `migration-plan.md`:**
  - add phase 3.5 to the delivery table;
  - in §2, rename the realm to `CARROT` and add the `carrot-mapper-*` clients;
  - update the publisher rules in §2, §3 and §6 step 4.

## Critical files

- **Mapper:**
  - `app/api/config/settings.py`, `config/urls.py`
  - `authn/{urls,views}.py`, plus the new `authn/keycloak.py` and `authn/oidc_admin.py`
  - `users/models.py` (+ migration)
  - new `users/management/commands/migrate_users_to_keycloak.py`
  - `mapping/management/commands/default_super_user.py`, `entrypoint.sh`, `pyproject.toml`
  - `realm-config/*`, `docker-compose.yml`, `.env.example`, `CONTRIBUTING.md`
  - frontend: `auth/options.ts`, `auth/logout-button.tsx`, `lib/api/request.ts`, the 3 proxy routes, the login and password-reset pages
- **CR:** `keycloak/CARROT-realm.json`, `.env.example`, `docker-compose.yml`, `infra/README.md`, `frontend/.env.example`, plus the files that hard-code the old `cr-*` names (see §1)
- **Reuse from CR:** `backend/accounts/authentication.py` (token checks and the JWKS cache), `frontend/auth/{options,session}.ts`, `frontend/app/api/auth/federated-logout/route.ts`

## Verification

- **Mapper unit tests:**
  - port CR's JWT auth tests (valid token, wrong aud/iss/azp, expired);
  - test JIT creation, linking by sub, the refused unlinked-username collision and the `carrot-mapper-admin` sync;
  - test the migration command against a mocked Admin API: hash conversion, idempotency, the conflict report.
  - The existing suite should still pass, after moving the 4 `Token.objects.create` tests to `force_authenticate`.
- **Hash compatibility (most important):**
  - in local Keycloak, migrate a Django user created with a known password and log in through `carrot-mapper-web` with that password;
  - check that Keycloak rehashed it (the credential's algorithm changes);
  - try a user with an unusable password, who should be prompted to set one.
- **Local end to end:**
  - log in to Mapper through Keycloak, check scan reports, projects and permissions are as before, and download a file;
  - log in to `/admin` as a `carrot-mapper-admin`;
  - log in to CR with the **same account** and check the ORCID claim reaches `Account.orcid`;
  - federated logout ends both sessions.
- **Dev:** the checks in §5 step 1 pass on `CARROT-DEV` before either branch is merged.
- **UAT rehearsal** with a copy of prod users: review the report, spot-check 5 real accounts with their owners, and confirm rollback via `AUTH_PROVIDER=credentials`.
