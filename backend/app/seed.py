"""Seed: admin + demo user, KB chunks and templates into the DB."""
import glob
import json
import os

from .auth import hash_password
from .db import Base, SessionLocal, engine
from .llm import GENERAL_SYSTEM, LAWYER_SYSTEM, REVIEW_SYSTEM
from .models import KnowledgeChunk, PromptVersion, Template, User

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def seed():
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        if not db.query(User).filter_by(email="admin@lawyerai.ru").first():
            db.add(User(email="admin@lawyerai.ru",
                        password_hash=hash_password("Admin123!"),
                        name="Администратор", role="admin", tariff="pro"))
        if not db.query(User).filter_by(email="demo@lawyerai.ru").first():
            db.add(User(email="demo@lawyerai.ru",
                        password_hash=hash_password("Demo1234"),
                        name="Демо-пользователь", role="user", tariff="free"))
        db.commit()

        for path in sorted(glob.glob(os.path.join(BASE_DIR, "data", "knowledge", "*.json"))):
            with open(path, encoding="utf-8") as f:
                chunks = json.load(f)
            for ch in chunks:
                if not db.query(KnowledgeChunk).get(ch["id"]):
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
