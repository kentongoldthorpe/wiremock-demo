# mockpipe contract

This is the specification of mockpipe: what data moves through it, what each
stage must do with that data, and what it needs from the outside world. The
Python package in this repository is one implementation. A rewrite in any
language is correct when it passes the cases in `fixtures/`.

The words "must" and "must not" are requirements.

## 1. Purpose

Record the calls a client makes to a real HTTP API, check the recording, and
turn it into stubs for a mock server. A stub matches a request with the same
**shell** as the recorded one (same structure, any values) plus the specific
values the spec **pins**.

```
client --> Recorder --> real API
              |
          recording --validate--> recording --guard--> recording --rewrite--> stubs --> StubSink
```

`validate`, `guard` and `rewrite` are pure: their output depends only on their
arguments. Everything else happens behind a port (section 6).

## 2. Documents

Three JSON documents cross stage and port boundaries. Each has a schema in
this directory, written in the dialect of section 3.

| Document | Schema | Produced by | Consumed by |
| --- | --- | --- | --- |
| Spec | `spec.schema.json` | a person | every stage |
| Recording | `recording.schema.json` | Recorder | validate, guard, rewrite |
| Stubs | `stubs.schema.json` | rewrite | StubSink |

### 2.1 Spec

One per API. Beyond its schema, a spec must satisfy:

- Endpoint `id`s are unique.
- `pathTemplate` starts with `/`. A segment written `{name}` (letters, digits,
  underscore) matches one or more characters other than `/`. Names are unique
  within a template. All other characters match themselves.
- Every name in `pin.pathParameters` is a segment of the template.
- Every `pin.body` entry and `set[].path` is a **dotted path**: `$` followed by
  one or more `.key` parts, where a key contains no `.`, `[` or `]`. There are
  no array indexes.
- `responseSchema` is a schema in the dialect. In a spec *file* it may be a
  path to a schema file, relative to the spec; whatever loads the file must
  replace the path with the schema before any stage runs.

A request belongs to the **first** endpoint, in spec order, whose `method` is
equal to the request's and whose `pathTemplate` matches its whole path.

### 2.2 Recording

`{"exchanges": [...]}`. Each exchange is one request and the response the real
API gave. A body is `{"json": value}` or `{"text": string}`, never both; no
body means the member is absent. `query` maps each parameter name to its list
of values, decoded. `headers` holds only what the recorder was asked to capture
(request) or what the API sent (response).

### 2.3 Stubs

`{"stubs": [...]}`. Each stub has a `name`, a `match` and a `respond`.

| `match` member | A request matches when |
| --- | --- |
| `method` | its method is equal |
| `pathTemplate` | its path fits the template |
| `pathParameters` | each named segment is equal to the given string |
| `query` | each named parameter is present, and for `{"equalTo": [...]}` its values are exactly those |
| `headers` | each named header is equal |
| `bodyText` | its body is exactly this text |
| `bodySchema` | its JSON body fits this schema |
| `bodyValues` | the member at each dotted path is equal, as JSON, to the given value |

All members present must hold. `bodyValues` only appears together with
`bodySchema`. `respond` is the status, headers and body to send.

## 3. Schema dialect

A subset of JSON Schema, small enough to implement in an afternoon. A schema
is an object using only these keywords:

| Keyword | Meaning |
| --- | --- |
| `type` | one name or a list: `null`, `boolean`, `number`, `integer`, `string`, `array`, `object`. `integer` accepts a number with no fractional part. A boolean is never a number. |
| `properties` | a schema for each named member, applied when the member is present |
| `required` | member names that must be present |
| `items` | a schema for every element of an array |
| `additionalProperties` | `false`: no members beyond `properties`. A schema: applies to every member not in `properties`. |
| `enum` | the value must be equal, as JSON, to one of the listed values |
| `minProperties`, `maxProperties` | bounds on the number of members |

`$schema`, `$id`, `$comment`, `title`, `description`, `examples` and `default`
are allowed and ignored. Any other keyword must be refused, not ignored: a
schema that silently checks less than it says is worse than none.

### 3.1 Inferring a shell

`infer(value)` produces the schema of a sample:

- object: `type` object, `properties` with the inferred schema of each member,
  `required` listing every key sorted by Unicode code point
- array: `type` array; `items` only if the array is non-empty and every
  element infers to the same schema
- string, number, boolean: `type` only. All numbers are `number`.
- null: the empty schema `{}`

A sample must fit its own inferred schema.

## 4. Problems

A stage that cannot accept its input rejects it with a list of problems. It
must report every problem it can find, not just the first. A problem is:

```json
{"code": "unexpected-status", "call": "POST /orders", "message": "status 500, expected 201"}
```

`code` is the contract. `call` (`METHOD path`), `at` (a location) and `name`
are present where the table says so. `message` is for people; its wording is
not part of the contract, and neither is the order of problems.

