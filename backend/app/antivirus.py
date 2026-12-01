"""Antivirus scan of uploads via ClamAV (IDEAS.md #4/#32).

Uploads (contract review + chat attachments) go through
``uploads.validate_upload``; when ClamAV is enabled, the file bytes
are streamed to a clamd daemon over the INSTREAM command before the
file is stored or parsed. No signature matching lives in this module:
the verdict comes from the daemon's own database (EICAR included).

Disabled by default (``CLAMAV_ENABLED=false``): uploads behave
exactly as before and no connection is attempted. When enabled but
the daemon is unreachable or answers garbage, uploads fail CLOSED
(503) — an unscanned file must not slip through as if it were clean.

Config (``app/config.py``, env): ``CLAMAV_ENABLED``,
``CLAMAV_HOST`` (default 127.0.0.1), ``CLAMAV_PORT`` (default 3310),
``CLAMAV_SOCKET`` (unix socket path — wins over host/port when set),
``CLAMAV_TIMEOUT_S`` (default 30). No new dependencies: stdlib
``socket`` only. In docker-compose the daemon is the ``clamav``
service behind the ``antivirus`` profile.
"""
import socket
import struct

from fastapi import HTTPException

from . import config

_CHUNK_SIZE = 64 * 1024


class ClamavError(Exception):
    """ClamAV daemon unreachable or answered with a protocol error."""


class ScanResult:
    """Verdict from clamd: ``status`` is ``"clean"`` or ``"infected"``."""

    __slots__ = ("status", "signature")

    def __init__(self, status: str, signature: str | None = None):
        self.status = status
        self.signature = signature

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"ScanResult(status={self.status!r}, signature={self.signature!r})"


def clamav_enabled() -> bool:
    """True only when the admin explicitly enabled ClamAV scanning."""
    return bool(getattr(config, "CLAMAV_ENABLED", False))


def _connect() -> socket.socket:
    """Connect to clamd (unix socket wins over TCP) or raise ClamavError."""
    timeout = float(getattr(config, "CLAMAV_TIMEOUT_S", 30) or 30)
    sock_path = (getattr(config, "CLAMAV_SOCKET", "") or "").strip()
    if sock_path:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        try:
            sock.connect(sock_path)
        except OSError as exc:
            sock.close()
            raise ClamavError(
                f"ClamAV unix-socket {sock_path} недоступен: {exc}") from exc
        return sock
    host = (getattr(config, "CLAMAV_HOST", "127.0.0.1") or "127.0.0.1").strip()
    port = int(getattr(config, "CLAMAV_PORT", 3310) or 3310)
    try:
        sock = socket.create_connection((host, port), timeout=timeout)
    except OSError as exc:
        raise ClamavError(f"ClamAV {host}:{port} недоступен: {exc}") from exc
    sock.settimeout(timeout)
    return sock


def scan_bytes(data: bytes) -> ScanResult:
    """Stream ``data`` to clamd (INSTREAM) and parse its verdict.

    Raises ClamavError on transport problems, a dropped connection,
    an overlong answer or any line that is neither ``stream: OK`` nor
    ``stream: <signature> FOUND``.
    """
    sock = _connect()
    try:
        sock.sendall(b"zINSTREAM\0")
        view = memoryview(data)
        for off in range(0, len(data), _CHUNK_SIZE):
            chunk = view[off:off + _CHUNK_SIZE]
            sock.sendall(struct.pack(">I", len(chunk)))
            sock.sendall(chunk)
        sock.sendall(struct.pack(">I", 0))
        # "z"-commands (INSTREAM included) are answered NUL-terminated
        # ("stream: OK\x00"), like the PING answer "PONG\x00" — a plain
        # "\n" is accepted too, for non-clamd servers and tests.
        resp = b""
        while not resp.endswith(b"\x00") and not resp.endswith(b"\n"):
            part = sock.recv(4096)
            if not part:
                raise ClamavError("ClamAV оборвал соединение без ответа")
            resp += part
            if len(resp) > 4096:
                raise ClamavError("Слишком длинный ответ ClamAV")
        line = resp.decode("utf-8", "replace").strip("\x00 \t\r\n")
    except OSError as exc:
        raise ClamavError(f"Ошибка обмена с ClamAV: {exc}") from exc
    finally:
        try:
            sock.close()
        except OSError:
            pass
    if line == "stream: OK":
        return ScanResult("clean")
    if line.startswith("stream: ") and line.endswith(" FOUND"):
        return ScanResult("infected", line[len("stream: "):-len(" FOUND")])
    raise ClamavError(f"Неожиданный ответ ClamAV: {line!r}")


def scan_upload(data: bytes) -> None:
    """Scan one upload when ClamAV is enabled; no-op when disabled.

    Infected file -> HTTP 422 naming the signature (never the file
    content). Daemon problem while enabled -> HTTP 503 (fail-closed).
    """
    if not clamav_enabled():
        return
    try:
        result = scan_bytes(data)
    except ClamavError:
        raise HTTPException(
            503,
            "Антивирусная проверка временно недоступна, попробуйте позже")
    if result.status == "infected":
        raise HTTPException(
            422, f"Файл отклонён антивирусом: {result.signature or 'вредоносный файл'}")
