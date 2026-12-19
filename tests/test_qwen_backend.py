"""Qwen backend tests with fake responses: request shape, reply mapping, cost,
and the full analyse() path. No network, no SDK, no API key."""
from __future__ import annotations

import json
import unittest
from types import SimpleNamespace

from calorie_range import ToolCallAttempted, analyse, load_backend, model_schema
from calorie_range.backends import Image, ModelRequest
from calorie_range.qwen_backend import DEFAULT_BASE_URL, PRICES, QwenBackend, price
from tests.fakes import fixture_bytes, reply_body

GOOD = json.dumps(reply_body("good"))


def chat_response(text=GOOD, finish="stop", tool_calls=None, model="qwen4-max"):
    message = SimpleNamespace(content=text, tool_calls=tool_calls)
    return SimpleNamespace(
        id="chatcmpl-test", model=model,
        choices=[SimpleNamespace(message=message, finish_reason=finish)],
        usage=SimpleNamespace(prompt_tokens=1500, completion_tokens=400),
    )


class FakeQwen(QwenBackend):
    """Skips the network: complete() maps a canned response."""

    def __init__(self, response, **kwargs):
        super().__init__(**kwargs)
        self.response = response
        self.sent = None

    def complete(self, req):
        self.sent = self.build_request(req)
        return self.parse_response(self.response, latency_s=0.5)


REQ = ModelRequest(system="sys", user="usr", images=(Image("image/png", "AAAA"),), schema={"type": "object"})


class RequestShape(unittest.TestCase):
    def test_images_before_text_as_data_urls(self):
        body = QwenBackend(model="qwen3.8-flash").build_request(REQ)
        content = body["messages"][1]["content"]
        self.assertEqual(content[0]["type"], "image_url")
        self.assertTrue(content[0]["image_url"]["url"].startswith("data:image/png;base64,"))
        self.assertEqual(content[-1], {"type": "text", "text": "usr"})

    def test_json_mode_schema_in_system_no_tools(self):
        body = QwenBackend().build_request(REQ)
        self.assertEqual(body["response_format"], {"type": "json_object"})
        self.assertIn("JSON schema", body["messages"][0]["content"])
        self.assertNotIn("tools", body)
        self.assertEqual(body["extra_body"], {"enable_thinking": False})

    def test_region_endpoint(self):
        self.assertIn("ap-southeast-1", DEFAULT_BASE_URL)
        self.assertTrue(DEFAULT_BASE_URL.endswith("/compatible-mode/v1"))


class ReplyMapping(unittest.TestCase):
    def test_usage_cost_and_stop_reason(self):
        reply = QwenBackend(model="qwen4-max").parse_response(chat_response(), latency_s=1.0)
        self.assertEqual(reply.usage["input_tokens"], 1500)
        self.assertEqual(reply.usage["output_tokens"], 400)
        self.assertEqual(reply.stop_reason, "end_turn")
        self.assertAlmostEqual(reply.cost_usd, (1500 * 1.5 + 400 * 4.5) / 1e6)

    def test_length_maps_to_max_tokens(self):
        reply = QwenBackend().parse_response(chat_response(finish="length"), latency_s=1.0)
        self.assertEqual(reply.stop_reason, "max_tokens")

    def test_tool_call_discarded(self):
        with self.assertRaises(ToolCallAttempted):
            QwenBackend().parse_response(chat_response(tool_calls=[object()]), latency_s=1.0)

    def test_unknown_model_has_no_price(self):
        self.assertIsNone(price("not-a-model", 10, 10))
        self.assertTrue(all(len(rate) == 2 for rate in PRICES.values()))


class EndToEnd(unittest.TestCase):
    def test_analyse_through_fake_qwen(self):
        backend = FakeQwen(chat_response())
        analysis = analyse([fixture_bytes("label.png")], backend=backend)
        self.assertIn("kcal", analysis.result)
        self.assertLessEqual(analysis.result["kcal_low"], analysis.result["kcal"])
        self.assertLessEqual(analysis.result["kcal"], analysis.result["kcal_high"])
        self.assertIsNotNone(analysis.reply.cost_usd)
        self.assertEqual(backend.sent["response_format"], {"type": "json_object"})

    def test_loads_by_spec(self):
        backend = load_backend("calorie_range.qwen_backend:QwenBackend", model="qwen3.8-flash")
        self.assertEqual(backend.model, "qwen3.8-flash")

    def test_no_key_is_a_clear_error(self):
        import os
        from calorie_range.backends import BackendUnavailable
        saved = os.environ.pop("DASHSCOPE_API_KEY", None)
        try:
            with self.assertRaises(BackendUnavailable):
                QwenBackend().complete(REQ)
        finally:
            if saved is not None:
                os.environ["DASHSCOPE_API_KEY"] = saved


if __name__ == "__main__":
    unittest.main()
