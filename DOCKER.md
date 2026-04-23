# Docker Setup

## Prerequisites

Install Docker Desktop, then restart your terminal so the `docker` command is available.

## Environment

Keep real secrets in `.env`. Use `.env.example` as the template.

This app now treats PostgreSQL as the only supported persistent database.

Set:

```env
APP_ENV=production
DATABASE_URL=postgresql+psycopg://ai_analyst:change_me_now@db:5432/ai_analyst
POSTGRES_DB=ai_analyst
POSTGRES_USER=ai_analyst
POSTGRES_PASSWORD=change_me_now
SECRET_KEY=replace-with-a-long-random-secret
JWT_SECRET_KEY=replace-with-a-different-long-random-secret
```

For reverse-proxy deployments, keep:

```env
USE_PROXY_FIX=true
```

Docker Compose now starts both:

- `db` for PostgreSQL
- `ai-analyst` for the Flask app

PostgreSQL is also exposed on `127.0.0.1:5432`, so host-side commands like
`python app.py` or `flask db upgrade` can point at the same database.

The app container runs `flask db upgrade` before Gunicorn starts, so schema changes are applied automatically on boot.

## Build And Run

```powershell
docker compose up --build
```

Open:

```text
http://127.0.0.1:5000/
```

Health checks:

```text
http://127.0.0.1:5000/health/live
http://127.0.0.1:5000/health/ready
```

## Stop

```powershell
docker compose down
```

## Rebuild After Dependency Changes

```powershell
docker compose build --no-cache
docker compose up
```

## Reset PostgreSQL Data

If you want a completely fresh PostgreSQL volume:

```powershell
docker compose down -v
docker compose up --build
```

## One-Time SQLite To PostgreSQL Import

If you still have legacy data in `instance/finance.db`, import it into the
running PostgreSQL database with:

```powershell
docker compose exec ai-analyst python scripts/migrate_sqlite_to_postgres.py --source /app/instance/finance.db
```

The script refuses to import into a non-empty PostgreSQL database unless you
explicitly add `--allow-nonempty`.
