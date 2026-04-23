# Database Migrations

This project now uses Flask-Migrate/Alembic for schema changes.

## One-time setup

The migration repository is already created in `migrations/`.

## Common commands

Create a new migration after changing models:

```powershell
python -m flask --app app db migrate -m "describe your change"
```

Apply migrations:

```powershell
python -m flask --app app db upgrade
```

Rollback one revision:

```powershell
python -m flask --app app db downgrade -1
```

Show current revision:

```powershell
python -m flask --app app db current
```

## Docker usage

This project now defaults to PostgreSQL in Docker. The app container runs
`python -m flask --app app db upgrade` automatically during startup.

To create a new migration from your host machine:

```powershell
python -m flask --app app db migrate -m "describe your change"
```

To apply migrations inside the running Docker app:

```powershell
docker compose exec ai-analyst python -m flask --app app db upgrade
```

## Current status

Initial migration file:

- `migrations/versions/bb82bc519ed4_initial_schema.py`

## One-time SQLite data import

To copy legacy app data from SQLite into the PostgreSQL Docker database:

```powershell
docker compose exec ai-analyst python scripts/migrate_sqlite_to_postgres.py --source /app/instance/finance.db
```

The importer copies:

- users
- holdings
- analysis history
- watchlist items
- transactions
- price alerts
- notifications
- market quotes

It preserves row ids and resets PostgreSQL sequences afterward so future inserts
continue normally.
