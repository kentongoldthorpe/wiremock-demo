#!/usr/bin/env python3
"""Record a real API through WireMock and turn the recording into stubs.

    mockpipe.py run <spec> -- <command...>     record, then run every stage
    mockpipe.py start <spec>                   start WireMock's recorder
    mockpipe.py stop                           stop it; recording to stdout
    mockpipe.py validate <spec>                stdin -> stdout, or exit 1
    mockpipe.py guard <spec>                   stdin -> stdout, or exit 1
    mockpipe.py rewrite <spec>                 stdin -> stdout
    mockpipe.py load [dir]                     stdin -> files, reload WireMock
    mockpipe.py schema                         sample JSON -> its schema

Every stage reads and writes WireMock's {"mappings": [...]} JSON.
Standard library only; works on Python 3.9+.
"""
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

MOCK_URL = os.environ.get("MOCK_URL", "http://localhost:8080")


class StageError(Exception):
    """A stage rejected its input. Holds one message per problem."""

    def __init__(self, stage, messages):
        super().__init__("; ".join(messages))
        self.stage = stage
        self.messages = messages


# ---------------------------------------------------------------- schema
# The "shell" of a JSON document: its structure and types, with no values.
# The output is plain JSON Schema, so WireMock's matchesJsonSchema accepts it.

def json_type(value):
    if value is None:
        return "null"
    if isinstance(value, bool):  # before int: bool is a subclass of int
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    return "object"


def infer(sample):
    """Sample document -> schema.

    Every key seen is marked required and a null says nothing about its
    type, so review the result before trusting it.
    """
    kind = json_type(sample)
    if kind == "object":
        return {
            "type": "object",
            "properties": {key: infer(value) for key, value in sample.items()},
            "required": sorted(sample),
        }
    if kind == "array":
        kinds = {json.dumps(infer(item), sort_keys=True) for item in sample}
        if len(kinds) == 1:
            return {"type": "array", "items": json.loads(kinds.pop())}
        return {"type": "array"}
    if kind == "null":
        return {}
    return {"type": kind}


def _type_ok(value, wanted):
    got = json_type(value)
    for want in wanted if isinstance(wanted, list) else [wanted]:
        if want == got:
            return True
        if want == "integer" and got == "number" and value == int(value):
            return True
    return False


def check(value, schema, at="$"):
    """List every way value does not fit schema.

    Understands only type, properties, required and items; any other schema
    keyword is ignored.
    """
    errors = []
    wanted = schema.get("type")
    if wanted is not None and not _type_ok(value, wanted):
        errors.append(f"{at}: expected {wanted}, got {json_type(value)}")
    if isinstance(value, dict):
        for key in schema.get("required", []):
            if key not in value:
                errors.append(f"{at}.{key}: missing")
        for key, sub in schema.get("properties", {}).items():
            if key in value:
                errors += check(value[key], sub, f"{at}.{key}")
    elif isinstance(value, list) and "items" in schema:
        for index, item in enumerate(value):
            errors += check(item, schema["items"], f"{at}[{index}]")
    return errors


# ------------------------------------------------------------------ spec

def load_spec(path):
    """Read a spec and inline each endpoint's responseSchema file."""
    path = Path(path)
    spec = json.loads(path.read_text())
    for endpoint in spec["endpoints"]:
        if "responseSchema" in endpoint:
            schema_file = path.parent / endpoint["responseSchema"]
            endpoint["_responseSchema"] = json.loads(schema_file.read_text())
    return spec


def template_regex(template):
    """'/points/{point}' -> regex with one named group per {segment}."""
    parts = re.split(r"\{(\w+)\}", template)
    pattern = ""
    for index, part in enumerate(parts):
        pattern += f"(?P<{part}>[^/?]+)" if index % 2 else re.escape(part)
    return re.compile(f"^{pattern}$")


def request_path(request):
    """Recorded request -> its path, without the query string."""
    return (request.get("urlPath") or request.get("url") or "").split("?")[0]


def endpoint_for(spec, mapping):
    """Recorded mapping -> the spec endpoint it belongs to, or None."""
    request = mapping["request"]
    for endpoint in spec["endpoints"]:
        if endpoint["method"] != request.get("method"):
            continue
        if template_regex(endpoint["urlPathTemplate"]).match(request_path(request)):
            return endpoint
    return None


def dotted(path):
    """'$.a.b' -> ['a', 'b']   (plain dotted paths only, no array indexes)"""
    return [part for part in path.lstrip("$").split(".") if part]


