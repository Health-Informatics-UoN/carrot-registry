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
.github/    CI, release (release.yml) and uat deploy (deploy.uat.yml)
```

## Run locally

Needs Docker.

```bash
cp .env.example .env
docker compose up --build
```

| What                | URL                                  |
| ------------------- | ------------------------------------ |
| api liveness        | http://localhost:8100/health         |
| api dependencies    | http://localhost:8100/health/deps    |
| worker liveness     | http://localhost:8101/health         |
| web                 | http://localhost:3100                |
| Keycloak admin      | http://localhost:8180 (admin/admin)  |

The host ports differ from Mapper's, so both stacks can run at once.

`/health/deps` returns 200 when the api can reach Postgres, blob storage and the
Keycloak JWKS, and 503 otherwise; the reason for a failure is in the api logs.

## Backend without Docker

```bash
docker compose up -d db azurite keycloak storage-init
cd backend
uv sync
uv run python manage.py migrate
uv run python manage.py runserver 8100
uv run pytest
```

The backend reads `../.env`.

## Releases

- Every merge to `main` builds both images (`release.yml`) and deploys them to
  uat (`deploy.uat.yml`).
- Prod is deployed by hand from a release tag (added in phase 5).
- The Azure apps themselves are created with Bicep, by hand: see
  [infra/README.md](infra/README.md).
