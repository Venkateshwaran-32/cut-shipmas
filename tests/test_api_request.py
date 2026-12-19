"""API backend tests against a fake client: the request shape, the reply
mapping, error mapping, and backend loading. No network, no SDK needed."""
from __future__ import annotations

import json
import sys
import unittest
from types import SimpleNamespace

from calorie_range import (
    BackendRefusal, BackendTimeout, BackendUnavailable, ModelRequest, ToolCallAttempted, analyse,
    load_backend, model_schema,
)
from calorie_range.api_backend import ApiBackend, map_sdk_error
from calorie_range.backends import Image
from tests.fakes import FakeBackend, fixture_bytes, reply_body

GOOD = json.dumps(reply_body("good"))
FORBIDDEN_KEYS = {"tools", "tool_choice", "temperature", "top_p", "top_k", "thinking", "stop_sequences"}


def sdk_message(blocks=None, stop_reason="end_turn"):
    """An object shaped like an SDK message, with a thinking block before the text."""
    if blocks is None:
        blocks = [SimpleNamespace(type="thinking", thinking="(summary)"), SimpleNamespace(type="text", text=GOOD)]
    usage = SimpleNamespace(input_tokens=1200, output_tokens=310, cache_creation_input_tokens=0,
                            cache_read_input_tokens=None)
    return SimpleNamespace(content=blocks, stop_reason=stop_reason, model="claude-sonnet-5-5", usage=usage,
                           stop_details=SimpleNamespace(category="bio", explanation=""), _request_id="req_test_1")


class FakeClient:
    """Records ``with_options`` and ``messages.create`` calls and returns a canned message."""

    def __init__(self, message):
        self.message = message
        self.options = []
        self.calls = []
        self.messages = self

    def with_options(self, **options):
        self.options.append(options)
        return self

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.message


class ClientBackend:
    """Routes ``analyse`` through ``ApiBackend.send`` with a fake client."""

    def __init__(self, client, **kwargs):
        self.api = ApiBackend(**kwargs)
        self.client = client

    def complete(self, req):
        return self.api.send(self.client, req)


def request(n_images=2):
    images = tuple(Image(media_type="image/png", b64="AAAA%d" % i) for i in range(n_images))
    return ModelRequest(system="rules", user="meal data", images=images, schema=model_schema(), timeout_s=30)


class RequestShapeTest(unittest.TestCase):
    def test_top_level_keys(self):
        kwargs = ApiBackend().build_request(request())
        self.assertEqual(set(kwargs), {"model", "max_tokens", "system", "messages", "output_config"})
        self.assertFalse(FORBIDDEN_KEYS & set(kwargs))
        self.assertEqual(kwargs["system"], "rules")

    def test_images_first_then_text(self):
        messages = ApiBackend().build_request(request(2))["messages"]
        self.assertEqual(len(messages), 1)
        self.assertEqual(messages[0]["role"], "user")
        content = messages[0]["content"]
        self.assertEqual([block["type"] for block in content], ["image", "image", "text"])
        self.assertEqual(content[0]["source"], {"type": "base64", "media_type": "image/png", "data": "AAAA0"})
        self.assertEqual(content[2], {"type": "text", "text": "meal data"})

    def test_structured_output_and_pinned_effort(self):
        req = request()
        config = ApiBackend().build_request(req)["output_config"]
        self.assertEqual(config["effort"], "medium")
        self.assertEqual(config["format"], {"type": "json_schema", "schema": req.schema})
        backend = ApiBackend(model="claude-haiku-5-5", effort="low", max_tokens=2000)
        kwargs = backend.build_request(req)
        self.assertEqual((kwargs["model"], kwargs["max_tokens"]), ("claude-haiku-5-5", 2000))
        self.assertEqual(kwargs["output_config"]["effort"], "low")

    def test_request_is_plain_json(self):
        kwargs = ApiBackend().build_request(request())
        self.assertEqual(json.loads(json.dumps(kwargs)), kwargs)

    def test_bad_settings_rejected(self):
        for kwargs in ({"effort": "extreme"}, {"max_tokens": 0}, {"max_tokens": True}, {"max_tokens": "9"}):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    ApiBackend(**kwargs)