def get_path(document, path):
    for key in dotted(path):
        document = document[key]
    return document


def set_path(document, path, value):
    *parents, last = dotted(path)
    for key in parents:
        document = document.setdefault(key, {})
    document[last] = value


def json_body(raw):
    """A recorded body (JSON text, or already parsed) -> value, or None."""
    if isinstance(raw, str):
        try:
            return json.loads(raw)
        except ValueError:
            return None
    return raw


def response_json(response):
    return json_body(response.get("body", response.get("jsonBody")))


# ---------------------------------------------------------------- stages

def validate(spec, recording):
    """Reject calls the spec does not list, wrong statuses, wrong shapes."""
    mappings = recording.get("mappings", [])
    errors = [] if mappings else ["nothing was recorded"]
    for mapping in mappings:
        request, response = mapping["request"], mapping["response"]
        call = f"{request.get('method')} {request_path(request)}"
        endpoint = endpoint_for(spec, mapping)
        if endpoint is None:
            errors.append(f"{call}: no endpoint in the spec matches this call")
            continue
        expected = endpoint.get("expectStatus")
        if expected is not None and response.get("status") != expected:
            errors.append(f"{call}: status {response.get('status')}, expected {expected}")
        schema = endpoint.get("_responseSchema")
        if schema is not None:
            body = response_json(response)
            if body is None:
                errors.append(f"{call}: response body is not JSON")
            else:
                errors += [f"{call}: {error}" for error in check(body, schema)]
    if errors:
        raise StageError("validate", errors)
    return recording


def guard(spec, recording, environ=None):
    """Reject the recording if a secretEnv variable's value appears in it."""
    environ = os.environ if environ is None else environ
    text = json.dumps(recording)
    leaked = [
        f"the value of ${name} appears in the recording"
        for name in spec.get("secretEnv", [])
        if environ.get(name) and environ[name] in text
    ]
    if leaked:
        raise StageError("guard", leaked)
    return recording


def loosen(request, endpoint):
    """Match on the shell plus the values the endpoint pins."""
    pin = endpoint.get("pin", {})
    template = endpoint["urlPathTemplate"]
    segments = template_regex(template).match(request_path(request)).groupdict()

    loose = {
        key: value
        for key, value in request.items()
        if key not in ("url", "urlPath", "urlPattern", "urlPathPattern")
    }
    loose["urlPathTemplate"] = template

    pinned_segments = {
        name: {"equalTo": segments[name]} for name in pin.get("pathParameters", [])
    }
    if pinned_segments:
        loose["pathParameters"] = pinned_segments

    if "queryParameters" in request:
        pinned_query = pin.get("queryParameters", [])
        loose["queryParameters"] = {
            name: matcher if name in pinned_query else {"matches": ".*"}
            for name, matcher in request["queryParameters"].items()
        }

    patterns = request.get("bodyPatterns") or []
    if patterns and "equalToJson" in patterns[0]:
        body = json_body(patterns[0]["equalToJson"])
        loose["bodyPatterns"] = [
            {"matchesJsonSchema": json.dumps(infer(body)), "schemaVersion": "V202012"}
        ]
        for path in pin.get("body", []):
            value = get_path(body, path)
            loose["bodyPatterns"].append({
                "matchesJsonPath": {
                    "expression": path,
                    "equalTo": value if isinstance(value, str) else json.dumps(value),
                }
            })
    return loose


def _replace_strings(value, old, new):
    if isinstance(value, str):
        return value.replace(old, new)
    if isinstance(value, list):
        return [_replace_strings(item, old, new) for item in value]
    if isinstance(value, dict):
        return {key: _replace_strings(item, old, new) for key, item in value.items()}
    return value


def scrub(response, endpoint, spec, mock_url):
    """Point the real base URL at the mock, apply "set", trim headers."""
    clean = dict(response)
    body = response_json(response)
    if body is not None:
        clean.pop("body", None)
        body = _replace_strings(body, spec["baseUrl"], mock_url)
        for rule in endpoint.get("set", []):
            set_path(body, rule["path"], rule["to"])
        clean["jsonBody"] = body
    keep = {name.lower() for name in spec.get("keepResponseHeaders", ["Content-Type"])}
    clean["headers"] = {
        name: value
        for name, value in response.get("headers", {}).items()
        if name.lower() in keep
    }
    return clean


