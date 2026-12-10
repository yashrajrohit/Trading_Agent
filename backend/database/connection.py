"""
Database connection and session lifecycle management.
Configures SQLite with WAL mode, foreign keys, and safe transaction handling.
"""

from contextlib import contextmanager
from typing import Generator
from sqlalchemy import create_engine, event, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker, Session
from backend.config.settings import settings
from backend.database.models import Base, Stock
from backend.utils.logger import get_logger

logger = get_logger("database_connection")

# Create engine
# SQLite specific pragmas for concurrency, data safety, and foreign key integrity
engine = create_engine(
    settings.database_url,
    echo=False,
    connect_args={"check_same_thread": False} if settings.database_url.startswith("sqlite") else {},
)


@event.listens_for(Engine, "connect")
def set_sqlite_pragma(dbapi_connection, connection_record):
    """Enable foreign keys and WAL mode for SQLite connections."""
    if settings.database_url.startswith("sqlite"):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.close()


# Session factory
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def init_db() -> None:
    """Initialize database tables idempotently."""
    logger.info(f"Initializing database at: {settings.database_url}")
    Base.metadata.create_all(bind=engine)
    logger.info("Database tables initialized successfully.")


@contextmanager
def get_db_session() -> Generator[Session, None, None]:
    """
    Context manager providing a transactional database session.
    Automatically commits on success or rolls back on exception.
    """
    session: Session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception as exc:
        session.rollback()
        logger.error(f"Database transaction rolled back due to error: {exc}")
        raise
    finally:
        session.close()


def check_db_health() -> bool:
    """Check database connectivity and canonical Stock table accessibility."""
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1")).scalar()
            if Stock.__tablename__ in Base.metadata.tables:
                conn.execute(select(Stock).limit(1)).first()
        return True
    except Exception as e:
        logger.warning(f"Database health check failed: {e}")
        return False

