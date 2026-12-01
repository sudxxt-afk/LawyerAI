"""SQLAlchemy models (plan section 14)."""
from datetime import datetime, timezone

from sqlalchemy import (Boolean, Column, DateTime, Float, ForeignKey, Integer,
                        String, Text, UniqueConstraint)
from sqlalchemy.orm import relationship

from .db import Base


def _now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    email = Column(String(255), unique=True, index=True, nullable=False)
    password_hash = Column(String(255), nullable=False)
    name = Column(String(255), default="")
    user_type = Column(String(50), default="individual")  # individual|ip|self-employed|company|lawyer
    company = Column(String(255), default="")
    inn = Column(String(20), default="")
    phone = Column(String(50), default="")
    region = Column(String(100), default="")
    timezone = Column(String(50), default="Europe/Moscow")
    tariff = Column(String(50), default="free")  # free|standard|pro|team
    role = Column(String(20), default="user")  # user|support|admin
    is_active = Column(Boolean, default=True)
    totp_enabled = Column(Boolean, default=False)
    # H5: Fernet-encrypted ("enc:v1:...") since the fix; legacy plaintext
    # secrets still verify and are re-encrypted on next use. 255 chars:
    # a Fernet token for a 16-char secret is ~120 chars.
    totp_secret = Column(String(255), default="")
    backup_codes_json = Column(Text, default="[]")  # sha256 hashes, one-time
    consent_given = Column(Boolean, default=False)  # 152-FZ consent at registration
    created_at = Column(DateTime, default=_now)
    deleted_at = Column(DateTime, nullable=True)

    chats = relationship("Chat", back_populates="user", cascade="all, delete-orphan")
    documents = relationship("Document", back_populates="user", cascade="all, delete-orphan")
    cases = relationship("Case", back_populates="user", cascade="all, delete-orphan")


class Case(Base):
    """A folder (matter) grouping the user's chats and documents
    (IDEAS.md #30). Deleting a case only unbinds its chats/documents
    (sets their case_id to NULL) — nothing inside is deleted."""
    __tablename__ = "cases"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    title = Column(String(255), default="Новое дело")
    color = Column(String(20), default="")  # "" or hex "#RRGGBB" label
    created_at = Column(DateTime, default=_now)
    updated_at = Column(DateTime, default=_now)

    user = relationship("User", back_populates="cases")
    chats = relationship("Chat", back_populates="case")
    documents = relationship("Document", back_populates="case")


class Session(Base):
    __tablename__ = "sessions"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    token_jti = Column(String(64), unique=True, index=True)
    refresh_jti = Column(String(64), unique=True, index=True)
    device = Column(String(255), default="")
    ip = Column(String(50), default="")  # truncated IP only, never raw
    created_at = Column(DateTime, default=_now)
    revoked = Column(Boolean, default=False)


class Chat(Base):
    __tablename__ = "chats"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    mode = Column(String(20), default="general")  # general|lawyer
    title = Column(String(255), default="Новый диалог")
    pinned = Column(Boolean, default=False)
    # IDEAS.md #30: folder (case) the chat belongs to; NULL = no case.
    case_id = Column(Integer, ForeignKey("cases.id"), nullable=True)
    created_at = Column(DateTime, default=_now)
    updated_at = Column(DateTime, default=_now)

    user = relationship("User", back_populates="chats")
    case = relationship("Case", back_populates="chats")
    messages = relationship("Message", back_populates="chat", cascade="all, delete-orphan")
    attachments = relationship("ChatAttachment", back_populates="chat",
                               cascade="all, delete-orphan")


class Message(Base):
    __tablename__ = "messages"
    id = Column(Integer, primary_key=True)
    chat_id = Column(Integer, ForeignKey("chats.id"), nullable=False)
    role = Column(String(20), nullable=False)  # user|assistant|system
    content = Column(Text, default="")
    sources_json = Column(Text, default="[]")
    model = Column(String(100), default="")
    tokens = Column(Integer, default=0)
    rating = Column(Integer, nullable=True)  # 1 | -1
    rating_reason = Column(String(500), default="")
    # Idea #33: follow-up question suggestions stored with the answer
    # (JSON list of strings); shown again when the history is re-read.
    suggestions_json = Column(Text, default="[]")
    # M-A6: client idempotency key (scoped per chat) for POST /messages.
    client_msg_id = Column(String(64), default="")
    # Quality-queue moderation (admin/support): "" = not reviewed,
    # "reviewed" = checked, "dismissed" = rejected as not an issue.
    quality_status = Column(String(20), default="")
    quality_note = Column(Text, default="")
    quality_reviewed_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=_now)

    chat = relationship("Chat", back_populates="messages")


