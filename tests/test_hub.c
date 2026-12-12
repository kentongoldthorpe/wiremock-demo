/*
 * Tests for src/hub.c, run against a live WireMock (see scripts/run-tests.sh).
 *
 * Each test follows the same three steps:
 *   1. ARRANGE  tell WireMock how the "hub" should behave   -> wm_stub()
 *   2. ACT      call the real client code
 *   3. ASSERT   check what the client returned, and/or ask WireMock what it
 *               actually received                           -> wm_count()
 *
 * Stubs are written with 'single quotes' for readability; wm_post() swaps
 * them for double quotes before sending.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include <cjson/cJSON.h>
#include <curl/curl.h>

#include "hub.h"

static hub_t hub = { .handle = "neo", .timeout_ms = 2000 };
static int failures, checks;

#define CHECK(cond)                                                          \
    do {                                                                     \
        checks++;                                                            \
        if (!(cond)) {                                                       \
            failures++;                                                      \
            printf("    FAIL %s:%d  %s\n", __FILE__, __LINE__, #cond);       \
        }                                                                    \
    } while (0)

/* ---- talking to WireMock's admin API (/__admin/...) ---- */

static size_t collect(char *ptr, size_t size, size_t nmemb, void *userdata)
{
    char *out = userdata; /* 4096-byte buffer */
    size_t have = strlen(out), n = size * nmemb;
    if (have + n < 4096) {
        memcpy(out + have, ptr, n);
        out[have + n] = '\0';
    }
    return n;
}

/* POST `json` (single-quoted) to an admin endpoint; reply lands in `reply`. */
static void wm_post(const char *admin_path, const char *json, char reply[4096])
{
    char url[256], scratch[4096] = "";
    char *body = strdup(json);
    for (char *p = body; *p; p++)
        if (*p == '\'')
            *p = '"';

    if (!reply)
        reply = scratch;
    reply[0] = '\0';
    snprintf(url, sizeof url, "%s/__admin/%s", hub.base_url, admin_path);

    CURL *c = curl_easy_init();
    long status = 0;
    curl_easy_setopt(c, CURLOPT_URL, url);
    curl_easy_setopt(c, CURLOPT_PROXY, "");
    curl_easy_setopt(c, CURLOPT_POSTFIELDS, body);
    curl_easy_setopt(c, CURLOPT_WRITEFUNCTION, collect);
    curl_easy_setopt(c, CURLOPT_WRITEDATA, reply);
    CURLcode res = curl_easy_perform(c);
    curl_easy_getinfo(c, CURLINFO_RESPONSE_CODE, &status);
    curl_easy_cleanup(c);
    free(body);

    if (res != CURLE_OK || status >= 300) {
        fprintf(stderr, "admin call %s failed (curl %d, http %ld): %s\n", admin_path, res, status, reply);
        exit(1);
    }
}

/* Forget all stubs, scenario states and recorded requests. */
static void wm_reset(void) { wm_post("reset", "", NULL); }

/* Register one stub mapping. */
static void wm_stub(const char *mapping) { wm_post("mappings", mapping, NULL); }

/* How many requests matching `pattern` has WireMock received? */
static int wm_count(const char *pattern)
{
    char reply[4096];
    wm_post("requests/count", pattern, reply);
    cJSON *root = cJSON_Parse(reply);
    const cJSON *n = cJSON_GetObjectItem(root, "count");
    int count = cJSON_IsNumber(n) ? n->valueint : -1;
    cJSON_Delete(root);
    return count;
}

/* ---- the tests ---- */

/* Simplest possible stub: match method + path, return a fixed JSON body. */
static void test_status(void)
{
    wm_stub("{ 'request':  { 'method': 'GET', 'urlPath': '/api/v1/status' },"
            "  'response': { 'status': 200,"
            "                'jsonBody': { 'hub': 'online', 'room': 'vault', 'players': 4 } } }");

    hub_status_t st;
    CHECK(hub_status(&hub, &st) == HUB_OK);
    CHECK(strcmp(st.room, "vault") == 0);
    CHECK(st.players == 4);
}

/* Matching on a query parameter: the stub only fires for ?since=41, so this
 * also proves the client puts the right value in the URL. */
