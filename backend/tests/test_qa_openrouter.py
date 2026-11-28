"""OpenRouter client: mock mode without a key, real calls with a mocked HTTP.

Plan §12 + builder contract (API.md): all LLM calls go through OpenRouter
(https://openrouter.ai/api/v1, OpenAI-compatible POST /chat/completions).
No key -> MOCK mode: log "mock mode, no OPENROUTER_API_KEY", return a
structured legal answer from local RAG, make ZERO HTTP calls.
With a key -> real call with Authorization: Bearer <key>, correct model,
streaming SSE passthrough; on 5xx/timeout -> one retry, then fallback.

Two layers:
1. RUNNABLE: .env.example documents the required vars; a MockTransport
   harness self-test proving the expected OpenRouter request/response
   shape (the harness the builder's tests should reuse).
2. CONTRACT tests — SKIPPED until backend/app/llm.py exists.
"""
import json
import os

import pytest

from qa_reference import (
    LAWYERAI_ROOT,
    OPENROUTER_BASE,
    REQUIRED_ENV_VARS,
    require_backend_module,
)

CANNED_COMPLETION = {
    "id": "gen-test",
    "choices": [{"message": {"role": "assistant",
                             "content": "Короткий вывод: да, обменять можно."},
                 "finish_reason": "stop"}],
    "usage": {"prompt_tokens": 120, "completion_tokens": 30, "total_tokens": 150},
}


class TestEnvConfig:
    def test_env_example_documents_openrouter_vars(self):
        env_example = (LAWYERAI_ROOT / "backend" / ".env.example").read_text()
        for var in ("OPENROUTER_API_KEY", "OPENROUTER_API_BASE",
                    "OPENROUTER_MODEL", "OPENROUTER_LAWYER_MODEL",
                    "OPENROUTER_CHEAP_MODEL"):
            assert var in env_example, var

    def test_env_example_uses_openrouter_base(self):
        env_example = (LAWYERAI_ROOT / "backend" / ".env.example").read_text()
        assert OPENROUTER_BASE in env_example

    def test_no_hardcoded_key_in_repo(self):
        """No sk-or-... / sk-ant-... / real-looking key anywhere in code."""
        import re
        hits = []
        for root, _dirs, files in os.walk(LAWYERAI_ROOT / "backend"):
            if ".venv" in root:
                continue
            for f in files:
                if f.endswith(".py"):
                    text = (LAWYERAI_ROOT / "backend" / root / f).read_text(errors="ignore")
                    if re.search(r"sk-(or|ant)-[A-Za-z0-9]{10,}", text):
                        hits.append(f)
        assert not hits, hits


class TestMockTransportHarness:
    """Self-test of the mock harness itself: proves the expected
    OpenRouter request/response contract the builder must implement."""

    def test_canned_completion_shape(self):
        httpx = pytest.importorskip("httpx")

        def handler(request):
            assert str(request.url) == f"{OPENROUTER_BASE}/chat/completions"
            assert request.headers["authorization"] == "Bearer test-key"
            body = json.loads(request.content)
            assert body["model"] == "deepseek/deepseek-chat-v3.1"
            assert body["messages"][0]["role"] == "system"
            assert body["messages"][-1]["role"] == "user"
            return httpx.Response(200, json=CANNED_COMPLETION)

        client = httpx.Client(transport=httpx.MockTransport(handler))
        r = client.post(f"{OPENROUTER_BASE}/chat/completions", json={
            "model": "deepseek/deepseek-chat-v3.1",
            "messages": [{"role": "system", "content": "Ты юрист."},
                         {"role": "user", "content": "Можно ли вернуть товар?"}],
        }, headers={"Authorization": "Bearer test-key"})
        assert r.status_code == 200
        assert r.json()["choices"][0]["message"]["content"].startswith("Короткий вывод")
        assert r.json()["usage"]["total_tokens"] == 150

    def test_sse_chunks_concatenate(self):
        sse = (
            'data: {"choices":[{"delta":{"content":"Короткий"}}]}\n\n'
            'data: {"choices":[{"delta":{"content":" вывод"}}]}\n\n'
            'data: [DONE]\n\n'
        )
        out = []
        for line in sse.splitlines():
            line = line.strip()
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                continue
            out.append(json.loads(payload)["choices"][0]["delta"]["content"])
        assert "".join(out) == "Короткий вывод"