class ChatAttachment(Base):
    """A file attached to a chat message (idea: chat attachments).

    Uploaded first (pending, message_id NULL), linked to the user
    message it is sent with. The extracted text is stored so the
    answer can be built from the file's content; the file itself lives
    on disk under a UUID name (see uploads.safe_upload_path).
    """
    __tablename__ = "chat_attachments"
    id = Column(Integer, primary_key=True)
    chat_id = Column(Integer, ForeignKey("chats.id"), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    message_id = Column(Integer, ForeignKey("messages.id"), nullable=True)
    filename = Column(String(255), default="")
    mime = Column(String(100), default="")
    size_bytes = Column(Integer, default=0)
    path = Column(String(500), default="")
    text = Column(Text, default="")
    created_at = Column(DateTime, default=_now)

    chat = relationship("Chat", back_populates="attachments")

    message = relationship("Message")


class Document(Base):
    __tablename__ = "documents"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    template_slug = Column(String(100), default="")
    title = Column(String(255), default="")
    status = Column(String(20), default="active")  # active|trash
    current_version = Column(Integer, default=1)
    favorite = Column(Boolean, default=False)
    # IDEAS.md #30: folder (case) the document belongs to; NULL = no case.
    case_id = Column(Integer, ForeignKey("cases.id"), nullable=True)
    created_at = Column(DateTime, default=_now)
    updated_at = Column(DateTime, default=_now)

    user = relationship("User", back_populates="documents")
    case = relationship("Case", back_populates="documents")
    versions = relationship("DocumentVersion", back_populates="document",
                            cascade="all, delete-orphan")


class DocumentVersion(Base):
    __tablename__ = "document_versions"
    id = Column(Integer, primary_key=True)
    document_id = Column(Integer, ForeignKey("documents.id"), nullable=False)
    version = Column(Integer, default=1)
    answers_json = Column(Text, default="{}")
    docx_path = Column(String(500), default="")
    pdf_path = Column(String(500), default="")
    created_by = Column(String(50), default="user")
    created_at = Column(DateTime, default=_now)

    document = relationship("Document", back_populates="versions")


class Template(Base):
    __tablename__ = "templates"
    id = Column(Integer, primary_key=True)
    slug = Column(String(100), unique=True, index=True, nullable=False)
    category = Column(String(100), default="")
    title = Column(String(255), default="")
    schema_json = Column(Text, default="{}")
    version = Column(Integer, default=1)
    published = Column(Boolean, default=True)
    updated_at = Column(DateTime, default=_now)


class KnowledgeChunk(Base):
    __tablename__ = "knowledge_chunks"
    id = Column(String(100), primary_key=True)
    act = Column(String(255), default="")
    article = Column(String(50), default="")
    part = Column(String(50), default="")
    edition_date = Column(String(20), default="")
    text = Column(Text, default="")
    source_url = Column(String(500), default="")
    tags = Column(String(500), default="")


class UsageCounter(Base):
    __tablename__ = "usage_counters"
    # H6: one counter row per (user, day) — enforced in DDL for fresh
    # DBs; pre-existing DBs get the equivalent unique index from
    # db.ensure_schema(). Without it, concurrent first-of-day inserts
    # create duplicate rows and check_limit undercounts.
    __table_args__ = (UniqueConstraint("user_id", "date",
                                       name="uq_usage_counters_user_date"),)
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    date = Column(String(10), nullable=False)  # YYYY-MM-DD
    chat_requests = Column(Integer, default=0)
    lawyer_requests = Column(Integer, default=0)
    docs_generated = Column(Integer, default=0)
    tokens = Column(Integer, default=0)
    cost_usd = Column(Float, default=0.0)  # real model cost (P0-2)


class Payment(Base):
    __tablename__ = "payments"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    tariff = Column(String(50), default="")
    amount = Column(Integer, default=0)  # kopecks, never Float (H-07, M-10)
    currency = Column(String(10), default="RUB")
    provider = Column(String(50), default="", nullable=False)
    status = Column(String(20), default="pending")  # pending|paid|failed|refunded
    period = Column(String(20), default="month")
    auto_renew = Column(Boolean, default=True)
    external_id = Column(String(100), default="", unique=True, index=True)
    created_at = Column(DateTime, default=_now)


class Setting(Base):
    __tablename__ = "settings"
    key = Column(String(100), primary_key=True)
    value_json = Column(Text, default="{}")
    updated_by = Column(Integer, nullable=True)
    updated_at = Column(DateTime, default=_now)


class PromptVersion(Base):
    __tablename__ = "prompt_versions"
    id = Column(Integer, primary_key=True)
    kind = Column(String(50), nullable=False)  # lawyer|general|review|title|clause
    text = Column(Text, default="")
    version = Column(Integer, default=1)
    active = Column(Boolean, default=False)
    created_by = Column(Integer, nullable=True)
    created_at = Column(DateTime, default=_now)


class AuditLog(Base):
    __tablename__ = "audit_log"
    id = Column(Integer, primary_key=True)
    actor_id = Column(Integer, nullable=True)
    action = Column(String(100), nullable=False)
    entity = Column(String(100), default="")
    entity_id = Column(String(100), default="")
    before_json = Column(Text, default="")
    after_json = Column(Text, default="")
    created_at = Column(DateTime, default=_now)


class Backup(Base):
    """Encrypted DB backup (IDEAS.md #27): metadata row; the encrypted
    blob itself is a file in BACKUP_DIR. The passphrase is never stored —
    without it the file cannot be decrypted (see app/backups.py)."""
    __tablename__ = "backups"
    id = Column(Integer, primary_key=True)
    filename = Column(String(255), default="", nullable=False)
    db_kind = Column(String(20), default="sqlite")  # sqlite|postgresql
    size_bytes = Column(Integer, default=0)
    sha256 = Column(String(64), default="")  # of the encrypted blob
    created_by = Column(Integer, nullable=True)
    created_at = Column(DateTime, default=_now)


class Review(Base):
    __tablename__ = "reviews"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    filename = Column(String(255), default="")
    text = Column(Text, default="")
    score = Column(Integer, default=0)
    risks_json = Column(Text, default="[]")
    # clause-diff section of the review report (JSON, same style as
    # risks_json): {"template": {...}|null, "matched_by": ...,
    # "no_template_found": bool, "missing": [{clause_id, title,
    # template_slug, template_url}]}. Empty ("{}") for reviews created
    # before clause-diff — GET recomputes it from the stored text then.
    clause_diff_json = Column(Text, default="{}")
    # Explicit template slug the review was requested against ("" when
    # auto-detected): GET recompute of pre-clause-diff reviews reuses
    # it instead of dropping to auto-detect (review LOW, 2026-11-29).
    template_slug = Column(String(100), default="")
    report_pdf_path = Column(String(500), default="")
    created_at = Column(DateTime, default=_now)


class PasswordReset(Base):
    """Reset codes: salted slow hash (M-S7, pbkdf2) in DB, TTL 10 min,
    max 5 attempts, one active. The column is 255 chars: the pbkdf2
    format ``pbkdf2$100000$<salt hex>$<hash hex>`` is ~111 chars."""
    __tablename__ = "password_resets"
    id = Column(Integer, primary_key=True)
    email = Column(String(255), index=True, nullable=False)
    code_hash = Column(String(255), nullable=False)
    expires_at = Column(DateTime, nullable=False)
    attempts = Column(Integer, default=0)
    used = Column(Boolean, default=False)
    created_at = Column(DateTime, default=_now)


class SearchLog(Base):
    __tablename__ = "search_log"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    query = Column(String(500), default="")
    domains_json = Column(Text, default="[]")
    results_count = Column(Integer, default=0)
    created_at = Column(DateTime, default=_now)


class SearchCache(Base):
    """Cache of web-search results (real-web-search).

    Key: sha256 of normalized query + provider + domain filter +
    consultant-open flag. Results are public legal info (no user data),
    so one shared cache is safe. TTL is enforced on read (1 hour);
    stale rows are overwritten on the next miss.
    """
    __tablename__ = "search_cache"
    key = Column(String(64), primary_key=True)
    results_json = Column(Text, default="[]")
    meta_json = Column(Text, default="{}")
    created_at = Column(DateTime, default=_now)
