"""Seed: admin + demo user, KB chunks and templates into the DB."""
import glob
import json
import logging
import os
import secrets

logger = logging.getLogger("lawyerai.seed")

from . import config
from .auth import hash_password
from .db import Base, SessionLocal, engine
from .llm import GENERAL_SYSTEM, LAWYER_SYSTEM, REVIEW_SYSTEM
from .models import KnowledgeChunk, PromptVersion, Template, User

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# C-NEW-2: the seed admin password NEVER lives in code. It comes from
# ADMIN_PASSWORD (min 16 chars). In production the app refuses to start
# without it; in dev a random one is generated and printed once.
ADMIN_PASSWORD_MIN_LEN = 16


def _admin_password() -> str:
    pw = os.environ.get("ADMIN_PASSWORD", "")
    if config.ENV != "dev":
        if len(pw) < ADMIN_PASSWORD_MIN_LEN:
            raise RuntimeError(
                "ADMIN_PASSWORD must be set to a random string >= 16 chars "
                "in production (ENV != dev)")
        return pw
    if len(pw) >= ADMIN_PASSWORD_MIN_LEN:
        return pw
    generated = secrets.token_urlsafe(16)
    print("DEV ONLY: ADMIN_PASSWORD not set — generated a random admin "
          f"password for this run: {generated}")
    return generated


def seed():
    Base.metadata.create_all(bind=engine)
    from .db import ensure_schema
    ensure_schema()  # column added after the table was first created
    db = SessionLocal()
    try:
        if not db.query(User).filter_by(email="admin@lawyerai.ru").first():
            db.add(User(email="admin@lawyerai.ru",
                        password_hash=hash_password(_admin_password()),
                        name="Администратор", role="admin", tariff="pro"))
        # Demo user exists in dev only — never in production. The password
        # comes from DEMO_PASSWORD env, or is random per boot (printed to
        # the log); there is no hardcoded demo password anymore.
        if config.ENV == "dev" and not db.query(User).filter_by(
                email="demo@lawyerai.ru").first():
            demo_password = os.environ.get("DEMO_PASSWORD") or secrets.token_urlsafe(12)
            if not os.environ.get("DEMO_PASSWORD"):
                logger.warning(
                    "seed: demo user created with a random password: %s",
                    demo_password)
            db.add(User(email="demo@lawyerai.ru",
                        password_hash=hash_password(demo_password),
                        name="Демо-пользователь", role="user", tariff="free"))
        db.commit()

        for path in sorted(glob.glob(os.path.join(BASE_DIR, "data", "knowledge", "*.json"))):
            with open(path, encoding="utf-8") as f:
                chunks = json.load(f)
            for ch in chunks:
                if not db.get(KnowledgeChunk, ch["id"]):
                    db.add(KnowledgeChunk(
                        id=ch["id"], act=ch.get("act", ""),
                        article=str(ch.get("article", "")),
                        part=str(ch.get("part", "")),
                        edition_date=ch.get("edition_date", ""),
                        text=ch.get("text", ""),
                        source_url=ch.get("source_url", ""),
                        tags=",".join(ch.get("tags", []))))
        db.commit()

        for path in sorted(glob.glob(os.path.join(BASE_DIR, "templates", "*.json"))):
            with open(path, encoding="utf-8") as f:
                tpl = json.load(f)
            existing = db.query(Template).filter_by(slug=tpl["slug"]).first()
            if existing:
                existing.schema_json = json.dumps(tpl, ensure_ascii=False)
                existing.title = tpl.get("title", "")
                existing.category = tpl.get("category", "")
                existing.version = tpl.get("version", 1)
            else:
                db.add(Template(slug=tpl["slug"], category=tpl.get("category", ""),
                                title=tpl.get("title", ""),
                                schema_json=json.dumps(tpl, ensure_ascii=False),
                                version=tpl.get("version", 1), published=True))
        for kind, text in (("lawyer", LAWYER_SYSTEM),
                           ("general", GENERAL_SYSTEM),
                           ("review", REVIEW_SYSTEM)):
            if not db.query(PromptVersion).filter_by(kind=kind, active=True).first():
                db.query(PromptVersion).filter_by(kind=kind).update({"active": False})
                db.add(PromptVersion(kind=kind, text=text, version=1,
                                     active=True))
        db.commit()
        print("seed ok")
    finally:
        db.close()


if __name__ == "__main__":
    seed()
