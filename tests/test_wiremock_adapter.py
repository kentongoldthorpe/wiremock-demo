"""The WireMock translations, checked against what WireMock really emits."""
import json
import tempfile
import unittest
from pathlib import Path

from mockpipe import core
from mockpipe.adapters import wiremock

# Shape copied from a WireMock 3.13 recording of one GET and one POST.
RECORDED = {"mappings": [
    {
        "id": "d3faf478", "name": "orders", "uuid": "d3faf478",
        "request": {
            "urlPath": "/orders", "method": "POST",
            "headers": {"Accept": {"equalTo": "*/*"}},
            "queryParameters": {
                "src": {"hasExactly": [{"equalTo": "web"}]},
                "n": {"hasExactly": [{"equalTo": "2"}]},
            },
            "bodyPatterns": [{
                "equalToJson": "{\"type\":\"buy\",\"qty\":3}",
                "ignoreArrayOrder": True, "ignoreExtraElements": True,
            }],
        },
        "response": {
            "status": 201,
            "body": "{\"orderId\":\"o-1\"}",
            "headers": {"Content-Type": "application/json"},
        },
    },
    {
        "id": "b46f4c63", "name": "points_38.8-77.0", "uuid": "b46f4c63",
        "request": {"url": "/points/38.8,-77.0", "method": "GET"},
        "response": {
            "status": 200,
            "body": "{\"properties\":{\"gridX\":98}}",
            "headers": {"Content-Type": "application/geo+json", "X-Request-Id": "abc"},
        },
    },
]}


class FromWireMockTest(unittest.TestCase):
    def setUp(self):
        self.recording = wiremock.recording_from_wiremock(RECORDED)
        self.order, self.points = self.recording["exchanges"]

    def test_result_meets_the_recording_contract(self):
        self.assertEqual(core.check(self.recording, core.contract("recording")), [])

    def test_request_with_query_headers_and_json_body(self):
        self.assertEqual(self.order["request"], {
            "method": "POST", "path": "/orders",
            "query": {"src": ["web"], "n": ["2"]},
            "headers": {"Accept": "*/*"},
            "body": {"json": {"type": "buy", "qty": 3}},
        })

    def test_plain_get(self):
        self.assertEqual(self.points["request"], {"method": "GET", "path": "/points/38.8,-77.0"})

    def test_json_content_types_are_parsed(self):
        self.assertEqual(self.order["response"]["body"], {"json": {"orderId": "o-1"}})
        self.assertEqual(self.points["response"]["body"], {"json": {"properties": {"gridX": 98}}})
        self.assertEqual(self.points["response"]["headers"]["X-Request-Id"], "abc")

    def test_other_content_types_stay_text(self):
        doc = {"mappings": [{
            "request": {"url": "/a?x=1&x=2", "method": "GET"},
            "response": {"status": 200, "body": "123", "headers": {"Content-Type": "text/plain"}},
        }]}
        exchange = wiremock.recording_from_wiremock(doc)["exchanges"][0]
        self.assertEqual(exchange["response"]["body"], {"text": "123"})
        self.assertEqual(exchange["request"], {"method": "GET", "path": "/a", "query": {"x": ["1", "2"]}})

    def test_binary_body_is_refused(self):
        doc = {"mappings": [{
            "request": {"url": "/a", "method": "GET"},
            "response": {"status": 200, "base64Body": "AAEC"},
        }]}
        with self.assertRaises(core.StageError) as caught:
            wiremock.recording_from_wiremock(doc)
        self.assertEqual(caught.exception.problems[0]["code"], "unsupported-body")


STUB = {
    "name": "shop orders POST /orders",
    "match": {
        "method": "POST", "pathTemplate": "/orders/{id}",
        "pathParameters": {"id": "7"},
        "query": {"src": {"equalTo": ["web"]}, "n": {"present": True}},
        "headers": {"Accept": "application/json"},
        "bodySchema": {"type": "object"},
        "bodyValues": {"$.type": "buy", "$.qty": 3, "$.opts.note": None},
    },
    "respond": {
        "status": 201, "headers": {"Content-Type": "application/json"},
        "body": {"json": {"ok": True}},
    },
}


class ToWireMockTest(unittest.TestCase):
    def test_full_stub(self):
        self.assertEqual(wiremock.mapping_from_stub(STUB), {
            "name": "shop orders POST /orders",
            "request": {
                "method": "POST",
                "urlPathTemplate": "/orders/{id}",
                "pathParameters": {"id": {"equalTo": "7"}},
                "queryParameters": {
                    "src": {"hasExactly": [{"equalTo": "web"}]},
                    "n": {"matches": ".*"},
                },
                "headers": {"Accept": {"equalTo": "application/json"}},
                "bodyPatterns": [
                    {"matchesJsonSchema": "{\"type\": \"object\"}", "schemaVersion": "V202012"},
                    {"matchesJsonPath": {"expression": "$.type", "equalTo": "buy"}},
                    {"matchesJsonPath": {"expression": "$.qty", "equalToJson": "3"}},
                    {"matchesJsonPath": "$.opts[?(@['note'] == null)]"},
                ],
            },
            "response": {
                "status": 201,
                "headers": {"Content-Type": "application/json"},
                "jsonBody": {"ok": True},
            },
        })

    def test_minimal_stub(self):
        stub = {"name": "n", "match": {"method": "GET", "pathTemplate": "/a"}, "respond": {"status": 204}}
        self.assertEqual(wiremock.mapping_from_stub(stub), {
            "name": "n",
            "request": {"method": "GET", "urlPathTemplate": "/a"},
            "response": {"status": 204},
        })

    def test_text_bodies(self):
        stub = {
            "name": "n",
            "match": {"method": "POST", "pathTemplate": "/a", "bodyText": "a=1"},
            "respond": {"status": 200, "body": {"text": "ok"}},
        }
        mapping = wiremock.mapping_from_stub(stub)
        self.assertEqual(mapping["request"]["bodyPatterns"], [{"equalTo": "a=1"}])
        self.assertEqual(mapping["response"]["body"], "ok")

    def test_write_names_files_after_stubs_and_overwrites(self):
        with tempfile.TemporaryDirectory() as directory:
            sink = wiremock.WireMock(mappings_dir=Path(directory) / "mappings")
            first = sink.write({"stubs": [STUB]})
            second = sink.write({"stubs": [STUB]})
            self.assertEqual(first, second)
            self.assertEqual(first[0].name, "shop_orders_post_orders.json")
            self.assertEqual(json.loads(first[0].read_text()), wiremock.mapping_from_stub(STUB))


if __name__ == "__main__":
    unittest.main()
