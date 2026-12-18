from typing import Generator
import logging
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker, Session
from app.database.config import settings

logger = logging.getLogger("db_session")

# Database engine initialized with PostgreSQL settings
engine = create_engine(
    settings.get_database_url(),
    pool_pre_ping=True,
    pool_size=10,
    max_overflow=20,
    echo=(settings.ENVIRONMENT == "development")
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def ensure_compatible_schema() -> None:
    """Ensure new week6 columns/tables exist safely on PostgreSQL/SQLite if Alembic wasn't run yet."""
    try:
        from app.models.base import Base
        import app.models  # noqa: F401
        Base.metadata.create_all(bind=engine)
        if engine.dialect.name == "postgresql":
            ddl_statements = [
                "ALTER TABLE question_bank ADD COLUMN IF NOT EXISTS review_status VARCHAR(30) NOT NULL DEFAULT 'approved'",
                "ALTER TABLE question_bank ADD COLUMN IF NOT EXISTS source_metadata JSON",
                "ALTER TABLE exams ADD COLUMN IF NOT EXISTS max_attempts INTEGER NOT NULL DEFAULT 1",
                "ALTER TABLE exams ADD COLUMN IF NOT EXISTS reattempt_scoring_policy VARCHAR(40) NOT NULL DEFAULT 'latest_reattempt_replaces'",
                "ALTER TABLE exams ADD COLUMN IF NOT EXISTS blueprint_rules JSON",
                "ALTER TABLE exam_sessions ADD COLUMN IF NOT EXISTS attempt_number INTEGER NOT NULL DEFAULT 1",
                "ALTER TABLE exam_sessions ADD COLUMN IF NOT EXISTS grace_adjustments_used INTEGER NOT NULL DEFAULT 0",
                "ALTER TABLE exam_sessions ADD COLUMN IF NOT EXISTS proctor_notice TEXT",
                "ALTER TABLE exam_sessions ADD COLUMN IF NOT EXISTS proctor_notice_at TIMESTAMPTZ",
            ]
            with engine.begin() as conn:
                for stmt in ddl_statements:
                    conn.execute(text(stmt))
    except Exception as exc:
        logger.warning(f"Schema compatibility check skipped: {exc}")


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a database session per request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

