"""Upload validation (H-01): magic bytes, size by tariff, uuid file names,
page/character limits. Never trust the extension or the client filename.
"""
import io
import os
import uuid
import zipfile

from fastapi import HTTPException

from .antivirus import scan_upload

MAX_PAGES = 200
MAX_CHARS = 500_000
# M-S5: bound on DOCX decompression — a zip bomb (tiny file expanding
# to gigabytes of XML) must be rejected before python-docx parses it.
# 50 MB uncompressed / 1000 zip entries is far above any real contract.
MAX_DOCX_UNCOMPRESSED_BYTES = 50_000_000
MAX_DOCX_ENTRIES = 1000
UPLOAD_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                          "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)


def validate_upload(filename: str, data: bytes, max_bytes: int) -> str:
    """Return the safe extension ('pdf'|'docx'|'txt') or raise 400/413/422/503."""
    if len(data) > max_bytes:
        raise HTTPException(413, "Файл превышает лимит тарифа")
    if not data:
        raise HTTPException(400, "Пустой файл")
    lower = (filename or "").lower()
    if data[:4] == b"%PDF":
        ext = "pdf"
    elif data[:4] == b"PK\x03\x04":
        # DOCX must contain word/document.xml inside the zip
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                if "word/document.xml" not in z.namelist():
                    raise HTTPException(400, "Файл не является документом DOCX")
                # M-S5: bound decompression BEFORE parsing — a zip bomb
                # is rejected here, not after python-docx expands it.
                entries = z.infolist()
                if len(entries) > MAX_DOCX_ENTRIES:
                    raise HTTPException(
                        400, "Архив DOCX содержит слишком много файлов")
                total = sum(info.file_size for info in entries)
                if total > MAX_DOCX_UNCOMPRESSED_BYTES:
                    raise HTTPException(
                        400, "Архив DOCX превышает лимит распаковки")
        except zipfile.BadZipFile:
            raise HTTPException(400, "Повреждённый архив DOCX")
        ext = "docx"
    elif lower.endswith(".txt"):
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            raise HTTPException(400, "Текстовый файл должен быть в UTF-8")
        ext = "txt"
    else:
        raise HTTPException(400, "Недопустимый тип файла: принимаются PDF, DOCX, TXT")
    # IDEAS.md #32: antivirus scan AFTER the cheap format rejections
    # and BEFORE the file is stored or parsed. Disabled by default
    # (no-op); when enabled, an infected file is 422 and a dead
    # daemon is 503 (fail-closed).
    scan_upload(data)
    return ext


def safe_upload_path(ext: str) -> str:
    """UUID-based path; the original filename is stored in the DB only."""
    return os.path.join(UPLOAD_DIR, f"{uuid.uuid4().hex}.{ext}")


def check_text_limits(text: str, pages: int = 0):
    if pages > MAX_PAGES:
        raise HTTPException(400, f"Документ превышает лимит {MAX_PAGES} страниц")
    if len(text) > MAX_CHARS:
        raise HTTPException(400, f"Текст превышает лимит {MAX_CHARS} символов")
