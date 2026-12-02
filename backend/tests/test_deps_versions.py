"""IDEAS.md #39: dependency floors are real, and the JWT library stays PyJWT.

- Every package in backend/requirements.txt must be installed at a version
  satisfying its specifier (>= floors, == pins, < caps). A floor bump in
  requirements.txt without an installed upgrade fails here instead of
  silently running on the old version.
- python-jose / ecdsa must stay out of requirements.txt and
  requirements.lock: both carry CVEs with no published fix
  (PYSEC-2026-4298, PYSEC-2026-1325) and were removed in favour of PyJWT.
- app.auth must decode/encode with PyJWT, not the removed library.
"""
import importlib.metadata as md
import re
from pathlib import Path

import pytest
from packaging.specifiers import SpecifierSet

BACKEND_DIR = Path(__file__).resolve().parent.parent

# Libraries with unfixable CVEs (IDEAS.md #39) — never come back.
BANNED = {"python-jose", "jose", "ecdsa"}


def _parse_requirements(path):
    """Yield (dist-name, spec-string) for each requirement line."""
    reqs = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        m = re.match(r"^([A-Za-z0-9_.\-]+)(\[[^\]]*\])?\s*(.*)$", line)
        assert m, f"unparsable requirement line: {raw!r}"
        reqs.append((m.group(1), m.group(3).strip()))
    return reqs


def test_requirements_floors_satisfied():
    reqs = _parse_requirements(BACKEND_DIR / "requirements.txt")
    assert len(reqs) >= 20, "requirements.txt looks truncated"
    missing = []
    violations = []
    for name, spec in reqs:
        try:
            installed = md.version(name)
        except md.PackageNotFoundError:
            missing.append(name)
            continue
        if spec and installed not in SpecifierSet(spec):
            violations.append(f"{name}: installed {installed}, requires {spec}")
    assert not missing, f"requirements.txt packages not installed: {missing}"
    assert not violations, "installed versions below requirements.txt floors:\n" + "\n".join(violations)


def test_no_banned_jwt_libs_in_requirements_or_lock():
    for fname in ("requirements.txt", "requirements.lock"):
        names = {n.lower() for n, _ in _parse_requirements(BACKEND_DIR / fname)}
        assert not (names & BANNED), f"{fname} re-introduces banned libs: {names & BANNED}"


def test_jwt_library_is_pyjwt():
    pytest.importorskip("jwt", reason="PyJWT not installed")
    import jwt

    assert jwt.__version__.split(".")[0] == "2", f"unexpected PyJWT version {jwt.__version__}"
    with pytest.raises(md.PackageNotFoundError):
        md.version("python-jose")
    # The app itself must use PyJWT: encode/decode round-trip through auth.
    from app.auth import create_access_token, decode_token_payload

    token, _jti = create_access_token(12345)
    payload = decode_token_payload(token)
    assert payload is not None and payload.get("sub") == "12345"
    assert payload.get("type") == "access"
