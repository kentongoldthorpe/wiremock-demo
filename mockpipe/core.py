"""The pure core: the schema dialect and the validate, guard, rewrite stages.

Every function here is a function of its arguments. The contract each one
implements is in contracts/README.md, and contracts/fixtures holds the cases
any implementation must pass.
"""
import json
import re
from pathlib import Path

CONTRACTS_DIR = Path(__file__).resolve().parent.parent / "contracts"
_contracts = {}


def contract(name):
    """The schema for 'spec', 'recording' or 'stubs'."""
    if name not in _contracts:
        _contracts[name] = json.loads((CONTRACTS_DIR / f"{name}.schema.json").read_text())
    return _contracts[name]


class StageError(Exception):
    """A stage rejected its input. Holds one problem per fault."""

    def __init__(self, stage, problems):
        super().__init__(f"{stage}: " + "; ".join(p["message"] for p in problems))
        self.stage = stage
        self.problems = problems


def problem(code, message, **where):
    """A problem record: a stable code, where it is, and a free-form message."""
    found = {"code": code}
    found.update({key: value for key, value in where.items() if value is not None})
    found["message"] = message
    return found


# ---------------------------------------------------------- schema dialect

TYPES = ("null", "boolean", "number", "integer", "string", "array", "object")
KEYWORDS = {
    "type", "properties", "required", "items", "additionalProperties",
    "enum", "minProperties", "maxProperties",
}
ANNOTATIONS = {"$schema", "$id", "$comment", "title", "description", "examples", "default"}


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


def _canonical(value):
    return json.dumps(value, sort_keys=True)


def infer(sample):
    """Sample document -> its shell: a schema with structure and no values."""
    kind = json_type(sample)
    if kind == "object":
        return {
            "type": "object",
            "properties": {key: infer(value) for key, value in sample.items()},
            "required": sorted(sample),
        }
    if kind == "array":
        kinds = {_canonical(infer(item)) for item in sample}
        if len(kinds) == 1:
            return {"type": "array", "items": json.loads(kinds.pop())}
        return {"type": "array"}
    if kind == "null":
        return {}
    return {"type": kind}


def _is_count(value):
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def schema_problems(schema, at="$"):
    """List what makes schema unusable: unknown or malformed keywords."""
    if not isinstance(schema, dict):
        return [problem("invalid-schema", "a schema must be an object", at=at)]
    found = []

    def malformed(key, expected):
        found.append(problem("invalid-schema", f"{key} must be {expected}", at=f"{at}.{key}"))

    for key in schema:
        if key not in KEYWORDS and key not in ANNOTATIONS:
            found.append(problem(
                "unsupported-keyword", f"{key} is not part of the dialect", at=f"{at}.{key}"))

    if "type" in schema:
        wanted = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not wanted or any(name not in TYPES for name in wanted):
            malformed("type", f"one or more of {', '.join(TYPES)}")
    if "properties" in schema:
        if isinstance(schema["properties"], dict):
            for key, sub in schema["properties"].items():
                found += schema_problems(sub, f"{at}.properties.{key}")
        else:
            malformed("properties", "an object")
    if "required" in schema:
        required = schema["required"]
        if not isinstance(required, list) or any(not isinstance(k, str) for k in required):
            malformed("required", "an array of strings")
    if "items" in schema:
        found += schema_problems(schema["items"], f"{at}.items")
    if "additionalProperties" in schema:
        extra = schema["additionalProperties"]
        if isinstance(extra, dict):
            found += schema_problems(extra, f"{at}.additionalProperties")
        elif not isinstance(extra, bool):
            malformed("additionalProperties", "a boolean or a schema")
    if "enum" in schema and not isinstance(schema["enum"], list):
        malformed("enum", "an array")
    for key in ("minProperties", "maxProperties"):
        if key in schema and not _is_count(schema[key]):
            malformed(key, "a non-negative integer")
    return found


def _type_ok(value, wanted):
    got = json_type(value)
    for want in wanted if isinstance(wanted, list) else [wanted]:
        if want == got:
            return True
        if want == "integer" and got == "number" and value == int(value):
            return True
    return False


def check(value, schema, at="$"):
    """List every way value does not fit schema. The schema must be usable."""
    found = []
    wanted = schema.get("type")
    if wanted is not None and not _type_ok(value, wanted):
        found.append(problem(
            "wrong-type", f"expected {wanted}, got {json_type(value)}", at=at))
    if "enum" in schema and _canonical(value) not in map(_canonical, schema["enum"]):
        found.append(problem("not-in-enum", f"must be one of {schema['enum']}", at=at))

    if isinstance(value, dict):
        properties = schema.get("properties", {})
        for key in schema.get("required", []):
            if key not in value:
                found.append(problem("missing", "required member is missing", at=f"{at}.{key}"))
        extra = schema.get("additionalProperties", True)
        for key, member in value.items():
            if key in properties:
                found += check(member, properties[key], f"{at}.{key}")
            elif extra is False:
                found.append(problem(
                    "unexpected-property", "member is not allowed here", at=f"{at}.{key}"))
            elif isinstance(extra, dict):
                found += check(member, extra, f"{at}.{key}")
        low, high = schema.get("minProperties"), schema.get("maxProperties")
        if (low is not None and len(value) < low) or (high is not None and len(value) > high):
            found.append(problem(
                "property-count", f"has {len(value)} members, allowed {low}..{high}", at=at))
    elif isinstance(value, list) and "items" in schema:
        for index, item in enumerate(value):
            found += check(item, schema["items"], f"{at}[{index}]")
    return found


