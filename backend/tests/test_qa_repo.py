"""Repo completeness: every deliverable the plan/API.md promises must exist.

These are RUNNABLE failing tests against the current tree — they are
supposed to fail now and turn green as the builder finishes each area.
Do not delete a failing test to make the suite green; implement the file.
"""
from pathlib import Path

import pytest

from qa_reference import LAWYERAI_ROOT

BACKEND = LAWYERAI_ROOT / "backend"
FRONTEND = LAWYERAI_ROOT / "frontend"
MOBILE = LAWYERAI_ROOT / "mobile"


def _exists(path: Path) -> bool:
    return path.exists()


class TestBackendCompleteness:
    """Real layout (routers/ pattern): app/<module>.py + app/routers/*.py.
    A missing file here is a real gap, not a naming preference."""

    @pytest.mark.parametrize("rel", [
        "app/main.py", "app/llm.py", "app/models.py", "app/db.py",
        "app/seed.py", "app/rag.py", "app/search.py", "app/tariffs.py",
        "app/contracts.py", "app/auth.py", "app/deps.py", "app/validation.py",
        "app/num2words_ru.py",
        "app/routers/auth.py", "app/routers/chats.py", "app/routers/search.py",
        "app/routers/templates.py", "app/routers/documents.py",
        "app/routers/review.py", "app/routers/settings.py",
        "app/routers/billing.py", "app/routers/admin.py", "app/routers/export.py",
    ])
    def test_backend_module_exists(self, rel):
        assert _exists(BACKEND / rel), f"missing backend/{rel}"

    def test_knowledge_base_seeded(self):
        import json
        total = 0
        for path in (BACKEND / "data" / "knowledge").glob("*.json"):
            total += len(json.loads(path.read_text(encoding="utf-8")))
        assert total >= 10, f"only {total} KB chunks, need >= 10"

    def test_templates_seeded(self):
        """seed.py loads backend/templates/*.json into the DB — the
        directory is the source of truth for GET /api/templates."""
        templates = list((BACKEND / "templates").glob("*.json"))
        assert len(templates) >= 12, (
            f"only {len(templates)} backend template files; "
            "templates exist only in research JSON + frontend TS, "
            "so GET /api/templates seeds nothing")

    def test_backend_tests_exist(self):
        tests = list((BACKEND / "tests").glob("test_*.py"))
        assert tests, "backend/tests/ is empty — drop this suite in"

    def test_readme_exists(self):
        assert _exists(LAWYERAI_ROOT / "README.md"), "no README.md at repo root"


class TestFrontendCompleteness:
    def test_entrypoint_exists(self):
        assert _exists(FRONTEND / "src" / "main.tsx"), (
            "index.html loads /src/main.tsx but the file does not exist — "
            "npm run build fails")

    def test_app_router_exists(self):
        assert _exists(FRONTEND / "src" / "App.tsx"), "no src/App.tsx router"

    @pytest.mark.parametrize("page", [
        "Landing", "Dashboard", "ChatPage", "Contracts", "Constructor",
        "Settings", "Documents", "Library", "Review", "Admin",
    ])
    def test_page_exists(self, page):
        assert _exists(FRONTEND / "src" / "pages" / f"{page}.tsx"), (
            f"missing frontend page {page}.tsx")

    def test_billing_and_category_pages_exist_as_exports(self):
        """Billing lives in Pricing.tsx, CategoryPage in Contracts.tsx
        (see App.tsx imports) — check the exports, not filenames."""
        pricing = (FRONTEND / "src" / "pages" / "Pricing.tsx").read_text()
        assert "Billing" in pricing, "Pricing.tsx must export Billing"
        contracts = (FRONTEND / "src" / "pages" / "Contracts.tsx").read_text()
        assert "CategoryPage" in contracts, "Contracts.tsx must export CategoryPage"

    def test_no_deepseek_string_in_ui(self):
        hits = []
        for path in list(FRONTEND.rglob("*.tsx")) + list(FRONTEND.rglob("*.ts")):
            if "node_modules" in str(path):
                continue
            if "deepseek" in path.read_text(errors="ignore").lower():
                hits.append(str(path.relative_to(LAWYERAI_ROOT)))
        assert not hits, f"'DeepSeek' string in UI files: {hits}"

    def test_no_gradients_in_ui(self):
        hits = []
        for path in list(FRONTEND.rglob("*.css")) + list(FRONTEND.rglob("*.tsx")):
            if "node_modules" in str(path):
                continue
            text = path.read_text(errors="ignore").lower()
            if "linear-gradient" in text or "radial-gradient" in text:
                hits.append(str(path.relative_to(LAWYERAI_ROOT)))
        assert not hits, f"gradient in UI files: {hits}"

    def test_logo_copied_to_frontend_public(self):
        assert _exists(FRONTEND / "public" / "logo.webp"), (
            "logo.webp must be copied from assets/ to frontend/public/")


class TestMobileCompleteness:
    def test_mobile_is_not_default_template(self):
        app_tsx = (MOBILE / "App.tsx").read_text()
        assert "Open up App.tsx to start working" not in app_tsx, (
            "mobile/App.tsx is still the untouched Expo template")

    def test_mobile_api_client_exists(self):
        candidates = [MOBILE / "src" / "api.ts", MOBILE / "src" / "api" / "client.ts"]
        assert any(c.exists() for c in candidates), "no mobile API client"

    def test_mobile_has_tabs(self):
        app_tsx = (MOBILE / "App.tsx").read_text()
        src = "".join(p.read_text(errors="ignore")
                      for p in MOBILE.rglob("*.tsx") if "node_modules" not in str(p))
        for tab in ("Чаты", "Договоры", "Документы", "Профиль"):
            assert tab in src, f"mobile tab missing: {tab}"
