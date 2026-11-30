"""Daily model-cost cap (IDEAS.md #24).

The request-count limit never bounded token cost: a free user with
10 lawyer requests/day could send 10 max-length messages with deep
search and burn real OpenRouter money. UsageCounter.cost_usd is
already accumulated after every model call (deps.bump_counter); now
deps.check_limit also enforces tariff max_cost_usd_per_day BEFORE
the model call (402, kind "cost"). Mock mode spends 0.0, so the cap
never binds there.
"""
from datetime import date

import pytest
from conftest import make_chat


def _get_user(email):
    from app.db import SessionLocal
    from app.models import User

    db = SessionLocal()
    try:
        return db.query(User).filter_by(email=email.lower()).first()
    finally:
        db.close()


def _seed_cost(email, cost_usd):
    """Set today's accumulated model cost for the user, return user id."""
    from app.db import SessionLocal
    from app.models import UsageCounter, User

    db = SessionLocal()
    try:
        user = db.query(User).filter_by(email=email.lower()).first()
        assert user is not None
        row = db.query(UsageCounter).filter_by(
            user_id=user.id, date=date.today().isoformat()).first()
        if row is None:
            row = UsageCounter(user_id=user.id,
                               date=date.today().isoformat())
            db.add(row)
        row.cost_usd = cost_usd
        db.commit()
        return user.id
    finally:
        db.close()


def _tiny_cap_tariff(monkeypatch, cap):
    """Make check_limit see a tariff with a tiny cost cap.

    Only app.deps.get_tariff is patched (check_limit's own import);
    the rest of the app keeps the real tariffs.
    """
    from app.tariffs import TARIFFS

    base = dict(TARIFFS["free"])
    base["max_cost_usd_per_day"] = cap
    monkeypatch.setattr("app.deps.get_tariff",
                        lambda name, db=None: dict(base))


# --- tariff table ----------------------------------------------------------


def test_every_tariff_has_cost_cap():
    from app.tariffs import TARIFFS

    for tariff_id, tariff in TARIFFS.items():
        cap = tariff.get("max_cost_usd_per_day")
        assert cap is None or cap >= 0, tariff_id
    assert TARIFFS["free"]["max_cost_usd_per_day"] == 0.15
    assert TARIFFS["standard"]["max_cost_usd_per_day"] == 2.0
    assert TARIFFS["pro"]["max_cost_usd_per_day"] == 5.0
    assert TARIFFS["team"]["max_cost_usd_per_day"] == 5.0


def test_limit_exceeded_response_cost_names_the_cap():
    from app.tariffs import TARIFFS, limit_exceeded_response

    body = limit_exceeded_response(TARIFFS["free"], "cost")
    assert body["kind"] == "cost"
    assert "$0.15" in body["message"]
    assert "в день" in body["message"]
    assert "завтра" in body["message"]


# --- check_limit unit tests ------------------------------------------------


def test_check_limit_raises_402_when_cost_cap_hit(client, user_headers,
                                                  monkeypatch):
    """Spent >= cap blocks the next chat message (lawyer kind)."""
    from fastapi import HTTPException

    from app.db import SessionLocal
    from app.deps import check_limit

    _, email = user_headers
    _tiny_cap_tariff(monkeypatch, 0.01)
    _seed_cost(email, 0.01)
    db = SessionLocal()
    try:
        user = _get_user(email)
        with pytest.raises(HTTPException) as exc:
            check_limit(db, user, "lawyer")
        assert exc.value.status_code == 402
        assert exc.value.detail["kind"] == "cost"
    finally:
        db.close()


def test_check_limit_passes_below_cost_cap(client, user_headers,
                                           monkeypatch):
    from app.db import SessionLocal
    from app.deps import check_limit

    _, email = user_headers
    _tiny_cap_tariff(monkeypatch, 0.01)
    _seed_cost(email, 0.009)
    db = SessionLocal()
    try:
        check_limit(db, _get_user(email), "lawyer")
        check_limit(db, _get_user(email), "general")
    finally:
        db.close()


def test_check_limit_cost_cap_does_not_block_docs(client, user_headers,
                                                  monkeypatch):
    """Docs generation is template-based (no model call): the cost cap
    must not block it, even when today's model spend is over the cap."""
    from app.db import SessionLocal
    from app.deps import check_limit

    _, email = user_headers
    _tiny_cap_tariff(monkeypatch, 0.01)
    _seed_cost(email, 5.0)
    db = SessionLocal()
    try:
        check_limit(db, _get_user(email), "docs")
    finally:
        db.close()


def test_check_limit_no_cap_means_unlimited(client, user_headers,
                                            monkeypatch):
    from app.db import SessionLocal
    from app.deps import check_limit

    _, email = user_headers
    _tiny_cap_tariff(monkeypatch, None)
    _seed_cost(email, 999.0)
    db = SessionLocal()
    try:
        check_limit(db, _get_user(email), "lawyer")
    finally:
        db.close()


# --- API tests ---------------------------------------------------------------


def test_send_message_402_when_cost_cap_hit(client, user_headers,
                                           monkeypatch):
    """POST /api/chats/{id}/messages returns 402 (kind cost) when the
    user's daily model spend already hit the tariff cap — the LLM is
    never called and no message is persisted."""
    headers, email = user_headers
    chat_id = make_chat(client, headers, "lawyer")
    _tiny_cap_tariff(monkeypatch, 0.01)
    _seed_cost(email, 0.02)
    r = client.post(f"/api/chats/{chat_id}/messages",
                    json={"content": "привет", "stream": False},
                    headers=headers)
    assert r.status_code == 402, r.text
    assert r.json()["detail"]["kind"] == "cost"
    msgs = client.get(f"/api/chats/{chat_id}/messages",
                      headers=headers).json()["messages"]
    assert msgs == []


def test_send_message_ok_below_cost_cap(client, user_headers, monkeypatch):
    """Below the cap a message still goes through (mock mode, cost 0)."""
    headers, email = user_headers
    chat_id = make_chat(client, headers, "general")
    _tiny_cap_tariff(monkeypatch, 0.01)
    _seed_cost(email, 0.005)
    r = client.post(f"/api/chats/{chat_id}/messages",
                    json={"content": "привет", "stream": False},
                    headers=headers)
    assert r.status_code == 200, r.text


def test_billing_usage_exposes_cost_cap(client, user_headers):
    """GET /api/billing/usage shows the cap and the remaining cost
    budget, so the frontend can display it without a new endpoint."""
    headers, _ = user_headers
    body = client.get("/api/billing/usage", headers=headers).json()
    assert body["tariff"]["max_cost_usd_per_day"] == 0.15
    assert body["used"]["cost_usd_today"] == 0.0
    assert body["remaining"]["cost_usd"] == 0.15
