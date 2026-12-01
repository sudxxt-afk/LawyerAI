"""Antivirus scan of uploads via ClamAV (IDEAS.md #4/#32).

A fake clamd speaks the real INSTREAM protocol (zINSTREAM + 4-byte
length-prefixed chunks + zero terminator) so the client, the framing
and the verdict parsing are tested without a daemon. Live-daemon
verification with EICAR is a manual step (see IDEAS.md §32).
"""
import socket
import struct
import threading
import time

import pytest
from fastapi import HTTPException

from app import config
from app.antivirus import ClamavError, scan_bytes, scan_upload
from app.uploads import validate_upload
from conftest import make_chat

# Standard AV test file (not malware): ClamAV's own database flags it
# as "Eicar-Test-Signature". 68 bytes, plain ASCII.
EICAR = (b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!"
         b"$H+H*")
CLEAN_TXT = "Договор аренды квартиры.\nСтороны договорились.\n".encode()


def _recv_exact(conn, n):
    buf = b""
    while len(buf) < n:
        part = conn.recv(n - len(buf))
        if not part:
            raise ConnectionError("clamd closed the connection early")
        buf += part
    return buf


class FakeClamd(threading.Thread):
    """One-shot clamd: reads one INSTREAM stream, answers one verdict.

    ``verdict`` is the full response line, e.g. ``"stream: OK"`` or
    ``"stream: Eicar-Test-Signature FOUND"``. ``reply=None`` means close
    without answering; ``delay`` stalls before answering (timeout test).
    ``received`` holds every byte the client sent (framing assertions).
    The reply is NUL-terminated like a real clamd ("z"-commands answer
    with ``\\x00``); ``terminator`` can switch it to ``\\n`` to prove
    the client accepts both.
    """

    def __init__(self, verdict="stream: OK", *, delay=0.0, reply=True,
                 unix_path=None, terminator=b"\x00"):
        super().__init__(daemon=True)
        self.verdict = verdict
        self.delay = delay
        self.reply = reply
        self.terminator = terminator
        self.unix_path = unix_path
        self.received = b""
        self.served = threading.Event()
        if unix_path is not None:
            self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self.sock.bind(unix_path)
            self.port = None
        else:
            self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.sock.bind(("127.0.0.1", 0))
            self.port = self.sock.getsockname()[1]
        self.sock.listen(1)
        self.sock.settimeout(10)

    def run(self):
        try:
            conn, _ = self.sock.accept()
        except OSError:
            return
        with conn:
            conn.settimeout(5)
            try:
                buf = b""
                while not buf.endswith(b"\0"):
                    part = conn.recv(1)
                    if not part:
                        return
                    buf += part
                self.received += buf
                while True:
                    hdr = _recv_exact(conn, 4)
                    (n,) = struct.unpack(">I", hdr)
                    self.received += hdr
                    if n == 0:
                        break
                    self.received += _recv_exact(conn, n)
                self.served.set()
                if self.delay:
                    time.sleep(self.delay)
                if self.reply:
                    conn.sendall(self.verdict.encode() + self.terminator)
            except OSError:
                return

    def stop(self):
        try:
            self.sock.close()
        except OSError:
            pass


@pytest.fixture()
def enable_clamav(monkeypatch, tmp_path):
    """Point the app at a fake clamd; yields a starter for the server."""
    monkeypatch.setattr(config, "CLAMAV_ENABLED", True)
    monkeypatch.setattr(config, "CLAMAV_SOCKET", "")
    monkeypatch.setattr(config, "CLAMAV_HOST", "127.0.0.1")
    monkeypatch.setattr(config, "CLAMAV_TIMEOUT_S", 5.0)

    started = []

    def _start(verdict="stream: OK", **kwargs):
        server = FakeClamd(verdict, **kwargs)
        server.start()
        monkeypatch.setattr(config, "CLAMAV_PORT", server.port)
        started.append(server)
        return server

    yield _start
    for server in started:
        server.stop()


