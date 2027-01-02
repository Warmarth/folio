import os

from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import event, inspect, text

db = SQLAlchemy()


def database_uri():
    """Postgres, such as Neon, when DATABASE_URL is set; otherwise a local SQLite file."""
    url = os.getenv("DATABASE_URL", "").strip()
    for start in ("postgresql://", "postgres://"):
        if url.startswith(start):   # name the driver: SQLAlchemy's own choice depends on its version
            return "postgresql+psycopg2://" + url[len(start):]
    return url or "sqlite:///app.db"


def engine_options(uri):
    if not uri.startswith("postgresql"):
        return {}
    # Neon closes idle connections when it sleeps, so check each one before using it.
    return {"pool_pre_ping": True, "pool_recycle": 300}


def use_utc(engine):
    """Dates are stored without a timezone and read as UTC, so Postgres must write them in UTC."""
    if engine.dialect.name != "postgresql":
        return

    @event.listens_for(engine, "connect")
    def set_timezone(connection, _record):
        with connection.cursor() as cursor:
            cursor.execute("SET TIME ZONE 'UTC'")
        connection.commit()


# Columns added after the tables were first created. create_all() only makes missing tables.
NEW_COLUMNS = [
    ("exercises", "test_mode", "VARCHAR(10) NOT NULL DEFAULT 'program'"),
    ("user", "suspended_at", "TIMESTAMP"),
    ("user", "playground_until", "TIMESTAMP"),
    ("user", "session", "INTEGER NOT NULL DEFAULT 0"),
]


def add_new_columns():
    for table, column, definition in NEW_COLUMNS:
        if column not in {c["name"] for c in inspect(db.engine).get_columns(table)}:
            with db.engine.begin() as connection:
                connection.execute(text(f'ALTER TABLE "{table}" ADD COLUMN {column} {definition}'))
