#include "hub.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include <cjson/cJSON.h>
#include <curl/curl.h>

#define MAX_BODY (64 * 1024) /* a pocket device never needs more than this */

typedef struct {
    char  *data;
    size_t len;
} buf_t;

void hub_global_init(void)    { curl_global_init(CURL_GLOBAL_DEFAULT); }
void hub_global_cleanup(void) { curl_global_cleanup(); }

const char *hub_strerror(hub_rc rc)
{
    switch (rc) {
    case HUB_OK:        return "ok";
    case HUB_ERR_NET:   return "no link to hub";
    case HUB_ERR_HTTP:  return "hub refused the request";
    case HUB_ERR_PARSE: return "garbled reply from hub";
    }
    return "unknown";
}

static size_t on_data(char *ptr, size_t size, size_t nmemb, void *userdata)
{
    buf_t *b = userdata;
    size_t n = size * nmemb;

    if (b->len + n > MAX_BODY)
        return 0; /* makes curl abort the transfer */
    char *grown = realloc(b->data, b->len + n + 1);
    if (!grown)
        return 0;
    b->data = grown;
    memcpy(b->data + b->len, ptr, n);
    b->len += n;
    b->data[b->len] = '\0';
    return n;
}

/* One HTTP round trip. `body` NULL means GET, otherwise POST as JSON.
 * On HUB_OK the caller owns reply->data (may be NULL for an empty body). */
static hub_rc request(const hub_t *hub, const char *path, const char *body, buf_t *reply)
{
    char url[256];
    long status = 0;
    struct curl_slist *headers = NULL;

    reply->data = NULL;
    reply->len = 0;

    CURL *c = curl_easy_init();
    if (!c)
        return HUB_ERR_NET;

    snprintf(url, sizeof url, "%s%s", hub->base_url, path);
    curl_easy_setopt(c, CURLOPT_URL, url);
    curl_easy_setopt(c, CURLOPT_TIMEOUT_MS, hub->timeout_ms);
    curl_easy_setopt(c, CURLOPT_NOSIGNAL, 1L); /* required when used from threads */
    curl_easy_setopt(c, CURLOPT_PROXY, "");    /* the hub is on the LAN: never proxy */
    curl_easy_setopt(c, CURLOPT_WRITEFUNCTION, on_data);
    curl_easy_setopt(c, CURLOPT_WRITEDATA, reply);
    if (body) {
        headers = curl_slist_append(headers, "Content-Type: application/json");
        curl_easy_setopt(c, CURLOPT_HTTPHEADER, headers);
        curl_easy_setopt(c, CURLOPT_POSTFIELDS, body);
    }

    CURLcode res = curl_easy_perform(c);
    curl_easy_getinfo(c, CURLINFO_RESPONSE_CODE, &status);
    curl_slist_free_all(headers);
    curl_easy_cleanup(c);

    if (res == CURLE_OK && status >= 200 && status < 300)
        return HUB_OK;

    free(reply->data);
    reply->data = NULL;
    return res == CURLE_OK ? HUB_ERR_HTTP : HUB_ERR_NET;
}

static void copy_str(char *dst, size_t cap, const cJSON *item)
{
    snprintf(dst, cap, "%s", cJSON_IsString(item) ? item->valuestring : "");
}

hub_rc hub_status(const hub_t *hub, hub_status_t *out)
{
    buf_t reply;
    hub_rc rc = request(hub, "/api/v1/status", NULL, &reply);
    if (rc != HUB_OK)
        return rc;

    cJSON *root = cJSON_Parse(reply.data ? reply.data : "");
    free(reply.data);
    const cJSON *players = cJSON_GetObjectItem(root, "players");
    if (!cJSON_IsObject(root) || !cJSON_IsNumber(players)) {
        cJSON_Delete(root);
        return HUB_ERR_PARSE;
    }
    copy_str(out->room, sizeof out->room, cJSON_GetObjectItem(root, "room"));
    out->players = players->valueint;
    cJSON_Delete(root);
    return HUB_OK;
}

hub_rc hub_fetch(const hub_t *hub, long since, hub_msg_t *out, int max, int *count)
{
    char path[64];
    buf_t reply;

    *count = 0;
    snprintf(path, sizeof path, "/api/v1/messages?since=%ld", since);
    hub_rc rc = request(hub, path, NULL, &reply);
    if (rc != HUB_OK)
        return rc;

    cJSON *root = cJSON_Parse(reply.data ? reply.data : "");
    free(reply.data);
    const cJSON *list = cJSON_GetObjectItem(root, "messages");
    if (!cJSON_IsArray(list)) {
        cJSON_Delete(root);
        return HUB_ERR_PARSE;
    }

    const cJSON *m;
    cJSON_ArrayForEach(m, list) {
        const cJSON *id = cJSON_GetObjectItem(m, "id");
        if (*count >= max)
            break;
        if (!cJSON_IsNumber(id))
            continue; /* skip junk entries rather than losing the whole batch */
        out[*count].id = (long)id->valuedouble;
        copy_str(out[*count].from, sizeof out->from, cJSON_GetObjectItem(m, "from"));
        copy_str(out[*count].text, sizeof out->text, cJSON_GetObjectItem(m, "text"));
        (*count)++;
    }
    cJSON_Delete(root);
    return HUB_OK;
}

hub_rc hub_send(const hub_t *hub, const char *text, long *id_out)
{
    buf_t reply;

    /* Build the body with cJSON so quotes, backslashes etc. get escaped. */
    cJSON *msg = cJSON_CreateObject();
    cJSON_AddStringToObject(msg, "from", hub->handle);
    cJSON_AddStringToObject(msg, "text", text);
    char *body = cJSON_PrintUnformatted(msg);
    cJSON_Delete(msg);
    if (!body)
        return HUB_ERR_PARSE;

    hub_rc rc = request(hub, "/api/v1/messages", body, &reply);
    free(body);
    if (rc != HUB_OK)
        return rc;

    cJSON *root = cJSON_Parse(reply.data ? reply.data : "");
    free(reply.data);
    const cJSON *id = cJSON_GetObjectItem(root, "id");
    if (!cJSON_IsNumber(id)) {
        cJSON_Delete(root);
        return HUB_ERR_PARSE;
    }
    if (id_out)
        *id_out = (long)id->valuedouble;
    cJSON_Delete(root);
    return HUB_OK;
}
