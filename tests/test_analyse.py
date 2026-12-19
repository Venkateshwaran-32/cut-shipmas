"""Tests for ``analyse``: input checks, photo decoding and sniffing, JSON
extraction, stop reasons and the two-pass question flow."""
from __future__ import annotations

import base64
import json
import unittest

from calorie_range import (
    BackendRefusal, BackendTimeout, InputError, InvalidOutput, ToolCallAttempted, analyse,
    extract_json, media_type, model_schema,
)
from calorie_range.prompt import prompt_version
from tests.fakes import FakeBackend, fixture_bytes, make_reply, reply_body, reply_fixture

PNG = fixture_bytes("plate.png")
PNG_B64 = base64.b64encode(PNG).decode("ascii")
GOOD = json.dumps(reply_body("good"))


class InputTest(unittest.TestCase):
    def assertRejected(self, *args, **kwargs):
        backend = FakeBackend(GOOD)
        with self.assertRaises(InputError):
            analyse(*args, backend=backend, **kwargs)
        self.assertEqual(backend.requests, [], "rejected input must not reach the backend")

    def test_empty_input_rejected_before_any_call(self):
        self.assertRejected([])
        self.assertRejected([], "   \n")

    def test_bad_photos_rejected(self):
        self.assertRejected(PNG)
        self.assertRejected([b""])
        self.assertRejected([b"plain text, not an image"])
        self.assertRejected(["not base64 !!!"])
        self.assertRejected([12345])
        self.assertRejected([PNG] * 11)

    def test_bad_note_answers_volume_and_vocab_rejected(self):
        self.assertRejected([PNG], note=None)
        self.assertRejected([PNG], note="x" * 2001)
        self.assertRejected([PNG], answers="Half")
        self.assertRejected([PNG], answers=[{"question": "Rice?"}])
        self.assertRejected([PNG], answers=[("Rice?", "Half")])
        for volume in (9, 2001, "400", 400.0, True):
            with self.subTest(volume=volume):
                self.assertRejected([PNG], volume_ml=volume)
        self.assertRejected([PNG], vocab=[])
        self.assertRejected([PNG], vocab="fried")
        self.assertRejected([PNG], vocab=["fried", 3])
        self.assertRejected([PNG], context=None)

    def test_note_alone_is_enough(self):
        backend = FakeBackend(GOOD)
        analyse([], "two slices of toast", backend=backend)
        request = backend.requests[0]
        self.assertEqual(request.images, ())
        self.assertIn("Photos: none", request.user)


class PhotoTest(unittest.TestCase):
    def sent_images(self, photos):
        backend = FakeBackend(GOOD)
        analyse(photos, backend=backend)
        return backend.requests[0].images

    def test_bytes_base64_and_data_urls_all_decode(self):
        wrapped = "\n".join(PNG_B64[i:i + 76] for i in range(0, len(PNG_B64), 76))
        photos = [PNG, PNG_B64, wrapped, "data:image/png;base64," + PNG_B64, bytearray(PNG)]
        for image in self.sent_images(photos):
            self.assertEqual(image.media_type, "image/png")
            self.assertEqual(image.b64, PNG_B64)

    def test_declared_type_is_ignored(self):
        image = self.sent_images(["data:image/jpeg;base64," + PNG_B64])[0]
        self.assertEqual(image.media_type, "image/png")

    def test_order_is_kept(self):
        drink = fixture_bytes("drink.png")
        images = self.sent_images([PNG, drink])
        self.assertEqual(base64.b64decode(images[1].b64), drink)

    def test_media_type_sniffing(self):
        table = [
            (PNG, "image/png"),
            (b"\xff\xd8\xff\xe0" + b"\x00" * 8, "image/jpeg"),
            (b"GIF87a" + b"\x00" * 6, "image/gif"),
            (b"GIF89a" + b"\x00" * 6, "image/gif"),
            (b"RIFF\x10\x00\x00\x00WEBPVP8 ", "image/webp"),
        ]
        for data, expected in table:
            with self.subTest(expected=expected):
                self.assertEqual(media_type(data), expected)
        for data in (b"RIFF\x10\x00\x00\x00WAVEfmt ", b"%PDF-1.7", b""):
            with self.assertRaises(InputError):
                media_type(data)