def _free_port():
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


# --- scan_bytes: protocol ------------------------------------------------

def test_scan_clean(enable_clamav):
    enable_clamav("stream: OK")
    result = scan_bytes(CLEAN_TXT)
    assert result.status == "clean"
    assert result.signature is None


def test_scan_newline_terminated_reply_also_accepted(enable_clamav):
    # A non-clamd server (or an old-style one) may answer with "\n".
    enable_clamav("stream: OK", terminator=b"\n")
    assert scan_bytes(CLEAN_TXT).status == "clean"


def test_scan_infected_parses_signature(enable_clamav):
    enable_clamav("stream: Eicar-Test-Signature FOUND")
    result = scan_bytes(EICAR)
    assert result.status == "infected"
    assert result.signature == "Eicar-Test-Signature"


def test_scan_error_line_raises(enable_clamav):
    enable_clamav("stream: ERROR: INSTREAM size limit exceeded")
    with pytest.raises(ClamavError):
        scan_bytes(CLEAN_TXT)


def test_scan_garbage_line_raises(enable_clamav):
    enable_clamav("PONG")
    with pytest.raises(ClamavError):
        scan_bytes(CLEAN_TXT)


def test_scan_connection_refused(monkeypatch):
    monkeypatch.setattr(config, "CLAMAV_ENABLED", True)
    monkeypatch.setattr(config, "CLAMAV_SOCKET", "")
    monkeypatch.setattr(config, "CLAMAV_HOST", "127.0.0.1")
    monkeypatch.setattr(config, "CLAMAV_PORT", _free_port())
    monkeypatch.setattr(config, "CLAMAV_TIMEOUT_S", 2.0)
    with pytest.raises(ClamavError):
        scan_bytes(CLEAN_TXT)


def test_scan_timeout(monkeypatch):
    monkeypatch.setattr(config, "CLAMAV_ENABLED", True)
    monkeypatch.setattr(config, "CLAMAV_SOCKET", "")
    monkeypatch.setattr(config, "CLAMAV_HOST", "127.0.0.1")
    monkeypatch.setattr(config, "CLAMAV_TIMEOUT_S", 0.2)
    server = FakeClamd("stream: OK", delay=2.0)
    server.start()
    try:
        monkeypatch.setattr(config, "CLAMAV_PORT", server.port)
        with pytest.raises(ClamavError):
            scan_bytes(CLEAN_TXT)
    finally:
        server.stop()


def test_scan_closed_without_reply(enable_clamav):
    enable_clamav("stream: OK", reply=False)
    with pytest.raises(ClamavError):
        scan_bytes(CLEAN_TXT)


def test_instream_framing_and_chunking(enable_clamav):
    server = enable_clamav("stream: OK")
    data = b"A" * 150_000  # > 2 chunks of 64 KiB
    assert scan_bytes(data).status == "clean"
    assert server.served.wait(timeout=5)
    expected = b"zINSTREAM\0"
    for off in range(0, len(data), 64 * 1024):
        chunk = data[off:off + 64 * 1024]
        expected += struct.pack(">I", len(chunk)) + chunk
    expected += struct.pack(">I", 0)
    assert server.received == expected


def test_scan_unix_socket(monkeypatch, tmp_path):
    path = str(tmp_path / "clamd.sock")
    server = FakeClamd("stream: OK", unix_path=path)
    server.start()
    try:
        monkeypatch.setattr(config, "CLAMAV_ENABLED", True)
        monkeypatch.setattr(config, "CLAMAV_SOCKET", path)
        monkeypatch.setattr(config, "CLAMAV_TIMEOUT_S", 5.0)
        assert scan_bytes(CLEAN_TXT).status == "clean"
        assert server.served.wait(timeout=5)
    finally:
        server.stop()


# --- scan_upload: HTTP mapping -------------------------------------------

