import argparse
import os
import sys
from datetime import datetime
from pathlib import Path

from sqlalchemy import MetaData, Table, create_engine, func, inspect, select, text
from sqlalchemy.exc import SQLAlchemyError

os.environ.setdefault("ENABLE_BACKGROUND_ALERTS", "false")

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app import create_app
from app.extensions import db
from app.models.models import (
    AnalysisHistory,
    Holding,
    MarketQuote,
    Notification,
    PriceAlert,
    Transaction,
    User,
    WatchlistItem,
)


TABLE_SPECS = [
    {"name": "users", "model": User, "strict_empty": True},
    {"name": "holdings", "model": Holding, "strict_empty": True},
    {"name": "analysis_history", "model": AnalysisHistory, "strict_empty": True},
    {"name": "watchlist_items", "model": WatchlistItem, "strict_empty": True},
    {"name": "transactions", "model": Transaction, "strict_empty": True},
    {"name": "price_alerts", "model": PriceAlert, "strict_empty": True},
    {"name": "notifications", "model": Notification, "strict_empty": True},
    {"name": "market_quotes", "model": MarketQuote, "strict_empty": False},
]


def parse_args():
    parser = argparse.ArgumentParser(
        description="Copy data from the legacy SQLite database into PostgreSQL."
    )
    parser.add_argument(
        "--source",
        default="instance/finance.db",
        help="Path to the source SQLite database file. Default: instance/finance.db",
    )
    parser.add_argument(
        "--target-url",
        default=os.getenv("DATABASE_URL", ""),
        help="SQLAlchemy database URL for the target PostgreSQL database.",
    )
    parser.add_argument(
        "--allow-nonempty",
        action="store_true",
        help="Allow importing into a target database that already contains rows.",
    )
    parser.add_argument(
        "--skip-market-quotes",
        action="store_true",
        help="Skip cached market quote rows during import.",
    )
    return parser.parse_args()


def resolve_source_path(source_value):
    source_path = Path(source_value)
    if source_path.is_absolute():
        return source_path
    return Path.cwd() / source_path


def normalize_database_url(database_url):
    if database_url.startswith("postgres://"):
        return database_url.replace("postgres://", "postgresql+psycopg://", 1)
    if database_url.startswith("postgresql://") and "+psycopg" not in database_url:
        return database_url.replace("postgresql://", "postgresql+psycopg://", 1)
    return database_url


def coerce_datetime(value):
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        normalized = value.strip().replace("Z", "+00:00")
        try:
            return datetime.fromisoformat(normalized)
        except ValueError:
            pass
        for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S"):
            try:
                return datetime.strptime(normalized, fmt)
            except ValueError:
                continue
    raise ValueError(f"Unsupported datetime value: {value!r}")


def coerce_value(column, value):
    python_type = getattr(column.type, "python_type", None)

    if value is None:
        return None

    if python_type is datetime:
        return coerce_datetime(value)

    if python_type is bool:
        return bool(value)

    if python_type is float:
        return float(value)

    if python_type is int:
        return int(value)

    return value


def load_source_rows(source_engine, table_name, model):
    metadata = MetaData()
    source_table = Table(table_name, metadata, autoload_with=source_engine)
    source_columns = set(source_table.columns.keys())

    with source_engine.connect() as connection:
        rows = connection.execute(select(source_table)).mappings().all()

    payloads = []
    for row in rows:
        payload = {}
        for column in model.__table__.columns:
            if column.name in source_columns:
                payload[column.name] = coerce_value(column, row[column.name])
        payloads.append(payload)
    return payloads


def ensure_target_is_postgres(app):
    with app.app_context():
        dialect = db.engine.dialect.name
        if dialect != "postgresql":
            raise RuntimeError(
                f"Target database must be PostgreSQL, but current dialect is {dialect!r}."
            )


def ensure_source_exists(source_path):
    if not source_path.exists():
        raise FileNotFoundError(f"Source SQLite database not found: {source_path}")


def ensure_target_is_safe(app, allow_nonempty):
    with app.app_context():
        problems = []
        for spec in TABLE_SPECS:
            count = db.session.query(func.count(spec["model"].id)).scalar() or 0
            if count and (spec["strict_empty"] or not allow_nonempty):
                problems.append(f'{spec["name"]}={count}')

        if problems and not allow_nonempty:
            joined = ", ".join(problems)
            raise RuntimeError(
                "Target PostgreSQL database is not empty. "
                f"Found rows in: {joined}. Re-run with --allow-nonempty if that is intentional."
            )

        if problems and allow_nonempty:
            print("Continuing with non-empty target because --allow-nonempty was supplied:")
            print(f"  {', '.join(problems)}")


def import_rows(app, table_name, model, rows):
    inserted = 0
    skipped = 0

    with app.app_context():
        for payload in rows:
            row_id = payload.get("id")
            existing = db.session.get(model, row_id) if row_id is not None else None
            if existing:
                skipped += 1
                continue

            db.session.add(model(**payload))
            inserted += 1

        db.session.commit()

    print(f"{table_name}: inserted {inserted}, skipped {skipped}")
    return inserted, skipped


def reset_postgres_sequences(app):
    with app.app_context():
        if db.engine.dialect.name != "postgresql":
            return

        for spec in TABLE_SPECS:
            table_name = spec["name"]
            sql = text(
                """
                SELECT setval(
                    pg_get_serial_sequence(:table_name, 'id'),
                    COALESCE((SELECT MAX(id) FROM """ + table_name + """), 1),
                    COALESCE((SELECT MAX(id) FROM """ + table_name + """), 0) > 0
                )
                """
            )
            db.session.execute(sql, {"table_name": table_name})

        db.session.commit()


def main():
    args = parse_args()
    source_path = resolve_source_path(args.source)
    target_url = normalize_database_url(args.target_url.strip())

    if not target_url:
        raise RuntimeError(
            "Missing target database URL. Set DATABASE_URL or pass --target-url."
        )

    ensure_source_exists(source_path)

    source_engine = create_engine(f"sqlite:///{source_path.as_posix()}")
    source_inspector = inspect(source_engine)

    os.environ["DATABASE_URL"] = target_url
    app = create_app()

    ensure_target_is_postgres(app)
    ensure_target_is_safe(app, args.allow_nonempty)

    total_inserted = 0
    total_skipped = 0

    for spec in TABLE_SPECS:
        if args.skip_market_quotes and spec["name"] == "market_quotes":
            print("market_quotes: skipped by request")
            continue

        if spec["name"] not in source_inspector.get_table_names():
            print(f'{spec["name"]}: not found in source SQLite database, skipping')
            continue

        rows = load_source_rows(source_engine, spec["name"], spec["model"])
        inserted, skipped = import_rows(app, spec["name"], spec["model"], rows)
        total_inserted += inserted
        total_skipped += skipped

    reset_postgres_sequences(app)

    print("")
    print("Migration complete.")
    print(f"Source: {source_path}")
    print(f"Rows inserted: {total_inserted}")
    print(f"Rows skipped: {total_skipped}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, SQLAlchemyError, ValueError) as exc:
        print(f"Migration failed: {exc}")
        raise SystemExit(1)