class ReplyTest(unittest.TestCase):
    def run_with(self, *script, **kwargs):
        return analyse([PNG], backend=FakeBackend(*script), **kwargs)

    def test_fenced_json(self):
        analysis = self.run_with("```json\n%s\n```" % GOOD)
        self.assertEqual(analysis.result["kcal"], 495)
        self.assertEqual(analysis.repairs, [])

    def test_prose_around_json(self):
        analysis = self.run_with("Here is the estimate:\n%s\nLet me know if the portion differs." % GOOD)
        self.assertEqual(analysis.result["title"], "Rice with vegetable curry")

    def test_extract_json_failures(self):
        for text in ("", "no json here", "{not json}", "[1, 2]", "}{"):
            with self.subTest(text=text):
                with self.assertRaises(InvalidOutput):
                    extract_json(text)

    def test_unparseable_reply_keeps_the_reply_for_usage(self):
        reply = make_reply("sorry, I cannot help", usage={"input_tokens": 900, "output_tokens": 12,
                                                          "cache_creation_input_tokens": 0,
                                                          "cache_read_input_tokens": 0})
        with self.assertRaises(InvalidOutput) as caught:
            self.run_with(reply)
        self.assertIs(caught.exception.reply, reply)

    def test_missing_kcal_is_invalid_output(self):
        body = reply_body("good")
        del body["kcal"]
        with self.assertRaises(InvalidOutput) as caught:
            self.run_with(body)
        self.assertIsNotNone(caught.exception.reply)

    def test_stop_reasons(self):
        cases = [("max_tokens", InvalidOutput), ("refusal", BackendRefusal), ("tool_use", ToolCallAttempted)]
        for stop_reason, error in cases:
            with self.subTest(stop_reason=stop_reason):
                reply = make_reply(GOOD, stop_reason=stop_reason)
                with self.assertRaises(error) as caught:
                    self.run_with(reply)
                self.assertIs(caught.exception.reply, reply)

    def test_backend_errors_propagate(self):
        with self.assertRaises(BackendTimeout):
            self.run_with(BackendTimeout("slow"))

    def test_analysis_fields(self):
        backend = FakeBackend(GOOD)
        analysis = analyse([PNG], "with a fork", backend=backend)
        request = backend.requests[0]
        self.assertEqual(analysis.prompt_version, prompt_version(request.system))
        self.assertEqual(analysis.reply.model, "fake-model")
        self.assertEqual(request.schema, model_schema())
        self.assertEqual(request.timeout_s, 240)

    def test_custom_vocab_reaches_schema_and_clamp(self):
        backend = FakeBackend(dict(reply_body("good"), tags=["regional-dish", "oily"]))
        analysis = analyse([PNG], backend=backend, vocab=["regional-dish"])
        self.assertEqual(backend.requests[0].schema["properties"]["tags"]["items"]["enum"], ["regional-dish"])
        self.assertEqual(analysis.result["tags"], ["regional-dish"])


class QuestionFlowTest(unittest.TestCase):
    QUESTION = {"text": "How much rice was there?", "options": ["Half a cup", "One cup", "Two cups"]}

    def test_two_passes(self):
        first = analyse([PNG], backend=FakeBackend(reply_fixture("second_question")))
        self.assertEqual(first.result["status"], "needs_info")
        self.assertEqual(first.result["question"], self.QUESTION)
        self.assertGreater(first.result["kcal"], 0, "a question still comes with numbers")

        backend = FakeBackend(reply_fixture("second_question"))
        answers = [{"question": first.result["question"]["text"], "answer": "One cup"}]
        second = analyse([PNG], answers=answers, backend=backend)
        self.assertIn("Do not ask another", backend.requests[0].system)
        self.assertIn("Answer: One cup", backend.requests[0].user)
        self.assertEqual((second.result["status"], second.result["question"]), ("done", None))
        self.assertIn("question: refused: the user already answered one", second.repairs)

    def test_volume_reaches_prompt_and_clamp(self):
        backend = FakeBackend(reply_fixture("drink"))
        analysis = analyse([PNG], volume_ml=350, backend=backend)
        self.assertIn("<drink_volume_ml>\n350\n</drink_volume_ml>", backend.requests[0].user)
        self.assertEqual(analysis.result["analysis"]["liquid"], {"ml": 350, "by": "you", "source": "label"})
        self.assertEqual(analysis.result["kcal"], 224)


if __name__ == "__main__":
    unittest.main()