def test_scan_upload_disabled_is_noop(monkeypatch):
    # Daemon absent AND port closed: disabled means no connection attempt.
    monkeypatch.setattr(config, "CLAMAV_ENABLED", False)
    monkeypatch.setattr(config, "CLAMAV_SOCKET", "")
    monkeypatch.setattr(config, "CLAMAV_HOST", "127.0.0.1")
    monkeypatch.setattr(config, "CLAMAV_PORT", _free_port())
    assert scan_upload(CLEAN_TXT) is None
    assert scan_upload(EICAR) is None


def test_scan_upload_infected_is_422(enable_clamav):
    enable_clamav("stream: Eicar-Test-Signature FOUND")
    with pytest.raises(HTTPException) as exc:
        scan_upload(EICAR)
    assert exc.value.status_code == 422
    assert "Eicar-Test-Signature" in exc.value.detail


def test_scan_upload_daemon_down_is_503(monkeypatch):
    monkeypatch.setattr(config, "CLAMAV_ENABLED", True)
    monkeypatch.setattr(config, "CLAMAV_SOCKET", "")
    monkeypatch.setattr(config, "CLAMAV_HOST", "127.0.0.1")
    monkeypatch.setattr(config, "CLAMAV_PORT", _free_port())
    monkeypatch.setattr(config, "CLAMAV_TIMEOUT_S", 2.0)
    with pytest.raises(HTTPException) as exc:
        scan_upload(CLEAN_TXT)
    assert exc.value.status_code == 503


# --- validate_upload: the shared gate ------------------------------------

def test_validate_upload_eicar_txt_is_422(enable_clamav):
    enable_clamav("stream: Eicar-Test-Signature FOUND")
    with pytest.raises(HTTPException) as exc:
        validate_upload("eicar.txt", EICAR, 1024 * 1024)
    assert exc.value.status_code == 422


def test_validate_upload_clean_txt_passes(enable_clamav):
    enable_clamav("stream: OK")
    assert validate_upload("contract.txt", CLEAN_TXT, 1024 * 1024) == "txt"


def test_validate_upload_daemon_down_is_503(monkeypatch):
    monkeypatch.setattr(config, "CLAMAV_ENABLED", True)
    monkeypatch.setattr(config, "CLAMAV_SOCKET", "")
    monkeypatch.setattr(config, "CLAMAV_HOST", "127.0.0.1")
    monkeypatch.setattr(config, "CLAMAV_PORT", _free_port())
    monkeypatch.setattr(config, "CLAMAV_TIMEOUT_S", 2.0)
    with pytest.raises(HTTPException) as exc:
        validate_upload("contract.txt", CLEAN_TXT, 1024 * 1024)
    assert exc.value.status_code == 503


def test_validate_upload_disabled_ignores_missing_daemon(monkeypatch):
    monkeypatch.setattr(config, "CLAMAV_ENABLED", False)
    monkeypatch.setattr(config, "CLAMAV_PORT", _free_port())
    assert validate_upload("contract.txt", CLEAN_TXT, 1024 * 1024) == "txt"


# --- endpoint: chat attachments ------------------------------------------

def _upload(client, headers, chat_id, name, data):
    return client.post(f"/api/chats/{chat_id}/attachments",
                       files={"file": (name, data, "text/plain")},
                       headers=headers)


def test_endpoint_eicar_attachment_is_422(client, user_headers,
                                          enable_clamav):
    enable_clamav("stream: Eicar-Test-Signature FOUND")
    headers, _ = user_headers
    chat_id = make_chat(client, headers, "lawyer")
    r = _upload(client, headers, chat_id, "eicar.txt", EICAR)
    assert r.status_code == 422, r.text
    assert "Eicar-Test-Signature" in r.text


def test_endpoint_clean_attachment_passes_with_clamav(client, user_headers,
                                                      enable_clamav):
    enable_clamav("stream: OK")
    headers, _ = user_headers
    chat_id = make_chat(client, headers, "lawyer")
    r = _upload(client, headers, chat_id, "contract.txt", CLEAN_TXT)
    assert r.status_code == 200, r.text