class SendTest(unittest.TestCase):
    def test_send_uses_timeout_and_maps_the_reply(self):
        client = FakeClient(sdk_message())
        req = request()
        reply = ApiBackend().send(client, req)
        self.assertEqual(client.options, [{"timeout": 30}])
        self.assertEqual(client.calls, [ApiBackend().build_request(req)])
        self.assertEqual(reply.text, GOOD)
        self.assertEqual(reply.model, "claude-sonnet-5-5")
        self.assertEqual(reply.usage, {"input_tokens": 1200, "output_tokens": 310,
                                       "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0})
        self.assertIsNone(reply.cost_usd)
        self.assertEqual(reply.request_id, "req_test_1")
        self.assertEqual(reply.stop_reason, "end_turn")
        self.assertGreaterEqual(reply.latency_s, 0)

    def test_refusal(self):
        client = FakeClient(sdk_message(stop_reason="refusal"))
        with self.assertRaises(BackendRefusal) as caught:
            ApiBackend().send(client, request())
        self.assertIn("bio", str(caught.exception))
        self.assertEqual(caught.exception.reply.usage["input_tokens"], 1200)

    def test_tool_call_tripwire(self):
        blocks = [SimpleNamespace(type="tool_use", id="t1", name="read_file", input={"path": "secret.txt"})]
        for message in (sdk_message(blocks), sdk_message(stop_reason="tool_use")):
            with self.assertRaises(ToolCallAttempted):
                ApiBackend().send(FakeClient(message), request())

    def test_analyse_end_to_end_through_a_fake_client(self):
        client = FakeClient(sdk_message())
        photos = [fixture_bytes("plate.png"), fixture_bytes("label.png")]
        analysis = analyse(photos, "half eaten", backend=ClientBackend(client))
        sent = client.calls[0]
        self.assertFalse(FORBIDDEN_KEYS & set(sent))
        self.assertEqual([b["type"] for b in sent["messages"][0]["content"]], ["image", "image", "text"])
        self.assertIn("<note>\nhalf eaten\n</note>", sent["messages"][0]["content"][-1]["text"])
        self.assertEqual(analysis.result["kcal"], 495)
        self.assertEqual(analysis.reply.request_id, "req_test_1")


class LiveSwitchTest(unittest.TestCase):
    def test_complete_is_switched_off_and_never_imports_the_sdk(self):
        loaded_before = "anthropic" in sys.modules
        with self.assertRaises(BackendUnavailable):
            ApiBackend().complete(request())
        self.assertEqual("anthropic" in sys.modules, loaded_before)

    def test_analyse_reports_the_switched_off_backend(self):
        with self.assertRaises(BackendUnavailable):
            analyse([fixture_bytes("plate.png")], backend=load_backend("api"))


class FakeConnectionError(Exception):
    pass


class FakeTimeoutError(FakeConnectionError):
    pass


class FakeStatusError(Exception):
    def __init__(self, status_code, message):
        super().__init__(message)
        self.status_code = status_code
        self.message = message


FAKE_SDK = SimpleNamespace(APIConnectionError=FakeConnectionError, APITimeoutError=FakeTimeoutError,
                           APIStatusError=FakeStatusError)


class SdkErrorMappingTest(unittest.TestCase):
    def test_mapping(self):
        self.assertIsInstance(map_sdk_error(FakeTimeoutError(), FAKE_SDK), BackendTimeout)
        self.assertIsInstance(map_sdk_error(FakeConnectionError(), FAKE_SDK), BackendUnavailable)
        mapped = map_sdk_error(FakeStatusError(429, "rate limited"), FAKE_SDK)
        self.assertIsInstance(mapped, BackendUnavailable)
        self.assertIn("429", str(mapped))
        self.assertIsNone(map_sdk_error(KeyError("x"), FAKE_SDK))


class LoadBackendTest(unittest.TestCase):
    def test_api_spec(self):
        backend = load_backend("api", model="claude-opus-5-5", effort="high", max_tokens=8000)
        self.assertIsInstance(backend, ApiBackend)
        self.assertEqual((backend.model, backend.effort, backend.max_tokens), ("claude-opus-5-5", "high", 8000))

    def test_module_factory_spec(self):
        backend = load_backend("tests.fakes:FakeBackend")
        self.assertIsInstance(backend, FakeBackend)

    def test_bad_specs(self):
        for spec in ("", "nope", ":Factory", "module:"):
            with self.subTest(spec=spec):
                with self.assertRaises(ValueError):
                    load_backend(spec)
        for spec in ("no_such_module_for_tests:Factory", "tests.fakes:NoSuchFactory", "tests.fakes:FIXTURES"):
            with self.subTest(spec=spec):
                with self.assertRaises(BackendUnavailable):
                    load_backend(spec)


if __name__ == "__main__":
    unittest.main()