static void test_fetch_sends_since(void)
{
    wm_stub("{ 'request':  { 'method': 'GET', 'urlPath': '/api/v1/messages',"
            "                'queryParameters': { 'since': { 'equalTo': '41' } } },"
            "  'response': { 'status': 200, 'jsonBody': { 'messages': ["
            "      { 'id': 42, 'from': 'trinity', 'text': 'follow the white rabbit' },"
            "      { 'id': 43, 'from': 'morpheus', 'text': 'caf\\u00e9 at 9' } ] } } }");

    hub_msg_t m[8];
    int n = 0;
    CHECK(hub_fetch(&hub, 41, m, 8, &n) == HUB_OK);
    CHECK(n == 2);
    CHECK(m[0].id == 42);
    CHECK(strcmp(m[0].from, "trinity") == 0);
    CHECK(strcmp(m[0].text, "follow the white rabbit") == 0);
    CHECK(strcmp(m[1].text, "caf\xc3\xa9 at 9") == 0); /* é decoded to UTF-8 */

    /* No stub matches since=7, so WireMock answers 404. */
    CHECK(hub_fetch(&hub, 7, m, 8, &n) == HUB_ERR_HTTP);
    CHECK(n == 0);
}

/* The client must cope with more messages than it has room for. */
static void test_fetch_respects_max(void)
{
    wm_stub("{ 'request':  { 'method': 'GET', 'urlPath': '/api/v1/messages' },"
            "  'response': { 'status': 200, 'jsonBody': { 'messages': ["
            "      { 'id': 1, 'from': 'a', 'text': 'one' },"
            "      { 'id': 2, 'from': 'a', 'text': 'two' },"
            "      { 'id': 3, 'from': 'a', 'text': 'three' } ] } } }");

    hub_msg_t m[2];
    int n = 0;
    CHECK(hub_fetch(&hub, 0, m, 2, &n) == HUB_OK);
    CHECK(n == 2);
    CHECK(m[1].id == 2);
}

/* VERIFICATION: the stub accepts anything, then we ask WireMock's request
 * journal whether the body the client sent was exactly right. */
static void test_send_posts_json(void)
{
    wm_stub("{ 'request':  { 'method': 'POST', 'urlPath': '/api/v1/messages' },"
            "  'response': { 'status': 201, 'jsonBody': { 'id': 7 } } }");

    long id = 0;
    CHECK(hub_send(&hub, "say \"hi\" \\ bye", &id) == HUB_OK);
    CHECK(id == 7);

    CHECK(wm_count("{ 'method': 'POST', 'urlPath': '/api/v1/messages',"
                   "  'headers': { 'Content-Type': { 'contains': 'application/json' } },"
                   "  'bodyPatterns': [ { 'equalToJson':"
                   "      { 'from': 'neo', 'text': 'say \\\"hi\\\" \\\\ bye' } } ] }") == 1);
}

/* The hub is up but unhappy. */
static void test_http_error(void)
{
    wm_stub("{ 'request':  { 'method': 'ANY', 'urlPathPattern': '/api/v1/.*' },"
            "  'response': { 'status': 503, 'body': 'hub overloaded' } }");

    hub_status_t st;
    hub_msg_t m[2];
    int n;
    CHECK(hub_status(&hub, &st) == HUB_ERR_HTTP);
    CHECK(hub_fetch(&hub, 0, m, 2, &n) == HUB_ERR_HTTP);
    CHECK(hub_send(&hub, "hello?", NULL) == HUB_ERR_HTTP);
}

/* FAULT INJECTION: WireMock slams the connection shut mid-request, like a
 * player walking out of wifi range. Very hard to test against a real server. */
static void test_connection_reset(void)
{
    wm_stub("{ 'request':  { 'method': 'GET', 'urlPath': '/api/v1/messages' },"
            "  'response': { 'fault': 'CONNECTION_RESET_BY_PEER' } }");

    hub_msg_t m[2];
    int n;
    CHECK(hub_fetch(&hub, 0, m, 2, &n) == HUB_ERR_NET);
}

