"""Admin tariff overrides (stub-sweep): effective tariffs apply to
limits and prices, bad values are rejected up front (422) and ignored
when read back from storage. Overrides are restored after each test —
the settings row is shared by the whole suite."""
import json

from conftest import make_chat


def _set_tariffs(client, admin_headers, tariffs):
    r = client.put("/api/settings/admin",
                   json={"tariffs": tariffs}, headers=admin_headers)
    assert r.status_code == 200, r.text


def _restore(client, admin_headers):
    # NOTE: PUT deep-merges, so {"tariffs": {}} would NOT clear an
    # override — restore the built-in values explicitly instead.
    _set_tariffs(client, admin_headers,
                 {"free": {"lawyer_per_day": 10},
                  "standard": {"price": 990}})


def test_tariffs_endpoint_returns_defaults(client):
    r = client.get("/api/tariffs")
    assert r.status_code == 200
    by_id = {t["id"]: t for t in r.json()}
    assert by_id["free"]["lawyer_per_day"] == 10
    assert by_id["standard"]["price"] == 990
    assert by_id["pro"]["docs_per_month"] == -1


def test_override_changes_limit(client, user_headers, admin_headers):
    try:
        _set_tariffs(client, admin_headers,
                     {"free": {"lawyer_per_day": 1}})
        tariffs = {t["id"]: t for t in client.get("/api/tariffs").json()}
        assert tariffs["free"]["lawyer_per_day"] == 1
        headers, _ = user_headers
        chat_id = make_chat(client, headers, "lawyer")
        r = client.post(f"/api/chats/{chat_id}/messages",
                        json={"content": "вопрос 1", "stream": False},
                        headers=headers)
        assert r.status_code == 200, r.text
        r = client.post(f"/api/chats/{chat_id}/messages",
                        json={"content": "вопрос 2", "stream": False},
                        headers=headers)
        assert r.status_code == 402
    finally:
        _restore(client, admin_headers)
    # Restored: the next user gets the built-in limit again.
    tariffs = {t["id"]: t for t in client.get("/api/tariffs").json()}
    assert tariffs["free"]["lawyer_per_day"] == 10


def test_override_changes_price(client, user_headers, admin_headers):
    try:
        _set_tariffs(client, admin_headers,
                     {"standard": {"price": 12345}})
        headers, _ = user_headers
        r = client.post("/api/billing/subscribe",
                        json={"tariff": "standard", "period": "month"},
                        headers=headers)
        assert r.status_code == 200, r.text
        assert r.json()["amount_kopecks"] == 1234500
    finally:
        _restore(client, admin_headers)


def test_tariff_validation_422(client, admin_headers):
    bad = [
        {"nope": {"price": 1}},                       # unknown tariff
        {"free": "not an object"},                    # patch must be object
        {"free": {"general_per_day": 5}},             # not editable
        {"free": {"price": -1}},                      # below minimum
        {"free": {"price": 1.5}},                     # must be int
        {"free": {"price": True}},                    # bool is not int
        {"free": {"docs_per_month": -2}},             # below -1
    ]
    for payload in bad:
        r = client.put("/api/settings/admin",
                       json={"tariffs": payload}, headers=admin_headers)
        assert r.status_code == 422, (payload, r.text)
    r = client.put("/api/settings/admin",
                   json={"tariffs": "not an object"},
                   headers=admin_headers)
    assert r.status_code == 422


def test_bad_stored_values_ignored(client):
    """Garbage written straight to the settings row (e.g. by an older
    build) must not break limits or prices — fail closed to defaults."""
    from app.db import SessionLocal
    from app.models import Setting

    db = SessionLocal()
    row = db.get(Setting, "admin")
    before = row.value_json if row else None
    garbage = {"tariffs": {"free": {"lawyer_per_day": "много",
                                    "price": -5},
                           "standard": {"price": 1.5},
                           "nope": {"price": 1},
                           "pro": "not a dict"}}
    if row is None:
        db.add(Setting(key="admin", value_json=json.dumps(garbage)))
    else:
        row.value_json = json.dumps(garbage)
    db.commit()
    db.close()
    try:
        tariffs = {t["id"]: t for t in client.get("/api/tariffs").json()}
        assert tariffs["free"]["lawyer_per_day"] == 10
        assert tariffs["free"]["price"] == 0
        assert tariffs["standard"]["price"] == 990
        assert tariffs["pro"]["price"] == 2990
    finally:
        db = SessionLocal()
        row = db.get(Setting, "admin")
        if before is None:
            if row is not None:
                db.delete(row)
        else:
            row.value_json = before
        db.commit()
        db.close()
