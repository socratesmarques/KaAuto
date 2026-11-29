import asyncio
import json
from unittest.mock import AsyncMock

import httpx
import pytest

from kaauto.domain import Answer, Question, Settings
from kaauto.solver import Solver, SolverError, validate

QUESTION = Question("Dois mais dois?", ("4", "6"), 0.99)


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com/v1",
        "https://key@example.com/v1",
        "https://example.com/v1?key=abc",
        "https://example.com:invalid/v1",
    ],
)
def test_rejects_insecure_or_credentialed_urls(url):
    with pytest.raises(ValueError):
        validate(Settings(url, "model", "secret"))


def test_missing_key_is_allowed_on_loopback_only():
    validate(Settings("http://127.0.0.1:8765/v1", "demo", ""))
    with pytest.raises(ValueError, match="chave"):
        validate(Settings("https://example.com/v1", "model", ""))


def solve(response, monkeypatch):
    async def run():
        solver = Solver(Settings("http://127.0.0.1/v1", "demo", ""))
        post = AsyncMock(return_value=response)
        monkeypatch.setattr(solver.client, "post", post)
        try:
            return await solver.answer(QUESTION), post
        finally:
            await solver.close()

    return asyncio.run(run())


def response(content, *, status=200):
    return httpx.Response(
        status,
        request=httpx.Request("POST", "http://127.0.0.1"),
        json={"choices": [{"message": {"content": content}}]},
    )


def test_valid_answer_sends_structured_question(monkeypatch):
    answer, post = solve(response('{"option":1,"confidence":0.9}'), monkeypatch)
    assert answer == Answer(0, 0.9)
    sent = post.call_args.kwargs["json"]
    payload = json.loads(sent["messages"][-1]["content"])
    assert payload["alternativas"] == {"1": "4", "2": "6"}


def test_abstention_is_not_an_error(monkeypatch):
    answer, _ = solve(response('{"option":null,"confidence":0}'), monkeypatch)
    assert answer.index is None


@pytest.mark.parametrize(
    "content",
    [
        '{"option":3,"confidence":0.99}',
        '{"option":true,"confidence":0.99}',
        '{"option":1,"confidence":NaN}',
        '{"option":1,"confidence":"high"}',
        "no JSON",
    ],
)
def test_invalid_answers_are_rejected(content, monkeypatch):
    with pytest.raises(SolverError, match="inválida"):
        solve(response(content), monkeypatch)


def test_api_error_does_not_render_response_body(monkeypatch):
    with pytest.raises(SolverError, match=r"^API retornou HTTP 401\.$"):
        solve(response("body with private diagnostics", status=401), monkeypatch)


def test_ollama_native_api_uses_schema_and_no_bearer_key(monkeypatch):
    from kaauto.solver import OLLAMA_MODEL, OLLAMA_URL

    async def run():
        solver = Solver(Settings(OLLAMA_URL, OLLAMA_MODEL, "unexpected-key"))
        reply = httpx.Response(
            200,
            request=httpx.Request("POST", OLLAMA_URL + "/chat"),
            json={"message": {"content": '{"alternativa":"6","confianca":0.91}'}},
        )
        post = AsyncMock(return_value=reply)
        monkeypatch.setattr(solver.client, "post", post)
        try:
            assert "authorization" not in solver.client.headers
            await solver.warm_up()
            assert post.call_args.args == (OLLAMA_URL + "/generate",)
            assert await solver.answer(QUESTION) == Answer(1, 0.91)
            assert post.call_args.args == (OLLAMA_URL + "/chat",)
            body = post.call_args.kwargs["json"]
            assert not body["stream"]
            assert body["format"]["properties"]["alternativa"]["enum"] == [None, "4", "6"]
            assert body["keep_alive"] == "15m"
        finally:
            await solver.close()

    asyncio.run(run())


def test_missing_ollama_model_has_actionable_error(monkeypatch):
    from kaauto.solver import OLLAMA_MODEL, OLLAMA_URL

    async def run():
        solver = Solver(Settings(OLLAMA_URL, OLLAMA_MODEL, ""))
        reply = httpx.Response(404, request=httpx.Request("POST", OLLAMA_URL + "/chat"))
        monkeypatch.setattr(solver.client, "post", AsyncMock(return_value=reply))
        try:
            with pytest.raises(SolverError, match="ollama pull"):
                await solver.answer(QUESTION)
        finally:
            await solver.close()

    asyncio.run(run())