/* DELAY: the hub takes 1.5s to answer but the client only waits 300ms. */
static void test_timeout(void)
{
    wm_stub("{ 'request':  { 'method': 'GET', 'urlPath': '/api/v1/status' },"
            "  'response': { 'status': 200, 'fixedDelayMilliseconds': 1500,"
            "                'jsonBody': { 'room': 'lobby', 'players': 1 } } }");

    hub_t impatient = hub;
    impatient.timeout_ms = 300;
    hub_status_t st;
    CHECK(hub_status(&impatient, &st) == HUB_ERR_NET);
}

/* 200 OK with a body that isn't what we agreed on. */
static void test_garbled_body(void)
{
    wm_stub("{ 'request':  { 'method': 'GET', 'urlPath': '/api/v1/messages' },"
            "  'response': { 'status': 200, 'body': '<html>captive portal</html>' } }");
    wm_stub("{ 'request':  { 'method': 'GET', 'urlPath': '/api/v1/status' },"
            "  'response': { 'status': 200, 'jsonBody': { 'players': 'lots' } } }");
    wm_stub("{ 'request':  { 'method': 'POST', 'urlPath': '/api/v1/messages' },"
            "  'response': { 'status': 201 } }");

    hub_msg_t m[2];
    hub_status_t st;
    int n;
    CHECK(hub_fetch(&hub, 0, m, 2, &n) == HUB_ERR_PARSE);
    CHECK(hub_status(&hub, &st) == HUB_ERR_PARSE);
    CHECK(hub_send(&hub, "hi", NULL) == HUB_ERR_PARSE);
}

/* SCENARIOS: the same request gets a different answer depending on state.
 * Here the first poll delivers a message and moves the scenario on, so the
 * second identical poll gets an empty list. */
static void test_scenario_message_then_quiet(void)
{
    wm_stub("{ 'scenarioName': 'inbox',"
            "  'requiredScenarioState': 'Started'," /* every scenario begins in 'Started' */
            "  'newScenarioState': 'drained',"
            "  'request':  { 'method': 'GET', 'urlPath': '/api/v1/messages' },"
            "  'response': { 'status': 200, 'jsonBody': { 'messages': ["
            "      { 'id': 1, 'from': 'oracle', 'text': 'you already know' } ] } } }");
    wm_stub("{ 'scenarioName': 'inbox',"
            "  'requiredScenarioState': 'drained',"
            "  'request':  { 'method': 'GET', 'urlPath': '/api/v1/messages' },"
            "  'response': { 'status': 200, 'jsonBody': { 'messages': [] } } }");

    hub_msg_t m[4];
    int n = -1;
    CHECK(hub_fetch(&hub, 0, m, 4, &n) == HUB_OK);
    CHECK(n == 1);
    CHECK(hub_fetch(&hub, 0, m, 4, &n) == HUB_OK);
    CHECK(n == 0);
}

int main(int argc, char **argv)
{
    static const struct {
        const char *name;
        void (*fn)(void);
    } tests[] = {
        { "status: parses room and player count", test_status },
        { "fetch: sends ?since= and parses messages", test_fetch_sends_since },
        { "fetch: never overflows the caller's buffer", test_fetch_respects_max },
        { "send: posts correctly escaped JSON", test_send_posts_json },
        { "http error: 503 is reported as HUB_ERR_HTTP", test_http_error },
        { "fault: connection reset is HUB_ERR_NET", test_connection_reset },
        { "delay: slow hub hits the client timeout", test_timeout },
        { "garbled 2xx bodies are HUB_ERR_PARSE", test_garbled_body },
        { "scenario: message once, then quiet", test_scenario_message_then_quiet },
    };

    snprintf(hub.base_url, sizeof hub.base_url, "%s", argc > 1 ? argv[1] : "http://localhost:8089");
    hub_global_init();

    for (size_t i = 0; i < sizeof tests / sizeof tests[0]; i++) {
        int before = failures;
        wm_reset(); /* every test starts from an empty WireMock */
        tests[i].fn();
        printf("%s  %s\n", failures == before ? "ok  " : "FAIL", tests[i].name);
    }

    hub_global_cleanup();
    printf("\n%d checks, %d failed\n", checks, failures);
    return failures ? 1 : 0;
}
