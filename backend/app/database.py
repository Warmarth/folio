import os

from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import event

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
