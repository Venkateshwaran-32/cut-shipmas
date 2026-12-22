from types import SimpleNamespace

from calorie_range.openai_backend import OpenAIBackend
from calorie_range.backends import ModelRequest
from calorie_range.schema import model_schema
from calorie_range.backends import BackendTimeout, BackendUnavailable


def request():
    return ModelRequest("sys", "user", (), model_schema())


def test_openai_request_uses_schema_and_completion_token_field():
    body = OpenAIBackend().build_request(request())
    assert body["response_format"]["type"] == "json_schema"
    assert body["response_format"]["json_schema"]["name"] == "meal"
    assert body["max_completion_tokens"] == 4000
    assert "max_tokens" not in body


def test_local_uses_verified_schema_max_tokens_and_zero_cost():
    backend = OpenAIBackend(local=True, max_tokens=200)
    body = backend.build_request(request())
    assert body["max_tokens"] == 1500
    assert body["response_format"]["type"] == "json_schema"
    response = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="{}", tool_calls=None), finish_reason="stop")],
                               usage=SimpleNamespace(prompt_tokens=11, completion_tokens=7), model="local-model", id="x")
    reply = backend.parse_response(response, 0.1)
    assert reply.cost_usd == 0.0
    assert reply.usage["input_tokens"] == 11
    assert reply.usage["output_tokens"] == 7


def test_optional_key_overrides_environment(monkeypatch):
    backend = OpenAIBackend(api_key="one-call-key")
    assert backend.api_key == "one-call-key"


def test_openai_errors_are_mapped_without_echoing_key(monkeypatch):
    from unittest.mock import Mock
    from types import SimpleNamespace
    import openai

    client = Mock()
    request_info = SimpleNamespace(headers={}, method="POST", url="https://example.test")
    client.chat.completions.create.side_effect = openai.APITimeoutError(request=request_info)
    monkeypatch.setattr("openai.OpenAI", lambda **kwargs: client)
    monkeypatch.setenv("OPENAI_API_KEY", "do-not-echo-this")
    try:
        OpenAIBackend().complete(request())
    except BackendTimeout as exc:
        assert "do-not-echo-this" not in str(exc)
    else:
        raise AssertionError("timeout should be mapped")
