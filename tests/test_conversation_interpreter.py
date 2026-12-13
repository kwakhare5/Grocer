import json

import httpx
import pytest

from grocer_backend.conversation_interpreter import GroqConversationInterpreter


@pytest.mark.asyncio
async def test_interpreter_sends_only_sanitized_text_and_returns_typed_plan():
    shopper_text = "Find milk and show me my cart"
    response = {
        "groups": [
            {
                "dependent": False,
                "actions": [{"kind": "search", "reference": "milk", "quantity": None}],
                "conditions": [],
            },
            {
                "dependent": False,
                "actions": [{"kind": "cart_read", "reference": None, "quantity": None}],
                "conditions": [],
            },
        ],
        "question": None,
    }

    def provider(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert str(request.url) == "https://api.groq.com/openai/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer fake-local-key"
        payload = json.loads(request.content)
        assert payload["model"] == "openai/gpt-oss-120b"
        assert [item["role"] for item in payload["messages"]] == ["system", "user"]
        assert payload["messages"][1]["content"] == shopper_text
        assert request.extensions["timeout"]["read"] == 8.0
        assert "tools" not in payload
        assert "fake-local-key" not in request.content.decode()
        schema = payload["response_format"]["json_schema"]
        assert schema["strict"] is True
        for shape in [schema["schema"], *schema["schema"]["$defs"].values()]:
            assert shape["additionalProperties"] is False
            assert set(shape["required"]) == set(shape["properties"])
        return _completion(response)

    plan = await GroqConversationInterpreter("fake-local-key", httpx.MockTransport(provider)).interpret(
        sanitized_text=shopper_text,
    )

    assert plan is not None
    assert plan.model_dump() == response


def _completion(value: object, finish_reason: str = "stop") -> httpx.Response:
    return httpx.Response(200, json={
        "choices": [{"finish_reason": finish_reason, "message": {"content": json.dumps(value)}}],
    })


@pytest.mark.asyncio
@pytest.mark.parametrize("text", [
    "",
    "   ",
    "x" * 241,
    "Call 90000 00000",
    "The address is Sample Street",
    "Flat 2B, Sample Street",
    "Flat#2, Sample Street",
    "42 Sample Lane",
    "Sample House",
    "Sample Shopper",
    "My name is Sample Shopper",
    "gsk_mocksecretletters",
    "sk_live_mocksecretletters",
    "fake-local-key",
])
async def test_private_and_oversized_messages_are_not_sent(text):
    def provider(request: httpx.Request) -> httpx.Response:
        pytest.fail("Rejected text reached the HTTP transport")

    interpreter = GroqConversationInterpreter("fake-local-key", httpx.MockTransport(provider))
    assert await interpreter.interpret(sanitized_text=text) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("response", [
    httpx.Response(429),
    httpx.Response(302, headers={"Location": "https://example.test/"}),
    httpx.Response(200, content=b"invalid JSON"),
    httpx.Response(200, content=b"x" * 32769),
    httpx.Response(200, json={"choices": [{"message": {"content": "invalid JSON"}}]}),
    _completion({"groups": [], "question": None}, "length"),
    _completion({"groups": [], "question": None, "provider_id": "opaque"}),
    _completion({"groups": [], "question": "Call 90000 00000"}),
    _completion({"groups": [], "question": "Is it Flat#2, Sample Street?"}),
    _completion({"groups": [], "question": "Is it sk_live_mocksecretletters?"}),

    _completion({
        "groups": [{
            "dependent": False,
            "actions": [{"kind": "search", "reference": "fake-local-key", "quantity": None}],
            "conditions": [],
        }],
        "question": None,
    }),
    _completion({
        "groups": [{
            "dependent": False,
            "actions": [{"kind": "cart_add", "reference": "milk", "quantity": "2"}],
            "conditions": [],
        }],
        "question": None,
    }),
    _completion({
        "groups": [{
            "dependent": True,
            "actions": [{"kind": "cart_add", "reference": "milk", "quantity": 2}],
            "conditions": [],
        }],
        "question": None,
    }),
    _completion({
        "groups": [{
            "dependent": False,
            "actions": [{"kind": "search", "reference": "milk", "quantity": None}],
        }],
        "question": None,
    }),
])
async def test_unsuccessful_and_malformed_responses_fail_closed(response):
    calls = []

    def provider(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return response

    interpreter = GroqConversationInterpreter("fake-local-key", httpx.MockTransport(provider))
    assert await interpreter.interpret(sanitized_text="Find milk") is None
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_connection_timeout_fails_closed():
    def provider(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("Synthetic read timeout", request=request)

    interpreter = GroqConversationInterpreter("fake-local-key", httpx.MockTransport(provider))
    assert await interpreter.interpret(sanitized_text="Find milk") is None
