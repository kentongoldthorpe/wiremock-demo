/*
 * hub.h - HTTP client for the escape-room "hub" server.
 *
 * The hub is the one machine in the room every pocket device talks to.
 * This file is the whole contract between device and hub:
 *
 *   GET  /api/v1/status              -> {"hub":"online","room":"lobby","players":3}
 *   GET  /api/v1/messages?since=<id> -> {"messages":[{"id":1,"from":"x","text":"y"}]}
 *   POST /api/v1/messages            <- {"from":"neo","text":"hi"}
 *                                    -> 201 {"id":7}
 *
 * The real hub doesn't exist yet. WireMock plays its part (see docs/WIREMOCK.md).
 *
 * Every call is blocking and self-contained, so it is safe to call from a
 * worker thread as long as hub_global_init() ran first.
 */
#ifndef HUB_H
#define HUB_H

typedef enum {
    HUB_OK = 0,
    HUB_ERR_NET,   /* couldn't connect, connection dropped, or timed out */
    HUB_ERR_HTTP,  /* hub answered, but not with a 2xx                   */
    HUB_ERR_PARSE  /* hub answered 2xx, but the body made no sense       */
} hub_rc;

typedef struct {
    char base_url[128]; /* e.g. "http://192.168.4.1:8080", no trailing slash */
    char handle[32];    /* this player's name */
    long timeout_ms;    /* per-request limit */
} hub_t;

typedef struct {
    char room[32];
    int  players;
} hub_status_t;

typedef struct {
    long id;
    char from[32];
    char text[256];
} hub_msg_t;

void hub_global_init(void);
void hub_global_cleanup(void);

hub_rc hub_status(const hub_t *hub, hub_status_t *out);

/* Fetch messages with id > since. Writes at most `max` into `out`. */
hub_rc hub_fetch(const hub_t *hub, long since, hub_msg_t *out, int max, int *count);

/* Post a chat message as hub->handle. id_out may be NULL. */
hub_rc hub_send(const hub_t *hub, const char *text, long *id_out);

const char *hub_strerror(hub_rc rc);

#endif
