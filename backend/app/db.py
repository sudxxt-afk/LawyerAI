import os
from sqlalchemy import create_engine, text
from sqlalchemy.orm import declarative_base, sessionmaker

DATABASE_URL = os.environ.get("DATABASE_URL", "sqlite:///./lawyerai.db")
connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}

engine = create_engine(DATABASE_URL, connect_args=connect_args)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def ensure_schema():
    """Add columns that ``create_all()`` cannot add to an existing DB.

    create_all only creates missing tables; a column added to a model
    later never appears in a database created earlier, and every query
    on that model would then fail. This adds the clause-diff column to
    pre-existing ``reviews`` tables (SQLite and Postgres alike).
    Never raises: a failed schema fix must not block API startup.
    """
    import logging

    logger = logging.getLogger(__name__)
    try:
        from sqlalchemy import inspect

        cols = {c["name"] for c in inspect(engine).get_columns("reviews")}
        if "clause_diff_json" not in cols:
            with engine.begin() as conn:
                conn.execute(text(
                    "ALTER TABLE reviews ADD COLUMN "
                    "clause_diff_json TEXT DEFAULT '{}'"))
            logger.info("schema: added reviews.clause_diff_json")
    except Exception:
        logger.warning("schema: ensure_schema failed", exc_info=True)