class TestBackendOpenRouterClient:
    """CONTRACT tests against the real llm module.

    Real API: llm.is_mock_mode() (reads module-level API_KEY),
    llm.chat_complete(messages, ...) raising llm._MockMode without a key,
    llm.mock_lawyer_answer(query, sources, style='simple').
    Note: API_KEY is read once at import, so tests patch the module
    attribute directly instead of the environment.
    """

    def test_no_key_means_mock_mode(self, monkeypatch):
        llm = require_backend_module("llm")
        monkeypatch.setattr(llm, "API_KEY", "")
        assert llm.is_mock_mode() is True

    def test_chat_complete_without_key_raises_mock_mode(self, monkeypatch):
        llm = require_backend_module("llm")
        monkeypatch.setattr(llm, "API_KEY", "")
        with pytest.raises(llm._MockMode):
            llm.chat_complete([{"role": "user", "content": "привет"}])

    def test_mock_lawyer_answer_is_structured(self, monkeypatch):
        rag = require_backend_module("rag")
        llm = require_backend_module("llm")
        monkeypatch.setattr(llm, "API_KEY", "")
        sources = rag.get_kb().search("меня уволили без причины", top_k=3)
        answer = llm.mock_lawyer_answer("меня уволили без причины", sources)
        assert "Короткий вывод" in answer
        assert "Источники" in answer
        assert "81" in answer  # must cite the retrieved ТК ст. 81

    def test_with_key_calls_openrouter_with_correct_shape(self, monkeypatch):
        httpx = pytest.importorskip("httpx")
        llm = require_backend_module("llm")
        monkeypatch.setattr(llm, "API_KEY", "test-key")
        seen = {}

        class FakeResponse:
            status_code = 200

            def raise_for_status(self):
                pass

            def json(self):
                return CANNED_COMPLETION

        class FakeClient:
            def __init__(self, *a, **k):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def post(self, url, headers=None, json=None):
                seen["url"] = url
                seen["auth"] = headers.get("Authorization")
                seen["body"] = json
                return FakeResponse()

        monkeypatch.setattr(httpx, "Client", FakeClient)
        # chat_complete returns (text, usage) — unpack, don't treat it
        # as a plain string.
        text, usage = llm.chat_complete(
            [{"role": "user", "content": "привет"}],
            model="deepseek/deepseek-chat-v3.1")
        assert "Короткий вывод" in text
        assert usage["total_tokens"] == 150
        assert seen["url"] == f"{OPENROUTER_BASE}/chat/completions"
        assert seen["auth"] == "Bearer test-key"
        assert seen["body"]["model"] == "deepseek/deepseek-chat-v3.1"

    def test_server_error_raises_for_caller_fallback(self, monkeypatch):
        """chat_complete itself does NOT retry/fall back on 5xx — it
        raises, and the chats router catches it and falls back to mock.
        This test pins that contract: the raise must happen (silently
        swallowing the error here would hide outages)."""
        httpx = pytest.importorskip("httpx")
        llm = require_backend_module("llm")
        monkeypatch.setattr(llm, "API_KEY", "test-key")

        class FakeErrorResponse:
            status_code = 500

            def raise_for_status(self):
                raise httpx.HTTPStatusError("boom", request=None, response=None)

            def json(self):
                return {"error": "boom"}

        class FakeClient:
            def __init__(self, *a, **k):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def post(self, *a, **k):
                return FakeErrorResponse()

        monkeypatch.setattr(httpx, "Client", FakeClient)
        with pytest.raises(httpx.HTTPStatusError):
            llm.chat_complete([{"role": "user", "content": "увольнение"}])
