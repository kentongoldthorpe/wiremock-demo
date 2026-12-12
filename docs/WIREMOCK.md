# Learning WireMock with pocket-term

WireMock is an HTTP server whose behaviour you script: "when a request like
*this* arrives, answer with *that*". Our app needs a hub server that hasn't
been built, so WireMock stands in for it. That gives two things:

- **a fake hub to develop against** (`make mock`), and
- **a test double** that can misbehave on command (`make test`).

WireMock is written in Java, but we run it as a separate process from the
official Docker image (`wiremock/wiremock`), so there's no Java to install and
the app can be in any language. Ours is C; all WireMock sees is HTTP.

Each section below is one concept, with the file in this repo that uses it and
something to try.

## 1. A stub mapping

A stub is a JSON object with a `request` (what to match) and a `response`
(what to send). Simplest one here: `wiremock/mappings/status.json`.

```json
{
  "request":  { "method": "GET", "urlPath": "/api/v1/status" },
  "response": { "status": 200, "jsonBody": { "hub": "online", "room": "lobby", "players": 3 } }
}
```

WireMock loads every `.json` file in its `mappings` directory at startup. In
the Docker image that is `/home/wiremock/mappings`, so `scripts/wiremock.sh`
mounts this repo's `wiremock/` folder at `/home/wiremock`:

```bash
docker run --rm -p 8080:8080 -v "$PWD/wiremock:/home/wiremock" wiremock/wiremock:3.13.2 --verbose
```

Anything after the image name is passed to WireMock as a command-line flag.

**Try it:** with `make mock` running:

```bash
curl localhost:8080/api/v1/status
```

Change `players` in the file, then tell WireMock to reload from disk:

```bash
curl -X POST localhost:8080/__admin/mappings/reset
```

## 2. Request matching

A stub fires only if *every* matcher in its `request` passes.

| Matcher | Example in this repo |
|---|---|
| `urlPath` (exact path, ignores query string) | every stub |
| `urlPathPattern` (regex) | `test_http_error` in `tests/test_hub.c` |
| `queryParameters` | `messages-first-poll.json` — only matches `?since=0` |
| `bodyPatterns` + `matchesJsonPath` | `send-fallback.json` — body must have `from` and `text` |
| `bodyPatterns` + `equalToJson` | `test_send_posts_json` |
| `headers` | `test_send_posts_json` |

If nothing matches, WireMock answers 404 and (with `--verbose`, which
`make mock` uses) prints a diff against the closest stub. That diff is the
best debugging tool WireMock has.

**Try it:** send a body that's missing `text` and read the "closest stub" report
in the `make mock` terminal:

```bash
curl -X POST localhost:8080/api/v1/messages -d '{"from":"neo"}'
```

## 3. Priority

Several stubs can match the same request. Lower `priority` number wins
(default is 5). `messages-fallback.json` has `"priority": 10`: it matches any
poll, but loses to the more specific `messages-first-poll.json`. This
"specific stubs plus a low-priority catch-all" shape is very common.

## 4. Response templating

`send-fallback.json` returns a different id every time:

```json
"body": "{ \"id\": {{randomInt lower=1000 upper=9999}} }",
"transformers": ["response-template"]
```

Templates (Handlebars) can also echo parts of the request, e.g.
`{{jsonPath request.body '$.from'}}` or `{{request.query.since}}`.

**Try it:** add `"echo": "{{jsonPath request.body '$.text'}}"` to that body,
reload, and POST a message with curl.

## 5. Scenarios (state)

Stubs are stateless by default. A *scenario* is a tiny state machine that lets
the same request get different answers over time. The demo's hint puzzle is
one scenario spread over two files:

1. `send-help.json` — a POST whose text contains "help" moves scenario `hint`
   to state `hint-unlocked` (`newScenarioState`).
2. `messages-hint.json` — a poll matches *only* in that state
   (`requiredScenarioState`), delivers the oracle's message, and moves on to
   `hint-delivered` so it is sent once.

Every scenario starts in the state `Started`.

**Try it:** inspect and rewind the state machine:

```bash
curl localhost:8080/__admin/scenarios
```

```bash
curl -X POST localhost:8080/__admin/scenarios/reset
```

## 6. The admin API: stubs from code

Everything under `/__admin/` controls WireMock itself. Files are good for a
long-lived demo hub; tests instead create exactly the stubs they need at
runtime. `tests/test_hub.c` uses three endpoints:

| Call | Helper | Purpose |
|---|---|---|
| `POST /__admin/reset` | `wm_reset()` | wipe stubs, scenarios and the request log between tests |
| `POST /__admin/mappings` | `wm_stub()` | add one stub (same JSON as the files) |
| `POST /__admin/requests/count` | `wm_count()` | verification, see below |

Browse what's loaded: `curl localhost:8080/__admin/mappings`.

## 7. Verification

WireMock records every request it receives (the *journal*). A test can ask
"did you get exactly one POST with this body?" — this checks what the client
*sent*, not just how it handled the reply. See `test_send_posts_json`: the
stub accepts anything, then `wm_count()` asserts the body was exactly
`{"from":"neo","text":...}` with the quotes properly escaped.

**Try it:** after chatting in the app, look at the raw journal:

```bash
curl localhost:8080/__admin/requests
```

## 8. Faults and delays

The best reason to mock: making the server fail in ways a real one won't on
demand.

- `"fault": "CONNECTION_RESET_BY_PEER"` — drop the connection
  (`test_connection_reset`). Others: `EMPTY_RESPONSE`,
  `MALFORMED_RESPONSE_CHUNK`, `RANDOM_DATA_THEN_CLOSE`.
- `"fixedDelayMilliseconds": 1500` — answer slowly (`test_timeout`).
- Plain error statuses like 503 (`test_http_error`).

For an escape room on flaky wifi these tests matter: the device must show
`NO LINK` and recover, never freeze.

**Try it:** add `"fixedDelayMilliseconds": 3000` to `status.json`, reload, and
confirm the app's typing stays responsive (networking is on its own thread).

## Exercises

1. Add a stub so that sending `/whoami` gets a reply that greets the player by
   handle (templating + `bodyPatterns`).
2. Make the hub return 429 for the third message sent in a row (scenario with
   three states), and decide how the app should show it.
3. Write a test for `EMPTY_RESPONSE`. Which `hub_rc` should it produce?
4. Try recording: add `--proxy-all <some real API> --record-mappings` after the
   image name in the `docker run` command and see the stub files it writes
   into `wiremock/mappings` for you.

## What WireMock is not

It can't be the real hub. It doesn't store messages or relay them between
players — two devices pointed at it won't see each other's chat. When the
real hub gets written, the stubs and tests here are its spec: it must answer
the same requests the same way.
