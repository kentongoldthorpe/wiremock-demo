"""Tests for the pure stages. Run with: python3 -m unittest"""
import json
import unittest

import mockpipe

SPEC = {
    "name": "shop",
    "baseUrl": "https://api.example.test",
    "keepResponseHeaders": ["Content-Type"],
    "secretEnv": ["SHOP_KEY"],
    "endpoints": [
        {
            "id": "item",
            "method": "GET",
            "urlPathTemplate": "/items/{id}",
            "pin": {"pathParameters": ["id"]},
            "expectStatus": 200,
            "_responseSchema": mockpipe.infer({"id": "a", "price": 1.5}),
        },
        {
            "id": "orders",
            "method": "POST",
            "urlPathTemplate": "/orders",
            "pin": {"queryParameters": ["src"], "body": ["$.type"]},
            "expectStatus": 201,
            "set": [{"path": "$.created", "to": "2026-01-01T00:00:00Z"}],
        },
    ],
}


def recording():
    return {"mappings": [
        {
            "name": "items_7",
            "request": {"url": "/items/7", "method": "GET"},
            "response": {
                "status": 200,
                "body": json.dumps({"id": "7", "price": 2}),
                "headers": {"content-type": "application/json", "Date": "today"},
            },
        },
        {
            "name": "orders",
            "request": {
                "urlPath": "/orders",
                "method": "POST",
                "queryParameters": {
                    "src": {"hasExactly": [{"equalTo": "web"}]},
                    "n": {"hasExactly": [{"equalTo": "2"}]},
                },
                "bodyPatterns": [{"equalToJson": json.dumps({"type": "buy", "qty": 3})}],
            },
            "response": {
                "status": 201,
                "body": json.dumps({
                    "created": "2026-12-18T10:00:00Z",
                    "link": "https://api.example.test/orders/1",
                }),
                "headers": {"Content-Type": "application/json"},
            },
        },
    ]}


class SchemaTest(unittest.TestCase):
    def test_infer_keeps_structure_and_drops_values(self):
        schema = mockpipe.infer({"a": 1, "b": [{"c": "x"}], "d": None, "e": True})
        self.assertEqual(schema["required"], ["a", "b", "d", "e"])
        self.assertEqual(schema["properties"]["a"], {"type": "number"})
        self.assertEqual(schema["properties"]["b"]["items"]["required"], ["c"])
        self.assertEqual(schema["properties"]["d"], {})
        self.assertEqual(schema["properties"]["e"], {"type": "boolean"})

    def test_infer_mixed_array_has_no_item_schema(self):
        self.assertEqual(mockpipe.infer(["a", {"b": 1}]), {"type": "array"})

    def test_sample_fits_its_own_schema(self):
        sample = {"a": 1, "b": [{"c": "x"}, {"c": "y"}], "d": None}
        self.assertEqual(mockpipe.check(sample, mockpipe.infer(sample)), [])

    def test_check_reports_missing_and_wrong_type(self):
        schema = mockpipe.infer({"a": 1, "b": {"c": "x"}})
        errors = mockpipe.check({"a": "1", "b": {}}, schema)
        self.assertEqual(errors, ["$.a: expected number, got string", "$.b.c: missing"])

    def test_boolean_is_not_a_number(self):
        self.assertTrue(mockpipe.check(True, {"type": "number"}))


class ValidateTest(unittest.TestCase):
    def test_good_recording_passes_through(self):
        self.assertEqual(mockpipe.validate(SPEC, recording()), recording())

    def assert_rejected(self, rec, fragment):
        with self.assertRaises(mockpipe.StageError) as caught:
            mockpipe.validate(SPEC, rec)
        self.assertIn(fragment, " | ".join(caught.exception.messages))

    def test_empty_recording(self):
        self.assert_rejected({"mappings": []}, "nothing was recorded")

    def test_unknown_call(self):
        rec = recording()
        rec["mappings"][0]["request"]["url"] = "/nope"
        self.assert_rejected(rec, "GET /nope: no endpoint")

    def test_wrong_status(self):
        rec = recording()
        rec["mappings"][1]["response"]["status"] = 500
        self.assert_rejected(rec, "status 500, expected 201")

    def test_wrong_shape(self):
        rec = recording()
        rec["mappings"][0]["response"]["body"] = json.dumps({"id": "7"})
        self.assert_rejected(rec, "$.price: missing")

    def test_body_not_json(self):
        rec = recording()
        rec["mappings"][0]["response"]["body"] = "<html>"
        self.assert_rejected(rec, "not JSON")


class GuardTest(unittest.TestCase):
    def test_passes_when_secret_absent_or_unset(self):
        mockpipe.guard(SPEC, recording(), environ={"SHOP_KEY": "s3cret"})
        mockpipe.guard(SPEC, recording(), environ={})

    def test_rejects_leaked_secret(self):
        with self.assertRaises(mockpipe.StageError):
            mockpipe.guard(SPEC, recording(), environ={"SHOP_KEY": "orders/1"})


class RewriteTest(unittest.TestCase):
    def setUp(self):
        out = mockpipe.rewrite(SPEC, recording(), mock_url="http://mock:8080")
        self.item, self.order = out["mappings"]

    def test_path_becomes_template_with_pinned_segment(self):
        self.assertEqual(self.item["request"], {
            "method": "GET",
            "urlPathTemplate": "/items/{id}",
            "pathParameters": {"id": {"equalTo": "7"}},
        })

    def test_query_pinned_value_kept_others_any(self):
        query = self.order["request"]["queryParameters"]
        self.assertEqual(query["src"], {"hasExactly": [{"equalTo": "web"}]})
        self.assertEqual(query["n"], {"matches": ".*"})

    def test_body_matches_schema_plus_pinned_value(self):
        schema_matcher, pinned = self.order["request"]["bodyPatterns"]
        schema = json.loads(schema_matcher["matchesJsonSchema"])
        self.assertEqual(schema, mockpipe.infer({"type": "buy", "qty": 3}))
        self.assertEqual(pinned, {"matchesJsonPath": {"expression": "$.type", "equalTo": "buy"}})

    def test_response_scrubbed(self):
        body = self.order["response"]["jsonBody"]
        self.assertEqual(body["link"], "http://mock:8080/orders/1")
        self.assertEqual(body["created"], "2026-01-01T00:00:00Z")
        self.assertNotIn("body", self.order["response"])

    def test_only_listed_headers_kept(self):
        self.assertEqual(self.item["response"]["headers"], {"content-type": "application/json"})

    def test_name(self):
        self.assertEqual(self.item["name"], "shop item GET /items/7")

    def test_input_not_modified(self):
        rec = recording()
        mockpipe.rewrite(SPEC, rec)
        self.assertEqual(rec, recording())


class TemplateTest(unittest.TestCase):
    def test_literal_dots_are_not_wildcards(self):
        regex = mockpipe.template_regex("/v1.0/items/{id}")
        self.assertTrue(regex.match("/v1.0/items/7"))
        self.assertFalse(regex.match("/v1x0/items/7"))


if __name__ == "__main__":
    unittest.main()
