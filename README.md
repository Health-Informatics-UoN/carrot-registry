# Carrot Registry (CR)

A registry of shared mappings (SSSOM) to OMOP and other vocabularies. CR is being
split out of [Carrot Mapper](https://github.com/Health-Informatics-UoN/carrot-mapper);
see [migration-plan.md](migration-plan.md) for the plan and delivery phases.

## Layout

```
backend/    Django: the api, and the import worker (same image)
frontend/   Next.js web app
infra/      Bicep for the App Service apps, plus the manual setup checklist
keycloak/   The CARROT-REGISTRY realm (no secrets; they come from env at import)
.github/    CI, release (release.yml), dev and uat deploys (deploy.uat.yml, build-and-deploy-dev.yml)
```

## Run locally

Needs Docker, [uv](https://docs.astral.sh/uv/) and Node 24. Docker runs
Postgres, Azurite and Keycloak; the api, worker and web app run from source,
each in its own terminal, and reload when their code changes.

Once:

```bash
cp .env.example .env
cp frontend/.env.example frontend/.env.local   # KEYCLOAK_CLIENT_SECRET = CR_WEB_CLIENT_SECRET in .env
```

Start the services, then set up the apps (again after pulling new migrations or
dependencies):

```bash
docker compose up -d
cd backend
uv sync
uv run python manage.py migrate
uv run python manage.py create_storage_container
cd ../frontend
npm ci
```

Then run each app in its own terminal:

```bash
# api
cd backend && uv run python manage.py runserver 8100

# import worker: watchfiles restarts it when a .py file changes
cd backend && uvx watchfiles --filter python "uv run python manage.py run_import_worker --port 8101" .

# web
cd frontend && npm run dev
```

Backend tests: `cd backend && uv run pytest`. The backend reads `../.env`; the
web app reads `frontend/.env.local`.

| What             | URL                                 |
| ---------------- | ----------------------------------- |
| api liveness     | http://localhost:8100/health        |
| api dependencies | http://localhost:8100/health/deps   |
| worker liveness  | http://localhost:8101/health        |
| web              | http://localhost:3100               |
| Keycloak admin   | http://localhost:8180 (admin/admin) |

The host ports differ from Mapper's, so both stacks can run at once.

`/health/deps` returns 200 when the api can reach Postgres, blob storage and the
Keycloak JWKS, and 503 otherwise; the reason for a failure is in the api logs.

To log in to the web app locally, use the realm user created on import:
`dev` / `CR_DEV_USER_PASSWORD` from `.env` (default `dev`). The account email
`dev@example.com` is already verified, and it has the `cr-admin` role.
Self-registration is also enabled. Keycloak imports the realm only when it
does not already exist, so recreate the Keycloak container after changing
`keycloak/CARROT-REGISTRY-realm.json`. Keycloak issues every token with
`iss` http://localhost:8180/realms/CARROT-REGISTRY (`KC_HOSTNAME`), however it
was reached, so the api and web check one issuer.

See [frontend/README.md](frontend/README.md) for its settings.

## Releases

- Every merge to `main` builds both images (`release.yml`) and deploys them to
  dev, then uat (`deploy.uat.yml`).
- To test a branch on dev before merging, run `build-and-deploy-dev.yml` by hand
  on that branch. The next merge to `main` replaces it.
- Prod is deployed by hand from a release tag (added in phase 5).
- The Azure apps themselves are created with Bicep, by hand: see
  [infra/README.md](infra/README.md).
