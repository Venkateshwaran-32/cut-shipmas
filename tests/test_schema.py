"""Schema tests: the built-in validator, the shape rules for the schema sent to
the model, and the result schema."""
from __future__ import annotations

import copy
import json
import math
import unittest

from calorie_range import DEFAULT_TAGS, MODEL_SCHEMA, RESULT_SCHEMA, clamp_result, model_schema, validate
from tests.fakes import reply_body

UNSUPPORTED_BY_STRUCTURED_OUTPUTS = {
    "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf",
    "minLength", "maxLength", "minItems", "maxItems", "uniqueItems", "pattern",
}


def walk(schema):
    """Yield every sub-schema of ``schema``, itself included."""
    yield schema
    for sub in schema.get("properties", {}).values():
        yield from walk(sub)
    if isinstance(schema.get("items"), dict):
        yield from walk(schema["items"])
    for option in schema.get("anyOf", []):
        yield from walk(option)


class ValidatorTest(unittest.TestCase):
    def test_types(self):
        self.assertEqual(validate(3, {"type": "integer"}), [])
        self.assertEqual(validate(3.5, {"type": "number"}), [])
        self.assertTrue(validate(True, {"type": "number"}))
        self.assertTrue(validate(True, {"type": "integer"}))
        self.assertTrue(validate(3.0, {"type": "integer"}))
        self.assertTrue(validate(math.nan, {"type": "number"}))
        self.assertTrue(validate(math.inf, {"type": "number"}))
        self.assertTrue(validate("3", {"type": "number"}))
        self.assertEqual(validate(None, {"type": ["string", "null"]}), [])

    def test_bounds_and_lengths(self):
        self.assertTrue(validate(-1, {"type": "number", "minimum": 0}))
        self.assertTrue(validate(11, {"type": "number", "maximum": 10}))
        self.assertTrue(validate("abc", {"type": "string", "maxLength": 2}))
        self.assertTrue(validate("", {"type": "string", "minLength": 1}))
        self.assertTrue(validate([1, 2, 3], {"type": "array", "maxItems": 2}))
        self.assertTrue(validate([1], {"type": "array", "minItems": 2}))

    def test_objects(self):
        schema = {"type": "object", "properties": {"a": {"type": "string"}},
                  "required": ["a"], "additionalProperties": False}
        self.assertEqual(validate({"a": "x"}, schema), [])
        self.assertEqual(validate({}, schema), ["$: missing key 'a'"])
        self.assertEqual(validate({"a": "x", "b": 1}, schema), ["$: unexpected key 'b'"])
        self.assertEqual(validate({"a": 1}, schema), ["$.a: expected string"])

    def test_enum_items_and_any_of(self):
        schema = {"type": "array", "items": {"type": "string", "enum": ["x", "y"]}}
        self.assertEqual(validate(["x", "y"], schema), [])
        self.assertEqual(validate(["x", "z"], schema), ["$[1]: not one of the allowed values"])
        nullable = {"anyOf": [{"type": "null"}, {"type": "string"}]}
        self.assertEqual(validate(None, nullable), [])
        self.assertTrue(validate(3, nullable))

    def test_unknown_keyword_is_an_error(self):
        with self.assertRaises(ValueError):
            validate(1, {"type": "number", "exclusiveMaximum": 3})


class ModelSchemaTest(unittest.TestCase):
    def test_no_bounds_or_length_keywords(self):
        for sub in walk(MODEL_SCHEMA):
            self.assertFalse(UNSUPPORTED_BY_STRUCTURED_OUTPUTS & set(sub), sub)

    def test_every_object_is_closed_and_fully_required(self):
        objects = [sub for sub in walk(MODEL_SCHEMA) if sub.get("type") == "object"]
        self.assertEqual(len(objects), 5)
        for sub in objects:
            self.assertIs(sub["additionalProperties"], False)
            self.assertEqual(sorted(sub["required"]), sorted(sub["properties"]))

    def test_serialisable(self):
        self.assertEqual(json.loads(json.dumps(MODEL_SCHEMA)), MODEL_SCHEMA)

    def test_good_reply_passes(self):
        self.assertEqual(validate(reply_body("good"), MODEL_SCHEMA), [])
        self.assertEqual(validate(reply_body("drink"), MODEL_SCHEMA), [])

    def test_missing_extra_and_bad_enum_fail(self):
        missing = reply_body("good")
        del missing["fibre"]
        self.assertEqual(validate(missing, MODEL_SCHEMA), ["$: missing key 'fibre'"])
        extra = dict(reply_body("good"), verdict="ok")
        self.assertEqual(validate(extra, MODEL_SCHEMA), ["$: unexpected key 'verdict'"])
        for key, value in (("confidence", "certain"), ("status", "waiting"), ("tags", ["made-up"])):
            with self.subTest(key=key):
                self.assertTrue(validate(dict(reply_body("good"), **{key: value}), MODEL_SCHEMA))

    def test_tags_follow_the_vocabulary(self):
        self.assertEqual(len(DEFAULT_TAGS), 25)
        self.assertEqual(len(set(DEFAULT_TAGS)), 25)
        self.assertEqual(MODEL_SCHEMA["properties"]["tags"]["items"]["enum"], list(DEFAULT_TAGS))
        custom = model_schema(["a-tag", "b-tag"])
        self.assertEqual(custom["properties"]["tags"]["items"]["enum"], ["a-tag", "b-tag"])

    def test_model_schema_is_a_fresh_copy_each_time(self):
        first = model_schema()
        first["properties"]["title"]["type"] = "number"
        self.assertEqual(model_schema()["properties"]["title"]["type"], "string")


class ResultSchemaTest(unittest.TestCase):
    def test_clamped_results_pass(self):
        for name in ("good", "drink", "not_food", "absurd_numbers", "junk_types", "extra_keys"):
            with self.subTest(name=name):
                result, _ = clamp_result(reply_body(name), volume_ml=500)
                self.assertEqual(validate(result, RESULT_SCHEMA), [])

    def test_bounds_are_enforced(self):
        result, _ = clamp_result(reply_body("good"))
        for path, value in ((("kcal",), 20001), (("title",), "t" * 81), (("protein",), -1),
                            (("analysis", "assumptions"), ["a"] * 9), (("tags",), ["made-up"])):
            with self.subTest(path=path):
                broken = copy.deepcopy(result)
                target = broken
                for key in path[:-1]:
                    target = target[key]
                target[path[-1]] = value
                self.assertTrue(validate(broken, RESULT_SCHEMA))


if __name__ == "__main__":
    unittest.main()