def rewrite(spec, recording, mock_url=MOCK_URL):
    """Loosen each request and scrub each response, per its endpoint."""
    rewritten = []
    for mapping in recording.get("mappings", []):
        endpoint = endpoint_for(spec, mapping)
        if endpoint is not None:
            request = mapping["request"]
            mapping = dict(mapping)
            mapping["name"] = " ".join(
                [spec["name"], endpoint["id"], request["method"], request_path(request)]
            )
            mapping["request"] = loosen(request, endpoint)
            mapping["response"] = scrub(mapping["response"], endpoint, spec, mock_url)
        rewritten.append(mapping)
    return {**recording, "mappings": rewritten}


def write_mappings(recording, directory="wiremock/mappings"):
    """Write one file per mapping, named after the mapping."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    written = []
    for mapping in recording.get("mappings", []):
        slug = re.sub(r"[^a-z0-9.,-]+", "_", mapping["name"].lower())
        target = directory / f"{slug}.json"
        target.write_text(json.dumps(mapping, indent=2) + "\n")
        written.append(target)
    return written


# -------------------------------------------------------------- WireMock

def admin(path, payload=None):
    """POST to WireMock's admin API and return the parsed reply."""
    data = json.dumps(payload).encode() if payload is not None else b""
    request = urllib.request.Request(f"{MOCK_URL}/__admin/{path}", data=data, method="POST")
    try:
        with urllib.request.urlopen(request) as reply:
            text = reply.read().decode()
    except urllib.error.HTTPError as error:
        raise StageError("wiremock", [f"{path}: HTTP {error.code} {error.read().decode()}"])
    except urllib.error.URLError as error:
        raise StageError("wiremock", [f"cannot reach {MOCK_URL}: {error.reason}"])
    return json.loads(text) if text.strip() else {}


def start_recording(spec):
    admin("recordings/start", {
        "targetBaseUrl": spec["baseUrl"],
        "captureHeaders": {name: {} for name in spec.get("captureHeaders", [])},
        "persist": False,
        "repeatsAsScenarios": False,
    })


def stop_recording():
    return admin("recordings/stop")


def reload_mappings():
    admin("mappings/reset")


def load(recording, directory="wiremock/mappings"):
    for target in write_mappings(recording, directory):
        print(f"load: wrote {target}", file=sys.stderr)
    reload_mappings()


def run(spec, command):
    """Record the calls command makes, then run every stage."""
    url_var = spec.get("baseUrlEnv")
    if not url_var:
        raise StageError("run", ["the spec needs a baseUrlEnv"])
    start_recording(spec)
    result = subprocess.run(
        command, env={**os.environ, url_var: MOCK_URL}, stdout=subprocess.DEVNULL
    )
    recording = stop_recording()
    try:
        if result.returncode != 0:
            raise StageError("run", ["the command failed, discarding the recording"])
        load(rewrite(spec, guard(spec, validate(spec, recording))))
    except StageError:
        # drop what the recorder left in memory so only stubs on disk remain
        reload_mappings()
        raise


# ------------------------------------------------------------------- CLI

def main(argv):
    usage = __doc__.split("\n\n")[1]
    if not argv:
        print(usage, file=sys.stderr)
        return 1
    stage, args = argv[0], argv[1:]

    def spec_arg():
        if not args:
            raise StageError(stage, [f"usage: mockpipe.py {stage} <spec>"])
        return load_spec(args[0])

    def emit(document):
        json.dump(document, sys.stdout, indent=2)
        print()

    try:
        if stage == "run":
            if len(args) < 3 or args[1] != "--":
                raise StageError(stage, ["usage: mockpipe.py run <spec> -- <command...>"])
            run(spec_arg(), args[2:])
        elif stage == "start":
            start_recording(spec_arg())
        elif stage == "stop":
            emit(stop_recording())
        elif stage == "validate":
            emit(validate(spec_arg(), json.load(sys.stdin)))
        elif stage == "guard":
            emit(guard(spec_arg(), json.load(sys.stdin)))
        elif stage == "rewrite":
            emit(rewrite(spec_arg(), json.load(sys.stdin)))
        elif stage == "load":
            load(json.load(sys.stdin), *args[:1])
        elif stage == "schema":
            emit(infer(json.load(sys.stdin)))
        else:
            print(usage, file=sys.stderr)
            return 1
    except StageError as error:
        print(f"mockpipe {error.stage}: rejected", file=sys.stderr)
        for message in error.messages:
            print(f"  {message}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