| Code | Where | Meaning |
| --- | --- | --- |
| `invalid-spec` | `at` | the spec breaks its schema or a rule of 2.1 |
| `invalid-recording` | `at` | the input is not a recording |
| `invalid-stubs` | `at` | the input is not a stubs document |
| `empty-recording` | | the recording has no exchanges |
| `unknown-call` | `call` | no endpoint matches the exchange |
| `unexpected-status` | `call` | the status is not the endpoint's `expectStatus` |
| `body-not-json` | `call` | the endpoint has a `responseSchema` and the response has no JSON body |
| `wrong-type`, `missing`, `unexpected-property`, `not-in-enum`, `property-count` | `at`, and `call` from validate | a value does not fit a schema |
| `unsupported-keyword`, `invalid-schema` | `at` | a schema uses a keyword outside the dialect, or misuses one |
| `secret-leaked` | `name` | the value of that environment variable is in the recording |
| `pin-not-found` | `call`, `at` | a pinned query parameter or body member was not in the recorded request |
| `set-not-applicable` | `call`, `at` | a `set` rule has no JSON body, or a non-object on its path |
| `command-failed` | | the recorded command exited non-zero |

Every stage first checks the spec, then its input document, and rejects with
`invalid-*` problems before doing anything else.

## 5. Stages

### 5.1 validate(spec, recording) -> recording

Returns the recording unchanged, or rejects. For each exchange, in order:

1. No endpoint: `unknown-call`. Skip the remaining checks for this exchange.
2. `expectStatus` present and different from the status: `unexpected-status`.
3. `responseSchema` present: `body-not-json` if the response has no JSON body;
   otherwise one problem for each way the body does not fit the schema.

An empty recording is `empty-recording`.

### 5.2 guard(spec, recording, secrets) -> recording

`secrets` maps variable names to values. Returns the recording unchanged, or
rejects with one `secret-leaked` per name in `secretEnv` whose value is
non-empty and is a substring of any string in the recording. Object keys count
as strings. Names not listed in `secretEnv` are not examined.

### 5.3 rewrite(spec, recording, mockUrl) -> stubs

Produces one stub per exchange, in the same order. An exchange with no
endpoint is `unknown-call`. Members described as "if any" are omitted when
they would be empty.

`name` is `<spec name> <endpoint id> <METHOD> <path>`.

`match`:

- `method` and `pathTemplate` from the request and the endpoint.
- `pathParameters`, if any: each name in `pin.pathParameters` with the text
  that segment had in the recorded path.
- `query`, if the request had any: every recorded parameter; `{"equalTo":
  values}` when its name is in `pin.queryParameters`, otherwise `{"present":
  true}`. A pinned name that was not recorded is `pin-not-found`.
- `headers`, if any: the recorded request headers.
- `bodyText`: the request body, when it is text.
- `bodySchema`: `infer` of the request body, when it is JSON.
- `bodyValues`, if any: each `pin.body` path with the value found there, of
  whatever JSON type. A path that leads nowhere is `pin-not-found`.

`respond`:

- `status` as recorded.
- `headers`, if any: the recorded response headers whose names are in
  `keepResponseHeaders` (default `["Content-Type"]`), compared without regard
  to case, spelled as recorded.
- `body`, when JSON: the recorded value with every occurrence of the spec's
  `baseUrl` inside any string *value* replaced by `mockUrl`; then each `set`
  rule applied in order, assigning `to` at `path` and creating missing parent
  objects. Object keys are not rewritten.
- `body`, when text: unchanged. A `set` rule here is `set-not-applicable`.

## 6. Ports

| Port | Operations | Obligations |
| --- | --- | --- |
| Recorder | `url`; `start(baseUrl, captureHeaders)`; `stop() -> recording` | Between start and stop, forward requests sent to `url` to `baseUrl` and remember them. `stop` returns a valid recording and leaves no stubs behind. |
| StubSink | `url`; `load(stubs)` | Serve the stubs at `url`. Loading a stub replaces an earlier stub of the same name. |
| Runner | `run(command, env) -> status` | Run the command with `env` added to its environment. |
| Secrets | a map from name to value | |

### 6.1 The pipeline

`run(spec, command, recorder, sink, runner, secrets)`:

1. Reject an invalid spec, or one without `baseUrlEnv`, before touching a port.
2. `recorder.start(spec.baseUrl, spec.captureHeaders)`.
3. `runner.run(command, {spec.baseUrlEnv: recorder.url})`.
4. `recorder.stop()`, even if step 3 failed.
5. Non-zero status: reject with `command-failed`.
6. `validate`, then `guard`, then `rewrite` with `sink.url`.
7. `sink.load(stubs)`.

If any step rejects, `sink.load` must not be called.

## 7. Conformance

Each file in `fixtures/` holds the cases for one stage:

```json
{"stage": "validate", "spec": {...}, "cases": [
  {"name": "...", "input": {...}, "expect": {...}}
]}
```

A case may carry its own `spec`, replacing the file's. `check` cases carry a
`schema`, `guard` cases an `environment`, `rewrite` cases a `mockUrl`.

| `expect` | The implementation must |
| --- | --- |
| `{"output": doc}` | return exactly `doc` |
| `{"passes": true}` | return the input unchanged |
| `{"problems": [...]}` | reject (for `check`: report) exactly these problems, compared as a set on every member except `message` |

`tests/test_conformance.py` is this repository's runner. The pipeline of 6.1
is covered by `tests/test_pipeline.py`, which a rewrite should port.

## 8. Not covered

- Binary bodies. The WireMock adapter refuses them.
- Array indexes in dotted paths, so values inside arrays cannot be pinned or set.
- One call that returns different responses over time.
- Calls chained by a value taken from an earlier response.
- How an adapter translates stubs for its mock server. That belongs to the
  adapter; see `mockpipe/adapters/wiremock.py` and its tests.