def check_document(value, schema):
    """Problems with the schema itself if any, otherwise with the value."""
    return schema_problems(schema) or check(value, schema)


# ------------------------------------------------------------------- spec

_SEGMENT = re.compile(r"\{([A-Za-z0-9_]+)\}")
_DOTTED = re.compile(r"^\$(\.[^.\[\]]+)+$")


def template_names(template):
    return _SEGMENT.findall(template)


def template_regex(template):
    """'/points/{point}' -> regex with one named group per {segment}."""
    pattern = ""
    for index, part in enumerate(_SEGMENT.split(template)):
        pattern += f"(?P<{part}>[^/]+)" if index % 2 else re.escape(part)
    return re.compile(f"^{pattern}$")


def dotted(path):
    """'$.a.b' -> ['a', 'b']"""
    return path[2:].split(".")


def _contract_problems(code, name, document):
    return [problem(code, p["message"], at=p["at"]) for p in check(document, contract(name))]


def spec_problems(spec):
    """List every way a resolved spec breaks the spec contract."""
    found = _contract_problems("invalid-spec", "spec", spec)
    if found:
        return found

    def fault(at, message):
        found.append(problem("invalid-spec", message, at=at))

    seen = set()
    for index, endpoint in enumerate(spec["endpoints"]):
        at = f"$.endpoints[{index}]"
        if endpoint["id"] in seen:
            fault(f"{at}.id", "endpoint ids must be unique")
        seen.add(endpoint["id"])

        template = endpoint["pathTemplate"]
        names = template_names(template)
        leftover = _SEGMENT.sub("", template)
        if not template.startswith("/") or "{" in leftover or "}" in leftover:
            fault(f"{at}.pathTemplate", "must start with / and use only {name} segments")
        if len(names) != len(set(names)):
            fault(f"{at}.pathTemplate", "segment names must be unique")

        pin = endpoint.get("pin", {})
        for position, name in enumerate(pin.get("pathParameters", [])):
            if name not in names:
                fault(f"{at}.pin.pathParameters[{position}]", "no such segment in pathTemplate")
        for position, path in enumerate(pin.get("body", [])):
            if not _DOTTED.match(path):
                fault(f"{at}.pin.body[{position}]", "must be a dotted path such as $.a.b")
        for position, rule in enumerate(endpoint.get("set", [])):
            if not _DOTTED.match(rule["path"]):
                fault(f"{at}.set[{position}].path", "must be a dotted path such as $.a.b")

        schema = endpoint.get("responseSchema")
        if isinstance(schema, str):
            fault(f"{at}.responseSchema", "must be resolved to a schema before a stage runs")
        elif schema is not None:
            for p in schema_problems(schema, f"{at}.responseSchema"):
                fault(p["at"], p["message"])
    return found


def _require(stage, spec, name, document):
    """Raise unless the spec and the stage's input meet their contracts."""
    problems = spec_problems(spec) or _contract_problems(f"invalid-{name}", name, document)
    if problems:
        raise StageError(stage, problems)


def endpoint_for(spec, request):
    """The first endpoint whose method and pathTemplate fit the request."""
    for endpoint in spec["endpoints"]:
        if endpoint["method"] != request["method"]:
            continue
        if template_regex(endpoint["pathTemplate"]).match(request["path"]):
            return endpoint
    return None


def _call(request):
    return f"{request['method']} {request['path']}"


def _unknown_call(request):
    return problem("unknown-call", "no endpoint in the spec matches this call", call=_call(request))


# ----------------------------------------------------------------- stages

def validate(spec, recording):
    """recording -> the same recording, or reject what the spec does not allow."""
    _require("validate", spec, "recording", recording)
    problems = []
    if not recording["exchanges"]:
        problems.append(problem("empty-recording", "nothing was recorded"))
    for exchange in recording["exchanges"]:
        request, response = exchange["request"], exchange["response"]
        call = _call(request)
        endpoint = endpoint_for(spec, request)
        if endpoint is None:
            problems.append(_unknown_call(request))
            continue
        expected = endpoint.get("expectStatus")
        if expected is not None and response["status"] != expected:
            problems.append(problem(
                "unexpected-status",
                f"status {response['status']}, expected {expected}", call=call))
        schema = endpoint.get("responseSchema")
        if schema is not None:
            body = response.get("body", {})
            if "json" not in body:
                problems.append(problem(
                    "body-not-json", "the response body is not JSON", call=call))
            else:
                for p in check(body["json"], schema):
                    problems.append(problem(p["code"], p["message"], call=call, at=p["at"]))
    if problems:
        raise StageError("validate", problems)
    return recording


