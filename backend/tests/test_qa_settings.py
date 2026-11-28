"""Settings persistence + tariff limits.

Plan §13: user settings (7 tabs), admin settings (models, search,
prompts, templates, tariffs, content, moderation, system) and §15
tariffs. Settings must persist across requests AND across a restart;
admin settings require an admin role; tariff limits are enforced with
402 + upgrade hint, never silently.
"""
import pytest

from qa_reference import SETTINGS_TABS, TARIFFS, require_backend_module, spec_daily_limit


class TestSettingsSpec:
    """Spec sanity: the 7 user-settings tabs from plan §13.1 are all
    covered by the test contract below."""

    def test_all_seven_tabs_covered(self):
        assert set(SETTINGS_TABS) == {
            "profile", "chats", "documents", "notifications",
            "security", "data", "appearance",
        }

    def test_every_tab_has_fields(self):
        for tab, fields in SETTINGS_TABS.items():
            assert len(fields) >= 2, tab

    def test_tariff_table_matches_api_md(self):
        assert TARIFFS["free"] == (10, 20, 1)
        assert TARIFFS["standard"] == (200, 500, 30)
        assert TARIFFS["pro"][0] == 1000 and TARIFFS["pro"][2] >= 10 ** 6


class TestTariffArithmeticReference:
    @pytest.mark.parametrize("used,allowed", [(0, True), (9, True), (10, False)])
    def test_free_lawyer_limit_10_per_day(self, used, allowed):
        assert spec_daily_limit("free", "lawyer", used) is allowed

    @pytest.mark.parametrize("used,allowed", [(0, True), (19, True), (20, False)])
    def test_free_general_limit_20_per_day(self, used, allowed):
        assert spec_daily_limit("free", "general", used) is allowed

    def test_standard_limit_200(self):
        assert spec_daily_limit("standard", "lawyer", 199) is True
        assert spec_daily_limit("standard", "lawyer", 200) is False

    def test_pro_limit_1000(self):
        assert spec_daily_limit("pro", "lawyer", 999) is True
        assert spec_daily_limit("pro", "lawyer", 1000) is False


class TestSettingsAPI:
    """CONTRACT tests — run only when the FastAPI app exists."""

    def _client_and_token(self):
        main = require_backend_module("main")
        from fastapi.testclient import TestClient
        from qa_reference import unique_email
        c = TestClient(main.app)
        r = c.post("/api/auth/register", json={
            "email": unique_email("qa-settings"), "password": "Test12345!",
            "name": "QA", "user_type": "lawyer", "consent": True})
        token = r.json()["access_token"]
        return c, {"Authorization": f"Bearer {token}"}

    def test_settings_round_trip_persists(self):
        c, headers = self._client_and_token()
        payload = {
            "profile": {"name": "QA Tester", "region": "Дагестан"},
            "chats": {"lawyer_style": "simple", "show_sources": True},
            "documents": {"default_format": "pdf"},
        }
        r = c.put("/api/settings", json=payload, headers=headers)
        assert r.status_code == 200, r.text
        got = c.get("/api/settings", headers=headers).json()
        assert got["profile"]["name"] == "QA Tester"
        assert got["profile"]["region"] == "Дагестан"
        assert got["chats"]["lawyer_style"] == "simple"
        assert got["documents"]["default_format"] == "pdf"

    def test_settings_survive_new_client(self):
        """Persistence across a restart: new TestClient, same DB."""
        c, headers = self._client_and_token()
        c.put("/api/settings", json={"profile": {"name": "Persisted"}},
              headers=headers)
        main = require_backend_module("main")
        from fastapi.testclient import TestClient
        c2 = TestClient(main.app)
        got = c2.get("/api/settings", headers=headers).json()
        assert got["profile"]["name"] == "Persisted"

    def test_admin_settings_require_admin(self):
        c, headers = self._client_and_token()
        r = c.get("/api/settings/admin", headers=headers)
        assert r.status_code == 403, "non-admin must not read admin settings"

    def test_tariffs_endpoint_matches_spec(self):
        c, _ = self._client_and_token()
        tariffs = {t["id"]: t for t in c.get("/api/tariffs").json()}
        assert tariffs["free"]["lawyer_per_day"] == 10
        assert tariffs["free"]["general_per_day"] == 20
        assert tariffs["free"]["docs_per_month"] == 1
        assert tariffs["standard"]["lawyer_per_day"] == 200
