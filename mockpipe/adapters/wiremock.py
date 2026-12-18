"""WireMock adapter: implements the Recorder and StubSink ports.

Everything WireMock-specific lives here: its admin API, the JSON its recorder
produces, and the mapping JSON it loads. The two translation functions are
pure and tested on their own.
"""
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from ..core import StageError, problem


def _body_from(raw, headers):
    """A recorded body -> {"json": ...} or {"text": ...}, by its Content-Type."""
    if not isinstance(raw, str):
        return {"json": raw}
    content_type = next(
        (value for name, value in headers.items() if name.lower() == "content-type"), "")
    if "json" in content_type.lower():
        try:
            return {"json": json.loads(raw)}
        except ValueError:
            pass
    return {"text": raw}


def recording_from_wiremock(document):
    """WireMock's recorder output -> a recording document."""
    exchanges = []
    for mapping in document.get("mappings", []):
        recorded, served = mapping["request"], mapping["response"]

        path, _, query_string = (recorded.get("urlPath") or recorded.get("url", "")).partition("?")
        query = {
            name: values
            for name, values in urllib.parse.parse_qs(query_string, keep_blank_values=True).items()
        }
        for name, matcher in recorded.get("queryParameters", {}).items():
            if "hasExactly" in matcher:
                query[name] = [item["equalTo"] for item in matcher["hasExactly"]]
            else:
                query[name] = [matcher["equalTo"]]

        request = {"method": recorded["method"], "path": path}
        if query:
            request["query"] = query
        headers = {name: matcher["equalTo"] for name, matcher in recorded.get("headers", {}).items()}
        if headers:
            request["headers"] = headers
        patterns = recorded.get("bodyPatterns") or []
        if patterns and "equalToJson" in patterns[0]:
            sent = patterns[0]["equalToJson"]
            request["body"] = {"json": json.loads(sent) if isinstance(sent, str) else sent}
        elif patterns and "equalTo" in patterns[0]:
            request["body"] = {"text": patterns[0]["equalTo"]}

        response = {"status": served["status"]}
        if served.get("headers"):
            response["headers"] = dict(served["headers"])
        if "base64Body" in served:
            raise StageError("wiremock", [problem(
                "unsupported-body", "binary response bodies are not supported",
                call=f"{request['method']} {path}")])
        if "jsonBody" in served:
            response["body"] = {"json": served["jsonBody"]}
        elif "body" in served:
            response["body"] = _body_from(served["body"], served.get("headers", {}))

        exchanges.append({"request": request, "response": response})
    return {"exchanges": exchanges}


def _value_matcher(path, value):
    """The matchesJsonPath form that pins one body member to one JSON value.

    WireMock compares a matched string without its quotes, and treats a
    matched null as no match at all, so each needs its own form.
    """
    if isinstance(value, str):
        return {"expression": path, "equalTo": value}
    if value is None:
        parent, _, key = path.rpartition(".")
        return f"{parent}[?(@['{key}'] == null)]"
    return {"expression": path, "equalToJson": json.dumps(value)}


def mapping_from_stub(stub):
    """One stub -> the WireMock mapping that behaves as the stub describes."""
    match, respond = stub["match"], stub["respond"]
    request = {"method": match["method"], "urlPathTemplate": match["pathTemplate"]}
    if "pathParameters" in match:
        request["pathParameters"] = {
            name: {"equalTo": value} for name, value in match["pathParameters"].items()}
    if "query" in match:
        request["queryParameters"] = {
            name: ({"hasExactly": [{"equalTo": value} for value in matcher["equalTo"]]}
                   if "equalTo" in matcher else {"matches": ".*"})
            for name, matcher in match["query"].items()
        }
    if "headers" in match:
        request["headers"] = {name: {"equalTo": value} for name, value in match["headers"].items()}

    patterns = []
    if "bodyText" in match:
        patterns.append({"equalTo": match["bodyText"]})
    if "bodySchema" in match:
        patterns.append({
            "matchesJsonSchema": json.dumps(match["bodySchema"]), "schemaVersion": "V202012"})
    for path, value in match.get("bodyValues", {}).items():
        patterns.append({"matchesJsonPath": _value_matcher(path, value)})
    if patterns:
        request["bodyPatterns"] = patterns

    response = {"status": respond["status"]}
    if "headers" in respond:
        response["headers"] = dict(respond["headers"])
    body = respond.get("body", {})
    if "json" in body:
        response["jsonBody"] = body["json"]
    elif "text" in body:
        response["body"] = body["text"]
    return {"name": stub["name"], "request": request, "response": response}


def file_name(stub):
    return re.sub(r"[^a-z0-9.,-]+", "_", stub["name"].lower()) + ".json"


class WireMock:
    """Recorder and StubSink, backed by one WireMock server and its mappings dir."""

    def __init__(self, url="http://localhost:8080", mappings_dir="wiremock/mappings"):
        self.url = url.rstrip("/")
        self.mappings_dir = Path(mappings_dir)

    def _admin(self, path, payload=None):
        data = json.dumps(payload).encode() if payload is not None else b""
        request = urllib.request.Request(f"{self.url}/__admin/{path}", data=data, method="POST")
        try:
            with urllib.request.urlopen(request) as reply:
                text = reply.read().decode()
        except urllib.error.HTTPError as error:
            raise StageError("wiremock", [problem(
                "mock-server-error", f"{path}: HTTP {error.code} {error.read().decode()}")])
        except urllib.error.URLError as error:
            raise StageError("wiremock", [problem(
                "mock-server-unreachable", f"cannot reach {self.url}: {error.reason}")])
        return json.loads(text) if text.strip() else {}

    # Recorder
    def start(self, base_url, capture_headers):
        self._admin("recordings/start", {
            "targetBaseUrl": base_url,
            "captureHeaders": {name: {} for name in capture_headers},
            "persist": False,
            "repeatsAsScenarios": False,
        })

    def stop(self):
        recorded = self._admin("recordings/stop")
        self._admin("mappings/reset")  # drop the stubs the recorder left in memory
        return recording_from_wiremock(recorded)

    # StubSink
    def write(self, stubs):
        self.mappings_dir.mkdir(parents=True, exist_ok=True)
        written = []
        for stub in stubs["stubs"]:
            target = self.mappings_dir / file_name(stub)
            target.write_text(json.dumps(mapping_from_stub(stub), indent=2) + "\n")
            written.append(target)
        return written

    def load(self, stubs):
        written = self.write(stubs)
        self._admin("mappings/reset")  # reload every mapping from disk
        return written