def _strings(document):
    """Every string in a document: object keys and string values."""
    if isinstance(document, str):
        yield document
    elif isinstance(document, list):
        for item in document:
            yield from _strings(item)
    elif isinstance(document, dict):
        for key, value in document.items():
            yield key
            yield from _strings(value)


def guard(spec, recording, secrets):
    """recording -> the same recording, or reject one that contains a secret."""
    _require("guard", spec, "recording", recording)
    strings = list(_strings(recording))
    problems = [
        problem("secret-leaked", f"the value of {name} appears in the recording", name=name)
        for name in spec.get("secretEnv", [])
        if secrets.get(name) and any(secrets[name] in text for text in strings)
    ]
    if problems:
        raise StageError("guard", problems)
    return recording


def _replace_strings(value, old, new):
    if isinstance(value, str):
        return value.replace(old, new)
    if isinstance(value, list):
        return [_replace_strings(item, old, new) for item in value]
    if isinstance(value, dict):
        return {key: _replace_strings(item, old, new) for key, item in value.items()}
    return value


def _lookup(document, path):
    """(found, value) for a dotted path."""
    for key in dotted(path):
        if not isinstance(document, dict) or key not in document:
            return False, None
        document = document[key]
    return True, document


def _assign(document, path, value):
    """Set the member at a dotted path, creating objects on the way. False if blocked."""
    *parents, last = dotted(path)
    for key in parents:
        if not isinstance(document, dict):
            return False
        document = document.setdefault(key, {})
    if not isinstance(document, dict):
        return False
    document[last] = value
    return True


def _match(request, endpoint, problems):
    """Match on the request's shell plus the values the endpoint pins."""
    call = _call(request)
    pin = endpoint.get("pin", {})
    template = endpoint["pathTemplate"]
    segments = template_regex(template).match(request["path"]).groupdict()
    match = {"method": request["method"], "pathTemplate": template}

    pinned = {name: segments[name] for name in pin.get("pathParameters", [])}
    if pinned:
        match["pathParameters"] = pinned

    recorded = request.get("query", {})
    pinned_names = pin.get("queryParameters", [])
    for name in pinned_names:
        if name not in recorded:
            problems.append(problem(
                "pin-not-found", "the recorded call has no such query parameter",
                call=call, at=f"queryParameters.{name}"))
    if recorded:
        match["query"] = {
            name: {"equalTo": values} if name in pinned_names else {"present": True}
            for name, values in recorded.items()
        }

    if request.get("headers"):
        match["headers"] = dict(request["headers"])

    body = request.get("body", {})
    if "text" in body:
        match["bodyText"] = body["text"]
    if "json" in body:
        match["bodySchema"] = infer(body["json"])
    values = {}
    for path in pin.get("body", []):
        found, value = _lookup(body.get("json"), path)
        if found:
            values[path] = value
        else:
            problems.append(problem(
                "pin-not-found", "the recorded request body has no such member",
                call=call, at=f"body.{path}"))
    if values:
        match["bodyValues"] = values
    return match


def _respond(response, endpoint, spec, mock_url, call, problems):
    """Point the real base URL at the mock, apply "set", trim headers."""
    respond = {"status": response["status"]}
    keep = {name.lower() for name in spec.get("keepResponseHeaders", ["Content-Type"])}
    headers = {
        name: value for name, value in response.get("headers", {}).items()
        if name.lower() in keep
    }
    if headers:
        respond["headers"] = headers

    body = response.get("body")
    rules = endpoint.get("set", [])
    if body is not None and "json" in body:
        document = _replace_strings(body["json"], spec["baseUrl"], mock_url)
        for rule in rules:
            if not _assign(document, rule["path"], rule["to"]):
                problems.append(problem(
                    "set-not-applicable", "a parent on this path is not an object",
                    call=call, at=rule["path"]))
        respond["body"] = {"json": document}
    else:
        for rule in rules:
            problems.append(problem(
                "set-not-applicable", "the response body is not JSON",
                call=call, at=rule["path"]))
        if body is not None:
            respond["body"] = dict(body)
    return respond


def rewrite(spec, recording, mock_url):
    """recording -> stubs: one stub per exchange, in the same order."""
    _require("rewrite", spec, "recording", recording)
    problems, stubs = [], []
    for exchange in recording["exchanges"]:
        request = exchange["request"]
        endpoint = endpoint_for(spec, request)
        if endpoint is None:
            problems.append(_unknown_call(request))
            continue
        call = _call(request)
        stubs.append({
            "name": f"{spec['name']} {endpoint['id']} {call}",
            "match": _match(request, endpoint, problems),
            "respond": _respond(exchange["response"], endpoint, spec, mock_url, call, problems),
        })
    if problems:
        raise StageError("rewrite", problems)
    return {"stubs": stubs}


def stubs_problems(stubs):
    """List every way a document breaks the stubs contract."""
    return _contract_problems("invalid-stubs", "stubs", stubs)
