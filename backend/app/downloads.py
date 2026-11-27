"""Signed download links (C-07): HMAC-SHA256, separate DOWNLOAD_SECRET,
TTL 15 minutes, signature + owner check, never a path from the request.
"""
import hashlib
import hmac
import time

from fastapi import HTTPException

from . import config

TTL_SECONDS = 900  # 15 minutes


def signed_url(doc_id: int, user_id: int, fmt: str = "docx",
               ttl: int = TTL_SECONDS) -> str:
    exp = int(time.time()) + ttl
    msg = f"{doc_id}:{user_id}:{fmt}:{exp}".encode()
    sig = hmac.new(config.download_secret().encode(), msg,
                   hashlib.sha256).hexdigest()
    return f"/api/documents/{doc_id}/download?format={fmt}&exp={exp}&sig={sig}"


def verify_download(doc_id: int, user_id: int, fmt: str, exp: int, sig: str):
    if not exp or not sig:
        raise HTTPException(403, "Ссылка без подписи")
    if int(time.time()) > int(exp):
        raise HTTPException(410, "Срок действия ссылки истёк")
    msg = f"{doc_id}:{user_id}:{fmt}:{exp}".encode()
    expect = hmac.new(config.download_secret().encode(), msg,
                      hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expect, sig or ""):
        raise HTTPException(403, "Неверная подпись ссылки")
