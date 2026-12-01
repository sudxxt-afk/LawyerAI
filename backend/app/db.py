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
        if "template_slug" not in cols:
            with engine.begin() as conn:
                conn.execute(text(
                    "ALTER TABLE reviews ADD COLUMN "
                    "template_slug VARCHAR(100) DEFAULT ''"))
            logger.info("schema: added reviews.template_slug")
        msg_cols = {c["name"] for c in inspect(engine).get_columns("messages")}
        if "client_msg_id" not in msg_cols:
            with engine.begin() as conn:
                conn.execute(text(
                    "ALTER TABLE messages ADD COLUMN "
                    "client_msg_id VARCHAR(64) DEFAULT ''"))
            logger.info("schema: added messages.client_msg_id")
        # IDEAS.md #30: case_id on chats/documents — pre-existing DBs
        # lack the columns, and every chat/document query would fail.
        for table in ("chats", "documents"):
            cols = {c["name"] for c in inspect(engine).get_columns(table)}
            if "case_id" not in cols:
                with engine.begin() as conn:
                    conn.execute(text(
                        f"ALTER TABLE {table} ADD COLUMN case_id INTEGER"))
                logger.info(f"schema: added {table}.case_id")
        # Quality-queue moderation columns (stub-sweep): pre-existing
        # messages tables lack them, and every quality query would fail.
        for col, ddl in (
                ("quality_status", "quality_status VARCHAR(20) DEFAULT ''"),
                ("quality_note", "quality_note TEXT DEFAULT ''"),
                ("quality_reviewed_at", "quality_reviewed_at TIMESTAMP NULL"),
                # Idea #33: follow-up suggestions stored on the answer.
                ("suggestions_json", "suggestions_json TEXT DEFAULT '[]'")):
            if col not in msg_cols:
                with engine.begin() as conn:
                    conn.execute(text(f"ALTER TABLE messages ADD COLUMN {ddl}"))
                logger.info(f"schema: added messages.{col}")
    except Exception:
        logger.warning("schema: ensure_schema failed", exc_info=True)
    # H6: one counter row per (user, day) on pre-existing DBs.
    # SQLite cannot add a UNIQUE constraint via ALTER TABLE, but a
    # unique index enforces the same thing (works on Postgres too).
    # If duplicate rows already exist the index build fails and is
    # logged; deps._today_counter merges duplicates in code instead.
    try:
        with engine.begin() as conn:
            conn.execute(text(
                "CREATE UNIQUE INDEX IF NOT EXISTS "
                "uq_usage_counters_user_date ON usage_counters "
                "(user_id, date)"))
    except Exception:
        logger.warning("schema: usage_counters unique index failed",
                       exc_info=True)
    # H5/M-S7: wider columns for the encrypted TOTP secret and the
    # salted reset-code hash. SQLite ignores VARCHAR lengths, so this
    # only matters on Postgres; it never raises.
    if engine.dialect.name == "postgresql":
        try:
            with engine.begin() as conn:
                conn.execute(text(
                    "ALTER TABLE users ALTER COLUMN totp_secret "
                    "TYPE VARCHAR(255)"))
                conn.execute(text(
                    "ALTER TABLE password_resets ALTER COLUMN code_hash "
                    "TYPE VARCHAR(255)"))
        except Exception:
            logger.warning("schema: widening totp/code_hash failed",
                           exc_info=True)
    # Idea #23: FTS5 index over chat messages (app/chat_fts.py).
    # Idempotent, SQLite-only, never raises; on Postgres or with
    # LAWYERAI_DISABLE_FTS5 it is a no-op and chat search falls back
    # to the casefold scan. Local import: db must not import app
    # modules at module level (import cycle via models).
    try:
        from .chat_fts import ensure_messages_fts

        ensure_messages_fts(engine)
    except Exception:
        logger.warning("schema: messages_fts ensure failed",
                       exc_info=True)
